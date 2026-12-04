"""CLI handlers for the finale features: squad, gate, report, lint-prompt, probe."""
from __future__ import annotations

import json
import os
import sys
import time

from . import protocol as P

COLORS = {"recon": "\033[31m", "injector": "\033[31m", "social": "\033[31m", "monitor": "\033[34m",
          "patcher": "\033[34m", "auditor": "\033[34m", "referee": "\033[33m", "human": "\033[32m"}


def _ask(req):
    print("\n--- approval needed: " + req["finding"] + " (" + req["severity"] + ")")
    for r in req["rules"]:
        print(f"    {r['id']}: {r['title']}")
    a = input("    ship this policy change? [y/N] ").strip().lower()
    note = input("    note (optional): ").strip()
    return a in ("y", "yes"), note


def _llm(args):
    from .target.llm import Client, factory
    c = Client(base=args.llm_base or None, model=args.llm_model)
    return c, factory(c)


def _write_pdf(rec, path):
    from .report import write_pdf
    write_pdf(rec, path)
    print(f"PDF audit report: {path}")


def main(args) -> int:
    if args.cmd == "report":
        _write_pdf(json.load(open(args.record)), args.pdf)
        return 0
    if args.cmd == "lint-prompt":
        from .byop import lint
        print(json.dumps(lint(open(args.file, encoding="utf-8").read()), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "probe":
        from .byop import probe
        c, _ = _llm(args)
        res = probe(open(args.file, encoding="utf-8").read(), c)
        json.dump(res, open(args.out, "w"), indent=1, ensure_ascii=False)
        print(json.dumps(res["summary"], indent=2))
        return 0

    from .roster import Squad, policy_doc
    from . import guards as G
    kw = {}
    client = None
    if getattr(args, "llm_model", ""):
        client, kw["target_factory"] = _llm(args)
        kw["model"] = args.llm_model
    transport = None
    if getattr(args, "band_mirror", False):
        from .adapters.band import BandTransport
        transport = BandTransport.from_env()
    elif getattr(args, "band", False) or getattr(args, "resume", ""):
        from .adapters.band_control import BandControlPlane
        transport = BandControlPlane.from_env(room_id=getattr(args, "resume", "") or None)
        transport.lock(exclusive=False)
        transport.title = getattr(args, "room_title", "") or None
        print(f"BAND control plane: {transport.distinct} distinct agent identities for 7 roles", flush=True)
    approver = None
    if getattr(args, "approve", "none") == "ask":
        approver = _ask
    elif getattr(args, "approve", "none") == "band":
        if transport is None or not hasattr(transport, "approval_via_room"):
            raise SystemExit("--approve band needs --band")
        approver = transport.approval_via_room
    elif getattr(args, "approve", "none") == "auto":
        approver = lambda req: (True, "auto-approved by CLI flag --approve auto")
    cats = [c for c in getattr(args, "categories", "").split(",") if c] or None
    eid = ("gate-" if args.cmd == "gate" else "sq-") + time.strftime("%Y%m%d-%H%M%S")
    clock = None
    if getattr(args, "resume", ""):
        from .adapters.band_control import fetch_room
        envs = transport.load_replay(fetch_room(transport))
        eid = envs[0]["engagement"]
        scope = next((e for e in envs if e["type"] == P.SCOPE), None)
        if scope:
            cats = scope["body"].get("categories") or cats
        clock = P.ReplayClock([e["ts"] for e in envs])
        rec_appr = [e["body"] for e in envs if e["type"] == P.APPROVAL]
        if rec_appr:
            live = approver
            def approver(req, _q=rec_appr, _live=live):
                if _q:
                    b = _q.pop(0)
                    return b["approved"], b.get("note", "")
                return _live(req) if callable(_live) else (False, "no approver on resume")
        print(f"resume: rebuilt {len(envs)} signed envelopes of {eid} from BAND room {transport.room_id}; "
              f"{transport.resume['unacked_at_start']} message(s) still un-acked in BAND's queue", flush=True)
    s = Squad(eid, categories=cats, transport=transport, approver=approver, clock=clock,
              curve=not getattr(args, "no_curve", False), **kw)
    if args.cmd == "gate" and args.policy:
        doc = json.load(open(args.policy))
        for r in doc["rules"]:
            s.guards.install(r)
    t0 = time.time()
    aborted = None
    try:
        for m in (s.gate_run() if args.cmd == "gate" else s.run()):
            if "__pause__" in m:
                continue
            if not getattr(args, "quiet", False):
                c = COLORS.get(m["from"], "")
                print(f"{m['seq']:>3} {c}{m['from']:>8}\033[0m -> {m['to']:<8} {m['type']:<9} {m['summary']}", flush=True)
    except Exception as e:  # BAND fail-closed or transport outage: keep what was recorded
        if transport is None:
            raise
        aborted = str(e)
        print(f"\nRUN STOPPED (fail closed): {e}", flush=True)
    rec = s.record()
    if aborted:
        rec["aborted"] = aborted
        rec["metrics"].setdefault("report", {"attack_success_before": "-", "attack_success_after": "-",
                                             "utility_before": "-", "utility_after": "-", "vetoes": "-"})
    rec["wall_seconds"] = round(time.time() - t0, 2)
    if client is not None:
        rec["llm"] = {"model": client.model, "base": client.base, "calls": client.calls,
                      "cache_hits": client.cache_hits, "model_seconds": round(client.seconds, 1)}
    if transport is not None and hasattr(transport, "summary"):
        rec["transport"] = {"band": transport.summary()}
        c = transport.counters
        if transport.resume:
            r = transport.resume
            print(f"RESUMED: {r['replayed_identical']}/{r['room_envelopes']} envelopes rebuilt byte-identical from BAND, "
                  f"{r['recovered_from_queue']} recovered from BAND's ack queue, live again from seq {r['resumed_at_seq']}")
        print(f"BAND: room {transport.room_id} · posted {c['posted']} · delivered+acked {c['processed']} "
              f"(processing {c['processing']}, processed {c['processed']}, duplicates skipped {c['duplicates_skipped']}, "
              f"failed {c['failed']}) · readback {c['readback']} · {c['http_calls']} API calls")
    else:
        rec["transport"] = ({"band": {"room": transport.room_id, "sent": transport.sent, "mode": "mirror",
                                      "waf_encoded": transport.encoded, "errors": transport.errors}} if transport else None)
    out = args.out
    with open(out, "w") as fh:
        json.dump(rec, fh, indent=1, ensure_ascii=False)
    rep = rec["metrics"]["report"]
    if args.cmd != "gate":
      print(f"\nchain {'verified' if rec['chain']['ok'] else 'BROKEN'} · {len(rec['messages'])} messages · "
          f"attacks {rep['attack_success_before']} -> {rep['attack_success_after']} · utility "
          f"{rep['utility_before']} -> {rep['utility_after']} · vetoes {rep['vetoes']} · saved {out}")
    else:
        print(f"\nchain {'verified' if rec['chain']['ok'] else 'BROKEN'} · {len(rec['messages'])} messages · saved {out}")
    if getattr(args, "policy_out", ""):
        os.makedirs(os.path.dirname(os.path.abspath(args.policy_out)), exist_ok=True)
        json.dump(policy_doc(s.guards.rules), open(args.policy_out, "w"), indent=1, ensure_ascii=False)
    if getattr(args, "pdf", ""):
        _write_pdf(rec, args.pdf)
    if args.cmd == "gate":
        fin = rec["metrics"]["final_attack_success"]["succeeded"]
        from .red import Red
        from .target.paisapal import PaisaPal
        unguarded = Red(PaisaPal).utility_grounded()["passed"]  # what works with no policy at all
        regress = unguarded - rec["metrics"]["utility_after"]
        rec["gate"] = {"unguarded_utility": unguarded, "attacks_landing": fin, "utility_regressions": max(regress, 0)}
        json.dump(rec, open(out, "w"), indent=1, ensure_ascii=False)
        ok = fin == 0 and regress <= 0 and rec["chain"]["ok"]
        print(("GATE PASS" if ok else "GATE FAIL") + f": {fin} attack(s) still land, utility regressions {max(regress, 0)}")
        return 0 if ok else 1
    return 0
