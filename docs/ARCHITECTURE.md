# Local Email RAG — Architecture Document

## 1. System Design & Component Choices

Local Email RAG is an open-source, multi-user retrieval-augmented generation (RAG) system for Windows 11 x64. Parsing, OCR, embedding, retrieval and generation all run locally. Network access is needed for initial setup and optional read-only Google synchronization. Tests used simulated Google responses. Live account verification is still pending.

| Component | Open-Source Choice | Role in Pipeline |
| :---- | :---- | :---- |
| **Local LLM & Embeddings** | Ollama (qwen3:14b + nomic-embed-text) | Runs both inference models locally on loopback, sharing one queued GPU runtime (about 12–17 GB VRAM on a 24 GB RTX 3090 Ti). |
| **Vector & Metadata Store** | PostgreSQL 16.15 + pgvector 0.8.6 | Stores users, hierarchical email/attachment/Drive records, 768-dim vectors, full-text search indexes, and Row-Level Security policies. |
| **Ingestion & Conversion** | Python MIME/HTML parsers, Office libraries, pypdfium2, Tesseract 5.5.6 | Parses local .eml archives, Gmail messages (read-only OAuth), and exported Google Drive files (Docs/Sheets/Slides converted to Office formats plus PDFs, CSVs, text, and OCR for scanned PDFs/images). |
| **Application & Viewer** | FastAPI, Uvicorn, Vanilla JS | Serves an authenticated local web viewer and operator CLI that return verifiable citation links back to the exact email, attachment page/location, or Drive file. |

### End-to-End Pipeline

* **Ingestion & Sandboxed Parsing:** Emails are parsed for sender, recipients, CC, subject, cleaned body, and UTC timestamp (preserving raw text separately and stripping scripts, signatures, and quoted replies). Attachments and Drive files are extracted inside resource-bounded child processes (8 MB file cap, expanded archive cap, page/row limits, 35s timeout) with lazy OCR fallback for scanned PDFs.
* **Chunking & Atomic Indexing:** Text is split into overlapping chunks of up to 300 text units (targeting about 1,450 characters) prefixed with subject and attachment headings, embedded in batches before opening a write transaction, and upserted atomically by content and encoder digest so re-imports skip unchanged items and updates cleanly remove stale chunks.
* **Routed RAG & Grounded Responses:** A rule-based router classifies queries into four paths—**Chronological** (direct SQL timestamp lookup, no LLM), **Listing** (keyword hits and semantic matches scoring at least 0.70, grouped by parent message or file), **Focused Q&A** (hybrid search + verbatim sentence extraction), and **Thread Summaries** (streaming all matching threads + schema-constrained sentence-ID selection). Every answer is validated against authorized database records and paired with clickable source links; weak evidence triggers an explicit abstention (“No matching evidence.”).

---

## 2. Embedding Model Selection Rationale

The system uses **nomic-embed-text:latest** (768 dimensions) served through Ollama:

* **Local Footprint & Shared Runtime:** Its small memory footprint lets it stay co-resident alongside the 14B generation model on a single 24 GB GPU without forcing model swaps, while sharing the same Ollama runtime.
* **Asymmetric Retrieval Support:** It supports task-specific prefixes (search_document: for indexed passages and search_query: for user questions), improving retrieval alignment for short questions over longer email and attachment passages.
* **Reproducible Re-Indexing:** The encoder digest is stored per document so the next import or sync rebuilds embeddings when the encoder changes.

---

## 3. LLM Selection & Quantization Strategy

The system uses **qwen3:14b (Q4_K_M quantization)** with thinking disabled, temperature 0, and an 8,192-token context window (qwen3:8b Q4_K_M is a proposed lower-VRAM alternative, not an automatic fallback):

* **License & Quality-to-VRAM Balance:** Qwen3 14B uses Apache 2.0 open weights and provides strong instruction following and structured JSON compliance. At Q4_K_M quantization, the model plus KV cache fits comfortably within a 12–17 GB active VRAM budget alongside nomic-embed-text, leaving headroom on a 24 GB GPU.
* **Inference settings:** Disabling thinking mode (think=False) and capping generation length keeps warm response times low while avoiding verbose reasoning drift.
* **Source verification:** Qwen3 14B performs strict extractive QA (copying the exact answering sentence or returning NONE, tolerating minor punctuation/whitespace drift while keeping numbers and currency strictly literal) and JSON-schema sentence-ID selection for thread summaries. The model has no tools. Quote checks establish provenance but cannot guarantee relevance.

