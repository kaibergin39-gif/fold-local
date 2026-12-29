"""One-page Vision integration on generated images only. No account or model required."""

import asyncio
import base64
import platform
import sys
import unittest
from io import BytesIO
from unittest.mock import patch

import httpx2
from fastapi import FastAPI
from PIL import Image, ImageDraw, ImageFont

from assistant import scan


def _image(title="Furniture quote - April", table=True):
    image = Image.new("RGB", (1300, 980), "white")
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 46)
    draw = ImageDraw.Draw(image)
    draw.text((35, 35), title, font=font, fill="black")
    if table:
        rows = [("Item", "Quantity", "Price"), ("Chairs", "14", "1400"),
                ("Desks", "11", "3200"), ("Delivery", "1", "480")]
        for i, row in enumerate(rows):
            for j, cell in enumerate(row):
                x, y = 40 + j * 400, 160 + i * 120
                draw.rectangle((x, y, x + 400, y + 120), outline="black", width=3)
                draw.text((x + 30, y + 35), cell, font=font, fill="black")
        draw.text((35, 720), "Please review before 30 April.", font=font, fill="black")
    return image


def _bytes(image, kind, **options):
    buf = BytesIO()
    image.save(buf, kind, **options)
    return buf.getvalue()


class _ScanCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = FastAPI()
        self.app.include_router(scan.router)
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app), trust_env=False, base_url="http://127.0.0.1",
        ))

    async def send(self, data, name="example.png", page=1, **extra):
        payload = {"name": name, "page": page, "base64": base64.b64encode(data).decode(), **extra}
        return await self.client.post("/api/connectors/scan", json=payload)


class ScanTests(_ScanCase):
    async def test_invalid_upload_rejected_before_launch(self):
        png = scan._MAGIC[".png"]
        with patch.object(scan, "_recognize") as worker:
            for kwargs in ({"name": "../example.png"}, {"name": "example.pdf"}, {"name": "sample.gif"},
                           {"page": 0}, {"page": True}, {"page": 2}, {"base64": "private text"},
                           {"path": "/tmp/private text"}, {"name": "example.jpg"}):
                result = await self.send(png, **kwargs)
                self.assertEqual(result.status_code, 422)
                self.assertNotIn("private text", result.text)
            for extra in (1, 50_000):
                data = png + bytes(scan.MAX_FILE_BYTES - len(png) + extra)
                self.assertEqual((await self.send(data)).status_code, 413)
            worker.assert_not_called()

    async def test_concurrent_uploads_do_not_start_multiple_workers(self):
        self.app.state.scan_lock = asyncio.Lock()
        async with self.app.state.scan_lock:
            result = await self.send(scan._MAGIC[".png"])
            self.assertEqual(result.status_code, 409)

    async def test_unsupported_system_does_not_start_worker(self):
        with patch.object(scan.sys, "platform", "linux"), patch("asyncio.create_subprocess_exec") as spawn:
            self.assertEqual((await self.send(scan._MAGIC[".png"])).status_code, 503)
            spawn.assert_not_called()


@unittest.skipUnless(sys.platform == "darwin" and int(platform.mac_ver()[0].split(".")[0]) >= 26,
                     "Apple Vision document recognition requires macOS 26")
class VisionTests(_ScanCase):
    async def test_real_table_preserves_rows_and_surrounding_text(self):
        result = await self.send(_bytes(_image(), "PNG"))
        self.assertEqual(result.status_code, 200, result.text)
        data = result.json()
        self.assertEqual((data["page"], data["pages"]), (1, 1))
        self.assertIn("Furniture", data["text"])
        self.assertIn("Chairs\t14\t1400", data["text"])
        self.assertEqual(data["text"].count("1400"), 1)
        self.assertIn("Please review", data["text"])
        self.assertTrue(all(1 <= i <= len(data["text"].splitlines()) for i in data["uncertain"]))

    async def test_real_pdf_reads_only_selected_page(self):
        pdf = await asyncio.to_thread(_bytes, _image("First page", False), "PDF", save_all=True,
                                     append_images=[_image()])
        result = await self.send(pdf, "quote.PDF", 2)
        self.assertEqual(result.status_code, 200, result.text)
        data = result.json()
        self.assertEqual((data["page"], data["pages"]), (2, 2))
        self.assertIn("Furniture", data["text"])
        self.assertNotIn("First page", data["text"])
        missing = await self.send(pdf, "quote.PDF", 3)
        self.assertEqual(missing.status_code, 422)
        self.assertIn("page", missing.text)

    async def test_real_jpeg_blank_and_malformed(self):
        result = await self.send(_bytes(_image("Expense report", False), "JPEG"), "invoice.jpg")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn("Expense report", result.json()["text"])
        blank = await self.send(_bytes(Image.new("RGB", (800, 600), "white"), "PNG"))
        self.assertEqual(blank.status_code, 422)
        self.assertIn("No text", blank.text)
        error = await self.send(b"%PDF-1.6 private value", "private.pdf")
        self.assertEqual(error.status_code, 422)
        self.assertNotIn("private", error.text)
