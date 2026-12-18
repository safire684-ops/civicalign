"""Senator-level sponsorship (owner-approved, December 2026).

Senate bills (S.) only, the same bills and rules as the party success rates, so every senator's counts add up
exactly to the party totals. Each percentage is out of the bills the senator sponsored. Bills that passed with no
committee report are shown separately. Cosponsorship is kept apart, counted by the sponsor's party, without
withdrawn cosponsorships. No party-average comparison is shown.
"""
import collections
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
from civicalign.ideology import bills as BL

from test_site import TEMPLATE

NODE = shutil.which("node")
SCRIPT = TEMPLATE[TEMPLATE.rindex("<script>") + 8:TEMPLATE.rindex("</script>")]
STAGES = ("reported", "passed", "enacted", "reported_passed", "passed_unreported")


@pytest.fixture(scope="module")
def core():
    return BS.assemble(DEFAULT)[0]


@pytest.fixture(scope="module")
def ids(core):
    """Every senator on the site, including those seated after the vote drop was made."""
    return {s["id"] for s in core["senators"]}


@pytest.fixture(scope="module")
def sponsorship(ids):
    return BS.senator_sponsorship(DEFAULT, ids)


@pytest.fixture(scope="module")
def po():
    caucus = {s["id"]: BS.PARTY[s["caucus"]] for s in L.load(DEFAULT)["senators"] if s.get("caucus") in BS.PARTY}
    return BS.party_outcomes(DEFAULT, caucus)


@pytest.fixture(scope="module")
def raw():
    """Independent recount straight from the official archive (sponsor id and party, cosponsors)."""
    out = {}
    with zipfile.ZipFile(DEFAULT.billflow_zip) as z:
        for m in z.namelist():
            if not m.endswith(".xml"):
                continue
            b = ET.fromstring(z.read(m)).find("bill")
            if b.findtext("type") != "S":
                continue
            out["S" + b.findtext("number")] = {
                "sponsor": b.findtext("sponsors/item/bioguideId"), "party": b.findtext("sponsors/item/party"),
                "cos": [(c.findtext("bioguideId"), bool(c.findtext("sponsorshipWithdrawnDate")), c.findtext("isOriginalCosponsor") == "True")
                        for c in b.findall("cosponsors/item")]}
    return out


def test_senator_counts_add_up_exactly_to_the_party_totals(sponsorship, po, raw):
    summary, _ = sponsorship
    party_of = {}
    for r in raw.values():
        party_of.setdefault(r["sponsor"], set()).add(r["party"])
    assert all(len(p) == 1 for p in party_of.values()), "each sponsor has one party in the record"
    for k, g in po["parties"].items():
        mine = [sid for sid, p in party_of.items() if p == {k}]
        assert sum(summary[s]["sponsored"] for s in mine) == g["introduced"], k
        for st in STAGES:
            assert sum(summary[s][st] for s in mine) == g[st], (k, st)
        assert len([s for s in mine if summary[s]["sponsored"]]) == g["sponsors"], k
    assert sum(g["sponsored"] for g in summary.values()) == po["total"] == len(raw)


def test_each_senator_matches_a_recount_from_the_raw_file(sponsorship, raw):
    summary, lists = sponsorship
    count = collections.Counter(r["sponsor"] for r in raw.values())
    cur, orig, wd, byp = collections.Counter(), collections.Counter(), collections.Counter(), collections.defaultdict(collections.Counter)
    for r in raw.values():
        for cid, withdrawn, original in r["cos"]:
            if withdrawn:
                wd[cid] += 1
            else:
                cur[cid] += 1
                orig[cid] += original
                byp[cid][r["party"]] += 1
    for sid, g in summary.items():
        assert g["sponsored"] == count[sid] == len(lists[sid]), sid
        c = g["cosponsored"]
        assert (c["current"], c["original"], c["withdrawn"]) == (cur[sid], orig[sid], wd[sid]), sid
        assert c["by_party"] == {p: byp[sid][p] for p in ("D", "R", "I")}, sid
        assert sum(c["by_party"].values()) == c["current"]
    assert sum(g["cosponsored"]["current"] for g in summary.values()) == sum(1 for r in raw.values() for c in r["cos"] if not c[1])


