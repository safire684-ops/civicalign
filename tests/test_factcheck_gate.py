"""The owner's policy (2026-12-12): new AI-written claims wait for the fact checker or a person; claims already
published stay up and are only reported. The site and the checker stay independent of each other."""
import json
import re
from pathlib import Path

import pytest

from civicalign import factcheck_gate as FG
from civicalign import legislative as L
from civicalign.agents import supervisor as SV

ROOT = Path(__file__).resolve().parents[1]
PINNED = "2b579058bd7c76c894fe1aa5f1aa5f84ea091a2104a2d02d46b9f2c4638dfc1b"   # also pinned in factcheck/tests


def bill(bid="s1", facts=None, explanations=None):
    facts = facts if facts is not None else [{"id": 1, "claim": "A claim.", "quote": "A quote.", "source": "bill", "side": "passes", "must_say": True}]
    return {"id": bid, "label": bid.upper(), "title": "A bill.", "key_facts": {"about": "Drafted with AI.", "facts": facts} if facts else None,
            "explanations": explanations or []}


def results(tmp_path, baseline=(), verdicts=(), approvals=(), corrections=()):
    (tmp_path / "published_before_checker.json").write_text(json.dumps({"keys": list(baseline)}))
    (tmp_path / "ai_verdicts.jsonl").write_text("".join(json.dumps(v) + "\n" for v in verdicts))
    (tmp_path / "approvals.jsonl").write_text("".join(json.dumps(a) + "\n" for a in approvals))
    (tmp_path / "corrections.jsonl").write_text("".join(json.dumps(c) + "\n" for c in corrections))
    return tmp_path


def fix(approved_by="owner", bid="s1", fid=1, before=("A claim.", "A quote.", "bill"), after=("A fixed claim.", "A longer quote.", "bill")):
    return {"bill": bid, "fact": fid, "before": dict(zip(FG.FIELDS, before)), "after": dict(zip(FG.FIELDS, after)), "approved_by": approved_by}


def test_the_claim_key_is_the_one_the_checker_uses():
    assert FG.claim_key("s1", "A claim.", "A quote.", "bill") == PINNED


def test_every_claim_published_today_is_in_the_baseline_so_nothing_live_is_removed():
    ok = FG.cleared()
    drop = json.loads((L.latest_dir() / "bills.json").read_text())
    shown, held = FG.apply(drop, ok)
    assert held == [] and shown == drop
    base = json.loads((ROOT / "factcheck" / "results" / "published_before_checker.json").read_text())
    assert base["count"] == len(base["keys"]) == sum(len((b.get("key_facts") or {}).get("facts", [])) for b in drop) == 506


def test_a_new_claim_is_held_until_verified_or_approved(tmp_path):
    k = FG.claim_key("s1", "A claim.", "A quote.", "bill")
    held_now = FG.apply([bill()], FG.cleared(results(tmp_path)))
    assert held_now[0][0]["key_facts"] is None and held_now[1] == [{"bill": "s1", "key": k, "fact": 1}]
    verified = results(tmp_path, verdicts=[{"key": k, "status": "Verified"}])
    assert FG.apply([bill()], FG.cleared(verified))[1] == []
    approved = results(tmp_path, approvals=[{"key": k, "approved_by": "owner", "date": "2026-12-12"}])
    assert FG.apply([bill()], FG.cleared(approved))[1] == []
    unsigned = results(tmp_path, approvals=[{"key": k}])
    assert FG.apply([bill()], FG.cleared(unsigned))[1], "an approval must name who approved it"


def test_the_latest_verdict_counts(tmp_path):
    k = FG.claim_key("s1", "A claim.", "A quote.", "bill")
    later_doubt = results(tmp_path, verdicts=[{"key": k, "status": "Verified"}, {"key": k, "status": "Potentially Incorrect"}])
    assert FG.apply([bill()], FG.cleared(later_doubt))[1], "a later doubt holds a new claim again"


def test_an_existing_claim_stays_even_if_the_checker_doubts_it(tmp_path):
    k = FG.claim_key("s1", "A claim.", "A quote.", "bill")
    doubted = results(tmp_path, baseline=[k], verdicts=[{"key": k, "status": "Potentially Incorrect"}])
    assert FG.apply([bill()], FG.cleared(doubted))[1] == [], "existing claims are reported, never removed automatically"


