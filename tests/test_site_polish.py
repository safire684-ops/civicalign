"""Desktop and mobile polish: every section reachable on a phone, nothing wider than the screen, readable data dates."""
import re

from test_site import TEMPLATE


def mobile_rule():
    rules = re.findall(r"@media \(max-width:640px\)\{(.*)", TEMPLATE)
    return "\n".join(rules)


def test_on_phones_the_menu_sort_buttons_and_bill_tabs_wrap_instead_of_hiding_off_screen():
    m = mobile_rule()
    assert "nav.main{flex-wrap:wrap;overflow-x:visible" in m, "all five sections visible in the menu"
    assert ".seg{display:flex;flex-wrap:wrap;max-width:100%}" in m, "committee sort buttons stay on screen"
    assert ".tabs{flex-wrap:wrap;overflow-x:visible" in m, "all four bill tabs visible"


def test_data_dates_note_lists_one_source_per_line_with_the_same_facts():
    body = TEMPLATE[TEMPLATE.index("function dataNote("):TEMPLATE.index("\n", TEMPLATE.index("function dataNote("))]
    assert '<p class="datanote">${updated()}' in body and '<a href="#/about/dates">Data dates</a>' in body
    assert '<span class="dn">${statusChip(r.status)}' in body and "checked ${fmtDate(r.checked)}" in body and "r.covers" in body
    assert "newerShort()" in body and ".datanote .dn{display:block" in TEMPLATE
    short = TEMPLATE[TEMPLATE.index("function newerShort("):TEMPLATE.index("\n", TEMPLATE.index("function newerShort("))]
    assert "RC.newer_count" in short and "RC.newer_through" in short and "Provisional" in short and "no plain-language explanation yet" in short
    assert "newerText()" in TEMPLATE, "the full wording stays on About › Data dates"


def test_section_headings_are_consistent():
    assert '<div class="eyebrow">Ideology</div>' not in TEMPLATE
    for title in ("Senators", "Bills", "Committees", "Senate as a Whole", "About CivicAlign"):
        assert f'<h1 class="page-title">{title}</h1>' in TEMPLATE, title
