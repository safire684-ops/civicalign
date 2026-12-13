"""Regression tests for two problems the first full AI review missed (December 12, 2026), both found by the
independent spot-check of facts the two AI reviews had marked Verified, and for the owner's rule on short
definitions. The official texts are real excerpts (see regression_texts.py); Claude is replaced by a stand-in, so
these tests show what the program now gives the AI and how it decides the verdict from the AI's answers."""
import html
import json
import tempfile
import unittest
from pathlib import Path

from factcheck import ai
from factcheck import evidence as E
from factcheck import official as O
from factcheck.model import MATERIAL_OMISSION, MINOR_OMISSION, UNVERIFIABLE, VERIFIED, INCORRECT
from factcheck.site import LIVE, load
from factcheck.tests import fixtures as F
from factcheck.tests import regression_texts as R
from factcheck.text import Text, normal

USC = "https://www.govinfo.gov/link/uscode/52/{}?year=2024&link-type=html"
pre = lambda text: f"<html><pre>{html.escape(text)}</pre></html>"

S1383 = {"id": "s1383", "label": "S. 1383", "type": "s", "number": "1383", "title": "SAVE Act", "text_version": "eah", "explanations": [],
         "key_facts": {"text_version": "eah", "facts": [
             {"id": 14, "part": "Sec. 3", "side": "passes", "must_say": False, "source": "bill",
              "claim": "S. 1383's mail-ballot ID rule does not apply to absent members of the military (absent uniformed services voters) "
                       "or to voters with a federal right to vote other than in person because of age or disability.",
              "quote": "Subparagraph (A) does not apply with respect to a ballot provided by— (i)an absent uniformed services voter, as defined "
                       "in section 107(1) of the Uniformed and Overseas Citizens Absentee Voting Act (52 U.S.C. 20310(1)); or(ii)an individual "
                       "provided the right to vote otherwise than in person under section 3(b)(2)(B)(ii) of the Voting Accessibility for the "
                       "Elderly and Handicapped Act"},
             {"id": 17, "part": "Sec. 2", "side": "passes", "must_say": False, "source": "bill",
              "claim": "S. 1383's proof-of-citizenship rules for registering to vote do not apply to absent uniformed services voters, such "
                       "as members of the military voting away from home.", "quote": "not in this excerpt"}]}}
S4668 = {"id": "s4668", "label": "S. 4668", "type": "s", "number": "4668", "title": "College sports", "text_version": "rs", "explanations": [],
         "key_facts": {"text_version": "rs", "facts": [
             {"id": 1, "part": "Sec. 101", "side": "passes", "must_say": True, "source": "bill",
              "claim": "Except as S. 4668 allows, colleges, conferences, and athletic associations may not stop a college athlete or recruit "
                       "from marketing or earning money from the commercial use of their name, image, or likeness, or from signing a deal to do so.",
              "quote": "an institution, conference, intercollegiate athletic association, or any representative of such an entity may not"},
             {"id": 3, "part": "Sec. 101", "side": "passes", "must_say": False, "source": "bill",
              "claim": "Under S. 4668, a college may bar an athlete from playing if the athlete's name, image, and likeness deal breaks the "
                       "college's code of conduct that applies to all its students.",
              "quote": "An institution may restrict the eligibility for intercollegiate athletic competition of a student athlete or prospective "
                       "student athlete who enters into a name, image, and likeness agreement that violates the code of student conduct"},
             {"id": 9, "part": "Sec. 101", "side": "passes", "must_say": False, "source": "bill",
              "claim": "Under S. 4668, colleges, conferences, and athletic associations also may not bar a college athlete or recruit from "
                       "playing because the athlete signed a name, image, and likeness deal or earned money from their name, image, or likeness.",
              "quote": "restrict the eligibility for intercollegiate athletic competition for a student athlete or prospective student athlete on "
                       "the basis of the student athlete or prospective student athlete entering into a name, image, and likeness agreement or "
                       "marketing or earning compensation for the value of their name, image, or likeness"}]}}


