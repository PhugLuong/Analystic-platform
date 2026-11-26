from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from uuid import uuid4


class SessionLimitError(RuntimeError):
    pass


MAX_PAGES = 20


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _automatic_title(question: object) -> str:
    value = str(question or "").strip()
    if len(value) <= 60:
        return value or "Phiên mới"
    prefix = value[:60]
    if value[60].isspace():
        return prefix.rstrip()
    boundary = prefix.rfind(" ")
    return prefix[:boundary].rstrip() if boundary > 0 else prefix


class SessionStore:
    def __init__(self, path: str | Path = ":memory:", max_results: int = 500):
        self.path = str(path)
        self.max_results = max_results
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._lock = Lock()
        with self._lock, self._connection:
            self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.execute("PRAGMA foreign_keys=ON")
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    next_id INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS results (
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    parent_id TEXT,
                    record TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (session_id, id)
                );
                CREATE INDEX IF NOT EXISTS results_by_session ON results(session_id, seq);
                CREATE TABLE IF NOT EXISTS pages (
                    workspace_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    subtitle TEXT NOT NULL,
                    items TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS page_list (
                    owner TEXT NOT NULL,
                    page_id TEXT NOT NULL,
                    position INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    subtitle TEXT NOT NULL,
                    items TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (owner, page_id)
                );
                CREATE INDEX IF NOT EXISTS page_list_by_owner ON page_list(owner, position);
                CREATE TABLE IF NOT EXISTS starters (
                    workspace_id TEXT PRIMARY KEY,
                    schema_sha TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    questions TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                PRAGMA user_version = 1;
                """
            )
            columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(sessions)")}
            if "user_id" not in columns:  # T14a: sessions created before login have no owner
                self._connection.execute("ALTER TABLE sessions ADD COLUMN user_id TEXT")
            self._connection.execute(  # T60d: the old one-page-per-owner table becomes page "p1" of the list
                "INSERT INTO page_list(owner, page_id, position, title, subtitle, items, updated_at) "
                "SELECT workspace_id, 'p1', 0, title, subtitle, items, updated_at FROM pages "
                "WHERE workspace_id NOT IN (SELECT owner FROM page_list)"
            )

    @property
    def connection(self) -> sqlite3.Connection:
        """Shared with the login tables (T14a), which live in the same file."""
        return self._connection

    @property
    def lock(self) -> Lock:
        return self._lock

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def create_session(self, workspace_id: str = "olist", title: str = "Phiên mới", user_id: str | None = None) -> str:
        session_id = uuid4().hex
        timestamp = _now()
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO sessions(id, workspace_id, title, created_at, updated_at, user_id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (session_id, workspace_id, title, timestamp, timestamp, user_id),
            )
        return session_id

    def session_owner(self, session_id: str) -> str | None:
        """The user who created the session; None for sessions from before login (T14a). KeyError when absent."""
        with self._lock:
            row = self._session_row(session_id)
            return None if row["user_id"] is None else str(row["user_id"])

    def has_session(self, session_id: str) -> bool:
        with self._lock:
            row = self._connection.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone()
            return row is not None

    def workspace_of(self, session_id: str) -> str:
        with self._lock:
            row = self._session_row(session_id)
            return str(row["workspace_id"])

    def get_session(self, session_id: str) -> dict[str, object]:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT s.id, s.workspace_id, s.title, s.created_at, s.updated_at, COUNT(r.id) AS result_count
                FROM sessions AS s LEFT JOIN results AS r ON r.session_id = s.id
                WHERE s.id = ? GROUP BY s.id
                """,
                (session_id,),
            ).fetchone()
            if row is None:
                raise KeyError(session_id)
            return dict(row)

    def list_sessions(self, workspace_id: str, user_id: str | None = None) -> list[dict[str, object]]:
        """With `user_id` (login on): that user's sessions plus the ownerless ones from before login."""
        mine = "" if user_id is None else "AND (s.user_id = ? OR s.user_id IS NULL)"
        values = (workspace_id,) if user_id is None else (workspace_id, user_id)
        with self._lock:
            rows = self._connection.execute(
                f"""
                SELECT s.id, s.workspace_id, s.title, s.created_at, s.updated_at, COUNT(r.id) AS result_count
                FROM sessions AS s LEFT JOIN results AS r ON r.session_id = s.id
                WHERE s.workspace_id = ? {mine} GROUP BY s.id
                ORDER BY s.updated_at DESC, s.created_at DESC
                """,
                values,
            ).fetchall()
            return [dict(row) for row in rows]

    def rename_session(self, session_id: str, title: str) -> dict[str, object]:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                (title, _now(), session_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(session_id)
        return self.get_session(session_id)

    def delete_session(self, session_id: str) -> bool:
        with self._lock, self._connection:
            cursor = self._connection.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            return cursor.rowcount > 0

    def drop_workspace(self, workspace_id: str) -> int:
        with self._lock, self._connection:
            self._connection.execute(  # the shared page and every user's page ("<wid>@<user id>", T14a)
                "DELETE FROM pages WHERE workspace_id = ? OR substr(workspace_id, 1, ?) = ?",
                (workspace_id, len(workspace_id) + 1, f"{workspace_id}@"),
            )
            self._connection.execute(
                "DELETE FROM page_list WHERE owner = ? OR substr(owner, 1, ?) = ?",
                (workspace_id, len(workspace_id) + 1, f"{workspace_id}@"),
            )
            self._connection.execute("DELETE FROM starters WHERE workspace_id = ?", (workspace_id,))
            cursor = self._connection.execute("DELETE FROM sessions WHERE workspace_id = ?", (workspace_id,))
            return cursor.rowcount

    def get_starters(self, workspace_id: str, schema_sha: str) -> list[str] | None:
        """Cached starter questions (T17d), only while the schema prompt is unchanged."""
        with self._lock:
            row = self._connection.execute(
                "SELECT questions FROM starters WHERE workspace_id = ? AND schema_sha = ?", (workspace_id, schema_sha)
            ).fetchone()
            return None if row is None else list(json.loads(row["questions"]))

    def save_starters(self, workspace_id: str, schema_sha: str, model_id: str, questions: list[str]) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT OR REPLACE INTO starters(workspace_id, schema_sha, model_id, questions, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (workspace_id, schema_sha, model_id, json.dumps(questions, ensure_ascii=False), _now()),
            )

    @staticmethod
    def _page_dict(row: sqlite3.Row) -> dict[str, object]:
        return {"id": row["page_id"], "title": row["title"], "subtitle": row["subtitle"],
                "items": json.loads(row["items"]), "updated_at": row["updated_at"]}

    def _page_ids(self, owner: str) -> list[str]:
        rows = self._connection.execute(
            "SELECT page_id FROM page_list WHERE owner = ? ORDER BY position, page_id", (owner,)
        ).fetchall()
        return [row["page_id"] for row in rows]

    def _renumber(self, owner: str, ids: list[str]) -> None:
        for position, page_id in enumerate(ids):
            self._connection.execute(
                "UPDATE page_list SET position = ? WHERE owner = ? AND page_id = ?", (position, owner, page_id)
            )

    def _insert_page(self, owner: str, ids: list[str], index: int, title: str, subtitle: str,
                     items: list[dict[str, object]]) -> str:
        """Add a page at `index` of the order `ids`; the caller holds the lock and the transaction."""
        if len(ids) >= MAX_PAGES:
            raise ValueError(f"Mỗi người chỉ có tối đa {MAX_PAGES} trang tổng quan")
        page_id = "p" + uuid4().hex[:8]
        self._connection.execute(
            "INSERT INTO page_list(owner, page_id, position, title, subtitle, items, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (owner, page_id, len(ids), title, subtitle,
             json.dumps(items, ensure_ascii=False, separators=(",", ":")), _now()),
        )
        ids.insert(index, page_id)
        self._renumber(owner, ids)
        return page_id

    def list_pages(self, owner: str) -> list[dict[str, object]]:
        """T60d: the owner's pages in order, each with its number of non-note cards."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT page_id, title, position, items, updated_at FROM page_list WHERE owner = ? "
                "ORDER BY position, page_id", (owner,)
            ).fetchall()
        return [{"id": row["page_id"], "title": row["title"], "position": row["position"],
                 "cards": sum(1 for card in json.loads(row["items"]) if card.get("kind") != "note"),
                 "updated_at": row["updated_at"]} for row in rows]

    def get_page_by_id(self, owner: str, page_id: str) -> dict[str, object] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT page_id, title, subtitle, items, updated_at FROM page_list WHERE owner = ? AND page_id = ?",
                (owner, page_id),
            ).fetchone()
        return None if row is None else self._page_dict(row)

    def create_page(self, owner: str, title: str, subtitle: str = "",
                    items: list[dict[str, object]] | tuple[dict[str, object], ...] = ()) -> str:
        with self._lock, self._connection:
            ids = self._page_ids(owner)
            return self._insert_page(owner, ids, len(ids), title, subtitle, list(items))

    def save_page_by_id(self, owner: str, page_id: str, title: str, subtitle: str,
                        items: list[dict[str, object]]) -> None:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE page_list SET title = ?, subtitle = ?, items = ?, updated_at = ? "
                "WHERE owner = ? AND page_id = ?",
                (title, subtitle, json.dumps(items, ensure_ascii=False, separators=(",", ":")), _now(),
                 owner, page_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(page_id)

    def rename_page(self, owner: str, page_id: str, title: str) -> None:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE page_list SET title = ?, updated_at = ? WHERE owner = ? AND page_id = ?",
                (title, _now(), owner, page_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(page_id)

    def move_page(self, owner: str, page_id: str, position: int) -> None:
        with self._lock, self._connection:
            ids = self._page_ids(owner)
            if page_id not in ids:
                raise KeyError(page_id)
            ids.remove(page_id)
            ids.insert(max(0, min(position, len(ids))), page_id)
            self._renumber(owner, ids)

    def duplicate_page(self, owner: str, page_id: str) -> str:
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT title, subtitle, items FROM page_list WHERE owner = ? AND page_id = ?", (owner, page_id)
            ).fetchone()
            if row is None:
                raise KeyError(page_id)
            items = json.loads(row["items"])
            for card in items:
                card["id"] = "c" + uuid4().hex[:8]
            ids = self._page_ids(owner)
            return self._insert_page(owner, ids, ids.index(page_id) + 1, f"{row['title']} (bản sao)"[:120],
                                     row["subtitle"], items)

    def delete_page(self, owner: str, page_id: str) -> None:
        with self._lock, self._connection:
            ids = self._page_ids(owner)
            if page_id not in ids:
                raise KeyError(page_id)
            if len(ids) == 1:
                raise ValueError("Không thể xóa trang cuối cùng")
            self._connection.execute("DELETE FROM page_list WHERE owner = ? AND page_id = ?", (owner, page_id))
            ids.remove(page_id)
            self._renumber(owner, ids)

    def get_page(self, workspace_id: str) -> dict[str, object] | None:
        """The owner's first Page View (T25a, T60d): id, title, subtitle, ordered cards; None when never saved."""
        with self._lock:
            row = self._connection.execute(
                "SELECT page_id, title, subtitle, items, updated_at FROM page_list WHERE owner = ? "
                "ORDER BY position, page_id LIMIT 1", (workspace_id,)
            ).fetchone()
        return None if row is None else self._page_dict(row)

    def save_page(self, workspace_id: str, title: str, subtitle: str, items: list[dict[str, object]]) -> None:
        with self._lock, self._connection:
            ids = self._page_ids(workspace_id)
            if not ids:
                self._insert_page(workspace_id, ids, 0, title, subtitle, items)
                return
            self._connection.execute(
                "UPDATE page_list SET title = ?, subtitle = ?, items = ?, updated_at = ? "
                "WHERE owner = ? AND page_id = ?",
                (title, subtitle, json.dumps(items, ensure_ascii=False, separators=(",", ":")), _now(),
                 workspace_id, ids[0]),
            )

    def owns_result(self, workspace_id: str, session_id: str, result_id: str) -> bool:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT 1 FROM results AS r JOIN sessions AS s ON s.id = r.session_id
                WHERE s.workspace_id = ? AND r.session_id = ? AND r.id = ?
                """,
                (workspace_id, session_id, result_id),
            ).fetchone()
        return row is not None

    def is_full(self, session_id: str) -> bool:
        with self._lock:
            self._session_row(session_id)
            count = self._connection.execute(
                "SELECT COUNT(*) FROM results WHERE session_id = ?", (session_id,)
            ).fetchone()[0]
            return int(count) >= self.max_results

    def remaining(self, session_id: str) -> int:
        with self._lock:
            self._session_row(session_id)
            count = self._connection.execute(
                "SELECT COUNT(*) FROM results WHERE session_id = ?", (session_id,)
            ).fetchone()[0]
            return max(0, self.max_results - int(count))

    def add(self, session_id: str, record: dict[str, object]) -> str:
        with self._lock, self._connection:
            session = self._session_row(session_id)
            count = int(self._connection.execute(
                "SELECT COUNT(*) FROM results WHERE session_id = ?", (session_id,)
            ).fetchone()[0])
            if count >= self.max_results:
                raise SessionLimitError(f"Phiên đã đủ {self.max_results} kết quả, hãy tạo phiên mới")
            sequence = int(session["next_id"])
            result_id = f"kq_{sequence}"
            timestamp = _now()
            stored = dict(record)
            stored["id"] = result_id
            created_at = str(stored.get("created_at") or timestamp)
            parent_id = stored.get("parent_id")
            title = str(session["title"])
            if title == "Phiên mới" and stored.get("origin") != "manual" and not self._has_asked(session_id):
                title = _automatic_title(stored.get("question"))
            self._connection.execute(
                """
                INSERT INTO results(session_id, id, seq, parent_id, record, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    result_id,
                    sequence,
                    str(parent_id) if parent_id is not None else None,
                    json.dumps(stored, ensure_ascii=False, separators=(",", ":")),
                    created_at,
                ),
            )
            self._connection.execute(
                "UPDATE sessions SET next_id = ?, title = ?, updated_at = ? WHERE id = ?",
                (sequence + 1, title, timestamp, session_id),
            )
            return result_id

    def list(self, session_id: str) -> list[dict[str, object]]:
        with self._lock:
            self._session_row(session_id)
            rows = self._connection.execute(
                "SELECT record FROM results WHERE session_id = ? ORDER BY seq", (session_id,)
            ).fetchall()
            records = [json.loads(row["record"]) for row in rows]
            return [{key: value for key, value in record.items() if key != "rows"} for record in records]

    def get(self, session_id: str, result_id: str) -> dict[str, object]:
        with self._lock:
            self._session_row(session_id)
            row = self._connection.execute(
                "SELECT record FROM results WHERE session_id = ? AND id = ?", (session_id, result_id)
            ).fetchone()
            if row is None:
                raise KeyError(result_id)
            return json.loads(row["record"])

    def update_fields(self, session_id: str, result_id: str, fields: dict[str, object]) -> None:
        """Merge `fields` into a stored record (T17b: the chart encoding). KeyError when absent."""
        with self._lock, self._connection:
            self._session_row(session_id)
            row = self._connection.execute(
                "SELECT record FROM results WHERE session_id = ? AND id = ?", (session_id, result_id)
            ).fetchone()
            if row is None:
                raise KeyError(result_id)
            record = json.loads(row["record"])
            record.update(fields)
            self._connection.execute(
                "UPDATE results SET record = ? WHERE session_id = ? AND id = ?",
                (json.dumps(record, ensure_ascii=False, separators=(",", ":")), session_id, result_id),
            )

    def delete_result(self, session_id: str, result_id: str) -> bool:
        with self._lock, self._connection:
            self._session_row(session_id)
            cursor = self._connection.execute(
                "DELETE FROM results WHERE session_id = ? AND id = ?", (session_id, result_id)
            )
            return cursor.rowcount > 0

    def _has_asked(self, session_id: str) -> bool:
        """True when the session already holds a result that is not a hand-built chart (T50d)."""
        rows = self._connection.execute("SELECT record FROM results WHERE session_id = ?", (session_id,)).fetchall()
        return any(json.loads(row["record"]).get("origin") != "manual" for row in rows)

    def _session_row(self, session_id: str) -> sqlite3.Row:
        row = self._connection.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            raise KeyError(session_id)
        return row
