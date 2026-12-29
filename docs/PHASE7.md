# Search email and Google Drive together

## Try the offline demo

Follow the [Windows setup](../README.md#run-the-synthetic-demo) first. The two commands below use disposable databases. They generate email and Office files locally and never sign in to Google.

~~~powershell
pwsh -NoProfile -File .\demo.ps1 -Drive
pwsh -NoProfile -File .\demo.ps1 -Drive -Serve
~~~

The first command checks the answers and opens each citation with both logins. The second starts the viewer at [127.0.0.1:8000](http://127.0.0.1:8000/). Stop any other viewer first. Each account has 60 emails, eight attachments and three simulated Drive exports.

| Question | What to look for |
| --- | --- |
| Where is the launch rehearsal? | Alice gets Juniper Hall. Bob gets Birch Hall. Open the cited document. |
| Show emails and Drive files about launch | Look for email subjects and a Drive rehearsal document in one list. |
| Show badge printer | Inspect Equipment row 2 in the spreadsheet. Alice's printer is Juniper-42. |
| Show keynote | Read slide 1 of the presentation. |

Switch the source selector to repeat a search in just one collection. Generic fact and list questions search both by default. Explicit email wording limits the default search to mail. Use “Drive files” or choose Google Drive only for file searches. Date and summary queries default to mail. In Drive mode dates refer to the last modification and summaries group passages by file. Sender, recipient and attachment filters apply to mail. The API accepts an optional `source` of `all`, `email` or `drive` in POST /query.

## Connect selected files

Use an existing local login with a persistent mailbox. Stop its server first. Enable the Google Drive API in your Google Cloud project, configure consent and test users, and save a Desktop OAuth client JSON outside the repository. This authorization is separate from Gmail. The [drive.readonly scope](https://developers.google.com/workspace/drive/api/guides/api-specific-auth) allows reading across the account. The application requests only the file IDs you supply. Choose trusted documents you have permission to index.

For a Docs URL containing `/document/d/FILE_ID/edit`, copy only FILE_ID. Replace the sample values below. Repeat --file-id for each file. A new link replaces the selection and immediately removes previously selected files left out of the new list from this local index.

~~~powershell
$address = "your-account@gmail.com"
$client = "D:\Private\drive-desktop.json"
micromamba run -n local-email-rag python -m app.mailbox drive-link reviewer --email $address --client $client --file-id FIRST_ID --file-id SECOND_ID
micromamba run -n local-email-rag python -m app.mailbox drive-sync reviewer --email $address
micromamba run -n local-email-rag python -m app.mailbox serve
~~~

Enter your local app password at the terminal. Choose the same Google address in the browser. The app checks the Google profile at link time and before syncing. It stores a Windows DPAPI-protected refresh credential bound to the user and Drive account. Migration 004 applies row security to the link table. File passages use the same owner policies as email.

Stop the viewer before repeating drive-sync. Each run checks metadata for each selected ID. An unchanged version, name, MIME type, modification time and encoder skip the download and embedding work. Changed files replace their old passages in a transaction. Sync runs on demand, one file at a time. Missing (404), trashed, download-disabled, oversized or unreadable files are removed from search when detected and reported as skipped. A skipped file produces a nonzero CLI exit. Network errors and other failed HTTP requests interrupt sync. Earlier updates can persist and old copies can remain readable until you sync successfully or unlink. Local search does not check Google permissions on every read.

To delete this account's local Drive index and link, stop the server and run the following command. It leaves email and the original Drive files intact. Revoke the OAuth grant separately in your Google account if desired.

~~~powershell
micromamba run -n local-email-rag python -m app.mailbox drive-unlink reviewer --email $address --remove-local-data
~~~

## Conversion and citations

Google's [export API](https://developers.google.com/workspace/drive/api/guides/ref-export-formats) converts Docs to DOCX, Sheets to XLSX and Slides to PPTX. For ordinary uploads the client [downloads the content](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/get) directly. It accepts supported Office formats, PDF, CSV, plain text and common raster images. Folders, shortcuts and recursive discovery are outside this version.

The local extractor limits downloads to 8 MiB per file and extraction to 200,000 characters. Tables, cached spreadsheet values, slide text and OCR can omit visual details. The existing Nomic encoder embeds title, section and text into 768 dimensions. PostgreSQL ranks authorized passages using keyword and cosine search. Opening a citation checks ownership again. Real files offer a link to the current Drive original, which may have changed since indexing. Synthetic exports have local evidence only.

[Tests](../tests/test_phase7.py) simulate consent, token refresh, metadata and downloads. The Office bytes are generated locally. The tests exercise parsing, storage, updates, removal, citations and user isolation. The local-model run also exercises Nomic and Qwen. Live Google consent and conversion remain unverified. The [Phase 5 benchmark](EVALUATION.md) measures the email dataset only.