def test_only_uncleared_facts_are_left_out(tmp_path):
    a = {"id": 1, "claim": "Old.", "quote": "q1", "source": "bill"}
    b = {"id": 2, "claim": "New.", "quote": "q2", "source": "bill"}
    ok = FG.cleared(results(tmp_path, baseline=[FG.claim_key("s1", "Old.", "q1", "bill")]))
    shown, held = FG.apply([bill(facts=[a, b])], ok)
    assert shown[0]["key_facts"]["facts"] == [a] and [h["fact"] for h in held] == [2]


def test_a_changed_word_makes_a_new_claim(tmp_path):
    ok = FG.cleared(results(tmp_path, baseline=[FG.claim_key("s1", "A claim.", "A quote.", "bill")]))
    reworded = bill(facts=[{"id": 1, "claim": "A claim!", "quote": "A quote.", "source": "bill"}])
    assert FG.apply([reworded], ok)[1]


def test_held_explanation_text_is_removed_and_marked_held(tmp_path):
    shown, held = FG.apply([bill(facts=[], explanations=[{"id": "p1", "status": "verified", "text": "AI text."}])], FG.cleared(results(tmp_path)))
    assert shown[0]["explanations"] == [{"id": "p1", "status": "held", "text": None}] and len(held) == 1


def test_the_supervisor_recounts_the_gate(tmp_path):
    drop = [bill(), bill("s2", facts=[{"id": 1, "claim": "Old.", "quote": "q", "source": "bill"}])]
    raw = json.dumps(drop).encode()
    base = [FG.claim_key("s2", "Old.", "q", "bill")]
    res = results(tmp_path, baseline=base)
    shown, _ = FG.apply(drop, FG.cleared(res))
    assert SV.site_factcheck_gate_check(drop, json.dumps(shown).encode(), raw, res).ok
    assert not SV.site_factcheck_gate_check(drop, raw, raw, res).ok, "an uncleared claim published unchanged is caught"
    leaked = json.loads(json.dumps(shown))
    leaked[1]["title"] = "Changed."
    assert not SV.site_factcheck_gate_check(drop, json.dumps(leaked).encode(), raw, res).ok, "anything else changed is caught"
    everything = results(tmp_path, baseline=base + [FG.claim_key("s1", "A claim.", "A quote.", "bill")])
    assert SV.site_factcheck_gate_check(drop, raw, raw, everything).ok


def test_the_site_code_never_imports_the_checker():
    src = ROOT / "src" / "civicalign"
    offenders = [p.name for p in src.rglob("*.py") if re.search(r"^\s*(from|import)\s+factcheck\b", p.read_text(), re.M)]
    assert offenders == []


def test_the_build_publishes_the_gate_and_its_count():
    s = (ROOT / "src" / "civicalign" / "build_site.py").read_text()
    assert "FG.apply(" in s and "FG.correct(" in s and 'core["meta"]["factcheck"] = {"held": len(held)}' in s
    assert "site_factcheck_gate_check(" in (ROOT / "src" / "civicalign" / "agents" / "supervisor.py").read_text()


# Corrections (owner's instructions, 2026-12-12): prepared for approval, applied only once a person approves them; the
# legislative drop is never edited.

def test_a_correction_changes_nothing_until_a_person_approves_it(tmp_path):
    res = results(tmp_path, baseline=[FG.claim_key("s1", "A claim.", "A quote.", "bill")], corrections=[fix(approved_by=None)])
    assert FG.corrections(res) == []
    fixed, done = FG.correct([bill()], FG.corrections(res))
    assert fixed == [bill()] and done == []


