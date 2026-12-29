"""Small, deterministic MCP operations on reviewed text, never on local file paths."""

import csv
import re
from collections import defaultdict
from decimal import Decimal
from difflib import SequenceMatcher
from io import StringIO
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


MAX_ROWS = 2_000
MAX_COLUMNS = 32
MAX_CHARS = 24_000
Name = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[^/\\\x00-\x1f]+$")]
Text = Annotated[str, Field(min_length=1, max_length=MAX_CHARS)]
Label = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")]


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    name: Name
    text: Text


class ProfileSheet(Source):
    tool: Literal["profile_sheet"]
    sheet: Label


class Columns(Source):
    sheet: Label
    key: Label
    value: Label


class GroupSheet(Columns):
    tool: Literal["group_sheet"]


class CompareSheets(Columns):
    tool: Literal["compare_sheets"]
    other_name: Name
    other_text: Text
    other_sheet: Label


class CompareDocuments(Source):
    tool: Literal["compare_documents"]
    other_name: Name
    other_text: Text


class SheetError(ValueError):
    """Messages contain only public limits and coordinates, never private cell contents."""


def parse_table(text: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """Use logical CSV record numbers, including blank rows, to preserve worksheet references."""
    if len(text) > MAX_CHARS:
        raise SheetError("Choose a smaller table with up to 24,000 characters.")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        raise SheetError("Remove binary data or control characters from the table.")
    reader = csv.reader(StringIO(text, newline=""), strict=True)
    try:
        labels = [v.strip() for v in next(reader)]
        if not 1 <= len(labels) <= MAX_COLUMNS or any(
            not label or len(label) > 80 or not label.isprintable() or label.startswith("=") for label in labels
        ):
            raise SheetError("Use row 1 for 1–32 short text headings, one per column.")
        if len(set(label.casefold() for label in labels)) != len(labels):
            raise SheetError("Give each column a unique heading in row 1.")
        rows = []
        for n, values in enumerate(reader, 2):
            if n > MAX_ROWS + 1:
                raise SheetError("Choose up to 2,000 data rows below the header.")
            if not any(v.strip() for v in values):
                continue
            if len(values) != len(labels):
                raise SheetError(f"Check row {n}. Each row needs the same number of columns as row 1.")
            rows.append((n, [v.strip() for v in values]))
    except (csv.Error, StopIteration):
        raise SheetError("Choose a comma-separated table with a header row.") from None
    if not rows:
        raise SheetError("Include at least one data row below the headings.")
    return labels, rows


def _column(i: int) -> str:
    # The 32-column input limit puts the last supported column at AF.
    return ("A" if i >= 26 else "") + chr(65 + i % 26)


def _report(title: str, entries: list[str]) -> str:
    length = len(title)
    for i, line in enumerate(entries):
        length += len(line) + 1
        if length > 8100:
            return "\n".join([title, *entries[:i], f"… {len(entries)-i:,} more entries omitted."])
    return "\n".join([title, *entries])


# At most 2,000 amounts per sheet, with up to 14 whole and 8 fractional digits.
# Their sum and the difference of two sums fit the default Decimal precision.
_AMOUNT = re.compile(r"[+-]?[0-9]{1,14}(?:\.[0-9]{1,8})?")
_TOTAL_ROWS = {"total", "subtotal", "grand total", "sub-total", "sub total"}


def _currency(labels, rows) -> str:
    columns = [i for i, h in enumerate(labels) if h.casefold() in {"currency", "currency code", "ccy"}]
    if not columns:
        return ""
    units = {r[i].upper() for i in columns for _, r in rows}
    if len(units) != 1 or not re.fullmatch(r"[A-Z]{3}|[$£€¥]", next(iter(units))):
        raise SheetError("Use one currency code throughout the table. No totals calculated.")
    return units.pop()


def profile_sheet(text: str, sheet: str) -> str:
    """Profile one reviewed sheet, summing only complete numeric columns without formulas."""
    try:
        labels, rows = parse_table(text)
    except SheetError as exc:
        return str(exc)
    title = f"{sheet} · {len(rows):,} data rows · {len(labels)} columns"
    try:
        unit = _currency(labels, rows)
        can_sum = True
        if unit:
            title += f" · {unit}"
    except SheetError as exc:
        title += f"\n{exc}"
        can_sum = False
    if any(v.casefold() in _TOTAL_ROWS for _, row in rows for v in row):
        title += "\nPossible total row detected. Remove summary rows to calculate totals."
        can_sum = False
    entries = []
    for i, label in enumerate(labels):
        cells = [r[i] for _, r in rows if r[i]]
        col = _column(i)
        summary = (f"{col}2:{col}{rows[-1][0]} · {label} · {len(set(cells)):,} distinct"
                   f" · {len(rows)-len(cells):,} empty")
        if any(c.startswith("=") for c in cells):
            summary += " · Contains formulas, no sum"
        elif can_sum and len(cells) == len(rows) and all(_AMOUNT.fullmatch(c) for c in cells):
            numbers = list(map(Decimal, cells))
            summary += f" · Sum {sum(numbers):,f} · Min {min(numbers):,f} · Max {max(numbers):,f}"
        entries.append(summary)
    return _report(title, entries)


def _amounts(text: str, key: str, value: str, *, unique: bool):
    labels, rows = parse_table(text)
    if key == value or key not in labels or value not in labels:
        raise SheetError("Select two different column headings present in every sheet.")
    k, v = labels.index(key), labels.index(value)
    units = _currency(labels, rows)
    groups = defaultdict(list)
    col = _column(v)
    for n, row in rows:
        item, amount = row[k], row[v]
        if not item or not item.isprintable() or item.startswith("=") or len(item) > 120:
            raise SheetError(f"Use a short, non-empty, literal key in {_column(k)}{n}.")
        if item.casefold() in _TOTAL_ROWS:
            raise SheetError(f"Remove the total row {n} before calculating to avoid double counting.")
        if unique and item in groups:
            raise SheetError(f"Duplicate key in rows {groups[item][0][0]} and {n}. "
                             "Use unique item IDs or group the data first.")
        if not _AMOUNT.fullmatch(amount):
            raise SheetError(f"Check {col}{n}. Use plain decimal numbers with up to 14 whole and 8 "
                             "fractional digits. Blanks, formulas and currency symbols cannot be summed.")
        groups[item].append((n, Decimal(amount)))
    return col, units, groups


def group_sheet(text: str, sheet: str, key: str, value: str) -> str:
    """Sum a decimal column by label with references to the original cells."""
    try:
        col, units, groups = _amounts(text, key, value, unique=False)
    except SheetError as exc:
        return str(exc)
    total = Decimal(0)
    entries = []
    for item, items in groups.items():
        amount = sum(x for _, x in items)
        total += amount
        refs = ", ".join(f"{col}{n}" for n, _ in items[:8])
        if len(items) > 8:
            refs += f" and {len(items)-8} more"
        entries.append(f"{item} · {amount:,f} · {refs}")
    title = f"{sheet} · {value} by {key} · {len(groups):,} groups\nTotal {total:,f} {units}".rstrip()
    return _report(title, entries)


def compare_sheets(text: str, sheet: str, other_text: str, other_sheet: str, key: str, value: str) -> str:
    """Compare exact keys and decimal amounts across two reviewed sheets, in selection order."""
    side = "Earlier"
    try:
        a, unit, before = _amounts(text, key, value, unique=True)
        side = "Revised"
        b, other_unit, after = _amounts(other_text, key, value, unique=True)
    except SheetError as exc:
        return f"{side} sheet · {exc}"
    if unit != other_unit:
        return "Currency codes differ or one is missing. No comparison calculated."
    changes = []
    for item in dict.fromkeys([*before, *after]):
        old = before.get(item)
        new = after.get(item)
        x = old[0][1] if old else Decimal(0)
        y = new[0][1] if new else Decimal(0)
        if old and new and x == y:
            continue
        left = f"{a}{old[0][0]} {x:,f}" if old else "Added"
        right = f"{b}{new[0][0]} {y:,f}" if new else "Removed"
        changes.append((abs(y-x), f"{item} · {left} → {right} · {y-x:+,f}"))
    old_total = sum(v[0][1] for v in before.values())
    new_total = sum(v[0][1] for v in after.values())
    delta = new_total - old_total
    pct = f" ({delta / old_total:+.2%})" if old_total > 0 else ""
    title = (f"{value} by {key} · Net change {delta:+,f}{pct} {unit}".rstrip()
             + f"\nEarlier · {sheet} · {old_total:,f} → Revised · {other_sheet} · {new_total:,f}"
             + f"\n{len(changes):,} changed, added or removed · {len(before.keys() | after.keys())-len(changes):,} unchanged")
    return _report(title, [line for _, line in sorted(changes, key=lambda x: -x[0])])


def _excerpt(label: str, lines: list[str], start: int, end: int, offset: int) -> str:
    where = f"line {start+1}" if end == start+1 else f"lines {start+1}–{end}"
    text = "\n".join(lines[start:end])
    # Show the location of the first differing character even inside a long paragraph.
    offset = max(0, min(len(text)-480, offset-100))
    clip = ("…" if offset else "") + text[offset:offset+480] + ("…" if offset+480 < len(text) else "")
    return f"{label} · {where}  “{clip}”"


def compare_documents(text: str, other_text: str) -> str:
    """Quote changed passages with line numbers from the two extracted texts."""
    a, b = text.splitlines(), other_text.splitlines()
    if a == b:
        return "No differences in the extracted text. Images, formatting and unextracted content were not compared."
    if max(len(a), len(b)) > 3000:
        return "Choose shorter extracts with up to 3,000 lines each."
    changes = []
    for op, i, j, k, stop in SequenceMatcher(None, a, b).get_opcodes():
        if op == "equal":
            continue
        offset = 0
        if op == "replace":
            for left, right in zip(a[i], b[k]):
                if left != right:
                    break
                offset += 1
        parts = [{"replace": "Changed", "delete": "Removed", "insert": "Added"}[op]]
        if i < j:
            parts.append(_excerpt("Earlier", a, i, j, offset))
        if k < stop:
            parts.append(_excerpt("Revised", b, k, stop, offset))
        changes.append("\n".join(parts))
    title = (f"{len(changes)} changed passage{'s' if len(changes) != 1 else ''} in the extracted text. "
             "Line numbers refer to each extract. Images and formatting were not compared.")
    return _report(title, ["\n" + change for change in changes])
