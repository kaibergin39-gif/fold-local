"""Read one selected CSV or XLSX in memory for review before an MCP call."""

import asyncio
import csv
import re
from io import BytesIO, StringIO
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from defusedxml import ElementTree
from fastapi import APIRouter, HTTPException, Request

from .documents import MAX_FILE_BYTES, extract_text
from .office_tools import MAX_CHARS, MAX_COLUMNS, MAX_ROWS, SheetError, parse_table


router = APIRouter(prefix="/api/connectors")
_INVALID = "Could not read this spreadsheet. Save an unlocked XLSX or a UTF-8 CSV."
_WIDE = "Use up to 32 columns and 2,000 rows below the header."
_HIDDEN = "Use a copy without hidden rows or columns, or export the intended range as CSV."


def _xml(book: ZipFile, path: str):
    info = book.getinfo(path)
    if info.file_size > MAX_FILE_BYTES or info.compress_type not in (ZIP_DEFLATED, ZIP_STORED):
        raise SheetError("Choose a smaller workbook or export the selected range as CSV.")
    xml = book.read(info)
    if len(xml) > MAX_FILE_BYTES or xml.count(b"<") > 160_000:
        raise SheetError("Choose a simpler workbook or export the selected range as CSV.")
    return ElementTree.fromstring(xml, forbid_dtd=True)


def _worksheets(book: ZipFile) -> dict[str, str]:
    # Only ordinary worksheet parts within this archive can be selected. Never
    # resolve external relationships, formulas, embedded objects or hyperlinks.
    if len(book.filelist) > 1024 or len(set(book.namelist())) != len(book.filelist):
        raise SheetError(_INVALID)
    rels = _xml(book, "xl/_rels/workbook.xml.rels")
    targets = {}
    for rel in rels:
        target = rel.get("Target", "")
        if rel.get("TargetMode", "Internal") != "Internal" or not rel.get("Type", "").endswith("/worksheet"):
            continue
        if target.startswith("/xl/"):
            target = target[4:]
        if re.fullmatch(r"worksheets/[A-Za-z0-9_-]+\.xml", target):
            targets[rel.attrib["Id"]] = "xl/" + target
    workbook = _xml(book, "xl/workbook.xml")
    sheets = {}
    for entry in workbook.findall("{*}sheets/{*}sheet"):
        if entry.get("state", "visible") != "visible":
            continue
        relation = next((v for k, v in entry.attrib.items() if k.endswith("}id")), None)
        if relation in targets:
            name = entry.attrib["name"]
            if not name or not name.isprintable() or len(name) > 80 or name in sheets:
                raise SheetError(_INVALID)
            sheets[name] = targets[relation]
    if not sheets:
        raise SheetError("Choose an XLSX with at least one visible worksheet.")
    return sheets


def _string(element) -> str:
    # Plain and rich text runs only. Phonetic annotations are not cell values.
    return "".join(t.text or "" for t in (element.findall("{*}t") + element.findall("{*}r/{*}t")))


def _cell(cell, shared: list[str], warnings: set[str]) -> str:
    formula = cell.find("{*}f")
    if formula is not None:
        # Multi-cell array formulas can leave cached values in unmarked cells.
        if formula.get("t") in {"array", "dataTable"} and ":" in formula.get("ref", ""):
            raise SheetError("Choose a copy without multi-cell array formulas or data tables.")
        warnings.add("Formula cells are marked and excluded. Fold never uses cached formula results.")
        return "=[formula omitted]"
    kind = cell.get("t", "n")
    value = cell.findtext("{*}v", "")
    if kind == "s":
        if not value.isdecimal() or int(value) >= len(shared):
            raise SheetError(_INVALID)
        return shared[int(value)]
    if kind == "inlineStr":
        return _string(cell.find("{*}is"))
    if kind == "b":
        return {"1": "TRUE", "0": "FALSE"}[value]
    if kind == "e":
        warnings.add("Cells with Excel errors are marked and excluded.")
        return "=[cell error]"
    if kind not in {"n", "d", "str"}:
        raise SheetError(_INVALID)
    return value


