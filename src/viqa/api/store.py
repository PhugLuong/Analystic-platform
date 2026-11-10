from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from threading import Lock
from uuid import uuid4


class ResultStore:
    def __init__(self, max_sessions: int = 50, max_results: int = 100):
        self.max_sessions = max_sessions
        self.max_results = max_results
        self._sessions: OrderedDict[str, dict[str, object]] = OrderedDict()
        self._lock = Lock()

    def create_session(self, workspace_id: str = "olist") -> str:
        with self._lock:
            session_id = uuid4().hex
            self._sessions[session_id] = {
                "workspace_id": workspace_id,
                "next_id": 1,
                "records": OrderedDict(),
            }
            while len(self._sessions) > self.max_sessions:
                self._sessions.popitem(last=False)
            return session_id

    def has_session(self, session_id: str) -> bool:
        with self._lock:
            return session_id in self._sessions

    def workspace_of(self, session_id: str) -> str:
        with self._lock:
            return str(self._session(session_id)["workspace_id"])

    def drop_workspace(self, workspace_id: str) -> int:
        with self._lock:
            session_ids = [
                session_id
                for session_id, session in self._sessions.items()
                if session["workspace_id"] == workspace_id
            ]
            for session_id in session_ids:
                del self._sessions[session_id]
            return len(session_ids)

    def add(self, session_id: str, record: dict[str, object]) -> str:
        with self._lock:
            session = self._session(session_id)
            result_id = f"kq_{session['next_id']}"
            session["next_id"] = int(session["next_id"]) + 1
            stored = deepcopy(record)
            stored["id"] = result_id
            records = session["records"]
            assert isinstance(records, OrderedDict)
            records[result_id] = stored
            while len(records) > self.max_results:
                records.popitem(last=False)
            return result_id

    def list(self, session_id: str) -> list[dict[str, object]]:
        with self._lock:
            records = self._records(session_id)
            return [
                {key: deepcopy(value) for key, value in record.items() if key != "rows"}
                for record in records.values()
            ]

    def get(self, session_id: str, result_id: str) -> dict[str, object]:
        with self._lock:
            records = self._records(session_id)
            if result_id not in records:
                raise KeyError(result_id)
            return deepcopy(records[result_id])

    def _session(self, session_id: str) -> dict[str, object]:
        if session_id not in self._sessions:
            raise KeyError(session_id)
        return self._sessions[session_id]

    def _records(self, session_id: str) -> OrderedDict[str, dict[str, object]]:
        records = self._session(session_id)["records"]
        assert isinstance(records, OrderedDict)
        return records
