"""The fact-check report, in three clearly separate parts:

  1. Checked against official sources by fixed rules (deterministic, daily on GitHub).
  2. Reviewed by AI (Claude Code on the owner's computer, run separately), with what that review has covered.
  3. Not yet checked: AI-written claims still waiting for an AI review, checks that didn't run, and the parts of
     the site the checker doesn't cover yet (factcheck/COVERAGE.md).

Within each part, serious findings come first. Every finding has the claim, where it is, the evidence, the reason
and the source links.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .model import CheckResult, SEVERITIES, STATUSES, VERIFIED

COVERAGE_DOC = "https://github.com/safire684-ops/civicalign/blob/main/factcheck/COVERAGE.md"
NOT_COVERED = (          # keep in step with factcheck/COVERAGE.md
    "Nominations: nominee, position, agency, dates and status.",
    "Plain-language vote meanings (what a Yes or No vote meant, what passing or rejecting it means).",
    "Official bill summaries (Congressional Research Service) and bill text links.",
    "Committee roll calls: motions, results and tallies.",
    "Committee bill flow and sponsor counts.",
    "Senators' \"in the Senate since\" dates and displayed names.",
    "The site's explanations of differences between Voteview and the Congressional Record.",
    "Cost estimate links on bill pages.",
    "State population figures and state survey estimates.",
    "Fixed site wording: About pages, methodology and explanatory text.",
    "Senators' photos.",
)
PARTS = (("deterministic", "1. Checked against official sources by fixed rules"),
         ("ai", "2. Reviewed by AI (Claude Code, run separately)"))


def build(results: list[CheckResult], site_base: str, sources: dict, failed: dict, site_missing: dict, ai_status: dict | None = None) -> dict:
    stage = {r.id: r.stage for r in results}
    findings = sorted((f for r in results for f in r.findings),
                      key=lambda f: (SEVERITIES.index(f.severity), STATUSES.index(f.status), f.check, f.claim))
    counts = Counter(f.status for f in findings)
    counts[VERIFIED] = sum(r.verified for r in results)
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "site": site_base,
        "counts": {s: counts.get(s, 0) for s in STATUSES},
        "by_severity": {s: sum(1 for f in findings if f.severity == s) for s in SEVERITIES},
        "coverage": [{"id": r.id, "title": r.title, "stage": r.stage, "ran": r.ran, "not_run_reason": r.not_run_reason,
                      "checked": r.checked, "verified": r.verified, "flagged": len(r.findings), "notes": r.notes} for r in results],
        "ai": ai_status or {},
        "not_covered": list(NOT_COVERED),
        "findings": [{**f.__dict__, "stage": stage.get(f.check, "deterministic")} for f in findings],
        "site_files_missing": site_missing,
        "sources": sorted(sources.values(), key=lambda s: s["url"]),
        "sources_failed": failed,
    }


def _cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def _finding_md(n: int, f: dict) -> str:
    links = " · ".join(f"[source {i + 1}]({u})" for i, u in enumerate(f["sources"]))
    vals = f" Site: `{f['site_value']}` · Source: `{f['source_value']}`." if f.get("site_value") is not None or f.get("source_value") is not None else ""
    return (f"**{n}. {f['status']}** ({f['severity']}, {f['check']})  \n"
            f"Claim: {f['claim']}  \nWhere: {f['where']}  \nEvidence: {f['evidence']}{vals}  \nWhy flagged: {f['reason']}  \nSources: {links}\n")


def _findings_md(fs: list[dict], limit: int | None, start: int) -> list[str]:
    out = []
    if not fs:
        return ["No findings."]
    shown = fs if limit is None else fs[:limit]
    for level in SEVERITIES:
        part = [f for f in shown if f["severity"] == level]
        if part:
            out += [f"#### {level.capitalize()} ({sum(1 for f in fs if f['severity'] == level)})", ""]
            out += [_finding_md(start + fs.index(f), f) for f in part]
    if limit is not None and len(fs) > limit:
        out += [f"_{len(fs) - limit} more findings in this part are in the full report (report.md and report.json in the run's files)._"]
    return out


def markdown(rep: dict, limit: int | None = None, run_url: str = "") -> str:
    det = [c for c in rep["coverage"] if c["stage"] == "deterministic"]
    ai_cov = [c for c in rep["coverage"] if c["stage"] == "ai"]
    fs = {s: [f for f in rep["findings"] if f.get("stage", "deterministic") == s] for s, _ in PARTS}
    a = rep.get("ai") or {}
    pending = a.get("claims", 0) - a.get("reviewed", 0)
    skipped = [c for c in det if not c["ran"]]      # the AI review runs separately; part 3 counts what it hasn't reached
    sev = lambda items: ", ".join(f"{sum(1 for f in items if f['severity'] == s)} {s}" for s in SEVERITIES)

    out = ["# CivicAlign fact-check report",
           f"Checked {rep['site']} on {rep['generated_at']}. This report never changes the website: every correction "
           "needs a person's approval.", ""]
    if run_url:
        out += [f"Run and full report: {run_url}", ""]
    out += ["| Part | Compared | Verified | Needs review |", "|---|---|---|---|",
            f"| 1. Checked against official sources by fixed rules | {sum(c['checked'] for c in det):,} | {sum(c['verified'] for c in det):,} | {len(fs['deterministic'])} ({sev(fs['deterministic'])}) |",
            f"| 2. Reviewed by AI | {sum(c['checked'] for c in ai_cov):,} | {sum(c['verified'] for c in ai_cov):,} | {len(fs['ai'])} ({sev(fs['ai'])}) |",
            f"| 3. Not yet checked | {pending:,} AI-written claims awaiting AI review; {len(skipped)} source checks didn't run today; {len(rep['not_covered'])} areas not covered | | |",
            "", "| Classification | Count |", "|---|---|"] + [f"| {s} | {n:,} |" for s, n in rep["counts"].items()] + [""]

    out += [f"## {PARTS[0][1]}", "",
            "Daily on GitHub. Published claims compared with official sources by fixed rules; no AI.", "",
            "| Check | Ran | Compared | Verified | Flagged |", "|---|---|---|---|---|"]
    for c in det:
        out.append(f"| {_cell(c['title'])} | {'yes' if c['ran'] else '**no** (see part 3)'} | {c['checked']:,} | {c['verified']:,} | {c['flagged']:,} |")
    notes = [f"- {c['id']}: {n}" for c in det for n in c["notes"]]
    if notes:
        out += ["", "Notes:"] + notes[:30]
    out += ["", "### Findings", ""] + _findings_md(fs["deterministic"], limit, 1)

    out += ["", f"## {PARTS[1][1]}", ""]
    if a.get("reviewed"):
        out += [f"Claude reviewed {a['reviewed']:,} of the site's {a.get('claims', 0):,} AI-written claims against the official text they cite "
                f"(latest review {a.get('last_run')}): {a.get('verified', 0):,} Verified, {a.get('flagged', 0):,} flagged. "
                "Each verdict quotes the official text; a quote that isn't really there doesn't count.", ""]
    else:
        out += [f"No AI review has been recorded yet for the site's {a.get('claims', 0):,} AI-written claims. "
                "It runs on the owner's computer with Claude Code (`python -m factcheck ai`), not on GitHub.", ""]
    out += [f"- {n}" for c in ai_cov for n in c["notes"]]
    out += ["", "### Findings", ""] + _findings_md(fs["ai"], limit, len(fs["deterministic"]) + 1)

    out += ["", "## 3. Not yet checked", ""]
    if pending:
        out.append(f"- **{pending:,} AI-written claims have no AI review yet.** Part 1 checked the words they quote, not whether the claims are right.")
    if a.get("held_on_site"):
        out.append(f"- The site is holding back {a['held_on_site']} newer AI-written claims until they are verified or approved.")
    for c in skipped:
        out.append(f"- **Didn't run today:** {c['title']}: {c['not_run_reason']}")
    for k, v in rep["site_files_missing"].items():
        out.append(f"- Site file couldn't be read: {k}: {v}")
    if rep["sources_failed"]:
        out.append(f"- {len(rep['sources_failed'])} sources couldn't be reached: " + "; ".join(list(rep["sources_failed"].values())[:10]))
    out += ["- **Not covered by the checker yet** (plan: " + COVERAGE_DOC + "):"] + [f"  - {x}" for x in rep["not_covered"]]
    out += ["", f"Sources read: {len(rep['sources'])} (each with its address, time and SHA-256 in report.json)."]
    return "\n".join(out) + "\n"


def write(rep: dict, folder: Path, run_url: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False) + "\n")
    (folder / "report.md").write_text(markdown(rep, run_url=run_url))
