# Gmail · desktop OAuth and incremental sync

This optional integration connects a local app user to a Google mailbox. Tests simulate Google endpoints. No real account is needed for the rest of the project.

## What access means

The only requested scope is [gmail.readonly](https://developers.google.com/workspace/gmail/api/auth/scopes). Google authorizes mailbox-wide reading. The label and date options restrict what the application imports. They do not narrow the grant itself. The app sends no messages and changes no Gmail labels, read states or other mailbox content. It contacts Google for authorization and Gmail reads. Embeddings, OCR, storage and generation stay local.

A Gmail connection in a separate product cannot be reused for this desktop app. Never paste OAuth files, codes, refresh tokens or passwords into chat or Git. Use a test account or a small label of trusted messages first. The document readers have resource limits but are not a malware sandbox.

## Prepare the environment

1. From the checkout, install the updated Windows environment. Start Ollama with the local models described in the [README](../README.md#model-checks). Stop the local viewer before running CLI commands. Only one command may own the database at a time.
2. For a live test only, follow Google's [Python quickstart prerequisites](https://developers.google.com/workspace/gmail/api/quickstart/python). Enable the Gmail API in your own Google Cloud project. Configure the consent screen, add your intended test user where required and create a **Desktop app** OAuth client. Save the JSON outside the checkout. A web client or service account file will not work.
3. Use a local app login. Create it once if needed. Choose a local password distinct from the Google password.

```powershell
micromamba create -y -n phase4 -f environment.yml
micromamba activate phase4
python -m app.mailbox create-user reviewer
```

## Link, import and repeat

In this example, replace the mailbox and file path with your own values. Create or select a Gmail label containing a few messages, including one with an attachment containing a unique fact. Use the exact label name or Gmail label ID.

```powershell
$address = "your-account@gmail.com"
$client = "D:\Private\gmail-desktop.json"
python -m app.mailbox gmail-link reviewer --email $address --client $client --label "RAG Demo"
python -m app.mailbox gmail-sync reviewer --email $address
python -m app.mailbox gmail-sync reviewer --email $address
python -m app.mailbox serve
```

Each Gmail command asks for the local password. Only linking opens Google's sign-in window. Choose the specified primary Google account and review the consent screen. The callback uses an ephemeral port on 127.0.0.1 with OAuth state and PKCE. After consent the CLI checks the authorized profile against the supplied address. The local login and Google login are separate.

Use `--since 2025-10-01 --before 2025-11-01` on the link command for October in UTC. The start is inclusive and the end is exclusive, using Gmail's internal timestamp. Supply a label, a start date, or both. Spam, Trash and Drafts are excluded. Re-linking replaces the selection for this local user and Google account. Run sync afterward to reconcile previously stored mail. Until successful reconciliation older local results can remain visible.

The first sync scans the selection. Later runs request changes since the saved history ID. A quiet repeat should show incremental mode, zero examined messages and no new vectors. History is mailbox-wide, so activity outside the selection can cause metadata checks. No background scheduler is installed. Use `--full` on gmail-sync to force a fresh scan.

## Verify on a consenting mailbox

1. Open [the local viewer](http://127.0.0.1:8000/), sign in, and ask a question whose answer occurs only in the attachment.
2. Verify the answer, numbered citation, highlighted excerpt and parent email. Click **Open original in Gmail** and compare the account and message. The web UI link is a convenience link built from the mailbox and Gmail message ID. Browser account selection and conversation grouping may affect the destination.
3. Stop the viewer, change label membership in Gmail yourself, and run sync twice. Confirm additions and removals, followed by no duplicate results. Repeat the access-denial check under another local login. Keep private examples and logs out of the repository.

## How synchronization works

- A [raw Gmail message](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages) contains the complete MIME email, including attachment bytes. After a metadata check, the app decodes raw mail into the EML pipeline. It uses Gmail message and thread IDs independently of the email's Message-ID header. The SENT label also identifies outbound mail.
- Each owner and Google account has a separate protected refresh grant, filter, history checkpoint, encoder digest and retry queue. The initial watermark is captured before listing messages. Subsequent [history pages](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.history/list) are deduplicated and each changed ID is checked against current membership. A stale history cursor triggers a full scan as described in [Google's sync guide](https://developers.google.com/workspace/gmail/api/guides/sync). Changing the embedding model digest also triggers a scan.
- Message bodies and vectors commit one message at a time. A failed run can leave successfully indexed messages visible. Removals and the new checkpoint commit together after processing completes. Rerunning after interruption replays the previous cursor and skips unchanged ingested content.
- Temporary API errors use bounded retries. Failed and timed-out attachment extractions are queued for the next sync. Unsupported or oversized files follow the [Phase 2 limits](PHASE2.md). Messages estimated above 25 MiB or exceeding the raw message limit are counted as oversized and skipped. Use a full rescan after changing limits. Large initial downloads can consume substantial time and storage.
- Windows DPAPI protects the refresh credential and client configuration using the Windows login and a local owner/account binding. The app does not persist the short-lived access token. Database mail, vectors and local metadata are not encrypted by the app. Protect the local data folder and use an appropriately secured Windows account.

## Disconnect and troubleshoot

If consent expires or is revoked, repeat gmail-link and then gmail-sync. For a new selection or invalid label, link again with a valid filter. If sync is interrupted, restart it before serving results.

To remove the stored grant **and delete the local Gmail index for this linked mailbox**, stop the viewer and use the command below. It leaves Gmail itself and separate EML imports untouched. To revoke Google's grant as well, remove the app through [Google account connections](https://myaccount.google.com/connections).

```powershell
python -m app.mailbox gmail-unlink reviewer --email $address --remove-local-data
```

## Simulated verification

```powershell
python -m pytest -q
$env:RAG_LIVE = "1"
python -m pytest -q
Remove-Item Env:RAG_LIVE
node tests/viewer.mjs
```

The Gmail tests intercept outbound Google HTTP requests and simulate the browser callback over loopback. The model-enabled run uses real local embeddings and generation with synthetic mail. Neither run contacts a real Gmail mailbox. The optional Node test uses a simulated DOM.
