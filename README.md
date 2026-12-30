# Local email RAG

Ask "What did Sarah say about the Q4 budget?" and open the citation to see the page of `decision.pdf` where she gave the figure. In the demo, Alice sees $42,500 for Orion. Bob gets $19,700 for Cedar when he asks the same question.

You can also list emails about a project, find the last time someone wrote to you, or summarize a thread. PostgreSQL and pgvector store the messages and their embeddings. Ollama runs both models on your machine. The demos use sample mail and simulated Google Drive files. You can run them without connecting a Google account.

## Run the synthetic demo

The demo runs on Windows 11 x64. You'll need PowerShell 7, [micromamba](https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html) and [Ollama](https://ollama.com/download/windows). Make sure PowerShell can find `micromamba.exe` and `ollama.exe` on PATH. The sample scans use the Windows Arial font.

Setup installs Python, PostgreSQL, pgvector, Tesseract and the Python packages from [environment.yml](environment.yml). The two models take about 9.6 GB to download. Leave extra disk space for the environment, package cache and database. We ran the [benchmarks](docs/EVALUATION.md) with 128 GB of RAM and a 24 GB RTX 3090 Ti. Expect different response times on other hardware.

### Start Ollama

If Ollama is already listening on port 11434, skip this step. Otherwise, open PowerShell and leave this command running.

~~~powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
$env:OLLAMA_NO_CLOUD = "1"
ollama serve
~~~

### Install the project once

If you downloaded the ZIP, extract it and open PowerShell in the folder that contains `demo.ps1`. If you have access to the private GitHub repository, you can use Git instead.

~~~powershell
git clone https://github.com/dw3021/local-email-rag.git
Set-Location local-email-rag
~~~

Run the remaining commands from that folder. Use a short path for micromamba because some package filenames can exceed the Windows path limit.

~~~powershell
$env:MAMBA_ROOT_PREFIX = "$env:LOCALAPPDATA\rag6"
pwsh -NoProfile -File .\demo.ps1 -Setup
~~~

Setup downloads any missing models, creates the `local-email-rag` environment and runs the demo checks. Look for the final `PASS` line. The checks import each mailbox twice to verify that a second import skips unchanged messages. They also try to open each citation with the other user's login. Those requests should return HTTP 404.

You only need `-Setup` once. In a new PowerShell window, set `MAMBA_ROOT_PREFIX` to the same path again. If setup stopped halfway through, retry with a fresh short path. The script won't overwrite an existing environment.

### Try a search in the browser

~~~powershell
pwsh -NoProfile -File .\demo.ps1 -Serve
~~~

Wait until the terminal reports 60 messages and eight attachments for each user. Open [the local viewer](http://127.0.0.1:8000/) and sign in as `alice` with the temporary password printed in that window.

Try the budget question above and follow the PDF citation back to the email. Then ask "Show me emails discussing the API integration project". You should see eight messages. Sign out, log in as `bob` and compare the budget answers.

Demo sessions last one hour. The persistent mailbox viewer keeps its 15-minute sign-in limit.

Press Ctrl+C to stop the viewer. Each launch creates a temporary database with fresh passwords and citation URLs. The demo generates the same examples as the [sample EML files](data/sample), with 69 searchable passages per account. It leaves your saved mailboxes alone.

To repeat the automated checks without opening the viewer, run `pwsh -NoProfile -File .\demo.ps1`. Once setup finishes, both demo modes work offline as long as Ollama is running locally.

## Search email and Google Drive together

After setup, run the Drive walkthrough or launch the interactive demo with the second command.

~~~powershell
pwsh -NoProfile -File .\demo.ps1 -Drive
pwsh -NoProfile -File .\demo.ps1 -Drive -Serve
~~~

Ask "Where is the launch rehearsal?" and open the cited document. Alice sees Juniper Hall and Bob sees Birch Hall. Try "Show emails and Drive files about launch" to see both sources in one list. The demo adds simulated Docs, Sheets and Slides exports to each mailbox. The [Drive guide](docs/PHASE7.md) covers real file selection, OAuth permissions, conversion limits and how to remove an index.

## Keep a mailbox between runs

Stop the viewer first to free up port 8000. Create a local account, choose a password when prompted and import Alice's sample files.

~~~powershell
micromamba run -n local-email-rag python -m app.mailbox create-user reviewer
micromamba run -n local-email-rag python -m app.mailbox import reviewer data/sample/alice --account example --self-address alice@example.test
micromamba run -n local-email-rag python -m app.mailbox serve
~~~

Next time, run just the `serve` command and sign in as `reviewer`. To update messages, stop the server and repeat the import with the same account label. Deleting an EML file from disk leaves its indexed copy in the database. Check the attachment counts after each import because an email body can load even if an attachment fails.

The database lives in `%LOCALAPPDATA%\LocalEmailRAG`. To move new work elsewhere, pass `--home D:\MailData` before each subcommand. Windows DPAPI protects stored secrets, but the database contains readable mail and extracted text. Keep it outside Git, restrict access to the folder and only import files you trust.

### Connect Gmail

Follow the [Gmail setup guide](docs/PHASE4.md) to link an account and run `gmail-sync`. Google grants read-only access to the whole mailbox even if you select one label to import. Authorization and sync contact Google. Your computer handles indexing and answers.

The automated tests simulate Google's responses. Live consent, mailbox sync and links back to Gmail still need testing with a real account.

## Model checks

If the app says a model is unavailable, run `ollama list` and look for `nomic-embed-text:latest` and `qwen3:14b`. This command checks both models, OCR, PostgreSQL and vector ranking.

~~~powershell
micromamba run -n local-email-rag python scripts/phase0.py --models
~~~

If every example returns "No matching evidence.", check that you started the viewer with `-Serve` and saw both mailboxes load. A saved account only searches the messages you imported for it.

## Run the integration checks

The first test run uses predictable model responses. The second calls local Ollama for the model checks. Both runs use real PostgreSQL and local HTTP servers. The last command requires Node.js and tests the viewer with a simulated browser document.

~~~powershell
micromamba run -n local-email-rag python -m pip check
Remove-Item Env:RAG_LIVE -ErrorAction SilentlyContinue
micromamba run -n local-email-rag python -m pytest -q
$env:RAG_LIVE = "1"
micromamba run -n local-email-rag python -m pytest -q
Remove-Item Env:RAG_LIVE
node tests/viewer.mjs
~~~

## Project notes

- [Demo questions and expected answers](SUBMISSION.md#presentation-script)
- [Architecture](docs/ARCHITECTURE.md) and [two-page PDF](docs/ARCHITECTURE.pdf)
- [Runtime checks](docs/PHASE0.md), [attachment handling](docs/PHASE2.md) and [search behavior](docs/PHASE3.md)
- [Evaluation report](docs/EVALUATION.md) and [how to repeat the benchmarks](eval/README.md)
- [Project plan](PLAN.md)
