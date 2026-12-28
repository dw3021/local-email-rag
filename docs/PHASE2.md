# Phase 2 · EML import and persistence

[Setup and commands](../README.md) · [Importer](../app/ingest.py) · [Tests](../tests/test_phase2.py)

## Reproducible sample

The repository includes two mailboxes of 60 synthetic messages, covering plain text, HTML, encoded subjects, time offsets, CC, reply references, signatures and quoted history. Each has eight attachments. Both mailboxes share Message-IDs by design. Run `python -m app.fixtures` from the checkout root to rebuild the sample folders. This overwrites the numbered synthetic EML fixtures only. Keep real email outside Git.

| Search terms | Alice | Bob | Cited source |
|---|---|---|---|
| approved Q4 budget | $42,500 | $19,700 | decision.pdf · page 1 |
| launch venue | Maple Hall | Willow Hall | brief.docx · paragraph text |
| stage sponsor | Maple Arts | Willow Arts | brief.docx · table 1 |
| supplier order number | Maple-871 | Willow-871 | orders.xlsx · Purchasing row 2 |
| training workshop | Maple Academy | Willow Academy | workshop.pptx · slide 1 |
| logistics manager | Maple Jones | Willow Jones | team.csv · row 2 |
| shuttle departs | Maple Station | Willow Station | travel.txt |
| Gallery | Maple Gallery | Willow Gallery | poster.png · English OCR |
| Library | Maple Library | Willow Library | scan.pdf · page 1, English OCR |

The live suite checks each row against the application's first retrieved chunk, plus a body-only query for each mailbox. The two budget questions additionally run through Qwen and the authenticated HTTP source endpoints after a database restart. The remaining rows test retrieval, not answer generation. These are controlled examples, not an accuracy estimate for real email.

## Persistence and updates

- A first import per mailbox should report 60 imported messages, eight indexed attachments and 69 chunks. One Word file has both paragraphs and a table. Repeat imports of unchanged fixtures report 60 unchanged messages per user and write no chunks.
- Each email has an owner, account label and Message-ID. A missing Message-ID falls back to the relative file path. Each attachment has its own MIME traversal index. Reusing a Message-ID inside the same account replaces its previous version. Renaming an ID-less file or changing a Message-ID creates a new identity.
- The importer compares SHA-256 content digests and the installed embedding model digest. Changes replace the whole message tree in one transaction. An embedding or SQL failure leaves the prior tree intact. A failed extraction is recorded on that attachment while readable parts stay searchable. Failures and timeouts are retried on reimport. Reimport all accounts after changing embedding models.
- Removed attachments disappear when the parent message is reimported without them. Missing EML files do not trigger mailbox deletions. The import is additive, not a mirror.
- The database stores original decoded body text, cleaned text, metadata, extracted attachment text and vectors. It does not archive attachment binaries. The original date header retains its offset. Timestamps without a known time zone are left unset.
- The Windows user operating the CLI administers the database. Windows DPAPI protects the cluster password. Database contents are not encrypted by the app. Restrict the directory to the operator and use protected local storage. Copying the database to another Windows account may make its startup key unusable. Retain the source mail independently.

## Extraction limits

The importer handles one EML file at a time, up to 25 MiB per message. It considers up to 25 attachments for extraction, with an 8 MiB per-file limit and a 35-second child process timeout. Office ZIP contents are limited to 32 MiB expanded. PDF processing is capped at 50 pages, slides at 100 and OCR images at 16 megapixels. The child process limits execution time but does not sandbox untrusted parsers. Use trusted samples for this milestone.

PDF pages with no extractable text use Tesseract. Mixed text-and-image pages may omit text embedded in images. Office support covers DOCX paragraphs and tables, cached spreadsheet values with a header row, and slide text shapes. TXT and CSV use UTF-8. English OCR supports common raster formats. Password-protected PDFs, unsupported formats and extraction failures receive a status instead of searchable placeholder text. Archive traversal, nested mail import, legacy binary Office formats and Gmail synchronization are outside this phase.

Chunks use a word and character approximation for the token budget, with up to 38 overlapping words. The API searches a single authorized result using full-term matching followed by cosine distance. Multi-result ranking and thread summarization remain Phase 3 work.
