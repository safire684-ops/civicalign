"""Hold new AI-written claims off the site until they are checked (the owner's policy, 2026-12-12).

An AI-written claim (a bill fact in `key_facts`, or the text of an explanation part) is published only if:
  * it was already published when the fact checker arrived (factcheck/results/published_before_checker.json).
    These stay up: the fact checker reports on them for a person to review, and nothing removes or rewrites
    them automatically; or
  * the fact checker's latest AI review found it Verified against the official text it cites
    (factcheck/results/ai_verdicts.jsonl, committed by a person after the review); or
  * a person approved it (factcheck/results/approvals.jsonl); or
  * it is the new wording of a correction a person approved (factcheck/results/corrections.jsonl).
Anything else is held: a held bill fact is left out, and a held explanation part keeps no text, so the page says it
is being checked. A bill whose facts are all held shows no facts.

Corrections: the bill facts come from the legislative drop, which is kept byte for byte and never edited. A correction
names one fact, its exact current wording ("before") and its new wording ("after"). Only a row with `approved_by` is
applied; any other row is a proposal and changes nothing. A correction is applied only to a fact that still reads exactly
as its "before"; if the drop no longer matches, the build stops rather than publish text the correction wasn't written for.

This module only reads the checker's committed results. It never runs the checker, and the checker never imports
CivicAlign, so each stays independent of the other. The claim key below is computed the same way in
factcheck/text.py; a test in each code base pins one example so they can't drift apart.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from .config import ROOT

RESULTS = ROOT / "factcheck" / "results"


def claim_key(bill_id: str, claim: str | None, quote: str | None, source: str | None) -> str:
    return hashlib.sha256(json.dumps([bill_id, claim, quote, source], ensure_ascii=False).encode()).hexdigest()


def _lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def cleared(results: Path = RESULTS) -> set[str]:
    """The keys of AI-written claims that may be shown."""
    base = results / "published_before_checker.json"
    ok = set(json.loads(base.read_text())["keys"]) if base.exists() else set()
    latest = {}
    for v in _lines(results / "ai_verdicts.jsonl"):
        latest[v["key"]] = v["status"]
    ok |= {k for k, s in latest.items() if s == "Verified"}
    ok |= {a["key"] for a in _lines(results / "approvals.jsonl") if a.get("approved_by")}
    ok |= {claim_key(c["bill"], c["after"]["claim"], c["after"]["quote"], c["after"]["source"]) for c in corrections(results)}
    return ok


class CorrectionError(RuntimeError):
    pass


FIELDS = ("claim", "quote", "source")


def corrections(results: Path = RESULTS) -> list[dict]:
    """The corrections a person approved. A row without `approved_by` is only a proposal."""
    return [c for c in _lines(results / "corrections.jsonl") if c.get("approved_by")]


def correct(bills: list[dict], rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """(bills with the approved corrections applied, the corrections applied). Only claim, quote and source change."""
    want = {(c["bill"], c["fact"]): c for c in rows}
    if len(want) != len(rows):
        raise CorrectionError("two approved corrections name the same fact")
    out, done = [], []
    for b in bills:
        b2 = copy.deepcopy(b)
        for f in (b2.get("key_facts") or {}).get("facts", []):
            c = want.get((b["id"], f.get("id")))
            if c is None:
                continue
            if {k: f.get(k) for k in FIELDS} != {k: c["before"][k] for k in FIELDS}:
                raise CorrectionError(f"{b['id']} fact {f.get('id')} no longer reads as the correction's 'before'")
            f.update({k: c["after"][k] for k in FIELDS})
            done.append(c)
        out.append(b2)
    missing = sorted(set(want) - {(c["bill"], c["fact"]) for c in done})
    if missing:
        raise CorrectionError(f"approved corrections name facts that aren't in the drop: {missing}")
    return out, done


def apply(bills: list[dict], ok: set[str]) -> tuple[list[dict], list[dict]]:
    """(bills with uncleared AI-written claims held, the held claims)."""
    out, held = [], []
    for b in bills:
        b2 = copy.deepcopy(b)
        k = b2.get("key_facts")
        if k:
            keep = []
            for f in k.get("facts", []):
                key = claim_key(b["id"], f.get("claim"), f.get("quote"), f.get("source"))
                (keep if key in ok else held).append(f if key in ok else {"bill": b["id"], "key": key, "fact": f.get("id")})
            k["facts"] = keep
            if not keep:
                b2["key_facts"] = None
        for e in b2.get("explanations") or []:
            if e.get("text") and claim_key(b["id"], e["text"], None, "explanation") not in ok:
                held.append({"bill": b["id"], "key": claim_key(b["id"], e["text"], None, "explanation"), "part": e.get("id")})
                e["text"], e["status"] = None, "held"
        out.append(b2)
    return out, held
