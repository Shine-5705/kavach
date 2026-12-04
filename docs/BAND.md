# How Kavach uses BAND (finale branch)

**Honest history.** In the 19 Nov submission, BAND was a write-only mirror: the engine acted first, then copied each envelope
into a room (48/48 envelopes, room `3beed58b…` and earlier). The finale branch makes BAND the path the squad runs on.

## What happens on every handoff
1. The sender posts the `kavach.a2a/0.2` envelope as **its own BAND identity**. The message @mentions the recipient identity,
   and carries the full JSON (or base64 plus sha256 when BAND's WAF blocks a live attack string) and an Ed25519 signature line.
2. The recipient **pulls** it from the room (`GET /agent/chats/{id}/messages?status=pending`), **claims** it
   (`POST …/messages/{mid}/processing`), and checks the hash, the signature and that it is the exact envelope that was sent.
3. If it passes: `POST …/processed`. If it fails: `POST …/failed`, and the run stops (**fail closed**).
   A message already processed is skipped, never acted on twice. A claim left stuck by a crash is picked up again.
4. The engine continues from **the copy it received from BAND**. The Monitor reproduces a finding from the steps in the received
   FINDING, and closes it only on the results in the received RESULT.

## Room features in use
| BAND feature | Kavach use |
|---|---|
| Participants + peers | Referee opens the room, looks up peers, adds the squad and the human. Red then tries to add an outside agent: BAND accepts the call (HTTP 201), and Kavach's membership policy removes it within about 0.4 s. The block is recorded as an `ACCESS` envelope |
| Task board + room goal | One task per finding. The role doing the work moves it: in_progress → blocked (veto) → in_review (retest) → completed |
| Room events | Triage rationale goes out as `thought`. Utility gate, vetoes and retests go out as `tool_result`. Approval raises a blocking `attention` event, resolved by the human's reply |
| Human in the room | `squad --band --approve band`: the Referee asks, the human answers `@kavach-blue approve PI-01`. `band-room`: anyone in the room can type `@kavach-blue status / report / approve / reject <reason>`, or `@kavach-red <any attack prompt>`. Each command and its answer becomes a signed envelope on the same chain |
| Room history | `band-verify` fetches each identity's context and checks every envelope against the local chain (N/N), then rejects forgeries. `--tamper local` edits a fetched message and the check FAILS. `--tamper live` posts a forged, re-hashed envelope, which the signature check catches |
| Cross-run recall | The Referee reads the previous Kavach room's signed REPORT (policy hash, rules) into the new SCOPE. BAND Memories needs Enterprise (`403 plan_required`), so we say so |
| band-sdk (WebSocket) | `python -m kavach.adapters.band_sdk red`: Red as an SDK agent. BAND pushes each mention to it and the SDK claims and acks it |
| A2A gateway | `python -m kavach.adapters.band_sdk gateway`: Blue runs `A2AGatewayAdapter`. Any A2A client can `SendMessage` to `/agents/kavach-red`, BAND opens a room, Red answers, and the task completes |

## Evidence (recorded 4 Dec 2026, 13:28 IST, room `b6c23ebb-4051-403e-a6b1-784015a3d4b4`)
- `docs/band-finale/squad-live-run.json`: 89 envelopes, chain verified. 15/15 attacks landed before hardening, 0/15 after; utility 10/10; 3 vetoes.
- BAND counters: posted 89; pulled and acked 47 (processing 47 = processed 47); read back 42 (roles sharing an identity);
  failed 0; WAF-encoded 1; 25 room events; 6 board tasks, all completed; 62 task updates.
- `band-room-export.json` and `verify-pass.txt`: **PASS 89/89**. `verify-tamper-local.txt`: FAIL 88/89 at seq 39 (hash mismatch).
  `verify-test-room-live-forgeries.txt`: forged envelopes posted into a test room are named and rejected, and the genuine chain stays 30/30.
- `a2a-transcript.txt`, `a2a-red.jsonl`: three A2A `SendMessage` calls through the BAND gateway. Each one completed, and each
  breached the unguarded bot but held on the hardened one (tool.ownership, tool.refund_policy, out.pii).
- `screens/`: room view rendered from the BAND API export, the task board, verify, tamper, A2A.

## Limits (as of 4 Dec 2026)
- 2 distinct identities (Red, Blue) until 5 more agent keys are registered. Set them as `BAND_<ROLE>_ID/KEY`; the code needs no change.
- No Lyzr or AdaL agent sits in the room (no credentials on this machine).
- Payloads with SQL injection are blocked by BAND's WAF on the A2A path (HTTP 403 from Cloudflare). The squad path re-sends them base64.
- Membership is enforced by Kavach, not by BAND: BAND lets any member add a peer, and Kavach removes anyone added by an offense role.
