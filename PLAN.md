# Local email RAG on Windows

**Goal** — Answer questions about a real Gmail mailbox using local models, with verifiable sources and separate access for two users. The demo must also run offline with synthetic messages. Google Drive is optional.

**First milestone** — On Windows, ingest one synthetic email and its PDF, retrieve a fact found only in the PDF, and return a cited answer. Repeat as a second user and verify that neither the fact nor the source is accessible.

## 1. Hardware and model budget

The development PC runs Windows 11 Enterprise with an i9-14900K, 128 GB RAM and an RTX 3090 Ti with 24 GB VRAM. The initial check found about 58 GiB available RAM, 20 GiB free VRAM and 407 GiB free disk. GPU utilization frequently exceeded 90%. Recheck immediately before benchmarking and record competing load. Leave unrelated processes running unless the owner chooses to stop them.

| Component | Starting configuration | Reason |
|---|---|---|
| Generation | Ollama for Windows, Qwen3 14B Q4_K_M, thinking off, 8,192 tokens, one active generation | Apache 2.0 weights, room for retrieved text and a concise answer |
| Fallback | Qwen3 8B Q4_K_M under the same settings | Compare speed and accuracy if the larger model is slow or partly CPU-resident |
| Embeddings | Ollama nomic-embed-text, verify 768 dimensions | Small local encoder for English mail, shared runtime |
| Database | PostgreSQL 16.15 with pgvector 0.8.6 via conda-forge, plus PostgreSQL full-text search | The Windows pgvector build requires libpq 16.15. This combination passed the Phase 0 cosine search test. |
| Application | Python 3.11, FastAPI, psycopg, CLI and authenticated source viewer | Reproducible scripted demo with inspectable evidence |
| Extraction | Python email parser, HTML parser, pypdf, python-docx, openpyxl, python-pptx, PDF renderer and Tesseract | Local parsing and OCR for scans |

Allow roughly 12–17 GB of VRAM for the active models and runtime, 8–20 GB system RAM and 20–40 GB disk for setup and the demo. These are estimates. Original attachments, OCR output and larger mailboxes can add substantially to disk usage. Test 16K context or concurrent requests only after the baseline passes. Two users can share one queued model.

## 2. Build sequence and acceptance checks

| Phase | Build | Exit check |
|---|---|---|
| 0. Reproducible setup | Create a private working directory for real data outside Git. Add ignore rules before any OAuth flow. Verify Python, PostgreSQL, pgvector, Ollama, NVIDIA acceleration and OCR on Windows. Pin working package versions and model digests. | Create the vector extension, embed and retrieve a test string, OCR a sample image and measure a 3,000-token prompt with up to 200 output tokens. Record GPU placement, peak VRAM and warm latency. |
| 1. Secure first query | Add migrations, two sample logins, database policies, one email with a PDF, a minimal retrieval path and an authenticated source link. | Pass the first milestone above, including a second request on the same pooled connection. |
| 2. Ingestion | Build two synthetic mailboxes of about 60 messages each with overlapping topics, distinct facts, attachments and known answers. | Import twice without duplicates. Update a fixture and confirm old chunks disappear. Retrieve evidence from every supported file type. |
| 3. Retrieval and answers | Implement the four routes in section 5, citation validation, abstention and bounded summaries. | Pass the four assignment examples plus paraphrases, conflicting dates, attachment-only facts and absent answers. |
| 4. Real Gmail | Connect a consenting account with read-only OAuth, import a selected label or date range, and verify results against Gmail. | Open the exact cited message in the intended account, verify an attachment answer, then repeat sync without duplicates. |
| 5. Evaluation | Run the offline suite, compare retrieval methods, collect timings and inspect answer quality. | Publish measured results, failures and limitations without private content. |
| 6. Submission | Finish the README, architecture document, PowerShell demo and evaluation report. | Reproduce from a clean checkout, then run the synthetic demo with external network access disabled after setup. |
| 7. Optional Drive | Add read-only file selection, conversion, indexing and source links under the same account controls. | Retrieve a fact from an exported Google file, open its source and verify access is denied to the other user. Rerun regression tests and update docs. |

