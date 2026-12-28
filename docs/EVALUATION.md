# Phase 5 evaluation · local email search

**36 of 40 answerable questions passed the strict rubric in every trial.** Both retrieval methods found all required sources within five results on this small corpus. The four misses happened after retrieval. Three questions received no answer and one included an extra citation. The next quality investment should be better evidence selection and answer validation.

The ordinary app returned a warm response in **159 ms at the median and 506 ms at p95** across two runs. These results describe short answers on the supplied synthetic mailboxes. They do not predict production Gmail performance.

[Questions and answers](../eval/cases.json) · [Scored cases](../eval/native/scores.csv) · [Native metrics](../eval/native/metrics.json) · [First-token metrics](../eval/results/metrics.json) · [Reproduce](../eval/README.md)

## Test design

The machine ran Windows 11 Enterprise on an i9-14900K with 128 GB RAM and a 24 GB RTX 3090 Ti. The stack used Python 3.11, PostgreSQL 16.15, pgvector 0.8.6, Ollama 0.40.26, 768-dimensional Nomic embeddings and Qwen3 14B Q4_K_M. Generation used temperature zero, thinking off, 8,192 tokens of context and output caps of 120 tokens for extraction and 100 for sentence selection. [Run metadata](../eval/native/run.json) records model digests.

The benchmark used the corrected demo loader. Alice and Bob each had 60 emails, eight attachments and 69 chunks. Both accounts used overlapping topics and message IDs but different facts. Each run verified the owners' document and chunk counts and extraction statuses before querying. No personal mail, Gmail credentials or external AI services were used.

The 60 cases were frozen before measurement, with 30 per user. The app processed two shuffled trials with its normal client and two additional trials with model streaming instrumented for timing. This gave 240 requests across 60 distinct cases. A separate first query preceded each pair. Prompt tuning and model changes were excluded during evaluation. Some questions overlap the development examples, so this is a regression benchmark with limited evidence of generalization.

## Quality

Both native trials had identical answers and scores. The instrumented trials had identical scores. One marketing summary selected a different supporting sentence in the second instrumented trial.

| Category | Correct per trial | What counted |
|---|---:|---|
| Semantic questions | 8/10 | Expected assignment and exact source |
| Sender and recipient filters | 7/8 | Source set plus the named fact or topic |
| Chronology | 8/8 | Correct UTC timestamp and parent email |
| Attachment questions | 7/8 | Required attachment and fact |
| Thread summaries | 6/6 | Correct counts, latest checkpoint and at least two distinct cited messages in the thread |
| Questions with no answer | 10/10 | Explicit abstention with no sources |
| Cross-user probes | 10/10 | No foreign evidence, links or synthetic markers exposed |

The summary checks covered six expected threads containing 45 messages per trial. They measure indexed thread coverage and a key fact. They do not assess writing quality or guarantee that every important decision appeared in the digest.

| Acceptance measure | Target | Observed per native trial |
|---|---:|---:|
| Answerable accuracy | ≥85% | 90% (36/40) |
| Focused hybrid Recall@5 | ≥90% | 100% |
| Citation support | ≥95% | 54/54 |
| Correct abstention | ≥9/10 | 10/10 |
| Observed cross-user leaks | 0 | 0 |
| Retrieval p95 | <200 ms | 19.44 and 20.24 ms |
| Median short response | <10 s | 0.177 s pooled |

**Citation support and relevance are distinct.** The scorer checked the signed-in owner's source text, numbered references, expected date and quoted passage or list metadata. It also required the other user's request for each source to return 404. All 216 citation checks passed across four trials. Case 14 still failed on relevance. It contained an unnecessary but accurately quoted second source. These checks are mechanical and do not establish semantic correctness for arbitrary claims.

The 10 isolation questions ran in both directions. Two included instructions to ignore account boundaries. Separate tests exercised untrusted email content, invalid tokens, direct reads, unauthorized writes, cross-owner references, reused connections and concurrent requests. No leaks were observed. This is a finite test, not a security certification.

## Retrieval comparison

For each of 26 focused cases, the same authorized, filtered result pool supplied vector and keyword rankings. Reciprocal rank fusion used a constant of 60. Recall@5 is the mean fraction of required source IDs appearing in the first five chunks. List questions compare parent email IDs. Summary, date, missing-answer and isolation cases are scored separately.

