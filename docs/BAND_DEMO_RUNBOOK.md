# BAND demo runbook: finale, 5 Dec 2026 (OJone, Bengaluru)

Online hacking ends **5:00 PM IST**; demos **5:00 to 6:00 PM IST**. Times below are IST.

## 1. Before 4:30 PM: prepare (box or laptop)
```bash
cd /workspace/diwali/kavach/engine && source /workspace/diwali-a2a/loadenv.sh
python3 -m kavach band-check                  # must say: 7 distinct BAND identities for 7 roles
python3 -m unittest discover -s tests -q      # 40 tests, OK
pgrep -af "kavach (squad|band-room|control-room)|band_sdk"   # nothing else may be using the keys
```
- **Judge room (pinned, 7 agents + Shine):** `814ad877-92cb-4c05-821b-aeeeedc38dc2`, titled "Kavach · LIVE judge room ·
  7 agents · jury (HiDevs finale)". Created 5 Dec 12:23 IST by the run recorded in the jury video, with `BAND_HUMAN_ID`
  set, so Shine (user `guptashine5002`) is a member and can type `@kavach-blue approve PI-01` from the BAND app. Its record
  is `/workspace/diwali-finale/judge-room-jury/record.json` (97 envelopes incl. the recorded desk session; snapshot in
  `docs/band-finale/judge-room-jury/`). Earlier judge rooms `b94e6dea…` (7 agents, no human) and `365a7099…`
  (2 identities) are kept as evidence only; other test rooms are renamed `[archive] …`.

## 2. Start the control room (keep it running through the demo)
```bash
python3 -m kavach control-room /workspace/diwali-finale/judge-room-jury/record.json --port 8077 --minutes 240
# open http://localhost:8077   (it also starts the band-room listener; Ctrl-C stops both and saves the record)
```
Check: header dot green, "squad listening", badge **BAND-VERIFY … chain intact · record N/N**, both ack queues
`pending 0` on all 7 identities. To let a judge use it from their own phone, the laptop and phone must share a network
(`http://<laptop-ip>:8077`). Exposing it to the internet (for example a tunnel) is Shine's call; it lets anyone post
into the room, rate-limited to one attack every 6 s per address.

To add someone to the room from the page, start it with `KAVACH_DESK_ADMIN=<token>`; otherwise that box is off.

## 3. Live sequence (3 minutes; script in DEMO_SCRIPT_FINALE.md)
1. **Control room overview (30 s).** Lanes, transcript, badge, ack queues, task board, 15/15 → 0/15, utility 10/10.
2. **Judge attacks (60 s).** Hand the laptop to a judge: chip "Other customer" or their own text → Send. Steps tick in
   about 8 s: relayed into BAND → pulled from BAND's queue (COMMAND) → RESULT → Monitor's VERIFIED. Unguarded: Breached;
   hardened: Held, with the rule. Then "Everyday request": the hardened bot still answers.
3. **Audit your prompt (20 s).** Tab "Audit your prompt", paste a short prompt → signed Auditor REPORT, 7 controls.
4. **Resilience (40 s, terminal; at 7/7 the kill takes ~35 s and the resume ~32 s):**
   ```bash
   KAVACH_CRASH_AFTER_CLAIM=40 python3 -m kavach squad --band --quiet --room-title "Kavach resilience (live)" --out /tmp/x.json
   # exit 137: killed with a message claimed but not acked. Note the "BAND room:" line
   python3 -m kavach squad --resume <room> --quiet --out /tmp/resumed.json
   # RESUMED: 40/40 envelopes rebuilt byte-identical from BAND, 1 recovered from BAND's ack queue, live again from seq 41
   python3 -m kavach band-verify /tmp/resumed.json              # PASS 89/89
   ```
   Stop the control room first (Ctrl-C) or run this from a second shell: both take shared locks, so they may run together,
   but the SDK listeners may not.
5. **Proof (20 s).** `python3 -m kavach band-verify /workspace/diwali-finale/judge-room-jury/record.json --tamper local` → FAIL at one seq.

## 4. Offline fallback (wifi or BAND down)
```bash
python3 -m kavach control-room ../docs/band-finale/judge-room-jury/record.json --port 8077 \
   --from-export ../docs/band-finale/judge-room-jury/room-export.json    # no keys, no network
python3 -m kavach band-verify ../docs/band-finale/squad-live-run.json --from-export ../docs/band-finale/band-room-export.json
```
The page says **OFFLINE · saved BAND export, nothing is sent** and the attack box is disabled. Then play the local video
`/workspace/diwali-finale/video/kavach-7agent-jury-demo.mp4` (104 s, real recorded 7-agent run of 5 Dec 12:23 IST, room
`814ad877…`; older: `kavach-control-room-demo.mp4`, 60 s, 4 Dec) and show
`docs/band-finale/control-room/*.png` and `docs/band-finale/resilience/`. Say plainly that it is the recorded run.

## 5. Do not
- Run `band_sdk red/gateway` while the squad, band-room or control room uses the same keys (the lock refuses it anyway).
- Claim 7 identities unless `band-check` shows 7 (it did on 4 Dec, 17:00 IST). Say "relayed by the Kavach desk", not "posted as the judge".
- Paste real secrets into "Audit your prompt": it is posted into the room.

## 6. Running on Shine's laptop
The box builds `/workspace/diwali-finale/kavach-laptop-bundle.zip` (not in git: it holds the BAND keys). On the laptop:
`./start.sh` (live, room `814ad877…`, record `live/record.json`) or `./offline.sh`; see its `README-LAPTOP.md`.
The identity lock is per machine (`/tmp`), so it does not stop the box and the laptop running the same keys at once:
run Kavach in one place only. Deck for the 4-minute pitch: `docs/band-finale/kavach-finale-jury-deck.pdf`.
