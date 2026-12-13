"""Bill cosponsors by party (bill pages and the bills list).

Cosponsors come straight from the official bill-status record (GovInfo BILLSTATUS), which the site already reads for
each bill's sponsor: name, party and state as printed there, the sign-on date, whether they were an original
cosponsor, and the date they withdrew. "Bipartisan support" is the owner's definition (December 2026): at least one
current (not withdrawn) cosponsor from a different party than the sponsor, each bill counted once; independents count
as their own party, with a caucus grouping as a secondary view.
"""
import json
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from civicalign import build_site as BS
from civicalign import legislative as L
from civicalign.config import DEFAULT

from test_site import TEMPLATE

NODE = shutil.which("node")
SCRIPT = TEMPLATE[TEMPLATE.rindex("<script>") + 8:TEMPLATE.rindex("</script>")]

RECORD = b"""<billStatus><bill><introducedDate>2025-01-10</introducedDate><title>T</title>
<sponsors><item><bioguideId>R000001</bioguideId><fullName>Sen. Roe [R-OH]</fullName><firstName>Ann</firstName><lastName>Roe</lastName><party>R</party><state>OH</state></item></sponsors>
<cosponsors>
<item><bioguideId>D000001</bioguideId><firstName>Bo</firstName><middleName>C.</middleName><lastName>Doe</lastName><party>D</party><state>WA</state><sponsorshipDate>2025-01-10</sponsorshipDate><isOriginalCosponsor>True</isOriginalCosponsor></item>
<item><bioguideId>R000002</bioguideId><firstName>Cy</firstName><lastName>Poe</lastName><party>R</party><state>TX</state><sponsorshipDate>2025-03-02</sponsorshipDate><isOriginalCosponsor>False</isOriginalCosponsor></item>
<item><bioguideId>D000002</bioguideId><firstName>Di</firstName><lastName>Moe</lastName><party>D</party><state>NY</state><sponsorshipDate>2025-01-10</sponsorshipDate><isOriginalCosponsor>True</isOriginalCosponsor><sponsorshipWithdrawnDate>2025-04-01</sponsorshipWithdrawnDate></item>
</cosponsors></bill></billStatus>"""


def test_the_record_reader_keeps_each_cosponsor_as_listed():
    c = BS.bill_record(RECORD)["cosponsors"]
    assert c[0] == {"id": "D000001", "name": "Bo C. Doe", "party": "D", "state": "WA", "date": "2025-01-10", "original": True, "withdrawn": None}
    assert c[1]["original"] is False and c[1]["withdrawn"] is None
    assert c[2]["withdrawn"] == "2025-04-01", "a withdrawn cosponsor is kept and marked, not dropped"


def test_a_bill_without_cosponsors_has_an_empty_list():
    assert BS.bill_record(re.sub(rb"<cosponsors>.*</cosponsors>", b"", RECORD, flags=re.S))["cosponsors"] == []


# ---- every bill page's cosponsors match the official file it came from ----
@pytest.fixture(scope="module")
def details():
    return BS.bill_details(DEFAULT, L.load(DEFAULT)["bills"])


def test_every_bill_matches_its_official_record_cosponsor_for_cosponsor(details):
    zs = BS.archives(DEFAULT)
    checked = 0
    for b in L.load(DEFAULT)["bills"]:
        d = details[b["id"]]
        if d is None:
            continue
        node = ET.fromstring(zs[b["type"]].read(f"BILLSTATUS-{DEFAULT.congress}{b['type']}{b['number']}.xml")).find("bill")
        items = node.findall("cosponsors/item")
        assert [(c["id"], c["party"], c["state"]) for c in d["cosponsors"]] == \
               [(i.findtext("bioguideId"), i.findtext("party"), i.findtext("state")) for i in items], b["id"]
        assert sum(not c["withdrawn"] for c in d["cosponsors"]) == sum(not (i.findtext("sponsorshipWithdrawnDate") or "").strip() for i in items)
        checked += 1
    assert checked >= 100, checked


def test_cosponsor_parties_are_ones_the_page_can_name(details):
    parties = {c["party"] for d in details.values() if d for c in d["cosponsors"]}
    assert parties <= {"D", "R", "I"}, parties


