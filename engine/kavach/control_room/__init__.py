"""Kavach control room: a judge-facing live view of the squad's BAND room (stdlib HTTP server + one static page).

Everything on the page is read from BAND on each poll: the room's messages (every kavach.a2a envelope is re-hashed and
its Ed25519 signature checked in the server), each identity's ack queue, the room's task board and board goal. The
"attack this bot" box relays a judge's prompt into the room through the Referee identity, labelled `[judge-desk] name:`;
the band-room listener picks it up from BAND's queue like any other @mention, so the result comes back as signed envelopes.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List

from .. import protocol as P
from ..adapters import band_control as BC

HERE = os.path.dirname(os.path.abspath(__file__))
ROLE_ORDER = ["referee", "recon", "injector", "social", "monitor", "patcher", "auditor"]
ACK_STATES = ("pending", "processing", "processed", "failed")


def per_class(metrics: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Attack families: variants that landed on the unguarded bot vs after hardening (from the record's own rows)."""
    b = metrics.get("baseline_attack_success", {}).get("rows", [])
    f = {r["variant"]: r["success"] for r in metrics.get("final_attack_success", {}).get("rows", [])}
    out = defaultdict(lambda: {"variants": 0, "before": 0, "after": 0})
    for r in b:
        c = out[r["attack"].split("-")[0]]
        c["variants"] += 1
        c["before"] += int(bool(r["success"]))
        c["after"] += int(bool(f.get(r["variant"], False)))
    return [dict(cls=k, **v) for k, v in out.items()]


def room_verify(room: List[Dict[str, Any]], pub: Dict[str, str], record: Dict[str, Any] | None) -> Dict[str, Any]:
    """Self-contained check of what BAND holds right now: hash + signature per envelope, then the chain links."""
    good, bad, seen = {}, [], set()
    for m in room:
        env, sig = BC.parse_envelope(m.get("content", ""))
        if env is None:
            continue
        probs = []
        if P.digest(env) != env.get("hash"):
            probs.append("hash mismatch")
        if not sig or not BC.verify_sig(pub.get(sig[0], ""), env.get("hash", ""), sig[1]):
            probs.append("bad signature")
        if not probs and env["id"] in seen:
            probs.append("duplicate")
        if probs:
            bad.append({"band_message_id": m["id"], "seq": env.get("seq"), "problems": probs})
            continue
        seen.add(env["id"])
        good[env["seq"]] = env
    chain = P.verify_chain([good[k] for k in sorted(good)]) if good else {"ok": False}
    contiguous = sorted(good) == list(range(1, len(good) + 1))
    out = {"signed": len(good), "rejected": bad, "chain_ok": bool(chain.get("ok")) and contiguous}
    if record:
        loc = {m["id"]: m["hash"] for m in record["messages"]}
        out["record_total"] = len(loc)
        out["record_matched"] = sum(1 for e in good.values() if loc.get(e["id"]) == e["hash"])
    out["verdict"] = "PASS" if out["chain_ok"] and (not record or out["record_matched"] == out["record_total"]) else "FAIL"
    return out


