import unittest
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from assistant.documents import MAX_FILE_BYTES, MAX_TEXT_CHARS, extract_text


def docx(body, prolog=""):
    stream = BytesIO()
    xml = (
        f'{prolog}<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml.encode())
        archive.writestr("word/other.xml", b"unrelated private text")
    return stream.getvalue()


def pdf(*pages, password=None):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    for text in pages:
        page = writer.add_blank_page(612, 792)
        page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
        content = DecodedStreamObject()
        content.set_data(f"BT /F1 12 Tf 12 700 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = content.flate_encode()
    if password:
        writer.encrypt(password)
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


class DocumentTests(unittest.TestCase):
    def test_text_formats(self):
        samples = {
            "notes.TXT": ("café", "utf-8-sig"),
            "memo.md": ("# Urgent\nSend report", "utf-8"),
            "sales.csv": ("item,sold\nTea,4", "utf-16"),
        }
        for name, (content, encoding) in samples.items():
            with self.subTest(name=name):
                self.assertEqual(extract_text(name, content.encode(encoding)), content)

    def test_rejects_bad_inputs_without_leaking_details(self):
        for name, data in [
            ("private.xlsx", b"private"),
            ("private.txt", b"\x00private"),
            ("private.csv", b"\xffprivate"),
            ("private.md", b" \t\n "),
            ("private.docx", b"private"),
            ("private.docx", docx("")),
            ("private.pdf", b"%PDF-1.6\nprivate"),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError) as error:
                extract_text(name, data)
            self.assertNotIn("private", str(error.exception))

    def test_size_limits(self):
        text = "a" * MAX_TEXT_CHARS
        self.assertEqual(extract_text("ok.txt", text.encode()), text)
        with self.assertRaisesRegex(ValueError, "24,000"):
            extract_text("long.txt", (text + "b").encode())
        with self.assertRaisesRegex(ValueError, "5 MiB"):
            extract_text("large.pdf", b"x" * (MAX_FILE_BYTES + 1))

    def test_docx_preserves_runs_and_breaks(self):
        data = docx(
            "<w:p><w:r><w:t>Meet</w:t></w:r><w:r><w:t>ing</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>Host</w:t><w:tab/><w:t>Alice</w:t>"
            "<w:br/><w:t>Tomorrow</w:t></w:r></w:p>"
        )
        self.assertEqual(extract_text("agenda.docx", data), "Meeting\nHost\tAlice\nTomorrow")

    def test_rejects_xml_entities_and_large_compressed_docx(self):
        data = docx("<w:p><w:r><w:t>&a;</w:t></w:r></w:p>", '<!DOCTYPE foo [<!ENTITY a "hidden">]>')
        with self.assertRaises(ValueError):
            extract_text("entities.docx", data)
        data = docx(" " * MAX_FILE_BYTES + "<w:p><w:r><w:t>OK</w:t></w:r></w:p>")
        self.assertLess(len(data), MAX_FILE_BYTES)
        with self.assertRaises(ValueError):
            extract_text("large.docx", data)

    def test_text_pdf(self):
        text = extract_text("agenda.pdf", pdf("Monday", "Tuesday"))
        self.assertEqual(text.splitlines()[0], "Monday")
        self.assertEqual(text.splitlines()[-1], "Tuesday")

    def test_rejects_empty_encrypted_and_oversized_pdf(self):
        with self.assertRaises(ValueError):
            extract_text("scan.pdf", pdf(""))
        with self.assertRaises(ValueError):
            extract_text("locked.pdf", pdf("Secret", password="locked"))
        with self.assertRaisesRegex(ValueError, "24,000"):
            extract_text("long.pdf", pdf("a" * (MAX_TEXT_CHARS + 1)))

    def test_rejects_compressed_pdf_stream_above_decode_budget(self):
        compressed = pdf(" " * (8 * 1024 * 1024) + "OK")
        self.assertLess(len(compressed), MAX_FILE_BYTES)
        with self.assertRaisesRegex(ValueError, "Could not read this PDF"):
            extract_text("oversize.pdf", compressed)
