# Phase 0 results

Windows 11 Enterprise, i9-14900K, 128 GB RAM, NVIDIA RTX 3090 Ti, portable Ollama 0.40.26. Only synthetic inputs were used.

| Check | Observation |
|---|---|
| Tesseract 5.5.6 | Recovered “Budget 42500” from a generated image |
| PostgreSQL 16.15 and pgvector 0.8.6 | Temporary cluster, extension creation and cosine ranking passed |
| Nomic | 768-dimensional query retrieved the budget email ahead of the train message |
| CUDA | Ollama reported 41/41 Qwen layers and 13/13 Nomic layers on GPU |
| Device memory | Peak sampled usage 14,728 MiB of 24,564 MiB across all processes, 500 ms sampling |
| Qwen3 14B | Correct sender and amount for both synthetic cases, thinking disabled, context 8,192 and output capped at 200 tokens |

## Timing observations

| Request | Input tokens | Output tokens | Wall time | Decode tokens/s |
|---|---:|---:|---:|---:|
| Initial load and first prompt | 2,961 | 14 | 79.055 s | 0.63 |
| Immediate identical repeat | 2,961 | 14 | 0.486 s | 34.08 |
| New prompt on warmed model in second run | 3,001 | 48 | 3.317 s | 32.75 |

The first request was unusually slow. GPU utilization was already high before setup. These measurements cannot separate startup costs from competing work. Warm the models before the demo and measure fresh questions separately from cached repeats. The short repeated filler text tests runtime behavior, not retrieval accuracy on real mail. Run the broader evaluation in Phase 5.

## Model digests reported by Ollama

- `qwen3:14b` — `bdbd181c33f2ed1b31c972991882db3cf4d192569092138a7d29e973cd9debe8`
- `nomic-embed-text:latest` — `0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`

Compare these with the script output when repeating the experiment. Tags can change. The [setup instructions](../README.md) pin the tested direct environment dependencies.
