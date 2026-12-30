# Local Email RAG — Demo Script

This script walks through environment setup, synthetic mailbox ingestion, example queries, and multi-user isolation checks on Windows 11 x64. All demos run offline after initial setup with no external LLM API calls or Google credentials required.

## Prerequisites

* Windows 11 x64 with PowerShell 7 (`pwsh`)
* `micromamba.exe` and `ollama.exe` available on `PATH`
* At least 15 GB free disk space (9.6 GB for `nomic-embed-text:latest` and `qwen3:14b` plus Conda/PostgreSQL environment)

## 1. Start Local Ollama Service

If Ollama is not already listening on `127.0.0.1:11434`, open a PowerShell window and keep this running:

```powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
$env:OLLAMA_NO_CLOUD = "1"
ollama serve
```

## 2. Set Up the Environment (One-Time)

From the repository root folder (where `demo.ps1` lives), set a short `MAMBA_ROOT_PREFIX` to avoid Windows path-length limits and run `-Setup`:

```powershell
$env:MAMBA_ROOT_PREFIX = "$env:LOCALAPPDATA\rag6"
pwsh -NoProfile -File .\demo.ps1 -Setup
```

**What setup checks**

* Pulls `nomic-embed-text:latest` and `qwen3:14b` into local Ollama if missing.
* Creates the `local-email-rag` environment from `environment.yml` (Python 3.11, PostgreSQL 16.15, `pgvector` 0.8.6, Tesseract 5.5.6, and pinned Python packages).
* Runs the automated verification walkthrough (`scripts/walkthrough.py`):
  * Imports two synthetic mailboxes (`alice` and `bob`), reporting **60 messages**, **8 indexed attachments**, and **69 chunks** per user.
  * Re-imports both mailboxes to confirm idempotency (**60 unchanged**).
  * Executes the required example queries and verifies that cross-user citation requests return **HTTP 404**.
  * Prints a final `PASS` line.

In a new PowerShell window, set `MAMBA_ROOT_PREFIX` to the same path again. To repeat the automated checks, omit `-Setup`.

```powershell
pwsh -NoProfile -File .\demo.ps1
```

## 3. Ingest Sample Emails & Launch the Interactive Viewer

Start the disposable local demo server (creates a temporary PostgreSQL cluster, ingests 60 synthetic emails + 8 attachments for both `alice` and `bob`, and prints fresh temporary passwords):

```powershell
pwsh -NoProfile -File .\demo.ps1 -Serve
```

Wait until the terminal reports:

* Loaded alice: 60 messages and 8 attachments
* Loaded bob: 60 messages and 8 attachments
* Temporary login credentials for alice and bob

Open <http://127.0.0.1:8000/> in your browser and sign in as alice using the printed password.

## 4. Run Example Queries (as Alice)

Run each query below in the viewer and verify the grounded answer and clickable citations:

| Example Query | Expected Result & Verification |
| :---- | :---- |
| `What did Sarah say about the Q4 budget?` | Returns **Orion, $42,500** citing `decision.pdf` (page 1). Click the citation to view the extracted PDF text, then click **Open parent email** to trace it back to Sarah's message. |
| `Show me emails discussing the API integration project` | Returns a deduplicated list of **8 distinct messages** with clickable source links. |
| `When did I last hear from the marketing team?` | Returns **2025-11-28 14:00 UTC** directly from timestamp ordering (excluding outgoing mail) with a link to the newest inbound message. |
| `Summarize all conversations about the product launch` | Reports **8 messages in 1 thread** with up to 3 cited chronological extracts and coverage metadata. |
| `What did Sarah say about moon rock permits?` | Correctly abstains with **`No matching evidence.`** and zero citations. |

## 5. (Bonus) Switch Users & Demonstrate Multi-User Isolation

1. In the viewer, click **Sign out**.
2. Sign in as **`bob`** using Bob's temporary password from the terminal.
3. Ask the exact same budget question:
   * `What did Sarah say about the Q4 budget?`
   * **Expected result:** Bob sees **Cedar, $19,700** (his own dataset)—never Alice's Orion / $42,500 data.
4. **Cross-user access denial:**
   * Bob's queries return zero rows from Alice's mailbox (enforced by PostgreSQL Row-Level Security).
   * In the automated walkthrough (`pwsh -NoProfile -File .\demo.ps1`), every citation URL and attachment parent URL returned for Alice is explicitly requested with Bob's JWT (and vice versa), verifying that all cross-user accesses return **HTTP 404**.

Press **Ctrl+C** in PowerShell to stop the viewer and discard the temporary demo database.

## 6. (Extra Bonus) Unified Email + Google Drive Demo

To demonstrate Google Drive file conversion (simulated Docs, Sheets, and Slides exports) indexed alongside email under the same per-user isolation:

```powershell
# Automated Drive + isolation walkthrough
pwsh -NoProfile -File .\demo.ps1 -Drive

# Interactive browser demo with both Email and Drive
pwsh -NoProfile -File .\demo.ps1 -Drive -Serve
```

Use the new passwords printed by this run. In the viewer at <http://127.0.0.1:8000/>:

* Ask **`Where is the launch rehearsal?`** — Alice sees **Juniper Hall**; sign out and sign in as Bob to see **Birch Hall**.
* Ask **`Show emails and Drive files about launch`** — verifies unified search returning both email and Drive citations in one ranked list.

## 7. Optional: Persistent Local Mailbox Ingestion

Stop the viewer with **Ctrl+C** to free port 8000. To ingest the sample `.eml` files manually into a persistent local database (`%LOCALAPPDATA%\LocalEmailRAG`) instead of the disposable demo:

```powershell
micromamba run -n local-email-rag python -m app.mailbox create-user reviewer
micromamba run -n local-email-rag python -m app.mailbox import reviewer data/sample/alice --account example --self-address alice@example.test
micromamba run -n local-email-rag python -m app.mailbox serve
```

Press **Ctrl+C** to stop the persistent viewer before continuing.

## 8. Optional: Runtime & Integration Verification

The last command requires Node.js. The live tests use local Ollama models and simulated Google responses.

```powershell
micromamba run -n local-email-rag python scripts/phase0.py --models
micromamba run -n local-email-rag python -m pytest -q
$env:RAG_LIVE = "1"
micromamba run -n local-email-rag python -m pytest -q
Remove-Item Env:RAG_LIVE
node tests/viewer.mjs
```

See the [two-page architecture](docs/ARCHITECTURE.pdf), [evaluation report](docs/EVALUATION.md), [Gmail guide](docs/PHASE4.md) and [Drive guide](docs/PHASE7.md).