def test_stage_counts_are_consistent_and_match_the_bill_list(sponsorship):
    summary, lists = sponsorship
    for sid, g in summary.items():
        assert g["reported"] + g["passed_unreported"] >= g["passed"] >= g["enacted"] >= 0, sid
        assert g["reported_passed"] + g["passed_unreported"] == g["passed"], sid
        rows = lists[sid]
        assert sum(r[3] for r in rows) == g["reported"] and sum(1 for r in rows if r[4]) == g["passed"], sid
        assert sum(r[5] for r in rows) == g["enacted"], sid
        assert [r[2] for r in rows] == sorted((r[2] for r in rows), reverse=True), "newest first"
    assert len(BS.SPONSORED_FIELDS) == len(next(r for rs in lists.values() for r in rs))


def test_a_sponsor_or_cosponsor_not_on_the_site_stops_the_build(ids):
    some = next(iter(ids))
    with pytest.raises(BS.BP.BuildError, match="isn't a senator on the site"):
        BS.senator_sponsorship(DEFAULT, ids - {some})


def test_a_sponsor_id_that_disagrees_with_the_bill_table_stops_the_build(monkeypatch, ids):
    real = BL.current

    def tampered(cfg):
        rows = real(cfg)
        rows[0] = {**rows[0], "sponsor_bioguide_id": "X000000"}
        return rows
    monkeypatch.setattr(BL, "current", tampered)
    with pytest.raises(BS.BP.BuildError, match="sponsor id doesn't match"):
        BS.senator_sponsorship(DEFAULT, ids)


def test_the_profiles_carry_the_same_counts(core, sponsorship):
    summary, _ = sponsorship
    assert {s["id"]: s["sponsorship"] for s in core["senators"]} == summary


def test_party_success_rates_are_unchanged_by_the_shared_reader(po, raw):
    # Before the shared reader, the party figures came straight from the saved bill and outcome tables. Tally them
    # that way here, with each sponsor's party taken from this file's own reading of the official archive, and
    # require every figure to match. (This test first pinned the December 13, 2026 figures -- D 2912/181/112/5,
    # R 2956/284/171/42, I 74/1/1/0 -- which matched; pinning them stopped every daily update once senators
    # introduced new bills, so the same comparison now runs on each day's verified snapshot.)
    from civicalign.ideology import bill_outcomes as BO
    outs = {r["bill_id"]: r for r in BO.current(DEFAULT)}
    want: dict[str, collections.Counter] = {}
    for row in BL.current(DEFAULT):
        b, o = row["bill_id"], outs[row["bill_id"]]
        rep = any(c["reported"] for c in row["referred_committees"])
        g = want.setdefault(raw[b]["party"], collections.Counter())
        g["introduced"] += 1
        g["reported"] += rep
        g["passed"] += o["passed_senate"]
        g["enacted"] += o["enacted"]
        g["reported_passed"] += rep and o["passed_senate"]
        g["passed_unreported"] += (not rep) and o["passed_senate"]
    assert set(outs) == set(raw) == {r["bill_id"] for r in BL.current(DEFAULT)}
    assert {p: {k: g[k] for k in ("introduced",) + STAGES} for p, g in po["parties"].items()} == \
        {p: {k: g[k] for k in ("introduced",) + STAGES} for p, g in want.items()}


