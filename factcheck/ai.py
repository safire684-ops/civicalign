"""The AI stage: Claude reviews each AI-written claim against official sources, statement by statement.

It runs on a computer signed in to Claude Code (the owner's subscription), never on GitHub, and never with an API
key: every API key, server address and cloud-provider setting is removed before Claude is started, so it can only
use its own sign-in. It runs with no tools, no settings and nothing piped in, from an empty folder.

For each claim Claude gets numbered official sources (see evidence.py): the source the claim cites in the right
version, the bill's own section with its amendment text, and each law that section changes as it stood before this
Congress. Claude splits the claim into its material statements and marks each one supported, contradicted, a material or
minor omission, or not in the sources, quoting the source word for word. This program, not Claude, then decides the verdict (see combine):
  Potentially Incorrect a statement is factually contradicted by the sources;
  Material Omission     a statement leaves out a condition that significantly changes its meaning;
  Unable to Verify      a statement isn't settled by the sources (unsupported, not shown false);
  Minor Omission        a statement leaves out only a narrow exception;
  Verified              every material statement is supported by words really in the sources.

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
from .model import (CheckResult, INCORRECT, MATERIAL_OMISSION, MINOR, MINOR_OMISSION, MODERATE, SERIOUS, UNVERIFIABLE,
                    VERIFIED, not_run)
from .site import Site
from .text import Text, claim_key, excerpt, normal

RESULTS = Path(__file__).resolve().parent / "results"
LEDGER = RESULTS / "ai_verdicts.jsonl"
PROMPT_VERSION = "fc-facts-6"
AI_STATUSES = (VERIFIED, INCORRECT, MATERIAL_OMISSION, MINOR_OMISSION, UNVERIFIABLE)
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
[S1], [S2], ...: the source the claim cites, and where relevant the bill's own section and the law it changes as it
stood before the bill. Use ONLY these sources: no outside knowledge, and assume nothing they don't say.

Split each claim into every material statement it makes: each number, amount, date, person, body, program, section,
condition, limit, effect, comparison, attribution ("X estimated..."), and each statement about what happens with or
without the bill. Background explanations and plain-language glosses are statements too. For each statement give
one finding:
- "supported": a source states it, or it follows directly from a source's words, with nothing left out that
  matters. A gloss is supported if it is a fair plain-language version of the source's words.
- "contradicted": a source shows it is factually wrong. Set "problem" to "wrong" (the source says otherwise),
  "overstated" (it says more or less than the source does) or "wrong_attribution" (wrong body, person or section).
- "material_omission": true as far as it goes, but it leaves out a condition, limit or exception that
  significantly changes its meaning, so a reader would be misled about who or what is covered, when, or the effect.
- "minor_omission": true as far as it goes, and it leaves out only a narrow exception or detail that doesn't
  substantially change its overall meaning.
- "not_in_sources": the sources don't settle it either way. Never call a statement contradicted or incomplete just
  because the sources don't mention something.
The site shows each claim together with other facts about the same bill. Before you record an omission, check those
other facts [F1], [F2], ...: if one of them states the omitted condition or exception, still record the omission,
but set "covered_by" to that fact's label and copy into "covered_words" the exact words of that fact that state it.
Otherwise leave both "". Never use the other facts as evidence, and never excuse a contradiction with them.
EVIDENCE IS REQUIRED for every statement except not_in_sources: for a supported statement, the source words that
support it; for a contradiction or omission, the source words that show the problem or the omitted condition. Copy
the words exactly as they appear, character for character, without dropping or changing any word (at most 80 words;
join separate pieces with " ... "), and name the source label in "source". A statement whose evidence isn't found
word for word in that source is treated as not in the sources. "problem" is "" except for contradictions. In
"significance", explain for contradictions and omissions what is wrong or left out and how much it changes the
meaning; leave it "" for supported and not_in_sources statements. Answer for every claim id you were given."""

