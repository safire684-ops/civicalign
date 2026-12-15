"""Senator backgrounds and what each standing committee handles (data/reference/), from the 50degrees handoff of
December 15, 2026: the files are sourced, the site carries them unchanged, and the page's own cards show them."""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from civicalign import build_site as BS
from civicalign.config import DEFAULT
from test_site import TEMPLATE

REF = DEFAULT.ideology_dir.parent / "reference"
BIOS = json.loads((REF / "senator_bios.json").read_text())
JUR = json.loads((REF / "committee_jurisdiction.json").read_text())
NODE = shutil.which("node")
SCRIPT = TEMPLATE[TEMPLATE.rindex("<script>") + 8:TEMPLATE.rindex("</script>")]
CDIR = "https://www.govinfo.gov/app/details/CDIR-2026-02-20"
CDIR_2024 = "https://www.govinfo.gov/app/details/CDIR-2024-04-25"


def test_every_background_fact_names_its_source():
    assert len(BIOS) == 104
    for sid, b in BIOS.items():
        assert re.fullmatch(r"[A-Z]\d{6}", sid)
        assert set(b) == {"facts", "gaps", "sources", "raw_sha256"}
        for f in b["facts"]:
            assert f["text"] and f["source"] in b["sources"], (sid, f)
            assert f["part"] in ("born", "education", "career", "military", "congress", "elections")
            assert f["url"].startswith(("https://www.govinfo.gov/", "https://bioguide.congress.gov/", "https://www.senate.gov/states/",
                                        "https://www.dgraham.senate.gov/")), f["url"]
            if f["source"].startswith("Congressional Directory for the 119th"):
                assert f["url"] == CDIR
            if f["source"].startswith("Congressional Directory for the 118th"):
                assert f["url"] == CDIR_2024 and sid in ("R000595", "V000137")


def test_service_dates_follow_the_official_senate_record():
    """Four 'In Congress' lines are corrected to the Senate's own pages, checked December 15, 2026 (the owner's rule
    of December 13: the official Senate record wins when the sources disagree)."""
    line = lambda sid: next(f for f in BIOS[sid]["facts"] if f["part"] == "congress" and "U.S. senator" in f["text"])
    expected = {
        "A000383": ("from March 24, 2026 to November 30, 2026", "OK"),    # appointed; Kevin Hern sworn in November 30
        "H001104": ("since January 21, 2025", "OH"),                      # still serving ("Present")
        "M001244": ("since January 21, 2025", "FL"),                      # still serving ("Present")
        "V000137": ("from January 3, 2023 to January 10, 2025", "OH"),    # resigned January 10, 2025
    }
    for sid, (span, st) in expected.items():
        f = line(sid)
        assert span in f["text"] and f["url"] == f"https://www.senate.gov/states/{st}/senators.htm", f
        assert "official record, checked December 15, 2026" in f["source"]
    assert not any("November 3, 2026" in f["text"] for b in BIOS.values() for f in b["facts"])


def test_no_background_fact_rests_on_wikidata_alone():
    """The 11 Wikidata facts of the handoff were checked on December 15, 2026 and replaced with official wording:
    Rubio and Vance from the 118th Congress's Directory (they left before the 119th's edition), Darline Graham from
    her Senate website's biography. Armstrong's birthplace was found in no official or open record we can reach, so
    only his birth date stays. Rubio's degree is a B.S. in the Directory, not the B.A. Wikidata gave."""
    assert not any("ikidata" in f["source"] + f["url"] for b in BIOS.values() for f in b["facts"])
    born = lambda sid: next(f["text"] for f in BIOS[sid]["facts"] if f["part"] == "born")
    assert born("A000383") == "July 11, 1962" and "McLennan" not in json.dumps(BIOS["A000383"])
    assert born("V000137") == "Middletown, OH, August 2, 1984"
    assert any(f["text"].startswith("B.S., political science, University of Florida") for f in BIOS["R000595"]["facts"])
    assert [f["source"] for f in BIOS["G000608"]["facts"] if f["part"] != "congress"] == [
        "Senator Darline Graham, official Senate website biography (checked December 15, 2026)"] * 3


