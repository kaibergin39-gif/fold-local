"""Bundled read-only MCP servers. The client only passes reviewed data over stdio."""

import csv
import re
import sys
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# -I deliberately removes the working directory. Load only Fold's own package.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assistant.office_tools import (
    CompareDocuments, CompareSheets, GroupSheet, ProfileSheet, compare_documents,
    compare_sheets, group_sheet, profile_sheet,
)
from assistant.desk_tools import (
    CalendarGaps, FindProjectPassages, MailSummary, OverlapHours,
    calendar_gaps, find_project_passages, mail_summary, overlap_hours,
)

class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Deadline(Arguments):
    tool: Literal["shift_deadline"]
    start: date
    days: int = Field(ge=-3650, le=3650)

    @model_validator(mode="after")
    def check_range(self):
        if not 16 <= self.start.year <= 9984:
            raise ValueError("Check the year.")
        return self


class Interval(Arguments):
    tool: Literal["count_weekdays"]
    start: date
    end: date

    @model_validator(mode="after")
    def check_range(self):
        if self.end < self.start:
            raise ValueError("End before start.")
        return self


class File(Arguments):
    name: str = Field(min_length=1, max_length=255, pattern=r"^[^/\\\x00-\x1f]+$")
    text: str = Field(min_length=1, max_length=24_000)


class Find(File):
    tool: Literal["find_passages"]
    phrase: str = Field(min_length=1, max_length=128, pattern=r"\S")


class Table(File):
    tool: Literal["summarize_csv"]


class Scan(File):
    tool: Literal["read_scan"]
    page: int = Field(ge=1, le=10_000)


Call = Annotated[
    Deadline | Interval | Find | Table | Scan | CompareDocuments | ProfileSheet |
    GroupSheet | CompareSheets | CalendarGaps | FindProjectPassages | MailSummary | OverlapHours,
    Field(discriminator="tool"),
]


def read_scan(text: str, page: int) -> str:
    """Keep approved OCR text, with original line locations and table columns."""
    return f"Page {page} · {len(text.splitlines()):,} lines · Reviewed OCR\n\n{text}"


def shift_deadline(start: date, days: int) -> str:
    """Move a date by weekdays, excluding the starting date. No holiday calendar."""
    due = start
    step = timedelta(days=1 if days > 0 else -1)
    remaining = abs(days)
    while remaining:
        due += step
        remaining -= due.weekday() < 5
    return (f"{due:%A}, {due.isoformat()}\n"
            f"Moved {days:+d} weekdays from {start.isoformat()}. Holidays are not checked.")


def count_weekdays(start: date, end: date) -> str:
    """Count calendar days and weekdays in an inclusive date range."""
    span = (end - start).days + 1
    weeks, remainder = divmod(span, 7)
    weekdays = 5 * weeks + sum((start.weekday() + i) % 7 < 5 for i in range(remainder))
    return (f"{weekdays:,} weekdays · {span:,} calendar days\n"
            f"{start.isoformat()} through {end.isoformat()}, inclusive. Holidays are not checked.")


def find_passages(text: str, phrase: str) -> str:
    """Locate case-insensitive, literal matches and quote nearby text with line numbers."""
    excerpts = []
    count = 0
    for hit in re.finditer(re.escape(phrase), text, flags=re.IGNORECASE):
        count += 1
        if count <= 8:
            line = text.count("\n", 0, hit.start()) + 1
            snippet = text[max(0, hit.start() - 85):hit.end() + 85].strip()
            excerpts.append(f"Line {line} · {snippet}")
    label = "match" if count == 1 else "matches"
    limit = " · Showing the first eight" if count > 8 else ""
    return "\n\n".join([f"{count} {label} for “{phrase}”{limit}", *excerpts])


def summarize_csv(text: str) -> str:
    """Profile a comma-delimited table. Treat formulas as literal text."""
    try:
        table = csv.reader(StringIO(text, newline=""), strict=True)
        headers = next(table)
        if not 1 <= len(headers) <= 32 or any(len(h) > 80 for h in headers):
            return "Choose a CSV with up to 32 columns and short headings."
        rows = [r for r in table if r]
    except (csv.Error, StopIteration):
        return "Choose a valid comma-separated CSV with a header row."
    if not rows or any(len(row) != len(headers) for row in rows):
        return "Include at least one data row and the same number of columns on each row."
    output = [f"{len(rows):,} data rows · {len(headers):,} columns"]
    for index, name in enumerate(headers):
        cells = [r[index].strip() for r in rows if r[index].strip()]
        missing = len(rows) - len(cells)
        summary = f"{name.strip() or f'Column {index+1}'} · {len(set(cells)):,} distinct · {missing:,} empty"
        # Bounded base-10 values keep sums exact under the default decimal precision.
        if cells and all(re.fullmatch(r"[+-]?[0-9]{1,14}(?:\.[0-9]{1,8})?", c) for c in cells):
            summary += f" · Sum {sum(map(Decimal, cells)):,f}"
        output.append(summary)
    return "\n".join(output)


SERVERS = {
    "dates": (shift_deadline, count_weekdays, overlap_hours, calendar_gaps),
    "documents": (find_passages, summarize_csv, compare_documents, read_scan, find_project_passages, mail_summary),
    "spreadsheets": (profile_sheet, group_sheet, compare_sheets),
}
SERVER_FOR = {fn.__name__: key for key, functions in SERVERS.items() for fn in functions}


if __name__ == "__main__":
    # Launched in isolated mode by the fixed client. No network transport, file
    # paths, tools to execute commands, or extra application state in this process.
    def deny_network(event, args):
        if event in {"socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg",
                     "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}:
            raise PermissionError("MCP tools use only standard input and output.")

    sys.addaudithook(deny_network)
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    group = sys.argv[1]
    server = FastMCP("Fold " + group, log_level="ERROR")
    for tool in SERVERS[group]:
        server.add_tool(tool, structured_output=False,
                        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    server.run(transport="stdio")
