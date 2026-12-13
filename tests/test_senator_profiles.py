"""Senator profiles: officially sourced status labels, and the two vote counts kept apart.

The profile shows two different numbers about a senator's voting:
- the Senate roll calls on this site this Congress (every position, including Present, Not voting and the newer
  provisional roll calls), and
- Voteview's count of the votes behind the voting position (Yes/No only, nearly unanimous roll calls left out,
  across all their time in Congress). The caution thresholds use this one and are unchanged.
"""
import json
import re

import pytest

from civicalign import build_site as BS
from civicalign import legislative as L
from civicalign.config import DEFAULT

from test_site import TEMPLATE
STATUS_FILE = L.root(DEFAULT).parent / "senator_status.json"


def block(name):
    return TEMPLATE[TEMPLATE.index(f"/* {name}:start */"):TEMPLATE.index(f"/* {name}:end */")]


@pytest.fixture(scope="module")
def record():
    return json.loads(STATUS_FILE.read_text())


def test_every_status_record_is_officially_sourced_and_dated(record):
    for k, s in record["sources"].items():
        assert re.match(r"https://([a-z]+\.)*senate\.gov/", s["url"]), k
    assert record["senators"], "the record should not be empty"
    for sid, r in record["senators"].items():
        assert r["status"] in BS.STATUS_KINDS, sid
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["verified"]), sid
        assert r["sources"] and all(x in record["sources"] for x in r["sources"]), sid
        assert r["basis"].strip(), sid
        if r["status"] == "governor_elect":
            assert r["successor"] is None and r["takes_office"] is None, "no successor or date is assumed"


def test_status_is_shown_only_for_a_seated_senator_in_that_state(tmp_path, monkeypatch, record):
    root = tmp_path / "legislative" / "119"
    root.mkdir(parents=True)
    (root.parent / "senator_status.json").write_text(json.dumps(record))
    monkeypatch.setattr(L, "root", lambda cfg=DEFAULT: root)
    seated = {"S001198": {"state": "AK"}, "K000367": {"state": "TN"}}   # second one in the wrong state
    out = BS.senator_status(DEFAULT, seated, "2026-12-13")
    assert set(out) == {"S001198"}
    assert out["S001198"]["status"] == "not_returning" and out["S001198"]["sources"][0]["url"].startswith("https://")


@pytest.mark.parametrize("change,why", [
    (lambda r: r["sources"]["press"].update(url="https://example.com/list"), "not an official Senate page"),
    (lambda r: r["senators"]["S001198"].update(verified="2099-01-01"), "check date"),
    (lambda r: r["senators"]["S001198"].update(status="retiring"), "unknown status"),
    (lambda r: r["senators"]["S001198"].update(sources=[]), "check date"),
])
def test_a_bad_status_record_stops_the_build(tmp_path, monkeypatch, record, change, why):
    bad = json.loads(json.dumps(record))
    change(bad)
    root = tmp_path / "legislative" / "119"
    root.mkdir(parents=True)
    (root.parent / "senator_status.json").write_text(json.dumps(bad))
    monkeypatch.setattr(L, "root", lambda cfg=DEFAULT: root)
    with pytest.raises(BS.BP.BuildError, match=why):
        BS.senator_status(DEFAULT, {"S001198": {"state": "AK"}}, "2026-12-13")


def test_the_page_never_infers_not_returning_from_a_term_end_date():
    b = block("profile")
    assert "s.status" in b and "STATUS[s.status.status]" in b
    # The only path to a "Not returning" label is the hand-entered record.
    for line in b.splitlines():
        if "Not returning" in line:
            assert "term_end" not in line, line
    assert "official roster" not in TEMPLATE, "the roster file is not an official Senate source"


def test_the_two_vote_counts_are_labelled_apart():
    b = block("profile")
    assert "Senate roll calls this Congress" in b and "Votes behind the voting position" in b
    assert "Why this differs from the roll-call total" in b
    assert "only Yes and No votes" in b and "nearly unanimous" in b
    assert "The caution thresholds use Voteview's count." in b
    assert "tally_provisional" in b and "Provisional" in b
    assert "Floor votes this Congress" not in TEMPLATE


def test_thresholds_are_unchanged():
    assert BS.caution(99) == "very_limited" and BS.caution(100) == "limited"
    assert BS.caution(299) == "limited" and BS.caution(300) is None


def test_built_page_counts():
    """Against the current build: provisional counts match the provisional roll calls, and status covers only seated senators."""
    page = DEFAULT.ideology_dir.parents[1] / "demo" / "civicalign.html"
    if not page.exists():
        pytest.skip("no local build")
    h = page.read_text()
    data = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', h, re.S).group(1))
    for s in data["senators"]:
        assert 0 <= s["tally_provisional"] <= sum(s["tally"].values()), s["id"]
        if s["status"]:
            assert s["seated"], s["id"]
        if s["votes"]:
            assert s["votes"]["congress"] <= s["tally"]["Yea"] + s["tally"]["Nay"], s["id"]
