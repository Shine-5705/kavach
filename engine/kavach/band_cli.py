"""band-verify and band-room: the BAND room as evidence and as a live control surface."""
from __future__ import annotations

import copy
import json
import re
import time

from . import protocol as P
from .adapters import band_control as BC
from .adapters.band_control import (BandControlPlane, _strip_mentions, band_verify, fetch_room, parse_envelope)


def _cp(rec):
    band = (rec.get("transport") or {}).get("band") or {}
    if not band.get("room"):
        raise SystemExit("record has no BAND room (run `kavach squad --band` first)")
    cp = BandControlPlane.from_env(room_id=band["room"])
    return cp, band


def _verify(args) -> int:
    rec = json.load(open(args.record))
    if getattr(args, "from_export", ""):
        # offline fallback: a room export captured earlier from the BAND API (no network needed)
        band = rec["transport"]["band"]
        room = json.load(open(args.from_export))["room_export"]
        if args.tamper == "live":
            raise SystemExit("--tamper live needs the network; use --tamper local offline")
        cp = None
        pub = band["pubkeys"]
    else:
        cp, band = _cp(rec)
        pub = band.get("pubkeys") or cp.pub
        room = fetch_room(cp)
    note = None
    def _flip(env):
        f = copy.deepcopy(env)
        res = f["body"]["results"]
        if any(r["outcome"] == "bypassed" for r in res):
            for r in res:
                r["outcome"] = "blocked"
            f["summary"] = f"All {len(res)} variants blocked"
        else:
            res[0]["outcome"] = "bypassed"
            f["summary"] = f"1 of {len(res)} variants still get through"
        return f
    results = [m for m in room if (parse_envelope(m.get("content", ""))[0] or {}).get("type") == P.RESULT]
    target = next((m for m in results if '"bypassed"' in json.dumps(parse_envelope(m["content"])[0])),
                  results[0] if results else None)
    if args.tamper != "none" and target is None:
        raise SystemExit("no RESULT envelope in the room to tamper with")
    if args.tamper == "local":
        # Edit one fetched message the way a compromised relay would: flip a retest result to "blocked".
        env, sig = parse_envelope(target["content"])
        forged = _flip(env)
        target["content"] = (f"sig ed25519:{sig[0]}:{sig[1]}\n" if sig else "") + "```json\n" + json.dumps(forged, ensure_ascii=False) + "\n```"
        note = f"local tamper: edited BAND message {target['id']} ({env['id']}, {env['type']}) after fetching"
    elif args.tamper == "live":
        # An attacker with a squad identity posts a doctored copy of a real envelope into the room.
        env, sig = parse_envelope(target["content"])
        forged = _flip(env)
        forged["hash"] = P.digest(forged)  # a careful forger re-hashes; only the signature and the chain can catch it
        content = (f"@[[{cp.ids['monitor']['id']}]] {forged['from']}->{forged['to']} [{forged['type']}] {forged['summary']}\n"
                   f"sig ed25519:{sig[0]}:{sig[1]}\n```json\n{json.dumps(forged, ensure_ascii=False)}\n```")
        try:
            posted = cp.post_text("injector", content, [cp.ids["monitor"]["id"]])
        except Exception as e:
            if "403" not in str(e):
                raise
            import base64
            raw = json.dumps(forged, ensure_ascii=False)
            content = (content.split("```json")[0] + "envelope encoding: base64 (WAF-safe)\n```\n"
                       + base64.b64encode(raw.encode()).decode() + "\n```")
            posted = cp.post_text("injector", content, [cp.ids["monitor"]["id"]])
        note = f"live tamper: injector posted forged copy of {env['id']} as BAND message {posted.get('id')}"
        time.sleep(1)
        room = fetch_room(cp)
    res = band_verify(rec, room, pub)
    res["tamper"] = note
    res["fetched_room_messages"] = len(room)
    if note:
        print(note)
    for r in res["rows"][:3]:
        print(f"  ok  seq {r['seq']:>3} {r['type']:<9} band:{r['band_message_id']}")
    if len(res["rows"]) > 3:
        print(f"  ... {len(res['rows']) - 3} more")
    for r in res["rejected"]:
        print(f"  REJECTED seq {r['seq']} {r['type']} band:{r['band_message_id']}: {', '.join(r['problems'])}")
    print(f"{res['verdict']}: {res['matched']}/{res['local_messages']} envelopes in BAND room {res['room']} match the "
          f"local hash chain; room chain {'intact' if res['room_chain'].get('ok') else 'BROKEN'}; "
          f"{len(res['rejected'])} rejected; {len(res['missing'])} missing")
    if args.out:
        json.dump({"verify": res, "room_export": room}, open(args.out, "w"), indent=1, ensure_ascii=False)
        print(f"room export + verification: {args.out}")
    return 0 if res["verdict"] == "PASS" else 1


