"""Offline fixtures for sheet selection, arithmetic, change tracking and MCP approvals."""

import unittest
from io import BytesIO
from unittest.mock import patch
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

import httpx2
from fastapi import FastAPI

from assistant import connectors, sheet_api
from assistant.documents import MAX_FILE_BYTES
from assistant.office_tools import compare_documents, compare_sheets, group_sheet, profile_sheet
from assistant.sheet_api import SheetError, read_sheet


MARCH = "Item,Cost\nDesks,3200\nChairs,1400\nDelivery,200"
APRIL = "Cost,Item\n480,Delivery\n3200,Desks\n1660,Chairs"
TAB = "c" * 32
BASE = {"name": "First.csv", "text": MARCH, "sheet": "CSV"}
COLUMNS = dict(key="Item", value="Cost")
PAIR = dict(tool="compare_sheets", **BASE, **COLUMNS, other_name="Second.csv", other_text=APRIL, other_sheet="CSV")


def workbook(*, invalid_first=False, prolog="", target="worksheets/s2.xml", hidden=False, content=None):
    """Two selectable sheets, a hidden tab, a skipped row, both forms of strings and a formula."""
    buf = BytesIO()
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with ZipFile(buf, "w", ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", f'{prolog}<workbook xmlns:r="{rel}"><sheets>'
                   '<sheet name="Cover" r:id="r1"/><sheet name="Résumé" r:id="r2"/>'
                   '<sheet name="Secret" state="veryHidden" r:id="r3"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", "<Relationships>" + "".join(
            f'<Relationship Id="r{i}" Type="{rel}/worksheet" Target="{path}"/>'
            for i, path in enumerate(["/xl/worksheets/s1.xml", target, "worksheets/s3.xml"], 1)
        ) + "</Relationships>")
        z.writestr("xl/sharedStrings.xml", "<sst><si><r><t>It</t></r><r><t>em</t></r></si>"
                   "<si><t>Chairs, blue</t></si><si><t>Confidential</t></si></sst>")
        z.writestr("xl/worksheets/s1.xml", '<worksheet><sheetData><row r="1">'
                   '<c r="A1" t="inlineStr"><is><t>Cover</t></is></c></row>'
                   + ('' if invalid_first else '<row r="2"><c r="A2"><v>9</v></c></row>')
                   + '</sheetData></worksheet>')
        z.writestr("xl/worksheets/s2.xml", content or (
            '<worksheet><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c>'
            '<c r="B1" t="inlineStr"><is><t>Cost</t></is></c>'
            '<c r="C1" t="str"><v>Other</v></c></row>'
            f'<row r="3" hidden="{int(hidden)}"><c r="A3" t="s"><v>1</v></c>'
            '<c r="B3"><v>12.75</v></c><c r="C3"><f>PRIVATE()</f><v>9999</v></c>'
            '</row></sheetData></worksheet>'
        ))
        z.writestr("xl/worksheets/s3.xml", "unrelated hidden content")
    return buf.getvalue()


