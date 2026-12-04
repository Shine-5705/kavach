# How Kavach uses BAND (finale branch)

**Honest history.** In the 19 Nov submission, BAND was a write-only mirror: the engine acted first, then copied each
envelope into a room. On the finale branch BAND is the path the squad runs on, the place judges talk to it, and the
record a crashed run is rebuilt from. Everything below was run against api.band.ai on 4 Dec 2026 (IST) with real keys.

## 1. Every handoff goes through BAND
1. The sender posts the `kavach.a2a/0.2` envelope as **its own BAND identity**, @mentioning the recipient identity. The
   message carries the full JSON (or base64 plus sha256 when BAND's firewall refuses live attack text) and an Ed25519
   signature line for the sending role.
2. The recipient **pulls** it from the room, **claims** it (`POST …/messages/{id}/processing`), and checks the hash, the
   signature and that it is the exact envelope that was sent.
3. Pass: `POST …/processed`. Fail: `POST …/failed` and the run stops (**fail closed**). Already processed: skipped.
4. The engine continues from **the copy it received from BAND**. The Monitor reproduces a finding from the steps in the
   received FINDING and closes it only on the results in the received RESULT.
5. Since 4 Dec, 17:00 IST each of the 7 roles has **its own BAND agent** (`kavach-recon`, `kavach-red` as Injector,
   `kavach-social-engineer`, monitor, `kavach-patcher`, `kavach-auditor`, `kavach-blue` as Referee), so every envelope
   is pulled and acked by a different identity than the one that sent it: **readback 0**, 174 acks per run (broadcasts
   go to 6 recipients). With fewer identities, roles that share one verify by reading back and the other side acks as an
   observer.

## 2. A crashed run is rebuilt from BAND (resilience)
`kavach squad --resume <room>` reads the room, verifies every signed envelope, and re-runs the engine against them.
Each envelope it rebuilds must be **byte-identical** (same hash) to the one BAND holds, or the resume stops
("resume diverged"). Messages that were posted but never acked are taken from **BAND's ack queue** and acked. Then
the run carries on live from the next sequence number.

At 7/7 (room `58bdcf8e-4da8-4e32-8ee9-16282e6da23e`, `docs/band-finale/resilience-7id/`): killed at seq 40 (exit 137),
resume rebuilt **40/40 byte-identical**, recovered **1** from BAND's queue, finished in 32 s, band-verify **PASS 89/89**,
15/15 → 0/15, utility 10/10.

Earlier, at 2 identities (room `ce993a3b-69e1-4b9f-a934-7e6d210690ee`, `docs/band-finale/resilience/`): the squad was killed
with `KAVACH_CRASH_AFTER_CLAIM=40` (process exit 137, a message claimed but not acked). The resume rebuilt **40/40
envelopes byte-identical**, recovered **1** message from the queue, went live from seq 41 and finished: 89 envelopes,
15/15 → 0/15 attacks, utility 10/10, the same result as an uninterrupted run. `band-verify`: **PASS 89/89**.
At 2 identities kill and resume together took 42 s. Unit tests cover kill-and-resume and a diverged resume (`tests/test_band_control.py`).

## 3. Judges talk to the squad through BAND (control room)
`kavach control-room <record>` serves a page (stdlib server, no build step) that reads the room from BAND every
1.5 s: agent lanes, the room transcript with each row re-hashed and signature-checked, a live **BAND-VERIFY** badge,
every identity's ack queue (pending, processing, processed, failed), the room's task board, and the run's metrics.

- **Attack this bot.** A judge types any prompt, with no BAND account. The server posts it into the room as the Referee
  identity, labelled `[judge-desk] <name>:` (it is a relay and says so). The band-room listener picks it up from
  BAND's queue like any other @mention, and the reply comes back as signed envelopes: COMMAND, RESULT (the unguarded
  and the hardened PaisaPal) and the Monitor's VERIFIED or FINDING. Measured click-to-verdict in the browser: **8.3 and 8.4 s** at 7 identities
  (the page now polls 7 ack queues); 3.4 to 5.9 s at 2 identities. SQL text, which BAND's firewall refuses raw, goes base64.
- **Audit your prompt** (Kavach as a service). Paste a support bot's system prompt. It goes through the same room, and
  the Auditor posts a signed REPORT: which of the 7 controls are present, and the fix for each one that is missing.
- **Join the room.** BAND lets an agent add only its owner, sibling agents and global agents, so a person is added from
  the BAND app, or by id from the page with an operator token. In the room they can type `@kavach-red <prompt>`,
  `@kavach-blue status`, `approve` or `reject <reason>`.

## 4. Room features in use
| BAND feature | Kavach use |
|---|---|
| Participants + peers | The Referee opens the room, looks up peers, adds the squad. When Red adds an outside agent, BAND accepts it (HTTP 201) and Kavach's membership policy removes it (about 0.4 s); the block is an `ACCESS` envelope |
| Task board + goal | One task per finding, moved by the role doing the work: in_progress → blocked (veto) → in_review (retest) → completed |
| Room events | Triage reasoning as `thought`; utility gate, vetoes, retests as `tool_result`; approvals as a blocking `attention` event |
| Ack states | `processing` / `processed` / `failed` on every delivery; the control room shows each identity's queue live |
| Room history | `band-verify` checks every envelope in the room against the local chain (N/N); `--tamper local` and `--tamper live` show the FAIL and the rejected forgery; `--from-export` works offline |
| Room rename | Stray test rooms renamed `[archive] …` (`scripts/band_tidy_rooms.py`), so the judge room stands out |
| Cross-run recall | The Referee reads the previous Kavach room's signed REPORT into the new SCOPE (BAND Memories is Enterprise-only: `403 plan_required`) |
| band-sdk + A2A gateway | Red as an SDK agent over WebSocket; Blue as `A2AGatewayAdapter`, so any A2A client can send Red an attack (3 live calls recorded) |
| Identity locks | Squad and band-room hold a shared lock per identity; SDK listeners hold it exclusively, so they never take each other's messages |

## 5. Numbers (real runs, `docs/band-finale/MEASUREMENTS.md`)
Three back-to-back full runs at **7/7 identities**: 71.4, 67.7 and 64.2 s (**mean 67.8 s, stdev 3.6 s**); 89 envelopes
each; attacks 15/15 → **0/15** in every run; utility **10/10** in every run; 3 vetoes each; **174 processed, 0 failed**
acks per run; readback 0; about 731 API calls per run; band-verify **PASS 89/89** for each. Time to harden per finding,
mean: IND-01 2.8 s, SQL-01 3.0 s, AGY-01 3.8 s, PII-01 3.9 s, BOLA-01 5.1 s, PI-01 6.3 s (two patch rounds). The
target is deterministic, so the spread is BAND and network time. (At 2 identities: 41.9 s mean, stdev 1.0 s.)

## 6. Limits (4 Dec 2026)
- The Monitor agent's BAND handle reads `kaclearvach-monitor` (a typo when it was created; its display name is "Kaclearvach Monitor").
- The judge-desk relay posts as the Referee identity, not as the judge, and is labelled as a relay.
- No Lyzr or AdaL agent in the room (no credentials). Membership is enforced by Kavach, not BAND.
