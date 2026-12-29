# Local Email RAG | System architecture

## 01 / Building the local index

Sarah’s email says, “See the attached decision.pdf for the decision.” The budget figure appears only in the PDF. To answer Alice’s question later, the app needs to index the attachment and remember which email it came from.

Email and Drive  →  Extract text  →  Embed passages  →  PostgreSQL

### What stays on the computer
The app runs on Windows. Python imports the files, FastAPI serves the browser interface, and Ollama runs both models locally. You can import EML files directly or connect Gmail and Drive through separate read-only OAuth grants. Each grant covers the whole account, but you choose which Gmail labels or dates and which Drive file IDs to import. Once the models and files are on disk, you can search offline.

### How attachments and Drive files share an index
The parser cleans each email and records its sender, recipients, subject, UTC timestamp and thread ID. It links each attachment to that email. Google exports Docs, Sheets and Slides as DOCX, XLSX and PPTX. The same local code can then read a spreadsheet from Drive or an email attachment and preserve the sheet and row for citations. Tesseract reads images and scanned PDF pages.

### Matching different ways of asking the same thing
Someone searching for “spending limits” may need a file titled “Q4 budget.” I chose Nomic Embed Text because it can match related wording locally. It maps questions and overlapping passages to 768-dimensional vectors, about 3 KiB each before database overhead. The importer prefixes the title, location and passage with search_document. Questions use search_query.

### Why PostgreSQL and pgvector
Keeping text and vectors in PostgreSQL 16.15 lets both searches use the same ownership rules. The documents table holds each source. The chunks table links passages to their sources and stores vectors and searchable terms. A GIN index supports keyword lookup. With pgvector 0.8.6, exact cosine search is practical for the demo, though each query scans more vectors as the collection grows.

### What happens when a file changes
Gmail sync resumes from a history checkpoint and rescans if it expires. Drive checks selected files on demand. The app compares mail content hashes or Drive file versions along with the embedding model ID. For a changed file, it computes the new vectors first, then replaces the old records in one transaction.

> Windows DPAPI protects saved credentials. The database still holds readable text. If someone withdraws Drive access, a local copy may remain searchable until a successful sync or unlink.

## 02 / From question to citation

Alice asks, “What did Sarah say about the Q4 budget?” The app checks the sender before asking the model to read the attachment. That matters here because Sarah’s name never appears in the PDF.

Verify identity  →  Route question  →  Rank passages  →  Cite source

### Which records can Alice see?
FastAPI verifies Alice’s password with Argon2id and issues a signed JWT that expires in 15 minutes. The API uses her identity from that token for each database transaction. PostgreSQL row-level security restricts the application to Alice’s records. Composite keys prevent an attachment or passage from pointing to another user’s document.

### How the app interprets the question
The English query rules pick out Sarah as the sender and Q4 budget as the topic. If Alice’s mail contains several matching addresses, the app asks her to specify one. General questions and lists can search email and Drive together or just one source. For a question about when Sarah last wrote, SQL sorts incoming mail by date and returns the answer without calling a model.

### How the PDF reaches the model
Within Alice’s filtered results, PostgreSQL returns up to 20 keyword matches and 20 passages ranked by cosine similarity. Reciprocal rank fusion gives each passage 1 / (60 + rank) for each list it appears in. That rewards passages that rank well in both searches, even though the two scoring scales differ. In an email list, attachment matches appear under their parent message.

### Why Qwen3 14B with Q4_K_M quantization
I chose Qwen3 for short extraction tasks. The 4-bit version fits on the 24 GB test GPU alongside Nomic and the context cache. Ollama uses an 8,192-token context, temperature zero and thinking disabled. For facts, the server checks that the answer appears verbatim in the passage. If no quote passes, it declines to answer. For summaries, Qwen selects sentence IDs and the app keeps up to three excerpts per thread or file, including the latest update.

### Where the system fell short
Each trial scored 36/40 on answerable questions across 120 emails and 16 attachments. The app declined three questions despite ranking the right source first and added one unnecessary citation. Ten isolation tests found no leaks. Drive tests simulated Google responses but ran local parsing and inference. Live consent and sync remain untested for Gmail and Drive.

> Alice can open page 1 of decision.pdf to verify Orion’s $42,500 budget. The server builds the link from the document ID and checks ownership again when it opens. Bob gets HTTP 404 for Alice’s link. His own decision.pdf shows $19,700 for Cedar.
