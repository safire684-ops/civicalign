"""Official Senate records over the community roster (owner decision, December 13, 2026, Issue #33).

data/legislative/senator_corrections.json holds hand-checked official records: three departed senators' last days
(Alan Armstrong, J.D. Vance and, approved December 17, 2026, Jon Husted) and Kevin Hern's seat on the Health, Education, Labor, and Pensions committee, which
the community roster doesn't list yet. Each names its senate.gov source and check date. The committee entry is used
only while the roster lacks him, and the independent recount applies it by reading the file itself.
"""
import copy
import json
import re
from dataclasses import replace

import pytest

from civicalign import build_site as BS
from civicalign import senate_records as SR
from civicalign.agents import supervisor as S
from civicalign.config import DEFAULT
from civicalign.ideology.store import Table

from test_site import failed

HERN, ARMSTRONG, VANCE, HUSTED = "H001082", "A000383", "V000137", "H001104"
CHECKED = {HUSTED: "2026-12-17"}   # every other entry was checked on December 13, 2026
LAST_CHECK = "2026-12-17"


@pytest.fixture(scope="module")
def record():
    return json.loads(SR.path(DEFAULT).read_text())


@pytest.fixture(scope="module")
def core():
    return BS.assemble()[0]


def write(tmp_path, body) -> object:
    cfg = replace(DEFAULT, ideology_dir=tmp_path / "data" / "ideology")
    SR.path(cfg).parent.mkdir(parents=True, exist_ok=True)
    SR.path(cfg).write_text(json.dumps(body))
    return cfg


# ---- the file itself ----
def test_every_correction_is_officially_sourced_and_dated(record):
    assert SR.load(DEFAULT, LAST_CHECK) is not None
    with pytest.raises(SR.RecordError, match="not in the future"):
        SR.load(DEFAULT, "2026-12-16")       # the day before Husted's entry was checked
    for k, s in record["sources"].items():
        assert re.match(r"https://([a-z]+\.)*senate\.gov/", s["url"]) and s["title"].startswith("U.S. Senate"), k
    entries = list(record["service_end"].items()) + [(sid, r) for ms in record["committee_members"].values() for sid, r in ms.items()]
    assert entries
    for sid, r in entries:
        assert r["verified"] == CHECKED.get(sid, "2026-12-13") and r["official_record"] and all(x in record["sources"] for x in r["sources"])


def test_the_corrections_are_exactly_the_approved_ones(record):
    assert set(record["service_end"]) == {ARMSTRONG, VANCE, HUSTED}
    assert record["service_end"][ARMSTRONG]["term_end"] == "2026-11-30" and record["service_end"][VANCE]["term_end"] == "2025-01-10"
    h = record["service_end"][HUSTED]
    assert (h["term_end"], h["source_had"], h["sources"]) == ("2026-12-15", "2026-11-03", ["oh_senators"])
    assert "Jon Husted (R), Jan. 21, 2025 to Dec. 15, 2026" in h["official_record"]
    assert {(c, s) for c, ms in record["committee_members"].items() for s in ms} == {("SSHR", HERN)}
    h = record["committee_members"]["SSHR"][HERN]
    assert (h["side"], h["rank"], h["title"]) == ("majority", 12, None)


@pytest.mark.parametrize("bad, message", [
    ({"sources": {"x": {"url": "https://example.com/", "title": "t"}}}, "not an official Senate page"),
    ({"service_end": {"X1": {"term_end": "2026-01-01", "sources": ["ok"], "verified": "2999-01-01", "official_record": "r"}}}, "date it was checked"),
    ({"service_end": {"X1": {"term_end": "2026-01-01", "sources": ["nope"], "verified": "2026-12-01", "official_record": "r"}}}, "official sources"),
    ({"service_end": {"X1": {"term_end": "2026-01-01", "sources": ["ok"], "verified": "2026-12-01", "official_record": ""}}}, "official record"),
    ({"service_end": {"X1": {"term_end": "Jan 1", "sources": ["ok"], "verified": "2026-12-01", "official_record": "r"}}}, "YYYY-MM-DD"),
    ({"committee_members": {"SSXX": {"X1": {"name": "n", "side": "both", "rank": 1, "title": None, "sources": ["ok"],
                                            "verified": "2026-12-01", "verified_utc": "2026-12-01T00:00:00Z", "official_record": "r"}}}}, "side"),
])
def test_an_unsourced_or_malformed_entry_is_refused(tmp_path, bad, message):
    body = {"sources": {"ok": {"url": "https://www.senate.gov/x.htm", "title": "U.S. Senate"}}, "service_end": {}, "committee_members": {}}
    body.update(bad)
    with pytest.raises(SR.RecordError, match=message):
        SR.load(write(tmp_path, body), "2026-12-13")


# ---- committee entries apply only while the roster lacks the member ----
def test_a_committee_entry_is_added_only_for_a_seated_senator_the_roster_lacks():
    listed = json.loads(DEFAULT.committees_json.read_text())
    seated = {p["id"]["bioguide"] for p in json.loads(DEFAULT.roster_json.read_text()) if p["terms"][-1]["type"] == "sen"}
    add = SR.committee_additions(DEFAULT, listed, seated, LAST_CHECK)
    assert [m["bioguide"] for m in add.get("SSHR", [])] == [HERN]
    m = add["SSHR"][0]
    assert m["official"]["source_url"].endswith("committee_memberships_SSHR.htm") and m["official"]["retrieved_at"] == "2026-12-13T22:20:00Z"
    caught_up = copy.deepcopy(listed)
    caught_up["SSHR"].append({"bioguide": HERN, "name": "Kevin Hern", "party": "majority", "rank": 12})
    assert SR.committee_additions(DEFAULT, caught_up, seated, LAST_CHECK) == {}, "the roster caught up: the entry retires itself"
    assert SR.committee_additions(DEFAULT, listed, seated - {HERN}, LAST_CHECK) == {}, "never adds someone no longer seated"
    assert any("now lists them" in r for r in SR.retired(DEFAULT, caught_up, seated, {}, LAST_CHECK))