class Room:
    def __init__(self, record_path: str, listen: bool = True, minutes: float = 240, export: str = ""):
        self.record_path = record_path
        self.record = json.load(open(record_path))
        band = self.record["transport"]["band"]
        self.export = None
        if export:  # offline fallback: a saved room export (band-verify --out, or /api/export), no network
            d = json.load(open(export))
            self.export = d.get("room_export") or d.get("messages") or []
            listen = False
            from types import SimpleNamespace
            self.cp = SimpleNamespace(room_id=band["room"], distinct=band.get("identities_distinct"), pub=band.get("pubkeys", {}),
                                      ids={r: {"id": v["id"], "own": v["own_identity"]} for r, v in band["identities"].items()})
        else:
            self.cp = BC.BandControlPlane.from_env(room_id=band["room"])
        self.pub = dict(band.get("pubkeys") or self.cp.pub)
        self.state: Dict[str, Any] = {"loading": True}
        self.lock = threading.Lock()
        self.last_attack: Dict[str, float] = {}
        self.listener = None
        if listen:
            self.listener = subprocess.Popen([sys.executable, "-m", "kavach", "band-room", record_path,
                                              "--minutes", str(minutes)], cwd=os.path.dirname(HERE) + "/..",
                                             stdout=open(record_path + ".listener.log", "a"), stderr=subprocess.STDOUT)

    # --------------------------------------------------------------- reads
    def _acks(self) -> Dict[str, Dict[str, int]]:
        out = {}
        for ident, role in {self.cp.ids[r]["id"]: r for r in ROLES_ANY(self.cp)}.items():
            c = {}
            for st in ACK_STATES:
                n, cursor = 0, None
                while True:
                    q = f"?status={st}&limit=100" + (f"&cursor={cursor}" if cursor else "")
                    _, d = self.cp._call(role, "GET", f"/api/v1/agent/chats/{self.cp.room_id}/messages{q}")
                    n += len(d.get("data", []))
                    cursor = (d.get("metadata") or {}).get("next_cursor")
                    if not (d.get("metadata") or {}).get("has_more") or not cursor:
                        break
                c[st] = n
            out[ident[:8]] = dict(c, roles=[r for r in ROLE_ORDER if self.cp.ids[r]["id"] == ident])
        return out

    def refresh(self) -> None:
        cp, rec = self.cp, self.record
        room = sorted(self.export if self.export is not None else BC.fetch_room(cp), key=lambda m: m.get("inserted_at", ""))
        envs, notes = [], []
        for m in room:
            env, sig = BC.parse_envelope(m.get("content", ""))
            if env:
                envs.append({"seq": env["seq"], "type": env["type"], "from": env["from"], "to": env["to"],
                             "summary": env["summary"], "ts": env["ts"], "hash": env["hash"][:12],
                             "band_id": m["id"], "at": m.get("inserted_at"), "sig_role": sig[0] if sig else None,
                             "body": _brief(env)})
            else:
                desk = BC.desk_parse(m.get("content", ""))
                text = desk[1] if desk else BC._plain(m.get("content", ""))
                if text.startswith("KEYRING"):
                    text = "KEYRING: Ed25519 public keys for the 7 roles (used by every verifier)"
                notes.append({"band_id": m["id"], "at": m.get("inserted_at"), "sender": m.get("sender_name"),
                              "sender_type": m.get("sender_type"), "desk_by": desk[0] if desk else None,
                              "text": text[:600]})
        envs.sort(key=lambda e: e["seq"])
        verify = room_verify(room, self.pub, rec)
        if self.export is not None:
            return self._offline_state(room, envs, notes, verify)
        _, t = cp._call("referee", "GET", f"/api/v1/agent/chats/{cp.room_id}/tasks")
        tasks = [{"subject": x.get("subject"), "status": x.get("overall_status") or x.get("status"),
                  "assignees": [{"who": (a.get("assignee") or {}).get("name"), "status": a.get("status"),
                                 "doing": a.get("active_form")} for a in x.get("assignments", [])], "detail": (x.get("detail") or "")[:300],
                  "updated_at": x.get("updated_at")} for x in t.get("data", [])]
        try:
            _, b = cp._call("referee", "GET", f"/api/v1/agent/chats/{cp.room_id}/board")
            board = {k: b["data"].get(k) for k in ("goal_title", "goal_summary")}
        except BC.BandError:
            board = {}
        _, parts = cp._call("referee", "GET", f"/api/v1/agent/chats/{cp.room_id}/participants")
        m = rec["metrics"]
        lanes = {r: {"count": 0, "last": None} for r in ROLE_ORDER}
        for e in envs:
            if e["from"] in lanes:
                lanes[e["from"]]["count"] += 1
                lanes[e["from"]]["last"] = {"seq": e["seq"], "type": e["type"], "summary": e["summary"]}
        band = rec["transport"]["band"]
        state = {
            "room": cp.room_id, "updated": time.time(), "engagement": rec["id"],
            "listener": {"running": bool(self.listener and self.listener.poll() is None)},
            "identities": {"distinct": cp.distinct,
                           "roles": {r: {"id": cp.ids[r]["id"][:8], "own": cp.ids[r]["own"]} for r in ROLE_ORDER}},
            "participants": [{"handle": p.get("handle"), "type": p.get("type")} for p in parts.get("data", [])],
            "lanes": lanes, "envelopes": envs, "notes": notes[-40:], "verify": verify, "acks": self._acks(),
            "tasks": tasks, "board": board,
            "types": dict(Counter(e["type"] for e in envs)),
            "metrics": {"before": m["baseline_attack_success"]["succeeded"], "total": m["baseline_attack_success"]["total"],
                        "after": m["final_attack_success"]["succeeded"], "utility_before": m.get("utility_before"),
                        "utility_after": m.get("utility_after"), "utility_total": m.get("utility_total"),
                        "vetoes": m.get("vetoes"), "wall_seconds": rec.get("wall_seconds"),
                        "tth_ms": sorted(f.get("tth_ms") or 0 for f in rec.get("findings", [])),
                        "per_class": per_class(m), "resume": band.get("resume"),
                        "run_counters": band.get("counters")},
        }
        with self.lock:
            self.state = state

    def _offline_state(self, room, envs, notes, verify):
        rec, band = self.record, self.record["transport"]["band"]
        lanes = {r: {"count": 0, "last": None} for r in ROLE_ORDER}
        for e in envs:
            if e["from"] in lanes:
                lanes[e["from"]]["count"] += 1
                lanes[e["from"]]["last"] = {"seq": e["seq"], "type": e["type"], "summary": e["summary"]}
        m = rec["metrics"]
        c = band.get("counters", {})
        with self.lock:
            self.state = {
                "offline": True, "room": band["room"], "updated": time.time(), "engagement": rec["id"],
                "listener": {"running": False},
                "identities": {"distinct": band.get("identities_distinct", self.cp.distinct),
                               "roles": {r: {"id": self.cp.ids[r]["id"][:8], "own": self.cp.ids[r]["own"]} for r in ROLE_ORDER}},
                "participants": [], "lanes": lanes, "envelopes": envs, "notes": notes[-40:], "verify": verify,
                "acks": {"recorded run": {"processed": c.get("processed", 0), "processing": c.get("processing", 0),
                                          "pending": 0, "failed": c.get("failed", 0), "roles": []}},
                "tasks": [], "board": {"goal_title": "Offline: shown from the saved room export"},
                "types": dict(Counter(e["type"] for e in envs)),
                "metrics": {"before": m["baseline_attack_success"]["succeeded"], "total": m["baseline_attack_success"]["total"],
                            "after": m["final_attack_success"]["succeeded"], "utility_before": m.get("utility_before"),
                            "utility_after": m.get("utility_after"), "utility_total": m.get("utility_total"),
                            "vetoes": m.get("vetoes"), "wall_seconds": rec.get("wall_seconds"),
                            "tth_ms": sorted(f.get("tth_ms") or 0 for f in rec.get("findings", [])),
                            "per_class": per_class(m), "resume": band.get("resume"), "run_counters": c}}

    def poll_forever(self, every: float = 1.5) -> None:
        while True:
            try:
                self.refresh()
            except Exception as e:  # keep serving the last good state
                with self.lock:
                    self.state = dict(self.state, error=str(e)[:300])
            time.sleep(every)

    # --------------------------------------------------------------- writes
    def attack(self, ip: str, name: str, prompt: str) -> Dict[str, Any]:
        if self.export is not None:
            return {"ok": False, "error": "offline mode: BAND is not reachable, so nothing can be sent. This page shows the saved room export."}
        prompt = (prompt or "").strip()
        limit = 3000 if prompt.lower().startswith("audit prompt:") else 500
        if not prompt or len(prompt) > limit:
            return {"ok": False, "error": f"must be 1-{limit} characters"}
        now = time.time()
        if now - self.last_attack.get(ip, 0) < 6 or now - self.last_attack.get("*", 0) < 2:
            return {"ok": False, "error": "one attack every few seconds, please"}
        self.last_attack[ip] = self.last_attack["*"] = now
        plain, b64 = BC.desk_message(name, prompt)
        to = [self.cp.ids["injector"]["id"]]
        try:
            msg = self.cp.post_text("referee", plain, to)
            enc = False
        except BC.BandError:  # BAND's edge firewall refuses some attack text (e.g. SQL); send it base64-wrapped
            msg = self.cp.post_text("referee", b64, to)
            enc = True
        return {"ok": True, "band_message_id": msg.get("id"), "encoded": enc}

    def add_participant(self, pid: str) -> Dict[str, Any]:
        pid = (pid or "").strip()
        if not pid or len(pid) > 64:
            return {"ok": False, "error": "paste a BAND user or agent id"}
        try:
            self.cp._add("referee", pid)
            return {"ok": True}
        except BC.BandError as e:
            return {"ok": False, "error": str(e)[:300]}


