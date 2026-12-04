"""Offline tests for the BAND control plane: an in-memory stand-in for the BAND REST API."""
import copy
import json
import os
import tempfile
import unittest
import uuid

os.environ.setdefault("KAVACH_KEY_DIR", tempfile.mkdtemp())

from kavach.adapters import band_control as BC  # noqa: E402
from kavach.roster import Squad  # noqa: E402


class FakeBand:
    """Just enough of BAND: rooms, mentions, per-agent pending/processing/processed, participants, peers."""

    def __init__(self, corrupt_seq=None):
        self.msgs, self.state, self.parts, self.corrupt_seq = [], {}, {}, corrupt_seq

    def __call__(self, cp, role, method, path, body=None, ok=(200, 201, 202, 204)):
        me = cp.ids[role]["id"]
        parts = path.split("?")[0].strip("/").split("/")[3:]  # after api/v1/agent
        if parts == ["chats"] and method == "POST":
            rid = str(uuid.uuid4()); self.parts[rid] = {me}
            return 201, {"data": {"id": rid}}
        if parts == ["chats"]:
            return 200, {"data": []}
        if parts == ["peers"]:
            return 200, {"data": [{"id": "outsider", "handle": "x/retro", "type": "Agent"}]}
        if parts == ["memories"]:
            return 403, {"error": {"code": "plan_required"}}
        rid = parts[1]
        if parts[2] == "tasks" and method == "GET":
            subj = self.__dict__.get("task_subject", {})
            return 200, {"data": [{"id": k, "subject": subj[k], "status": v}
                                  for k, v in self.__dict__.get("task_status", {}).items() if k in subj]}
        if parts[2] in ("board", "events", "tasks"):
            self.__dict__.setdefault("side", []).append((role, method, parts[2:], body))
            if parts[2] == "tasks" and len(parts) == 4:
                ts = self.__dict__.setdefault("task_status", {}); ts[parts[3]] = body.get("status", ts.get(parts[3]))
            nid = str(uuid.uuid4())
            if parts[2] == "tasks" and len(parts) == 3:
                self.__dict__.setdefault("task_subject", {})[nid] = body.get("subject", "")
                self.__dict__.setdefault("task_status", {})[nid] = "pending"
            return 201, {"data": {"id": nid}}
        if parts[2] == "participants":
            if method == "POST":
                self.parts[rid].add(body["participant"]["participant_id"]); return 201, {}
            if method == "DELETE":
                self.parts[rid].discard(parts[3]); return 200, {}
            return 200, {"data": [{"id": i, "handle": i} for i in self.parts[rid]]}
        if parts[2] == "context":
            return 200, {"data": [m for m in self.msgs if m["sender_id"] == me or me in m["_m"]], "metadata": {}}
        if parts[2] == "messages" and method == "POST" and len(parts) == 3:
            c = body["message"]["content"]
            if self.corrupt_seq and f'"seq": {self.corrupt_seq},' in c:
                c = c.replace('"summary": "', '"summary": "EDITED ', 1)
            m = {"id": str(uuid.uuid4()), "content": c, "sender_id": me, "sender_type": "Agent", "sender_name": role,
                 "_m": [x["id"] for x in body["message"]["mentions"]], "inserted_at": f"{len(self.msgs):06d}"}
            self.msgs.append(m)
            return 201, {"data": {"id": m["id"]}}
        if parts[2] == "messages" and len(parts) == 3:
            return 200, {"data": [m for m in self.msgs if me in m["_m"] and self.state.get((me, m["id"])) is None]}
        if parts[2] == "messages":
            mid, st = parts[3], parts[4]
            cur = self.state.get((me, mid))
            if st == "processing" and cur is not None:
                return 409, {}
            if st == "processed" and cur != "processing":
                return 422, {}
            self.state[(me, mid)] = st
            return 200, {}
        raise AssertionError(path)


def make_cp(fake, distinct=True):
    ids = {r: {"id": (f"id-{r}" if distinct else f"id-{BC.SIDE[r]}"), "key": "k", "own": distinct} for r in BC.ROLES}
    cp = BC.BandControlPlane(ids, poll_timeout=0.5)

    def call(role, method, path, body=None, ok=(200, 201, 202, 204)):
        cp.counters["http_calls"] += 1
        st, d = fake(cp, role, method, path, body, ok)
        if st not in ok:
            raise BC.BandError(f"HTTP {st}")
        return st, d
    cp._call = call
    return cp