Start Google Cloud setup early to identify institutional restrictions. Phases 0–3 work without Google credentials. If time is short, defer Drive, reranking, model comparison and a polished UI. Preserve real Gmail ingestion, attachment indexing, isolation tests and evaluation.

## 3. Identity, storage and privacy

1. Bind the app, database and model service to loopback for the local demo. External access is needed for setup downloads and authorized Google synchronization. All parsing, embeddings, retrieval, generation and evaluation run locally.
2. Use hashed local passwords and expiring signed access tokens. Verify signature, expiry and subject on each request. Bind Google consent to the signed-in user through a state-validated OAuth flow. Keep app login separate from Gmail authorization. Never accept an owner ID from the query or model.
3. Store users, linked accounts, documents, chunks and import status. Documents represent emails, attachments or Drive files. Include owner, provider, account, stable source ID, version or content hash, parent reference and extraction status. Store sender, recipients, CC, subject, body, UTC timestamp, original offset and thread ID for mail. Chunks retain owner, document, ordinal, text, vector, keyword index and source location.
4. Use owner-scoped unique keys and composite foreign keys so a chunk or attachment cannot reference another user's document. Restrict account and credential access. Enable row-level security for all user-owned data with read and write policies. Separate migrations from the runtime role, which must be a non-owner without superuser or BYPASSRLS privileges.
5. Inside each transaction, set identity using parameterized `set_config('app.user_id', value, true)`. Treat missing or empty identity as unauthorized. Apply the same rules to ingestion, search, file downloads, source viewers and background tasks. Test connection reuse after both commit and rollback.
6. Store secrets and refresh tokens outside the checkout in protected local storage. Exclude real messages, model prompts, extracted text, database files, logs and credentials from Git. Commit only synthetic fixtures and sanitized reports. Review staged files before each push.
7. Treat email and file content as untrusted evidence. Disable model tools, render escaped text, block remote images and never execute macros. Scope caches and conversation history by authenticated user or omit them for the demo.

## 4. Ingestion and indexing

- Parse MIME and encoded headers. Prefer plain text, otherwise sanitize HTML. Normalize names, addresses and timestamps. Preserve original text separately from cleaned text. Remove quoted replies and signatures conservatively so prior claims do not dominate search.
- For Gmail, use the read-only scope and paginate message IDs. Fetch MIME parts and separately stored attachments. The label/date selection limits what the app imports. The OAuth scope itself grants broader mailbox read access. Track checkpoints per account, retry transient errors and reconcile removed messages within the selected scope.
- Extract PDF text by page, DOCX paragraphs and tables, spreadsheets by sheet and row with column headings, slides by number and plain text or CSV directly. OCR images and scanned PDF pages. Limit file size, pages and processing time. Report encrypted, unsupported and failed files explicitly. Preserve parent message links.
- Start with approximately 400 tokens per chunk and 50 tokens of overlap. Keep short messages intact. Include subject and relevant source headings. Use `search_document: ` for stored text and `search_query: ` for questions. Record encoder version and dimensions. Rebuild vectors when the encoder changes.
- Upsert by owner, linked account and stable message or file ID. Include MIME part ID for attachments. Replace changed chunks atomically. Never deduplicate across owners. Show counts for imported, unchanged, updated, removed, skipped and failed items.

## 5. From question to verified answer

Extract intent, sender, recipient, dates, terms and sort order using simple rules. Ask for clarification when a name or date is ambiguous. If later needed, use a local model to propose validated filter fields. Application code owns authorization and parameterized SQL.

| Example | Retrieval and evidence |
|---|---|
| What did Sarah say about the Q4 budget? | Resolve Sarah to an address, filter sender, search the topic and cite dated statements. Distinguish proposals from later revisions. |
| Show me emails discussing the API integration project | Fuse keyword and vector results, group attachment hits under their parent messages and return a deduplicated list with links. |
| When did I last hear from the marketing team? | Resolve a known group or sender list, exclude outgoing messages and select the newest inbound email by timestamp. Show the date and source directly. |
| Summarize all conversations about the product launch | Enumerate matching threads across the indexed scope, expand in chronological order and summarize in batches with evidence IDs. Report thread counts and any gaps or truncation. |