# ---- the page's own code ----
def page(body: str):
    block = SCRIPT[SCRIPT.index("/* sponsorship:start */"):SCRIPT.index("/* sponsorship:end */")]
    pr = SCRIPT[SCRIPT.index("const prN="):SCRIPT.index("const prMax=")]
    esc = re.search(r"const esc=.*?;\n", SCRIPT).group(0)
    fmt = re.search(r"const fmtDate=.*?;\n", SCRIPT).group(0)
    code = (esc + fmt + pr + "const D={meta:{congress:119}};let lazyN=0;const later=()=>'L'+(++lazyN);const icon=k=>'';const ext=(u,t)=>`<a href=\"${u}\">${t}</a>`;\n"
            + block + "\n" + body)
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(code)
        return json.loads(subprocess.run([NODE, str(f)], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_the_card_shows_exact_counts_percentages_and_bases(sponsorship):
    summary, _ = sponsorship
    s = {"id": "C001056", "name": "John Cornyn", "last": "Cornyn", "sponsorship": summary["C001056"]}
    g, c = s["sponsorship"], s["sponsorship"]["cosponsored"]
    out = page(f"const s={json.dumps(s)};console.log(JSON.stringify({{card:spCard(s),glance:spGlance(s)}}))")
    h = out["card"]
    pct = lambda n, d: f"{round(1000 * n / d) / 10:.1f}%"
    for k in ("reported", "passed", "enacted"):
        assert f"<b>{g[k]}</b><span>" in h and f"{pct(g[k], g['sponsored'])} of {g['sponsored']}" in h, k
    assert f"Each percentage is out of the {g['sponsored']} Senate bills they sponsored" in h
    assert f"Passed the Senate without a standing-committee report:</b> {g['passed_unreported']} of the {g['passed']}" in h
    assert f"{g['reported_passed']} of {g['reported']} ({pct(g['reported_passed'], g['reported'])})" in h
    assert f"Cosponsored <b>{c['current']} Senate bills</b>" in h and f"{c['original']} of these" in h
    for k, w in (("D", "Democratic"), ("R", "Republican"), ("I", "Independent")):
        if c["by_party"][k]:
            assert f"<b>{c['by_party'][k]}</b> from {w} sponsors" in h
    assert "average" not in h.lower(), "no party-average comparison yet (owner's decision)"
    assert f'href="#/senators/C001056/sponsorship"' in out["glance"] and "Sponsorship</h3>" in out["glance"]
    assert f"{g['reported']} reported by one of the 16 Senate standing committees ({pct(g['reported'], g['sponsored'])})" in out["glance"]
    assert f"{g['passed']} passed the Senate" in out["glance"]


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_a_senator_with_no_bills_gets_no_percentages():
    g = {"sponsored": 0, "reported": 0, "passed": 0, "enacted": 0, "reported_passed": 0, "passed_unreported": 0,
         "cosponsored": {"current": 1, "original": 0, "withdrawn": 0, "by_party": {"D": 0, "R": 1, "I": 0}}}
    out = page(f"console.log(JSON.stringify(spCard({{id:'X',name:'A B',last:'B',sponsorship:{json.dumps(g)}}})))")
    assert "Each percentage" not in out and "%" not in out.split("Cosponsorship")[0]
    assert "All 0" not in out and "Cosponsored <b>1 Senate bill</b>" in out


def test_profile_wiring():
    assert "${spGlance(s)}" in TEMPLATE and "${spCard(s)}" in TEMPLATE and 'spWire($("#sponsorship"))' in TEMPLATE
    assert 'if(sub=="sponsorship"&&$("#sponsorship"))$("#sponsorship").scrollIntoView()' in TEMPLATE
    assert 'load("sponsored")' in TEMPLATE and "<b>Sponsorship.</b>" in TEMPLATE
    assert ".spnmore[hidden]{display:none}" in TEMPLATE, ".more sets display:block, which would override hidden"
    assert 'c!="votes"&&c!="sponsorship")window.scrollTo(0,0)' in TEMPLATE, "the sponsorship link must not jump back to the top"


def test_new_class_names_dont_reuse_existing_ones():
    block = SCRIPT[SCRIPT.index("/* sponsorship:start */"):SCRIPT.index("/* sponsorship:end */")]
    rest = TEMPLATE.replace(block, "")
    for name in set(re.findall(r"\bspn[a-z]+\b", block)):
        assert not re.search(r"\." + name + r"\b", rest.split("<style>")[0]), name
        assert len(re.findall(r'class="[^"]*\b' + name + r'\b', rest)) == 0, name
