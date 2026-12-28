"""Read user-selected attachments in memory. A filename is never opened as a path."""

import subprocess
import sys
from codecs import BOM_UTF16_BE, BOM_UTF16_LE
from io import BytesIO
from pathlib import PurePath
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from defusedxml import ElementTree

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TEXT_CHARS = 24_000
INDEX_LIMIT = 300_000
_BAD_PDF = "Could not read this PDF. Try an unlocked PDF with selectable text."
_BAD_DOCX = "Could not read this Word document. Try saving a new DOCX or text file."


class _DocumentError(ValueError):
    """Only these messages are safe to display. Parser exceptions may contain private text."""


def _read_docx(data: bytes) -> str:
    # Only open the main body. Ignore media, macros and external relationships.
    with ZipFile(BytesIO(data)) as archive:
        info = archive.getinfo("word/document.xml")
        if info.file_size > MAX_FILE_BYTES or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
            raise _DocumentError(_BAD_DOCX)
        with archive.open(info) as stream:
            xml = stream.read(MAX_FILE_BYTES + 1)
            if len(xml) > MAX_FILE_BYTES:
                raise _DocumentError(_BAD_DOCX)

    root = ElementTree.fromstring(xml, forbid_dtd=True)
    if root.tag not in {
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}document",
        "{http://purl.oclc.org/ooxml/wordprocessingml/main}document",
    }:
        raise _DocumentError(_BAD_DOCX)
    ns = root.tag.removesuffix("document")
    body = root.find(ns + "body")
    if body is None:
        raise _DocumentError(_BAD_DOCX)

    pieces = []
    breaks = {ns + "tab": "\t", ns + "br": "\n", ns + "cr": "\n"}
    for element in body.iter():
        if element.tag == ns + "p" and pieces:
            pieces.append("\n")
        elif element.tag == ns + "t" and element.text:
            pieces.append(element.text)
        elif element.tag in breaks:
            pieces.append(breaks[element.tag])
    return "".join(pieces)


def _read_pdf(data: bytes, limit: int) -> str:
    # Bound parsing time and keep library diagnostics (which can include file
    # contents) out of the web server logs. No temporary files or shell.
    result = subprocess.run(
        [sys.executable, "-I", "-B", __file__, str(limit)],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=10,
        env={},
    )
    if result.returncode == 2:
        raise _DocumentError(f"Choose a shorter document with up to {limit:,} characters.")
    if result.returncode:
        raise _DocumentError(_BAD_PDF)
    return result.stdout.decode("utf-8")


def extract_text(name: str, data: bytes, *, limit: int = MAX_TEXT_CHARS) -> str:
    """Return attachment text or raise ValueError with a safe user-facing message."""
    if len(data) > MAX_FILE_BYTES:
        raise _DocumentError("Choose a file up to 5 MiB.")
    suffix = PurePath(name).suffix.lower()
    try:
        if suffix in (".txt", ".md", ".csv"):
            encoding = "utf-16" if data.startswith((BOM_UTF16_LE, BOM_UTF16_BE)) else "utf-8-sig"
            text = data.decode(encoding)
        elif suffix == ".docx":
            text = _read_docx(data)
        elif suffix == ".pdf":
            text = _read_pdf(data, limit)
        else:
            raise _DocumentError("Choose a TXT, MD, CSV, DOCX or PDF file.")
    except _DocumentError:
        raise
    except Exception:
        # Both PDF and ZIP/XML readers may raise multiple types of parser errors.
        message = {".docx": _BAD_DOCX, ".pdf": _BAD_PDF}.get(suffix, "Save this text as UTF-8 and retry.")
        raise _DocumentError(message) from None

    if len(text) > limit:
        raise _DocumentError(f"Choose a shorter document with up to {limit:,} characters.")
    if not text.strip():
        raise _DocumentError("No readable text found. Choose a file with selectable text.")
    if any(ord(c) < 32 and c not in "\r\n\t\f" for c in text):
        raise _DocumentError("This file contains binary data. Try saving it as plain text.")
    return text


def _pdf_worker() -> None:
    from pypdf import PdfReader, overwrite_configuration

    stream_limit = 8 * 1024 * 1024
    overwrite_configuration(
        jbig2dec_binary=None,
        array_based_stream_maximum_output_length=stream_limit,
        zlib_maximum_output_length=stream_limit,
        lzw_maximum_output_length=stream_limit,
        run_length_maximum_output_length=stream_limit,
        brotli_maximum_output_length=stream_limit,
        stream_decoding_work_maximum_length=stream_limit * 2,
        stream_parsing_work_maximum_count=200_000,
        page_tree_maximum_entries=1_000,
    )
    reader = PdfReader(BytesIO(sys.stdin.buffer.read(MAX_FILE_BYTES + 1)), strict=True)
    if reader.is_encrypted:
        sys.exit(1)
    pages = []
    remaining = min(int(sys.argv[1]), INDEX_LIMIT)
    for page in reader.pages:
        content = page.extract_text().strip()
        if content:
            remaining -= len(content) + (2 if pages else 0)
            if remaining < 0:
                sys.exit(2)
            pages.append(content)
    sys.stdout.buffer.write("\n\n".join(pages).encode("utf-8"))


if __name__ == "__main__":
    _pdf_worker()
