"""Legislative sponsorship by committee (December 2026, for the owner's review).

Senate bills (S.) referred to each Senate standing committee, split by the party of the bill's primary sponsor as the
official record lists it. Committee action comes only from the committee's own record: referred ("Referred To"),
reported ("Reported"), discharged ("Discharged From"). The share reported uses the bills referred to the committee as
its base; bills reported with no referral are kept apart. Every split adds up to the committee's existing counts.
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
from civicalign.config import DEFAULT
from civicalign.ideology import bills as BL

from test_site import TEMPLATE

NODE = shutil.which("node")
SCRIPT = TEMPLATE[TEMPLATE.rindex("<script>") + 8:TEMPLATE.rindex("</script>")]
PARTIES = ("D", "R", "I")


@pytest.fixture(scope="module")
def built():
    core, _, engine = BS.assemble(DEFAULT)
    return core, engine


@pytest.fixture(scope="module")
def raw():
    """Independent recount from the official archive: sponsor party, each Senate committee's activities, cosponsors."""
    out = {}
    with zipfile.ZipFile(DEFAULT.billflow_zip) as z:
        for m in z.namelist():
            if not m.endswith(".xml"):
                continue
            b = ET.fromstring(z.read(m)).find("bill")
            if b.findtext("type") != "S":
                continue
            acts = collections.defaultdict(set)
            for c in b.findall("committees/item"):
                code = (c.findtext("systemCode") or "")[:4].upper()
                if code.startswith("SS") and c.findtext("chamber") == "Senate":
                    acts[code] |= {a.findtext("name") or "" for a in c.findall("activities/item")}
            out["S" + b.findtext("number")] = {
                "party": b.findtext("sponsors/item/party"), "acts": acts,
                "cos": [(c.findtext("party"), bool(c.findtext("sponsorshipWithdrawnDate"))) for c in b.findall("cosponsors/item")]}
    return out


def test_each_committee_split_adds_up_to_its_existing_counts(built):
    core, _ = built
    seen = 0
    for c in core["committees"]:
        g = c.get("sponsorship")
        if not g:
            assert c.get("votes_only"), f"{c['code']}: a standing committee is missing its sponsorship"
            continue
        seen += 1
        t = lambda k: sum(g[k].values())
        assert t("referred") == c["referred"], c["code"]
        assert t("reported") + t("reported_without_referral") == c["reported"], c["code"]
        assert t("reported_without_referral") == c["reported_without_referral"], c["code"]
        for p in PARTIES:
            assert g["reported"][p] + g["not_reported"][p] == g["referred"][p], (c["code"], p)
            assert g["discharged"][p] <= g["referred"][p]
    assert seen == 16


def test_each_committee_matches_a_recount_from_the_raw_file(built, raw):
    core, _ = built
    for c in core["committees"]:
        g = c.get("sponsorship")
        if not g:
            continue
        code, want = c["code"], {k: collections.Counter() for k in ("referred", "reported", "discharged", "noref")}
        cos, wd, none = collections.Counter(), 0, 0
        for r in raw.values():
            a = r["acts"].get(code, set())
            ref, rep = "Referred To" in a, any(x.startswith("Reported") for x in a)
            if ref:
                want["referred"][r["party"]] += 1
                want["reported"][r["party"]] += rep
                want["discharged"][r["party"]] += "Discharged From" in a
                cur = [p for p, w in r["cos"] if not w]
                wd += len(r["cos"]) - len(cur)
                none += not cur
                cos.update(cur)
            elif rep:
                want["noref"][r["party"]] += 1
        for k, mine in (("referred", "referred"), ("reported", "reported"), ("discharged", "discharged"), ("noref", "reported_without_referral")):
            assert g[mine] == {p: want[k][p] for p in PARTIES}, (code, k)
        assert g["cosponsorships"] == {"by_party": {p: cos[p] for p in PARTIES}, "withdrawn": wd, "bills_with_none": none}, code


def test_the_bill_list_matches_the_counts(built):
    core, engine = built
    L = engine["committee_sponsored"]
    F = L["fields"]
    assert F == BS.COMMITTEE_BILL_FIELDS and L["link"].startswith("https://www.congress.gov/bill/")
    for c in core["committees"]:
        g = c.get("sponsorship")
        if not g:
            assert c["code"] not in L["bills"]
            continue
        rows = [dict(zip(F, r)) for r in L["bills"][c["code"]]]
        refd = [r for r in rows if r["referred"]]
        assert len(refd) == sum(g["referred"].values()) and len(rows) - len(refd) == sum(g["reported_without_referral"].values())
        assert sum(1 for r in refd if r["reported"]) == sum(g["reported"].values())
        for p in PARTIES:
            assert sum(1 for r in refd if r["sponsor_party"] == p) == g["referred"][p]
        assert [r["introduced"] for r in rows] == sorted((r["introduced"] for r in rows), reverse=True)


