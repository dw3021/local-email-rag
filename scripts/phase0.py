"""Windows smoke tests with synthetic data and a disposable loopback database."""
from contextlib import contextmanager
import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageFont
import psycopg

HOST = "127.0.0.1"


def ollama(endpoint, body=None):
    data = json.dumps(body).encode() if body else None
    req = Request(f"http://{HOST}:11434/api/{endpoint}", data,
                  {"Content-Type": "application/json"})
    with urlopen(req, timeout=300) as response:
        return json.load(response)


def ocr(folder):
    img = Image.new("RGB", (720, 110), "white")
    font = ImageFont.truetype("arial.ttf", 52)
    ImageDraw.Draw(img).text((20, 15), "Budget 42500", fill="black", font=font)
    filename = folder / "test.png"
    img.save(filename)
    env = dict(os.environ, TESSDATA_PREFIX=str(Path(sys.prefix) / "share/tessdata"))
    result = subprocess.check_output(
        ["tesseract", str(filename), "stdout", "--psm", "7", "-l", "eng"],
        env=env, text=True).strip()
    if "42500" not in result:
        raise RuntimeError(f"OCR mismatch: {result}")
    print("OCR passed:", result)


@contextmanager
def cluster(folder, password=None):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    pw = password or secrets.token_urlsafe(32)
    pwfile = folder / "pw"
    cluster = str(folder / "pg")
    if not (Path(cluster) / "PG_VERSION").exists():
        pwfile.write_text(pw, encoding="ascii")
        try:
            subprocess.run(["initdb", "-D", cluster, "-U", "smoke", "-A", "scram-sha-256",
                            "--pwfile", str(pwfile), "--encoding=UTF8", "--locale=C"],
                           check=True, stdout=subprocess.DEVNULL)
        finally:
            pwfile.unlink(missing_ok=True)
    ctl = ["pg_ctl", "-D", cluster, "-w"]
    log = folder / "postgres.log"
    subprocess.run(ctl + ["-l", str(log), "-o", f"-h {HOST} -p {port}", "start"],
                   check=True)
    try:
        with psycopg.connect(host=HOST, port=port, user="smoke", password=pw,
                             dbname="postgres") as db:
            yield db
    finally:
        if (Path(cluster) / "postmaster.pid").exists():
            subprocess.run(ctl + ["-m", "fast", "stop"], check=True)


def database(folder, models):
    with cluster(folder) as db:
        db.execute("CREATE EXTENSION vector")
        version = db.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()
        print("PostgreSQL", db.info.server_version, "pgvector", version[0])
        vectors = [[1, 0], [0, 1], [1, 0]]
        if models:
            vectors = ollama("embed", {"model": "nomic-embed-text", "input": [
                "search_document: Sarah approved the Q4 budget of 42500.",
                "search_document: Train tickets for Saturday are available.",
                "search_query: What was the approved Q4 budget?"]})["embeddings"]
            if len(vectors) != 3 or any(len(v) != 768 for v in vectors):
                raise RuntimeError("Unexpected embedding dimensions")
        db.execute("CREATE TEMP TABLE docs (label text, embedding vector)")
        for label, vector in zip(["budget", "travel"], vectors[:2]):
            db.execute("INSERT INTO docs VALUES (%s, %s::vector)", (label, json.dumps(vector)))
        hit = db.execute("SELECT label FROM docs ORDER BY embedding <=> %s::vector LIMIT 1",
                         (json.dumps(vectors[2]),)).fetchone()
        if hit != ("budget",):
            raise RuntimeError(f"Wrong match: {hit}")
        print("Cosine retrieval passed. Dimensions:", len(vectors[0]))


def benchmark():
    model = "qwen3:14b"
    prompt = ("Email: The team met on Friday to discuss next quarter's travel plans.\n" * 195
              + "Final email: Sarah approved a budget of 42500. Who approved how much?")
    fresh = ("Update: The team met on Friday to discuss next quarter's travel plans.\n" * 197
             + "The following message contains the final decision on spending.\n"
             + "Final email: Alex approved a budget of 52800. Who approved how much?")
    for run, text, sender, amount in [
        ("first", prompt, "sarah", "42500"),
        ("repeat", prompt, "sarah", "42500"),
        ("warm-new", fresh, "alex", "52800"),
    ]:
        start = time.perf_counter()
        result = ollama("generate", {"model": model, "prompt": text, "think": False,
                                    "stream": False, "options": {"num_ctx": 8192,
                                    "num_predict": 200, "temperature": 0}})
        print(run, round(time.perf_counter() - start, 3), "s",
              result["prompt_eval_count"], "prompt tokens", result["eval_count"],
              "output tokens", round(result["eval_count"] * 1e9 / result["eval_duration"], 2),
              "tokens/s", result["response"])
        if amount not in result["response"].replace(",", "") or sender not in result["response"].lower():
            raise RuntimeError("Unexpected answer")
    for item in ollama("ps")["models"]:
        print(item["name"], item["digest"], "VRAM bytes", item["size_vram"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", action="store_true", help="Also test local Ollama models")
    parser.add_argument("--embed", action="store_true", help="Use Nomic without Qwen")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="rag-") as tmp:
        ocr(Path(tmp))
        database(Path(tmp), args.models or args.embed)
    if args.models:
        benchmark()
