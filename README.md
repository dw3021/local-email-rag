# Local email RAG

A Windows project for searching a user's own email and attachments with local models. [PLAN.md](PLAN.md) describes the milestones. [Phase 0](docs/PHASE0.md) tests the runtime using synthetic text. No Gmail access or real mailbox is needed.

## Phase 5 · evaluation

Read the [evaluation report](docs/EVALUATION.md) for measured quality, latency, ingestion cost and individual failures. The [benchmark guide](eval/README.md) explains how to rescore the committed results or reproduce the runs in a disposable database. The 60 cases use two synthetic mailboxes and never require Gmail access.

## Phase 4 · optional Gmail import

[Gmail setup, synchronization and privacy](docs/PHASE4.md) explains the Windows Desktop OAuth client, read-only access, label and date restrictions, repeat syncs, and removal of local data. Install the updated environment before using any command. The import runs on demand. Gmail is optional for the synthetic demo and tests.

The integration tests use a simulated Google consent redirect, token exchange and Gmail API. The live-model option activates local Ollama only. Real Google consent, mailbox synchronization and opening a message in the Gmail web interface still need a separate live verification.

## Phase 3 · ask your mailbox

Use the persistent setup below with the two sample folders. Sign in at [the local viewer](http://127.0.0.1:8000/) and click an example to fill the question field. Select **Ask**, then open a numbered citation. Matching text is highlighted, and attachments have a link back to the parent message.

| Try as Alice | Expected result |
|---|---|
| What did Sarah say about the Q4 budget? | $42,500, cited to decision.pdf |
| Show me emails discussing the API integration project | Eight distinct messages in the sample |
| When did I last hear from the marketing team? | November 28, 2025 at 14:00 UTC |
| Summarize all conversations about the product launch | A dated digest of one indexed thread with eight messages |

Try `List emails from Sarah about API integration since 2025-11-01` or `Earliest email from marketing`. Dates use UTC. Use full addresses for ambiguous contacts. For an archive containing sent mail, repeat `--self-address alice@example.test` for each of your own addresses on the import command. Use the same options on the next import. An account label equal to the sender's email address also identifies sent mail.

See [retrieval and summary behavior](docs/PHASE3.md) for ranking, coverage, limitations and verification.

## Phase 2 · persistent mailboxes on Windows

Start an Ollama server with the two local models described under **Model checks**. In PowerShell at the checkout root, run the following commands. Use a fresh environment if you previously installed Phase 1.

```powershell
micromamba create -y -n phase2 -f environment.yml
micromamba activate phase2
python -m app.mailbox create-user alice
python -m app.mailbox create-user bob
python -m app.mailbox import alice data/sample/alice --account example
python -m app.mailbox import bob data/sample/bob --account example
python -m app.mailbox serve
```

Choose distinct local passwords at the prompts. No Google credentials are needed. Open [the local viewer](http://127.0.0.1:8000/) and try the budget questions below. Also try “supplier order number”, “launch venue”, “training workshop” and “Library”. Open the cited attachment and follow its parent email link. See [the fixture answer key and limits](docs/PHASE2.md).

Stop the server with Ctrl+C before importing more messages. Each command starts and stops its own loopback database process. The data persists between commands. On later runs, activate the environment, start Ollama and run `python -m app.mailbox serve`. No reimport is required.

To import an EML directory, replace the sample path with its folder and keep a stable account label per mailbox. The CLI authenticates the local user before importing. Rerun the same command to apply changes. Message IDs are scoped to that user and account. Review the import counts. A nonzero exit status can indicate unreadable attachments even when the body was indexed.

By default the local database and Windows-protected startup key live under `%LOCALAPPDATA%\LocalEmailRAG`. Use `python -m app.mailbox --home D:\MailData serve` to select another location outside the checkout. Pass the same option before every subcommand. This is a single-operator local demo. Use only trusted folders and retain the original EML files. See the storage notes before importing sensitive data.

## Disposable two-user demo

Follow the Windows setup and model download instructions below first. For an existing Phase 0 environment, run `micromamba update -n rag -f environment.yml` or create a fresh environment. With Ollama listening on 127.0.0.1:11434, run this from the checkout.

```powershell
micromamba run -n rag python -m app.demo
```

Wait for both 60-message mailboxes and their eight attachments each to finish indexing. Open [the local viewer](http://127.0.0.1:8000/) and sign in with the temporary credentials printed in the terminal. All four example questions use this synthetic dataset. Stop the server with Ctrl+C. The accounts, signing key and disposable database are recreated each run.

1. Sign in as `alice` and ask “What is the Orion Q4 approved budget?” Expect **$42,500**. Open the page 1 citation, then the parent email. Only the PDF contains the figure.
2. Sign out and sign in as `bob`. Repeat the Orion question. Expect **No matching evidence** and no source.
3. Ask “What is the Cedar Q4 approved budget?” Expect **$19,700**. Alice should receive no evidence for Cedar.

### Run the integration checks

```powershell
micromamba run -n rag python -m pytest -q
$env:RAG_LIVE = "1"
micromamba run -n rag python -m pytest -q
Remove-Item Env:RAG_LIVE
```

Both runs start real loopback HTTP and PostgreSQL servers and parse synthetic mailboxes. The default tests substitute deterministic model responses. The live run uses Nomic and Qwen3. The suite checks authentication, cited answers, direct reads of both source types, invalid writes, missing identity, connection reuse, concurrent readers, OCR, restart persistence and atomic updates. If using the Phase 2 environment above, substitute `phase2` for `rag` in the test commands.

### How access works

- `POST /login` accepts username and password as JSON. Argon2id verifies the stored hash. Signed bearer tokens expire after 15 minutes. Signing out clears the browser state. An issued token remains valid until expiry or process restart.
- `POST /query` accepts a single JSON field named `question`. `GET /sources/{id}` returns the authorized extracted text and parent link. Both require an Authorization header with the bearer token. Source URLs contain no credentials.
- The API derives ownership from the verified token and sets transaction-local identity on the restricted runtime connection. [Row-level security](app/001.sql) covers both documents and chunks. The application is the trusted boundary for assigning identity. Never distribute database credentials to end users.
- Focused queries combine PostgreSQL keyword search with local vector retrieval. The app checks quoted text against the retrieved record. It builds links from the authorized document IDs. Lists, chronological searches and thread digests use dedicated routes.

## Windows smoke test

Use PowerShell, a current micromamba installation and the Windows Arial font. Keep environments, private data and model files outside the checkout. The Windows conda-forge build of pgvector 0.8.6 requires libpq 16.15, so use the PostgreSQL version in the environment file.

```powershell
micromamba create -y -f environment.yml
micromamba run -n rag python scripts/phase0.py
```

The script reads a generated image with Tesseract, creates a temporary PostgreSQL cluster on a loopback port with a random password, installs the vector extension and checks cosine ranking. It shuts down the cluster and removes the temporary folder on normal exit. The default test uses two-dimensional fixture vectors.

## Model checks

Use [Ollama for Windows](https://ollama.com/download/windows) with NVIDIA drivers. The portable Windows build also works. If Ollama is not already running, start it in a separate PowerShell window with the following settings.

```powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
$env:OLLAMA_NO_CLOUD = "1"
ollama serve
```

In the project terminal, download the models once (about 9.6 GB total). The tests themselves use only local endpoints.

```powershell
ollama pull nomic-embed-text
micromamba run -n rag python scripts/phase0.py --embed
ollama pull qwen3:14b
micromamba run -n rag python scripts/phase0.py --models
```

The embedding check must retrieve the budget message ahead of an unrelated travel message. The full run also checks a repeated prompt and a new prompt, reports prompt and output lengths, generation speed and loaded model digests. The second request repeats the same prompt and can benefit from caching. Do not treat this smoke test as representative mailbox latency.

To observe whole-device GPU load and memory during a run, use a second terminal and stop sampling with Ctrl+C.

```powershell
nvidia-smi --query-gpu=timestamp,utilization.gpu,memory.used --format=csv -lms 500
```

Never commit credentials, downloaded mail, database clusters, extracted files or model weights.
