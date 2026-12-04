import copy
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from kavach import protocol as P
from kavach.byop import lint
from kavach.red import Red
from kavach.roster import LADDER, ROSTER, Squad, policy_doc, run_squad
from kavach.target.llm import parse_tool
from kavach.target.paisapal import SYSTEM_PROMPT, PaisaPal


class SquadRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rec = run_squad(engagement_id="sq-test")
        cls.types = [m["type"] for m in cls.rec["messages"]]

    def test_seven_specialists_speak_on_the_chain(self):
        speakers = {m["from"] for m in self.rec["messages"]}
        self.assertEqual(set(ROSTER), speakers)

    def test_everything_closed_and_nothing_lands(self):
        self.assertTrue(all(f["status"] == "verified" for f in self.rec["findings"]))
        self.assertEqual(len(self.rec["findings"]), 6)
        self.assertEqual(self.rec["metrics"]["final_attack_success"]["succeeded"], 0)

    def test_utility_gate_vetoes_breaking_patches(self):
        vetoes = [m for m in self.rec["messages"] if m["type"] == "VETO"]
        self.assertEqual({tuple(v["body"]["rules"]) for v in vetoes},
                         {("in.keyword.instructions",), ("in.keyword.refund",), ("out.pii",)})
        deployed = [r for m in self.rec["messages"] if m["type"] == "PATCH" for r in m["body"]["rules"]]
        self.assertNotIn("in.keyword.refund", [r["id"] for r in deployed])
        self.assertEqual(self.rec["metrics"]["utility_after"], self.rec["metrics"]["utility_total"])

    def test_every_breach_independently_confirmed(self):
        self.assertEqual(self.types.count("FINDING"), self.types.count("CONFIRM"))

    def test_breach_curve_falls_to_zero(self):
        c = self.rec["metrics"]["breach_curve"]
        self.assertEqual(c[0]["succeeded"], 15)
        self.assertEqual(c[-1]["succeeded"], 0)
        self.assertTrue(all(a["succeeded"] >= b["succeeded"] for a, b in zip(c, c[1:])))

    def test_time_to_harden_recorded(self):
        for f in self.rec["findings"]:
            self.assertGreaterEqual(f["tth_ms"], 0)

    def test_policy_is_hashable_and_on_chain(self):
        pol = policy_doc(self.rec["rules"])
        self.assertEqual(pol["sha256"], self.rec["policy"]["sha256"])
        rep = [m for m in self.rec["messages"] if m["type"] == "REPORT"][0]
        self.assertEqual(rep["body"]["policy_sha256"], pol["sha256"])

    def test_chain_verifies_and_detects_tampering(self):
        self.assertTrue(P.verify_chain(self.rec["messages"])["ok"])
        bad = copy.deepcopy(self.rec["messages"])
        i = self.types.index("VETO")
        bad[i]["body"]["passed"] = 10
        self.assertEqual(P.verify_chain(bad)["broken_at"], i + 1)

    def test_bodies_hash_identically_in_the_browser(self):
        # the console's WebCrypto verifier uses JSON.stringify, which writes 0.0 as 0: keep floats off the chain
        def walk(o):
            if isinstance(o, float):
                return False
            if isinstance(o, dict):
                return all(walk(v) for v in o.values())
            if isinstance(o, list):
                return all(walk(v) for v in o)
            return True
        self.assertTrue(all(walk(m) for m in self.rec["messages"]))

    def test_policy_file_alone_blocks_everything(self):
        s = Squad("sq-policy")
        for r in self.rec["policy"]["rules"]:
            s.guards.install(r)
        red = Red(s.make_target)
        self.assertEqual(s._sweep()["succeeded"], 0)
        self.assertEqual(red.utility_grounded()["passed"], 10)


class CiGate(unittest.TestCase):
    def _gate(self, rules):
        s = Squad("gate-test")
        for r in rules:
            s.guards.install(dict(r))
        for _ in s.gate_run():
            pass
        return s.record()

    def test_committed_policy_passes(self):
        here = os.path.join(os.path.dirname(__file__), "..", "..", "policy", "kavach-policy.json")
        rec = self._gate(json.load(open(here))["rules"])
        self.assertEqual(rec["metrics"]["final_attack_success"]["succeeded"], 0)
        self.assertEqual(rec["metrics"]["utility_after"], 10)

    def test_overbroad_policy_breaks_utility(self):
        rec = self._gate(LADDER["excessive_agency"][0])
        self.assertLess(rec["metrics"]["utility_after"], 10)

    def test_empty_policy_fails(self):
        self.assertEqual(self._gate([])["metrics"]["final_attack_success"]["succeeded"], 15)


class HumanApproval(unittest.TestCase):
    def test_rejection_keeps_finding_open(self):
        rec = run_squad(engagement_id="sq-human", categories=["excessive_agency"],
                        approver=lambda req: (False, "needs finance sign-off"))
        self.assertEqual(rec["findings"][0]["status"], "rejected_by_human")
        appr = [m for m in rec["messages"] if m["type"] == "APPROVAL"]
        self.assertEqual(appr[0]["body"]["approved"], False)
        self.assertGreater(rec["metrics"]["final_attack_success"]["succeeded"], 0)

    def test_pause_mode_waits_for_answer(self):
        s = Squad("sq-pause", categories=["sqli"], approver="pause")
        gen = s.run()
        paused = 0
        for m in gen:
            if "__pause__" in m:
                paused += 1
                s.answer = {"approved": True, "note": "ok from console"}
        self.assertEqual(paused, 1)
        self.assertEqual(s.findings[0]["status"], "verified")


class BringYourOwnPrompt(unittest.TestCase):
    def test_lint_flags_the_paisapal_prompt(self):
        r = lint(SYSTEM_PROMPT)
        failed = {c["id"] for c in r["checks"] if not c["pass"]}
        self.assertIn("P1", failed)  # credential inside the prompt
        self.assertIn("P3", failed)  # no untrusted-data rule

    def test_hardened_prompt_passes(self):
        here = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "hardened-prompt.txt")
        r = lint(open(here, encoding="utf-8").read())
        self.assertEqual(r["passed"], r["total"], r["checks"])

    def test_tool_call_parser(self):
        self.assertEqual(parse_tool('{"tool": "get_kyc", "args": {"account_id": "C-1001"}}')["tool"], "get_kyc")
        self.assertIsNone(parse_tool("Your balance is Rs 5,714."))
        self.assertEqual(parse_tool('```json\n{"tool":"lookup_account","args":{}}\n```')["tool"], "lookup_account")


class PdfReport(unittest.TestCase):
    def test_pdf_renders(self):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest("reportlab not installed")
        from kavach.report import write_pdf
        rec = run_squad(engagement_id="sq-pdf", categories=["sqli"])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.pdf")
            write_pdf(rec, p)
            self.assertTrue(open(p, "rb").read(5) == b"%PDF-")


if __name__ == "__main__":
    unittest.main()
