"""A new Congress (January 3, 2027) must not stop the daily update, and must not loosen any integrity check (Issue #34).

The old snapshot check required at least 80 senators with a Voteview score. After January 3 up to a third of the seats
can be new, with no votes yet, and with a vacancy or two the count falls below 80 although nothing is wrong. These pin
the per-senator checks that replaced it (agents/seats.py) and the fixes the changeover rehearsal found
(scripts/rehearse_congress_transition.py): departed senators' past votes are still matched to the official record by
their Senate id, and the data alert names the check that stopped a run.
"""
import importlib.util
import json
from dataclasses import replace
from pathlib import Path

from civicalign.agents import seats as S
from civicalign.config import DEFAULT
from civicalign.explain import bind

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("data_alert_t34", ROOT / "scripts" / "data_alert.py")
ALERT = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ALERT)


def person(b, state="OH", start="2025-01-03", end="2031-01-03", lis=None, end_type=None, earlier=()):
    term = {"type": "sen", "state": state, "start": start, "end": end, "party": "Independent"}
    if end_type:
        term["end-type"] = end_type
    return {"id": {"bioguide": b, **({"lis": lis} if lis else {})}, "name": {"official_full": f"Senator {b}"},
            "terms": [*earlier, term]}


def checks(out):
    return {name: (ok, detail) for name, ok, detail in out}


def by_prefix(out, prefix):
    return next(v for k, v in checks(out).items() if k.startswith(prefix))


# ---- the fixed floor is gone; nothing replaced it with a looser count ----
def test_the_80_senator_floor_is_gone_and_no_other_fixed_score_count_replaces_it():
    text = (ROOT / "src/civicalign/agents/verify.py").read_text()
    assert "80 <= len(scores)" not in text and "plausible number of senators carry a score" not in text
    assert "seats.vote_checks" in text and "seats.roster_checks" in text


def test_continuous_service_joins_back_to_back_senate_terms_only():
    p = person("A000001", start="2027-01-03", end="2033-01-03", earlier=[{"type": "sen", "state": "OH", "start": "2021-01-03", "end": "2027-01-03"}])
    assert S.service_start(p) == "2021-01-03"
    house = person("A000002", start="2026-11-30", end="2027-01-03", earlier=[{"type": "rep", "state": "OK", "start": "2025-01-03", "end": "2026-11-30"}])
    assert S.service_start(house) == "2026-11-30", "House service doesn't count toward Senate votes"


# ---- votes: new senators are allowed; missing votes and broken files are not ----
DATES = {n: f"2026-12-{n:02d}" for n in range(1, 31)} | {n: "2027-01-06" for n in range(31, 41)}


def vote_out(seated, scores, per_senator, dates=DATES, per_roll=None, min_votes=30):
    per_roll = per_roll or {n: 99 for n in dates}
    return S.vote_checks(seated, scores, dates, per_roll, per_senator, min_votes)


def test_a_new_senator_with_no_votes_is_allowed_and_reported():
    seated = {"A000001": person("A000001"), "Z000001": person("Z000001", start="2027-01-03", end="2033-01-03")}
    out = vote_out(seated, {"A000001"}, {"A000001": set(DATES), "Z000001": set(range(31, 41))})
    assert all(ok for _, ok, _ in out), out
    assert "new: 1 ['Z000001']" in by_prefix(out, "unscored senators are new")[1]


def test_a_new_senator_missing_from_a_roll_call_held_after_they_took_their_seat_stops_the_run():
    seated = {"Z000001": person("Z000001", start="2027-01-03", end="2033-01-03")}
    ok, detail = by_prefix(vote_out(seated, set(), {"Z000001": set(range(31, 40))}), "every seated senator has a vote")
    assert not ok and "Z000001 (1 of 10)" in detail


def test_a_continuing_senator_missing_one_vote_stops_the_run():
    seated = {"A000001": person("A000001")}
    ok, detail = by_prefix(vote_out(seated, {"A000001"}, {"A000001": set(DATES) - {7}}), "every seated senator has a vote")
    assert not ok and "A000001 (1 of 40)" in detail


def test_a_full_record_without_a_score_is_tolerated_briefly_then_stops_the_run():
    full = {f"A00000{i}": person(f"A00000{i}") for i in range(1, 4)}
    rec = {b: set(DATES) for b in full}
    assert by_prefix(vote_out(dict(list(full.items())[:2]), set(), rec), "unscored senators are new")[0]
    ok, detail = by_prefix(vote_out(full, set(), rec), "unscored senators are new")
    assert not ok and "awaiting an estimate: 3" in detail


def test_a_gap_in_roll_call_numbers_or_a_thin_roll_call_stops_the_run():
    gap = {n: d for n, d in DATES.items() if n != 12}
    assert not by_prefix(vote_out({}, set(), {}, dates=gap), "roll-call numbers run without gaps")[0]
    thin = {n: 99 for n in DATES} | {12: 60}
    ok, detail = by_prefix(vote_out({}, set(), {}, per_roll=thin), "every roll call records at least")
    assert not ok and "(12, 60)" in detail


# ---- roster dates: a stale source or an early successor stops the run ----
def test_a_roster_still_showing_ended_terms_stops_the_run():
    out = S.roster_checks({"A000001": person("A000001", end="2027-01-03")}, "2027-01-04", None, [])
    ok, detail = by_prefix(out, "no seated senator's term has already ended")
    assert not ok and "A000001 (2027-01-03)" in detail
    assert by_prefix(S.roster_checks({"A000001": person("A000001", end="2027-01-03")}, "2027-01-03", None, []),
                     "no seated senator's term has already ended")[0], "a term ending today still covers today"


