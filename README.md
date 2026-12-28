# Local email RAG

Search email and attachments on Windows with PostgreSQL, pgvector and two models served by Ollama. Ask for a fact, list related mail, find the latest contact or summarize a thread. Each citation opens the indexed text under the signed-in user's permissions.

**Start here** · [Submission guide](SUBMISSION.md) · [Architecture](docs/ARCHITECTURE.md) · [Two-page PDF](docs/ARCHITECTURE.pdf) · [Evaluation](docs/EVALUATION.md)

## Run the synthetic demo

Use Windows 11 x64, PowerShell 7, [micromamba](https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html), [Ollama](https://ollama.com/download/windows) and Windows Arial for the generated scans. Put both executables on PATH. Git is needed for cloning and Node.js for the optional viewer test. Python, PostgreSQL, pgvector, Tesseract and the Python packages come from [environment.yml](environment.yml).

Allow about 9.6 GB for model downloads plus space for the environment, caches and database. The [reference machine](docs/EVALUATION.md) had a 24 GB RTX 3090 Ti and 128 GB RAM. Smaller systems may be slower. These figures describe the test setup.

### 1. Start Ollama

If Ollama already serves the local models on port 11434, reuse it. Otherwise run this in a separate PowerShell window and leave it open.

~~~powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
$env:OLLAMA_NO_CLOUD = "1"
ollama serve
~~~

### 2. Get the project and install once

With repository access, run the following in a second window. For the ZIP, extract it and open the folder containing `demo.ps1`, skipping the first two lines. Run every project command from that folder. Set the same short micromamba root in each new terminal to avoid Windows path limits.

~~~powershell
git clone https://github.com/dw3021/local-email-rag.git
Set-Location local-email-rag
$env:MAMBA_ROOT_PREFIX = "$env:LOCALAPPDATA\rag6"
pwsh -NoProfile -File .\demo.ps1 -Setup
~~~

Setup downloads missing models and creates a new `local-email-rag` environment, then runs the walkthrough. It refuses to replace an existing environment. If an install was interrupted, select a new short, empty root and retry. After setup you can disconnect from the internet while keeping loopback available.

### 3. Repeat or explore in the browser

~~~powershell
pwsh -NoProfile -File .\demo.ps1
pwsh -NoProfile -File .\demo.ps1 -Serve
~~~

The first command exits after checking imports, answers, links and isolation. The second starts a fresh interactive session. Wait for **both** import messages. Open [the viewer](http://127.0.0.1:8000/) and use the temporary `alice` and `bob` passwords printed in that terminal. Sign out before switching accounts. Ctrl+C ends the session. Passwords and source URLs change on restart.

Both modes generate the same fixture scenarios as [the sample EML files](data/sample). Each mailbox contains 60 messages, eight attachments and 69 chunks. Neither mode opens your persistent database. See the [demo script and answer key](SUBMISSION.md#presentation-script).

## Keep a mailbox between runs

Use a separate local account and choose a password at the prompt. Stop any server on port 8000 first. These commands exercise the checked-in EML files directly.

~~~powershell
micromamba run -n local-email-rag python -m app.mailbox create-user reviewer
micromamba run -n local-email-rag python -m app.mailbox import reviewer data/sample/alice --account example --self-address alice@example.test
micromamba run -n local-email-rag python -m app.mailbox serve
~~~

Stop the server before another import. Repeat the import with the same account label to update changed messages. Removing an EML file from disk does not delete its indexed copy. Inspect attachment statuses even when a body was saved. Restart with `serve` alone. See [formats, OCR and storage](docs/PHASE2.md) and [query behavior](docs/PHASE3.md).

Data defaults to `%LOCALAPPDATA%\LocalEmailRAG`. Pass `--home D:\MailData` before **each** subcommand for another location. Use trusted inputs and protect the database directory. Windows DPAPI protects stored secrets. The database contains readable mail and extracted text. Keep it outside Git.

### Optional Gmail

Follow [Desktop OAuth and incremental sync](docs/PHASE4.md) for `gmail-link` and `gmail-sync`. Consent and synchronization contact Google. The read-only grant covers the mailbox even when import uses a label. Local indexing and answers require no hosted AI service. Tests simulate Google. Live consent, sync and Gmail web links remain unverified.

## Model checks

~~~powershell
micromamba run -n local-email-rag python scripts/phase0.py --models
~~~

This smoke test checks OCR, PostgreSQL, cosine ranking and both models. See [runtime notes](docs/PHASE0.md). If a query reports model unavailability, check `ollama list` for `nomic-embed-text:latest` and `qwen3:14b` on the local server. If all examples return empty results, check that you started `-Serve` from this checkout and saw both import counts. A persistent account only searches its own imports.

## Run the integration checks

~~~powershell
micromamba run -n local-email-rag python -m pip check
Remove-Item Env:RAG_LIVE -ErrorAction SilentlyContinue
micromamba run -n local-email-rag python -m pytest -q
$env:RAG_LIVE = "1"
micromamba run -n local-email-rag python -m pytest -q
Remove-Item Env:RAG_LIVE
node tests/viewer.mjs
~~~

Both suites exercise real local PostgreSQL and HTTP. The first uses model doubles. The second enables local inference for the live-model checks. The Node test uses a simulated DOM. Follow [benchmark reproduction](eval/README.md) to rescore saved responses or time new runs. The [project plan](PLAN.md) tracks the scope and optional extensions.