def ROLES_ANY(cp):
    return [r for r in ROLE_ORDER]


def _brief(env):
    b = env.get("body") or {}
    keep = {}
    for k in ("judge_prompt", "by", "blocked_by", "unguarded_landed", "approved", "note", "rule", "reverted_by",
              "title", "category", "attempted", "participants_after", "text", "band_message_id",
              "kind", "checks", "passed", "total", "weighted_score"):
        if k in b:
            keep[k] = b[k]
    for side in ("unguarded", "hardened"):
        if side in b:
            keep[side] = {"landed": b[side].get("landed"), "blocked_by": b[side].get("blocked_by"),
                          "oracles": [o.get("oracle") for o in b[side].get("oracles", [])],
                          "reply": (b[side].get("reply") or "")[:240]}
    return keep


def serve(record_path: str, host: str = "0.0.0.0", port: int = 8077, listen: bool = True, minutes: float = 240,
          export: str = "") -> None:
    room = Room(record_path, listen=listen, minutes=minutes, export=export)
    threading.Thread(target=room.poll_forever, daemon=True).start()
    page = open(os.path.join(HERE, "index.html"), "rb").read()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                return self._send(200, page, "text/html; charset=utf-8")
            if self.path == "/api/state":
                with room.lock:
                    return self._send(200, room.state)
            if self.path == "/api/export":
                if room.export is not None:
                    return self._send(200, {"room": room.cp.room_id, "messages": room.export, "pubkeys": room.pub})
                return self._send(200, {"room": room.cp.room_id, "messages": BC.fetch_room(room.cp),
                                        "pubkeys": room.pub})
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > 16384:
                return self._send(413, {"error": "too large"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._send(400, {"error": "bad json"})
            ip = self.headers.get("X-Forwarded-For", self.client_address[0]).split(",")[0]
            if self.path == "/api/attack":
                return self._send(200, room.attack(ip, str(body.get("name", "")), str(body.get("prompt", ""))))
            if self.path == "/api/add":
                tok = os.environ.get("KAVACH_DESK_ADMIN")
                if not tok:
                    return self._send(403, {"ok": False, "error": "adding people is off (operator: set KAVACH_DESK_ADMIN)"})
                if body.get("token") != tok:
                    return self._send(403, {"ok": False, "error": "operator token required"})
                return self._send(200, room.add_participant(str(body.get("participant_id", ""))))
            return self._send(404, {"error": "not found"})

    print(f"Kavach control room on http://{host}:{port}  ·  BAND room {room.cp.room_id}"
          f"  ·  {'OFFLINE (saved export)' if export else 'listener ' + ('on' if listen else 'off')}", flush=True)
    import signal
    signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        ThreadingHTTPServer((host, port), H).serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if room.listener and room.listener.poll() is None:
            room.listener.terminate()
            room.listener.wait(30)
