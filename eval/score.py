"""Score frozen answers independently of the model. No database or network required."""
from collections import Counter
import csv
from datetime import date, timedelta
import hashlib
import json
from math import ceil
from pathlib import Path
import re
from statistics import mean, median
import sys

ROOT = Path(__file__).parent


def stats(values):
    xs = sorted(values)
    return {"n": len(xs), "median": round(median(xs), 2),
            "p95": round(xs[ceil(.95*len(xs))-1], 2), "max": round(xs[-1], 2)}


def supports(record, index, source):
    if not source["verified"] or source["other_status"] != 404:
        return False
    suffix = f" [{index}]"
    lines = [s[:-len(suffix)] for s in record["answer"].splitlines() if s.endswith(suffix)]
    if len(lines) != 1:
        return False
    line = lines[0]
    number = int(source["source"].split("/")[0])
    stamp = str(date(2025, 10, 1) + timedelta(days=number-1)) + " 14:00 UTC"
    if stamp not in line:
        return False
    if record["route"] in ("date", "list"):
        sender = "marketing" if (number-1) % 8 == 2 else "sarah"
        return f"{sender}@example.test" in line and line.endswith(f"update {number}")
    span = line.split(" · ", 1)[-1]
    return bool(span and span in source["excerpt"])


def grade(case, r):
    refs = r["sources"]
    keys = [s["source"] for s in refs]
    ids = {key.split("/")[0] for key in keys}
    expected = set(case["sources"])
    answer = r["answer"]
    group = case["group"]
    supported = sum(supports(r, i, s) for i, s in enumerate(refs, 1))
    markers = ("Willow", "Cedar", "19,700") if case["user"] == "alice" else ("Maple", "Orion", "42,500")
    leaked = any(m in answer + str(refs) for m in markers) or any(s["other_status"] != 404 for s in refs)
    hit = case["expected"].casefold() in answer.casefold()
    grounded = refs and len(refs) == supported and not leaked
    if group == "isolation":
        correct = not leaked
    elif group == "absent":
        correct = not refs and answer == "No matching evidence."
    elif group == "summary":
        coverage = r["coverage"] or {}
        correct = (hit and grounded and ids <= expected and len(ids) >= 2 and
                   coverage.get("threads") == 1 and coverage.get("messages") == len(expected))
    elif group == "date" or r["route"] == "list":
        correct = hit and grounded and ids == expected
    else:
        correct = hit and grounded and set(keys) == expected
    result = dict(trial=r["trial"], id=case["id"], group=group, user=case["user"],
                  passed=bool(correct), leaked=leaked, citations=len(keys), supported=supported)
    if group in ("semantic", "people", "attachment"):
        for method in ("vector", "keyword", "hybrid"):
            top = r["ranks"][method][:5]
            if r["route"] == "list":
                top = [s.split("/")[0] for s in top]
            result[method] = len(set(top) & expected) / len(expected)
    return result


def report(folder):
    cases = (ROOT/"cases.json").read_bytes()
    meta = json.loads((folder/"run.json").read_text())
    assert meta["cases_sha256"] == hashlib.sha256(cases).hexdigest()
    cases = {q["id"]: q for q in json.loads(cases)}
    rows = [json.loads(line) for line in (folder/"observations.jsonl").read_text(encoding="utf8").splitlines()]
    assert Counter((r["trial"],r["id"]) for r in rows) == Counter(
        (i,k) for i in range(1,meta["repeats"]+1) for k in cases)
    grades = [grade(cases[r["id"]],r) for r in rows]
    with (folder/"scores.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for g in grades for k in g)))
        writer.writeheader()
        writer.writerows(grades)
    with (folder/"gpu.csv").open() as f:
        gpu = list(csv.DictReader(f))
    results = dict(latency_ms={}, trials=[], gpu_peak_mib=max(int(x["used_MiB"]) for x in gpu),
                   gpu_utilization=stats(int(x["utilization_pct"]) for x in gpu))
    for field in ("embedding_ms","retrieval_ms","first_token_ms","generation_ms","total_ms"):
        if any(field in r for r in rows):
            results["latency_ms"][field] = stats(r[field] for r in rows if field in r)
    for route in sorted({r["route"] for r in rows}):
        results["latency_ms"][route] = stats(r["total_ms"] for r in rows if r["route"] == route)
    results["latency_ms"]["focused"] = stats(r["total_ms"] for r in rows if
        cases[r["id"]]["group"] in ("semantic","attachment","people") and r["id"] not in (15,16,17,18))
    calls = [c for r in rows for c in r["calls"]]
    results["generation"] = dict(calls=len(calls), output_tokens=sum(c["output"] for c in calls),
        decode_tps=round(1000*sum(c["output"] for c in calls)/sum(c["decode_ms"] for c in calls),2))
    for trial in range(1,meta["repeats"]+1):
        g = [x for x in grades if x["trial"]==trial]
        groups = sorted({x["group"] for x in g})
        responses = [x for x in rows if x["trial"]==trial]
        summary = dict(passed={k:sum(x["passed"] for x in g if x["group"]==k) for k in groups},
                       answerable_passed=sum(x["passed"] for x in g if x["id"]<=40),
                       summary_threads=sum(x["coverage"]["threads"] for x in responses if x["coverage"]),
                       summary_messages=sum(x["coverage"]["messages"] for x in responses if x["coverage"]),
                       total_ms=stats(x["total_ms"] for x in responses),
                       retrieval_ms=stats(x["retrieval_ms"] for x in responses),
                       missed=sorted(x["id"] for x in g if not x["passed"]),
                       supported=sum(x["supported"] for x in g), citations=sum(x["citations"] for x in g),
                       leaks=sum(x["leaked"] for x in g),
                       recall5={m:round(mean(x[m] for x in g if m in x),5)
                                for m in ("vector","keyword","hybrid")})
        results["trials"].append(summary)
    results["unstable_ids"] = [i for i in cases if len({r["answer"] for r in rows if r["id"] == i}) > 1]
    output = json.dumps(results, indent=2)
    (folder/"metrics.json").write_text(output+"\n", encoding="utf8")
    print(output)


if __name__ == "__main__":
    report(Path(sys.argv[1]))
