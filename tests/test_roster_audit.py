"""Who is a current senator, their term dates, and the votes behind each position (audit of 2026-12-11).

Regressions:
  * Kevin Hern, sworn in 2026-11-30 after the legislative export was made, was dropped from the site because he already
    had provisional votes; every daily update from December 2 was refused by the tests and the supervisor.
  * Seated senators' term dates came from the October export, so special-election winners showed the old term.
  * A former senator whose term was cut short showed "last recorded term ended" with a future date.
The tests are written against whatever the current roster says, so they keep working when it changes.
"""
import copy
import csv
import json
import re

import pytest

from civicalign import build_site as BS
from civicalign import legislative as L
from civicalign.agents import supervisor as S
from civicalign.config import DEFAULT

from test_site import TEMPLATE, failed


@pytest.fixture(scope="module")
def core():
    return BS.assemble(DEFAULT)[0]


def roster():
    out = {}
    for p in json.loads(DEFAULT.roster_json.read_text()):
        if p["terms"][-1]["type"] == "sen":
            sen = [t for t in p["terms"] if t["type"] == "sen"]
            out[p["id"]["bioguide"]] = {"since": min(t["start"] for t in sen), "term_start": sen[-1]["start"], "term_end": sen[-1]["end"]}
    return out


def test_every_roster_senator_is_seated_and_no_one_else(core):
    seated = {s["id"] for s in core["senators"] if s["seated"]}
    assert seated == set(roster()) and len(seated) <= 100


def test_a_senator_sworn_in_after_the_export_is_listed_even_with_newer_votes(core):
    in_drop = {s["id"] for s in L.load(DEFAULT)["senators"]}
    later = [s for s in core["senators"] if s["seated"] and s["id"] not in in_drop]
    extra = L.supplement(L.load(DEFAULT), DEFAULT)
    voted = {sid for m in extra["positions"].values() for sid in m}
    for s in later:                                   # e.g. Kevin Hern (R-OK), seated 2026-11-30
        assert s["position"] is None or s["position"]["s"] == "AVAILABLE"
        assert s["tally"] == {k: sum(1 for m in extra["positions"].values() if m.get(s["id"]) == k) for k in ("Yea", "Nay", "Present", "Not Voting")}
    assert all(s["id"] in {x["id"] for x in core["senators"]} for s in later)
    assert {s["id"] for s in later} <= {x["id"] for x in core["senators"]}
    assert not ({i for i in roster() if i not in in_drop and i in voted} - {s["id"] for s in later}), "seated and voting, yet missing"


def test_seated_senators_take_their_term_dates_from_the_current_roster(core):
    r = roster()
    for s in core["senators"]:
        if s["seated"]:
            assert {k: s[k] for k in ("since", "term_start", "term_end")} == r[s["id"]], s["name"]
            assert s["left_early"] is False


def test_a_term_cut_short_is_never_shown_as_ended_in_the_future():
    person = {"terms": [{"start": "2026-03-24", "end": "2027-01-03"}]}
    assert BS.dates(person, None, "2026-12-11") == {"since": "2026-03-24", "term_start": None, "term_end": "2027-01-03", "left_early": True}
    done = {"terms": [{"start": "2003-01-07", "end": "2026-07-11"}]}
    assert BS.dates(done, None, "2026-12-11")["left_early"] is False
    current = {"since": "2025-01-21", "term_start": "2026-11-04", "term_end": "2029-01-03", "how": "special-election"}
    assert BS.dates(person, current, "2026-12-11") == {"since": "2025-01-21", "term_start": "2026-11-04", "term_end": "2029-01-03", "left_early": False}
    body = TEMPLATE[TEMPLATE.index("const termText="):TEMPLATE.index("\n", TEMPLATE.index("const termText="))]
    assert "No longer on the current roster. This term was scheduled to end" in body
    assert "(term dates from the unitedstates/congress-legislators roster)" in body and "official roster" not in body, "the roster file is not an official Senate source"


def test_the_votes_behind_each_position_match_voteview(core):
    counts = {}
    with DEFAULT.members_csv.open() as fh:
        for r in csv.DictReader(fh):
            if r["bioguide_id"] and (r.get("nominate_number_of_votes") or "").strip():
                c = counts.setdefault(r["bioguide_id"], [0, 0])
                c[0] += int(float(r["nominate_number_of_votes"]))
                if r["congress"] == str(DEFAULT.congress) and r["chamber"] == "Senate":
                    c[1] += int(float(r["nominate_number_of_votes"]))
    for s in core["senators"]:
        if s["position"]:
            assert [s["votes"]["career"], s["votes"]["congress"]] == counts[s["id"]], s["name"]
            n = s["votes"]["career"]
            assert s["votes"]["caution"] == ("very_limited" if 1 <= n < 100 else "limited" if 100 <= n < 300 else None), s["name"]
        else:
            assert s["votes"] is None