# ---- the page's own logic ----
def page(body: str):
    block = SCRIPT[SCRIPT.index("/* cosponsors:start */"):SCRIPT.index("/* cosponsors:end */")]
    esc = re.search(r"const esc=.*?;\n", SCRIPT).group(0)
    safe = re.search(r"const safe=.*?;\n", SCRIPT)
    fmt = re.search(r"const fmtDate=.*?;\n", SCRIPT).group(0)
    code = esc + (safe.group(0) if safe else "const safe=u=>u;\n") + fmt + "const ext=(u,t)=>`<a href=\"${u}\">${t}</a>`;const NA=\"Not available\";const PARTY_ORDER={D:0,I:1,R:2};\n" \
        + 'const SEN={S1:{caucus:"Democrat"},K1:{caucus:"Democrat"},D1:{caucus:"Democrat"}};\n' + block + "\n" + body
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(code)
        return json.loads(subprocess.run([NODE, str(f)], capture_output=True, text=True, check=True).stdout)


def rec(sponsor, cos):
    return {"sponsor": {"id": sponsor[0], "party": sponsor[1], "name": "Sponsor"},
            "cosponsors": [{"id": i, "name": f"N {i}", "party": p, "state": "XX", "date": "2025-01-10", "original": o, "withdrawn": w}
                           for i, p, o, w in cos], "source": "https://www.govinfo.gov/x"}


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_bipartisan_follows_the_approved_definition():
    cases = {
        "cross": rec(("R1", "R"), [("D1", "D", True, None), ("R2", "R", False, None)]),
        "same": rec(("R1", "R"), [("R2", "R", True, None)]),
        "withdrawn_only": rec(("R1", "R"), [("R2", "R", True, None), ("D2", "D", True, "2025-02-01")]),
        "independent": rec(("D9", "D"), [("D3", "D", True, None), ("S1", "I", False, None)]),
        "none": rec(("R1", "R"), []),
    }
    out = page(f"const C={json.dumps(cases)};console.log(JSON.stringify(Object.fromEntries(Object.entries(C).map(([k,d])=>"
               "[k,{s:(({bipartisan,original,by,cby,cross,crossCaucus,cur,withdrawn})=>({bipartisan,original,by,cby,cross:cross.length,"
               "crossCaucus:crossCaucus.length,cur:cur.length,withdrawn:withdrawn.length}))(cosponsorStats(d)),full:cosponsorBlock(d,true,'x'),"
               "brief:cosponsorBlock(d,false,'x')}]))))")
    assert out["cross"]["s"] == {"bipartisan": True, "original": 1, "by": {"D": 1, "R": 1}, "cby": {"D": 1, "R": 1}, "cross": 1, "crossCaucus": 1, "cur": 2, "withdrawn": 0}
    assert "Bipartisan support" in out["cross"]["full"] and "1 of the 2 current cosponsors is from a different party" in out["cross"]["full"]
    assert out["same"]["s"]["bipartisan"] is False and "Single-party support" in out["same"]["full"]
    w = out["withdrawn_only"]
    assert w["s"]["bipartisan"] is False and w["s"]["cur"] == 1 and w["s"]["withdrawn"] == 1, "a withdrawn cosponsor never counts"
    assert "1 more cosponsor withdrew and isn't counted: N D2 (D-XX, withdrew Feb 1, 2025)" in w["full"]
    i = out["independent"]
    assert i["s"]["bipartisan"] is True and i["s"]["crossCaucus"] == 0, "independents count as their own party"
    assert i["s"]["cby"] == {"D": 2}, "the caucus view groups the independent with the Democrats"
    assert "every cosponsor is in the sponsor's caucus" in i["full"] and "Grouped by caucus" in i["full"]
    assert "No cosponsors" in out["none"]["full"] and "cobar" not in out["none"]["full"]
    assert "See every cosponsor by name" in out["cross"]["brief"] and "colist" not in out["cross"]["brief"]


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_the_bar_and_legend_show_exact_counts_and_percentages():
    d = rec(("R1", "R"), [(f"D{i}", "D", True, None) for i in range(5)] + [(f"R{i+2}", "R", False, None) for i in range(4)])
    out = page(f"console.log(JSON.stringify(cosponsorBlock({json.dumps(d)},true,'x')))")
    assert 'aria-label="9 current cosponsors: 5 Democrats, 4 Republicans"' in out
    assert "<b>5</b> Democrats <span class=\"muted\">(56%)</span>" in out and "<b>4</b> Republicans <span class=\"muted\">(44%)</span>" in out
    assert 'style="flex:5"' in out and 'style="flex:4"' in out


def test_bill_pages_and_the_list_show_cosponsors():
    assert "<h4>Cosponsors</h4>${cosponsorBlock(d,true,b.id)}" in TEMPLATE
    assert "<h4>Cosponsors</h4>${cosponsorBlock(d,false,b.id)}" in TEMPLATE
