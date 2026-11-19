"""T57a: "does this result answer the question?" matcher, looser than `compare.compare_results` in a fixed, small
set of ways (the rules are written in planning/tasks/T57a.md and must not be tuned to hand labels).

    answer_match(gold, pred, spec) -> AnswerMatch(match, reason)

`spec` comes from the `answer:` block of a case (`AnswerSpec`): which gold columns the question never asked for
(`context_columns`), how many rows the question wants (`rows`: exact | top | prefix | ends) and, where the
question allows two measures, `either`.

Rules (numbers in the task file):
 1. A number matches when |p - g| <= 0.5 * 10^-d (+ 1e-9 relative), d = decimals of the gold's shortest form.
    A cell that `compare_results` accepts (equal after rounding to 2 places) is also accepted (rule 8, monotone).
 2. A prediction column inside [0, 1] matches a gold column inside [0, 100] after * 100.
 3. Only the gold columns that are not context columns are required; extra prediction columns are fine.
 4. Label columns: text meets text equal, or through a one-to-one value translation (a code or 0/1 on the gold
    side, disjoint value sets); a numeric prediction column never meets a text gold column.
 5. Horizontal layout: (a) k gold rows of one label + one number against one prediction row of k numbers;
    (b) a gold with 2+ label columns pivoted by a label column of at most 6 values.
 6. Rows: exact (same set), top (in-order prefix), prefix (common part in order, longer allowed), ends
    (first and last row).
 7. An errored, empty or truncated prediction never matches.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from decimal import Decimal
from numbers import Number
from typing import Any, NamedTuple

from viqa.bench.compare import normalize_value
from viqa.contracts import ExecutionResult

ROW_MODES = ("exact", "top", "prefix", "ends")
MAX_STEPS = 200_000
MAX_LABELS = 6


class AnswerMatch(NamedTuple):
    match: bool
    reason: str


@dataclass(frozen=True)
class AnswerSpec:
    context_columns: tuple[str, ...] = ()
    rows: str = "exact"
    either: tuple[tuple[str, ...], ...] = ()

    @staticmethod
    def from_dict(raw: dict[str, Any] | None) -> AnswerSpec:
        raw = raw or {}
        rows = str(raw.get("rows") or "exact")
        if rows not in ROW_MODES:
            raise ValueError(f"answer.rows không hợp lệ: {rows}")
        either = tuple(tuple(str(name) for name in group) for group in raw.get("either") or [])
        return AnswerSpec(tuple(str(name) for name in raw.get("context_columns") or []), rows, either)


# ---------------------------------------------------------------------------------------------------------------
# Values

_DIGITS = re.compile(r"^\d+$")
_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])(?:-01(?: 00:00:00)?)?$")
_YEAR_START = re.compile(r"^(\d{4})-01-01(?: 00:00:00)?$")
_CODE_NAME = re.compile(r"(^|_)(id|code|ma)$", re.IGNORECASE)


def _cell(value: Any) -> Any:
    """None, float (numbers, kept at full precision) or str (everything else, as `normalize_value` writes it)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return float(int(value))
    if isinstance(value, (Number, Decimal)):
        number = float(value)
        return "NaN" if math.isnan(number) else number
    normalized = normalize_value(value)
    return normalized if isinstance(normalized, str) else str(normalized)


def _decimals(value: float) -> int:
    """Decimals of the shortest form of `value`: 4554.0 -> 0, 7.01 -> 2, 0.917 -> 3 (limited to 0-6)."""
    if math.isinf(value):
        return 0
    exponent = Decimal(repr(float(value))).normalize().as_tuple().exponent
    return max(0, min(6, -int(exponent)))  # type: ignore[arg-type]


def _close(gold: float, pred: float) -> bool:
    tolerance = 0.5 * 10 ** (-_decimals(gold)) + 1e-9 * max(1.0, abs(gold))
    if abs(pred - gold) <= tolerance:
        return True
    return round(pred, 2) == round(gold, 2)  # what compare_results accepts (rule 8)


def _num_equal(gold: float | None, pred: float | None, scale: bool) -> bool:
    if gold is None or pred is None:
        return gold is None and pred is None
    return _close(gold, pred * 100 if scale else pred)


