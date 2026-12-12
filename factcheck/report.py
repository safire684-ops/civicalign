"""The fact-check report: what was checked, what wasn't, and every finding with its evidence, serious ones first."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .model import CheckResult, SEVERITIES, STATUSES, VERIFIED

NOT_COVERED = (
    "Site wording that isn't tied to a specific record (About pages, explanatory sentences): not yet checked.",
    "Nomination details and what follows if a nominee is confirmed or not: not yet checked.",
    "Committee roll calls and bill-flow counts: not yet checked.",
    "State survey estimates (American Ideology Project): not yet checked.",
    "Whether the site's disclosed source differences are right (it cites the Congressional Record): not yet checked.",
)


def build(results: list[CheckResult], site_base: str, sources: dict, failed: dict, site_missing: dict) -> dict:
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
        "not_covered": list(NOT_COVERED),
        "findings": [dict(f.__dict__) for f in findings],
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


def markdown(rep: dict, limit: int | None = None, run_url: str = "") -> str:
    c, sev = rep["counts"], rep["by_severity"]
    out = [f"# CivicAlign fact-check report",
           f"Checked {rep['site']} on {rep['generated_at']} against official sources. "
           "This report never changes the website; every correction needs a person's approval.", ""]
    if run_url:
        out += [f"Run and full report: {run_url}", ""]
    out += ["| Result | Count |", "|---|---|"] + [f"| {s} | {c[s]:,} |" for s in c] + [""]
    out += [f"**Needs review:** {sev['serious']} serious, {sev['moderate']} moderate, {sev['minor']} minor.", ""]
    out += ["## Coverage", "", "| Check | Stage | Ran | Compared | Verified | Flagged |", "|---|---|---|---|---|---|"]
    for r in rep["coverage"]:
        ran = "yes" if r["ran"] else f"**no**: {_cell(r['not_run_reason'])}"
        out.append(f"| {_cell(r['title'])} | {r['stage']} | {ran} | {r['checked']:,} | {r['verified']:,} | {r['flagged']:,} |")
    notes = [f"- {r['id']}: {n}" for r in rep["coverage"] for n in r["notes"]]
    out += ["", "**Not covered yet:**"] + [f"- {x}" for x in rep["not_covered"]]
    if rep["site_files_missing"]:
        out += ["", "**Site files that couldn't be read:**"] + [f"- {k}: {v}" for k, v in rep["site_files_missing"].items()]
    if rep["sources_failed"]:
        out += ["", f"**Sources that couldn't be reached ({len(rep['sources_failed'])}):**"] + [f"- {v}" for v in list(rep["sources_failed"].values())[:20]]
    if notes:
        out += ["", "**Notes:**"] + notes[:40]
    fs = rep["findings"]
    shown = fs if limit is None else fs[:limit]
    for level in ("serious", "moderate", "minor"):
        part = [f for f in shown if f["severity"] == level]
        if part:
            out += ["", f"## {level.capitalize()} findings ({sum(1 for f in fs if f['severity'] == level)})", ""]
            out += [_finding_md(fs.index(f) + 1, f) for f in part]
    if limit is not None and len(fs) > limit:
        out += ["", f"_{len(fs) - limit} more findings are in the full report (report.md and report.json in the run's files)._"]
    out += ["", f"Sources read: {len(rep['sources'])} (each with its address, time and SHA-256 in report.json)."]
    return "\n".join(out) + "\n"


def write(rep: dict, folder: Path, run_url: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False) + "\n")
    (folder / "report.md").write_text(markdown(rep, run_url=run_url))
