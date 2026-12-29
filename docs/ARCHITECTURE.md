# Local email RAG

The [Phase 7 Drive extension](PHASE7.md) adds a second input path to the email architecture described here and in the Phase 6 PDF. Selected files enter the same index after export and local extraction. Search filters apply before ranking, and both source types share the same ownership checks.

## 01 / From mail to evidence

EML or Gmail  →  MIME and OCR  →  Nomic embeddings  →  PostgreSQL

### Input boundary
A Windows operator imports a trusted EML directory or links a Google account through Desktop OAuth. Gmail grants mailbox-wide read access. The app can limit ingestion by label and date. Initial sync fetches raw MIME. Later syncs use a history checkpoint and rescan if the history expires. Google access is needed for consent and synchronization. Local searches work offline.

### Text and provenance
The importer records sender, recipients, subject, UTC time and message identity. It prefers plain text, cleans HTML and trims quoted replies. Each attachment becomes a child document. PDF, DOCX, XLSX, PPTX, CSV and text readers preserve locations such as page, row or slide. Tesseract handles images and scanned pages. Extraction status makes partial failures visible.

### Repeatable indexing
A message key belongs to one user and one account. Content hashes and indexing versions let imports skip unchanged records. A changed message and its attachments are replaced in a transaction. Overlapping passages keep nearby context. Each chunk retains its document, ordinal and location so an answer can link back to the original passage.

### Model and storage choices
Nomic Embed Text produces compact 768-dimensional vectors. Separate search_document and search_query prefixes distinguish passages from questions. PostgreSQL 16.15 with pgvector 0.8.6 keeps vectors, full-text search, timestamps and ownership in one transaction boundary. Exact cosine search avoids approximate-index tuning on 138 demo chunks. Its cost grows with the eligible rows.

### Runtime and licenses
Python and FastAPI call Ollama on loopback. Ollama and FastAPI use MIT licenses. Qwen3 14B and Nomic Embed Text use Apache 2.0. PostgreSQL and pgvector use the PostgreSQL License. Windows provides DPAPI for stored secrets. The submission includes code and synthetic data. Setup obtains packages and model weights separately.

## 02 / From question to citation

Authenticated request  →  Scoped retrieval  →  Evidence selection  →  Source link

### Identity before retrieval
Argon2id verifies the password. A signed, short-lived bearer token identifies the owner. The API sets the owner inside each database transaction. PostgreSQL row security applies to the restricted application role. Composite keys keep parents and chunks under the same owner. A foreign source ID returns 404, including when the caller knows its exact URL.

### Route the question
The router identifies answer, list, latest and summary requests and resolves filters such as sender and date. For ranked search, PostgreSQL supplies up to 20 keyword hits and 20 cosine hits. Each rank contributes 1 / (60 + rank) to its chunk. Fusion avoids comparing raw scores on different scales. Lists collapse attachments into distinct emails. Latest-contact queries order eligible incoming mail by time.

### Keep answers grounded
Qwen3 14B runs at Q4_K_M to reduce memory use on the 24 GB test GPU. An 8,192-token context, temperature zero and disabled thinking suit short extraction. For fact questions the server checks returned text against evidence and can abstain. It builds the links itself. Opening a citation checks ownership again and shows indexed text with a parent link for attachments.

### Summarize across messages
A database cursor reads matching conversation data in batches of 64. The app groups messages by thread and orders them by time. Bounded model calls select sentence identifiers. Each thread contributes up to three extracts with room for the latest update. Coverage counts describe the messages considered. A short extract can omit details from a long conversation.

### Limits and next steps
The synthetic evaluation passed 36 of 40 answerable cases. Three missed answers and one extra citation point to evidence selection as the next target. Test varied real mail with consent before relying on these scores. For larger deployments, measure exact search and thread memory, isolate parsers, protect database files and test concurrent workload limits.
