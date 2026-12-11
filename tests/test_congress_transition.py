"""A roster change (such as the 120th Congress on January 3, 2027) must not stop automatic updates or mislabel anyone.

Found by rehearsing the changeover (scripts/rehearse_congress_transition.py): every gate assumed exactly 100 seated
senators; a newly sworn senator with no Voteview record got an empty position the page drew as a number; committees
listed departed members; and a test encoded an undocumented weighting rule. These pin the fixes.
"""
import csv
import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from civicalign import build_site as BS
from civicalign import health as H
from civicalign.agents import verify as V
from civicalign.config import DEFAULT
from civicalign.sources import rosters

from test_site import TEMPLATE

NODE = shutil.which("node")
SCRIPT = TEMPLATE[TEMPLATE.rindex("<script>") + 8:TEMPLATE.rindex("</script>")]


@pytest.fixture(scope="module")
def core():
    return BS.assemble(DEFAULT)[0]


# ---- vacancies are allowed everywhere a roster is checked ----
def test_no_gate_requires_exactly_100_senators():
    for path in ("src/civicalign/agents/sources.py", "src/civicalign/agents/verify.py", "src/civicalign/agents/supervisor.py"):
        text = (Path(__file__).resolve().parent.parent / path).read_text()
        assert "!= 100" not in text and "== 100" not in text, path
    assert "senate_fill_problem" in (Path(__file__).resolve().parent.parent / "src/civicalign/agents/sources.py").read_text()


def write_roster(tmp: Path, states: list[str]) -> Path:
    people = [{"id": {"bioguide": f"X{i:06d}"}, "name": {"last": f"S{i}"}, "terms": [{"type": "sen", "state": st, "start": "2025-01-03", "end": "2031-01-03"}]}
              for i, st in enumerate(states)]
    p = tmp / "legislators-current.json"
    p.write_text(json.dumps(people))
    return p


def test_the_download_check_accepts_a_vacancy_and_refuses_a_broken_roster(tmp_path):
    from civicalign.agents import sources
    full = [st for st in [f"S{i:02d}" for i in range(50)] for _ in range(2)]
    assert sources._roster(write_roster(tmp_path, full[1:])) is None, "one vacant seat"
    assert sources._roster(write_roster(tmp_path, full[:50]))            # half a Senate: a truncated file


def test_vacancies_and_stale_committee_lists_are_reported_not_fatal(tmp_path):
    full = [st for st in [f"S{i:02d}" for i in range(50)] for _ in range(2)]
    write_roster(tmp_path, full[1:])
    (tmp_path / "committee-membership-current.json").write_text(json.dumps({"SSAF": [{"bioguide": "X000001"}, {"bioguide": "GONE001"}],
                                                                             "HSAG": [{"bioguide": "HOUSE01"}]}))
    cfg = replace(DEFAULT, raw_dir=tmp_path)
    items = {code: (level, text) for level, code, text in H.roster_items(cfg)}
    assert items["senate_vacancies"] == ("warn", "1 Senate seat is vacant on the current roster: S00.")
    assert items["committees_stale"][0] == "warn" and "name 1 senator no longer seated" in items["committees_stale"][1], "House members aren't counted"


def test_departed_senators_on_committee_lists_are_tolerated_but_strangers_are_not():
    assert V.committee_strangers({"seated", "former"}, {"seated"}, {"former"}) == []
    assert V.committee_strangers({"seated", "nobody"}, {"seated"}, {"former"}) == ["nobody"]


# ---- committees show seated members only; history stays ----
def test_committees_list_only_seated_senators(core):
    seated = {s["id"] for s in core["senators"] if s["seated"]}
    for c in core["committees"]:
        assert {m["id"] for m in c["members"]} <= seated, c["code"]
    former = [s for s in core["senators"] if not s["seated"]]
    assert former and all(s["tally"]["Yea"] + s["tally"]["Nay"] > 0 for s in former), "former senators keep their votes"


# ---- a senator with no Voteview score ----
def test_an_unscored_senator_has_no_position_never_an_empty_one(core):
    with DEFAULT.members_csv.open() as fh:
        scored = {r["bioguide_id"] for r in csv.DictReader(fh)
                  if r["chamber"] == "Senate" and r["congress"] == str(DEFAULT.congress) and r["nominate_dim1"].strip()}
    for s in core["senators"]:
        if s["seated"] and s["id"] not in scored:
            assert s["position"] is None and s["votes"] is None, s["name"]
        if s["position"] is not None:
            assert s["position"]["s"] == "AVAILABLE" and s["position"]["p1"] not in (None, "")


