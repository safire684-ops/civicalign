"""The deterministic checks, on a small offline site and offline sources. Run: python -m unittest discover -s factcheck/tests -t ."""
import json
import re
import unittest
from datetime import date
from pathlib import Path

from factcheck import checks as K
from factcheck import official as O
from factcheck.model import (Finding, INCONSISTENT, INCORRECT, MINOR, MODERATE, OUTDATED, SERIOUS, UNVERIFIABLE)
from factcheck.run import run
from factcheck.site import LIVE, load
from factcheck.tests import fixtures as F


def site_and_fetch(core=None, files=None, **override):
    fetch = F.fetcher(core=core, files=files, **override)
    return load(LIVE, fetch), fetch


def statuses(result):
    return sorted((f.status, f.severity) for f in result.findings)


class CleanSite(unittest.TestCase):
    def test_a_correct_site_has_no_findings_except_unprovable_quotes(self):
        site, fetch = site_and_fetch()
        for check in K.DETERMINISTIC:
            r = check(site, fetch, today=date(2026, 12, 12)) if check is K.freshness else check(site, fetch)
            if check is K.bill_fact_quotes:
                self.assertEqual([f.claim for f in r.findings], ["It provides $9 million."])
            else:
                self.assertEqual(r.findings, [], f"{check.__name__}: {[f.reason for f in r.findings]}")
            self.assertGreater(r.verified, 0, check.__name__)


class Roster(unittest.TestCase):
    def test_a_missing_senator_and_a_wrong_party(self):
        core, files = F.changed()
        core["senators"][0]["seated"] = False
        core["senators"][1]["party"] = "D"
        r = K.roster(*site_and_fetch(core, files))
        self.assertEqual(statuses(r), [(INCORRECT, SERIOUS), (INCORRECT, SERIOUS)])
        self.assertTrue(all(f.sources == [O.ROSTER] for f in r.findings))

    def test_a_senator_sworn_in_after_the_sites_copy_is_outdated_not_wrong(self):
        core, files = F.changed()
        core["senators"][0]["seated"] = False
        core["meta"]["identity_source"]["retrieved_at"] = "2024-12-01T00:00:00Z"
        self.assertEqual(statuses(K.roster(*site_and_fetch(core, files))), [(OUTDATED, MODERATE)])

    def test_someone_not_in_the_roster_shown_as_seated(self):
        core, files = F.changed()
        core["senators"].append({**core["senators"][0], "id": "Z000009", "name": "Zed"})
        r = K.roster(*site_and_fetch(core, files))
        self.assertEqual([f.site_value for f in r.findings], ["seated"])


class Scores(unittest.TestCase):
    def test_a_wrong_position_is_serious(self):
        core, files = F.changed()
        core["senators"][0]["position"] = {"v": -0.3, "p1": "35.0", "s": "AVAILABLE"}
        self.assertEqual(statuses(K.scores(*site_and_fetch(core, files))), [(INCORRECT, SERIOUS)])

    def test_a_wrong_caution_is_serious_and_the_thresholds_are_the_owners(self):
        core, files = F.changed()
        core["senators"][2]["votes"]["caution"] = None          # 80 career votes: red
        core["meta"]["voting_history"]["limited_below"] = 250
        r = K.scores(*site_and_fetch(core, files))
        self.assertEqual(statuses(r), [(INCONSISTENT, SERIOUS), (INCORRECT, SERIOUS)])
        self.assertEqual((K.tier(1), K.tier(99), K.tier(100), K.tier(299), K.tier(300), K.tier(0)),
                         ("very_limited", "very_limited", "limited", "limited", None, None))

    def test_more_votes_counted_since_is_outdated(self):
        core, files = F.changed()
        core["senators"][3]["votes"]["career"] = 850
        r = K.scores(*site_and_fetch(core, files))
        self.assertEqual(statuses(r), [(OUTDATED, MODERATE)])

    def test_this_congress_counts_senate_votes_only_as_the_profile_says(self):
        r = K.scores(*site_and_fetch())       # A000001 has House rows too; 600 Senate votes this Congress is right
        self.assertEqual(r.findings, [])

    def test_a_score_voteview_has_now_published_is_outdated(self):
        core, files = F.changed()
        core["senators"][1]["position"] = None
        self.assertEqual(statuses(K.scores(*site_and_fetch(core, files))), [(OUTDATED, MODERATE)])