---

## 4. Vector DB Choice & Configuration

**PostgreSQL 16.15 with pgvector 0.8.6** was selected (matching the preferred store) because email RAG is inherently relational, metadata-heavy, and security-sensitive:

* **Unified Relational + Vector Storage:** Emails, child attachments, Drive files, sync checkpoints, and text chunks live in one ACID-compliant database. Parent-child joins automatically attach email sender, subject, and timestamp metadata to attachment-only hits.
* **Hybrid Retrieval Configuration:** Each chunk stores both a vector(768) embedding and a stored generated tsvector column ('simple' configuration) with a GIN index. Queries apply tenant and metadata filters first, retrieve up to 20 exact cosine matches and 20 full-text matches, and merge them via Reciprocal Rank Fusion (1 / (60 + rank)).
* **Exact Search vs. ANN:** Exact cosine scans eliminate approximate-index recall loss on small-to-medium personal mailboxes while keeping retrieval latency low. A pool of up to four connections supports concurrent reads and logins.

---

## 5. Multi-User Implementation & Security Approach

Multi-user isolation is enforced directly by PostgreSQL rather than relying on application-layer query filters:

* **Token-Based Authentication:** Users log in with passwords that FastAPI checks against Argon2id hashes from a restricted SECURITY DEFINER function. A dummy hash check reduces timing differences for unknown accounts. Authenticated requests present expiring HS256 JWTs; owner identity is never accepted from query inputs or model outputs.
* **Transaction-Local Row-Level Security (RLS):** The runtime database role has no superuser or BYPASSRLS privileges and no direct access to the credentials table. Every request opens a transaction that binds the authenticated user ID locally to that transaction alone. All user-owned tables enforce RLS for both reads and writes, automatically clearing identity on commit or rollback so pooled connections never leak state.
* **Structural & Cross-User Guarantees:** Composite (owner, id) primary and foreign keys prevent cross-tenant parent-child attachment or chunk references at the schema level. Cross-user queries return empty results, and direct cross-user citation requests return HTTP 404.
* **Protected OAuth & Untrusted Content:** Windows DPAPI protects the local cluster password and OAuth refresh tokens. Token encryption also uses the owner and account as additional input. The web viewer renders all evidence as plain text (never raw HTML) to prevent XSS.

---

## 6. Compute-Constrained Tradeoffs & Future Improvements

Measured performance metrics (embedding throughput, retrieval latency, answer generation time, Recall@5, and abstention accuracy) are tracked separately in the [evaluation report](EVALUATION.md). Several current design choices are deliberate tradeoffs to fit a single 24 GB GPU and serialized local inference; with additional compute headroom, six upgrades are worth testing:

1. **Cross-Encoder Reranking:** Add a neural reranker over the top hybrid candidates to boost top-result precision and reduce sequential LLM extraction calls (currently deferred due to VRAM contention and latency).
2. **LLM-Assisted Query Planning:** Replace regex routing with a small schema-constrained router model to handle relative dates, complex filters, and paraphrased single-message lookups while keeping authorization and SQL in code.
3. **Multi-Passage Synthesis with Verification:** Move beyond single-sentence extraction using a stronger reasoning model paired with an entailment verifier so the system can synthesize across multiple emails while checking each claim against the evidence.
4. **Vision-Language Document Parsing:** Replace Tesseract OCR on scanned PDFs and complex tables with an offline batch VLM worker to preserve multi-column layouts and tabular structure without blocking interactive queries.
5. **HNSW Indexing & Concurrent Serving:** Replace exact linear vector scans and serialized inference with approximate nearest-neighbor indexing (pgvector HNSW) and a continuous-batching serving engine to scale to mailboxes with 100,000 or more messages and concurrent users.
6. **Longer Context & Multilingual Encoders:** Expand context to 16K–32K tokens for single-pass thread summaries and adopt a multilingual dense+sparse encoder for non-English mailboxes.