@dataclass
class Col:
    name: str
    cells: list[Any]
    kind: str = "text"  # "num" | "text"
    nums: list[float | None] = field(default_factory=list)
    year: list[float | None] | None = None  # text read as a year (2014-01-01 -> 2014)
    month: list[str | None] | None = None  # text read as YYYY-MM
    code_like: bool = False

    @staticmethod
    def build(name: str, raw: list[Any]) -> Col:
        cells = [_cell(value) for value in raw]
        present = [cell for cell in cells if cell is not None]
        col = Col(name, cells)
        numeric = all(isinstance(cell, float) or (isinstance(cell, str) and _DIGITS.match(cell)) for cell in present)
        if present and numeric:
            col.kind = "num"
            col.nums = [None if cell is None else float(cell) for cell in cells]
            col.code_like = all(value is None or value == int(value) for value in col.nums) and (
                {value for value in col.nums if value is not None} <= {0.0, 1.0} or bool(_CODE_NAME.search(name)))
        elif present and all(isinstance(cell, str) for cell in present):
            if all(_YEAR_START.match(cell) for cell in present):
                col.year = [None if cell is None else float(int(cell[:4])) for cell in cells]
            if all(_MONTH.match(cell) for cell in present):
                col.month = [None if cell is None else cell[:7] for cell in cells]
        return col


@dataclass
class Table:
    names: list[str]
    rows: list[tuple[Any, ...]]

    def col(self, index: int) -> Col:
        return Col.build(self.names[index], [row[index] for row in self.rows])


def _table(result: ExecutionResult) -> Table:
    return Table(list(result.columns), [tuple(_cell(value) for value in row) for row in result.rows])


# ---------------------------------------------------------------------------------------------------------------
# Column pairs

@dataclass
class Pair:
    gold: int
    pred: int
    mode: str  # "num" | "scale" | "eq" | "map"
    gvals: list[Any]
    pvals: list[Any]
    tag: str = ""


def _scale_ok(gold: Col, pred: Col) -> bool:
    g = [v for v in gold.nums if v is not None]
    p = [v for v in pred.nums if v is not None]
    return bool(g and p) and all(0 <= v <= 100 for v in g) and all(0 <= v <= 1 for v in p)


def _options(gi: int, pi: int, gold: Col, pred: Col) -> list[Pair]:
    found: list[Pair] = []
    if gold.kind == "num":
        if pred.kind == "num":
            found.append(Pair(gi, pi, "num", gold.nums, pred.nums))
            if _scale_ok(gold, pred):
                found.append(Pair(gi, pi, "scale", gold.nums, pred.nums, "thang %"))
        elif pred.year is not None:
            found.append(Pair(gi, pi, "num", gold.nums, pred.year, "năm"))
        if gold.code_like and pred.kind == "text":
            present_g = {c for c in gold.cells if c is not None}
            present_p = {c for c in pred.cells if c is not None}
            if present_p and not present_g & present_p:
                found.append(Pair(gi, pi, "map", gold.cells, pred.cells, "nhãn"))
        return found
    if pred.kind == "num":  # never a number against a text gold column (rule 4)
        return found
    found.append(Pair(gi, pi, "eq", gold.cells, pred.cells))
    if gold.month is not None and pred.month is not None:
        found.append(Pair(gi, pi, "eq", gold.month, pred.month, "tháng"))
    present_g = {c for c in gold.cells if c is not None}
    present_p = {c for c in pred.cells if c is not None}
    if present_p and not present_g & present_p:
        found.append(Pair(gi, pi, "map", gold.cells, pred.cells, "nhãn"))
    return found


class _Budget:
    def __init__(self) -> None:
        self.steps = 0

    def tick(self) -> bool:
        self.steps += 1
        return self.steps <= MAX_STEPS


def _cell_ok(pair: Pair, g: int, p: int, forward: dict[Any, Any], backward: dict[Any, Any]) -> list[Any] | None:
    """None when the cells disagree; otherwise the keys newly added to the translation (to undo)."""
    gv, pv = pair.gvals[g], pair.pvals[p]
    if pair.mode in ("num", "scale"):
        return [] if _num_equal(gv, pv, pair.mode == "scale") else None
    if pair.mode == "eq":
        return [] if gv == pv else None
    if gv is None or pv is None:
        return [] if gv is None and pv is None else None
    key = (id(pair), gv)
    back = (id(pair), pv)
    if key in forward:
        return [] if forward[key] == pv else None
    if back in backward:
        return None
    forward[key] = pv
    backward[back] = gv
    return [(key, back)]


def _undo(added: list[Any], forward: dict[Any, Any], backward: dict[Any, Any]) -> None:
    for key, back in added:
        forward.pop(key, None)
        backward.pop(back, None)


