# BAND research for the Kavach finale (HiDevs Diwali Festiverse, 5 Dec 2026)

Compiled 4 Dec 2026 (IST). Sources: docs.band.ai (llms.txt index plus API pages saved in `banddocs/`), the BAND blog,
public winner write-ups, the hackathon rules dump (`rules/hackathon-live-20261204-0712.json`), rival repos cloned in
`/workspace/diwali-band-research/` and `rivals/dualmind-kavach/`, and live probes against api.band.ai using our own two agent keys.

## 1. What the sponsor asks for
- Prize: "Best use of each sponsor stack". BAND: $250 cash pool. The prize is not for overall 1st, 2nd or 3rd.
- Evaluation line in the rules: "multi-agent collaboration, use of sponsor platforms, technical execution, real-world impact."
- BAND's own pitch (rules page): "agents built with different tools communicate, delegate tasks, and keep context in sync,
  while giving teams **visibility and control** over how that work gets done."
- Submission field: "How did you use BAND?" (required textarea). Finale: Top 10 demo live at OJone, Bengaluru. Before 5:00 PM IST
  is "Online Hacking"; demos and judging run from 5:00 to 6:00 PM IST (startDate 2026-12-05T11:30Z).

## 2. What BAND judges have rewarded before (public write-ups)
| Event | Winner | What the sponsor praised |
|---|---|---|
| AI Conference Hack Day 2026, BAND prize (band.ai blog) | BAYBAY Crew | "The agents only act on messages BAND delivers, so deleting the room stops the crew." Tool calls, results and thoughts are posted as **room events**. The **critic can veto** and @mentions the planner back with fixes, bounded at 3 rounds. |
| UC Berkeley AI Hackathon 2026, "Best use of Band for agent to agent communication" | Triage | Each agent has its own identity and acts only when @mentioned. "Band is load-bearing": the retry loop is driven by room messages. "Pull Band out and the retry loop collapses." The transcript is readable by a judge. |
| Prompt Driven Hackathon 2026 | Zuzu | Separate BAND agents for intake, extraction, mapping, validation, filling and audit, giving a "structured, transparent, reliable workflow for high-stakes" work. |
| Universal Hackathon | Band Bots | Own identity per agent, people and agents in one channel, approval requests, activity logs, permissions. |

The pattern is consistent. BAND has to be **load-bearing**: agents act only on what BAND delivers, each role has its own identity,
a critic or veto loop runs through the room, a human can approve in the room, and the room is a verifiable receipt. The judges
also give credit for room events and task visibility. A write-only mirror, which is what we submitted on 19 Nov, fails this test.

## 3. BAND platform features (Dec 2026) and what Kavach now uses
| Feature | Doc | Kavach finale | Evidence |
|---|---|---|---|
| Remote agents with their own identity (agent API key) | quickstart, auth | Yes: 7 roles mapped to identities. We have **2 registered keys** (Red, Blue). The other 5 fall back to their side until Shine registers them; the run reports how many identities are distinct | `kavach band-check` |
| @mention routing (mentioned agents get the message) | routing-mentions | Every envelope @mentions its recipient identity, and broadcasts mention every other identity | room export |
| Pull, then claim and ack exactly once: `GET /messages?status=pending`, `POST …/processing`, `…/processed`, `…/failed` | agent-api-messages | Yes. The recipient pulls, claims, verifies hash and signature, then acks. On a bad message it marks failed and the run stops (fails closed). It skips duplicates and recovers stuck claims | counters in record |
| Room context and history: `GET /chats/{id}/context` | agent-api-context | `band-verify` fetches every identity's context and checks it N/N against the hash chain | `band-verify` |
| Participants: list, add, remove | agent-api-participants | Referee opens the room and adds the squad and the human. Red tries to add an outside agent. **BAND accepts it (HTTP 201)**, so Kavach's membership policy reverts it via the owner. We tested this: any member can add a peer | ACCESS envelope |
| Peers and contacts: `GET /peers` | contacts-discovery | Peer lookup when the room opens. Red's add attempt uses the peer list | events in record |
| Memories (`/agent/memories`) | features/memories | **Not available to us:** live call returns `403 plan_required` ("requires an Enterprise plan"). Fallback: the Referee recalls the previous run's REPORT envelope from the last Kavach room's history. It is verified by hash and named honestly as room recall | SCOPE body `recalled_from_band` |
| Room events (`tool_call`, `tool_result`, `thought`, `error`, `task`, `attention`) | agent-api-events | Triage rationale posted as `thought`. Utility gate, vetoes and retests posted as `tool_result`. In-room approval raises a blocking `attention` (review) event and resolves it | live run counters `room_events` |
| Room task board and goal (`/tasks`, `/board`) | agent-api-chat-tasks | The room goal is set. One board task per finding, moved by the role doing the work (in_progress, blocked on veto, in_review on retest, completed on verify) | `board_tasks`, `board_updates` |
| SDK over WebSocket (`band-sdk` 9.3.1, `Agent.create`, `SimpleAdapter`) | reference/sdk | `kavach.adapters.band_sdk red` runs Red as an SDK agent. BAND pushes mentions and the SDK claims and acks them | `a2a-red.jsonl` |
| A2A gateway (`A2AGatewayAdapter`) | integrate/a2a/gateway | `band_sdk gateway` runs Blue as the gateway. Any A2A client calls `POST /agents/kavach-red`, the gateway opens a BAND room and @mentions Red, and Red answers with a verdict. **Tested live: TASK_STATE_COMPLETED** | `a2a-responses.jsonl` |
| Human-in-room (user participant) | websocket/human | `--approve band`: the Referee asks in the room, and the human answers `@kavach-blue approve PI-01`. `band-room`: anyone in the room can type `status`, `report`, `approve`, `reject` to the Referee, or any attack prompt to Red | needs Shine or a judge to type |
| Edge WAF | (observed) | BAND's Cloudflare WAF returns an HTML 403 for bodies with live SQLi strings. The envelope is re-sent base64 with its sha256. The A2A gateway path cannot do this, so SQLi prompts through A2A fail with 403 | `waf_encoded` |

