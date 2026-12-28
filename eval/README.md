# Reproducing Phase 5

Run commands from the checkout root. The [frozen cases](cases.json) define two users, 60 questions, expected facts and source identifiers. Identifiers use the numbered EML file within the case owner's mailbox. A suffix such as `01/decision.pdf` means the attachment inside 01.eml. No account credentials or live mailbox data belong in this folder.

## Offline scoring

Use Python 3.11. The scorer uses only the standard library. It checks the case hash and requires one entry per case per trial. To avoid changing committed files, copy a result directory first.

```powershell
Copy-Item -Recurse eval/native "$env:TEMP/rag-rescore"
python -m eval.score "$env:TEMP/rag-rescore"
```

## New runs

Activate the environment from the root README. Start local Ollama on port 11434 with Nomic and Qwen3 14B installed. The benchmark expects Windows, PostgreSQL, Tesseract, Arial and nvidia-smi. Close competing GPU work if practical. Use a new output path each time. For a cold start, wait until the models have expired from `ollama ps`. The runner never unloads a model. It records any test models already resident.

```powershell
$env:PYTHONUTF8 = "1"
python -m eval.run --output "$env:TEMP/rag-stream" --repeats 2
python -m eval.score "$env:TEMP/rag-stream"
python -m eval.run --native --output "$env:TEMP/rag-native" --repeats 2
python -m eval.score "$env:TEMP/rag-native"
```

Each run uses the demo's fixture generator, real attachment workers, a fresh disposable cluster, two temporary logins and HTTP on an ephemeral loopback port. Questions are shuffled using seeds 501 and 502. Only one request runs at a time. The same synthetic data may yield different timings and selected sentences. No remote AI or Google service is used.

- [native](native/) uses the application's usual non-streaming generation. Use these results for user-facing latency.
- [results](results/) measures the first nonempty model response fragment before reassembling the output. It uses the same prompts, context and generation limits. The viewer still receives a single completed response.
- `run.json` records environment, model digests, setup and a separate first request. `gpu.csv` samples the whole device including unrelated activity. `observations.jsonl` records responses, evidence, rankings and durations. `scores.csv` and `metrics.json` are derived from those observations.
- The optional live regression tests use local models and simulated Gmail. Run `python -m pytest -q`, then repeat with `$env:RAG_LIVE="1"`. Run `node tests/viewer.mjs` for the simulated viewer interaction checks.

See the [report](../docs/EVALUATION.md) for scoring rules and caveats.
