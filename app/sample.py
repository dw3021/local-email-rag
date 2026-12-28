"""Build synthetic MIME messages and index their single-page PDF attachments."""
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from io import BytesIO
import json
from uuid import uuid4

from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

from .store import tenant


def fixture(name, fact):
    pdf = BytesIO()
    page = Canvas(pdf)
    page.drawString(60, 720, fact)
    page.save()
    message = EmailMessage()
    message["From"] = "sarah@example.test"
    message["To"] = f"{name}@example.test"
    message["Subject"] = "Quarterly review"
    message.set_content("See the attached decision.")
    message.add_attachment(pdf.getvalue(), maintype="application", subtype="pdf",
                           filename="decision.pdf")
    return message.as_bytes()


def ingest(pool, owner, raw, model):
    message = BytesParser(policy=policy.default).parsebytes(raw)
    attachment, = message.iter_attachments()
    pdf = PdfReader(BytesIO(attachment.get_payload(decode=True)))
    content = [page.extract_text().strip() for page in pdf.pages]
    vectors = model.embed(["search_document: " + text for text in content])
    email_id, doc_id = uuid4(), uuid4()
    with tenant(pool, owner) as db:
        db.execute("INSERT INTO documents VALUES (%s,%s,NULL,%s,%s)",
                   (owner, email_id, str(message["Subject"]), message.get_body().get_content()))
        db.execute("INSERT INTO documents VALUES (%s,%s,%s,%s,%s)",
                   (owner, doc_id, email_id, attachment.get_filename(), "\n".join(content)))
        for page, (text, vector) in enumerate(zip(content, vectors, strict=True), 1):
            db.execute("INSERT INTO chunks VALUES (%s,%s,%s,%s,%s::vector)",
                       (owner, doc_id, page, text, json.dumps(vector)))
    return email_id, doc_id


def seed(pool, users, model):
    facts = {"alice": "The approved Orion Q4 budget is $42,500.",
             "bob": "The approved Cedar Q4 budget is $19,700."}
    return {name: ingest(pool, users[name], fixture(name, fact), model)
            for name, fact in facts.items()}
