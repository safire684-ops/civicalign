"""Legislative success by party (Senate page).

Owner's definitions (December 2026): every Senate bill (S.) introduced in this Congress, counted once under its sponsor's
party as the official record lists it; committee-reported, Senate-passed and enacted rates all use that party's
introduced bills as the base, with exact numerators and denominators. Passage among committee-reported bills is a
separate measure, and the bills that passed with no committee report are shown so reporting isn't implied to be
required. Independents are shown separately, with a caucus grouping as a secondary view.
"""
import json
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from civicalign import build_site as BS
from civicalign import legislative as L
from civicalign.config import DEFAULT
from civicalign.ideology import bill_outcomes as BO
from civicalign.ideology import bills as BL

from test_site import TEMPLATE

NODE = shutil.which("node")
SCRIPT = TEMPLATE[TEMPLATE.rindex("<script>") + 8:TEMPLATE.rindex("</script>")]
COUNTS = ("introduced", "reported", "passed", "enacted", "reported_passed", "passed_unreported")


@pytest.fixture(scope="module")
def caucus():
    return {s["id"]: BS.PARTY[s["caucus"]] for s in L.load(DEFAULT)["senators"] if s.get("caucus") in BS.PARTY}


@pytest.fixture(scope="module")
def po(caucus):
    return BS.party_outcomes(DEFAULT, caucus)


def test_every_count_matches_a_recount_from_the_raw_official_files(po, caucus):
    """Recount straight from the bill-status XML with the rules' own parsers, not the saved tables."""
    want: dict[str, dict] = {}
    with zipfile.ZipFile(DEFAULT.billflow_zip) as z:
        for m in z.namelist():
            if not m.endswith(".xml"):
                continue
            xml = z.read(m)
            b = BL.parse_bill(xml)
            if b["bill_type"] != "S" or b["congress"] != DEFAULT.congress:
                continue
            o = BO.parse_outcome(xml)
            party = ET.fromstring(xml).find("bill/sponsors/item/party").text
            rep = any(c["reported"] for c in b["committees"])
            g = want.setdefault(party, dict.fromkeys(COUNTS, 0))
            g["introduced"] += 1
            g["reported"] += rep
            g["passed"] += o["passed_senate"]
            g["enacted"] += o["enacted"]
            g["reported_passed"] += rep and o["passed_senate"]
            g["passed_unreported"] += (not rep) and o["passed_senate"]
    assert {p: {k: g[k] for k in COUNTS} for p, g in po["parties"].items()} == want
    assert po["total"] == sum(g["introduced"] for g in want.values())


def test_party_totals_equal_the_existing_legislative_outcomes_card(po):
    from civicalign import build_pages as BP
    data, _ = BP.outcomes_payload(DEFAULT)
    G = po["parties"].values()
    assert sum(g["passed"] for g in G) == data["passed_senate"]["total"]["v"]
    assert sum(g["enacted"] for g in G) == data["enacted"]["total"]["v"]
    assert sorted(b for g in G for b in g["ids"]["passed"]) == sorted(data["passed_senate"]["total"]["ids"])


def test_counts_are_consistent_and_each_bill_counts_once(po):
    for view in ("parties", "caucus"):
        G = po[view]
        assert sum(g["introduced"] for g in G.values()) == po["total"], view
        for k, g in G.items():
            assert g["reported_passed"] + g["passed_unreported"] == g["passed"], (view, k)
            assert g["enacted"] <= g["passed"] and g["reported_passed"] <= g["reported"] <= g["introduced"]
            assert len(g["ids"]["passed"]) == g["passed"] and set(g["ids"]["enacted"]) <= set(g["ids"]["passed"])
        ids = [b for g in G.values() for b in g["ids"]["passed"]]
        assert len(ids) == len(set(ids)), "a bill is counted under one group only"


def test_the_caucus_view_only_moves_independents(po):
    P, C = po["parties"], po["caucus"]
    moved = po["independents_by_caucus"]
    assert C["R"]["introduced"] == P["R"]["introduced"] + moved["R"]
    assert C["D"]["introduced"] == P["D"]["introduced"] + moved["D"]
    assert C.get("I", {}).get("introduced", 0) == P.get("I", {}).get("introduced", 0) - moved["D"] - moved["R"]


def test_a_sponsor_party_that_disagrees_with_the_sponsor_line_stops_the_build(monkeypatch, caucus):
    real = BL.current

    def tampered(cfg):
        rows = real(cfg)
        rows[0] = {**rows[0], "primary_sponsor_name": re.sub(r"\[[DRI]-", "[X-", rows[0]["primary_sponsor_name"])}
        return rows
    monkeypatch.setattr(BL, "current", tampered)
    with pytest.raises(BS.BP.BuildError, match="doesn't match the record's sponsor line"):
        BS.party_outcomes(DEFAULT, caucus)


# ---- the page's own chart code ----
def page(body: str):
    block = SCRIPT[SCRIPT.index("/* partyrates:start */"):SCRIPT.index("/* partyrates:end */")]
    esc = re.search(r"const esc=.*?;\n", SCRIPT).group(0)
    fmt = re.search(r"const fmtDate=.*?;\n", SCRIPT).group(0)
    code = esc + fmt + "const PARTY_ORDER={D:0,I:1,R:2};let lazyN=0;const later=()=>'L'+(++lazyN);\n" + block + "\n" + body
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(code)
        return json.loads(subprocess.run([NODE, str(f)], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_the_chart_shows_exact_numerators_denominators_and_bases(po):
    out = page(f"console.log(JSON.stringify({{html:partyRatesHTML({json.dumps(po)}),p:[prPct(181,2912),prPct(0,1),prPct(0,0),prPct(71,182)],m:[prMax(0.096),prMax(0.002),prMax(0.37)]}}))")
    h = out["html"]
    assert out["p"] == ["6.2%", "0.0%", "–", "39.0%"]
    assert out["m"] == [10, 5, 40]
    for k, g in po["parties"].items():
        for s in ("reported", "passed", "enacted"):
            assert f"{g[s]:,} of {g['introduced']:,}</span>" in h, (k, s)
        assert f"{g['reported_passed']:,} of {g['reported']:,}</span>" in h
    assert "Every percentage uses all the bills that party's senators introduced as its base" in h
    assert "A committee report isn't required to pass" in h and "Grouped by caucus" in h
    assert f"All {po['total']:,} Senate bills (S.)" in h


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_bar_lengths_share_one_scale():
    G = {"D": {"introduced": 100, "reported": 10, "passed": 5, "enacted": 1, "reported_passed": 4, "passed_unreported": 1, "sponsors": 3},
         "R": {"introduced": 50, "reported": 2, "passed": 1, "enacted": 0, "reported_passed": 1, "passed_unreported": 0, "sponsors": 2}}
    out = page(f"console.log(JSON.stringify(prChart({json.dumps(G)},PR_NAME)))")
    widths = [float(w) for w in re.findall(r'style="width:([\d.]+)%"', out)]
    # stages scale to 10% (the largest rate, 10 of 100); the separate measure scales to 100%
    assert widths[:6] == [100.0, 40.0, 50.0, 20.0, 10.0, 0.0]
    assert widths[6:] == [40.0, 50.0]
    assert "Bars run from 0 to 10%" in out


def test_the_senate_page_shows_the_card():
    assert '<div class="card" id="prates">' in TEMPLATE and "patterns();partyRates()" in TEMPLATE
