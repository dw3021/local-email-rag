# Local email RAG

A Windows project for searching a user's own email and attachments with local models. [PLAN.md](PLAN.md) describes the milestones. [Phase 0](docs/PHASE0.md) tests the runtime using synthetic text. No Gmail access or real mailbox is needed.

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
