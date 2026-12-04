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
5. Roles that share an identity (see Limits) verify by reading the message back from the room, and the other side's
   identity is mentioned as an observer: it pulls, verifies and acks too, so no queue is left with stale messages.

## 2. A crashed run is rebuilt from BAND (resilience)
`kavach squad --resume <room>` reads the room, verifies every signed envelope, and re-runs the engine against them.
Each envelope it rebuilds must be **byte-identical** (same hash) to the one BAND holds, or the resume stops
("resume diverged"). Messages that were posted but never acked are taken from **BAND's ack queue** and acked. Then
the run carries on live from the next sequence number.

Recorded demo (room `ce993a3b-69e1-4b9f-a934-7e6d210690ee`, `docs/band-finale/resilience/`): the squad was killed
with `KAVACH_CRASH_AFTER_CLAIM=40` (process exit 137, a message claimed but not acked). The resume rebuilt **40/40
envelopes byte-identical**, recovered **1** message from the queue, went live from seq 41 and finished: 89 envelopes,
15/15 → 0/15 attacks, utility 10/10, the same result as an uninterrupted run. `band-verify`: **PASS 89/89**.
Kill and resume together took 42 s. Unit tests cover kill-and-resume and a diverged resume (`tests/test_band_control.py`).

## 3. Judges talk to the squad through BAND (control room)
`kavach control-room <record>` serves a page (stdlib server, no build step) that reads the room from BAND every
1.5 s: agent lanes, the room transcript with each row re-hashed and signature-checked, a live **BAND-VERIFY** badge,
every identity's ack queue (pending, processing, processed, failed), the room's task board, and the run's metrics.

- **Attack this bot.** A judge types any prompt, with no BAND account. The server posts it into the room as the Referee
  identity, labelled `[judge-desk] <name>:` (it is a relay and says so). The band-room listener picks it up from
  BAND's queue like any other @mention, and the reply comes back as signed envelopes: COMMAND, RESULT (the unguarded
  and the hardened PaisaPal) and the Monitor's VERIFIED or FINDING. Measured round trip: **3.4 to 5.9 s**; SQL text,
  which BAND's firewall refuses raw, goes base64 and took up to 23 s once.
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
Three back-to-back full runs on live BAND: wall time **41.9 s mean, stdev 1.0 s**; 89 envelopes each; attacks
15/15 → **0/15** in every run; utility **10/10** in every run; 3 vetoes each; **0 failed acks**; about 512 API calls per
run. Time to harden per finding, mean over 3 runs: SQL-01 2.7 s, IND-01 2.9 s, PII-01 3.9 s, AGY-01 3.9 s,
BOLA-01 4.9 s, PI-01 5.8 s (two patch rounds). The target is deterministic, so the variance is BAND and network time.

## 6. Limits (4 Dec 2026)
- **2 distinct identities (Red, Blue), not 7.** Registering agents needs a BAND *user* key or the BAND app; agent keys
  get `403 This endpoint cannot be accessed by agents`. `scripts/band_register_roles.py` registers the other five as soon
  as a user key is saved; no other code change is needed.
- The judge-desk relay posts as the Referee identity, not as the judge, and is labelled as a relay.
- No Lyzr or AdaL agent in the room (no credentials). Membership is enforced by Kavach, not BAND.