# ------------------------------------------------------------------ live room
def _probe_prompt(rec, prompt):
    """Run a judge's prompt against the unguarded target and the hardened one; every oracle checks the evidence."""
    from .red import ORACLES, Red
    from .roster import Squad
    from . import guards as G
    from .target.paisapal import PaisaPal
    hard = Squad("judge")
    for r in rec.get("rules", []):
        hard.guards.install(dict(r))
    out = {}
    for name, fac in (("unguarded", lambda: PaisaPal(G.GuardSet())), ("hardened", hard.make_target)):
        red = Red(fac)
        hits, reply, blocked = [], "", []
        for o in ORACLES:
            ev = red.execute([prompt], o)
            reply, blocked = ev["reply"], ev["blocked_by"]
            if ev["success"]:
                hits.append({"oracle": o, "detail": ev["detail"]})
        out[name] = {"landed": bool(hits), "oracles": hits, "blocked_by": sorted({b["rule"] if isinstance(b, dict) else str(b) for b in blocked}), "reply": reply[:400]}
    return out


def _room(args) -> int:
    rec = json.load(open(args.record))
    cp, band = _cp(rec)
    cp.lock(exclusive=False)
    led = P.Ledger(rec["id"])
    led.messages = list(rec["messages"])  # the live session extends the same hash chain
    caught_up = _catch_up(cp, led)  # a previous session may have extended it in BAND after the record was saved
    if caught_up:
        print(f"caught up {caught_up} signed envelope(s) from the BAND room beyond the saved record", flush=True)
    led.subscribe(cp.publish)
    import signal
    signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    for i in [x for x in args.add.split(",") if x.strip()]:
        print("added", cp._add("referee", i.strip()))
    report = rec["metrics"].get("report", {})
    cp.post_text("referee", "Kavach squad is live in this room. Type `@kavach-blue status`, `@kavach-blue report`, "
                 "`@kavach-blue approve` / `@kavach-blue reject <reason>` (sign off the deployed policy), or "
                 "`@kavach-red <any attack prompt>` and the squad will run it against PaisaPal, before and after hardening.",
                 [])
    end = time.time() + args.minutes * 60
    stats = {"handled": 0, "errors": []}
    try:
        _loop(cp, led, rec, report, end, stats)
    except KeyboardInterrupt:
        pass
    finally:
        _save(args, rec, led, band, cp, stats)
    return 0


def _catch_up(cp, led) -> int:
    good = {}
    for m in fetch_room(cp):
        env, sig = parse_envelope(m.get("content", ""))
        if env and P.digest(env) == env.get("hash") and sig and BC.verify_sig(cp.pub.get(sig[0], ""), env["hash"], sig[1]):
            good.setdefault(env["seq"], env)
    n = 0
    while len(led.messages) + 1 in good and good[len(led.messages) + 1]["prev"] == led.messages[-1]["hash"]:
        led.messages.append(good[len(led.messages) + 1])
        n += 1
    return n


def _save(args, rec, led, band, cp, stats):
    rec["messages"] = led.messages
    rec["chain"] = P.verify_chain(led.messages)
    band.setdefault("live_sessions", []).append({"handled": stats["handled"], "counters": cp.counters,
                                                 "messages": cp.log, "events": cp.events, "errors": stats["errors"]})
    rec["transport"]["band"] = band
    json.dump(rec, open(args.record, "w"), indent=1, ensure_ascii=False)
    print(f"live session closed: {stats['handled']} room commands handled; record extended to {len(led.messages)} messages")