def _assign_rows(
    pairs: list[Pair], grows: list[int], prows: list[int], ordered: bool, budget: _Budget
) -> list[int] | None:
    """Bijection grows[i] -> prows[σ(i)]; positional when `ordered`."""
    if len(grows) != len(prows):
        return None
    forward: dict[Any, Any] = {}
    backward: dict[Any, Any] = {}
    if ordered:
        result = []
        for g, p in zip(grows, prows, strict=True):
            for pair in pairs:
                added = _cell_ok(pair, g, p, forward, backward)
                if added is None:
                    return None
            result.append(p)
        return result
    static = [pair for pair in pairs if pair.mode != "map"]
    candidates = [[p for p in prows if all(_cell_ok(pair, g, p, forward, backward) is not None for pair in static)]
                  for g in grows]
    order = sorted(range(len(grows)), key=lambda i: len(candidates[i]))
    if any(not candidates[i] for i in order):
        return None
    chosen: dict[int, int] = {}
    used: set[int] = set()

    def place(depth: int) -> bool:
        if depth == len(order):
            return True
        i = order[depth]
        for p in candidates[i]:
            if p in used or not budget.tick():
                continue
            added: list[Any] = []
            ok = True
            for pair in pairs:
                got = _cell_ok(pair, grows[i], p, forward, backward)
                if got is None:
                    ok = False
                    break
                added += got
            if ok:
                used.add(p)
                chosen[i] = p
                if place(depth + 1):
                    return True
                used.discard(p)
                chosen.pop(i, None)
            _undo(added, forward, backward)
        return False

    if place(0):
        return [chosen[i] for i in range(len(grows))]
    return None


def _tags(pairs: list[Pair], grows: list[int], assignment: list[int]) -> list[str]:
    tags = [pair.tag for pair in pairs if pair.tag]
    rounded = False
    for pair in pairs:
        if pair.mode in ("num", "scale"):
            for g, p in zip(grows, assignment, strict=True):
                gv, pv = pair.gvals[g], pair.pvals[p]
                if gv is None or pv is None:
                    continue
                shown = pv * 100 if pair.mode == "scale" else pv
                if abs(shown - gv) > 1e-9 * max(1, abs(gv)):
                    rounded = True
    return (["làm tròn"] if rounded else []) + tags


# ---------------------------------------------------------------------------------------------------------------
# Core: normal (vertical) comparison

def _core(gold: Table, required: list[int], pred: Table, mode: str, budget: _Budget) -> tuple[bool, list[str]]:
    n_g, n_p = len(gold.rows), len(pred.rows)
    if n_p == 0 or len(pred.names) < len(required):
        return False, []
    if mode == "exact" and n_g != n_p:
        return False, []
    gcols = {index: gold.col(index) for index in required}
    pcols = [pred.col(index) for index in range(len(pred.names))]
    chosen: list[Pair] = []
    used: set[int] = set()

    def rows_stage() -> list[str] | None:
        pairs = list(chosen)
        everything = list(range(n_g))
        pall = list(range(n_p))
        attempts: list[tuple[list[int], list[int], bool, list[str]]] = []
        if mode == "exact":
            attempts.append((everything, pall, False, []))
        elif mode == "top":
            if n_p <= n_g:
                attempts.append((everything[:n_p], pall, True, ["dòng đầu"] if n_p < n_g else []))
            if n_p == n_g:
                attempts.append((everything, pall, False, []))
        elif mode == "prefix":
            if n_p >= min(2, n_g):
                common = min(n_p, n_g)
                attempts.append((everything[:common], pall[:common], True, ["danh sách đầu"] if n_p != n_g else []))
        elif mode == "ends":
            if n_p == n_g:
                attempts.append((everything, pall, False, []))
            if n_p == 2 and n_g >= 2:
                for order in (pall, pall[::-1]):
                    attempts.append(([0, n_g - 1], order, True, ["đầu cuối"]))
        for grows, prows, ordered, extra in attempts:
            assignment = _assign_rows(pairs, grows, prows, ordered, budget)
            if assignment is not None:
                return extra + _tags(pairs, grows, assignment)
        return None

    found: list[list[str]] = []

    def search(depth: int) -> bool:
        if depth == len(required):
            reasons = rows_stage()
            if reasons is not None:
                found.append(reasons)
                return True
            return False
        gi = required[depth]
        for pi, pcol in enumerate(pcols):
            if pi in used:
                continue
            for option in _options(gi, pi, gcols[gi], pcol):
                if not budget.tick():
                    return False
                chosen.append(option)
                used.add(pi)
                if search(depth + 1):
                    return True
                used.discard(pi)
                chosen.pop()
        return False

    if search(0):
        return True, found[0]
    return False, []


# ---------------------------------------------------------------------------------------------------------------
# Horizontal layouts (rule 5)

