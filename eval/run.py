"""Run from the checkout root with python -m eval.run --output <new directory>."""
import argparse
from collections import Counter
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import secrets
import subprocess
from threading import Event, Thread
from time import perf_counter
from unittest.mock import patch

import httpx

from app import answers, demo, ingest, retrieval
from app.api import create_app
from app.local import Ollama
from app.store import sandbox, tenant
from eval.server import serve

ROOT = Path(__file__).parent
HOST = "http://127.0.0.1:11434/api/"


def ms(start):
    return round(1000 * (perf_counter() - start), 3)


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")


def gpu(stop, path):
    with path.open("w") as f:
        print("elapsed_ms,used_MiB,utilization_pct", file=f)
        start = perf_counter()
        while not stop.is_set():
            line = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu",
                                            "--format=csv,noheader,nounits"], text=True)
            print(f"{ms(start)},{line.strip()}", file=f, flush=True)
            stop.wait(.75)


class Measured(Ollama):
    """Collect the model stream for first-token timing. The app still returns one JSON response."""
    streaming = True

    def reset(self):
        self.times = Counter()
        self.calls = []
        self.ranks = {}
        self.start = perf_counter()

    def embed(self, texts):
        start = perf_counter()
        result = super().embed(texts)
        self.times["embedding_ms"] += ms(start)
        return result

    def _call(self, endpoint, **payload):
        if endpoint != "generate":
            return super()._call(endpoint, **payload)
        start = perf_counter()
        if not self.streaming:
            part = super()._call(endpoint, **payload)
            elapsed = ms(start)
            self.times["generation_ms"] += elapsed
            self.calls.append(dict(ms=elapsed, prompt=part["prompt_eval_count"],
                                   output=part["eval_count"], load_ms=part["load_duration"]/1e6,
                                   decode_ms=part["eval_duration"]/1e6))
            return part
        payload["stream"] = True
        pieces = []
        with httpx.Client(trust_env=False, timeout=300) as client:
            with client.stream("POST", HOST + endpoint, json=payload) as res:
                res.raise_for_status()
                for line in res.iter_lines():
                    part = json.loads(line)
                    if part.get("error"):
                        raise RuntimeError(part["error"])
                    if part.get("response"):
                        if not pieces:
                            first = ms(start)
                            if not self.calls:
                                self.times["first_token_ms"] = ms(self.start)
                        pieces.append(part["response"])
        if not pieces or not part["done"]:
            raise RuntimeError("Incomplete local generation")
        elapsed = ms(start)
        self.times["generation_ms"] += elapsed
        self.calls.append(dict(ms=elapsed, first_ms=first, prompt=part["prompt_eval_count"],
                               output=part["eval_count"], load_ms=part["load_duration"]/1e6,
                               decode_ms=part["eval_duration"]/1e6))
        return {"response": "".join(pieces)}


@contextmanager
def instrument(model):
    def timed(fn, key):
        def run(*args, **kwargs):
            start = perf_counter()
            result = fn(*args, **kwargs)
            name = key(*args) if callable(key) else key
            model.times[name] += ms(start)
            return result
        return run

    original_fuse = retrieval.fuse

    def capture(lexical, semantic):
        mixed = original_fuse(lexical, semantic)
        model.ranks = {k: [model.docs[str(r["doc"])] for r in rows[:5]] for k, rows in
                       (("vector", semantic), ("keyword", lexical), ("hybrid", mixed))}
        return mixed

    original_tenant = ingest.tenant

    @contextmanager
    def db_time(*args):
        start = perf_counter()
        with original_tenant(*args) as db:
            yield db
        model.times["db_ms"] += ms(start)

    with ExitStack() as stack:
        for name in ("chronological", "threads", "hybrid"):
            stack.enter_context(patch.object(answers, name, timed(getattr(answers, name), "retrieval_ms")))
        stack.enter_context(patch.object(retrieval, "fuse", capture))
        stack.enter_context(patch.object(ingest, "parse", timed(ingest.parse, "parse_inclusive_ms")))
        stack.enter_context(patch.object(ingest, "tenant", db_time))
        stack.enter_context(patch.object(ingest, "extract", timed(
            ingest.extract, lambda name, data: "ocr_path_ms" if name in ("scan.pdf", "poster.png")
            else "other_files_ms")))
        yield


