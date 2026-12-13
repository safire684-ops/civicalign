"""Party vote charts on floor and committee votes.

Owner's rule (December 2026): every chart states its percentage base and keeps Present, Not voting, proxy votes and
Independents accurate. Floor base: every senator of that party on the roll for the vote (Yes + No + Present + Not voting).
Committee base: every member of that party on the committee roster at the vote. Proxy votes are part of Yes and No and
are shown in brackets; the caucus view is secondary. These tests run every published vote through the page's own code.
"""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from civicalign import legislative as L
from civicalign.config import DEFAULT

from test_site import TEMPLATE

NODE = shutil.which("node")
SCRIPT = TEMPLATE[TEMPLATE.rindex("<script>") + 8:TEMPLATE.rindex("</script>")]
KEYS = (("Yea", "Yes"), ("Nay", "No"), ("Present", "Present"), ("Not Voting", "not voting"))
pytestmark = pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")


def page(data, body: str):
    block = SCRIPT[SCRIPT.index("/* votechart:start */"):SCRIPT.index("/* votechart:end */")]
    esc = re.search(r"const esc=.*?;\n", SCRIPT).group(0)
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "data.json").write_text(json.dumps(data))
        f = Path(d) / "t.js"
        f.write_text(esc + block + f"\nconst DATA=JSON.parse(require('fs').readFileSync({json.dumps(str(Path(d) / 'data.json'))},'utf8'));\n" + body)
        return json.loads(subprocess.run([NODE, str(f)], capture_output=True, text=True, check=True).stdout)


def rows(html):
    """(label, total, {position: (pct, count, proxy)}, segment counts) for each chart row."""
    out = []
    for m in re.finditer(r'<div class="vrow ([^"]*)"><span class="vl"><i></i>(.*?) <small>(\d+)</small></span>(.*?)<span class="vtxt">(.*?)</span></div>', html):
        parts = {}
        for p in re.finditer(r"<b>(\d+)% ([A-Za-z ]+)</b> \((\d+)(?:, (\d+) by proxy)?\)", m.group(5)):
            parts[p.group(2)] = (int(p.group(1)), int(p.group(3)), int(p.group(4) or 0))
        segs = [int(x) for x in re.findall(r'style="flex:(\d+)"', m.group(4))]
        out.append((m.group(2), int(m.group(3)), parts, segs))
    return out


def check_rows(chart, groups, names, total_label, proxy=None):
    rs = rows(chart)
    shown = [k for k in ("D", "I", "R") if k in groups and sum(groups[k].values())] + \
            [k for k in groups if k not in ("D", "I", "R") and sum(groups[k].values())]
    assert [r[0] for r in rs] == [names[k] for k in shown] + [total_label]
    for (label, total, parts, segs), k in zip(rs, shown + [None]):
        o = groups[k] if k else {c: sum(g.get(c, 0) for g in groups.values()) for c, _ in KEYS}
        px = (proxy or {}).get(k) if k else ({c: sum((proxy[g] or {}).get(c, 0) for g in proxy if g in shown) for c, _ in KEYS} if proxy else None)
        assert total == sum(o.get(c, 0) for c, _ in KEYS), label
        for c, word in KEYS:
            n = o.get(c, 0)
            if n:
                pct, count, pc = parts[word]
                assert count == n and pct == int(100 * n / total + 0.5), (label, word)     # base: everyone in the row
                assert pc == ((px or {}).get(c, 0) or 0), (label, word, "proxy")
            else:
                assert word not in parts, (label, word)
        assert segs == [o[c] for c, _ in KEYS if o.get(c)], label
        assert 99 <= sum(p[0] for p in parts.values()) <= 101, label


def test_every_floor_vote_chart_matches_its_counts():
    drop = L.load(DEFAULT)
    votes = drop["votes"] + L.supplement(drop, DEFAULT)["votes"]
    out = page([v["by_party"] for v in votes], "console.log(JSON.stringify(DATA.map(g=>voteChart(g,{total:'All senators',base:'B'}))))")
    assert len(out) == len(votes) >= 897
    for v, chart in zip(votes, out):
        check_rows(chart, v["by_party"], {"D": "Democrats", "I": "Independents", "R": "Republicans"}, "All senators")
        tot = rows(chart)[-1]
        c = v["counts"]
        assert tot[2]["Yes"][1] == c["yea"] and tot[2].get("No", (0, 0))[1] == c["nay"], v["id"]
        assert tot[2].get("Present", (0, 0))[1] == c.get("present", 0) and tot[2].get("not voting", (0, 0))[1] == c["not_voting"]


