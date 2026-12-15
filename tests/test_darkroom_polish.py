"""Darkroom polish (owner's review, December 14, 2026).

Bill cards stay compact while importance still shows; the thermometer's bubbles stay big enough to see and pick on
a phone; the map's Map/List switch is labelled; grey text is brighter and the smallest sizes step up on phones; and
net worth shows only the disclosure range, the report year and the sources, never an estimate.
"""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from test_site import TEMPLATE

NODE = shutil.which("node")
SCRIPT = TEMPLATE[TEMPLATE.rindex("<script>") + 8:TEMPLATE.rindex("</script>")]


def test_bill_titles_grow_modestly_and_long_ones_are_cut_until_opened():
    h3 = re.search(r"\.bc h3\{font:500 calc\(var\(--text-md\) \+ var\(--imp\) \* ([\d.]+)rem\)", TEMPLATE)
    assert h3 and float(h3.group(1)) <= 0.3
    assert "-webkit-line-clamp:3" in TEMPLATE and ".bc[open] h3{-webkit-line-clamp:unset" in TEMPLATE
    assert '<h3 title="${esc(b.title)}">' in TEMPLATE                                  # the full title is always there
    assert ".bc.Major .chip.tier,.bc.Landmark .chip.tier" in TEMPLATE and "steamOf(tier)" in TEMPLATE
    assert "calc(640px + var(--imp) * 560px)" in TEMPLATE                               # the bubble still widens


def test_thermometer_bubbles_stay_pickable_on_a_phone():
    assert "min=lit?6:phone?14:16,floor=lit?min:phone?18:26" in TEMPLATE
    assert "Tap again to select" in TEMPLATE and 'host.addEventListener("click"' in TEMPLATE
    assert ".molecule.is-hot{transform:scale(1.5)" in TEMPLATE


def test_the_map_list_switch_is_labelled_and_explained():
    assert 'id="sview-lab">Show senators as</span>' in TEMPLATE and 'aria-labelledby="sview-lab"' in TEMPLATE
    assert "List of names</button>" in TEMPLATE and 'id="shint"' in TEMPLATE
    assert re.search(r"\.sview__seg button\{[^}]*min-height:44px", TEMPLATE)


def test_text_is_brighter_and_larger_on_phones():
    assert "--color-muted:oklch(72% 0.012 65)" in TEMPLATE and "--color-ink-2:oklch(84% 0.012 75)" in TEMPLATE
    assert "@media (max-width:640px){:root{--text-xs:0.875rem;--text-sm:0.9375rem}" in TEMPLATE
    assert "font-weight:300;" in TEMPLATE and "wght@200;300;400" in TEMPLATE


# ---- net worth: run the page's own card code on an obviously made-up test record ----
def worth(entry, others=()):
    block = SCRIPT[SCRIPT.index("const finance="):SCRIPT.index("function mountWorth")]
    esc = re.search(r"const esc=.*?;\n", SCRIPT).group(0)
    fmt = re.search(r"const fmtDate=.*?;\n", SCRIPT).group(0)
    sens = [{"id": "X000001", "name": "Test Senator", "seated": True, "state_name": "Teststate"}] + [
        {"id": f"X00000{i + 2}", "name": f"Other {i}", "seated": True, "state_name": "Teststate"} for i in range(len(others))]
    F = {"checked_utc": "2026-12-01T00:00:00Z", "entries": {"X000001": entry, **{f"X00000{i + 2}": e for i, e in enumerate(others)}}}
    code = (esc + fmt + "const ext=(u,t)=>`<a href=\"${u}\">${t}</a>`;const load=()=>Promise.resolve(null);"
            + f"const D={{senators:{json.dumps(sens)}}};\n" + block
            + f"\nconsole.log(JSON.stringify(worthCard(D.senators[0],{json.dumps(F)})))")
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(code)
        return json.loads(subprocess.run([NODE, str(f)], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_the_net_worth_estimate_only_appears_with_its_range_report_year_and_method():
    h = worth({"year": "2025", "filed": "May 15, 2026", "net_worth": "$1.5M – $4.2M"},
              [{"year": "2024", "net_worth": "$10K – $65K"}])
    head = h[h.index('<div class="worth__head">'):h.index("</div>", h.index('<div class="worth__head">'))]
    # the headline estimate, and right under it the range it is the middle of, the report and its year, and the method
    assert '<p class="worth__n">about $2.9 million</p>' in head
    assert "The middle of the range Test Senator's 2025 yearly report allows: at least $1.5M, at most $4.2M." in head
    assert "The report gives each asset and debt as a value band, so no exact figure exists." in head
    assert head.count("about $") == 1
    # the table puts every estimate beside the lowest and highest values the report allows, and its year
    row = re.search(r'<tr class="is-me">(.*?)</tr>', h).group(1)
    assert ">2025<" in row and ">$1.5M<" in row and ">$4.2M<" in row and ">about $2.9M<" in row
    assert '<th class="r">Report</th><th class="r">Lowest</th><th class="r">Highest</th><th class="r">Estimate</th>' in h
    # the sources: the transcription and the official reports
    assert "efdsearch.senate.gov" in h and "senatefiles.org" in h and "this report was filed May 15, 2026" in h


@pytest.mark.skipif(NODE is None, reason="Node runs the page's own code")
def test_a_range_with_no_top_says_at_least():
    h = worth({"year": "2025", "net_worth": "$5M – $25M+"})
    assert '<p class="worth__n">at least $5.0 million</p>' in h and "about $" not in h
    assert "no upper limit, so its range has no top and no middle to estimate from. The least it allows is $5M." in h
    assert "2025 yearly report" in h and ">no top<" in h
    assert "at at least" not in h and "with Test Senator at $5.0M or more, above 0 of them" in h