def test_not_enough_voting_data_is_said_everywhere_a_position_would_be():
    assert 'const NOSCORE="Not enough voting data"' in SCRIPT
    for where, marker in (("async function vSenator(", "Voteview hasn't published a position"), ("async function vCompare(", ":NOSCORE}"),
                          ("async function vCommittees(", "${NOSCORE}.</p>"), ("function vSenate(", "no circle for them on the chart yet"),
                          ("function vSenators(", 'opt("none",NOSCORE')):
        start = SCRIPT.index(where)
        assert marker in SCRIPT[start:start + 9000], where
    assert "Position: ${NOSCORE.toLowerCase()}" in SCRIPT


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_the_list_graph_and_sorting_cope_with_missing_scores():
    lists = SCRIPT[SCRIPT.index("/* lists:start"):SCRIPT.index("/* lists:end */")]
    line = SCRIPT[SCRIPT.index("/* posline:start"):SCRIPT.index("/* posline:end */")]
    esc = re.search(r"const esc=.*?;\n", SCRIPT).group(0)
    people = [{"id": "A", "name": "A", "last": "A", "state": "AA", "state_name": "Alpha", "party": "D", "seated": True, "region": "West", "committees": [], "position": {"v": -0.4}},
              {"id": "B", "name": "B", "last": "B", "state": "BB", "state_name": "Beta", "party": "R", "seated": True, "region": "West", "committees": [], "position": None},
              {"id": "C", "name": "C", "last": "C", "state": "CC", "state_name": "Gamma", "party": "R", "seated": True, "region": "West", "committees": [], "position": {"v": 0.5}}]
    code = esc + 'const NOSCORE="Not enough voting data";' + lists + line + f"""
const P={json.dumps(people)};
const ids=f=>senatorList(P,f).map(s=>s.id);
console.log(JSON.stringify({{lib:ids({{sort:"liberal"}}),con:ids({{sort:"conservative"}}),none:ids({{position:"none"}}),band:ids({{position:"20-40"}}),
  side:ids({{position:"liberal"}}),graph:posLine(null,{{refs:[{{kind:"senate",v:"66.0"}}]}})}}))"""
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(code)
        out = json.loads(subprocess.run([NODE, str(f)], capture_output=True, text=True, check=True).stdout)
    assert out["lib"] == ["A", "C", "B"] and out["con"] == ["C", "A", "B"], "no score sorts last, either way"
    assert out["none"] == ["B"] and out["band"] == ["A"] and out["side"] == ["A"]
    g = out["graph"]
    assert 'class="line off"' in g and 'class="k"' not in g and "pl-n" not in g and "not enough voting data" in g


# ---- the population-weighted average follows the documented rule ----
def test_weighted_average_matches_the_documented_rule(core):
    """METHODOLOGY.md: each state's population is divided by the senators it has SEATED; a vacancy gives the sitting
    senator the whole state; an unscored seated senator's share is left out with them (not handed to a colleague)."""
    seated = {p["id"]["bioguide"]: p["terms"][-1]["state"] for p in json.loads(DEFAULT.roster_json.read_text()) if p["terms"][-1]["type"] == "sen"}
    with DEFAULT.members_csv.open() as fh:
        score = {r["bioguide_id"]: Fraction(r["nominate_dim1"]) for r in csv.DictReader(fh)
                 if r["chamber"] == "Senate" and r["congress"] == str(DEFAULT.congress) and r["bioguide_id"] in seated and r["nominate_dim1"].strip()}
    names = {s["state"]: s["state_name"] for s in core["senators"]}
    with DEFAULT.population_csv.open(encoding="latin-1") as fh:
        pop = {r["NAME"]: int(r["POPESTIMATE2024"]) for r in csv.DictReader(fh) if r["SUMLEV"] == "040"}
    per = {}
    for st in seated.values():
        per[st] = per.get(st, 0) + 1
    w = {b: Fraction(pop[names[seated[b]]], per[seated[b]]) for b in score}
    assert core["senate"]["weighted"]["v"] == pytest.approx(float(sum(score[b] * w[b] for b in score) / sum(w.values())), abs=1e-12)
    doc = (Path(__file__).resolve().parent.parent / "METHODOLOGY.md").read_text()
    assert "A state with a vacancy gives its whole weight to\nthe sitting senator; an unscored seated senator's share is left out with them." in doc


def test_the_rehearsal_script_exists_and_publishes_nothing():
    text = (Path(__file__).resolve().parent.parent / "scripts" / "rehearse_congress_transition.py").read_text()
    assert "Nothing is published" in text and "git push" not in text and "deploy" not in text.lower()
