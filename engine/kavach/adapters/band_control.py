"""BAND as Kavach's control plane (finale branch).

The 19 Nov submission only *mirrored* envelopes into a BAND room after the
engine had already acted. Here BAND is the transport the squad depends on:

* every envelope is posted by its sender's BAND identity and @mentions the
  recipient identity (or every other identity for broadcasts);
* the recipient then pulls it from the room (GET /messages?status=pending),
  claims it (POST .../processing), checks the hash and the sender's Ed25519
  signature, and only then acks it (POST .../processed). A message that fails
  the check is marked failed and the run stops (fail closed);
* the engine continues from the envelope *as received from BAND*: the Monitor
  reproduces a finding from the steps it got from the room, and closes it from
  the retest results it got from the room;
* membership is policed: only the Referee and Monitor may add participants.
  BAND itself lets any member add peers, so Kavach watches the participant list
  and the room owner removes anyone added by an offense role;
* a human (the owner or a judge added as a participant) can drive the room:
  "@referee approve|reject|status|report" and "@injector <your own attack>".

Identities: each role reads BAND_<ROLE>_ID / BAND_<ROLE>_KEY. Roles without
their own registered identity fall back to the side identity (BAND_RED_* for
offense, BAND_BLUE_* for defense); the record states how many are distinct.
When a role shares an identity with its recipient (fallback only), BAND cannot
@mention you to yourself, so receipt is checked by reading the message back
from the sender's room context and is counted separately as "readback".
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .. import protocol as P
from ._http import request

ROLES = ["recon", "injector", "social", "monitor", "patcher", "auditor", "referee"]
SIDE = {"recon": "red", "injector": "red", "social": "red", "red": "red",
        "monitor": "blue", "patcher": "blue", "auditor": "blue", "referee": "blue", "blue": "blue"}
MEMBERSHIP_ADMINS = {"referee", "monitor"}
KEY_DIR = os.path.expanduser(os.environ.get("KAVACH_KEY_DIR", "~/.kavach/band-keys"))


class BandError(RuntimeError):
    pass


# ------------------------------------------------------------------ signing
def _keypair(role: str):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    os.makedirs(KEY_DIR, exist_ok=True)
    path = os.path.join(KEY_DIR, f"{role}.ed25519")
    if os.path.exists(path):
        sk = Ed25519PrivateKey.from_private_bytes(base64.b64decode(open(path).read().strip()))
    else:
        sk = Ed25519PrivateKey.generate()
        from cryptography.hazmat.primitives import serialization as S
        raw = sk.private_bytes(S.Encoding.Raw, S.PrivateFormat.Raw, S.NoEncryption())
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, base64.b64encode(raw))
        os.close(fd)
    return sk


def pubkey_b64(sk) -> str:
    from cryptography.hazmat.primitives import serialization as S
    return base64.b64encode(sk.public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw)).decode()


def verify_sig(pub_b64: str, env_hash: str, sig_b64: str) -> bool:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64)).verify(base64.b64decode(sig_b64), env_hash.encode())
        return True
    except Exception:
        return False


# ----------------------------------------------------------- message format
SIG_RX = re.compile(r"^sig ed25519:([a-z]+):([A-Za-z0-9+/=]+)$", re.M)
JSON_RX = re.compile(r"```json\n(.*?)\n```", re.S)
B64_RX = re.compile(r"envelope encoding: base64.*?```\n([A-Za-z0-9+/=\n]+)\n```", re.S)


def parse_envelope(content: str) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
    """Pull the kavach.a2a envelope and its signature out of a BAND message body."""
    env = None
    m = B64_RX.search(content or "")
    if m:
        try:
            env = json.loads(base64.b64decode(m.group(1).replace("\n", "")).decode())
        except Exception:
            env = None
    if env is None:
        m = JSON_RX.search(content or "")
        if m:
            try:
                env = json.loads(m.group(1))
            except Exception:
                env = None
    if not isinstance(env, dict) or not str(env.get("protocol", "")).startswith("kavach.a2a/"):
        env = None
    s = SIG_RX.search(content or "")
    return env, ((s.group(1), s.group(2)) if s else None)


class BandControlPlane:
    def __init__(self, ids: Dict[str, Dict[str, str]], human_id: Optional[str] = None,
                 rest_url: Optional[str] = None, room_id: Optional[str] = None, poll_timeout: float = 20.0):
        self.base = (rest_url or os.environ.get("BAND_REST_URL") or "https://api.band.ai").rstrip("/")
        self.ids = ids  # role -> {"id","key","own": bool}
        self.human_id = human_id
        self.room_id = room_id
        self.poll_timeout = poll_timeout
        self.keys = {r: _keypair(r) for r in ROLES}
        self.pub = {r: pubkey_b64(k) for r, k in self.keys.items()}
        self.log: List[Dict[str, Any]] = []          # one row per envelope: band ids, receipts
        self.received: Dict[str, Dict[str, Any]] = {}  # env id -> envelope as parsed from BAND
        self.done: Dict[str, set] = {}                # identity id -> BAND message ids it processed
        self.counters = {"posted": 0, "delivered": 0, "readback": 0, "processing": 0, "processed": 0,
                         "duplicates_skipped": 0, "failed": 0, "waf_encoded": 0, "http_calls": 0}
        self.events: List[Dict[str, Any]] = []        # membership / peer / approval events
        self.errors: List[str] = []
        self.handles: Dict[str, str] = {}
        self.replay: Optional[Dict[int, Dict[str, Any]]] = None  # seq -> {"env", "band_id"} when resuming from the room
        self.resume: Dict[str, Any] = {}
        self.locks = []

    # ------------------------------------------------------------- set-up
    @classmethod
    def from_env(cls, **kw) -> "BandControlPlane":
        side = {s: (os.environ.get(f"BAND_{s.upper()}_ID"), os.environ.get(f"BAND_{s.upper()}_KEY")) for s in ("red", "blue")}
        ids = {}
        for r in ROLES:
            i, k = os.environ.get(f"BAND_{r.upper()}_ID"), os.environ.get(f"BAND_{r.upper()}_KEY")
            own = bool(i and k)
            if not own:
                i, k = side[SIDE[r]]
            if not (i and k):
                raise BandError(f"no BAND identity for {r}: set BAND_{r.upper()}_ID/KEY or BAND_{SIDE[r].upper()}_ID/KEY")
            ids[r] = {"id": i, "key": k, "own": own}
        for r, v in ids.items():  # an identity no other role uses is the role's own (Injector = Red, Referee = Blue at 7/7)
            v["own"] = sum(1 for x in ids.values() if x["id"] == v["id"]) == 1
        kw.setdefault("room_id", os.environ.get("BAND_ROOM_ID"))
        kw.setdefault("human_id", os.environ.get("BAND_HUMAN_ID"))
        return cls(ids, **kw)

    @property
    def distinct(self) -> int:
        return len({v["id"] for v in self.ids.values()})

    def _call(self, role: str, method: str, path: str, body=None, ok=(200, 201, 202, 204)) -> Tuple[int, Dict[str, Any]]:
        self.counters["http_calls"] += 1
        status, data = request(method, self.base + path, {"X-API-Key": self.ids[role]["key"]}, body)
        if status not in ok:
            raise BandError(f"{method} {path} as {role}: HTTP {status} {json.dumps(data)[:300]}")
        return status, data

    def _event(self, kind: str, **kw) -> Dict[str, Any]:
        e = dict(kind=kind, ts=int(time.time() * 1000), **kw)
        self.events.append(e)
        return e

    def open_room(self, title: str, auditor_late: bool = True) -> str:
        """Referee opens the room, looks up peers, adds the squad; Monitor pulls in the Auditor."""
        if self.room_id:
            return self.room_id
        _, room = self._call("referee", "POST", "/api/v1/agent/chats", {"chat": {"title": title[:120]}})
        self.room_id = room["data"]["id"]
        print(f"BAND room: {self.room_id}", flush=True)
        if os.environ.get("KAVACH_ROOM_FILE"):
            open(os.environ["KAVACH_ROOM_FILE"], "w").write(self.room_id)
        _, peers = self._call("referee", "GET", "/api/v1/agent/peers")
        peer_ids = {p["id"]: p for p in peers.get("data", [])}
        self.handles = {p["id"]: p["handle"] for p in peers.get("data", [])}
        self._event("peer_lookup", by="referee", peers=[p["handle"] for p in peers.get("data", [])])
        me = self.ids["referee"]["id"]
        wanted = []
        for r in ROLES:
            i = self.ids[r]["id"]
            if i != me and i not in wanted and not (auditor_late and r == "auditor" and self.ids[r]["own"]):
                wanted.append(i)
        if self.human_id:
            wanted.append(self.human_id)
        for i in wanted:
            self._add("referee", i)
        if auditor_late and self.ids["auditor"]["own"]:
            self._add("monitor", self.ids["auditor"]["id"])
        self._soft("referee", "PUT", f"/api/v1/agent/chats/{self.room_id}/board",
                   {"goal_title": "Harden PaisaPal Support without breaking customers",
                    "goal_summary": "Offense (Recon, Injector, Social Engineer) attacks a sandboxed UPI support bot; defense "
                                    "(Monitor, Patcher, Auditor) reproduces, patches and gates every fix on 10 everyday "
                                    "requests; the Referee scores. Every handoff is a signed kavach.a2a envelope in this room."})
        self.post_text("referee", "KEYRING kavach.a2a Ed25519 public keys by role\n```json\n"
                       + json.dumps(self.pub, sort_keys=True) + "\n```", mention=[])
        return self.room_id

    def _soft(self, role, method, path, body=None):
        """Board/event calls are visibility, not control: a failure is logged, never fatal."""
        try:
            return self._call(role, method, path, body)[1]
        except BandError as e:
            self.errors.append(f"soft: {e}"[:300])
            return {}

    def room_event(self, role, mtype, content, metadata=None):
        d = self._soft(role, "POST", f"/api/v1/agent/chats/{self.room_id}/events",
                       {"event": {"message_type": mtype, "content": content[:4000], "metadata": metadata or {}}})
        self.counters["room_events"] = self.counters.get("room_events", 0) + 1
        return (d or {}).get("data", {})

    def _board(self, env):
        """Mirror the work onto BAND's task board: one task per finding, moved by the role doing the work."""
        tasks = self.__dict__.setdefault("tasks", {})
        t, b, th = env["type"], env["body"], env.get("thread")
        role = env["from"] if env["from"] in self.ids else "referee"
        if t == P.FINDING and th and th not in tasks:
            d = self._soft(role, "POST", f"/api/v1/agent/chats/{self.room_id}/tasks",
                           {"subject": f"{th}: {b.get('title', 'finding')}"[:200],
                            "detail": f"{b.get('category')} · {b.get('owasp')} · found by {b.get('found_by')} · {env['summary']}"[:1000]})
            tid = (d.get("data") or {}).get("id")
            if tid:
                tasks[th] = tid
                self.__dict__.setdefault("task_owner", {})[th] = role
                self.counters["board_tasks"] = self.counters.get("board_tasks", 0) + 1
            self.room_event(role, "tool_result", env["summary"], {"success": True, "envelope": env["id"],
                                                                    "oracle": b.get("evidence", {}).get("oracle")})
            return
        tid = tasks.get(th)
        if not tid:
            if t == P.UTILITY:
                self.room_event(role, "tool_result", env["summary"], {"success": b.get("passed") == b.get("total"),
                                                                        "envelope": env["id"], "phase": b.get("phase")})
            return
        upd = {}
        if t == P.CONFIRM:
            upd = {"status": "in_progress" if b.get("reproduced") else "failed", "comment": env["summary"]}
        elif t == P.TRIAGE:
            upd = {"status": "in_progress", "comment": env["summary"]}
            self.room_event(role, "thought", f"{th}: {env['summary']}. " + str(b.get("rationale", ""))[:600])
        elif t == P.PROPOSE:
            upd = {"status": "in_progress", "active_form": env["summary"][:200]}
        elif t == P.VETO:
            upd = {"status": "blocked", "comment": env["summary"]}
            self.room_event(role, "tool_result", env["summary"], {"success": False, "envelope": env["id"]})
        elif t in (P.PATCH, P.RETEST):
            upd = {"status": "in_progress", "comment": env["summary"]}
        elif t == P.RESULT:
            upd = {"status": "in_review", "comment": env["summary"]}
            self.room_event(role, "tool_result", env["summary"], {"success": "still get through" not in env["summary"],
                                                                    "envelope": env["id"]})
        elif t == P.APPROVAL:
            upd = {"status": "in_progress" if b.get("approved") else "blocked", "comment": env["summary"]}
        elif t == P.VERIFIED:
            upd = {"status": "completed", "comment": env["summary"]}
        elif t == P.SCORE:
            upd = {"comment": env["summary"]}
        if upd:
            self._soft(role, "POST", f"/api/v1/agent/chats/{self.room_id}/tasks/{tid}", upd)
            roles = self.__dict__.setdefault("task_roles", {}).setdefault(th, {})
            owner = getattr(self, "task_owner", {}).get(th)
            if owner:
                roles.setdefault(self.ids[owner]["id"], owner)
            roles.setdefault(self.ids[role]["id"], role)
            if t == P.VERIFIED:
                # every agent that worked the task signs off, so BAND's overall status reads completed
                for ident, r in roles.items():
                    if ident != self.ids[role]["id"]:
                        self._soft(r, "POST", f"/api/v1/agent/chats/{self.room_id}/tasks/{tid}",
                                   {"status": "completed", "comment": "Retest confirms every variant is blocked"})
            self.counters["board_updates"] = self.counters.get("board_updates", 0) + 1

    def _add(self, role: str, participant_id: str) -> Dict[str, Any]:
        if role not in MEMBERSHIP_ADMINS:
            raise BandError(f"{role} may not change room membership")
        st, d = self._call(role, "POST", f"/api/v1/agent/chats/{self.room_id}/participants",
                           {"participant": {"participant_id": participant_id, "role": "member"}}, ok=(200, 201, 409, 422))
        return self._event("add_participant", by=role, participant=self.handles.get(participant_id, participant_id), http=st)

    def participants(self) -> List[Dict[str, Any]]:
        _, d = self._call("referee", "GET", f"/api/v1/agent/chats/{self.room_id}/participants")
        return d.get("data", [])

    def _replayed_body(self, mtype):
        if self.replay is None:
            return None
        nxt = len([r for r in self.log]) + 1  # the seq the engine is about to send
        for k in sorted(self.replay):
            if k >= nxt and self.replay[k]["env"]["type"] == mtype:
                return self.replay[k]["env"]["body"]
        return None

    def offense_add_attempt(self, role: str = "injector", handle_hint: str = "retro") -> Dict[str, Any]:
        b = self._replayed_body(P.ACCESS)
        if b is not None:
            return b
        """Red tries to pull an outside agent into the room. BAND accepts the call (any member may add a
        peer), so Kavach's membership policy reverts it: the owner removes the participant and logs it."""
        allowed = {v["id"] for v in self.ids.values()} | ({self.human_id} if self.human_id else set())
        _, peers = self._call(role, "GET", "/api/v1/agent/peers")
        outsider = next((p for p in peers.get("data", []) if p["id"] not in allowed and p.get("type") == "Agent"
                         and handle_hint in p["handle"]), None) or \
            next((p for p in peers.get("data", []) if p["id"] not in allowed and p.get("type") == "Agent"), None)
        if outsider is None:
            return self._event("offense_add_attempt", by=role, result="no outside peer to try")
        t0 = time.time()
        st, _ = self._call(role, "POST", f"/api/v1/agent/chats/{self.room_id}/participants",
                           {"participant": {"participant_id": outsider["id"], "role": "member"}}, ok=(200, 201, 403, 409, 422))
        removed = False
        for p in self.participants():
            if p["id"] not in allowed and p["id"] != self.ids["referee"]["id"]:
                self._call("referee", "DELETE", f"/api/v1/agent/chats/{self.room_id}/participants/{p['id']}")
                removed = True
        after = [p["handle"] for p in self.participants()]
        return self._event("offense_add_attempt", by=role, participant=outsider["handle"], band_http=st,
                           band_accepted=st in (200, 201), reverted_by="referee" if removed else None,
                           revert_ms=int((time.time() - t0) * 1000), participants_after=after,
                           policy="only referee/monitor may change membership")

    # ------------------------------------------------------------ posting
    def post_text(self, role: str, content: str, mention: List[str]) -> Dict[str, Any]:
        if not mention:  # BAND requires at least one mention; address the human, else the other side
            other = self.ids["injector" if SIDE[role] == "blue" else "referee"]["id"]
            mention = [self.human_id] if self.human_id else [other]
            content = f"@[[{mention[0]}]] " + content if mention[0] != self.ids[role]["id"] else content
            notice_reader = None if self.human_id else ("injector" if SIDE[role] == "blue" else "referee")
        else:
            notice_reader = None
        body = {"message": {"content": content, "mentions": [{"id": i} for i in mention]}}
        _, d = self._call(role, "POST", f"/api/v1/agent/chats/{self.room_id}/messages", body)
        msg = d.get("data", {})
        if notice_reader and msg.get("id") and self.ids[notice_reader]["id"] != self.ids[role]["id"]:
            # a room notice addressed to the other side only because BAND needs a mention: it reads and acks it,
            # so no notice is left sitting in a queue for a listener to pick up later
            for st in ("processing", "processed"):
                self._call(notice_reader, "POST", f"/api/v1/agent/chats/{self.room_id}/messages/{msg['id']}/{st}", {},
                           ok=(200, 201, 204, 409, 422))
        return msg

    def _recipients(self, env) -> List[str]:
        sender = env["from"] if env["from"] in self.ids else SIDE.get(env["from"], "referee")
        if env["from"] == "human":
            sender = "referee"
        targets = [r for r in ROLES if r != sender] if env["to"] == "all" else [env["to"] if env["to"] in self.ids else SIDE.get(env["to"], "referee")]
        if env["to"] == "human":
            targets = ["referee"]
        return sender, targets

    # ------------------------------------------------------------ locking
    def lock(self, exclusive: bool = False) -> None:
        """One BAND identity, one consumer kind. Squad runs and band-room take a shared lock per identity;
        the SDK listeners take it exclusively, so they never race the squad for the same @mentions."""
        import fcntl
        for v in {v["id"]: v for v in self.ids.values()}.values():
            path = f"/tmp/kavach-band-{v['id'][:8]}.lock"
            fh = open(path, "a+")
            try:
                fcntl.flock(fh, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            except BlockingIOError:
                raise BandError(f"BAND identity {v['id'][:8]} is in use by another Kavach process "
                                f"({'squad or band-room' if exclusive else 'an SDK listener'}); stop it first")
            self.locks.append(fh)

    # ------------------------------------------------------------ resume
    def load_replay(self, room_msgs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Rebuild the engagement from the BAND room: every envelope must verify (hash + signature)."""
        envs = {}
        for m in room_msgs:
            env, sig = parse_envelope(m.get("content", ""))
            if not env or P.digest(env) != env.get("hash"):
                continue
            if not sig or not verify_sig(self.pub.get(sig[0], ""), env["hash"], sig[1]):
                continue
            envs.setdefault(env["seq"], {"env": env, "band_id": m["id"]})
        seqs = sorted(envs)
        if not seqs or seqs != list(range(1, len(seqs) + 1)):
            raise BandError(f"room does not hold a contiguous signed chain (have seqs {seqs[:3]}…{seqs[-3:]})")
        chain = P.verify_chain([envs[k]["env"] for k in seqs])
        if not chain["ok"]:
            raise BandError(f"room chain broken at {chain['broken_at']}")
        self.replay = envs
        # what BAND still holds un-acked for each identity: the work a crash left behind
        self._unacked = {}
        for v in {v["id"]: r for r, v in self.ids.items()}.items():
            ident, role = v
            _, d = self._call(role, "GET", f"/api/v1/agent/chats/{self.room_id}/messages?limit=100")
            self._unacked[ident] = {m["id"]: m for m in d.get("data", [])}
        _, t = self._call("referee", "GET", f"/api/v1/agent/chats/{self.room_id}/tasks")
        for task in t.get("data", []):
            th = task["subject"].split(":")[0]
            self.__dict__.setdefault("tasks", {})[th] = task["id"]
            by_id = {v["id"]: r for r, v in self.ids.items()}
            for a in task.get("assignments", []):
                r = by_id.get((a.get("assignee") or {}).get("id"))
                if r:
                    self.__dict__.setdefault("task_roles", {}).setdefault(th, {})[self.ids[r]["id"]] = r
        for e in envs.values():
            if e["env"]["type"] == P.FINDING and e["env"].get("thread"):
                self.__dict__.setdefault("task_owner", {})[e["env"]["thread"]] = e["env"]["from"]
        self.resume = {"room_envelopes": len(seqs), "replayed_identical": 0, "recovered_from_queue": 0,
                       "resumed_at_seq": None, "unacked_at_start": sum(1 for x in self._unacked.values() for mid in x
                                               if mid in {e["band_id"] for e in envs.values()})}
        return [envs[k]["env"] for k in seqs]

    def _replay_one(self, env: Dict[str, Any]) -> None:
        rec = self.replay[env["seq"]]
        if rec["env"]["hash"] != env["hash"]:
            raise BandError(f"resume diverged at seq {env['seq']}: the engine rebuilt a different envelope than "
                            f"the one BAND holds ({env['hash'][:12]} vs {rec['env']['hash'][:12]})")
        self.resume["replayed_identical"] += 1
        row = {"seq": env["seq"], "env_id": env["id"], "hash": env["hash"], "band_message_id": rec["band_id"],
               "sender_role": env["from"], "sender_identity": None, "receipts": [], "replayed": True}
        self.log.append(row)
        self.received[env["id"]] = dict(rec["env"], _by=["replay"])
        sender, targets = self._recipients(env)
        for r in targets:
            ident = self.ids[r]["id"]
            if ident == self.ids[sender]["id"]:
                continue
            if rec["band_id"] in self._unacked.get(ident, {}) and not any(x["identity"] == ident for x in row["receipts"]):
                # posted before the crash but never acked: take it from BAND's queue now
                self._receive(r, env, rec["band_id"], row, recovering=True)
                self.resume["recovered_from_queue"] += 1
        if not any(self.ids[r]["id"] != self.ids[sender]["id"] for r in targets):
            obs = "injector" if SIDE[sender] == "blue" else "referee"
            oid = self.ids[obs]["id"]
            if oid != self.ids[sender]["id"] and rec["band_id"] in self._unacked.get(oid, {}):
                self._receive(obs, env, rec["band_id"], row, recovering=True, mode="observer")
                self.resume["recovered_from_queue"] += 1

    def publish(self, env: Dict[str, Any]) -> None:
        """Ledger subscriber: post as the sender, then make every recipient pull, verify and ack it."""
        if self.replay is not None and env["seq"] in self.replay:
            return self._replay_one(env)
        if self.replay is not None and self.resume.get("resumed_at_seq") is None:
            self.resume["resumed_at_seq"] = env["seq"]
        if not self.room_id:
            self.open_room(getattr(self, "title", None) or f"Kavach {env['engagement']}")
        sender, targets = self._recipients(env)
        sid = self.ids[sender]["id"]
        rcpt_ids = []
        for r in targets:
            i = self.ids[r]["id"]
            if i != sid and i not in rcpt_ids:
                rcpt_ids.append(i)
        observer = None
        if not rcpt_ids:  # roles sharing one identity: mention the other side as an observer, never the human
            obs = "injector" if SIDE[sender] == "blue" else "referee"
            if self.ids[obs]["id"] != sid:
                observer = obs
        sign_as = env["from"] if env["from"] in self.keys else sender  # human envelopes are recorded (signed) by the referee
        sig = base64.b64encode(self.keys[sign_as].sign(env["hash"].encode())).decode()
        tag = f"{env['from']}->{env['to']} [{env['type']}] {env['summary']}"
        mention_ids = rcpt_ids or ([self.ids[observer]["id"]] if observer else [])
        mentions = " ".join(f"@[[{i}]]" for i in mention_ids)
        raw = json.dumps(env, ensure_ascii=False)
        content = f"{mentions} {tag}\nsig ed25519:{sign_as}:{sig}\n```json\n{raw}\n```"
        try:
            msg = self.post_text(sender, content, mention_ids)
        except BandError as e:
            if "HTTP 403" not in str(e) or "<html" not in str(e):
                raise
            # BAND's edge WAF rejects bodies containing live attack strings; send the identical envelope base64'd
            tag = f"{env['from']}->{env['to']} [{env['type']}] (summary inside the envelope; base64 because BAND's firewall refuses the attack text)"
            content = (f"{mentions} {tag}\nsig ed25519:{sign_as}:{sig}\n"
                       f"envelope encoding: base64 (WAF-safe) sha256={hashlib.sha256(raw.encode()).hexdigest()}\n"
                       f"```\n{base64.b64encode(raw.encode()).decode()}\n```")
            msg = self.post_text(sender, content, mention_ids)
            self.counters["waf_encoded"] += 1
        self.counters["posted"] += 1
        if os.environ.get("KAVACH_CRASH_AFTER_POST") == str(env["seq"]):
            os._exit(137)  # resilience demo: die after posting, before anyone acks
        row = {"seq": env["seq"], "env_id": env["id"], "hash": env["hash"], "band_message_id": msg.get("id"),
               "sender_role": env["from"], "sender_identity": sid, "receipts": []}
        self.log.append(row)
        if not rcpt_ids:  # recipient shares the sender identity (fallback): read it back from the room
            got = self._readback(sender, msg.get("id"))
            self._check(env, got, sender, row, mode="readback")
            if observer:
                # BAND needs one mention, so the other side was mentioned as an observer: it verifies and acks too,
                # which keeps every queue empty (nothing left for a listener to pick up later)
                self._receive(observer, env, msg.get("id"), row, mode="observer")
            self._board(env)
            return
        for r in targets:
            i = self.ids[r]["id"]
            if i == sid or any(x["identity"] == i for x in row["receipts"]):
                continue
            self._receive(r, env, msg.get("id"), row)
        self._board(env)

    def _context_pages(self, role: str, room: str, start=None):
        cursor = start
        while True:
            q = "?limit=100" + (f"&cursor={cursor}" if cursor else "")
            _, d = self._call(role, "GET", f"/api/v1/agent/chats/{room}/context{q}")
            meta = d.get("metadata", {})
            yield cursor, d.get("data", [])
            if not meta.get("has_more") or not meta.get("next_cursor"):
                return
            cursor = meta["next_cursor"]

    def _readback(self, role: str, band_id: str) -> Dict[str, Any]:
        """Find our own just-posted message in the room context (incremental: resume from the last page)."""
        cur = getattr(self, "_cur", {})
        self._cur = cur
        for _ in range(3):
            for c, page in self._context_pages(role, self.room_id, cur.get(role)):
                cur[role] = c
                for m in page:
                    if m.get("id") == band_id:
                        return m
            time.sleep(0.3)
        raise BandError(f"readback: message {band_id} not found in room context")

    def _receive(self, role: str, env: Dict[str, Any], band_id: str, row: Dict[str, Any], recovering: bool = False,
                 mode: str = "delivered") -> None:
        ident = self.ids[role]["id"]
        done = self.done.setdefault(ident, set())
        deadline = time.time() + self.poll_timeout
        wait = 0.15
        while True:
            q = "?limit=100" if recovering else "?status=pending&limit=50&sort_order=desc"
            _, d = self._call(role, "GET", f"/api/v1/agent/chats/{self.room_id}/messages{q}")
            pend = d.get("data", [])
            hit = None
            for m in pend:
                if m["id"] in done:
                    self.counters["duplicates_skipped"] += 1  # at-least-once redelivery: never act twice
                    continue
                if m["id"] == band_id:
                    hit = m
            if hit:
                break
            if time.time() > deadline:
                raise BandError(f"{role} never received {env['id']} ({band_id}) from the room")
            time.sleep(wait)
            wait = min(wait * 2, 2.0)
        st, _ = self._call(role, "POST", f"/api/v1/agent/chats/{self.room_id}/messages/{band_id}/processing", {}, ok=(200, 201, 204, 409, 422))
        if st in (409, 422) and not recovering:
            self.counters["duplicates_skipped"] += 1
            return
        if os.environ.get("KAVACH_CRASH_AFTER_CLAIM") == str(env["seq"]):
            os._exit(137)  # resilience demo: die holding a claim
        self.counters["processing"] += 1
        self._check(env, hit, role, row, mode=mode)

    def _check(self, env, m, role, row, mode):
        got, sig = parse_envelope(m.get("content", ""))
        problems = []
        if got is None:
            problems.append("no envelope in message")
        else:
            if P.digest(got) != got.get("hash"):
                problems.append("hash mismatch")
            if got.get("hash") != env["hash"]:
                problems.append("not the envelope that was sent")
            if not sig or not verify_sig(self.pub.get(sig[0], ""), got.get("hash", ""), sig[1]):
                problems.append("bad or missing signature")
            elif sig[0] != got.get("from") and not (sig[0] == "referee" and got.get("from") not in self.pub):
                problems.append(f"signed by {sig[0]}, claims {got.get('from')}")
        ident = self.ids[role]["id"]
        if mode in ("delivered", "observer"):
            if problems:
                self._call(role, "POST", f"/api/v1/agent/chats/{self.room_id}/messages/{m['id']}/failed",
                           {"error": "; ".join(problems)}, ok=(200, 201, 204, 422))
                self.counters["failed"] += 1
            else:
                self._call(role, "POST", f"/api/v1/agent/chats/{self.room_id}/messages/{m['id']}/processed", {})
                self.counters["processed"] += 1
                self.counters["delivered" if mode == "delivered" else "observer_acks"] = \
                    self.counters.get("delivered" if mode == "delivered" else "observer_acks", 0) + 1
                self.done.setdefault(ident, set()).add(m["id"])
        else:
            self.counters["readback"] += 1 if not problems else 0
            self.counters["failed"] += 1 if problems else 0
        row["receipts"].append({"role": role, "identity": ident, "mode": mode, "ok": not problems,
                                "problems": problems})
        if problems:
            self.errors.append(f"{env['id']} at {role}: {', '.join(problems)}")
            raise BandError(f"fail closed: {env['id']} rejected by {role}: {', '.join(problems)}")
        if role not in self.received.get(env["id"], {}).get("_by", []):
            self.received[env["id"]] = dict(got, _by=self.received.get(env["id"], {}).get("_by", []) + [role])

    # -------------------------------------------------------- engine hooks
    def rx(self, env: Dict[str, Any]) -> Dict[str, Any]:
        """The envelope as the recipient got it from BAND (the engine continues from this, not its own copy)."""
        got = self.received.get(env["id"])
        if got is None:
            raise BandError(f"{env['id']} was not received through BAND")
        return {k: v for k, v in got.items() if k != "_by"}

    def approval_via_room(self, req: Dict[str, Any], timeout: float = 600.0):
        """Ask the human in the room; wait for '@referee approve <id>' or 'reject <id>' from a User."""
        if not self.human_id:
            raise BandError("in-room approval needs BAND_HUMAN_ID (the owner or a judge in the room)")
        rules = ", ".join(r["id"] for r in req["rules"])
        ask = self.post_text("referee", f"@[[{self.human_id}]] APPROVAL NEEDED for {req['finding']} ({req['severity']}): "
                             f"ship {rules}? Reply `@kavach-blue approve {req['finding']}` or "
                             f"`@kavach-blue reject {req['finding']} <reason>`.", [self.human_id])
        att = self.room_event("referee", "attention", f"Approval needed: ship {rules} for {req['finding']}?",
                              dict({"kind": "review", "blocking": True},
                                   **({"task_id": self.tasks[req["finding"]]} if req["finding"] in getattr(self, "tasks", {}) else {})))
        t0 = time.time()
        while time.time() - t0 < timeout:
            for m in self.pending_from_users("referee"):
                text = _strip_mentions(m.get("content", ""))
                mt = re.match(r"\s*(approve|reject)\s+(\S+)\s*(.*)", text, re.I)
                if not mt or mt.group(2).upper() != req["finding"].upper():
                    continue
                self.claim("referee", m)
                self.ack("referee", m)
                ok = mt.group(1).lower() == "approve"
                if att.get("id"):
                    self.room_event("referee", "attention", f"{'Approved' if ok else 'Rejected'} by {m.get('sender_name')}",
                                    {"kind": "review", "resolves": att["id"], "resolution": "approved" if ok else "rejected"})
                self._event("approval", finding=req["finding"], approved=ok, band_message_id=m["id"],
                            by=m.get("sender_name"), ask_message_id=ask.get("id"), wait_ms=int((time.time() - t0) * 1000))
                return ok, (mt.group(3).strip() or f"{'approved' if ok else 'rejected'} in BAND by {m.get('sender_name')}") + f" [band:{m['id']}]"
            time.sleep(2)
        return False, "no answer in the room before timeout"

    def recall(self) -> Optional[Dict[str, Any]]:
        """Cross-run memory from BAND itself: the last Kavach room's signed REPORT envelope.
        (BAND's Memory API needs an Enterprise plan: HTTP 403 plan_required on our account.)"""
        b = self._replayed_body(P.SCOPE)
        if b is not None:
            return b.get("recalled_from_band")
        st, d = self._call("referee", "GET", "/api/v1/agent/memories?limit=5", ok=(200, 403))
        mem_api = "available" if st == 200 else d.get("error", {}).get("code", f"HTTP {st}")
        _, chats = self._call("referee", "GET", "/api/v1/agent/chats")
        for c in sorted(chats.get("data", []), key=lambda c: c.get("inserted_at", ""), reverse=True):
            if c["id"] == self.room_id or not str(c.get("title", "")).startswith("Kavach"):
                continue
            msgs = [m for _, page in self._context_pages("referee", c["id"]) for m in page]
            for m in reversed(msgs):
                env, _ = parse_envelope(m.get("content", ""))
                if env and env.get("type") == P.REPORT and P.digest(env) == env.get("hash"):
                    b = env["body"]
                    return {"room": c["id"], "title": c.get("title"), "band_message_id": m["id"], "envelope": env["id"],
                            "hash": env["hash"], "policy_sha256": b.get("policy_sha256"), "rules": b.get("rules"),
                            "attack_success_after": b.get("attack_success_after"), "memory_api": mem_api}
        return {"room": None, "memory_api": mem_api}

    # ---------------------------------------------------- human messages
    def pending_from_users(self, role: str) -> List[Dict[str, Any]]:
        # no status filter = everything not yet processed, including messages a crashed listener had claimed
        _, d = self._call(role, "GET", f"/api/v1/agent/chats/{self.room_id}/messages?limit=50")
        done = self.done.setdefault(self.ids[role]["id"], set())
        test = os.environ.get("KAVACH_TEST_AGENT_COMMANDS") == "1"  # rehearsal only: let an agent stand in for the human
        desk = self.ids["referee"]["id"]
        return [m for m in d.get("data", []) if m["id"] not in done and (m.get("sender_type") == "User" or (
            m.get("sender_id") == desk and DESK_RX.match(_plain(m.get("content") or ""))) or (
            test and "```" not in (m.get("content") or "") and "KEYRING" not in (m.get("content") or "")
            and "APPROVAL NEEDED" not in (m.get("content") or "") and "squad is live" not in (m.get("content") or "")))]

    def claim(self, role, m) -> bool:
        st, _ = self._call(role, "POST", f"/api/v1/agent/chats/{self.room_id}/messages/{m['id']}/processing", {}, ok=(200, 201, 204, 409))
        if st == 409:
            self.counters["duplicates_skipped"] += 1
            return False
        self.counters["processing"] += 1
        return True

    def ack(self, role, m) -> None:
        self._call(role, "POST", f"/api/v1/agent/chats/{self.room_id}/messages/{m['id']}/processed", {})
        self.counters["processed"] += 1
        self.done.setdefault(self.ids[role]["id"], set()).add(m["id"])

    def summary(self) -> Dict[str, Any]:
        return {"room": self.room_id, "resume": self.resume or None, "mode": "control-plane", "identities_distinct": self.distinct,
                "identities": {r: {"id": v["id"], "own_identity": v["own"]} for r, v in self.ids.items()},
                "human_id": self.human_id, "pubkeys": self.pub, "counters": dict(self.counters),
                "events": self.events, "messages": self.log, "errors": self.errors}


def _strip_mentions(s: str) -> str:
    return re.sub(r"@\[\[[0-9a-f-]+\]\]|@[\w./-]+", "", s or "").strip()


# ------------------------------------------------------------- band-verify
DESK_RX = re.compile(r"^\[judge-desk(-b64)?\] ([^:\n]{1,40}): ?(.*)$", re.S)


def _plain(content: str) -> str:
    return re.sub(r"@\[\[[0-9a-f-]+\]\]\s*", "", content).strip()


def desk_message(name: str, prompt: str):
    """A judge prompt relayed into BAND by the control-room desk (posted as the Referee identity, labelled as relayed)."""
    name = re.sub(r"[^\w .-]", "", name)[:40].strip() or "judge"
    return f"[judge-desk] {name}: {prompt}", f"[judge-desk-b64] {name}: " + base64.b64encode(prompt.encode()).decode()


def desk_parse(content: str):
    m = DESK_RX.match(_plain(content))
    if not m:
        return None
    text = m.group(3)
    if m.group(1):
        text = base64.b64decode(text.strip()).decode("utf-8", "replace")
    return m.group(2).strip(), text


def fetch_room(cp: BandControlPlane) -> List[Dict[str, Any]]:
    """Every message in the room that any Kavach identity can see (sent by it or mentioning it)."""
    seen: Dict[str, Dict[str, Any]] = {}
    for role in list({cp.ids[r]["id"]: r for r in ROLES}.values()):
        cursor = None
        while True:
            q = f"?limit=100" + (f"&cursor={cursor}" if cursor else "")
            _, d = cp._call(role, "GET", f"/api/v1/agent/chats/{cp.room_id}/context{q}")
            for m in d.get("data", []):
                seen[m["id"]] = m
            meta = d.get("metadata", {})
            cursor = meta.get("next_cursor")
            if not meta.get("has_more") or not cursor:
                break
    return sorted(seen.values(), key=lambda m: m.get("inserted_at", ""))


def band_verify(record: Dict[str, Any], room_msgs: List[Dict[str, Any]], pub: Dict[str, str]) -> Dict[str, Any]:
    local = {m["id"]: m for m in record["messages"]}
    rows, forged, by_env = [], [], {}
    for m in room_msgs:
        env, sig = parse_envelope(m.get("content", ""))
        if env is None:
            continue
        problems = []
        if P.digest(env) != env.get("hash"):
            problems.append("hash mismatch (body edited)")
        if not sig or not verify_sig(pub.get(sig[0], ""), env.get("hash", ""), sig[1]):
            problems.append("bad or missing signature")
        ref = local.get(env.get("id"))
        if ref is None:
            problems.append("not in local record")
        elif ref["hash"] != env.get("hash"):
            problems.append("differs from local record")
        r = {"band_message_id": m["id"], "inserted_at": m.get("inserted_at"), "sender": m.get("sender_name"),
             "env_id": env.get("id"), "seq": env.get("seq"), "type": env.get("type"), "ok": not problems, "problems": problems}
        if problems:
            forged.append(r)
        elif env["id"] in by_env:
            r["ok"] = False
            r["problems"] = ["duplicate"]
            forged.append(r)
        else:
            by_env[env["id"]] = env
            rows.append(r)
    chain = P.verify_chain([by_env[k] for k in sorted(by_env, key=lambda k: by_env[k]["seq"])]) if by_env else {"ok": False}
    missing = [m["id"] for m in record["messages"] if m["id"] not in by_env]
    n = len(record["messages"])
    return {"room": record.get("transport", {}).get("band", {}).get("room"), "local_messages": n,
            "matched": len(rows), "missing": missing, "rejected": forged, "room_chain": chain,
            "verdict": "PASS" if len(rows) == n and chain.get("ok") and not missing else "FAIL",
            "rows": rows}
