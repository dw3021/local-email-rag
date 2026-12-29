# Submission guide

Use the [Windows quick start](README.md#run-the-synthetic-demo) from the repository root. A reviewer without GitHub access can use the source ZIP. The walkthrough runs without Gmail credentials and discards its temporary database.

## Presentation script

1. **Import twice.** Run `pwsh -NoProfile -File .\demo.ps1` after setup. For each user, point out 60 imports, eight indexed attachments and 69 chunks. The repeat should report 60 unchanged. The script exits with an error on a failed check.
2. **Inspect evidence.** Run `pwsh -NoProfile -File .\demo.ps1 -Serve` and sign in as Alice at [localhost](http://127.0.0.1:8000/). Ask the questions below. Open the PDF citation and follow it back to the email.
3. **Switch accounts.** Sign out and sign in as Bob with the second temporary password. Repeat the budget question. Bob should see Cedar and $19,700. The automated run also tries each cited URL and attachment parent with the other account's token. Look for HTTP 404 checks and the final PASS line. The URLs belong to that session.
4. **Discuss a failure.** Open the [evaluation report](docs/EVALUATION.md). Explain how a correct retrieval can still produce an abstention. Stop the viewer with Ctrl+C.

| Alice's question | What to verify |
| --- | --- |
| What did Sarah say about the Q4 budget? | Orion, $42,500 in decision.pdf, page 1 |
| Show me emails discussing the API integration project | Eight distinct messages |
| When did I last hear from the marketing team? | 2025-11-28 14:00 UTC |
| Summarize all conversations about the product launch | Eight messages in one thread, up to three cited extracts |
| What did Sarah say about moon rock permits? | No matching evidence or citations |

## Evidence by requirement

| Deliverable | Review here |
| --- | --- |
| Setup and Python implementation | [README](README.md), [dependencies](environment.yml), [application and migrations](app), [tests](tests) |
| Design and tradeoffs | [Two-page architecture PDF](docs/ARCHITECTURE.pdf), [Markdown](docs/ARCHITECTURE.md), [retrieval details](docs/PHASE3.md) |
| Simulated accounts and attachments | [Alice](data/sample/alice), [Bob](data/sample/bob), [fixture generator](app/fixtures.py), [ingestion notes](docs/PHASE2.md) |
| Repeatable demonstration | [PowerShell entry point](demo.ps1), [authenticated HTTP checks](scripts/walkthrough.py) |
| Timing, quality and limitations | [Report](docs/EVALUATION.md), [reproduction](eval/README.md), [cases](eval/cases.json), [native scores](eval/native/scores.csv) |
| Optional Google connection | [OAuth setup and sync](docs/PHASE4.md). Google endpoints were simulated. Live verification remains open. |

The archive excludes credentials, private mail, model weights and runtime databases. The benchmark covers two small synthetic accounts. For the extra bonus, follow the [Drive demo](docs/PHASE7.md). It checks both users and shows a combined result list. Google responses are simulated.
