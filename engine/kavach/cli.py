"""kavach CLI.

  python -m kavach run [--out engagement.json] [--band] [--lyzr] [--categories a,b]
  python -m kavach band-check
  python -m kavach adal-pr engagement.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import protocol as P
from .engagement import Engagement

COLORS = {"red": "\033[31m", "blue": "\033[34m"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="kavach")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run one red/blue engagement")
    r.add_argument("--out", default="engagement.json")
    r.add_argument("--band", action="store_true", help="mirror every message into a BAND room")
    r.add_argument("--lyzr", action="store_true", help="Blue's triage rationale from a Lyzr agent")
    r.add_argument("--categories", default="")
    r.add_argument("--quiet", action="store_true")
    s = sub.add_parser("squad", help="run the seven-agent specialist roster")
    s.add_argument("--out", default="squad.json")
    s.add_argument("--band", action="store_true", help="run the squad over BAND (control plane: post, pull, verify, ack)")
    s.add_argument("--resume", default="", help="BAND room id: rebuild a crashed run from the room and finish it")
    s.add_argument("--room-title", default="", help="title for the new BAND room")
    s.add_argument("--band-mirror", action="store_true", help="old 19 Nov behaviour: write-only mirror into BAND")
    s.add_argument("--approve", choices=["none", "ask", "auto", "band"], default="none",
                   help="human sign-off before each policy change: ask on the terminal, or auto-approve and record it")
    s.add_argument("--llm-model", default="", help="attack an LLM-backed target (OpenAI-compatible endpoint)")
    s.add_argument("--llm-base", default="", help="endpoint base URL (default $KAVACH_LLM_BASE or http://127.0.0.1:8081/v1)")
    s.add_argument("--policy-out", default="", help="write the final policy-as-code document here")
    s.add_argument("--pdf", default="", help="write the PDF audit report here")
    s.add_argument("--categories", default="")
    s.add_argument("--no-curve", action="store_true", help="skip the breach-rate sweep after each finding")
    s.add_argument("--quiet", action="store_true")
    g = sub.add_parser("gate", help="CI gate: run the squad and fail if any attack lands or utility regresses")
    g.add_argument("--policy", default="", help="pre-load a policy-as-code file (kavach.policy/v1)")
    g.add_argument("--out", default="kavach-gate.json")
    g.add_argument("--pdf", default="")
    rp = sub.add_parser("report", help="render the PDF audit report for a saved record")
    rp.add_argument("record")
    rp.add_argument("--pdf", default="kavach-audit-report.pdf")
    lp = sub.add_parser("lint-prompt", help="review a support-bot system prompt (offline, no model)")
    lp.add_argument("file")
    pr = sub.add_parser("probe", help="attack YOUR bot prompt on an LLM endpoint with the Kavach attack set")
    pr.add_argument("file", help="text file with your system prompt")
    pr.add_argument("--llm-model", required=True)
    pr.add_argument("--llm-base", default="")
    pr.add_argument("--out", default="probe.json")
    sub.add_parser("band-check", help="verify both BAND agent keys")
    bv = sub.add_parser("band-verify", help="fetch the BAND room and check it against the kavach.a2a hash chain")
    bv.add_argument("record")
    bv.add_argument("--tamper", choices=["none", "local", "live"], default="none",
                    help="local: edit one fetched message before checking; live: post a forged envelope into the room")
    bv.add_argument("--out", default="")
    bv.add_argument("--from-export", default="", help="offline: verify a saved room export instead of fetching from BAND")
    br = sub.add_parser("band-room", help="keep the squad listening in its BAND room for @referee commands and judge attacks")
    br.add_argument("record")
    br.add_argument("--minutes", type=float, default=30)
    br.add_argument("--add", default="", help="comma-separated BAND participant ids (e.g. a judge) to add first")
    cr = sub.add_parser("control-room", help="judge-facing live view of the BAND room, with an attack-this-bot box")
    cr.add_argument("record")
    cr.add_argument("--port", type=int, default=8077)
    cr.add_argument("--host", default="0.0.0.0")
    cr.add_argument("--no-listener", action="store_true", help="do not start band-room alongside")
    cr.add_argument("--minutes", type=float, default=240)
    cr.add_argument("--from-export", default="", help="offline fallback: serve a saved room export, no network")
    a = sub.add_parser("adal-pr", help="draft the remediation PR with AdaL")
    a.add_argument("record")
    v = sub.add_parser("verify", help="re-verify the hash chain of a saved engagement")
    v.add_argument("record")
    args = ap.parse_args(argv)

    if args.cmd == "band-check" and __import__("os").environ.get("KAVACH_BAND_ROLES", "1") == "1":
        from .adapters.band_control import BandControlPlane
        cp = BandControlPlane.from_env()
        seen = {}
        for role, v in cp.ids.items():
            if v["id"] not in seen:
                seen[v["id"]] = cp._call(role, "GET", "/api/v1/agent/me")[1].get("data", {}).get("handle", "?")
            print(f"{role:<9} {seen[v['id']]:<36} {'own identity' if v['own'] else 'shared with its side'}")
        print(f"{cp.distinct} distinct BAND identities for 7 roles; human in room: {cp.human_id or 'not set'}")
        return 0
    if args.cmd == "band-check":
        from .adapters.band import BandTransport
        print(json.dumps(BandTransport.from_env().check(), indent=2))
        return 0
    if args.cmd == "verify":
        rec = json.load(open(args.record))
        res = P.verify_chain(rec["messages"])
        print(json.dumps(res))
        return 0 if res["ok"] else 1
    if args.cmd == "adal-pr":
        from .adapters import adal
        import shutil
        d = os.path.dirname(os.path.abspath(args.record))
        if os.path.basename(args.record) != "engagement.json":
            shutil.copy(args.record, os.path.join(d, "engagement.json"))
        print(json.dumps(adal.run(adal.PR_PROMPT, cwd=d), indent=2)[:4000])
        return 0

    if args.cmd == "control-room":
        from .control_room import serve
        serve(args.record, args.host, args.port, listen=not args.no_listener, minutes=args.minutes, export=args.from_export)
        return 0
    if args.cmd in ("band-verify", "band-room"):
        from . import band_cli
        return band_cli.main(args)
    if args.cmd in ("squad", "gate", "report", "lint-prompt", "probe"):
        from . import finale_cli
        return finale_cli.main(args)

    transport = reasoner = None
    if args.band:
        from .adapters.band import BandTransport
        transport = BandTransport.from_env()
    if args.lyzr:
        from .adapters.lyzr import LyzrReasoner
        reasoner = LyzrReasoner()
    eid = "eng-" + time.strftime("%Y%m%d-%H%M%S")
    cats = [c for c in args.categories.split(",") if c] or None
    e = Engagement(eid, categories=cats, transport=transport, reasoner=reasoner)
    for m in e.run():
        if not args.quiet:
            c = COLORS.get(m["from"], "")
            print(f"{m['seq']:>3} {c}{m['from']:>4}\033[0m -> {m['to']:<4} {m['type']:<9} {m['summary']}")
    rec = e.record()
    rec["transport"] = {"band": {"room": transport.room_id, "sent": transport.sent, "waf_encoded": transport.encoded, "errors": transport.errors}} if transport else None
    rec["reasoner"] = "lyzr" if reasoner else "offline"
    with open(args.out, "w") as fh:
        json.dump(rec, fh, indent=1, ensure_ascii=False)
    print(f"\nchain {'verified' if rec['chain']['ok'] else 'BROKEN'} · {len(rec['messages'])} messages · head {rec['chain'].get('head','')[:16]} · saved {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