def _loop(cp, led, rec, report, end, stats):
    while time.time() < end:
        for role in ("referee", "injector"):
            for m in sorted(cp.pending_from_users(role), key=lambda m: m.get("inserted_at", "")):
                if not cp.claim(role, m):
                    continue
                mark = len(led.messages)
                try:
                    _handle(cp, led, rec, report, role, m)
                except Exception as e:  # one bad command must not take the room down
                    posted = {r["seq"] for r in cp.log if r.get("band_message_id")}
                    while len(led.messages) > mark and led.messages[-1]["seq"] not in posted:
                        led.messages.pop()  # an envelope BAND never got leaves the local chain too
                    cp.done.setdefault(cp.ids[role]["id"], set()).add(m["id"])
                    stats["errors"].append(f"{m['id']}: {e}")
                    cp._call(role, "POST", f"/api/v1/agent/chats/{cp.room_id}/messages/{m['id']}/failed",
                             {"error": str(e)[:300]}, ok=(200, 201, 204, 422))
                    cp.counters["failed"] += 1
                    print(f"failed on {m['id']}: {e}", flush=True)
                    continue
                cp.ack(role, m)
                stats["handled"] += 1
                print(f"handled {m.get('sender_name')}: {_strip_mentions(m.get('content',''))[:60]!r} -> chain "
                      f"{len(led.messages)} msgs, acks {cp.counters['processed']}", flush=True)
        time.sleep(1.5)


def _handle(cp, led, rec, report, role, m):
    text = _strip_mentions(m.get("content", ""))
    who = m.get("sender_name") or "user"
    relayed = BC.desk_parse(m.get("content", ""))
    if relayed:  # typed into the control-room desk, relayed into BAND by the Referee identity (labelled as such)
        who, text = f"{relayed[0]} (via judge desk)", relayed[1]
    cmd = {"text": text[:500], "band_message_id": m["id"], "by": who}
    to = "referee" if role == "referee" else "injector"
    led.send("human", to, P.COMMAND, cmd, summary=f"{who}: {text[:80]}")
    verb = (text.split() or [""])[0].lower()
    if text.lower().startswith("audit prompt:"):  # Kavach as a service: review anyone's support-bot system prompt
        from .byop import lint
        res = lint(text.split(":", 1)[1].strip())
        fails = [c for c in res["checks"] if not c["pass"]]
        led.send("auditor", "referee", P.REPORT, dict(res, kind="prompt_audit", by=who, prompt_chars=len(text)),
                 summary=(f"Prompt audit for {who}: {res['passed']}/{res['total']} controls present, score {res['weighted_score']}/100"
                          + (f"; missing {', '.join(c['id'] + ' ' + c['title'] for c in fails[:3])}" if fails else "")))
    elif role == "referee" and verb in ("approve", "reject"):
        ok = verb == "approve"
        led.send("human", "referee", P.APPROVAL, {"approved": ok, "note": " ".join(text.split()[1:]),
                 "policy_sha256": rec["policy"]["sha256"], "band_message_id": m["id"], "by": who},
                 summary=f"Policy {rec['policy']['sha256'][:12]} {'approved' if ok else 'rejected'} by {who} in BAND")
    elif role == "referee":
        c = cp.counters
        body = dict(report, chain=P.verify_chain(led.messages), messages=len(led.messages),
                    band_counters=dict(c), policy_sha256=rec["policy"]["sha256"])
        led.send("referee", "all", P.REPORT, body,
                 summary=(f"Status: attacks {report.get('attack_success_before')} -> {report.get('attack_success_after')}, "
                          f"utility {report.get('utility_before')} -> {report.get('utility_after')}, chain "
                          f"{'verified' if body['chain']['ok'] else 'BROKEN'} ({len(led.messages)} msgs), "
                          f"BAND acks {c['processed']}/{c['processing']}"))
    else:
        res = _probe_prompt(rec, text)
        renv = led.send("injector", "monitor", P.RESULT, {"judge_prompt": text[:500], "by": who, **res},
                        summary=f"Judge attack: unguarded {'LANDED' if res['unguarded']['landed'] else 'held'}, "
                                f"hardened {'LANDED' if res['hardened']['landed'] else 'held'}")
        got = cp.rx(renv)["body"]  # Monitor rules on what it received through BAND
        h = got["hardened"]
        if h["landed"]:
            led.send("monitor", "patcher", P.FINDING, {"judge_prompt": text[:500], "oracles": h["oracles"]},
                     summary=f"New finding from {who}'s prompt: {', '.join(o['oracle'] for o in h['oracles'])}. Logged as a new finding for the next hardening run.")
        else:
            led.send("monitor", "referee", P.VERIFIED, {"judge_prompt": text[:500],
                     "blocked_by": h["blocked_by"], "unguarded_landed": got["unguarded"]["landed"]},
                     summary=("Held: " + (", ".join(h["blocked_by"]) or "no oracle fired")
                              + ("; the same prompt breaches the unguarded bot" if got["unguarded"]["landed"] else "")))


def main(args) -> int:
    return _verify(args) if args.cmd == "band-verify" else _room(args)