def test_jurisdiction_covers_exactly_the_sixteen_standing_committees():
    assert sorted(JUR) == ["SSAF", "SSAP", "SSAS", "SSBK", "SSBU", "SSCM", "SSEG", "SSEV", "SSFI", "SSFR", "SSGA", "SSHR", "SSJU",
                           "SSRA", "SSSB", "SSVA"]
    assert "SLIN" not in JUR                                    # Intelligence isn't in Rule XXV
    for code, e in JUR.items():
        assert e["source"]["url"] == "https://www.rules.senate.gov/rules-of-the-senate" and e["source"]["print_url"].startswith(
            "https://www.govinfo.gov/content/pkg/CDOC-117sdoc9/")
        assert e["summary"]["text"] and re.fullmatch(r"\d{4}-\d\d-\d\d", e["summary"]["approved"])
        assert re.fullmatch(r"1\([a-p]\)", e["paragraph"])
    assert len(JUR["SSAF"]["subjects"]) == 17
    assert any("S. Res. 445" in n for n in JUR["SSBU"]["notes"])


def test_the_site_carries_the_reference_files_unchanged():
    core = BS.assemble(DEFAULT)[0]
    sen = {s["id"]: s for s in core["senators"]}
    assert all(s["bio"] == BIOS.get(i) for i, s in sen.items())
    assert sen["H001082"]["bio"] is None                        # Kevin Hern: sworn in after the Directory edition
    com = {c["code"]: c for c in core["committees"]}
    assert all(c["jurisdiction"] == JUR.get(code) for code, c in com.items())
    assert com["SLIN"]["jurisdiction"] is None


def run(fn: str, arg: dict, data: dict) -> str:
    """Run one of the page's own card functions in Node on the given data."""
    pick = lambda name, end: SCRIPT[SCRIPT.index(name):SCRIPT.index(end, SCRIPT.index(name))]
    esc = re.search(r"const esc=.*?;\n", SCRIPT).group(0)
    fmt = re.search(r"const fmtDate=.*?;\n", SCRIPT).group(0)
    code = (esc + fmt + "const ext=(u,t)=>`<a href=\"${u}\">${t}</a>`;" + f"const D={json.dumps(data)};\n"
            + pick("const BIO_ROWS=", "\n// Net worth") + "\n" + pick("function jurCard(", "\nasync function vCommittees")
            + f"\nconsole.log(JSON.stringify({fn}({json.dumps(arg)})))")
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(code)
        return json.loads(subprocess.run([NODE, str(f)], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_the_cards_show_backgrounds_and_jurisdictions():
    tub = {"id": "T000278", "name": "Tommy Tuberville", "bio": BIOS["T000278"]}
    h = run("bioCard", tub, {"senators": [tub]})
    assert "<h2 class=\"sec\">Background</h2>" in h and "Camden, AR, September 18, 1954" in h and CDIR in h
    assert "Not collected yet for Kevin Hern" in run("bioCard", {"id": "H001082", "name": "Kevin Hern", "bio": None}, {"senators": [tub]})
    coms = [{"code": c, "jurisdiction": e} for c, e in JUR.items()] + [{"code": "SLIN", "jurisdiction": None}]
    ag = run("jurCard", {"code": "SSAF", "jurisdiction": JUR["SSAF"]}, {"committees": coms})
    assert "What it handles" in ag and JUR["SSAF"]["summary"]["text"] in ag and "these 17 subjects" in ag
    assert "S. Res. 445" in run("jurCard", {"code": "SSBU", "jurisdiction": JUR["SSBU"]}, {"committees": coms})
    assert "set up separately" in run("jurCard", {"code": "SLIN", "jurisdiction": None}, {"committees": coms})
