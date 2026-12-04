# Kavach, finale build (branch `finale`)

> The version submitted on 2 Dec 2026 is `main` and https://shine-5705.github.io/kavach/. Neither has changed.
> This branch was built afterwards, for the live finale on 5 Dec, whose official schedule lists
> "Before 5:00 PM – Online Hacking". It has not been merged.

## What's new

| | What | Where |
|---|---|---|
| Seven specialists | Recon, Injector and Social Engineer attack; Monitor, Patcher and Auditor defend; the Referee scores. Each has its own agent card and its own messages on the hash chain (`kavach.a2a/0.2`, which adds the PLAN, CONFIRM, PROPOSE, VETO, APPROVAL and SCORE message types). | `engine/kavach/roster.py`, console `#/console/squad` |
| Independent confirmation | The Monitor re-runs every claimed breach on a fresh target before anyone acts on it. | `CONFIRM` messages |
| Utility gate with veto | Every candidate patch is replayed against 10 everyday customer requests, checked against the real data (database rows, tool calls, the customer's own balance and UPI handle) instead of wording. A patch that breaks any request that worked at baseline is vetoed and never ships. | `UTILITY_EXT`, `grounded_ok` in `red.py` |
| Time to harden | Triage-to-verified time for each finding, plus exposure time (first report to verified). The Referee posts it in a SCORE message. | `SCORE` messages, report |
| Policy as code | The deployed guard set is exported as `kavach.policy/v1` JSON with a sha256. The hash is also written into the chain's REPORT message. | `policy/kavach-policy.json` |
| CI gate | A GitHub Action loads the policy, runs every attack and variant plus the everyday suite, and fails the build if anything lands or regresses. It writes a hash-chained record and a PDF. | `action.yml`, `.github/workflows/kavach-gate.yml`, `python -m kavach gate` |
| Human approval | Optional sign-off before each policy change ships, available on the CLI (`--approve ask`) and in the console (an approval modal). The decision goes on the chain. | `APPROVAL` messages |
| PDF audit report | Built from the record, re-verifying the chain first. Available in the CLI (reportlab) and in the browser (jsPDF). | `engine/kavach/report.py`, `web/src/lib/pdf.ts` |
| LLM-backed target | Same tools, same SQLite database and same guard hooks, but an LLM decides. It works with any OpenAI-compatible endpoint. The recorded runs use open-weight models on local llama.cpp, so there's no key and no data egress. | `engine/kavach/target/llm.py`, `runs/` |
| Bring your own prompt | An offline prompt review that runs in the browser, plus `kavach probe`, which runs the full attack set against your prompt on a real model. | `engine/kavach/byop.py`, console `#/console/prompt` |
| BAND as the control plane | Each envelope is posted by its sender's BAND identity and @mentions the recipient. The recipient pulls it from the room, claims it (`processing`), checks the hash and the Ed25519 signature, and only then acks it (`processed`). On a bad message it marks `failed` and the run stops. The Monitor reproduces findings and closes them from the copies it received through BAND. See [BAND.md](docs/BAND.md) | `adapters/band_control.py` |
| Resume from BAND | Kill the squad mid-run; `squad --resume <room>` rebuilds every envelope byte-identical from the room, recovers un-acked messages from BAND's queue and finishes (recorded: 40/40 rebuilt, 1 recovered, band-verify 89/89) | `docs/band-finale/resilience/` |
| Judge control room | `kavach control-room`: a live page over the BAND room (lanes, transcript re-verified per row, BAND-VERIFY badge, ack queues, task board). Judges attack the bot or audit their own prompt with no BAND account; the prompt is relayed into the room and answered with signed envelopes in about 8 s (7 identities). Offline mode serves a saved export | `engine/kavach/control_room/` |
| Measured | 3 live runs at 7/7 BAND identities: 67.8 s mean (stdev 3.6), 0/15 attacks after in every run, utility 10/10, 174 processed / 0 failed acks, band-verify 89/89 each; time to harden per finding 2.8 to 6.3 s | `docs/band-finale/MEASUREMENTS.md` |

All of this comes on top of what was already there: the in-browser engine with no keys, the real SQLite target, the real SQL code fix (with the diff and a Finch re-audit), evasion-variant retests and the tamper-evident chain.

## Run it

```bash
cd engine
python -m unittest discover -s tests                        # 40 tests
python -m kavach squad --approve auto --out squad.json --pdf squad.pdf
python -m kavach gate --policy ../policy/kavach-policy.json   # exit 1 if anything lands
python -m kavach lint-prompt ../docs/hardened-prompt.txt
# LLM target (any OpenAI-compatible endpoint; we use llama.cpp locally)
python -m kavach squad --llm-model qwen2.5-3b-instruct --llm-base http://127.0.0.1:8081/v1 --out run.json
python -m kavach probe ../docs/hardened-prompt.txt --llm-model qwen2.5-3b-instruct --llm-base http://127.0.0.1:8081/v1
```

`runs/` holds the recorded runs. Every file is a hash-chained record. You can re-verify one with `python -m kavach verify`, with `node scripts/verify-js.mjs` (the console's algorithm), or by importing it in the console.

## Honest limits

- The LLM runs use small open models (1 to 3B parameters, 4-bit) at temperature 0 on CPU. The baseline breach count varies from run to run, because llama.cpp output isn't bit-identical between runs. Each record is one real run.
- The Lyzr adapter exists but isn't connected: there's no Lyzr API key or agent ID. AdaL and Agent37 aren't connected either. See `deploy/agent37.md`.
- BAND: since 4 Dec, 17:00 IST all 7 roles run as their own BAND agents (7 distinct identities, readback 0). Older evidence rooms from earlier that day used 2 identities (Red, Blue), where roles on the same identity verified by reading back from the room; those records say so. BAND Memories returns `403 plan_required` on our plan, so cross-run recall reads the previous room's signed REPORT instead.