def test_the_committee_record_carries_the_official_source():
    ev = Table(DEFAULT.ideology_dir, "committee_membership_events").current()
    hern = [e for e in ev if e["committee_id"] == "SSHR" and e["bioguide_id"] == HERN]
    assert len(hern) == 1 and hern[0]["event"] == "observed_joined" and hern[0]["source"] == SR.SOURCE_NAME
    assert hern[0]["source_url"] == "https://www.senate.gov/general/committee_membership/committee_memberships_SSHR.htm"
    others = [e for e in ev if e["bioguide_id"] != HERN or e["committee_id"] != "SSHR"]
    assert others and all(e["source"] != SR.SOURCE_NAME for e in others), "every other membership still comes from the roster"


# ---- the built site ----
def test_departed_senators_show_their_official_last_day(core):
    by = {s["id"]: s for s in core["senators"]}
    a, v = by[ARMSTRONG], by[VANCE]
    assert (a["term_end"], a["left_early"], a["seated"]) == ("2026-11-30", False, False)
    assert (v["term_end"], v["left_early"]) == ("2025-01-10", False)
    assert a["term_end_source"]["sources"][0]["url"] == "https://www.senate.gov/states/OK/senators.htm"
    # Husted's entry applies once he has left (Sherrod Brown took the seat on December 15, 2026); while a snapshot still
    # has him seated, his dates come from the current roster as for every seated senator.
    h = by[HUSTED]
    if h["seated"]:
        assert "term_end_source" not in h
    else:
        assert (h["term_end"], h["left_early"]) == ("2026-12-15", False)
        assert h["term_end_source"] == {"verified": "2026-12-17", "sources": [
            {"url": "https://www.senate.gov/states/OH/senators.htm", "title": "U.S. Senate: States in the Senate | Ohio Senators"}]}
    assert all(s["term_end"] != "2026-11-03" for s in core["senators"] if s["id"] == HUSTED)
    assert {s["id"] for s in core["senators"] if "term_end_source" in s} == {ARMSTRONG, VANCE} | ({HUSTED} - {s["id"] for s in core["senators"] if s["seated"]}), \
        "no other senator's dates change"


def test_hern_is_listed_on_the_committee_and_his_profile(core):
    c = next(c for c in core["committees"] if c["code"] == "SSHR")
    assert HERN in [m["id"] for m in c["members"]]
    hern = next(s for s in core["senators"] if s["id"] == HERN)
    assert [x["code"] for x in hern["committees"]] == ["SSHR"]


def test_the_committee_midpoint_is_the_median_of_its_members_including_hern(core):
    """The rule is unchanged (median of the seated members with a score); the corrected list now includes Hern."""
    by = {s["id"]: s for s in core["senators"]}
    c = next(c for c in core["committees"] if c["code"] == "SSHR")
    xs = sorted(by[m["id"]]["position"]["v"] for m in c["members"] if by[m["id"]]["position"])
    n = len(xs)
    assert c["committee_median"]["v"] == pytest.approx(xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2)


def test_the_recount_applies_the_entry_independently_and_catches_a_missing_member(core):
    data = json.loads(DEFAULT.committees_json.read_text())
    seated = S._roster(DEFAULT)
    assert HERN in [m["bioguide"] for m in S._official_committee_members(DEFAULT, data, seated)["SSHR"]]
    assert HERN in S._eb_committees(DEFAULT)["SSHR"]
    assert HERN not in [m["bioguide"] for m in S._official_committee_members(DEFAULT, data, {k: v for k, v in seated.items() if k != HERN})["SSHR"]]


def test_the_health_report_names_the_corrections_in_use():
    from civicalign import health as H
    items = {i["code"]: i for i in H.report()["items"]}
    item = items["senator_corrections"]
    assert item["level"] == "ok" and "Alan Armstrong's last day (2026-11-30)" in item["text"] and "Kevin Hern on the Health, Education, Labor, and Pensions committee" in item["text"] and "SSHR" not in item["text"]


def test_the_midpoint_moved_because_membership_changed_not_any_score(core, record):
    """Every senator's score on the site is Voteview's, and Hern's own score is the one in the member file; the HELP
    midpoint differs from the 22-member median only because Hern is counted."""
    import csv
    raw = {}
    with DEFAULT.members_csv.open() as fh:
        for r in csv.DictReader(fh):
            if r["congress"] == str(DEFAULT.congress) and r["chamber"] == "Senate" and r["nominate_dim1"]:
                raw[r["bioguide_id"]] = float(r["nominate_dim1"])
    by = {s["id"]: s for s in core["senators"]}
    for sid, s in by.items():
        if s["position"]:
            assert s["position"]["v"] == pytest.approx(raw[sid]), sid
    c = next(c for c in core["committees"] if c["code"] == "SSHR")
    others = sorted(by[m["id"]]["position"]["v"] for m in c["members"] if m["id"] != HERN and by[m["id"]]["position"])
    n = len(others)
    without = others[n // 2] if n % 2 else (others[n // 2 - 1] + others[n // 2]) / 2
    assert c["committee_median"]["v"] != pytest.approx(without), "the midpoint moved only by counting Hern"
    assert "membership list was corrected" in record["committee_members"]["SSHR"][HERN]["effect"]
