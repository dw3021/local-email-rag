"""Simulate only Google's responses. Parsing, search, citations and local inference are real."""
from io import BytesIO
import json
import secrets
import sys

from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches
from requests import Response

from app import drive
from app.api import create_app
from app.demo import seed_demo
from app.fixtures import office_bytes
from app.local import Ollama
from app.store import sandbox
from eval.server import serve
from scripts.walkthrough import check, loopback_only, sign_in, verify_source


class SampleDrive:
    def __init__(self, user):
        self.address = user + "@example.test"
        project, room = ("Orion", "Juniper") if user == "alice" else ("Cedar", "Birch")
        doc = Document()
        doc.add_paragraph(f"The {project} launch rehearsal is in {room} Hall.")
        book = Workbook()
        book.active.title = "Equipment"
        book.active.append(["Project", "Badge printer"])
        book.active.append([project, room + "-42"])
        slides = Presentation()
        slide = slides.slides.add_slide(slides.slide_layouts[6])
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(7), Inches(1)).text = (
            f"The {project} keynote starts at 11 AM in {room} Hall.")
        self.files = {
            "notes": ("document", f"{project} launch rehearsal", office_bytes(doc)),
            "inventory": ("spreadsheet", "Badge printers", office_bytes(book)),
            "agenda": ("presentation", "Keynote agenda", office_bytes(slides)),
        }

    def get(self, url, *, params, **kwargs):
        response = Response()
        response.status_code = 200
        if url == drive.BASE + "/about":
            data = {"user": {"emailAddress": self.address}}
        else:
            key = url.split("/files/")[1].split("/")[0]
            kind, title, raw = self.files[key]
            mime = "application/vnd.google-apps." + kind
            if url.endswith("/export"):
                check(params["mimeType"] == drive.EXPORT[mime], "Wrong export type")
                response.raw = BytesIO(raw)
                return response
            data = dict(id=key, name=title, mimeType=mime, version="1", trashed=False,
                        modifiedTime="2025-12-20T13:00:00Z", capabilities={"canDownload": True})
        response._content = json.dumps(data).encode()
        response._content_consumed = True
        return response


def seed_drive(pool, users, model):
    for user, owner in users.items():
        client = SampleDrive(user)
        stats = drive.index_selection(client, pool, owner, client.address, list(client.files),
                                      model, simulated=True)
        check(stats["imported"] == 3, f"Drive conversion failed for {user}: {stats}")
        print(f"{user}: indexed simulated Docs, Sheets and Slides exports")


def demonstrate(client, passwords):
    sessions = sign_in(client, passwords)

    def ask(user, question, source="all"):
        headers = sessions[user]
        other = sessions["bob" if user == "alice" else "alice"]
        reply = client.post("/query", headers=headers, json=dict(question=question, source=source))
        data = reply.raise_for_status().json()
        print(user, question, data["answer"], sep="\n")
        for item in data["sources"]:
            verify_source(client, item, headers, other)
        return data

    for user, room in (("alice", "Juniper"), ("bob", "Birch")):
        reply = ask(user, "Where is the launch rehearsal?")
        check(room + " Hall" in reply["answer"] and reply["sources"][0]["provider"] == "drive",
              "Unexpected rehearsal location")
    mixed = ask("alice", "Show emails and Drive files about launch")
    check({s.get("provider", "email") for s in mixed["sources"]} == {"email", "drive"},
          "Expected both email and Drive results")
    for text, location in (("Show badge printer", "Equipment row 2"), ("Show keynote", "Slide 1")):
        check(ask("alice", text, "drive")["sources"][0]["location"] == location, location)
    print("PASS - unified search, Office exports and private citations")


def main():
    sys.addaudithook(loopback_only)
    passwords = {name: secrets.token_urlsafe(20) for name in ("alice", "bob")}
    model = Ollama()
    with sandbox(passwords) as (pool, users):
        seed_demo(pool, users, model)
        seed_drive(pool, users, model)
        with serve(create_app(pool, model, secrets.token_bytes(32))) as client:
            demonstrate(client, passwords)


if __name__ == "__main__":
    main()