class WorksheetTests(unittest.TestCase):
    def test_select_visible_sheet_without_other_content_or_cached_formulas(self):
        data = workbook(invalid_first=True)
        cover = read_sheet("March.xlsx", data)
        self.assertEqual(cover["text"], "")
        self.assertTrue(cover["warnings"])
        self.assertEqual(cover["sheets"], ["Cover", "Résumé"])
        result = read_sheet("March.xlsx", data, "Résumé")
        self.assertEqual(result["headers"], ["Item", "Cost", "Other"])
        self.assertEqual(result["rows"], 1)
        for hidden in ["PRIVATE", "9999", "Confidential", "Secret"]:
            self.assertNotIn(hidden, str(result))
        self.assertIn("formula omitted", result["text"])
        self.assertIn("Chairs, blue · 12.75 · B3", group_sheet(result["text"], "Résumé", "Item", "Cost"))
        self.assertIn("Check C3", group_sheet(result["text"], "Résumé", "Item", "Other"))
        with self.assertRaises(SheetError):
            read_sheet("March.xlsx", data, "Secret")

    def test_reject_unsafe_and_malformed_files_without_reflecting_input(self):
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network")):
            for name, data, sheet in [
                ("../Private.csv", MARCH.encode(), ""), ("Private.xlsm", workbook(), ""),
                ("Private.csv", b"Private,PRIVATE\n1,2", ""), ("Private.csv", b"\xff", ""),
                ("Private.xlsx", b"Private", ""),
                ("Private.xlsx", workbook(prolog='<!DOCTYPE root [<!ENTITY x "Private">]>'), ""),
                ("Private.xlsx", workbook(target="https://invalid.example/Private"), "Résumé"),
                ("Private.xlsx", workbook(target="../Private"), "Résumé"),
                ("Private.csv", b"a\n" * 2002, ""), ("Private.csv", b"x\n" + b"a"*24000, ""),
            ]:
                with self.subTest(name=name, sheet=sheet), self.assertRaises(SheetError) as err:
                    read_sheet(name, data, sheet)
                self.assertNotIn("Private", str(err.exception))
        self.assertEqual(read_sheet("a.xlsx", workbook(hidden=True), "Résumé")["text"], "")
        array = workbook(content='<worksheet><sheetData><row r="1"><c r="A1">'
                                 '<f t="array" ref="A1:A2">PRIVATE</f></c></row></sheetData></worksheet>')
        self.assertEqual(read_sheet("a.xlsx", array, "Résumé")["text"], "")
        compressed = workbook(content=" " * (MAX_FILE_BYTES+1))
        self.assertLess(len(compressed), 10_000)
        self.assertEqual(read_sheet("a.xlsx", compressed, "Résumé")["text"], "")

    def test_review_csv_and_profile_bounds(self):
        table = read_sheet("table.CSV", "Header,Price,Other\na,0.10,\nb,0.20,=FOO()".encode("utf-16"))
        result = profile_sheet(table["text"], table["sheet"])
        self.assertIn("B2:B3 · Price · 2 distinct · 0 empty · Sum 0.30 · Min 0.10 · Max 0.20", result)
        self.assertIn("Contains formulas", result)
        self.assertNotIn("FOO", result)

    def test_group_sum_and_refuse_partial_calculations(self):
        output = group_sheet("ID,Cost\nx,0.10\n\nx,0.20\ny,-1", "Quote", "ID", "Cost")
        self.assertIn("Total -0.70", output)
        self.assertIn("x · 0.30 · B2, B4", output)
        for broken in ["", "=BAD()", "€5", "1.123456789", "nan", "1e10", "0;2", "11,12"]:
            self.assertNotIn("Total", group_sheet(f"ID,Cost\nx,1\ny,{broken}", "Quote", "ID", "Cost"))
        self.assertIn("Remove the total", group_sheet("ID,Cost\nx,1\nTotal,1", "Quote", "ID", "Cost"))
        self.assertNotIn("Sum", profile_sheet("ID,Cost\nx,1\nTotal,1", "Quote"))

    def test_comparison_uses_keys_and_headers_not_order(self):
        result = compare_sheets(MARCH, "March", APRIL, "April", **COLUMNS)
        self.assertIn("Net change +540 (+11.25%)", result)
        self.assertIn("Delivery · B4 200 → A2 480 · +280", result)
        self.assertIn("Chairs · B3 1,400 → A4 1,660 · +260", result)
        self.assertIn("1 unchanged", result)
        result = compare_sheets("Item,Cost\na,0", "Q1", "Item,Cost\nb,5", "Q2", **COLUMNS)
        self.assertIn("Removed", result)
        self.assertIn("Added", result)
        self.assertNotIn("%", result)

    def test_duplicate_keys_currencies_and_missing_columns(self):
        duplicate = APRIL + "\n90,Delivery"
        self.assertIn("Duplicate key", compare_sheets(MARCH, "A", duplicate, "B", **COLUMNS))
        self.assertIn("different column", group_sheet(MARCH, "A", "Item", "Item"))
        self.assertIn("different column", group_sheet(MARCH, "A", "Item", "Price"))
        mixed = "Item,Cost,Currency\nA,1,USD\nB,2,EUR"
        self.assertIn("No totals", group_sheet(mixed, "A", **COLUMNS))
        self.assertNotIn("Sum", profile_sheet(mixed, "A"))
        self.assertIn("Currency codes differ", compare_sheets(
            mixed.replace("USD", "EUR"), "A", mixed.replace("EUR", "USD"), "B", **COLUMNS,
        ))

    def test_large_outputs_are_bounded_and_marked(self):
        rows = "Item,Cost\n" + "".join(f"{n},1\n" for n in range(1500))
        result = group_sheet(rows, "Sheet", **COLUMNS)
        self.assertIn("Total 1,500", result)
        self.assertIn("omitted", result)
        self.assertLessEqual(len(result), 8192)

    def test_exact_document_changes_and_excerpts(self):
        result = compare_documents("Title\nDay 1\nFooter", "Title\nDay 2\nFooter\nNotes")
        self.assertIn("Earlier · line 2  “Day 1”", result)
        self.assertIn("Revised · line 2  “Day 2”", result)
        self.assertIn("Added\nRevised · line 4", result)
        self.assertIn("Removed", compare_documents("A\nB", "A"))
        self.assertIn("No differences", compare_documents("A\r\nB", "A\nB"))
        result = compare_documents("a"*12000+"May", "a"*12000+"June")
        self.assertIn("May", result)
        self.assertIn("June", result)
        self.assertLess(len(result), 1200)


class OfficeApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(sheet_api.router)
        app.include_router(connectors.router)
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), trust_env=False, base_url="http://127.0.0.1/api/connectors/",
        ))

    async def test_in_memory_sheet_review_and_limits(self):
        r = await self.client.post("sheets", content=workbook(), headers={
            "x-filename": quote("Devis.xlsx"), "x-sheet": quote("Résumé"),
        })
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["rows"], 1)
        r = await self.client.post("sheets", content=b"Private", headers={"x-filename": "Private.xlsx"})
        self.assertEqual(r.status_code, 422)
        self.assertNotIn("Private", r.text)
        r = await self.client.post("sheets", content=b"x"*(MAX_FILE_BYTES+1), headers={"x-filename": "a.csv"})
        self.assertEqual(r.status_code, 413)

    async def test_stdio_tools_and_scoped_comparison_grants(self):
        async def submit(path, call, **extra):
            return await self.client.post(path, json={"tab": TAB, "call": call, **extra})

        docs = dict(tool="compare_documents", name="a.txt", text="Hello", other_name="b.txt", other_text="Goodbye")
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network")):
            for call, expected in [
                ({"tool": "profile_sheet", **BASE}, "Sum 4,800"),
                ({"tool": "group_sheet", **BASE, **COLUMNS}, "Total 4,800"),
                (docs, "Goodbye"), (PAIR, "Net change +540"),
            ]:
                review = await submit("review", call)
                run = await submit("run", call, ticket=review.json()["ticket"], decision="remember")
                self.assertEqual(run.status_code, 200, run.text)
                self.assertIn(expected, run.json()["result"])
        self.assertTrue((await submit("review", PAIR)).json()["granted"])
        for field in ("other_text", "other_sheet", "other_name", "key", "value"):
            edited = await submit("review", {**PAIR, field: "Changed"})
            self.assertFalse(edited.json()["granted"])
        review = await submit("review", PAIR)
        changed = await submit("run", {**PAIR, "other_text": MARCH}, ticket=review.json()["ticket"], decision="once")
        self.assertEqual(changed.status_code, 403)
        snapshot = await self.client.post("status", json={"tab": TAB})
        for private in ["First.csv", "Second.csv", "Desks", "Goodbye"]:
            self.assertNotIn(private, snapshot.text)
