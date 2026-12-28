# Local email RAG

A Windows project for searching a user's own email and attachments with local models. [PLAN.md](PLAN.md) describes the milestones. [Phase 0](docs/PHASE0.md) tests the runtime using synthetic text. No Gmail access or real mailbox is needed.

## Phase 1 · two-user demo

Follow the Windows setup and model download instructions below first. For an existing Phase 0 environment, run `micromamba update -n rag -f environment.yml` or create a fresh environment. With Ollama listening on 127.0.0.1:11434, run this from the checkout.

```powershell
micromamba run -n rag python -m app.demo
```

Open [the local viewer](http://127.0.0.1:8000/) and sign in with the temporary credentials printed in the terminal. Use synthetic data only. Stop the server with Ctrl+C. The accounts, signing key and disposable database are recreated each run.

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

Both runs start real loopback HTTP and PostgreSQL servers and parse generated MIME messages and PDFs. The default tests substitute deterministic model responses. The live run uses Nomic and Qwen3. The suite checks authentication, cited answers, direct reads of both source types, invalid writes, missing identity, commit and rollback on a reused connection, and concurrent readers.

### How access works

- `POST /login` accepts username and password as JSON. Argon2id verifies the stored hash. Signed bearer tokens expire after 15 minutes. Signing out clears the browser state. An issued token remains valid until expiry or process restart.
- `POST /query` accepts a single JSON field named `question`. `GET /sources/{id}` returns the authorized extracted text and parent link. Both require an Authorization header with the bearer token. Source URLs contain no credentials.
- The API derives ownership from the verified token and sets transaction-local identity on the restricted runtime connection. [Row-level security](app/001.sql) covers both documents and chunks. The application is the trusted boundary for assigning identity. Never distribute database credentials to end users.
- The Phase 1 retriever ranks accessible PDF pages by cosine distance. Qwen must copy the single evidence sentence exactly or the API abstains. The application constructs the citation. Larger mailboxes, repeated imports, broader question types and persistent accounts belong to later phases.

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
