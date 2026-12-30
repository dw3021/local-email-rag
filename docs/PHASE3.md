# Phase 3 · retrieval and citations

## Query behavior

The viewer and API share the same query endpoint. Send a JSON object with a question and an optional source filter (all, email or drive) to `POST /query` using the signed bearer token. The app derives identity from that token. Every database lookup, including contact resolution, thread expansion and opening a citation, runs under row-level security.

| Route | Matching and output |
|---|---|
| Answer | Use up to six distinct passages. Qwen extracts a verbatim answer or declines. For a named sender, show up to four supported statements in date order so a revision can be checked against the original. |
| List | Return up to ten distinct parent messages with a date, sender, subject and evidence link. A match inside an attachment links to the attachment. Lists without a topic use newest-first ordering. |
| Date | For earliest or latest questions, order timestamped matches in SQL. Skip known outgoing addresses. Date lookups do not invoke the LLM. |
| Summary | Identify matching account and thread pairs, fetch the in-scope conversation including follow-ups, then produce up to three cited extracts per thread. Report counts, date span and known gaps. |
| Clarify | Ask for a complete address when a name matches multiple addresses, or for an explicit date when the requested range is ambiguous. |

“Show the first email from Sarah about the budget” returns a dated message. “What did Sarah say in her first email about the budget?” selects the earliest dated message matching the topic by full-text search, then ranks passages within that message for extraction. A summary defaults to email. Ask “Summarize emails and Drive files about launch” to include both and see separate file and thread counts.

### Filtering and ranking

The parser recognizes common English patterns such as “from Sarah”, “to Pat”, “attachments only”, “on 2025-11-01”, “since”, “before”, “through” and “between … and …”. Recipients include To and CC. Date ranges use UTC days. “Since” and “through” include the specified day. “After” and “before” exclude it. Relative dates need clarification. A group label such as marketing resolves against indexed sender names and addresses. No external directory is accessed.

For ordinary topic queries, apply filters to the parent message. Rank up to 20 PostgreSQL full-text hits from the body, subject and filename, plus up to 20 exact cosine neighbors using Nomic embeddings. Each ranked list contributes `1 / (60 + one-based rank)` per document and chunk ordinal. The fusion uses ranks so lexical and vector scores need no common scale. Lists retain keyword matches and semantic hits with cosine similarity of at least 0.70 in fused order. This cutoff is provisional. Results are deduplicated by parent message or file.

The answer model receives no tools. For sender-filtered questions the database verifies the sender before the model sees the topic, since the sender's name may be absent from an attachment. The server tolerates whitespace, typographic quotes, dash styles and a final period when locating the quote. It returns the original passage span, keeping numbers and internal punctuation intact. This verifies provenance but cannot guarantee relevance. An unsupported answer returns an empty source array.

### Conversation coverage

A PostgreSQL cursor reads matching threads in pages of 64 rows, independent of the 20-hit search cap. Matching requires the topic terms to occur together in a searchable chunk with its headings. Filters remain active during expansion. Thread identifiers are scoped by account and user. The application collects the matching text in memory before releasing the database connection, so very broad summaries can use more RAM.

The digest is extractive. It deduplicates repeated sentences, orders them by timestamp and reduces batches of up to 12 candidates or 4,800 characters. Qwen selects local sentence indices. Invalid indices are discarded and the final candidate is preserved through each reduction. Short threads need no model selection. Undated messages sort last. Counts describe matching indexed messages, not every email a user may have received. Missing imports, unrecognized synonyms and incomplete thread references can affect coverage. In-scope undated messages and unindexed attachments are flagged.

### Citations and verification

Numbered references map to the response's ordered `sources` array. Imported records include the selected excerpt, location, date, subject, sender and chunk ordinal. Legacy disposable fixtures have only the file, page and local URL. The viewer sends its authorization header again when following a link. A missing or inaccessible source returns 404. The links resolve the current local record, so reimporting a changed document may replace an older excerpt.

Run the two [integration commands](../README.md#run-the-integration-checks) with and without `RAG_LIVE=1`. The live run checks the four example queries, rephrasings, abstention and source access on both synthetic mailboxes. Separate deterministic tests cover ambiguous contacts, conflicting budgets, invalid model indices, duplicate rankings, cross-account thread IDs, date boundaries and 75 messages across cursor pages. The optional `node tests/viewer.mjs` test uses a simulated DOM to check navigation and logout races. It does not test rendering in a real browser.
