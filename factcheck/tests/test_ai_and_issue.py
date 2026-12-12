"""The AI stage (with a stand-in for Claude) and the GitHub issue."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factcheck import ai, issue, report
from factcheck.model import CheckResult, INCORRECT, SERIOUS, UNVERIFIABLE, VERIFIED
from factcheck.site import LIVE, load
from factcheck.tests import fixtures as F


class AIStage(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "ai_verdicts.jsonl"
        self.fetch = F.fetcher()
        self.site = load(LIVE, self.fetch)
        self.prompts = []

    def ask(self, verdicts):
        def fake(prompt, model=None):
            self.prompts.append(prompt)
            return verdicts
        return fake

    def rows(self):
        return [json.loads(x) for x in self.tmp.read_text().splitlines()]

    def test_verdicts_are_recorded_and_checked_against_the_official_text(self):
        tally = ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, ask=self.ask([
            {"id": 1, "status": VERIFIED, "reason": "Stated.", "evidence": "The Secretary shall provide $5,000,000 for fiscal year 2026"},
            {"id": 2, "status": VERIFIED, "reason": "Stated.", "evidence": "words that are not in the bill"},
            {"id": 3, "status": INCORRECT, "reason": "The text says $5,000,000.", "evidence": "provide $5,000,000"}]))
        by = {r["fact"]: r for r in self.rows()}
        self.assertEqual(by[1]["status"], VERIFIED)
        self.assertEqual(by[2]["status"], UNVERIFIABLE, "evidence the AI made up can't verify anything")
        self.assertEqual(by[3]["status"], INCORRECT)
        self.assertEqual(tally, {VERIFIED: 1, UNVERIFIABLE: 1, INCORRECT: 1})
        self.assertIn("NOT found word for word", self.prompts[0], "the AI is told when a quote didn't match")
        self.assertTrue(all(r["source_url"].startswith("https://www.govinfo.gov/") and r["key"] for r in by.values()))

    def test_evidence_in_pieces_must_all_come_from_the_text_given(self):
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, ask=self.ask([
            {"id": 1, "status": VERIFIED, "reason": "ok", "evidence": "The Secretary shall provide ... for fiscal year 2026"},
            {"id": 2, "status": VERIFIED, "reason": "ok", "evidence": "may be cited as the ... a sentence from some other law"},
            {"id": 3, "status": INCORRECT, "reason": "x", "evidence": "provide $5,000,000"}]))
        by = {r["fact"]: r["status"] for r in self.rows()}
        self.assertEqual((by[1], by[2]), (VERIFIED, UNVERIFIABLE))

    def test_a_verdict_without_evidence_cant_verify(self):
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, only={"s5"}, limit=1,
                 ask=self.ask([{"id": 1, "status": VERIFIED, "reason": "Fine.", "evidence": ""}]))
        self.assertEqual(self.rows()[0]["status"], UNVERIFIABLE)

    def test_checked_claims_are_skipped_and_a_failure_stops_the_run_keeping_results(self):
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, limit=1,
                 ask=self.ask([{"id": 1, "status": VERIFIED, "reason": "ok", "evidence": "provide $5,000,000"}]))
        def broken(prompt, model=None):
            raise RuntimeError("Failed to authenticate")
        tally = ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, ask=broken)
        self.assertIn("authenticate", tally["stopped"])
        self.assertEqual(len(self.rows()), 1)

    def test_the_daily_report_shows_recorded_verdicts_and_what_is_still_unchecked(self):
        [r] = ai.recorded(self.site, self.tmp)
        self.assertFalse(r.ran)
        self.assertIn("3 AI-written claims", r.not_run_reason)
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, ask=self.ask([
            {"id": 1, "status": VERIFIED, "reason": "ok", "evidence": "provide $5,000,000"},
            {"id": 2, "status": VERIFIED, "reason": "ok", "evidence": "may be cited as the"},
            {"id": 3, "status": INCORRECT, "reason": "Wrong amount.", "evidence": "provide $5,000,000"}]))
        [r] = ai.recorded(self.site, self.tmp)
        self.assertEqual((r.ran, r.verified, len(r.findings)), (True, 2, 1))
        self.assertEqual((r.findings[0].status, r.findings[0].severity), (INCORRECT, SERIOUS))
        self.assertIn("Wrong amount.", r.findings[0].reason)

    def test_new_claims_the_site_holds_back_can_be_checked_from_a_bills_file(self):
        bills = json.loads(json.dumps(F.site_files()["bills"]))
        bills[0]["key_facts"]["facts"] = [{"id": 9, "claim": "New.", "quote": "Example Act", "source": "bill", "must_say": False}]
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, bills=bills,
                 ask=self.ask([{"id": 1, "status": VERIFIED, "reason": "ok", "evidence": "Example Act"}]))
        self.assertEqual([r["fact"] for r in self.rows()], [9])

    def test_claude_runs_with_no_tools_and_no_api_key(self):
        reply = json.dumps({"is_error": False, "structured_output": {"verdicts": [{"id": 1}]}, "modelUsage": {"claude-x": {}}})
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test", "ANTHROPIC_AUTH_TOKEN": "t", "HOME": "/h",
                                          "ANTHROPIC_BASE_URL": "http://elsewhere", "CLAUDE_CODE_OAUTH_TOKEN": "t", "CLAUDECODE": "1",
                                          "AWS_ACCESS_KEY_ID": "k", "CLAUDE_CODE_USE_BEDROCK": "1"}), \
                mock.patch("factcheck.ai.shutil.which", return_value="/bin/claude"), \
                mock.patch("factcheck.ai.subprocess.run", return_value=mock.Mock(stdout=reply, stderr="")) as run:
            self.assertEqual(ai.ask_claude("prompt"), [{"id": 1, "_model": "claude-x"}])
        cmd, env = run.call_args.args[0], run.call_args.kwargs["env"]
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", env)
        self.assertFalse([k for k in env if k.startswith(("ANTHROPIC", "CLAUDE", "AWS_"))], "only the CLI's own sign-in may be used")
        self.assertEqual(env["HOME"], "/h")
        kw = run.call_args.kwargs
        self.assertIs(kw["stdin"], ai.subprocess.DEVNULL, "nothing may be piped into the prompt")
        self.assertNotEqual(kw["cwd"], os.getcwd(), "runs from an empty folder, away from project files")
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")

    def test_a_signed_out_claude_is_a_clear_error(self):
        reply = json.dumps({"is_error": True, "result": "Failed to authenticate: OAuth session expired"})
        with mock.patch("factcheck.ai.shutil.which", return_value="/bin/claude"), \
                mock.patch("factcheck.ai.subprocess.run", return_value=mock.Mock(stdout=reply, stderr="")):
            with self.assertRaisesRegex(RuntimeError, "OAuth session expired"):
                ai.ask_claude("prompt")


def a_report(findings=0, all_ran=True):
    r = CheckResult("x", "X", "deterministic", ran=all_ran, not_run_reason=None if all_ran else "source down")
    r.ok(5)
    for n in range(findings):
        r.flag(status=INCORRECT, severity=SERIOUS, claim=f"Claim {n} " + "x" * 3000, where="w", sources=["https://s"], evidence="e", reason="r")
    return report.build([r], LIVE, {}, {}, {})


class Issue(unittest.TestCase):
    def calls(self, existing):
        log = []
        def call(path, method="GET", payload=None):
            log.append((path, method, payload))
            return existing if method == "GET" else {}
        return log, call

    def test_findings_open_or_update_one_issue(self):
        log, call = self.calls([])
        self.assertEqual(issue.apply(a_report(1), "run", call), "opened")
        self.assertEqual(log[-1][2]["title"], issue.TITLE)
        log, call = self.calls([{"number": 30, "title": issue.TITLE}])
        self.assertEqual(issue.apply(a_report(1), "run", call), "updated")
        self.assertEqual(log[-1][0], "issues/30")

    def test_a_check_that_didnt_run_keeps_it_open_and_a_clean_run_closes_it(self):
        log, call = self.calls([{"number": 30, "title": issue.TITLE}])
        self.assertEqual(issue.apply(a_report(0, all_ran=False), "", call), "updated")
        self.assertEqual(issue.apply(a_report(0), "", call), "closed")
        self.assertEqual(log[-1][2]["state"], "closed")

    def test_the_body_fits_github(self):
        body = issue.body(a_report(200), "run")
        self.assertLessEqual(len(body), issue.MAX_BODY)
        self.assertIn("more findings in this part are in the full report", body)

    def test_the_report_shows_coverage_and_every_findings_evidence(self):
        md = report.markdown(a_report(1))
        for words in ("Claim: Claim 0", "Evidence: e", "Why flagged: r", "[source 1](https://s)", "Not covered by the checker yet"):
            self.assertIn(words, md)

    def test_the_report_keeps_source_checks_ai_reviews_and_unchecked_items_apart(self):
        det = CheckResult("x", "X", "deterministic")
        det.flag(status=INCORRECT, severity=SERIOUS, claim="Rule claim", where="w", sources=["https://s"], evidence="e", reason="r")
        rev = CheckResult("ai_claims", "AI", "ai")
        rev.flag(status=INCORRECT, severity=SERIOUS, claim="AI claim", where="w", sources=["https://t"], evidence="e", reason="r")
        down = CheckResult("y", "Y check", "deterministic", ran=False, not_run_reason="source down")
        rep = report.build([det, rev, down], LIVE, {}, {}, {}, {"claims": 10, "reviewed": 1, "verified": 0, "flagged": 1, "last_run": "2026-12-12"})
        md = report.markdown(rep)
        one, two, three = md.index("## 1. Checked against official sources"), md.index("## 2. Reviewed by AI"), md.index("## 3. Not yet checked")
        self.assertTrue(one < md.index("Rule claim") < two < md.index("AI claim") < three)
        self.assertIn("**9 AI-written claims have no AI review yet.**", md[three:])
        self.assertIn("**Didn't run today:** Y check: source down", md[three:])
        self.assertIn("Claude reviewed 1 of the site's 10", md[two:three])
        self.assertEqual({f["claim"]: f["stage"] for f in rep["findings"]}, {"Rule claim": "deterministic", "AI claim": "ai"})


if __name__ == "__main__":
    unittest.main()
