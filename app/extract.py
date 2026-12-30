"""Read one attachment in a bounded child process. No attachment paths are opened."""
from contextlib import ExitStack, closing
import csv
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

LIMIT = 8 * 1024 * 1024
MAX_TEXT = 200_000


def extract(name, data):
    suffix = Path(name).suffix.lower()
    if len(data) > LIMIT:
        return "oversize", []
    if suffix not in ".pdf .docx .xlsx .pptx .txt .csv .png .jpg .jpeg .tif .tiff .bmp".split():
        return "unsupported", []
    try:
        task = subprocess.run([sys.executable, "-m", "app.extract", suffix], input=data,
                              capture_output=True, timeout=35, check=True)
        status, sections = json.loads(task.stdout)
        return status, sections
    except subprocess.TimeoutExpired:
        return "timeout", []
    except (subprocess.CalledProcessError, ValueError):
        return "failed", []


def ocr(image):
    if image.width * image.height > 16_000_000:
        raise ValueError("Image too large")
    buf = BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    env = dict(os.environ, TESSDATA_PREFIX=str(Path(sys.prefix) / "share/tessdata"))
    return subprocess.check_output(["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6"],
                                   input=buf.getvalue(), env=env, timeout=12).decode("utf8")


def rows(name, records):
    header = next(records, ())
    if len(header) > 200:
        raise ValueError("Too many columns")
    if not header:
        return
    index = 1
    for index, row in enumerate(records, 2):
        if index > 5001 or len(row) > 200:
            raise ValueError("Sheet limit exceeded")
        text = " | ".join(f"{header[i] if i < len(header) else i+1}: {v}"
                          for i, v in enumerate(row) if v is not None and v != "")
        yield f"{name} row {index}", text
    if index == 1:
        yield f"{name} row 1", " | ".join(str(x) for x in header if x is not None)


def read(suffix, data):
    stream = BytesIO(data)
    if suffix == ".txt":
        yield "Text", data.decode("utf-8-sig")
    elif suffix == ".csv":
        yield from rows("CSV", csv.reader(StringIO(data.decode("utf-8-sig"))))
    elif suffix == ".pdf":
        import pypdfium2 as pdfium
        from pypdf import PdfReader
        pdf = PdfReader(stream)
        if pdf.is_encrypted:
            raise PermissionError()
        if len(pdf.pages) > 50:
            raise ValueError("Too many pages")
        with ExitStack() as stack:
            doc = None
            for number, page in enumerate(pdf.pages, 1):
                text = page.extract_text().strip()
                if not text:
                    if doc is None:
                        doc = stack.enter_context(pdfium.PdfDocument(data))
                    with closing(doc[number - 1]) as pg:
                        scale = min(3, 3500 / max(pg.get_size()))
                        with closing(pg.render(scale=scale)) as bitmap:
                            text = ocr(bitmap.to_pil())
                yield f"Page {number}", text
    elif suffix in (".xlsx", ".docx", ".pptx"):
        with ZipFile(stream) as archive:
            if any(i.flag_bits & 1 for i in archive.infolist()):
                raise PermissionError()
            if sum(i.file_size for i in archive.infolist()) > 32 * 1024**2:
                raise ValueError("Expanded archive too large")
        if suffix == ".docx":
            from docx import Document
            doc = Document(stream)
            yield "Document", "\n".join(p.text for p in doc.paragraphs)
            for i, table in enumerate(doc.tables, 1):
                yield f"Table {i}", "\n".join(" | ".join(c.text for c in r.cells)
                                                for r in table.rows)
        elif suffix == ".xlsx":
            from openpyxl import load_workbook
            book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
            for sheet in book:
                yield from rows(sheet.title, sheet.iter_rows(values_only=True))
            book.close()
        else:
            from pptx import Presentation
            slides = Presentation(stream).slides
            if len(slides) > 100:
                raise ValueError("Too many slides")
            for i, slide in enumerate(slides, 1):
                yield f"Slide {i}", "\n".join(s.text for s in slide.shapes if s.has_text_frame)
    else:
        from PIL import Image
        with Image.open(stream) as image:
            if getattr(image, "n_frames", 1) > 50:
                raise ValueError("Too many frames")
            for index in range(getattr(image, "n_frames", 1)):
                image.seek(index)
                yield f"Image {index+1}", ocr(image)


def worker(suffix, data):
    sections = []
    total = 0
    try:
        for label, text in read(suffix, data):
            text = text.replace("\x00", "").strip()
            total += len(text)
            if total > MAX_TEXT or len(sections) >= 5000:
                return "limit", []
            if text:
                sections.append((label, text))
    except PermissionError:
        return "encrypted", []
    except subprocess.TimeoutExpired:
        return "timeout", []
    except Exception:
        return "failed", []
    return ("indexed" if sections else "empty"), sections


if __name__ == "__main__":
    print(json.dumps(worker(sys.argv[1], sys.stdin.buffer.read())))