class SenateFigures(unittest.TestCase):
    def test_both_figures_are_recomputed(self):
        r = K.senate_figures(*site_and_fetch())
        self.assertEqual((r.checked, r.verified), (2, 2))

    def test_a_wrong_weighted_average_is_caught(self):
        core, files = F.changed()
        core["senate"]["weighted"]["v"] += 0.01
        r = K.senate_figures(*site_and_fetch(core, files))
        self.assertEqual(statuses(r), [(INCORRECT, SERIOUS)])
        self.assertIn(O.CENSUS, r.findings[0].sources)

    def test_an_unscored_senators_share_is_left_out(self):
        core, files = F.changed()
        members = F.members_csv().replace("C000003,0.3,80", "C000003,,80")
        dims = {"A000001": -0.4, "B000002": 0.5, "D000004": -0.2}
        w = {"A000001": 500, "B000002": 500, "D000004": 1500}       # Alaska's 3000 split between its 2 seated senators
        core["senate"]["weighted"]["v"] = sum(w[i] * dims[i] for i in w) / sum(w.values())
        core["senate"]["median"]["v"] = -0.2
        fetch = F.fetcher(core=core, files=files, **{f"{O.VOTEVIEW}/members/HSall_members.csv": members})
        self.assertEqual(K.senate_figures(load(LIVE, fetch), fetch).findings, [])


class FloorVotes(unittest.TestCase):
    def test_an_unexplained_count_difference_is_serious_and_a_disclosed_one_minor(self):
        core, files = F.changed()
        files["votes"][0]["counts"] = {"yea": 2, "nay": 2}
        r = K.floor_votes(*site_and_fetch(core, files))
        self.assertIn((INCORRECT, SERIOUS), statuses(r))
        core["reconcile"]["positions"] = {f"{F.C}-1-1": [{"id": "B000002", "explanation": "Changed by consent.", "source": {"url": "https://www.govinfo.gov/x"}}]}
        r = K.floor_votes(*site_and_fetch(core, files))
        disclosed = [f for f in r.findings if f.status == INCONSISTENT and f.severity == MINOR]
        self.assertEqual(len(disclosed), 1)
        self.assertIn("https://www.govinfo.gov/x", disclosed[0].sources)
        self.assertIn("Changed by consent.", disclosed[0].evidence)

    def test_a_result_that_doesnt_follow_from_the_counts(self):
        core, files = F.changed()
        files["votes"][1]["result"] = "Amendment Agreed to"
        self.assertIn((INCONSISTENT, SERIOUS), statuses(K.floor_votes(*site_and_fetch(core, files))))

    def test_a_date_difference_is_settled_by_the_senates_own_record(self):
        late = F.rollcalls_csv().replace("2025-01-10", "2025-01-11")
        senate = lambda day: {O.senate_vote_url(f"{F.C}-1-2"): f"<roll_call_vote><vote_date>January {day}, 2025,  11:51 PM</vote_date></roll_call_vote>"}
        vv = {f"{O.VOTEVIEW}/rollcalls/S{F.C}_rollcalls.csv": late}
        r = K.floor_votes(*site_and_fetch(**vv, **senate(10)))           # the Senate agrees with the site
        self.assertEqual(r.findings, [])
        self.assertTrue(any("the Senate's own record gives 2025-01-10, as the site does" in n for n in r.notes))
        r = K.floor_votes(*site_and_fetch(**vv, **senate(11)))           # the Senate agrees with Voteview
        self.assertEqual(statuses(r), [(INCORRECT, MODERATE)])
        self.assertEqual(r.findings[0].sources[-1], "https://www.senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_00002.xml")
        r = K.floor_votes(*site_and_fetch(**vv))                         # the Senate's record can't be read
        self.assertEqual(statuses(r), [(INCORRECT, MODERATE)])
        self.assertIn("couldn't be read", r.findings[0].evidence)

    def test_newer_roll_calls_on_voteview_make_the_site_outdated(self):
        extra = F.rollcalls_csv() + f"{F.C},Senate,3,2025-01-11,1,3,50,50,Motion Rejected\n"
        r = K.floor_votes(*site_and_fetch(**{f"{O.VOTEVIEW}/rollcalls/S{F.C}_rollcalls.csv": extra}))
        self.assertEqual(statuses(r), [(OUTDATED, MODERATE)])