def test_every_committee_vote_chart_matches_its_counts_proxies_and_roster():
    cvs = json.loads((L.latest_dir(DEFAULT) / "committee_votes.json").read_text())
    out = page([c["by_party"] for c in cvs], """console.log(JSON.stringify(DATA.map(P=>{const any=Object.values(P.proxy||{}).some(o=>Object.values(o).some(Boolean)),cp=any?vcCaucusProxy(P):null;
      return{party:voteChart(P.party,{total:'Whole committee',proxy:any?P.proxy:null}),caucus:voteChart(P.caucus,{names:{D:'Democratic caucus',R:'Republican caucus'},total:'Whole committee',proxy:cp}),cp,any}})))""")
    proxies = 0
    for c, o in zip(cvs, out):
        P = c["by_party"]
        check_rows(o["party"], P["party"], {"D": "Democrats", "I": "Independents", "R": "Republicans"}, "Whole committee", P["proxy"] if o["any"] else None)
        assert rows(o["party"])[-1][1] == P["roster_size"], c["id"]
        check_rows(o["caucus"], P["caucus"], {"D": "Democratic caucus", "R": "Republican caucus"}, "Whole committee", o["cp"])
        if o["any"]:
            proxies += 1
            if o["cp"] is not None:      # the caucus view's proxies add up to the same total as the party view's
                for k, _ in KEYS:
                    assert sum((o["cp"][g] or {}).get(k, 0) for g in o["cp"]) == sum(P["proxy"][g].get(k, 0) for g in P["proxy"]), c["id"]
    assert proxies >= 300


def test_independents_present_and_not_voting_are_kept():
    g = {"D": {"Yea": 14, "Nay": 28, "Present": 1, "Not Voting": 2}, "I": {"Yea": 1, "Nay": 1}, "R": {"Nay": 53}}
    out = page(g, "console.log(JSON.stringify(voteChart(DATA,{total:'All senators',base:'BASE.'})))")
    assert [r[0] for r in rows(out)] == ["Democrats", "Independents", "Republicans", "All senators"]
    assert "<b>2% Present</b> (1)" in out and "<b>4% not voting</b> (2)" in out and "<b>50% Yes</b> (1)" in out
    assert "BASE. Percentages are rounded to whole numbers" in out
    for word in ("Yes", "No", "Present", "Not voting"):
        assert f"</i>{word}</span>" in out, "the legend names every position shown"


def test_an_independents_proxies_follow_their_caucus_only_when_unambiguous():
    P = {"party": {"D": {"Yea": 1, "Nay": 11}, "I": {"Nay": 1}, "R": {"Yea": 14}},
         "caucus": {"D": {"Yea": 1, "Nay": 12}, "R": {"Yea": 14}},
         "proxy": {"D": {"Yea": 1, "Nay": 3}, "I": {"Nay": 1}, "R": {}}}
    split = {**P, "party": {"D": {"Nay": 5}, "I": {"Nay": 2}, "R": {"Yea": 6}}, "caucus": {"D": {"Nay": 6}, "R": {"Yea": 7}}}
    out = page([P, split], "console.log(JSON.stringify(DATA.map(vcCaucusProxy)))")
    assert out[0]["D"] == {"Yea": 1, "Nay": 4, "Present": 0, "Not Voting": 0}
    assert out[1] is None, "independents in both caucuses: proxies aren't split by guesswork"


def test_vote_pages_state_the_base_and_note_tie_breaking_votes():
    assert "Each percentage is out of every senator in that row who was on the roll for this vote" in TEMPLATE
    assert "Each percentage is out of every member of that party on the committee at this vote (roster: ${esc(P.roster_size)})" in TEMPLATE
    assert "Tie broken by the Vice President" in TEMPLATE and "Exact counts as a table" in TEMPLATE
    ties = [v["tie_breaker"] for v in L.load(DEFAULT)["votes"] if v.get("tie_breaker")]
    assert ties and all(re.search(r":\s*(Yea|Nay)$", t) for t in ties), "every tie-breaker reads as Yes or No on the page"