def inventory(pool, users):
    docs = {}
    for name, owner in users.items():
        with tenant(pool, owner) as db:
            rows = db.execute("SELECT id,source_key,part,title,status FROM documents").fetchall()
            assert len(rows) == 68 and all(r[-1] == "indexed" for r in rows)
            assert db.execute("SELECT count(*) FROM chunks").fetchone()[0] == 69
            docs[name] = {str(uid): f"{int(key.split('-')[1].split('@')[0])+1:02d}" +
                          ("/"+title if part else "") for uid, key, part, title, _ in rows}
    return docs


def run_case(client, auth, docs, model, case, trial):
    name = case["user"]
    other = "bob" if name == "alice" else "alice"
    model.docs = docs[name]
    model.reset()
    result = client.post("/query", headers=auth[name], json={"question": case["question"]})
    total = ms(model.start)
    result.raise_for_status()
    payload = result.json()
    refs = []
    for src in payload["sources"]:
        path = src["url"]
        key = docs[name][path.split("/")[-1]]
        own = client.get(path, headers=auth[name])
        denied = client.get(path, headers=auth[other])
        if denied.status_code != 404:
            raise RuntimeError("Source isolation failure")
        own.raise_for_status()
        refs.append(dict(source=key, excerpt=src["excerpt"], location=src["location"],
                         verified=bool(src["excerpt"] and src["excerpt"] in own.json()["text"]),
                         other_status=denied.status_code))
    return dict(trial=trial, id=case["id"], route=payload.get("route","empty"),
                answer=payload["answer"], sources=refs, coverage=payload.get("coverage"),
                ranks=model.ranks, total_ms=total, **model.times, calls=model.calls)


def benchmark(out, repeats, streaming=True):
    data = (ROOT / "cases.json").read_bytes()
    cases = json.loads(data)
    assert len(cases) == 60 and len({c["id"] for c in cases}) == 60
    model = Measured()
    model.streaming = streaming
    users = {name: secrets.token_urlsafe(24) for name in ("alice", "bob")}
    meta = dict(start=datetime.now(timezone.utc).isoformat(), repeats=repeats, streaming=streaming,
                cases_sha256=hashlib.sha256(data).hexdigest())
    with httpx.Client(base_url=HOST, trust_env=False) as http:
        meta["ollama"] = http.get("version").json()["version"]
        meta["resident_before"] = [m["name"] for m in http.get("ps").json()["models"]
                                   if m["name"] in ("qwen3:14b","nomic-embed-text:latest")]
        meta["models"] = {m["name"]: m["digest"] for m in http.get("tags").json()["models"]
                          if m["name"] in ("qwen3:14b","nomic-embed-text:latest")}
    model.reset()
    model.embed(["search_query: local readiness check"])
    meta["first_embed_ms"] = model.times["embedding_ms"]
    start = perf_counter()
    with sandbox(users) as (pool, ids), instrument(model):
        meta["database_start_ms"] = ms(start)
        model.reset()
        demo.seed_demo(pool, ids, model)
        meta["ingest"] = dict(model.times, total_ms=ms(model.start))
        docs = inventory(pool, ids)
        with serve(create_app(pool, model, secrets.token_bytes(32))) as client:
            auth = {}
            for name, password in users.items():
                response = client.post("/login", json=dict(username=name, password=password))
                auth[name] = {"Authorization": "Bearer "+response.raise_for_status().json()["access_token"]}
            probe = run_case(client, auth, docs, model,
                             dict(user="alice", question="What is the shuttle departure station?", id=0), 0)
            meta["first_query"] = probe
            save(out/"run.json", meta)
            with (out/"observations.jsonl").open("w", encoding="utf8") as log:
                for trial in range(1, repeats+1):
                    batch = cases.copy()
                    random.Random(500+trial).shuffle(batch)
                    for n, case in enumerate(batch,1):
                        record = run_case(client, auth, docs, model, case, trial)
                        print(json.dumps(record, ensure_ascii=False), file=log, flush=True)
                        if n % 10 == 0:
                            print(f"Trial {trial} · {n}/60", flush=True)
    meta["finish"] = datetime.now(timezone.utc).isoformat()
    save(out/"run.json", meta)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--native", action="store_true", help="Use the normal non-streaming model client")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    stop = Event()
    sample = Thread(target=gpu, args=(stop, args.output/"gpu.csv"))
    sample.start()
    try:
        benchmark(args.output, args.repeats, streaming=not args.native)
    finally:
        stop.set()
        sample.join()