class IndividualVotes(unittest.TestCase):
    def test_a_wrong_vote_is_serious(self):
        core, files = F.changed()
        files["positions"][f"{F.C}-1-2"]["B000002"] = "Nay"
        r = K.individual_votes(*site_and_fetch(core, files))
        self.assertEqual(statuses(r), [(INCORRECT, SERIOUS)])
        self.assertEqual((r.findings[0].site_value, r.findings[0].source_value), ("Nay", "Yea"))


class Committees(unittest.TestCase):
    def test_an_extra_member_a_missing_member_and_a_wrong_title(self):
        core, files = F.changed()
        core["committees"][0]["members"] = [{"id": "A000001", "title": None}, {"id": "C000003", "title": None}]
        r = K.committees(*site_and_fetch(core, files))
        self.assertEqual(statuses(r), [(INCONSISTENT, MODERATE), (INCONSISTENT, MODERATE), (INCORRECT, MODERATE), (INCORRECT, MODERATE), (INCORRECT, SERIOUS)])

    def test_votes_only_committees_and_departed_members_are_not_flagged(self):
        cm = {"SSAF": [{"bioguide": "A000001", "title": "Chairman"}, {"bioguide": "B000002"}, {"bioguide": "X000001"}]}
        r = K.committees(*site_and_fetch(**{O.COMMITTEE_MEMBERS: json.dumps(cm)}))
        self.assertEqual(r.findings, [])
        self.assertTrue(any("SLIN" in n for n in r.notes) and any("X000001" in n for n in r.notes))


class Bills(unittest.TestCase):
    def test_the_printed_opening_of_a_title_doesnt_count(self):
        self.assertEqual(K._title("A bill to fund the States."), K._title("To fund the States"))
        self.assertEqual(K._title("A concurrent resolution establishing X"), K._title("Establishing X."))
        self.assertNotEqual(K._title("A bill a bill to fund"), K._title("A bill to fund"))

    def test_a_wrong_sponsor_and_a_newer_official_action(self):
        core, files = F.changed()
        files["bill_details"]["s5"]["sponsor"]["id"] = "B000002"
        files["bill_details"]["s5"]["latest_action"]["date"] = "2025-01-15"
        r = K.bill_status(*site_and_fetch(core, files))
        self.assertEqual(statuses(r), [(OUTDATED, MODERATE), (INCORRECT, SERIOUS)])

    def test_an_unreadable_official_file_is_unable_to_verify(self):
        r = K.bill_status(*site_and_fetch(**{O.billstatus_url(F.C, "s", "5"): None}))
        self.assertEqual(statuses(r), [(UNVERIFIABLE, MINOR)])


class Quotes(unittest.TestCase):
    def test_exact_loose_and_changed_quotes(self):
        r = K.bill_fact_quotes(*site_and_fetch())
        self.assertEqual(r.verified, 2)                       # fact 1 matches across a page marker; fact 2 loosely
        [f] = r.findings
        self.assertEqual((f.status, f.severity), (UNVERIFIABLE, MODERATE))
        self.assertIn('quote has "$9,000,000" where the official text has "$5,000,000"', f.evidence)

    def test_a_fact_about_the_law_without_the_bill_is_checked_against_the_code_before_it(self):
        core, files = F.changed()
        files["bills"][0]["key_facts"]["facts"] = [
            {"id": 1, "claim": "Without S. 5, decisions to release are shielded.", "quote": "the detention or release of any alien", "source": "8 U.S.C. 1226", "side": "fails"},
            {"id": 2, "claim": "With S. 5, ...", "quote": "the detention or release of any alien", "source": "8 U.S.C. 1226", "side": "passes"}]
        now, then = O.text_url("8 U.S.C. 1226", F.C, "s", "5", "es"), O.edition_before(O.text_url("8 U.S.C. 1226", F.C, "s", "5", "es"), F.C)
        self.assertEqual(then, ("https://www.govinfo.gov/link/uscode/8/1226?year=2024&link-type=html", 2024))
        r = K.bill_fact_quotes(*site_and_fetch(core, files, **{now: "<p>regarding the detention of any alien</p>", then[0]: "<p>regarding the detention or release of any alien</p>"}))
        self.assertEqual(r.verified, 1, "only the fact about the law without the bill may match the older Code")
        self.assertEqual([f.claim for f in r.findings], ["With S. 5, ..."])
        self.assertTrue(any("2024" not in n and "before this Congress" in n for n in r.notes))
        self.assertIsNone(O.edition_before(O.text_url("bill", F.C, "s", "5", "es"), F.C))

    def test_unknown_source_forms_are_reported_not_guessed(self):
        core, files = F.changed()
        files["bills"][0]["key_facts"]["facts"][0]["source"] = "Executive Order 1"
        r = K.bill_fact_quotes(*site_and_fetch(core, files))
        self.assertIn((UNVERIFIABLE, MINOR), statuses(r))

    def test_held_explanation_text_on_the_site_is_serious(self):
        core, files = F.changed()
        files["bills"][0]["explanations"] = [{"status": "held", "text": "Draft."}]
        self.assertIn((INCONSISTENT, SERIOUS), statuses(K.bill_fact_quotes(*site_and_fetch(core, files))))

    def test_source_links(self):
        self.assertEqual(O.text_url("31 U.S.C. 1341", F.C, "s", "5", "es"), "https://www.govinfo.gov/link/uscode/31/1341?link-type=html")
        self.assertEqual(O.text_url("42 U.S.C. 1396-1", F.C, "s", "5", "es"), "https://www.govinfo.gov/link/uscode/42/1396-1?link-type=html")
        self.assertEqual(O.text_url("90 FR 15041", F.C, "s", "5", "es"), "https://www.govinfo.gov/link/fr/90/15041?link-type=html")
        self.assertEqual(O.text_url("Public Law 114-92, section 1250", F.C, "s", "5", "es"), "https://www.govinfo.gov/link/plaw/114/public/92?link-type=html")
        self.assertIsNone(O.text_url("Executive Order 1", F.C, "s", "5", "es"))