STATEMENT_FINDINGS = ("supported", "contradicted", "material_omission", "minor_omission", "not_in_sources")
PROBLEMS = ("", "wrong", "overstated", "wrong_attribution")
PROBLEM_WORDS = {"wrong": "the source says otherwise", "overstated": "overstated or understated", "wrong_attribution": "wrong attribution"}
NEEDS_EVIDENCE = ("supported", "contradicted", "material_omission", "minor_omission")
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdicts"],
          "properties": {"verdicts": {"type": "array", "items": {
              "type": "object", "additionalProperties": False, "required": ["id", "statements", "summary"],
              "properties": {"id": {"type": "integer"}, "summary": {"type": "string"},
                             "statements": {"type": "array", "items": {
                                 "type": "object", "additionalProperties": False,
                                 "required": ["statement", "finding", "source", "evidence", "problem", "significance",
                                              "covered_by", "covered_words"],
                                 "properties": {"statement": {"type": "string"},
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
            severity = {INCORRECT: SERIOUS if c["must_say"] else MODERATE, MATERIAL_OMISSION: MODERATE,
                        MINOR_OMISSION: MINOR}.get(v["status"], MODERATE)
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


def _prompt(label: str, items: list[dict]) -> str:
    parts = [f"Bill: {label}. Check every material statement in each claim against that claim's sources.\n"]
    for c in items:
        parts.append(f"=== Claim id {c['n']} ===\nClaim: {c['claim']}\nWords it cites: {c['quote'] or '(none)'}\n{c.get('note', '')}")
        if c.get("page"):
            parts.append("Other facts shown on the same bill page (use ONLY to see whether an omission is covered there):\n"
                         + "\n".join(f"[{x['label']}] {x['claim']}" for x in c["page"]) + "\n")
        for src in c["sources"]:
            parts.append(f"[{src['label']}] {src['title']}\n{src['text']}\n")
    return "\n".join(parts)


def combine(statements: list[dict], sources: list[dict], page: list[dict] | None = None) -> tuple[str, list[dict]]:
    """The claim's verdict, decided here from the statement findings, not by the AI. A finding counts only if its
    evidence is really in the source it names (else it becomes not_in_sources); an omission also needs its
    significance explained. Then, in this order:
      Potentially Incorrect  any statement is factually contradicted;
      Material Omission      any statement leaves out a condition that significantly changes its meaning;
      Unable to Verify       any statement isn't settled by the sources (or there are no statements);
      Minor Omission         any statement leaves out only a narrow exception;
      Verified               every material statement is supported.
    An omission that another fact on the same bill page states (owner's decision, 2026-12-12) is recorded as covered
    and doesn't lower the verdict, but only if the words the AI copies from that fact really are in it.
    A materially incomplete claim is never Verified."""
    facts = {x["label"]: Text(x["claim"]) for x in page or []}
    texts = {s["label"]: Text(s["text"]) for s in sources}
    checked = []
    for st in statements:
        st = dict(st)
        if st.get("finding") in NEEDS_EVIDENCE:
            pool = [texts[st["source"]]] if st.get("source") in texts else list(texts.values())
            if not any(_evidence_in(st.get("evidence"), t) for t in pool):
                st["note"] = f"its evidence isn't in {st.get('source') or 'the sources'}, so the AI's \"{st['finding']}\" isn't used"
                st["finding"] = "not_in_sources"
            elif st["finding"] in ("material_omission", "minor_omission") and not (st.get("significance") or "").strip():
                st["note"] = "the AI didn't explain the omission's significance, so it isn't used"
                st["finding"] = "not_in_sources"
        if st.get("finding") in ("material_omission", "minor_omission") and (st.get("covered_by") or "").strip():
            other = facts.get(st["covered_by"].strip())
            if other is not None and _evidence_in(st.get("covered_words"), other):
                st["covered"] = True
            else:
                st["note"] = f"the AI said {st['covered_by']} covers this, but the words it copied aren't in that fact, so the omission stands"
        checked.append(st)
    found = {st["finding"] for st in checked if not st.get("covered")}
    if not checked:
        return UNVERIFIABLE, checked
    for finding, status in (("contradicted", INCORRECT), ("material_omission", MATERIAL_OMISSION),
                            ("not_in_sources", UNVERIFIABLE), ("minor_omission", MINOR_OMISSION)):
        if finding in found:
            return status, checked
    return VERIFIED, checked


def _explain(summary: str, statements: list[dict]) -> tuple[str, str]:
    marks = {"supported": "supported", "contradicted": "CONTRADICTED", "material_omission": "MATERIAL OMISSION",
             "minor_omission": "minor omission", "not_in_sources": "not in the sources"}
    lines = []
    for st in statements:
        tag = marks[st["finding"]] + (f": {PROBLEM_WORDS[st['problem']]}" if st["finding"] == "contradicted" and st.get("problem") in PROBLEM_WORDS else "") \
            + (f", covered by {st['covered_by']} on the same page" if st.get("covered") else "")
        why = f" Significance: {st['significance']}" if st["finding"] in ("contradicted", "material_omission", "minor_omission") and st.get("significance") else ""
        lines.append(f"[{tag}] {st['statement']}{why}" + (f" ({st['note']})" if st.get("note") else ""))
    problems = [st for st in statements if st["finding"] in ("contradicted", "material_omission", "minor_omission") and not st.get("covered")]
    shown = problems or [st for st in statements if st["finding"] == "supported"]
    evidence = " ... ".join(f"[{st['source']}] {st['evidence']}" for st in shown if st.get("evidence"))
    return f"{summary} Statements: " + "; ".join(lines), evidence


def ask_claude(prompt: str, model: str | None = None, timeout: int = 600) -> list[dict]:
    """One call to the signed-in Claude Code command line, with no tools and no API key. Returns its verdicts."""
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("the Claude Code command line (`claude`) isn't installed on this computer")
    env = clean_env()
    # Isolated: no tools, no MCP servers, no settings, hooks, skills or project files, run from an empty folder, and
    # nothing on its input (Claude Code adds anything piped to it to the prompt).
    cmd = [exe, "-p", prompt, "--tools", "", "--output-format", "json", "--no-session-persistence", "--strict-mcp-config",
           "--setting-sources", "", "--disable-slash-commands", "--system-prompt", SYSTEM, "--json-schema", json.dumps(SCHEMA)]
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
                    status, statements = combine(v.get("statements") or [], c["sources"], c.get("page"))
                    reason, ev = _explain(v.get("summary", ""), statements)
                _append(path, c, c["url"], status, reason, ev, (v or {}).get("_model") or model or "claude-code-default",
                        statements=statements, sources=[{k: s[k] for k in ("label", "title", "url")} for s in c["sources"]])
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