def test_the_threshold_is_published_and_the_same_everywhere(core):
    assert (BS.VERY_LIMITED_VOTES, BS.LIMITED_VOTES) == (100, 300) == (S.POLICY_VERY_LIMITED_BELOW, S.POLICY_LIMITED_BELOW)
    assert core["meta"]["voting_history"] == {"very_limited_below": 100, "limited_below": 300}
    assert "Very limited voting history — this score may not be reliable yet." in TEMPLATE
    assert "Limited voting history — interpret cautiously." in TEMPLATE
    assert "not a statistical confidence level" in TEMPLATE and "display policy" in TEMPLATE and "don't change any average or calculation" in TEMPLATE


@pytest.mark.parametrize("view", ["async function vSenator(", "async function vCompare(", "async function vCommittees(", "function vSenate("])
def test_the_warning_appears_wherever_a_senator_position_is_drawn(view):
    start = TEMPLATE.index(view)
    nxt = min(i for i in (TEMPLATE.find("\nfunction ", start + 10), TEMPLATE.find("\nasync function ", start + 10)) if i > 0)
    assert "limitedNote(" in TEMPLATE[start:nxt], view


def test_the_list_and_chart_mark_a_caution_in_words_not_only_colour():
    assert '${cautionOf(s)?`, <b>${cautionOf(s).short}</b>`:""}' in TEMPLATE                  # list and state card
    assert '${cautionOf(s)?`, ${cautionOf(s).short}`:""}' in TEMPLATE                          # a bubble's label
    assert '${cautionOf(s)?" is-cau":""}' in TEMPLATE                                          # thermometer and map bubbles
    assert ".molecule.is-cau:not(.is-on) .molecule__body{outline:2px dashed" in TEMPLATE        # a dashed ring, not a colour
    assert ".sgrid a.is-cau .ph,.statecard a.is-cau .ph{outline:2px dashed" in TEMPLATE         # and on the list's photo
    assert 'role="note"><span class="sym" aria-hidden="true">${c.sym}</span><span><b>${c.title}</b>' in TEMPLATE


def test_the_checker_catches_roster_and_vote_mistakes(core):
    assert not failed(S.site_roster_checks(DEFAULT, core), "Site: current senators")
    assert not failed(S.site_roster_checks(DEFAULT, core), "Site: votes behind")
    newest = max((s for s in core["senators"] if s["seated"]), key=lambda s: s["term_start"])
    for change in (lambda c: c["senators"].remove(next(s for s in c["senators"] if s["id"] == newest["id"])),   # a missing senator
                   lambda c: next(s for s in c["senators"] if s["id"] == newest["id"]).update(seated=False),
                   lambda c: next(s for s in c["senators"] if s["seated"]).update(term_end="2026-11-03")):
        bad = copy.deepcopy(core)
        change(bad)
        assert failed(S.site_roster_checks(DEFAULT, bad), "Site: current senators")
    bad = copy.deepcopy(core)
    s = next(x for x in bad["senators"] if x["votes"])
    s["votes"]["caution"] = "very_limited" if s["votes"]["caution"] != "very_limited" else None
    assert failed(S.site_roster_checks(DEFAULT, bad), "Site: votes behind")


def test_the_checker_refuses_a_threshold_that_isnt_the_policy(core):
    bad = copy.deepcopy(core)
    bad["meta"]["voting_history"] = {"very_limited_below": 100, "limited_below": 250}
    assert failed(S.site_roster_checks(DEFAULT, bad), "Site: votes behind")


@pytest.mark.parametrize("n,want", [(1, "very_limited"), (99, "very_limited"), (100, "limited"), (299, "limited"), (300, None), (5005, None), (0, None)])
def test_the_display_tiers_at_their_edges(n, want):
    assert BS.caution(n) == want


def test_the_cautions_change_no_calculation():
    """Display only: the weighting, medians and means never read the voting-history thresholds."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "src" / "civicalign"
    for f in list((root / "ideology").glob("*.py")) + [root / "build_pages.py"]:
        text = f.read_text()
        assert "LIMITED_VOTES" not in text and "caution" not in text and "voting_history" not in text, f.name
