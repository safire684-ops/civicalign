"""A committee the site shows for its verified votes only lists its members.

Engine B follows the 16 standing committees. The Select Committee on Intelligence is on the site because the
legislative drop carries its committee votes, and its page used to say it had no members. Its members now come from
the same verified roster file the standing committees use, with the titles that file gives (Vice Chairman, Ex
Officio), and nothing else is worked out for it: no midpoint, no bill counts, no sponsorship.
"""
import copy
import json
from pathlib import Path

import pytest

from civicalign import build_site as BS
from civicalign.agents import supervisor as S
from civicalign.config import DEFAULT

TEMPLATE = (Path(__file__).resolve().parents[1] / "src" / "civicalign" / "templates" / "site.template.html").read_text()


@pytest.fixture(scope="module")
def core():
    return BS.assemble(DEFAULT)[0]


def votes_only(core):
    return [c for c in core["committees"] if c.get("votes_only")]


def failed(results, name):
    return any(c.name.startswith(name) and not c.ok for c in results)


def test_a_votes_only_committee_lists_the_seated_members_the_roster_file_names(core):
    raw = json.loads(DEFAULT.committees_json.read_text())
    seated = {s["id"] for s in core["senators"] if s["seated"]}
    for c in votes_only(core):
        want = {m["bioguide"]: m.get("title") for m in raw.get(c["code"], []) if m.get("bioguide") in seated}
        assert {m["id"]: m["title"] for m in c["members"]} == want, c["code"]
        assert len({m["id"] for m in c["members"]}) == len(c["members"]), c["code"]
        if want:
            assert c["members_source"] and c["members_checked"], c["code"]
        for k in ("committee_median", "referred", "reported", "sponsorship"):
            assert k not in c, (c["code"], k)


def test_the_intelligence_committee_has_its_members_and_leaders(core):
    c = next((c for c in core["committees"] if c["code"] == "SLIN"), None)
    if c is None:
        pytest.skip("the legislative drop has no Intelligence Committee votes")
    titles = [m["title"] for m in c["members"]]
    assert len(c["members"]) >= 15
    assert titles.count("Chairman") == 1 and titles.count("Vice Chairman") == 1
    assert titles.count("Ex Officio") <= 4


def test_a_member_s_own_page_lists_the_committee_with_the_same_title(core):
    sen = {s["id"]: s for s in core["senators"]}
    for c in votes_only(core):
        for m in c["members"]:
            mine = [x for x in sen[m["id"]]["committees"] if x["code"] == c["code"]]
            assert mine == [{"code": c["code"], "name": c["name"], "title": m["title"]}], (c["code"], m["id"])


def test_the_supervisor_catches_a_changed_member_list_or_an_invented_figure(core):
    raw = S.eb_raw(DEFAULT)
    assert not failed(S.site_core_checks(DEFAULT, raw, core, "NONE"), "Site: committee members")
    i = next((i for i, c in enumerate(core["committees"]) if c.get("votes_only") and c["members"]), None)
    if i is None:
        pytest.skip("no votes-only committee with members")
    changed = copy.deepcopy(core)
    changed["committees"][i]["members"].pop()
    assert failed(S.site_core_checks(DEFAULT, raw, changed, "NONE"), "Site: committee members")
    changed = copy.deepcopy(core)
    changed["committees"][i]["members"][0]["title"] = "Chairman" if changed["committees"][i]["members"][0]["title"] != "Chairman" else None
    assert failed(S.site_core_checks(DEFAULT, raw, changed, "NONE"), "Site: committee members")
    changed = copy.deepcopy(core)
    changed["committees"][i]["committee_median"] = {"v": 0.1}
    assert failed(S.site_core_checks(DEFAULT, raw, changed, "NONE"), "Site: committee members")


def test_the_page_names_every_title_the_roster_uses():
    assert 'const ROLE={"Chairman":"Chair","Ranking Member":"Ranking","Vice Chairman":"Vice Chair","Ex Officio":"Ex officio"}' in TEMPLATE
    assert '<em>${esc(ROLE[m.title]||m.title)}</em>' in TEMPLATE
    assert 'm.title=="Chairman"?"Chair":"Ranking"' not in TEMPLATE      # the old rule called every other title "Ranking"
    assert "https://www.intelligence.senate.gov/about-the-committee/s-res-400/" in TEMPLATE
    assert "this committee isn't in the standing-committee membership data" not in TEMPLATE
