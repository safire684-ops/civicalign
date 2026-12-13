"""The AI stage: Claude reviews each AI-written claim against official sources, statement by statement.

It runs on a computer signed in to Claude Code (the owner's subscription), never on GitHub, and never with an API
key: every API key, server address and cloud-provider setting is removed before Claude is started, so it can only
use its own sign-in. It runs with no tools, no settings and nothing piped in, from an empty folder.

For each claim Claude gets numbered official sources (see evidence.py): the source the claim cites in the right
version, the bill's own text, each law the bill changes as it stood before this Congress and as it stands today, the
rule a resolution names, the bill's official status, and more passages of long documents. Claude splits the claim
into its material statements, each "legislative", "background" (a plain-language explanation of a term) or
"without_bill" (what the law would be without the bill), and marks each supported, contradicted, a material or minor
omission, outdated, or not in the sources, quoting the source word for word. Background explanations the sources
don't settle are checked again against official definitions (U.S. Code sections or .gov pages). This program, not
Claude, then decides the verdict (see combine for the owner's rules):
  Potentially Incorrect   a statement is factually contradicted by the sources;
  Material Omission       a statement leaves out a condition that significantly changes its meaning;
  Outdated                a statement was true when the bill was considered, but no longer is;
  Unable to Verify        a statement isn't settled by the sources (unsupported, not shown false);
  Minor Omission          a statement leaves out only a narrow exception;
  Background Not Yet Verified   only a background explanation lacks official support;
  Supported by Legislative and Regulatory Sources   a "without this bill" conclusion; court decisions not checked;
  Verified                every material statement is supported by words really in the sources.

Verdicts are appended to results/ai_verdicts.jsonl. Nothing here edits the website: a person reviews the verdicts
and commits them, and the website only ever reads that file.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import evidence as E
from . import official as O
from .fetch import Fetcher, SourceError
from .model import (BACKGROUND_PENDING, CheckResult, DISAGREEMENT, INCORRECT, LEGISLATIVE_ONLY, MATERIAL_OMISSION, MINOR, MINOR_OMISSION,
                    MODERATE, OUTDATED, SERIOUS, UNVERIFIABLE, VERIFIED, not_run)
from .site import Site
from .text import Text, claim_key, excerpt, normal

RESULTS = Path(__file__).resolve().parent / "results"
LEDGER = RESULTS / "ai_verdicts.jsonl"
PROMPT_VERSION = "fc-facts-9"
AI_STATUSES = (VERIFIED, INCORRECT, MATERIAL_OMISSION, OUTDATED, MINOR_OMISSION, UNVERIFIABLE, BACKGROUND_PENDING, LEGISLATIVE_ONLY)
COURTS_NOT_CHECKED = "Court decisions not checked"
# Most to least serious, for putting disagreements in review order. Only for priority: never taken as the result.
STRICTNESS = (INCORRECT, MATERIAL_OMISSION, OUTDATED, UNVERIFIABLE, MINOR_OMISSION, BACKGROUND_PENDING, LEGISLATIVE_ONLY, VERIFIED)
NEEDS_JUDICIAL = "concerns judicial review, constitutionality or a court ruling, so it needs judicial evidence, which this checker can't search yet"
WHOLE_UP_TO = 20000      # a cited document this short is shown whole
AROUND = 3000            # otherwise, this many characters either side of the quoted words
# Keys that would make the Claude command line bill an API account instead of the signed-in subscription.
PAID_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")
# Anything that could send the request elsewhere or bill another account is removed, so Claude Code can only use
# its own sign-in: API keys and tokens, cloud-provider switches, a different server address (ANTHROPIC_BASE_URL),
# and settings inherited from another Claude Code session that started this program.
DROPPED_PREFIXES = ("ANTHROPIC_", "CLAUDE", "AWS_", "GOOGLE_", "VERTEX_", "AZURE_")


def clean_env(environ=None) -> dict:
    environ = os.environ if environ is None else environ
    return {k: v for k, v in environ.items() if k not in PAID_KEYS and not k.upper().startswith(DROPPED_PREFIXES) and k != "AI_AGENT"}

SYSTEM = """You are an independent fact checker for CivicAlign, a nonpartisan website about the U.S. Senate.
You check claims that another AI wrote about a bill or resolution. For each claim you get numbered official sources
[S1], [S2], ...: the source the claim cites, and where relevant the bill's own text, the law it changes as it stood
before the bill and as it stands today, laws the cited text refers to without changing them, the rule a resolution
names, and the bill's official status. Use ONLY these sources: no outside knowledge, and assume nothing they don't
say. When a claim describes what a law the bill refers to provides (for example "voters with a federal right to vote
other than in person"), check it against that law's own words, not only against the bill's reference to it.

Split each claim into every material statement it makes: each number, amount, date, person, body, program, section,
condition, limit, effect, comparison, attribution ("X estimated..."), and each statement about what happens with or
without the bill. Give each statement a "kind":
- "legislative": what a bill, law or rule says or does, or any other fact about it.
- "background": a plain-language explanation of what a term, program, body or procedure is in general (for example
  "a fiscal year is the federal budget year"), not what this bill does. A short definition is supported if it is an
  accurate plain-language version of the term as the claim uses it; it need not give every detail (dates, history,
  full legal scope) that the claim's point doesn't depend on. Put the term explained in "term". If the
  sources don't settle it, mark it not_in_sources and list in "where_defined" up to two official places that define
  it: a U.S. Code section ("7 U.S.C. 2012") or a government web page (an https address ending in .gov). The program
  opens them and asks you about them separately. Otherwise "where_defined" is [].
- "without_bill": what the law or rule would be if the bill failed or had not passed.
For each statement give one finding:
- "supported": a source states it, or it follows directly from a source's words, with nothing left out that
  matters. A gloss is supported if it is a fair plain-language version of the source's words.
- "contradicted": a source shows it is factually wrong. Set "problem" to "wrong" (the source says otherwise),
  "overstated" (it says more or less than the source does) or "wrong_attribution" (wrong body, person or section).
- "material_omission": true as far as it goes, but it leaves out a NECESSARY condition, limit or exception: one
  without which a reader would be misled about what the bill does, who or what is covered, when, or the effect.
- "minor_omission": true as far as it goes, and it leaves out only a narrow exception or detail that doesn't
  substantially change its overall meaning.
- "outdated": it was true when the bill was considered, but the sources show it is no longer true today (for
  example "current law says X" when the bill's official status shows it later became law and changed X). Quote the
  words that show the change, and explain it in "significance". Use "contradicted" only for statements that were
  wrong when written.
For every omission set "omitted" to "necessary_condition" (the statement misleads without it) or
"optional_background" (extra explanation or detail the statement doesn't depend on); otherwise "omitted" is "".
Leaving out optional background is never a material omission: an accurate, concise plain-language definition that
leaves out only optional background is supported. But every exception, condition or limit that the bill or law
itself attaches to the rule a statement describes must be examined as a necessary condition, never dismissed as
optional background. Whether leaving it out is a material or a minor omission depends on how much it changes the
statement's meaning: do not treat every missing exception as material (a narrow exception that changes little is
minor).
- "not_in_sources": the sources don't settle it either way. Never call a statement contradicted or incomplete just
  because the sources don't mention something.
A "without_bill" statement may be supported by combining two sources even if neither states the conclusion, but
only if ALL of these hold: "source"/"evidence" quote the existing law or rule (as it stood before this Congress, or
the rule as published); "bill_source"/"bill_evidence" quote the bill's own text that would change it; "reasoning"
explains how the two lead to the conclusion; and you checked the sources for an expiration date, a later amendment
(today's version of the law), the bill's actual outcome (its official status) or any other later action that changes
the conclusion. Do not assume a law or rule would stay unchanged indefinitely: if it has an end date, the statement
must account for it. In "today", say what the sources show is in effect now, kept apart from what would have
happened at the time of the vote (for example "the bill became Public Law 119-5, so the rule no longer applies").
If the conclusion depends on anything the sources don't show, it is not_in_sources. For other kinds, "bill_source",
"bill_evidence", "reasoning" and "today" are "".
Set "courts" to true if the statement's truth depends on judicial review, constitutionality or a court ruling (for
example what courts may or may not review), not merely on which words a bill strikes or inserts.
The site shows each claim together with other facts about the same bill. Before you record an omission, check those
other facts [F1], [F2], ...: only if one of them accurately and clearly explains every relevant omitted condition or
exception, still record the omission, but set "covered_by" to that fact's label and copy into "covered_words" the
exact words of that fact that state it. Partial coverage is not enough: a fact that explains only part of it (for
example one of two exceptions) doesn't cover it, so leave "covered_by" "" and say in "significance" which part the
page states.
Otherwise leave both "". Never use the other facts as evidence, and never excuse a contradiction with them.
QUALIFYING WORDS: some claims list qualifying words the program found in the cited text next to the quoted words,
[Q1], [Q2], ... (for example "Except as provided in this title", "unless", "subject to", "only if"). They often
limit the rule the claim describes, and a claim that drops one can overstate it. For each, find in the sources what it
refers to (for example the exceptions "this title" provides) and answer in "qualifiers" with its id and a "handling":
"reflected" (the claim states the limit: copy the claim's own words that state it into "claim_words"),
"material_omission" or "minor_omission" (the claim leaves it out; explain in "significance", and set "covered_by" and
"covered_words" as above if another fact on the page states it), or "not_material" (explain in "significance" why it
doesn't limit what this claim says, for example because it governs a different paragraph). A qualifier left
unanswered keeps the claim from being Verified. For claims with no [Q] list, "qualifiers" is [].
EVIDENCE IS REQUIRED for every statement except not_in_sources: for a supported statement, the source words that
support it; for a contradiction or omission, the source words that show the problem or the omitted condition. Copy
the words exactly as they appear, character for character, without dropping or changing any word (at most 80 words;
join separate pieces with " ... "), and name the source label in "source". A statement whose evidence isn't found
word for word in that source is treated as not in the sources. "problem" is "" except for contradictions. In
"significance", explain for contradictions and omissions what is wrong or left out and how much it changes the
meaning; leave it "" for supported and not_in_sources statements. Answer for every claim id you were given."""

DEFINE_SYSTEM = """You are an independent fact checker for CivicAlign, a nonpartisan website about the U.S. Senate.
You check plain-language background explanations of terms against official definition sources [D1], [D2], ...
Use ONLY these sources. Each explanation comes with the claim it appears in. An explanation is there to help an
ordinary reader follow that claim, and is judged by that: it is materially incomplete only if, without the missing
part, the reader would misunderstand the claim itself (what the bill does, who or what is covered, when, or the
effect). Exact dates, numbers, history, technical scope or legal mechanics of the term that the claim's point doesn't
depend on are optional background: for example "a fiscal year is the federal budget year" needs no dates in a claim
that only names a fiscal year. For each explanation give one finding:
- "supported": a source defines or describes the term so that the explanation is an accurate, fair plain-language
  version of it, with nothing left out that would mislead an ordinary reader;
- "contradicted": a source shows the explanation is factually wrong; explain how in "significance";
- "material_omission": accurate as far as it goes, but it leaves out a NECESSARY part of the meaning, so an
  ordinary reader would misunderstand the claim; explain in "significance" what they would get wrong;
- "minor_omission": accurate, leaving out only a detail that doesn't substantially change its meaning; explain in
  "significance";
- "not_in_sources": the sources don't settle it.
An accurate, concise plain-language definition is supported even if the official definition gives more detail
(dates, history, full legal scope): leaving out optional background is not an omission. For an omission, set
"omitted" to "necessary_condition" or "optional_background"; otherwise "".
For every finding except not_in_sources, copy into "evidence" the source's exact words (at most 60 words; join pieces with
" ... ") and name its label in "source". Answer for every explanation id you were given."""
DEFINE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdicts"],
                 "properties": {"verdicts": {"type": "array", "items": {
                     "type": "object", "additionalProperties": False,
                     "required": ["id", "finding", "source", "evidence", "significance", "omitted"],
                     "properties": {"id": {"type": "integer"},
                                    "finding": {"type": "string", "enum": ["supported", "contradicted", "material_omission", "minor_omission", "not_in_sources"]},
                                    "source": {"type": "string"}, "evidence": {"type": "string"},
                                    "significance": {"type": "string"},
                                    "omitted": {"type": "string", "enum": ["", "necessary_condition", "optional_background"]}}}}}}

STATEMENT_FINDINGS = ("supported", "contradicted", "material_omission", "minor_omission", "outdated", "not_in_sources")
PROBLEMS = ("", "wrong", "overstated", "wrong_attribution")
PROBLEM_WORDS = {"wrong": "the source says otherwise", "overstated": "overstated or understated", "wrong_attribution": "wrong attribution"}
NEEDS_EVIDENCE = ("supported", "contradicted", "material_omission", "minor_omission", "outdated")
PROBLEM_FINDINGS = ("contradicted", "material_omission", "minor_omission", "outdated")
KINDS = ("legislative", "background", "without_bill")
OMITTED = ("", "necessary_condition", "optional_background")
HANDLINGS = ("reflected", "material_omission", "minor_omission", "not_material")
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdicts"],
          "properties": {"verdicts": {"type": "array", "items": {
              "type": "object", "additionalProperties": False, "required": ["id", "statements", "summary", "qualifiers"],
              "properties": {"id": {"type": "integer"}, "summary": {"type": "string"},
                             "qualifiers": {"type": "array", "items": {
                                 "type": "object", "additionalProperties": False,
                                 "required": ["id", "handling", "claim_words", "significance", "covered_by", "covered_words"],
                                 "properties": {"id": {"type": "string"}, "handling": {"type": "string", "enum": list(HANDLINGS)},
                                                "claim_words": {"type": "string"}, "significance": {"type": "string"},
                                                "covered_by": {"type": "string"}, "covered_words": {"type": "string"}}}},
                             "statements": {"type": "array", "items": {
                                 "type": "object", "additionalProperties": False,
                                 "required": ["statement", "kind", "finding", "source", "evidence", "problem", "significance",
                                              "covered_by", "covered_words", "term", "where_defined", "bill_source",
                                              "bill_evidence", "reasoning", "today", "courts", "omitted"],
                                 "properties": {"statement": {"type": "string"},
                                                "kind": {"type": "string", "enum": list(KINDS)},
                                                "term": {"type": "string"},
                                                "where_defined": {"type": "array", "items": {"type": "string"}},
                                                "bill_source": {"type": "string"}, "bill_evidence": {"type": "string"},
                                                "reasoning": {"type": "string"}, "today": {"type": "string"},
                                                "courts": {"type": "boolean"},
                                                "omitted": {"type": "string", "enum": list(OMITTED)},
                                                "finding": {"type": "string", "enum": list(STATEMENT_FINDINGS)},
                                                "source": {"type": "string"}, "evidence": {"type": "string"},
                                                "problem": {"type": "string", "enum": list(PROBLEMS)},
                                                "significance": {"type": "string"},
                                                "covered_by": {"type": "string"}, "covered_words": {"type": "string"}}}}}}}}}


def claims(site: Site, bills: list[dict] | None = None) -> list[dict]:
    """Every AI-written claim: the bill facts and the text of any explanation parts. By default the ones the site
    publishes; `bills` (for example a newly imported bills.json) covers claims the site is still holding back."""
    out = []
    for b in bills if bills is not None else site.files.get("bills") or []:
        k = b.get("key_facts") or {}
        page = [{"label": f"F{f.get('id')}", "claim": f.get("claim") or ""} for f in k.get("facts", [])]
        for f in k.get("facts", []):
            out.append({"page": [x for x in page if x["label"] != f"F{f.get('id')}"], "key": claim_key(b["id"], f.get("claim"), f.get("quote"), f.get("source")), "bill": b["id"], "label": b["label"],
                        "type": b["type"], "number": b["number"], "version": k.get("text_version") or b.get("text_version"),
                        "id": f.get("id"), "claim": f.get("claim"), "quote": f.get("quote"), "source": f.get("source"),
                        "must_say": bool(f.get("must_say")), "side": f.get("side"), "part": f.get("part"), "where": site.link(f"bills/{b['id']}")})
        for n, e in enumerate(b.get("explanations") or []):
            if e.get("text"):
                out.append({"key": claim_key(b["id"], e.get("text"), None, "explanation"), "bill": b["id"], "label": b["label"],
                            "type": b["type"], "number": b["number"], "version": b.get("text_version"), "id": f"explanation-{n}",
                            "claim": e.get("text"), "quote": None, "source": "bill", "must_say": True, "part": None, "page": page, "where": site.link(f"bills/{b['id']}")})
    return out


def read_ledger(path: Path = LEDGER) -> dict[str, dict]:
    """The latest verdict for each claim key."""
    latest = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                v = json.loads(line)
                latest[v["key"]] = v
    return latest


def recorded(site: Site, path: Path = LEDGER) -> list[CheckResult]:
    """The AI stage's committed verdicts for the claims the site publishes today, as a check in the daily report."""
    title = "AI review of AI-written bill facts and explanations (signed-in Claude Code, run separately)"
    cs, done = claims(site), read_ledger(path)
    have = [c for c in cs if c["key"] in done]
    held = ((site.core.get("meta") or {}).get("factcheck") or {}).get("held")
    if not have:
        res = not_run("ai_claims", title, "ai", f"the AI stage hasn't checked any of the {len(cs)} AI-written claims yet; "
                      "run `python -m factcheck ai` on a computer signed in to Claude Code")
        if held:
            res.notes.append(f"The site is holding back {held} newer AI-written claims until they are verified or approved.")
        return [res]
    r = CheckResult("ai_claims", title, "ai")
    for c in have:
        v = done[c["key"]]
        if v["status"] == VERIFIED:
            r.ok()
        else:
            basis = v.get("priority") if v["status"] == DISAGREEMENT else v["status"]
            severity = {INCORRECT: SERIOUS if c["must_say"] else MODERATE, MATERIAL_OMISSION: MODERATE,
                        MINOR_OMISSION: MINOR, OUTDATED: MODERATE, BACKGROUND_PENDING: MINOR, LEGISLATIVE_ONLY: MINOR}.get(basis, MODERATE)
            r.flag(status=v["status"], severity=severity,
                   claim=c["claim"], where=c["where"], sources=[v.get("source_url") or c["where"]], evidence=v.get("evidence") or "(none quoted)",
                   reason=f"AI review ({v['checked_at'][:10]}, {v.get('model') or 'Claude'}): {v['reason']}")
    if held:
        r.notes.append(f"The site is holding back {held} newer AI-written claims until they are verified or approved.")
    last = max(done[c["key"]]["checked_at"] for c in have)[:10]
    r.notes.append(f"{len(have)} of {len(cs)} AI-written claims have an AI verdict (latest run {last}); {len(cs) - len(have)} are not yet checked.")
    return [r]


def summary(site: Site, path: Path = LEDGER) -> dict:
    """How far the AI review has got, for part 2 and part 3 of the report."""
    cs, done = claims(site), read_ledger(path)
    have = [done[c["key"]] for c in cs if c["key"] in done]
    return {"claims": len(cs), "reviewed": len(have), "verified": sum(1 for v in have if v["status"] == VERIFIED),
            "flagged": sum(1 for v in have if v["status"] != VERIFIED),
            "last_run": max((v["checked_at"] for v in have), default="")[:10] or None,
            "held_on_site": ((site.core.get("meta") or {}).get("factcheck") or {}).get("held", 0)}


def merge_reviews(first: Path, second: Path, out: Path) -> dict:
    """Combine two independent AI reviews of the same claims (owner's decision, 2026-12-12). Where both reached the
    same result, that is the result. Where they differ, the result is "AI Review Disagreement - Human Review
    Required": the stricter of the two is recorded only as `priority`, to order the human review, and both reviews
    (statements, evidence, sources, explanations) are kept in `reviews`. Claims reviewed only once are left out.
    Writes `out` (replacing it) and returns the counts."""
    a, b = read_ledger(first), read_ledger(second)
    rows, tally = [], defaultdict(int)
    for key in [k for k in a if k in b]:
        r1, r2 = a[key], b[key]
        agreed = r1["status"] == r2["status"]
        priority = min((r1["status"], r2["status"]), key=lambda s: STRICTNESS.index(s) if s in STRICTNESS else 0)
        row = {k: r1[k] for k in ("key", "bill", "fact", "claim", "source", "source_url", "model", "prompt")}
        row.update(status=r1["status"] if agreed else DISAGREEMENT, agreed=agreed, priority=priority,
                   checked_at=max(r1["checked_at"], r2["checked_at"]),
                   reason=r1["reason"] if agreed else f"Review 1: {r1['status']}. {r1['reason']} || Review 2: {r2['status']}. {r2['reason']}",
                   evidence=r1["evidence"] if agreed else f"Review 1: {r1['evidence']} || Review 2: {r2['evidence']}",
                   reviews=[r1, r2])
        rows.append(row)
        tally[row["status"]] += 1
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    return dict(tally, only_once=len(set(a) ^ set(b)))


def _prompt(label: str, items: list[dict]) -> str:
    parts = [f"Bill: {label}. Check every material statement in each claim against that claim's sources.\n"]
    for c in items:
        parts.append(f"=== Claim id {c['n']} ===\nClaim: {c['claim']}\nWords it cites: {c['quote'] or '(none)'}\n{c.get('note', '')}")
        if c.get("qualifiers"):
            parts.append("Qualifying words next to the quoted words in S1 that the claim doesn't seem to reflect (answer each in \"qualifiers\"):\n"
                         + "\n".join(f"[{q['label']}] \"{q['words']}\"" for q in c["qualifiers"]) + "\n")
        if c.get("page"):
            parts.append("Other facts shown on the same bill page (use ONLY to see whether an omission is covered there):\n"
                         + "\n".join(f"[{x['label']}] {x['claim']}" for x in c["page"]) + "\n")
        for src in c["sources"]:
            parts.append(f"[{src['label']}] {src['title']}\n{src['text']}\n")
    return "\n".join(parts)


def _locate(st: dict, label_key: str, evidence_key: str, texts: dict, roles: dict, allowed=None) -> str | None:
    """The label of the source the evidence is really in: the one named, or else the only other source that has it
    (re-labelled, with a note). `allowed` limits the roles that count."""
    ok = lambda lab: (allowed is None or roles.get(lab) in allowed) and _evidence_in(st.get(evidence_key), texts[lab])
    named = st.get(label_key)
    if named in texts and ok(named):
        return named
    others = [lab for lab in texts if lab != named and ok(lab)]
    if len(others) == 1:
        st["note"] = (st.get("note", "") + f" the AI named {named or 'no source'}, but these words are in {others[0]}").strip()
        st[label_key] = others[0]
        return others[0]
    return None


def qualifier_statements(found: list[dict], answers: list[dict] | None, claim: str) -> list[dict]:
    """The AI's answer for each qualifying word the program found next to the quote ([Q1], ...), as statements that
    combine() decides like any other. The evidence is the qualifier's own words, found by the program, so it is in
    S1. "reflected" counts only if the claim words the AI copies really are in the claim; "not_material" only with
    an explanation. A qualifier the AI didn't answer (or answered without what it needs) isn't settled, so the claim
    can't be Verified."""
    by = {str(a.get("id") or "").strip(): a for a in answers or []}
    out = []
    for q in found:
        a = by.get(q["label"]) or {}
        how, why = a.get("handling"), (a.get("significance") or "").strip()
        base = {"statement": f"Qualifier {q['label']}: \"{q['words']}\"", "kind": "legislative", "source": "S1", "evidence": q["words"],
                "problem": "", "qualifier": q["label"]}
        if how == "reflected" and _evidence_in(a.get("claim_words"), Text(claim or "")):
            out.append({**base, "finding": "supported", "label": f"Qualifier reflected in the claim (\"{a['claim_words'].strip()}\")"})
        elif how in ("material_omission", "minor_omission"):
            out.append({**base, "finding": how, "significance": why, "covered_by": a.get("covered_by") or "",
                        "covered_words": a.get("covered_words") or "", "omitted": "necessary_condition" if how == "material_omission" else ""})
        elif how == "not_material" and why:
            out.append({**base, "finding": "supported", "label": f"Qualifier checked - not material to this claim: {why}"})
        else:
            out.append({**base, "finding": "not_in_sources", "evidence": "",
                        "note": "the program found these qualifying words next to the quoted words, and the AI didn't show how the claim handles them"
                                + (f" (its \"{how}\" answer lacked the claim words or explanation it needs)" if how else "")})
    return out


def combine(statements: list[dict], sources: list[dict], page: list[dict] | None = None) -> tuple[str, list[dict]]:
    """The claim's verdict, decided here from the statement findings, not by the AI. A finding counts only if its
    evidence is really in the sources (else it becomes not_in_sources); an omission also needs its significance
    explained. Owner's rules (2026-12-12):
    * a "without_bill" statement is supported only with the existing law or rule AND the bill's own text, both
      quoted word for word, plus the reasoning and what is in effect today; it is then marked "Court decisions not
      checked";
    * a statement whose truth depends on judicial review, constitutionality or a court ruling can't be supported
      without judicial evidence, which this checker can't search yet;
    * a background explanation the sources (and official definitions) don't settle is "Background - Not Yet
      Verified": it doesn't fail the claim, but the claim isn't Verified either;
    * leaving out optional background is not a material omission: an accurate, concise definition (a "background"
      statement) that leaves out only optional background is supported, and any other statement is at most a minor
      omission. The AI says which an omission is ("omitted"); if it doesn't say, the omission stands as given.
    Then, in this order:
      Potentially Incorrect   any statement is factually contradicted;
      Material Omission       any statement leaves out a condition that significantly changes its meaning;
      Outdated                a statement was true when the bill was considered, but the sources show it no longer is;
      Unable to Verify        any statement isn't settled by the sources (or there are no statements);
      Minor Omission          any statement leaves out only a narrow exception;
      Background Not Yet Verified          a background explanation has no official support yet;
      Supported by Legislative and Regulatory Sources   a "without the bill" conclusion: court decisions not checked;
      Verified                every material statement is supported.
    An omission that another fact on the same bill page states is recorded as covered and doesn't lower the verdict,
    but only if the words the AI copies from that fact really are in it. A materially incomplete claim is never Verified."""
    facts = {x["label"]: Text(x["claim"]) for x in page or []}
    texts = {s["label"]: Text(s["text"]) for s in sources}
    roles = {s["label"]: s.get("role") for s in sources}
    checked = []
    for st in statements:
        st = dict(st)
        st["kind"] = st.get("kind") if st.get("kind") in KINDS else "legislative"
        if st.get("finding") in NEEDS_EVIDENCE:
            if not _locate(st, "source", "evidence", texts, roles):
                st["note"] = f"its evidence isn't in {st.get('source') or 'the sources'}, so the AI's \"{st['finding']}\" isn't used"
                st["finding"] = "not_in_sources"
            elif st["finding"] in ("material_omission", "minor_omission", "outdated") and not (st.get("significance") or "").strip():
                st["note"] = "the AI didn't explain its significance, so it isn't used"
                st["finding"] = "not_in_sources"
        if st.get("finding") in ("material_omission", "minor_omission") and st.get("omitted") == "optional_background":
            if st["kind"] == "background":
                st["note"] = "only optional background is left out, so this accurate short definition counts as supported"
                st["finding"], st["label"] = "supported", "Background - accurate concise definition (optional detail left out)"
            elif st["finding"] == "material_omission":
                st["note"] = "only optional background is left out, so it is at most a minor omission"
                st["finding"] = "minor_omission"
        if st["finding"] == "supported" and st["kind"] == "without_bill":
            missing = []
            if roles.get(st.get("source")) not in E.EXISTING_ROLES:
                missing.append("a quote from the existing law or rule")
            if not _locate(st, "bill_source", "bill_evidence", texts, roles, allowed=("bill",)):
                missing.append("a quote from the bill's own text")
            if not (st.get("reasoning") or "").strip():
                missing.append("the reasoning that connects them")
            if not (st.get("today") or "").strip():
                missing.append("what is in effect today")
            if missing:
                st["note"] = "a \"without this bill\" conclusion needs " + ", ".join(missing) + "; it isn't used"
                st["finding"] = "not_in_sources"
        if st.get("courts") and st["finding"] == "supported":
            st["note"] = f"it {NEEDS_JUDICIAL}"
            st["finding"] = "not_in_sources"
            st["court_limitation"] = True
        if st["finding"] == "supported" and st["kind"] == "without_bill":
            st["label"] = "Supported by legislative and regulatory sources"
            st["court_limitation"] = COURTS_NOT_CHECKED
        if st["finding"] == "not_in_sources" and st["kind"] == "background" and not st.get("court_limitation"):
            st["background_pending"] = True
            st["label"] = "Background - Not Yet Verified"
        if st.get("finding") in ("material_omission", "minor_omission") and (st.get("covered_by") or "").strip():
            other = facts.get(st["covered_by"].strip())
            if other is not None and _evidence_in(st.get("covered_words"), other):
                st["covered"] = True
            else:
                st["note"] = f"the AI said {st['covered_by']} covers this, but the words it copied aren't in that fact, so the omission stands"
        checked.append(st)
    if not checked:
        return UNVERIFIABLE, checked
    found = {st["finding"] for st in checked if not st.get("covered") and not st.get("background_pending")}
    for finding, status in (("contradicted", INCORRECT), ("material_omission", MATERIAL_OMISSION), ("outdated", OUTDATED),
                            ("not_in_sources", UNVERIFIABLE), ("minor_omission", MINOR_OMISSION)):
        if finding in found:
            return status, checked
    if any(st.get("background_pending") for st in checked):
        return BACKGROUND_PENDING, checked
    if any(st.get("court_limitation") == COURTS_NOT_CHECKED for st in checked):
        return LEGISLATIVE_ONLY, checked
    return VERIFIED, checked


def check_background(statements: list[dict], open_text, ask, model: str | None, claim: str = "") -> list[dict]:
    """Second look for background explanations the claim's own sources didn't settle: open the official places the
    AI named (U.S. Code sections or .gov pages), and ask whether they support each explanation. Evidence is checked
    word for word here. Returns the definition sources used, for the record."""
    pending = [st for st in statements if st.get("background_pending") and st.get("where_defined")]
    used, items = [], []
    for st in pending:
        defs = E.definitions(open_text, st.get("term") or "", st.get("where_defined") or [], start=len(used) + 1)
        if defs:
            used += defs
            items.append((st, defs))
    if not items:
        return used
    parts = ["Check each background explanation against its definition sources.\n"]
    for n, (st, defs) in enumerate(items, 1):
        parts.append(f"=== Explanation id {n} ===\nClaim it appears in: {claim or '(not given)'}\nTerm: {st.get('term')}\n"
                     f"Explanation: {st['statement']}\n")
        parts += [f"[{d['label']}] {d['title']}\n{d['text']}\n" for d in defs]
    answers = {v["id"]: v for v in ask("\n".join(parts), model=model, system=DEFINE_SYSTEM, schema=DEFINE_SCHEMA)}
    for n, (st, defs) in enumerate(items, 1):
        v = answers.get(n) or {}
        texts = {d["label"]: Text(d["text"]) for d in defs}
        if v.get("finding") in ("supported", "contradicted", "material_omission", "minor_omission"):
            probe = {"source": v.get("source"), "evidence": v.get("evidence")}
            optional = v["finding"] in ("material_omission", "minor_omission") and v.get("omitted") == "optional_background"
            if _locate(probe, "source", "evidence", texts, {}):
                st.update(finding="supported" if optional else v["finding"], source=probe["source"], evidence=v.get("evidence"),
                          significance=v.get("significance") or "", definition_url=next(d["url"] for d in defs if d["label"] == probe["source"]))
                st.pop("background_pending", None)
                st["label"] = {"supported": "Background - verified by an official definition",
                               "contradicted": "Background - contradicted by an official definition",
                               "material_omission": "Background - material omission, per an official definition",
                               "minor_omission": "Background - minor omission, per an official definition"}[st["finding"]]
                if optional:
                    st["label"] = "Background - verified by an official definition (optional detail left out)"
                if v["finding"] == "contradicted":
                    st["problem"] = "wrong"
    return used


def _explain(summary: str, statements: list[dict]) -> tuple[str, str]:
    marks = {"supported": "supported", "contradicted": "CONTRADICTED", "material_omission": "MATERIAL OMISSION",
             "minor_omission": "minor omission", "outdated": "OUTDATED", "not_in_sources": "not in the sources"}
    lines = []
    for st in statements:
        tag = (st.get("label") or marks[st["finding"]]) + (f": {PROBLEM_WORDS[st['problem']]}" if st["finding"] == "contradicted" and st.get("problem") in PROBLEM_WORDS else "") \
            + (f", covered by {st['covered_by']} on the same page" if st.get("covered") else "") \
            + (f"; {COURTS_NOT_CHECKED}" if st.get("court_limitation") == COURTS_NOT_CHECKED else "")
        why = f" Significance: {st['significance']}" if st["finding"] in PROBLEM_FINDINGS and st.get("significance") else ""
        how = f" Reasoning: {st['reasoning']} Today: {st['today']}" if st.get("kind") == "without_bill" and st["finding"] == "supported" else ""
        lines.append(f"[{tag}] {st['statement']}{why}{how}" + (f" ({st['note']})" if st.get("note") else ""))
    problems = [st for st in statements if st["finding"] in PROBLEM_FINDINGS and not st.get("covered")]
    shown = problems or [st for st in statements if st["finding"] == "supported"]
    evidence = " ... ".join(f"[{st['source']}] {st['evidence']}" + (f" + [{st['bill_source']}] {st['bill_evidence']}" if st.get("bill_evidence") and st["finding"] == "supported" else "")
                            for st in shown if st.get("evidence"))
    return f"{summary} Statements: " + "; ".join(lines), evidence


def ask_claude(prompt: str, model: str | None = None, timeout: int = 600, system: str = SYSTEM, schema: dict = SCHEMA) -> list[dict]:
    """One call to the signed-in Claude Code command line, with no tools and no API key. Returns its verdicts."""
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("the Claude Code command line (`claude`) isn't installed on this computer")
    env = clean_env()
    # Isolated: no tools, no MCP servers, no settings, hooks, skills or project files, run from an empty folder, and
    # nothing on its input (Claude Code adds anything piped to it to the prompt).
    cmd = [exe, "-p", prompt, "--tools", "", "--output-format", "json", "--no-session-persistence", "--strict-mcp-config",
           "--setting-sources", "", "--disable-slash-commands", "--system-prompt", system, "--json-schema", json.dumps(schema)]
    if model:
        cmd += ["--model", model]
    with tempfile.TemporaryDirectory(prefix="factcheck-ai-") as empty:
        out = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout, cwd=empty, stdin=subprocess.DEVNULL)
    try:
        reply = json.loads(out.stdout)
    except ValueError:
        raise RuntimeError(f"Claude Code gave no readable answer: {(out.stderr or out.stdout)[:300]}")
    if reply.get("is_error"):
        raise RuntimeError(f"Claude Code reported an error: {str(reply.get('result'))[:300]}")
    data = reply.get("structured_output")
    if data is None:
        data = json.loads(reply.get("result") or "{}")
    used = ",".join(sorted(reply.get("modelUsage") or {})) or None      # the model that actually answered
    return [{**v, "_model": used} for v in data.get("verdicts", [])]


def _evidence_in(evidence: str, text) -> bool:
    """The AI's evidence must be the official text's own words. Pieces joined by "..." are checked one by one,
    each found exactly or with only spacing, quotation-mark or capital differences."""
    pieces = [p.strip() for p in (evidence or "").split("...") if p.strip(" .")]
    return bool(pieces) and all(text.find(p)[0] is not None for p in pieces)


def _open(fetch: Fetcher, texts: dict, url: str | None):
    if url and url not in texts:
        try:
            texts[url] = O.official_text(fetch, url)
        except SourceError as e:
            texts[url] = e
    return texts.get(url) if url else None


def check(site: Site, fetch: Fetcher, only: set[str] | None = None, limit: int | None = None, model: str | None = None,
          ask=ask_claude, path: Path = LEDGER, redo: bool = False, log=print, bills: list[dict] | None = None,
          per_call: int = 4, keys: set[str] | None = None) -> dict:
    """Check claims one bill at a time and append the verdicts. Claims with a verdict are skipped unless `redo`."""
    done = read_ledger(path)
    todo = [c for c in claims(site, bills) if (redo or c["key"] not in done) and (not only or c["bill"] in only)
            and (keys is None or c["key"] in keys)]
    todo = todo[:limit] if limit else todo
    by_bill, texts, tally = defaultdict(list), {}, defaultdict(int)
    congress = int(site.core["meta"]["congress"])
    open_text = lambda u: _open(fetch, texts, u)
    for c in todo:
        url = O.text_url(c["source"] or "", congress, c["type"], c["number"], c["version"])
        text = open_text(url)
        older = O.edition_before(url, congress) if c.get("side") == "fails" and c["quote"] else None
        if older and hasattr(text, "find") and text.find(c["quote"])[0] is None:
            old = open_text(older[0])      # the law without the bill: the Code before this Congress changed it
            if hasattr(old, "find") and old.find(c["quote"])[0] is not None:
                url, text = older[0], old
        if not hasattr(text, "find"):
            _append(path, c, url or "", UNVERIFIABLE, "Not sent to the AI: its cited source couldn't be opened.", "", "deterministic")
            tally[UNVERIFIABLE] += 1
            continue
        if c["quote"] is None:
            at, cited_excerpt, c["note"] = 0, text.plain[:12000], ""
        else:
            at, how = text.find(c["quote"])
            c["note"] = ""
            if at is None:
                at = text.anchor(c["quote"])
                c["note"] = "The words it cites were NOT found word for word in S1; S1 shows the closest passage.\n"
            if at is None:
                _append(path, c, url, UNVERIFIABLE, "Not sent to the AI: none of the words it cites are in the official text.", "", "deterministic")
                tally[UNVERIFIABLE] += 1
                continue
            # the whole cited document when it's short enough, so definitions and context elsewhere in it count
            cited_excerpt = text.plain if len(text.plain) <= WHOLE_UP_TO else excerpt(text.plain, at, len(normal(c["quote"])), around=AROUND)
        c["qualifiers"] = E.qualifiers(text, at, at + len(normal(c["quote"])), c["claim"]) if c["quote"] else []
        c["url"] = url
        c["sources"] = E.gather(fetch, open_text, c, congress, url, text, cited_excerpt, at)
        by_bill[c["bill"]].append(c)
    for bill, items in by_bill.items():
        for start in range(0, len(items), per_call):
            chunk = items[start:start + per_call]
            for n, c in enumerate(chunk, 1):
                c["n"] = n
            try:
                verdicts = {v["id"]: v for v in ask(_prompt(chunk[0]["label"], chunk), model=model)}
            except Exception as e:  # noqa: BLE001 - stop the run, keep what's recorded, say why
                log(f"stopped at {bill}: {e}")
                return dict(tally, stopped=str(e))
            for c in chunk:
                v = verdicts.get(c["n"])
                if not v:
                    status, reason, ev, statements = UNVERIFIABLE, "The AI gave no verdict for this claim.", "", []
                else:
                    asked = (v.get("statements") or []) + qualifier_statements(c.get("qualifiers") or [], v.get("qualifiers"), c["claim"])
                    statements = combine(asked, c["sources"], c.get("page"))[1]
                    try:
                        defs = check_background(statements, open_text, ask, model, c["claim"])
                    except Exception as e:  # noqa: BLE001 - stop the run, keep what's recorded, say why
                        log(f"stopped at {bill}: {e}")
                        return dict(tally, stopped=str(e))
                    status, statements = combine(statements, c["sources"] + defs, c.get("page"))
                    c["defs"] = defs
                    reason, ev = _explain(v.get("summary", ""), statements)
                _append(path, c, c["url"], status, reason, ev, (v or {}).get("_model") or model or "claude-code-default",
                        statements=statements, sources=[{k: s.get(k) for k in ("label", "title", "url", "role")} for s in c["sources"] + c.get("defs", [])])
                tally[status] += 1
            log(f"{bill}: {len(chunk)} claims checked")
    return dict(tally)


def _append(path: Path, c: dict, url: str, status: str, reason: str, evidence: str, model: str,
            statements: list | None = None, sources: list | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"key": c["key"], "bill": c["bill"], "fact": c["id"], "claim": c["claim"], "status": status, "reason": reason,
           "evidence": evidence, "source": c["source"], "source_url": url, "model": model, "prompt": PROMPT_VERSION,
           "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "statements": statements or [], "sources": sources or []}
    with path.open("a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