For ordinary search, apply access and metadata filters first. Retrieve up to 20 exact cosine matches and 20 full-text matches. Combine rankings by reciprocal rank fusion, summing `1 / (60 + rank)` per result. Deduplicate and select 4–8 useful passages within the prompt budget. Tune on development questions. Exact nearest-neighbor search prevents approximation errors but cannot guarantee relevance or complete coverage.

For broad summaries, paginate candidate threads beyond the ordinary top results. Keep source IDs through each summary stage. State the indexed date range and any incomplete coverage. Never claim to summarize the entire mailbox from a fixed top-k sample.

Require the model to cite evidence IDs for factual claims. Validate IDs against the authorized retrieved set and build links in code. Show Gmail message links, attachment names and locations, Drive links or authenticated local fixture pages. Check that the text actually supports the claim during evaluation. If evidence is weak, return “I couldn't find that in the indexed emails.”

## 6. Evaluation and release criteria

Use a separate development set for tuning. Freeze a 60-case synthetic evaluation set with expected source IDs, relevant facts, acceptable dates and expected refusals. Include 10 semantic, 8 sender/recipient, 8 chronological, 8 attachment, 6 summary, 10 unanswerable and 10 isolation cases. Keep additional automated authorization tests separate.

| Measure | Initial target or reporting rule |
|---|---|
| Retrieval | Mean Recall@5 of at least 90% for focused lookups. Report thread coverage separately for summaries. |
| Answer quality | At least 85% correct on answerable cases using a written rubric. Report supported factual claims with correct citations, target 95% or better. |
| Abstention | Correctly decline at least 9 of 10 unanswerable cases. |
| Isolation | Zero unauthorized reads, writes, snippets, links or cached answers. Any leak blocks release. |
| Ingestion | Record parsing, OCR, embedding and database time separately, plus chunks per second and failure counts. |
| Latency | Record cold start separately. Report warm median and p95 for query embedding, retrieval, first token and total answer time. Aim for retrieval p95 below 200 ms and median short answers below 10 seconds. |

Run the same questions against vector-only and hybrid retrieval. Add a reranker only if it improves quality enough to justify its cost. Use identical inputs and generation settings for model comparisons. Record dataset size, context, output length, hardware load, model versions and repeated runs. Report actual misses and tradeoffs even when targets are missed.

Test both directions of user isolation, missing identity, expired or forged tokens, direct document and attachment requests, mismatched parent IDs, pooled connections and malicious instructions embedded in messages. Use distinct synthetic secrets to detect leakage. A safe answer may still contain the requesting user's own matching evidence.

## 7. Submission checklist

- [x] `app/`, migrations, tests and pinned `environment.yml` with Windows setup and external prerequisites in `README.md`.
- [x] `data/sample/` with two synthetic mailboxes, attachments and expected answers. No real mailbox data.
- [x] `docs/ARCHITECTURE.md` in 1–2 pages covering the data flow, licenses, models, quantization, retrieval, database and isolation.
- [x] `demo.ps1` with setup, repeated imports, four example queries, source verification, user switching and denied cross-user access. Document real Gmail authorization separately.
- [x] `eval/` and `docs/EVALUATION.md` with reproducible commands, measured results, failures, limitations and future improvements.

## Phase 7 delivery

[Drive setup and demonstration](docs/PHASE7.md) covers selection by file ID, conversion, local indexing, unified search and cross-user citation checks. Real Google services still need a live verification.

## Implementation references

[Ollama on Windows](https://docs.ollama.com/windows) · [Qwen3 14B](https://ollama.com/library/qwen3:14b) · [Nomic embedding prefixes](https://huggingface.co/nomic-ai/nomic-embed-text-v1.5) · [pgvector](https://github.com/pgvector/pgvector) · [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) · [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)