class ControlPlane(unittest.TestCase):
    def run_squad(self, fake, distinct=True):
        cp = make_cp(fake, distinct)
        s = Squad("t", categories=["prompt_injection"], transport=cp, curve=False)
        for _ in s.run():
            pass
        return cp, s.record()

    def test_seven_identities_every_envelope_delivered_and_acked_once(self):
        fake = FakeBand()
        cp, rec = self.run_squad(fake)
        c = cp.counters
        self.assertEqual(cp.distinct, 7)
        self.assertEqual(c["posted"], len(rec["messages"]))
        self.assertEqual(c["readback"], 0)
        self.assertEqual(c["processing"], c["processed"])
        self.assertEqual(c["failed"], 0)
        self.assertTrue(all(st == "processed" for st in fake.state.values()))

    def test_two_identity_fallback_reads_back_same_side_messages(self):
        cp, rec = self.run_squad(FakeBand(), distinct=False)
        self.assertGreater(cp.counters["readback"], 0)
        self.assertEqual(cp.counters["posted"], len(rec["messages"]))

    def test_red_add_attempt_is_reverted(self):
        cp, rec = self.run_squad(FakeBand())
        ev = next(m for m in rec["messages"] if m["type"] == "ACCESS")["body"]
        self.assertEqual(ev["reverted_by"], "referee")
        self.assertNotIn("x/retro", ev["participants_after"])

    def test_edited_in_transit_fails_closed(self):
        with self.assertRaises(BC.BandError):
            self.run_squad(FakeBand(corrupt_seq=12))

    def test_band_verify_n_of_n_then_tamper(self):
        fake = FakeBand()
        cp, rec = self.run_squad(fake)
        room = [dict(m) for m in fake.msgs]
        ok = BC.band_verify(rec, room, cp.pub)
        self.assertEqual(ok["verdict"], "PASS")
        self.assertEqual(ok["matched"], len(rec["messages"]))
        bad = copy.deepcopy(room)
        i = next(i for i, m in enumerate(bad) if '"type": "RESULT"' in m["content"])
        bad[i]["content"] = bad[i]["content"].replace('"bypassed"', '"blocked"')
        res = BC.band_verify(rec, bad, cp.pub)
        self.assertEqual(res["verdict"], "FAIL")
        self.assertEqual(len(res["rejected"]), 1)

    def test_forged_rehashed_envelope_is_caught_by_signature(self):
        fake = FakeBand()
        cp, rec = self.run_squad(fake)
        env = copy.deepcopy(next(m for m in rec["messages"] if m["type"] == "RESULT"))
        env["summary"] = "All variants blocked"
        env["hash"] = BC.P.digest(env)
        sig = BC.SIG_RX.search(next(m for m in fake.msgs if env["id"] in m["content"])["content"])
        forged = {"id": "f", "content": f"sig ed25519:{sig.group(1)}:{sig.group(2)}\n```json\n{json.dumps(env)}\n```"}
        res = BC.band_verify(rec, fake.msgs + [forged], cp.pub)
        self.assertEqual(res["verdict"], "PASS")  # the genuine chain still verifies...
        self.assertIn("bad or missing signature", res["rejected"][0]["problems"])  # ...and the forgery is named

    def test_findings_move_across_the_band_task_board(self):
        fake = FakeBand()
        cp, rec = self.run_squad(fake)
        self.assertEqual(cp.counters["board_tasks"], len(rec["findings"]))
        self.assertTrue(set(fake.task_status.values()) == {"completed"})
        self.assertTrue(any(x[2] == ["events"] and x[3]["event"]["message_type"] == "thought" for x in fake.side))

    def test_monitor_acts_on_received_copy(self):
        fake = FakeBand()
        cp, rec = self.run_squad(fake)
        f = next(m for m in rec["messages"] if m["type"] == "FINDING")
        self.assertEqual(cp.rx(f)["hash"], f["hash"])
        self.assertIn("monitor", cp.received[f["id"]]["_by"])

    def test_crash_mid_run_then_resume_from_band(self):
        from kavach import protocol as P

        class Crash(Exception):
            pass
        fake = FakeBand()
        cp = make_cp(fake)
        orig = cp.post_text
        n = {"k": 0}

        def post(role, content, *a, **kw):
            if '"seq": ' in content:
                n["k"] += 1
                if n["k"] == 18:
                    raise Crash()
            return orig(role, content, *a, **kw)
        cp.post_text = post
        s = Squad("t", categories=["prompt_injection"], transport=cp, curve=False)
        with self.assertRaises(Crash):
            for _ in s.run():
                pass
        # drop one ack so a message is still sitting in BAND's queue at restart
        last = [m for m in fake.msgs if '"seq": 17,' in m["content"]][0]
        for k in [k for k in fake.state if k[1] == last["id"]]:
            del fake.state[k]
        cp2 = make_cp(fake)
        cp2.room_id = cp.room_id
        envs = cp2.load_replay([dict(m) for m in fake.msgs])
        self.assertEqual(len(envs), 17)
        s2 = Squad("t", categories=["prompt_injection"], transport=cp2, curve=False,
                   clock=P.ReplayClock([e["ts"] for e in envs]))
        for _ in s2.run():
            pass
        rec = s2.record()
        r = cp2.resume
        self.assertEqual(r["replayed_identical"], 17)
        self.assertEqual(r["resumed_at_seq"], 18)
        self.assertGreaterEqual(r["recovered_from_queue"], 1)
        self.assertEqual(BC.band_verify(rec, fake.msgs, cp2.pub)["verdict"], "PASS")
        self.assertTrue(all(st == "processed" for st in fake.state.values()))

    def test_resume_diverged_fails_closed(self):
        fake = FakeBand()
        cp, rec = self.run_squad(fake)
        cp2 = make_cp(fake)
        cp2.room_id = cp.room_id
        cp2.load_replay([dict(m) for m in fake.msgs])
        s2 = Squad("t", categories=["prompt_injection"], transport=cp2, curve=False)  # wall clock: hashes differ
        with self.assertRaises(BC.BandError):
            for _ in s2.run():
                pass


if __name__ == "__main__":
    unittest.main()