def _extract(book: ZipFile, path: str, warnings: set[str]) -> str:
    shared = []
    if "xl/sharedStrings.xml" in book.namelist():
        shared = [_string(item) for item in _xml(book, "xl/sharedStrings.xml").findall("{*}si")]
    root = _xml(book, path)
    if any(c.get("hidden") in {"1", "true"} for c in root.findall("{*}cols/{*}col")):
        raise SheetError(_HIDDEN)
    output = StringIO(newline="")
    writer = csv.writer(output)
    width = previous = 0
    for row in root.findall("{*}sheetData/{*}row"):
        if row.get("hidden") in {"1", "true"}:
            raise SheetError(_HIDDEN)
        n = int(row.get("r", previous+1))
        if not previous < n <= MAX_ROWS + 1:
            raise SheetError(_WIDE)
        if not previous and n != 1:
            raise SheetError("Move the headings to row 1 and try again.")
        values = []
        for cell in row.findall("{*}c"):
            ref = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]*)", cell.attrib["r"])
            if not ref or int(ref[2]) != n:
                raise SheetError(_INVALID)
            col = 0
            for letter in ref[1]:
                col = col * 26 + ord(letter) - 64
            if col > MAX_COLUMNS or col <= len(values):
                raise SheetError(_WIDE)
            v = _cell(cell, shared, warnings)
            if len(v) > MAX_CHARS:
                raise SheetError("Choose a smaller table with up to 24,000 characters.")
            values.extend([""] * (col-len(values)-1))
            values.append(v)
        while values and values[-1] == "":
            values.pop()
        if n == 1:
            width = len(values)
        if len(values) > width:
            raise SheetError("Every populated column needs a heading in row 1.")
        for _ in range(previous + 1, n):
            writer.writerow([])
        writer.writerow(values + [""] * (width-len(values)))
        if output.tell() > MAX_CHARS:
            raise SheetError("Choose a smaller table with up to 24,000 characters.")
        previous = n
    warnings.add("Review raw values. Excel date, percentage and currency formatting is omitted.")
    return output.getvalue()


def _preview(text: str, warnings: set[str]) -> dict:
    headers, rows = parse_table(text)
    return {"text": text, "headers": headers, "rows": len(rows), "warnings": sorted(warnings)}


def read_sheet(name: str, data: bytes, sheet: str = "") -> dict:
    if not re.fullmatch(r"[^/\\\x00-\x1f]{1,255}", name) or not name.lower().endswith((".xlsx", ".csv")):
        raise SheetError("Choose a CSV or XLSX file.")
    if len(data) > MAX_FILE_BYTES:
        raise SheetError("Choose a file up to 5 MiB.")
    try:
        if name.lower().endswith(".csv"):
            if sheet and sheet != "CSV":
                raise SheetError("Select the CSV table.")
            text = extract_text(name, data)
            return {"name": name, "sheets": ["CSV"], "sheet": "CSV", **_preview(text, set())}
        with ZipFile(BytesIO(data)) as book:
            worksheets = _worksheets(book)
            sheet = sheet or next(iter(worksheets))
            if sheet not in worksheets:
                raise SheetError("Select a visible worksheet in this file.")
            metadata = {"name": name, "sheets": list(worksheets), "sheet": sheet}
            warnings = set()
            try:
                text = _extract(book, worksheets[sheet], warnings)
                return {**metadata, **_preview(text, warnings)}
            except SheetError as exc:
                if len(worksheets) == 1:
                    raise
                # A non-tabular cover page must not prevent selecting another sheet.
                return {**metadata, "text": "", "headers": [], "rows": 0, "warnings": [str(exc)]}
    except SheetError:
        raise
    except Exception:
        raise SheetError(_INVALID) from None


@router.post("/sheets")
async def sheets(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_FILE_BYTES:
            raise HTTPException(413, "Choose a file up to 5 MiB.")
        data.extend(chunk)
    # Keep both the file and worksheet name out of URLs and request logs.
    name = unquote(request.headers.get("x-filename", ""))
    sheet = unquote(request.headers.get("x-sheet", ""))
    try:
        return await asyncio.to_thread(read_sheet, name, bytes(data), sheet)
    except SheetError as exc:
        raise HTTPException(422, str(exc)) from None
