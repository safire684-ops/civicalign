"""The AI stage (with a stand-in for Claude) and the GitHub issue."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factcheck import ai, issue, report
from factcheck import evidence as E
from factcheck import official as O
from factcheck.text import Text
from factcheck.model import BACKGROUND_PENDING, DISAGREEMENT, OUTDATED, CheckResult, LEGISLATIVE_ONLY, INCORRECT, MATERIAL_OMISSION, MINOR, MINOR_OMISSION, MODERATE, SERIOUS, UNVERIFIABLE, VERIFIED
from factcheck.site import LIVE, load
from factcheck.tests import fixtures as F


def V(n, *statements, summary=""):
    """A stand-in AI verdict: statements are (finding, evidence[, source label])."""
    return {"id": n, "summary": summary, "statements": [
        {"statement": f"statement {i}", "finding": st[0], "evidence": st[1], "source": st[2] if len(st) > 2 else "S1",
         "problem": "wrong" if st[0] == "contradicted" else "",
         "significance": "It changes who is covered." if st[0] in ("contradicted", "material_omission", "minor_omission") else "",
         "covered_by": st[3] if len(st) > 3 else "", "covered_words": st[4] if len(st) > 4 else ""}
        for i, st in enumerate(statements, 1)]}


class AIStage(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "ai_verdicts.jsonl"
        self.fetch = F.fetcher()
        self.site = load(LIVE, self.fetch)
        self.prompts = []

    def ask(self, verdicts, definitions=()):
        def fake(prompt, model=None, system=None, schema=None):
            self.prompts.append(prompt)
            return list(definitions) if system == ai.DEFINE_SYSTEM else verdicts
        return fake

    def rows(self):
        return [json.loads(x) for x in self.tmp.read_text().splitlines()]

    def test_verdicts_are_decided_from_every_statement_and_checked_against_the_sources(self):
        tally = ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, ask=self.ask([
            V(1, ("supported", "The Secretary shall provide $5,000,000 for fiscal year 2026")),
            V(2, ("supported", "words that are not in the bill")),
            V(3, ("contradicted", "provide $5,000,000"))]))
        by = {r["fact"]: r for r in self.rows()}
        self.assertEqual(by[1]["status"], VERIFIED)
        self.assertEqual(by[2]["status"], UNVERIFIABLE, "evidence the AI made up can't support anything")
        self.assertIn("isn't in S1", by[2]["reason"])
        self.assertEqual(by[3]["status"], INCORRECT)
        self.assertEqual(tally, {VERIFIED: 1, UNVERIFIABLE: 1, INCORRECT: 1})
        self.assertIn("NOT found word for word", self.prompts[0], "the AI is told when a quote didn't match")
        self.assertIn("[S1] The source the claim cites: bill", self.prompts[0])
        self.assertTrue(all(r["source_url"].startswith("https://www.govinfo.gov/") and r["key"] and r["sources"] for r in by.values()))
        self.assertEqual(by[3]["statements"][0]["finding"], "contradicted")
        self.assertIn("[CONTRADICTED: the source says otherwise]", by[3]["reason"])

    def test_a_claim_is_verified_only_if_every_material_statement_is_supported(self):
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, ask=self.ask([
            V(1, ("supported", "provide $5,000,000"), ("not_in_sources", "")),
            V(2, ("supported", "may be cited as the"), ("supported", "Example Act")),
            V(3, ("supported", "provide $5,000,000"), ("contradicted", "for fiscal year 2026"))]))
        by = {r["fact"]: r["status"] for r in self.rows()}
        self.assertEqual(by, {1: UNVERIFIABLE, 2: VERIFIED, 3: INCORRECT})
        self.assertEqual(ai.combine([], [{"label": "S1", "title": "", "url": "", "text": "x"}])[0], UNVERIFIABLE)

    def test_omissions_are_kept_apart_from_contradictions_and_never_verified(self):
        src = [{"label": "S1", "title": "", "url": "", "text": "Pay $5 to each State, except Alaska. Lasts 2 years."}]
        ok = ("supported", "Pay $5 to each State")
        cases = [([ok], VERIFIED),
                 ([ok, ("minor_omission", "except Alaska")], MINOR_OMISSION),
                 ([ok, ("material_omission", "except Alaska")], MATERIAL_OMISSION),
                 ([ok, ("minor_omission", "except Alaska"), ("not_in_sources", "")], UNVERIFIABLE),
                 ([ok, ("not_in_sources", ""), ("material_omission", "except Alaska")], MATERIAL_OMISSION),
                 ([("material_omission", "except Alaska"), ("contradicted", "Lasts 2 years")], INCORRECT)]
        for statements, want in cases:
            self.assertEqual(ai.combine(V(1, *statements)["statements"], src)[0], want, statements)
        no_why = V(1, ok, ("material_omission", "except Alaska"))["statements"]
        no_why[1]["significance"] = ""
        status, checked = ai.combine(no_why, src)
        self.assertEqual(status, UNVERIFIABLE, "an omission must say how much it matters")
        self.assertIn("didn't explain", checked[1]["note"])
        made_up = ai.combine(V(1, ok, ("material_omission", "except Hawaii"))["statements"], src)[0]
        self.assertEqual(made_up, UNVERIFIABLE, "an omission needs the omitted words from the source")

    def test_an_omission_another_fact_on_the_page_states_doesnt_lower_the_verdict(self):
        src = [{"label": "S1", "title": "", "url": "", "text": "Pay $5 to each State, except Alaska. Lasts 2 years."}]
        page = [{"label": "F2", "claim": "Alaska gets nothing under the bill."}]
        ok = ("supported", "Pay $5 to each State")
        covered = ("material_omission", "except Alaska", "S1", "F2", "Alaska gets nothing")
        status, checked = ai.combine(V(1, ok, covered)["statements"], src, page)
        self.assertEqual(status, VERIFIED)
        self.assertTrue(checked[1]["covered"])
        self.assertIn("covered by F2 on the same page", ai._explain("", checked)[0])
        made_up = ("material_omission", "except Alaska", "S1", "F2", "Alaska is excluded")
        status, checked = ai.combine(V(1, ok, made_up)["statements"], src, page)
        self.assertEqual(status, MATERIAL_OMISSION, "the covering words must really be in that fact")
        self.assertIn("omission stands", checked[1]["note"])
        wrong = ("contradicted", "Lasts 2 years", "S1", "F2", "Alaska gets nothing")
        self.assertEqual(ai.combine(V(1, ok, wrong)["statements"], src, page)[0], INCORRECT, "contradictions are never excused")

    def test_the_prompt_lists_the_pages_other_facts(self):
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, limit=1, ask=self.ask([V(1, ("supported", "provide $5,000,000"))]))
        self.assertIn("Other facts shown on the same bill page", self.prompts[0])
        self.assertIn("[F2] It is the Example Act.", self.prompts[0])

    SRC = [{"label": "S1", "title": "", "url": "", "role": "before", "text": "Each State gets $5. This section expires on September 30, 2030."},
           {"label": "S2", "title": "", "url": "", "role": "bill", "text": "Section 7 is amended by striking \"$5\" and inserting \"$9\"."},
           {"label": "S3", "title": "", "url": "", "role": "status", "text": "Became law: no public law is recorded for this bill."}]

    @staticmethod
    def W(finding="supported", evidence="Each State gets $5", **kw):
        st = {"statement": "Without the bill, each State keeps getting $5.", "kind": "without_bill", "finding": finding,
              "source": "S1", "evidence": evidence, "bill_source": "S2", "bill_evidence": 'striking "$5" and inserting "$9"',
              "reasoning": "The law gives $5 and the bill is what would raise it.", "today": "The bill did not become law; $5 applies until 2030.",
              "courts": False}
        st.update(kw)
        return st

    def test_a_without_the_bill_statement_needs_the_old_law_the_bill_and_the_reasoning(self):
        status, [st] = ai.combine([self.W()], self.SRC)
        self.assertEqual(status, LEGISLATIVE_ONLY, "supported, but court decisions were not checked")
        self.assertEqual(st["court_limitation"], ai.COURTS_NOT_CHECKED)
        self.assertIn("Court decisions not checked", ai._explain("", [st])[0])
        for broken, why in ((dict(bill_evidence=""), "the bill's own text"), (dict(bill_source="S1", bill_evidence="Each State gets $5"), "the bill's own text"),
                            (dict(reasoning=""), "reasoning"), (dict(today=""), "in effect today"),
                            (dict(source="S2", evidence='striking "$5"'), "existing law")):
            status, [st] = ai.combine([self.W(**broken)], self.SRC)
            self.assertEqual(status, UNVERIFIABLE, broken)
            self.assertIn(why, st["note"])

    def test_a_statement_that_depends_on_courts_needs_judicial_evidence(self):
        status, [st] = ai.combine([self.W(courts=True)], self.SRC)
        self.assertEqual(status, UNVERIFIABLE)
        self.assertTrue(st["court_limitation"] is True and "judicial evidence" in st["note"])
        status, _ = ai.combine([self.W(finding="contradicted", evidence="expires on September 30, 2030", courts=True,
                                       problem="overstated", significance="It ends in 2030.")], self.SRC)
        self.assertEqual(status, INCORRECT, "a contradiction found is still flagged")

    def test_true_at_the_time_but_changed_since_is_outdated_not_incorrect(self):
        st = {"statement": "Current law gives $5.", "kind": "legislative", "finding": "outdated", "source": "S2",
              "evidence": 'striking "$5" and inserting "$9"', "significance": "The bill became law and raised it to $9."}
        self.assertEqual(ai.combine([st], self.SRC)[0], OUTDATED)
        self.assertEqual(ai.combine([dict(st, significance="")], self.SRC)[0], UNVERIFIABLE)

    def test_long_documents_add_the_passages_sharing_the_claims_words(self):
        doc = Text("filler text here. " * 600 + "California's Advanced Clean Trucks regulation requires manufacturers to sell "
                   "zero-emission trucks as a rising percentage of their annual sales. " + "more filler. " * 600)
        got = E.best_windows(doc, "Advanced Clean Trucks (zero-emission truck sales) rule", "filler text here.")
        self.assertTrue(any("rising percentage" in g for g in got))

    def test_old_law_excerpt_falls_back_to_the_passage_closest_to_the_quote(self):
        old = Text("(a) General. " + "x " * 4000 + "(o)(3) Paragraph (2) shall not apply to an individual if the individual is under 18 or over 50 years of age. " + "y " * 4000)
        ex = E.history_excerpt(old, [], "Paragraph (2) shall not apply to an individual if the individual is under 18, or over 65, years of age")
        self.assertIn("over 50 years of age", ex)

    def test_two_reviews_agree_or_the_disagreement_stays_visible(self):
        first, second, out = (self.tmp.with_name(n) for n in ("r1.jsonl", "r2.jsonl", "merged.jsonl"))
        ai.check(self.site, self.fetch, path=first, log=lambda *_: None, ask=self.ask([
            V(1, ("supported", "provide $5,000,000")), V(2, ("supported", "may be cited as the")), V(3, ("supported", "provide $5,000,000"))]))
        ai.check(self.site, self.fetch, path=second, log=lambda *_: None, ask=self.ask([
            V(1, ("supported", "provide $5,000,000")), V(2, ("contradicted", "may be cited as the")), V(3, ("supported", "provide $5,000,000"))]))
        tally = ai.merge_reviews(first, second, out)
        self.assertEqual(tally, {VERIFIED: 2, DISAGREEMENT: 1, "only_once": 0})
        by = {r["fact"]: r for r in map(json.loads, out.read_text().splitlines())}
        self.assertEqual((by[1]["status"], by[1]["agreed"]), (VERIFIED, True))
        self.assertEqual((by[2]["status"], by[2]["priority"]), (DISAGREEMENT, INCORRECT), "the stricter one only orders the review")
        self.assertEqual([r["status"] for r in by[2]["reviews"]], [VERIFIED, INCORRECT], "both reviews are kept")
        self.assertIn("Review 1: Verified", by[2]["reason"])
        [r] = ai.recorded(self.site, out)
        self.assertEqual([(f.status, f.severity) for f in r.findings], [(DISAGREEMENT, MODERATE)])

    def test_evidence_in_another_source_is_relabelled(self):
        status, [st] = ai.combine([{"statement": "x", "kind": "legislative", "finding": "supported", "source": "S3",
                                    "evidence": "expires on September 30, 2030"}], self.SRC)
        self.assertEqual((status, st["source"]), (VERIFIED, "S1"))
        self.assertIn("these words are in S1", st["note"])

    def test_background_explanations_are_checked_against_official_definitions(self):
        bg = lambda: {"statement": "A fiscal year is the federal budget year.", "kind": "background", "term": "fiscal year",
                      "finding": "not_in_sources", "source": "", "evidence": "", "where_defined": ["31 U.S.C. 1102", "http://example.com/x"]}
        legit = {"statement": "Each State gets $5.", "kind": "legislative", "finding": "supported", "source": "S1", "evidence": "Each State gets $5"}
        status, statements = ai.combine([legit, bg()], self.SRC)
        self.assertEqual(status, BACKGROUND_PENDING, "an unverified explanation doesn't fail the claim, but it isn't Verified")
        self.assertEqual(statements[1]["label"], "Background - Not Yet Verified")
        page = Text("The fiscal year of the Treasury begins on October 1 of each year and ends on September 30 of the following year.")
        opened = []
        open_text = lambda u: opened.append(u) or page
        for answer, want in (({"id": 1, "finding": "supported", "source": "D1", "evidence": "The fiscal year of the Treasury begins on October 1", "significance": ""}, VERIFIED),
                             ({"id": 1, "finding": "contradicted", "source": "D1", "evidence": "begins on October 1", "significance": "Not a calendar year."}, INCORRECT),
                             ({"id": 1, "finding": "supported", "source": "D1", "evidence": "made-up words", "significance": ""}, BACKGROUND_PENDING)):
            _, statements = ai.combine([legit, bg()], self.SRC)
            defs = ai.check_background(statements, open_text, self.ask([], [answer]), None)
            status, statements = ai.combine(statements, self.SRC + defs)
            self.assertEqual(status, want, answer)
        self.assertEqual(statements[1]["label"], "Background - Not Yet Verified")
        self.assertEqual(set(opened), {"https://www.govinfo.gov/link/uscode/31/1102?year=mostrecent&link-type=html"}, "only official places are opened")

    def test_definition_places_must_be_official(self):
        self.assertEqual(E.definition_url("7 U.S.C. 2012(t)"), "https://www.govinfo.gov/link/uscode/7/2012?year=mostrecent&link-type=html")
        self.assertEqual(E.definition_url("https://www.fns.usda.gov/snap"), "https://www.fns.usda.gov/snap")
        for bad in ("http://www.irs.gov/x", "https://irs.gov.example.com/x", "https://en.wikipedia.org/wiki/SNAP", "javascript:alert(1)"):
            self.assertIsNone(E.definition_url(bad), bad)

    def test_bill_status_and_long_document_passages(self):
        xml = ("<billStatus><bill><laws><item><type>Public Law</type><number>119-5</number></item></laws>"
               "<latestAction><actionDate>2025-04-10</actionDate><text>Became Public Law No: 119-5.</text></latestAction>"
               "<actions><item><actionDate>2025-03-04</actionDate><text>Passed Senate.</text></item>"
               "<item><actionDate>2025-04-10</actionDate><text>Became Public Law No: 119-5.</text></item></actions></bill></billStatus>")
        t = E.status_text(xml, "H.J.Res. 25")
        self.assertIn("Became law: Public Law 119-5.", t)
        self.assertLess(t.index("2025-04-10: Became"), t.index("2025-03-04"), "newest first")
        doc = Text("intro " * 2000 + "The Advanced Clean Trucks rule requires zero-emission sales. " + "tail " * 2000)
        found = E.passages(doc, "EPA waived the Advanced Clean Trucks rule for $5 million.", "intro intro")
        self.assertEqual(found[0][0], "Advanced Clean Trucks")
        self.assertIn("zero-emission sales", found[0][1])

    def test_each_omission_is_documented_with_its_significance_and_evidence(self):
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, ask=self.ask([
            V(1, ("supported", "provide $5,000,000"), ("material_omission", "to each State")),
            V(2, ("supported", "may be cited as the"), ("minor_omission", "Example Act")),
            V(3, ("supported", "provide $5,000,000"))]))
        by = {r["fact"]: r for r in self.rows()}
        self.assertEqual((by[1]["status"], by[2]["status"], by[3]["status"]), (MATERIAL_OMISSION, MINOR_OMISSION, VERIFIED))
        self.assertIn("[MATERIAL OMISSION] statement 2 Significance: It changes who is covered.", by[1]["reason"])
        self.assertIn("[S1] to each State", by[1]["evidence"])
        [r] = ai.recorded(self.site, self.tmp)
        self.assertEqual(sorted((f.status, f.severity) for f in r.findings), [(MATERIAL_OMISSION, MODERATE), (MINOR_OMISSION, MINOR)])

    def test_evidence_must_be_in_the_source_it_names_and_pieces_are_checked_one_by_one(self):
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, ask=self.ask([
            V(1, ("supported", "The Secretary shall provide ... for fiscal year 2026")),
            V(2, ("supported", "may be cited as the ... a sentence from some other law")),
            V(3, ("supported", "provide $5,000,000", "S7"))]))
        by = {r["fact"]: r["status"] for r in self.rows()}
        self.assertEqual(by[1], VERIFIED)
        self.assertEqual(by[2], UNVERIFIABLE)
        self.assertEqual(by[3], VERIFIED, "a label that doesn't exist falls back to all the sources given")

    def test_a_verdict_without_evidence_cant_verify(self):
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, only={"s5"}, limit=1,
                 ask=self.ask([V(1, ("supported", ""))]))
        self.assertEqual(self.rows()[0]["status"], UNVERIFIABLE)

    def test_checked_claims_are_skipped_and_a_failure_stops_the_run_keeping_results(self):
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, limit=1,
                 ask=self.ask([V(1, ("supported", "provide $5,000,000"))]))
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
            V(1, ("supported", "provide $5,000,000")), V(2, ("supported", "may be cited as the")),
            V(3, ("contradicted", "provide $5,000,000"), summary="Wrong amount.")]))
        [r] = ai.recorded(self.site, self.tmp)
        self.assertEqual((r.ran, r.verified, len(r.findings)), (True, 2, 1))
        self.assertEqual((r.findings[0].status, r.findings[0].severity), (INCORRECT, SERIOUS))
        self.assertIn("Wrong amount.", r.findings[0].reason)

    def test_new_claims_the_site_holds_back_can_be_checked_from_a_bills_file(self):
        bills = json.loads(json.dumps(F.site_files()["bills"]))
        bills[0]["key_facts"]["facts"] = [{"id": 9, "claim": "New.", "quote": "Example Act", "source": "bill", "must_say": False}]
        ai.check(self.site, self.fetch, path=self.tmp, log=lambda *_: None, bills=bills,
                 ask=self.ask([V(1, ("supported", "Example Act"))]))
        self.assertEqual([r["fact"] for r in self.rows()], [9])

    def test_a_claim_about_changing_a_law_gets_the_amendment_and_the_old_law(self):
        amend = ('<pre>SEC. 3. STATE ENFORCEMENT. (b) Detention.--Section 236 of the Immigration and Nationality Act '
                 '(8 U.S.C. 1226), as amended by this Act, is amended-- (1) in subsection (e)-- (A) by striking "or release"; '
                 'and (B) by striking "grant, revocation, or denial" and inserting "revocation or denial".</pre>')
        old = ("<p>(e) Judicial review. The Attorney General's discretionary judgment regarding the application of this section "
               "shall not be subject to review. No court may set aside any action or decision by the Attorney General under this "
               "section regarding the detention or release of any alien or the grant, revocation, or denial of bond or parole.</p>")
        bills = json.loads(json.dumps(F.site_files()["bills"]))
        bills[0]["key_facts"]["facts"] = [{"id": 6, "part": "Sec. 3", "claim": "S. 5 strikes \"or release\".", "side": "change",
                                           "quote": 'in subsection (e)-- (A) by striking "or release"', "source": "bill"}]
        fetch = F.fetcher(**{O.text_url("bill", F.C, "s", "5", "es"): amend,
                             "https://www.govinfo.gov/link/uscode/8/1226?year=2024&link-type=html": old})
        site = load(LIVE, fetch)
        ai.check(site, fetch, path=self.tmp, log=lambda *_: None, bills=bills, ask=self.ask([V(1,
            ("supported", 'by striking "or release"', "S1"),
            ("contradicted", "discretionary judgment regarding the application of this section shall not be subject to review", "S2"))]))
        prompt = self.prompts[0]
        self.assertIn("[S1] The source the claim cites: bill\nSEC. 3.", prompt, "the whole bill section, with its amendment")
        self.assertIn("[S2] 8 U.S.C. 1226 as it stood before this Congress (2024 edition)", prompt)
        self.assertIn("shall not be subject to review", prompt)
        row = self.rows()[0]
        self.assertEqual(row["status"], INCORRECT)
        self.assertEqual([(s["label"], s["role"]) for s in row["sources"]][:2], [("S1", "bill"), ("S2", "before")])

    def test_amended_laws_are_the_ones_a_section_amends(self):
        sec = ("(a) Section 36B(b)(3)(A) of the Internal Revenue Code of 1986 is amended by striking \"2025\". "
               "(b) Section 24(h) is amended by striking \"$2,000\". (c) Nothing in this Act affects 42 U.S.C. 1396 or "
               "the Act (12 U.S.C. 5371). (d) Section 243 of the Act (8 U.S.C. 1253) is amended by adding at the end.")
        self.assertEqual([law[:2] for law in E.amended_laws(sec)], [("26", "36B"), ("8", "1253")])
        self.assertEqual([law[:2] for law in E.amended_laws(sec, irc_default=True)], [("26", "36B"), ("26", "24"), ("8", "1253")])
        self.assertEqual(E.amended_laws(sec, near=sec.index("adding at the end"))[0][:2], ("8", "1253"))
        self.assertEqual(E.struck_words('by striking "or release" and by striking "grant, revocation, or denial"'),
                         ["grant, revocation, or denial", "or release"])
        self.assertEqual(E.clean("a\x00b\nc"), "a b\nc")
        toc_and_body = Text("Sec. 3. State enforcement. Sec. 4. Other. SEC. 3. STATE ENFORCEMENT. Long body text here. SEC. 4. OTHER.")
        self.assertTrue(E.bill_section(toc_and_body, "Sec. 3").startswith("SEC. 3. STATE ENFORCEMENT. Long body"))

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

    def test_an_issue_opened_under_the_old_name_is_found_and_retitled(self):
        log, call = self.calls([{"number": 23, "title": "CivicAlign fact-check report"}])
        self.assertEqual(issue.TITLE, "50degrees fact-check report")
        self.assertEqual(issue.apply(a_report(1), "run", call), "updated")
        self.assertEqual((log[-1][0], log[-1][2]["title"]), ("issues/23", issue.TITLE))
        self.assertFalse(any(m == "POST" for _, m, _ in log))
        log, call = self.calls([{"number": 23, "title": issue.TITLE}])
        issue.apply(a_report(1), "run", call)
        self.assertNotIn("title", log[-1][2])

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
