"""Rebuild the two synthetic EML folders deterministically."""
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.util import Inches
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

PROJECTS = {"alice": ("Orion", "42,500", "Maple"), "bob": ("Cedar", "19,700", "Willow")}
TOPICS = ["API integration", "Product launch", "Marketing", "Supplier review",
          "Release testing", "Design review", "Support rota", "Team travel"]


def office_bytes(doc):
    buf, stable = BytesIO(), BytesIO()
    doc.save(buf)
    with ZipFile(buf) as src, ZipFile(stable, "w") as dst:
        for part in src.infolist():
            part.date_time = (2020, 1, 1, 0, 0, 0)
            data = src.read(part)
            if part.filename == "docProps/core.xml":
                import re
                data = re.sub(rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", b"2020-01-01T00:00:00Z", data)
            dst.writestr(part, data)
    return stable.getvalue()


def attachments(project, budget, code):
    pdf = BytesIO()
    page = Canvas(pdf, invariant=1)
    page.drawString(60, 720, f"The approved {project} Q4 budget is ${budget}.")
    page.save()
    yield "decision.pdf", pdf.getvalue()
    doc = Document()
    doc.add_paragraph(f"The launch venue is {code} Hall.")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = f"Stage sponsor is {code} Arts."
    yield "brief.docx", office_bytes(doc)
    book = Workbook()
    book.active.title = "Purchasing"
    book.active.append(["Supplier", "Order number"])
    book.active.append([code + " Motors", code + "-871"])
    yield "orders.xlsx", office_bytes(book)
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text = (
        f"The training workshop is at {code} Academy.")
    yield "workshop.pptx", office_bytes(deck)
    yield "team.csv", f"Team,Manager\nLogistics,{code} Jones\n".encode()
    yield "travel.txt", f"The shuttle departs from {code} Station.".encode()
    for scanned, label in [(False, "Gallery"), (True, "Library")]:
        image = Image.new("RGB", (1000, 125), "white")
        ImageDraw.Draw(image).text((20, 25), f"{code} {label}", fill="black",
                                   font=ImageFont.truetype("arial.ttf", 52))
        buf = BytesIO()
        if scanned:
            page = Canvas(buf, invariant=1)
            page.drawImage(ImageReader(image), 40, 640, width=500, height=62.5)
            page.save()
            yield "scan.pdf", buf.getvalue()
        else:
            image.save(buf, format="PNG")
            yield "poster.png", buf.getvalue()


def generate(folder):
    for name, (project, budget, code) in PROJECTS.items():
        target = folder / name
        target.mkdir(parents=True, exist_ok=True)
        files = list(attachments(project, budget, code))
        for i in range(60):
            m = EmailMessage()
            topic = TOPICS[i % len(TOPICS)]
            sender = "marketing" if topic == "Marketing" else "sarah"
            m["From"] = f"{sender.title()} <{sender}@example.test>"
            m["To"] = f"{name}@example.test"
            m["Cc"] = "operations@example.test"
            m["Date"] = format_datetime(datetime(2025, 10, 1, 9, tzinfo=timezone(timedelta(hours=-5)))
                                        + timedelta(days=i))
            m["Message-ID"] = f"<mail-{i}@example.test>"
            if i >= 8:
                m["References"] = f"<mail-{i % 8}@example.test>"
            m["Subject"] = f"{project} {topic} — update {i+1}"
            if i < len(files):
                filename, data = files[i]
                m.set_content(f"See the attached {filename} for the decision.")
                m.add_attachment(data, maintype="application", subtype="octet-stream",
                                 filename=filename)
                m.set_boundary(f"sample-{name}-{i}")
            else:
                line = f"{project} {topic} checkpoint {i+1} is assigned to {code} team {i%5+1}."
                if i % 3:
                    m.set_content(line + "\n\n-- \nSent from my desk")
                else:
                    m.set_content(f"<p>{line}</p><blockquote>Old draft</blockquote>", subtype="html")
            (target / f"{i+1:02d}.eml").write_bytes(m.as_bytes())


if __name__ == "__main__":
    generate(Path("data/sample"))