def _horizontal(gold: Table, required: list[int], pred: Table, grows: list[int]) -> bool:
    """5a: gold = one label + one number column over k >= 2 rows; pred = one row with >= k numbers."""
    if len(required) != 2 or len(grows) < 2 or len(pred.rows) != 1:
        return False
    cols = [gold.col(index) for index in required]
    number = next((col for col in reversed(cols) if col.kind == "num"), None)
    if number is None:
        return False
    wanted = [number.nums[row] for row in grows]
    if any(value is None for value in wanted):
        return False
    pred_cols = [pred.col(index) for index in range(len(pred.names))]
    values = [col.nums[0] for col in pred_cols if col.kind == "num" and col.nums[0] is not None]
    if len(values) < len(wanted):
        return False
    for scale in (False, True):
        if scale and not (all(0 <= v <= 100 for v in wanted) and all(0 <= v <= 1 for v in values)):
            continue
        used: set[int] = set()

        def place(depth: int, scale: bool = scale, used: set[int] = used) -> bool:
            if depth == len(wanted):
                return True
            for index, value in enumerate(values):
                if index in used or not _num_equal(wanted[depth], value, scale):
                    continue
                used.add(index)
                if place(depth + 1):
                    return True
                used.discard(index)
            return False

        if place(0):
            return True
    return False


def _pivots(gold: Table, required: list[int]) -> list[Table]:
    """5b: gold with one required number column and 2+ label columns -> pivot by each label column of <= 6 values."""
    cols = {index: gold.col(index) for index in required}
    numbers = [index for index in required if cols[index].kind == "num" and not cols[index].code_like]
    if len(numbers) != 1:
        return []
    value_index = numbers[0]
    labels = [index for index in required if index != value_index]
    if len(labels) < 2:
        return []
    tables = []
    for pivot in labels:
        values = sorted({gold_row[pivot] for gold_row in gold.rows}, key=str)
        if not 2 <= len(values) <= MAX_LABELS:
            continue
        keys = [index for index in labels if index != pivot]
        grouped: dict[tuple[Any, ...], dict[Any, Any]] = {}
        for row in gold.rows:
            grouped.setdefault(tuple(row[i] for i in keys), {})[row[pivot]] = row[value_index]
        rows = [(*key, *(cells.get(value) for value in values)) for key, cells in grouped.items()]
        names = [gold.names[i] for i in keys] + [f"{gold.names[value_index]}[{value}]" for value in values]
        tables.append(Table(names, rows))
    return tables


# ---------------------------------------------------------------------------------------------------------------
# Entry point

def _required(spec: AnswerSpec, gold: Table) -> list[list[int]]:
    names = gold.names
    context = set(spec.context_columns)
    grouped = {name for group in spec.either for name in group}
    base = [i for i, name in enumerate(names) if name not in context and name not in grouped]
    if not spec.either:
        return [base]
    return [sorted(base + [i for i, name in enumerate(names) if name in group]) for group in spec.either]


def answer_match(gold: ExecutionResult, pred: ExecutionResult | None, spec: AnswerSpec | None = None) -> AnswerMatch:
    spec = spec or AnswerSpec()
    if pred is None:
        return AnswerMatch(False, "Không có kết quả dự đoán")
    if pred.error:
        return AnswerMatch(False, f"Kết quả dự đoán có lỗi: {pred.error}")
    if pred.truncated:
        return AnswerMatch(False, "Kết quả dự đoán bị cắt")
    if not pred.rows or not pred.columns:
        return AnswerMatch(False, "Kết quả dự đoán rỗng")
    gold_table, pred_table = _table(gold), _table(pred)
    budget = _Budget()
    n_g = len(gold_table.rows)
    for required in _required(spec, gold_table):
        if not required:
            continue
        ok, tags = _core(gold_table, required, pred_table, spec.rows, budget)
        if ok:
            if len(required) < len(gold_table.names):
                tags = [*tags, "cột phụ"]
            return AnswerMatch(True, ", ".join(dict.fromkeys(tags)) or "trùng")
        if spec.rows in ("exact", "ends"):
            grows = list(range(n_g)) if spec.rows == "exact" else [0, n_g - 1]
            if _horizontal(gold_table, required, pred_table, grows):
                return AnswerMatch(True, "ngang")
        if spec.rows == "exact":
            for pivoted in _pivots(gold_table, required):
                ok, tags = _core(pivoted, list(range(len(pivoted.names))), pred_table, "exact", budget)
                if ok:
                    return AnswerMatch(True, ", ".join(dict.fromkeys(["ngang", *tags])))
    return AnswerMatch(False, "Kết quả không trả lời đúng câu hỏi")