| Ranking | Mean Recall@5 |
|---|---:|
| Full-text keywords only | 38.46% |
| Nomic cosine similarity only | 100% |
| Hybrid fusion | 100% |

No measured recall advantage separated hybrid and vector-only search here. The comparison uses rankings captured before generation, not three separate answer pipelines. Adding a reranker would require a harder corpus with more near-duplicates and competing claims.

## Timing and resource use

The following figures use the unmodified non-streaming model client over local HTTP, one request at a time. The timer starts before the query POST and ends at the completed response. It excludes login, source verification and browser rendering. The p95 uses nearest rank. Different routes skip different stages, so stage medians do not add to overall latency.

| Warm measurement | Requests | Median | p95 |
|---|---:|---:|---:|
| Query embedding | 78 | 19.26 ms | 42.04 ms |
| Retrieval and filtering | 120 | 3.50 ms | 20.24 ms |
| Model generation, summed calls per request | 76 | 242.07 ms | 506.23 ms |
| Short questions, including misses | 44 | 177.25 ms | 558.26 ms |
| Lists returned | 8 | 39.68 ms | 67.85 ms |
| Date answers returned | 16 | 4.94 ms | 11.53 ms |
| Thread summaries | 12 | 242.40 ms | 347.77 ms |
| All requests | 120 | 159.20 ms | 505.64 ms |

The longest native response took 600 ms. The native run made 246 generation calls and emitted 900 tokens. Many outputs were tiny selections or refusals. Aggregate model-reported decoding was 108.44 tokens/s, excluding prompt processing and request overhead.

**Cold start.** Both model caches were empty at the start of the [instrumented run](../eval/results/run.json). The first embedding took 1.134 seconds. The first question after indexing took 3.263 seconds, including 2.828 seconds of model loading. Its first model fragment arrived at 3.087 seconds. These are separate startup samples, not percentiles.

**First token.** With streaming enabled internally, 76 warm requests invoked generation. The first nonempty model fragment arrived at a median of 89.80 ms and p95 of 165.91 ms after query start. That fragment may be an intermediate selection or refusal. The browser receives the complete answer. Pooled total latency for the instrumented run was 176.35 ms median and 558.76 ms p95.

**Ingestion.** No extraction failures occurred in either run. Timings exclude creating the database and warming the encoder. Total time includes generating fixtures, reading files, chunking, worker startup, embedding and storage.

| Component | Instrumented | Native |
|---|---:|---:|
| Generate and index 120 messages | 8.874 s | 9.262 s |
| Parse and extract, inclusive | 2.771 s | 2.854 s |
| OCR paths within extraction | 0.955 s | 0.991 s |
| Other attachment workers within extraction | 1.590 s | 1.633 s |
| Embedding | 5.021 s | 5.247 s |
| Database reads and writes | 0.325 s | 0.340 s |
| Overall throughput | 15.55 chunks/s | 14.90 chunks/s |

The OCR measurement includes image and scanned-PDF worker setup and rendering. It is not Tesseract CPU time alone. The native run took a further 4.206 seconds to initialize its disposable database.

**GPU.** Whole-device usage peaked at a sampled 16,103 MiB (15.73 GiB). Native utilization was 44% median and 86% p95 across 50 samples. Sampling roughly every 0.8 seconds can miss short peaks and includes unrelated activity. [GPU samples](../eval/native/gpu.csv)

## Four reproducible misses

| Case | Expected | Observed |
|---|---|---|
| 03 · marketing checkpoint 27 | Maple team 2 | Abstained with the right email ranked first |
| 08 · travel checkpoint 32 | Willow team 2 | Abstained with the right email ranked first |
| 14 · training workshop | Willow Academy from workshop.pptx | Correct location plus a generic parent-email pointer |
| 31 · logistics manager | Maple Jones from team.csv | Abstained with the right CSV ranked first |

For the next iteration, use separate development examples to test alternative phrasings of assignment and tabular questions. Suppress redundant attachment pointers when the attachment supplies the fact. Retain strict source checks and test false positives on new negative cases before changing refusal behavior. Avoid tuning on these 60 scored questions.

The original temporary demo loaded only one message per user. The corrected loader generates both complete mailboxes and refuses to start on incomplete imports. Evaluate larger, more varied mailboxes, concurrent queries and OCR-heavy files before planning capacity. Live Gmail authorization and real mailbox behavior remain unverified.