def statement(text, finding, evidence, source="S1", kind="legislative", significance="", omitted=""):
    return {"statement": text, "kind": kind, "finding": finding, "source": source, "evidence": evidence, "problem": "",
            "significance": significance, "covered_by": "", "covered_words": "", "omitted": omitted}


class Regressions(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "ai_verdicts.jsonl"
        self.prompts = []

    def run_check(self, bill, fact, pages, answer):
        fetch = F.fetcher(**pages)
        site = load(LIVE, fetch)
        keys = {c["key"] for c in ai.claims(site, [bill]) if c["id"] == fact}

        def fake(prompt, model=None, system=None, schema=None):
            self.prompts.append(prompt)
            return [answer]
        ai.check(site, fetch, path=self.tmp, log=lambda *_: None, bills=[bill], keys=keys, ask=fake)
        return [json.loads(x) for x in self.tmp.read_text().splitlines()][-1]

    # S. 1383 fact 14: "voters with a federal right to vote other than in person because of age or disability"
    def s1383_pages(self):
        return {O.text_url("bill", F.C, "s", "1383", "eah"): pre(R.S1383_SEC3),
                USC.format("20102"): pre(R.USC_52_20102), USC.format("20310"): pre(R.USC_52_20310)}

    def test_s1383_f14_the_law_the_bill_only_refers_to_is_now_in_the_evidence(self):
        answer = {"id": 1, "summary": "", "statements": [
            statement("The mail-ballot ID rule doesn't apply to absent uniformed services voters.", "supported",
                      "Subparagraph (A) does not apply with respect to a ballot provided by")], "qualifiers": []}
        self.run_check(S1383, 14, self.s1383_pages(), answer)
        prompt = self.prompts[0]
        self.assertIn("52 U.S.C. 20102 as it stood before this Congress (2024 edition): a law the claim's text refers to without "
                      "changing it, at (b)(2)(B)(ii)", prompt)
        self.assertIn("any handicapped or elderly voter assigned to an inaccessible polling place, upon advance request", prompt,
                      "the AI now sees who that federal right actually covers")
        self.assertIn("52 U.S.C. 20310 as it stood before this Congress", prompt, "and who counts as an absent uniformed services voter")
        self.assertIn("check it against that law's own words", ai.SYSTEM)

    def test_s1383_f14_the_overstatement_can_now_be_shown_and_could_not_before(self):
        answer = {"id": 1, "summary": "The second exception is described too broadly.", "statements": [
            statement("The ID rule doesn't apply to absent uniformed services voters.", "supported",
                      "Subparagraph (A) does not apply with respect to a ballot provided by"),
            {**statement("It doesn't apply to voters with a federal right to vote other than in person because of age or disability.",
                         "contradicted", "any handicapped or elderly voter assigned to an inaccessible polling place, upon advance request of such voter",
                         source="S2", significance="The right covers only elderly or disabled voters assigned to an inaccessible polling place who ask in advance."),
             "problem": "overstated"}],
            "qualifiers": [{"id": q, "handling": "not_material", "claim_words": "", "covered_by": "", "covered_words": "",
                            "significance": "It is the rule the exceptions are from, or a different subsection."} for q in ("Q1", "Q2", "Q3")]}
        row = self.run_check(S1383, 14, self.s1383_pages(), answer)
        self.assertEqual(row["status"], INCORRECT)
        self.assertIn("assigned to an inaccessible polling place", row["evidence"])
        self.assertIn(("referenced", USC.format("20102")), [(s["role"], s["url"]) for s in row["sources"]])
        # Before this change the referenced law wasn't fetched: the same answer had no evidence to stand on.
        old_sources = [{"label": "S1", "title": "", "url": "", "role": "bill", "text": R.S1383_SEC3}]
        self.assertEqual(ai.combine(answer["statements"][1:], old_sources)[0], UNVERIFIABLE)

    # S. 4668 fact 9: drops "Except as provided in this title"
    def s4668_pages(self):
        return {O.text_url("bill", F.C, "s", "4668", "rs"): pre(R.S4668_SEC101)}

    def all_supported(self, qualifiers):
        return {"id": 1, "summary": "", "qualifiers": qualifiers, "statements": [
            statement("Colleges, conferences and associations may not bar an athlete from playing because of a name, image, and "
                      "likeness deal.", "supported", "restrict the eligibility for intercollegiate athletic competition")]}

    def test_s4668_f9_the_dropped_except_as_provided_is_found_and_must_be_answered(self):
        row = self.run_check(S4668, 9, self.s4668_pages(), self.all_supported([]))     # what the first review did
        self.assertIn('[Q1] "Except as provided in this title, an institution, conference', self.prompts[0])
        self.assertEqual(row["status"], UNVERIFIABLE, "a claim can no longer be Verified while a qualifier goes unanswered")
        self.assertIn("didn't show how the claim handles them", row["reason"])

    def test_s4668_f9_an_omitted_exception_is_a_material_omission_with_its_evidence(self):
        q1 = {"id": "Q1", "handling": "material_omission", "claim_words": "", "covered_by": "", "covered_words": "",
              "significance": "The bill lets a college bar an athlete whose deal breaks its code of conduct or uses its logo without consent."}
        q2 = {"id": "Q2", "handling": "not_material", "claim_words": "", "covered_by": "", "covered_words": "",
              "significance": "It governs grants-in-aid in paragraph (C), not eligibility to play."}
        row = self.run_check(S4668, 9, self.s4668_pages(), self.all_supported([q1, q2]))
        self.assertEqual(row["status"], MATERIAL_OMISSION)
        self.assertIn("[S1] Except as provided in this title", row["evidence"])
        self.assertIn("Qualifier checked - not material to this claim", row["reason"])

    def test_s4668_a_qualifier_counts_as_reflected_only_with_the_claims_own_words(self):
        fake = {"id": "Q1", "handling": "reflected", "claim_words": "except as this Act provides", "significance": "", "covered_by": "", "covered_words": ""}
        q2 = {"id": "Q2", "handling": "not_material", "claim_words": "", "covered_by": "", "covered_words": "", "significance": "Different paragraph."}
        self.assertEqual(self.run_check(S4668, 9, self.s4668_pages(), self.all_supported([fake, q2]))["status"], UNVERIFIABLE)
        # Fact 1 says "Except as S. 4668 allows", so the program doesn't ask about that qualifier at all.
        t = Text(R.S4668_SEC101)
        f1 = S4668["key_facts"]["facts"][0]
        at = t.find(f1["quote"])[0]
        self.assertNotIn("Except as provided in this title", [q["words"][:32] for q in E.qualifiers(t, at, at + len(normal(f1["quote"])), f1["claim"])])

    # The owner's rule (2026-12-12): a short accurate definition isn't a Material Omission for leaving out background.
    def test_a_concise_definition_missing_only_optional_background_is_not_a_material_omission(self):
        src = [{"label": "S1", "title": "", "url": "", "role": "bill",
                "text": "Congress declares that this resolution is the concurrent resolution on the budget for fiscal year 2025. "
                        "The fiscal year of the Treasury begins on October 1 of each year and ends on September 30 of the following year."}]
        main = statement("H.Con.Res. 14 is the budget resolution for fiscal year 2025.", "supported", "the concurrent resolution on the budget for fiscal year 2025")
        gloss = lambda omitted, kind="background": statement("A fiscal year is the federal budget year.", "material_omission",
                                                             "begins on October 1 of each year", kind=kind, omitted=omitted,
                                                             significance="It doesn't give the October 1 to September 30 dates.")
        status, st = ai.combine([main, gloss("optional_background")], src)
        self.assertEqual(status, VERIFIED)
        self.assertEqual(st[1]["label"], "Background - accurate concise definition (optional detail left out)")
        self.assertEqual(ai.combine([main, gloss("necessary_condition")], src)[0], MATERIAL_OMISSION, "a necessary condition still counts")
        self.assertEqual(ai.combine([main, gloss("")], src)[0], MATERIAL_OMISSION, "unsaid: the omission stands as given")
        self.assertEqual(ai.combine([main, gloss("optional_background", kind="legislative")], src)[0], MINOR_OMISSION)
        self.assertIn("optional_background", json.dumps(ai.SCHEMA))
        self.assertIn("optional_background", json.dumps(ai.DEFINE_SCHEMA))
        system = " ".join(ai.SYSTEM.split())
        self.assertIn("Leaving out optional background is never a material omission", system)
        self.assertIn("every exception, condition or limit that the bill or law itself attaches to the rule a statement describes must be "
                      "examined as a necessary condition", system)
        self.assertIn("do not treat every missing exception as material", system)
        self.assertIn("accurately and clearly explains every relevant omitted condition", system)
        self.assertIn("Partial coverage is not enough", system)
        # Owner's clarification (2026-12-12): a missing exception examined as a necessary condition can still be minor.
        minor = statement("The rule covers every State.", "minor_omission", "begins on October 1 of each year", omitted="necessary_condition",
                          significance="A narrow exception that changes little.")
        self.assertEqual(ai.combine([main, minor], src)[0], MINOR_OMISSION)

    def test_the_definition_check_applies_the_same_rule(self):
        bg = {"statement": "A fiscal year is the federal budget year.", "kind": "background", "term": "fiscal year", "finding": "not_in_sources",
              "source": "", "evidence": "", "where_defined": ["31 U.S.C. 1102"]}
        legit = statement("Each State gets $5.", "supported", "Each State gets $5")
        src = [{"label": "S1", "title": "", "url": "", "role": "bill", "text": "Each State gets $5."}]
        page = Text("The fiscal year of the Treasury begins on October 1 of each year and ends on September 30 of the following year.")
        answer = {"id": 1, "finding": "material_omission", "source": "D1", "evidence": "begins on October 1",
                  "significance": "No dates.", "omitted": "optional_background"}
        _, sts = ai.combine([legit, bg], src)
        sent = []
        defs = ai.check_background(sts, lambda u: page, lambda prompt, **k: sent.append(prompt) or [answer], None,
                                   "H.Con.Res. 14 is the budget resolution for fiscal year 2025 (a fiscal year is the federal budget year).")
        self.assertIn("Claim it appears in: H.Con.Res. 14 is the budget resolution", sent[0], "judged by the claim it serves")
        self.assertIn("needs no dates in a claim that only names a fiscal year", " ".join(ai.DEFINE_SYSTEM.split()))
        status, sts = ai.combine(sts, src + defs)
        self.assertEqual(status, VERIFIED)
        self.assertEqual(sts[1]["label"], "Background - verified by an official definition (optional detail left out)")

    def test_referenced_laws_qualifiers_and_subsections(self):
        text = ("(a) Section 5 of the Act (8 U.S.C. 1226) is amended. The right under section 3 of the Act (52 U.S.C. 20102(b)(2)) "
                "applies, see 50 U.S.C. 1541 note, and 52 U.S.C. 20310(1).")
        quote_at = text.index("The right")
        self.assertEqual(E.referenced_laws(text, quote_at, quote_at + 60, exclude={("8", "1226")}),
                         [("52", "20102", "(b)(2)"), ("52", "20310", "(1)")], "laws a bill amends and uncodified notes are left out")
        long_law = Text("(a) In general. " + "x " * 4000 + "see subsection (b) of this. (b) Exception. Applies only to A. " + "y " * 3000)
        self.assertTrue(E.subsection_excerpt(long_law, "(b)")[500:].startswith("(b) Exception."), "a cross-reference isn't the subsection")
        t = Text("SEC. 1. OTHER. Unless the Secretary agrees, nothing. SEC. 2. RULE. (a) Subject to subsection (c), each State shall pay $5 to "
                 "each county. (b) Other.")
        at = t.find("each State shall pay $5")[0]
        found = [q["words"] for q in E.qualifiers(t, at, at + 30, "Each State must pay $5 to each county.")]
        self.assertEqual(found, ["Subject to subsection (c), each State shall pay $5 to each county"], "only within the quote's own section")
        self.assertEqual(E.qualifiers(t, at, at + 30, "Subject to limits, each State must pay $5."), [], "a claim that says it is left alone")
        self.assertIn("referenced", E.EXISTING_ROLES)
        self.assertEqual(ai.PROMPT_VERSION, "fc-facts-9")


if __name__ == "__main__":
    unittest.main()
