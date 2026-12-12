"""The AI stage: Claude reads each AI-written claim next to the official text it cites and says whether the text
backs it. It runs on a computer signed in to Claude Code (the owner's subscription), never on GitHub, and never
with an API key: any key in the environment is removed before Claude is started, so no paid API can be billed.

Claude has no tools in this stage: it can't browse, read files or run anything. It only sees the claim, the words
the claim cites and an excerpt of the official text around them, all fetched by this program. Its answer must quote
the official text; a quote that isn't really there turns the verdict into "Unable to Verify".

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

from . import official as O
from .fetch import Fetcher, SourceError
from .model import CheckResult, INCORRECT, MODERATE, SERIOUS, UNVERIFIABLE, VERIFIED, not_run
from .site import Site
from .text import claim_key, excerpt, normal

RESULTS = Path(__file__).resolve().parent / "results"
LEDGER = RESULTS / "ai_verdicts.jsonl"
PROMPT_VERSION = "fc-facts-1"
AI_STATUSES = (VERIFIED, INCORRECT, UNVERIFIABLE)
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
You check claims that another AI wrote about a bill or resolution. For each claim you get the exact words it cites
and an excerpt of the official text around them. Judge each claim ONLY against the official text you are given:
do not use outside knowledge, and do not assume anything the text doesn't say.

- "Verified": every part of the claim (who, what, amounts, dates, conditions, limits) is stated in the text or
  follows directly from it, and the claim doesn't leave out a condition that changes its meaning.
- "Potentially Incorrect": any part conflicts with the text, overstates or understates it, attributes it to the
  wrong section, body or person, drops a condition that changes the meaning, or uses one-sided wording the text
  doesn't support.
- "Unable to Verify": the excerpt doesn't settle it either way.

Plain-language glosses (for example explaining what "report" means) are fine when accurate. For "evidence", copy
the exact words from the official text that support or contradict the claim, word for word, at most 60 words.
Answer for every claim id you were given."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdicts"],
          "properties": {"verdicts": {"type": "array", "items": {
              "type": "object", "additionalProperties": False, "required": ["id", "status", "reason", "evidence"],
              "properties": {"id": {"type": "integer"}, "status": {"type": "string", "enum": list(AI_STATUSES)},
                             "reason": {"type": "string"}, "evidence": {"type": "string"}}}}}}


def claims(site: Site, bills: list[dict] | None = None) -> list[dict]:
    """Every AI-written claim: the bill facts and the text of any explanation parts. By default the ones the site
    publishes; `bills` (for example a newly imported bills.json) covers claims the site is still holding back."""
    out = []
    for b in bills if bills is not None else site.files.get("bills") or []:
        k = b.get("key_facts") or {}
        for f in k.get("facts", []):
            out.append({"key": claim_key(b["id"], f.get("claim"), f.get("quote"), f.get("source")), "bill": b["id"], "label": b["label"],
                        "type": b["type"], "number": b["number"], "version": k.get("text_version") or b.get("text_version"),
                        "id": f.get("id"), "claim": f.get("claim"), "quote": f.get("quote"), "source": f.get("source"),
                        "must_say": bool(f.get("must_say")), "side": f.get("side"), "where": site.link(f"bills/{b['id']}")})
        for n, e in enumerate(b.get("explanations") or []):
            if e.get("text"):
                out.append({"key": claim_key(b["id"], e.get("text"), None, "explanation"), "bill": b["id"], "label": b["label"],
                            "type": b["type"], "number": b["number"], "version": b.get("text_version"), "id": f"explanation-{n}",
                            "claim": e.get("text"), "quote": None, "source": "bill", "must_say": True, "where": site.link(f"bills/{b['id']}")})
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
            r.flag(status=v["status"], severity=SERIOUS if (v["status"] == INCORRECT and c["must_say"]) else MODERATE,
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
    parts = [f"Bill: {label}. Check each claim against its official text.\n"]
    for c in items:
        parts.append(f"--- Claim id {c['n']} ---\nClaim: {c['claim']}\nWords it cites: {c['quote'] or '(none)'}\n"
                     f"{c.get('note', '')}Official text ({c['source']}, excerpt):\n{c['excerpt']}\n")
    return "\n".join(parts)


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
          ask=ask_claude, path: Path = LEDGER, redo: bool = False, log=print, bills: list[dict] | None = None) -> dict:
    """Check claims one bill at a time and append the verdicts. Claims with a verdict are skipped unless `redo`."""
    done = read_ledger(path)
    todo = [c for c in claims(site, bills) if (redo or c["key"] not in done) and (not only or c["bill"] in only)]
    todo = todo[:limit] if limit else todo
    by_bill, texts, tally = defaultdict(list), {}, defaultdict(int)
    for c in todo:
        congress = int(site.core["meta"]["congress"])
        url = O.text_url(c["source"] or "", congress, c["type"], c["number"], c["version"])
        text = _open(fetch, texts, url)
        older = O.edition_before(url, congress) if c.get("side") == "fails" and c["quote"] else None
        if older and hasattr(text, "find") and text.find(c["quote"])[0] is None:
            old = _open(fetch, texts, older[0])      # the law without the bill: the Code before this Congress changed it
            if hasattr(old, "find") and old.find(c["quote"])[0] is not None:
                url, text = older[0], old
        if not hasattr(text, "find"):
            _append(path, c, url or "", UNVERIFIABLE, "Not sent to the AI: its cited source couldn't be opened.", "", "deterministic")
            tally[UNVERIFIABLE] += 1
            continue
        if c["quote"] is None:
            c["excerpt"], c["note"] = text.plain[:12000], ""
        else:
            at, how = text.find(c["quote"])
            if at is None:
                at = text.anchor(c["quote"])
                c["note"] = "The words it cites were NOT found word for word in the official text; this is the closest passage. "
            else:
                c["note"] = ""
            if at is None:
                _append(path, c, url, UNVERIFIABLE, "Not sent to the AI: none of the words it cites are in the official text.", "", "deterministic")
                tally[UNVERIFIABLE] += 1
                continue
            c["excerpt"] = excerpt(text.plain, at, len(normal(c["quote"])))
        c["url"], c["text"] = url, text
        by_bill[c["bill"]].append(c)
    for bill, items in by_bill.items():
        for start in range(0, len(items), 12):
            chunk = items[start:start + 12]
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
                    status, reason, ev = UNVERIFIABLE, "The AI gave no verdict for this claim.", ""
                else:
                    status, reason, ev = v["status"], v["reason"], v["evidence"]
                    if status != UNVERIFIABLE and not _evidence_in(ev, c["text"]):
                        status, reason = UNVERIFIABLE, f"The AI's quoted evidence isn't in the official text, so its verdict ({v['status']}) isn't used. {reason}"
                _append(path, c, c["url"], status, reason, ev, (v or {}).get("_model") or model or "claude-code-default")
                tally[status] += 1
            log(f"{bill}: {len(chunk)} claims checked")
    return dict(tally)


def _append(path: Path, c: dict, url: str, status: str, reason: str, evidence: str, model: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"key": c["key"], "bill": c["bill"], "fact": c["id"], "claim": c["claim"], "status": status, "reason": reason,
           "evidence": evidence, "source": c["source"], "source_url": url, "model": model, "prompt": PROMPT_VERSION,
           "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    with path.open("a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
