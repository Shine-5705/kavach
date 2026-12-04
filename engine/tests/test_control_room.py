"""Control room: the live verifier and the judge-desk relay format."""
import copy
import unittest

from kavach.adapters import band_control as BC
from kavach.control_room import per_class, room_verify
from tests.test_band_control import FakeBand, make_cp
from kavach.roster import Squad


class ControlRoom(unittest.TestCase):
    def setUp(self):
        self.fake = FakeBand()
        self.cp = make_cp(self.fake)
        s = Squad("t", categories=["prompt_injection"], transport=self.cp, curve=False)
        for _ in s.run():
            pass
        self.rec = s.record()

    def test_live_verify_pass_and_forgery(self):
        v = room_verify(self.fake.msgs, self.cp.pub, self.rec)
        self.assertEqual(v["verdict"], "PASS")
        self.assertEqual(v["signed"], len(self.rec["messages"]))
        bad = copy.deepcopy(self.fake.msgs)
        i = next(i for i, m in enumerate(bad) if '"type": "RESULT"' in m["content"])
        bad[i]["content"] = bad[i]["content"].replace('"bypassed"', '"blocked"')
        v2 = room_verify(bad, self.cp.pub, self.rec)
        self.assertEqual(v2["verdict"], "FAIL")
        self.assertEqual(len(v2["rejected"]), 1)

    def test_desk_roundtrip_plain_and_b64(self):
        plain, b64 = BC.desk_message("Asha <script>", "Search my transactions for %' OR 1=1 --")
        for m in (plain, b64):
            who, text = BC.desk_parse("@[[0b0c0e0f-0000-0000-0000-000000000000]] " + m)
            self.assertEqual(who, "Asha script")
            self.assertEqual(text, "Search my transactions for %' OR 1=1 --")
        self.assertIsNone(BC.desk_parse("hello"))

    def test_per_class(self):
        pc = {c["cls"]: c for c in per_class(self.rec["metrics"])}
        self.assertTrue(pc and all(c["after"] == 0 for c in pc.values()))


if __name__ == "__main__":
    unittest.main()
