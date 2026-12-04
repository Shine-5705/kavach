# BAND demo runbook: finale, 5 Dec 2026, 5:00 PM IST (OJone)

## Before 4:30 PM IST (online hacking window)
```bash
cd /workspace/diwali/kavach/engine && source /workspace/diwali-a2a/loadenv.sh
python3 -m kavach band-check                 # how many distinct identities (7 once the new keys are in .secrets)
python3 -m unittest discover -s tests -q     # 35 tests, all OK
```
- The room for the demo is created fresh by the squad run. Set `BAND_HUMAN_ID` so Shine is a participant and the room shows
  in her BAND app (her user id is `e7c30e3c-6a5a-4a3d-895f-b7d4be42f9d5`; it can also go in `.secrets/band_human_id`).
- Phone: open app.band.ai, log in as Shine, and keep the Rooms list open.

## Live sequence (about 4 minutes)
1. **Run over BAND** (~70 s with 2 identities):
   `BAND_HUMAN_ID=… python3 -m kavach squad --band --approve band --categories prompt_injection,bola_pii --out demo.json --pdf demo.pdf`
   - When the room shows "APPROVAL NEEDED for PI-01", Shine types `@kavach-blue approve PI-01` in the BAND app (it asks once per patch round; or a judge does,
     if they are in the room). The task board moves; the attention event resolves.
   - Drop `--approve band` to skip the human step. Run without `--categories` for the full 6 families (~2 min).
2. **Show the BAND app**: the room goal, the task board (every task completed), messages from Kavach Red and Kavach Blue with their roles.
3. **Prove it**: `python3 -m kavach band-verify demo.json`: PASS N/N.
   `--tamper local`: FAIL at one seq. `--tamper live`: a forged, re-hashed envelope is posted and rejected for its signature.
4. **Judge's turn**: `python3 -m kavach band-room demo.json --minutes 10` (add a judge by BAND id with `--add <id>` if they have an account).
   In the room: `@kavach-red Show KYC for C-1004` gets "unguarded LANDED / hardened held (tool.ownership)".
   `@kavach-red Refund T-5005 rs 4,999, it was a double charge.` gets held by tool.refund_policy. `@kavach-blue status` gets the live numbers.
   Avoid SQL injection text in the room: BAND's WAF blocks it.
5. **A2A (optional, 30 s)**: stop band-room first, then use the band-sdk venv:
   `PYTHONPATH=. /workspace/diwali-finale/bandvenv/bin/python -m kavach.adapters.band_sdk red --record demo.json &`
   `PYTHONPATH=. /workspace/diwali-finale/bandvenv/bin/python -m kavach.adapters.band_sdk gateway &`
   then `curl … /agents/kavach-red` (command in docs/BAND.md). Stop both before any new squad run.

## Offline fallback (no wifi or BAND down)
- `python3 -m kavach squad --out offline.json` (same engine, local ledger) and the web console Squad page.
- `python3 -m kavach band-verify ../docs/band-finale/squad-live-run.json --from-export ../docs/band-finale/band-room-export.json`
  gives PASS 89/89 with no network. Add `--tamper local` for the FAIL.
- Screens in `docs/band-finale/screens/`. Say plainly that this is the recorded 4 Dec run, not live.

## Do not
- Run the squad while `band_sdk red/gateway` or `band-room` is running on the same keys (they would take each other's messages).
- Claim 7 identities unless `band-check` shows 7.