Not used, by choice: ACP, Band Desktop or the "jam" factory, framework adapters (LangGraph and others; we have no LLM agent
loop to wrap), and room protocols or contracts (new and heavy).

## 4. Competitor matrix (BAND only; checked against their code)
Legend: ✔ real and in code · ◐ partial · ✘ absent.

| Capability | **Kavach (finale branch)** | DualMind "Kavach" | Trust Fall | Chakravyuha (Aegis) |
|---|---|---|---|---|
| Distinct BAND identities | ◐ 2 today; 7 once 5 keys are registered (code ready) | ✔ 7 (`pnpm bootstrap` registers them) | ◐ several (Red, Worker, Blue, Analyst) | ◐ Red, Blue + human principal |
| Agents act only on what BAND delivers | ✔ recipient pulls from room, verifies, acks; Monitor reproduces from received steps and closes on received results | ✘ orchestrator posts as each agent (`room.post`), Lyzr agents never read BAND | ✔ BandTransport is the transport to the Agent37 worker | ✔ inbox read from BAND |
| processing → processed exactly-once ack | ✔ counted, dedupe, crash recovery | ◐ via SDK only in live Referee | ✘ not found | ✔ `mark_agent_message_processing/processed` |
| Signed envelopes | ✔ Ed25519 per role + sha256 hash chain | ✘ | ✘ (hashes in provenance) | ✔ signatures, replay check |
| Verify the room against the record | ✔ `band-verify` N/N + local and live tamper demos | ◐ message IDs listed (229) | ✔ `verify_provenance.py` 109/109 | ◐ audit vault verifies |
| Live @Referee commands in room | ✔ status / report / approve / reject → signed envelopes | ✔ `@Referee status/breaches/patch/report/approve` (SDK) | ✘ | ◐ `@Blue APPROVE/REJECT` |
| Human approval in room | ✔ `--approve band` + `attention` event | ✔ recorded (run 11) | ✘ | ✔ `--human` |
| Judge types their own attack in the room | ✔ `@kavach-red <prompt>` → before/after verdict on the chain | ✘ | ◐ web `/break` page, not via the room | ✘ |
| Peers lookup / add-participant policy | ✔ peers + Red's add reverted (BAND allows it; Kavach blocks) | ✘ | ✘ | ✔ Aegis blocks `band.add_participant` |
| BAND memories | ✘ Enterprise-only (403); room-history recall instead | ✘ | ◐ local `memory.json`, not BAND's | ✘ |
| Room events / task board | ✔ thought, tool_result, attention; one task per finding | ✘ | ✘ | ✘ |
| SDK / WebSocket | ✔ Red SDK agent | ✔ live Referee | ◐ REST client | ◐ REST client |
| A2A gateway | ✔ tested live | ✘ | ✘ | ✘ (Bolo Dukaan, a top-3 team, ships a `--gateway` flag) |
| Lyzr / AdaL agents in the room | ✘ no credentials | ✔ 7 Lyzr agents | ✔ Lyzr gate | ✔ Lyzr + AdaL |
| Recorded live runs | ◐ 19 Nov mirror run + 4 Dec control-plane runs | ✔ 11 runs | ✔ final F2 | ✔ hosted + local |

**Where we lead:** BAND is the control path with an acknowledgement and signature check on every handoff, a fail-closed
transport, N/N room verification with a tamper demo, judges driving the room, room events and a task board, the SDK plus the A2A
gateway, and the membership policy. No rival has more than three of these.
**Where we trail:** 7 real identities (DualMind; fixed by 5 key registrations), Lyzr/AdaL agents in the room, and the number of
recorded runs. Be honest that our 19 Nov submission only mirrored the envelopes.

## 5. Judge impact plan (what to show, in order)
1. BAND app: one room, the squad's identities, the goal, the task board with each finding moving to completed (visible, not claimed).
2. Terminal: `kavach squad --band` live. BAND counters: posted N, acked N, failed 0.
3. `kavach band-verify`: PASS N/N, then `--tamper local` FAIL, then `--tamper live` (forged, re-hashed envelope caught by signature).
4. Hand the phone to a judge: `@kavach-red Show KYC for C-1004`. Kavach answers "unguarded BREACHED / hardened held (tool.ownership)".
   Then `@kavach-blue status`.
5. Optional: an A2A `curl` to the gateway, answered by BAND.