def test_an_approved_correction_replaces_only_the_wording_and_is_cleared(tmp_path):
    other = {"id": 2, "claim": "Other.", "quote": "q2", "source": "bill", "side": "fails", "must_say": False}
    drop = [bill(facts=[{"id": 1, "part": "Sec. 2", "claim": "A claim.", "quote": "A quote.", "source": "bill", "side": "passes", "must_say": True}, other])]
    res = results(tmp_path, baseline=[FG.claim_key("s1", "A claim.", "A quote.", "bill"), FG.claim_key("s1", "Other.", "q2", "bill")], corrections=[fix()])
    fixed, done = FG.correct(drop, FG.corrections(res))
    assert len(done) == 1
    assert fixed[0]["key_facts"]["facts"][0] == {"id": 1, "part": "Sec. 2", "claim": "A fixed claim.", "quote": "A longer quote.", "source": "bill", "side": "passes", "must_say": True}
    assert fixed[0]["key_facts"]["facts"][1] == other
    shown, held = FG.apply(fixed, FG.cleared(res))
    assert held == [] and shown == fixed, "the approved new wording is cleared, so nothing is held"
    assert drop[0]["key_facts"]["facts"][0]["claim"] == "A claim.", "the drop itself is not changed"


def test_a_correction_never_lands_on_text_it_was_not_written_for(tmp_path):
    with pytest.raises(FG.CorrectionError):
        FG.correct([bill()], [fix(before=("A different claim.", "A quote.", "bill"))])
    with pytest.raises(FG.CorrectionError):
        FG.correct([bill()], [fix(fid=9)])
    with pytest.raises(FG.CorrectionError):
        FG.correct([bill()], [fix(), fix()])


def test_the_supervisor_recounts_approved_corrections(tmp_path):
    drop = [bill()]
    raw = json.dumps(drop).encode()
    res = results(tmp_path, baseline=[FG.claim_key("s1", "A claim.", "A quote.", "bill")], corrections=[fix()])
    fixed, _ = FG.correct(drop, FG.corrections(res))
    shown, _ = FG.apply(fixed, FG.cleared(res))
    assert SV.site_factcheck_gate_check(drop, json.dumps(shown).encode(), raw, res).ok
    assert not SV.site_factcheck_gate_check(drop, raw, raw, res).ok, "an approved correction that wasn't published is caught"
    wrong = json.loads(json.dumps(shown))
    wrong[0]["key_facts"]["facts"][0]["claim"] = "Something else."
    assert not SV.site_factcheck_gate_check(drop, json.dumps(wrong).encode(), raw, res).ok, "other wording is caught"
    stale = results(tmp_path, corrections=[fix(before=("Not in the drop.", "A quote.", "bill"))])
    assert not SV.site_factcheck_gate_check(drop, raw, raw, stale).ok, "a correction that doesn't match the drop is caught"
    proposed = results(tmp_path, baseline=[FG.claim_key("s1", "A claim.", "A quote.", "bill")], corrections=[fix(approved_by=None)])
    assert SV.site_factcheck_gate_check(drop, raw, raw, proposed).ok, "an unapproved correction leaves the published copy as it is"


def test_the_proposed_corrections_match_the_drop_and_keep_the_fact_otherwise():
    rows = [json.loads(x) for x in (ROOT / "factcheck" / "results" / "corrections.jsonl").read_text().splitlines() if x.strip()]
    drop = {b["id"]: b for b in json.loads((L.latest_dir() / "bills.json").read_text())}
    assert rows and len({(c["bill"], c["fact"]) for c in rows}) == len(rows)
    for c in rows:
        f = next(f for f in drop[c["bill"]]["key_facts"]["facts"] if f["id"] == c["fact"])
        assert {k: f[k] for k in FG.FIELDS} == c["before"], f"{c['bill']} fact {c['fact']}: 'before' must be the published wording"
        assert c["after"]["source"] == c["before"]["source"] and c["after"] != c["before"]
        assert c["official_sources"] and all(s["url"].startswith("https://www.govinfo.gov/") and s["words"] for s in c["official_sources"])
    every = {c["bill"] + str(c["fact"]) for c in rows}
    fixed, done = FG.correct(list(drop.values()), [dict(c, approved_by="test") for c in rows])
    assert {c["bill"] + str(c["fact"]) for c in done} == every
    changed = [(b["id"], f["id"]) for b, o in zip(fixed, drop.values()) for f, g in zip((b.get("key_facts") or {}).get("facts", []), (o.get("key_facts") or {}).get("facts", [])) if f != g]
    assert sorted(changed) == sorted((c["bill"], c["fact"]) for c in rows), "nothing else on the site changes"