class Freshness(unittest.TestCase):
    def test_old_files_and_a_stalled_site(self):
        site, fetch = site_and_fetch()
        self.assertEqual(K.freshness(site, fetch, today=date(2026, 12, 12)).findings, [])
        self.assertEqual(statuses(K.freshness(site, fetch, today=date(2026, 12, 30))), [(OUTDATED, MODERATE), (OUTDATED, SERIOUS)])


class Runner(unittest.TestCase):
    def test_an_unreachable_source_means_not_run_with_the_reason(self):
        rep, crashes = run(LIVE, F.fetcher(**{O.COMMITTEE_MEMBERS: None}), ledger=Path("/nonexistent"))
        cov = {c["id"]: c for c in rep["coverage"]}
        self.assertFalse(cov["committees"]["ran"])
        self.assertIn("HTTP 404", cov["committees"]["not_run_reason"])
        self.assertEqual(crashes, [])
        self.assertFalse(cov["ai_claims"]["ran"])
        self.assertTrue(rep["sources"] and all(len(s["sha256"]) == 64 for s in rep["sources"]))

    def test_a_broken_check_is_reported_and_fails_the_job(self):
        core, files = F.changed()
        del core["senate"]
        rep, crashes = run(LIVE, F.fetcher(core=core, files=files), ledger=Path("/nonexistent"))
        self.assertEqual(len(crashes), 1)
        self.assertIn("the check itself failed", {c["id"]: c for c in rep["coverage"]}["senate_figures"]["not_run_reason"])


class Rules(unittest.TestCase):
    def test_every_finding_has_a_source_and_a_real_status(self):
        with self.assertRaises(ValueError):
            Finding(check="x", status="Verified", severity=SERIOUS, claim="c", where="w", sources=["s"], evidence="e", reason="r")
        with self.assertRaises(ValueError):
            Finding(check="x", status=INCORRECT, severity=SERIOUS, claim="c", where="w", sources=[], evidence="e", reason="r")

    def test_the_checker_never_imports_civicalign_or_writes_site_data(self):
        pkg = Path(__file__).resolve().parents[1]
        for p in pkg.glob("*.py"):
            text = p.read_text()
            self.assertIsNone(re.search(r"^\s*(from|import)\s+(civicalign|src)\b", text, re.M), p.name)
            self.assertNotIn("data/legislative", text, p.name)
            if p.name != "report.py":            # the only files the checker writes: its report, and the AI verdict ledger
                self.assertNotIn("write_text", text, p.name)

    def test_the_claim_key_matches_the_sites(self):
        from factcheck.text import claim_key
        self.assertEqual(claim_key("s1", "A claim.", "A quote.", "bill"), "2b579058bd7c76c894fe1aa5f1aa5f84ea091a2104a2d02d46b9f2c4638dfc1b")


if __name__ == "__main__":
    unittest.main()