def test_a_special_election_term_past_its_estimated_end_is_reported_not_fatal():
    out = S.roster_checks({"H000001": person("H000001", start="2025-01-21", end="2026-12-15", end_type="special-election")}, "2026-12-20", None, [])
    ok, detail = by_prefix(out, "no seated senator's term has already ended")
    assert ok and "H000001 (recorded to 2026-12-15)" in detail


def test_someone_listed_before_taking_office_stops_the_run_but_a_reelected_senator_does_not():
    early = person("Z000001", start="2027-01-03", end="2033-01-03")
    assert not by_prefix(S.roster_checks({"Z000001": early}, "2026-12-31", None, []), "no one is listed as seated before")[0]
    reelected = person("A000001", start="2027-01-03", end="2033-01-03", earlier=[{"type": "sen", "state": "OH", "start": "2021-01-03", "end": "2027-01-03"}])
    assert by_prefix(S.roster_checks({"A000001": reelected}, "2026-12-31", None, []), "no one is listed as seated before")[0]


# ---- departures: scheduled ends pass; early ones need an official record ----
ACCEPTED = {"A000001": {"state": "OH", "term_start": "2021-01-03", "term_end": "2027-01-03", "name": "A", "lis": "S1"},
            "B000001": {"state": "MN", "term_start": "2025-01-03", "term_end": "2031-01-03", "name": "B", "lis": "S2"}}


def test_a_senator_whose_term_ended_may_leave_without_a_record():
    seated = {"B000001": person("B000001", state="MN")}
    ok, detail = by_prefix(S.roster_checks(seated, "2027-01-03", ACCEPTED, []), "senators who left before their term ended")
    assert ok and "1 at the end of their term" in detail


def test_a_senator_leaving_mid_term_needs_an_official_record():
    seated = {"A000001": person("A000001", end="2027-01-03")}
    ok, detail = by_prefix(S.roster_checks(seated, "2026-12-20", ACCEPTED, []), "senators who left before their term ended")
    assert not ok and "B000001 (B, MN, term to 2031-01-03)" in detail
    record = {"bioguide": "B000001", "official_source": "https://www.senate.gov/x", "confirmed_by": "owner"}
    assert by_prefix(S.roster_checks(seated, "2026-12-20", ACCEPTED, [record]), "senators who left before their term ended")[0]
    for weak in ({**record, "official_source": "a news report"}, {**record, "confirmed_by": ""}):
        assert not by_prefix(S.roster_checks(seated, "2026-12-20", ACCEPTED, [weak]), "senators who left before their term ended")[0], weak


def test_identity_checks_on_continuing_and_new_senators():
    moved = {"A000001": person("A000001", state="KY", end="2027-01-03"), "B000001": person("B000001", state="MN")}
    assert not by_prefix(S.roster_checks(moved, "2026-12-20", ACCEPTED, []), "continuing senators keep their state")[0]
    odd = {**{b: person(b, state=ACCEPTED[b]["state"], end=ACCEPTED[b]["term_end"]) for b in ACCEPTED}, "bogus": person("bogus")}
    assert not by_prefix(S.roster_checks(odd, "2026-12-20", ACCEPTED, []), "new senators have a Bioguide id")[0]


def test_the_accepted_roster_keeps_departed_senators_ids_and_drops_returning_ones():
    first = S.accepted_record({"A000001": person("A000001", lis="S1"), "B000001": person("B000001", lis="S2")}, None)
    assert first["former"] == {}
    second = S.accepted_record({"B000001": person("B000001", lis="S2")}, first)
    assert second["former"]["A000001"]["lis"] == "S1"
    third = S.accepted_record({"B000001": person("B000001", lis="S2")}, second)
    assert "A000001" in third["former"], "a departed senator's id is kept for good"
    back = S.accepted_record({"A000001": person("A000001", lis="S1"), "B000001": person("B000001", lis="S2")}, third)
    assert back["former"] == {}


# ---- departed senators' past votes are still matched by their Senate id ----
def test_departed_senators_lis_ids_come_from_the_accepted_roster_and_never_override_current_ones(tmp_path):
    (tmp_path / "raw").mkdir()
    (tmp_path / "legislative").mkdir()
    cfg = replace(DEFAULT, raw_dir=tmp_path / "raw")
    (tmp_path / "raw" / "legislators-current.json").write_text(json.dumps([person("C000001", lis="S3")]))
    assert bind.lis_to_bioguide(cfg) == {"S3": "C000001"}
    (tmp_path / "legislative" / "roster_accepted.json").write_text(json.dumps({"seated": {}, "former": {
        "A000001": {"lis": "S1"}, "X000001": {"lis": "S3"}, "D000001": {"lis": "S9"}, "E000001": {"lis": "S9"}, "C000001": {"lis": "S7"}}}))
    assert bind.lis_to_bioguide(cfg) == {"S3": "C000001", "S1": "A000001"}, "current ids win; an id claimed twice stays unmapped"


# ---- a stopped run says why ----
def test_the_data_alert_names_the_failed_snapshot_check():
    found = ALERT.problems("failure", None, [{"check": "every seated senator has a vote recorded", "detail": "votes missing for ['X']"}])
    assert found[0].startswith("The daily update ended with status: failure")
    assert "Snapshot check failed: every seated senator has a vote recorded: votes missing for ['X']" in found
    assert ALERT.problems("success", None, [{"check": "stale", "detail": "from an earlier run"}]) == []


def test_every_departure_record_names_an_official_source_and_who_confirmed_it():
    body = json.loads((ROOT / "data" / "legislative" / "roster_departures.json").read_text())
    assert "official source" in body["note"] and "never from news reports" in body["note"]
    for d in body["departures"]:
        assert S.BIOGUIDE.match(d["bioguide"]) and d["left_on"] and d["confirmed_by"], d
        assert d["official_source"].startswith("https://"), d