def test_existing_committee_counts_and_files_are_unchanged(built):
    core, engine = built
    for c in core["committees"]:
        if c.get("votes_only"):
            assert "sponsorship" not in c and "referred" not in c
            continue
        for k in ("referred", "reported", "reported_without_referral"):
            assert isinstance(c[k], int)
    assert "committee_bills" in engine and "party_outcomes" in engine


def test_a_sponsor_party_that_disagrees_with_the_sponsor_line_stops_the_build(monkeypatch, built):
    core, _ = built
    real = BL.current

    def tampered(cfg):
        rows = real(cfg)
        rows[0] = {**rows[0], "primary_sponsor_name": re.sub(r"\[[DRI]-", "[X-", rows[0]["primary_sponsor_name"])}
        return rows
    monkeypatch.setattr(BL, "current", tampered)
    flows = {c["code"]: {"referred": {"total": {"v": c["referred"]}}, "reported": {"total": {"v": c["reported"]}},
                         "reported_without_referral": {"v": c["reported_without_referral"]}} for c in core["committees"] if c.get("sponsorship")}
    with pytest.raises(BS.BP.BuildError, match="doesn't match the record's sponsor line"):
        BS.committee_sponsorship(DEFAULT, flows)


def test_a_split_that_does_not_add_up_stops_the_build(built):
    core, _ = built
    c = next(x for x in core["committees"] if x.get("sponsorship"))
    flows = {c["code"]: {"referred": {"total": {"v": c["referred"] + 1}}, "reported": {"total": {"v": c["reported"]}},
                         "reported_without_referral": {"v": c["reported_without_referral"]}}}
    with pytest.raises(BS.BP.BuildError, match="doesn't add up"):
        BS.committee_sponsorship(DEFAULT, flows)


# ---- the page's own code ----
def page(body: str):
    block = SCRIPT[SCRIPT.index("/* committeesponsorship:start */"):SCRIPT.index("/* committeesponsorship:end */")]
    pr = SCRIPT[SCRIPT.index("const prN="):SCRIPT.index("const prMax=")]
    esc = re.search(r"const esc=.*?;\n", SCRIPT).group(0)
    fmt = re.search(r"const fmtDate=.*?;\n", SCRIPT).group(0)
    code = (esc + fmt + pr + "const D={meta:{congress:119}};const NA='Not available';let lazyN=0;const later=()=>'L'+(++lazyN);"
            "const ext=(u,t)=>`<a href=\"${u}\">${t}</a>`;\n" + block + "\n" + body)
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(code)
        return json.loads(subprocess.run([NODE, str(f)], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_the_card_shows_exact_counts_shares_and_bases(built):
    core, _ = built
    c = next(x for x in core["committees"] if x["code"] == "SSCM")
    g = c["sponsorship"]
    h = page(f"console.log(JSON.stringify(csCard({json.dumps(c)})))")
    n, r = sum(g["referred"].values()), sum(g["reported"].values())
    pct = lambda a, b: f"{round(1000 * a / b) / 10:.1f}%"
    assert f"<b>{n}</b><span>Senate bills referred</span>" in h
    assert f"Reported by this committee · {pct(r, n)} of {n}" in h
    for p in ("D", "R"):
        assert f"<b>{pct(g['reported'][p], g['referred'][p])}</b> <span class=\"muted\">{g['reported'][p]} of {g['referred'][p]}</span>" in h
    assert "Each share uses that party's bills referred to this committee as its base" in h
    assert "Whether the committee reported it comes only from the committee's own record" in h
    assert "current cosponsorships" in h and "by the cosponsor's party" in h
    for word in ("blocked", "ignored", "killed", "refused", "average"):
        assert word not in h.lower(), word


def test_committee_page_wiring():
    assert '${c.sponsorship?csCard(c):""}' in TEMPLATE and 'csWire($("#csponsor"))' in TEMPLATE
    assert 'load("committee_sponsored")' in TEMPLATE
    assert "this committee isn't one of them. No figures are shown rather than a guess." in TEMPLATE
    assert "Committee:</span>" in TEMPLATE and "Senate:</span>" in TEMPLATE
