"""Keep one open GitHub issue while the daily update or the data needs attention.

    python scripts/data_alert.py --job-status success
    python scripts/data_alert.py --watch-failed "what went wrong"

Opens or updates one issue, found by its title, when the job failed or the health report has an
error or stale legislative data, and closes it once a later run is clean. Needs GH_TOKEN, GITHUB_REPOSITORY and, for the
link, RUN_URL. It reports only and has no effect on what gets published.
"""
import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

TITLE = "50degrees data alert"
OLD_TITLES = ("CivicAlign data alert",)      # the site's earlier name: an open issue under it is found and retitled
HEALTH = Path(__file__).resolve().parent.parent / "data" / "processed" / "health.json"
# Written by the snapshot check (civicalign.agents.verify) when it stops a run, so the alert says which check failed.
SNAPSHOT_FAILED = HEALTH.parent / "snapshot_checks_failed.json"


# Warnings that also open the alert: stale legislative data goes unnoticed otherwise, because the
# site keeps building from the last good drop. The publisher's own state is added as the likely cause.
ALERT_ON_WARN = ("drop_age",)


def problems(job_status: str, health: dict | None, snapshot_failed: list[dict] | None = None) -> list[str]:
    out = []
    if job_status != "success":
        out.append(f"The daily update ended with status: {job_status}. The last verified site is still published.")
        out += [f"Snapshot check failed: {f['check']}: {f['detail']}" for f in snapshot_failed or []]
    items = (health or {}).get("items", [])
    out += [i["text"] for i in items if i["level"] == "error"]
    stale = [i["text"] for i in items if i["level"] == "warn" and i.get("code") in ALERT_ON_WARN]
    if stale:
        cause = [i["text"] for i in items if i.get("code", "").startswith("drop_sync_") and i["level"] != "ok"]
        out += [f"Stale legislative data: {t}" for t in stale] + [f"Publisher: {t}" for t in cause if t not in out]
    return out


# Two checks write to the one alert: the daily update and the separate live-site check. Each owns its own section,
# so one never erases the other's problem, and the alert closes only when both are clean.
SOURCES = {"daily": "Daily update", "monitor": "Live site check"}


def sections(text: str | None) -> dict[str, str]:
    """The current section of each check in an alert's body, without its heading (body() adds that back, so keeping it
    here would add one more heading every time the other check rewrites the alert). Headings already repeated by that
    bug are dropped too. A body from before sections existed counts as empty."""
    out = {}
    for key in SOURCES:
        m = re.search(rf"<!-- {key} -->\n(.*?)\n<!-- /{key} -->", text or "", re.S)
        inner = re.sub(rf"^(?:\s*\*\*{re.escape(SOURCES[key])}\*\*\s*)+", "", m.group(1)) if m else ""
        if inner.strip():
            out[key] = inner.strip()
    return out


def section(found: list[str], run_url: str) -> str:
    return "\n".join(f"- {p}" for p in found) + (f"\n\nRun: {run_url}" if run_url else "")


def body(parts: dict[str, str]) -> str:
    return "\n\n".join(f"<!-- {k} -->\n**{SOURCES[k]}**\n\n{parts[k]}\n<!-- /{k} -->" for k in SOURCES if parts.get(k)) \
        + "\n\nThis issue closes itself once the daily update and the live site check are both clean."


def api(path: str, method: str = "GET", payload: dict | None = None):
    request = urllib.request.Request(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}", method=method,
                                     data=json.dumps(payload).encode() if payload is not None else None,
                                     headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json", "User-Agent": "CivicAlign monitor"})
    with urllib.request.urlopen(request, timeout=60) as r:
        return json.loads(r.read() or "null")


def apply(found: list[str], run_url: str, call=api, source: str = "daily") -> str:
    """"opened", "updated", "closed" or "nothing". Only `source`'s section changes; the other check's stays."""
    existing = [i for i in call("issues?state=open&per_page=100") if i["title"] in (TITLE, *OLD_TITLES) and "pull_request" not in i]
    parts = sections(existing[0].get("body") if existing else None)
    if found:
        parts[source] = section(found, run_url)
    else:
        parts.pop(source, None)
    if parts:
        if existing:
            call(f"issues/{existing[0]['number']}", "PATCH", {"body": body(parts), **({"title": TITLE} if existing[0]["title"] != TITLE else {})})
            return "updated"
        call("issues", "POST", {"title": TITLE, "body": body(parts)})
        return "opened"
    for issue in existing:
        call(f"issues/{issue['number']}", "PATCH", {"state": "closed"})
    return "closed" if existing else "nothing"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--job-status", default="success")
    ap.add_argument("--watch-failed", default=None, help="the live site check's findings (empty when the site is fine)")
    a = ap.parse_args()
    if a.watch_failed is not None:          # the live site check: its own section only, never the daily update's
        found, source = [line for line in a.watch_failed.splitlines() if line.strip()], "monitor"
    else:
        health = json.loads(HEALTH.read_text()) if HEALTH.exists() else None
        failed = json.loads(SNAPSHOT_FAILED.read_text()) if SNAPSHOT_FAILED.exists() else None
        found, source = problems(a.job_status, health, failed), "daily"
    print("data alert:", apply(found, os.environ.get("RUN_URL", ""), source=source))
    return 0


if __name__ == "__main__":
    sys.exit(main())
