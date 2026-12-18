"""What's missing, stale or conflicting in the data, in plain words.

    PYTHONPATH=src python -m civicalign.health --report     write the report and the job summary
    PYTHONPATH=src python -m civicalign.health --watch      check the live site

Every item is ok, warn or error. A warn is a known gap that the site already labels. An error
needs someone to look: sources that contradict each other with no official explanation, or a
new drop that was rejected. Neither stops a build, because the gaps are published rather than
hidden; the tests and the supervisor remain the gates that stop publishing.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

from . import legislative as L
from . import legislative_sync as SYNC
from . import record_votes as RV
from .config import DEFAULT, Config
from .ideology import ingest as I

DROP_STALE_DAYS = 14
LIVE_STALE_DAYS = 3
LIVE_SITE = "https://safire684-ops.github.io/civicalign/"
LEVELS = {"ok": 0, "warn": 1, "error": 2}


CORRECTION_RECHECK_DAYS = 30      # a committee entry from the official Senate list is rechecked by hand after this


def report_path(cfg: Config = DEFAULT) -> Path:
    return cfg.raw_dir.parent / "processed" / "health.json"


def _read(path: Path) -> dict | None:
    return json.loads(path.read_text()) if path.exists() else None


def roster_items(cfg: Config = DEFAULT) -> list[tuple[str, str, str]]:
    """(level, code, text) for vacant seats and for committee lists naming senators who are no longer seated."""
    out = []
    if not cfg.roster_json.exists():
        return out
    from .sources import rosters as RO
    seated = RO.load_current_senators(cfg.roster_json)
    empty = RO.vacancies([x.state for x in seated.values()])
    n = sum(empty.values())
    out.append(("warn" if empty else "ok", "senate_vacancies",
                f"{n} Senate {'seat is' if n == 1 else 'seats are'} vacant on the current roster: {', '.join(empty)}." if empty
                else "All 100 Senate seats are filled on the current roster."))
    if cfg.committees_json.exists():
        listed = {m.get("bioguide") for k, ms in json.loads(cfg.committees_json.read_text()).items()
                  if len(k) == 4 and k.startswith(("SS", "SL")) for m in ms if m.get("bioguide")}
        stale = sorted(listed - set(seated))
        if stale:
            out.append(("warn", "committees_stale", f"The committee lists still name {len(stale)} {'senator' if len(stale) == 1 else 'senators'} no longer "
                        "seated, which happens until the Senate updates its committees. The site lists only seated members."))
    return out


def report(cfg: Config = DEFAULT, today: date | None = None) -> dict:
    """Worked out only from saved files, so a build and its recheck see the same answer."""
    snap = I.snapshot(cfg)
    today = today or date.fromisoformat(snap["run_utc"][:10])
    items = []
    def add(level, code, text):
        items.append({"level": level, "code": code, "text": text})

    # the legislative drop
    if not any((p / "MANIFEST.json").exists() for p in L.root(cfg).glob("*")):
        add("error", "drop_missing", "No legislative drop has been imported.")
    else:
        drop = L.load(cfg)
        made = drop["manifest"]["generated_at"][:10]
        age = (today - date.fromisoformat(made)).days
        add("warn" if age > DROP_STALE_DAYS else "ok", "drop_age", f"The legislative files were made {made}, {age} days before this check (limit {DROP_STALE_DAYS}).")
        with cfg.rollcalls_csv.open() as fh:
            have = {v["id"] for v in drop["votes"]}
            missing = sorted(f"{r['congress']}-{r['session']}-{r['clerk_rollnumber']}" for r in L.csv.DictReader(fh)
                             if f"{r['congress']}-{r['session']}-{r['clerk_rollnumber']}" not in have)
        add("warn" if missing else "ok", "drop_coverage", f"{len(missing)} roll calls in Voteview aren't in the legislative files yet, so they have no plain-language explanation." if missing else "Every Voteview roll call is in the legislative files.")
        from . import build_site as BS                 # here, not at the top: build_site imports this module
        try:
            details = BS.bill_details(cfg, drop["bills"]) if drop["bills"] else {}
        except I.SnapshotMismatch as err:
            details = {}
            add("error", "bill_records_unreadable", f"The official bill-status records couldn't be read: {err}")
        if details:
            no_record = sorted(k for k, d in details.items() if not d)
            no_summary = sorted(k for k, d in details.items() if d and not (d["summary"] and d["summary"]["paragraphs"]))
            add("warn" if no_record else "ok", "bill_records", f"{len(no_record)} bills have no official bill-status record available, so their sponsor and status show as not available: {', '.join(no_record[:10])}." if no_record else f"All {len(details)} bills have an official bill-status record (sponsor, status and latest action).")
            add("ok", "bill_summaries", f"{len(details) - len(no_record) - len(no_summary)} of {len(details)} bills have an official summary from the Congressional Research Service. The other {len(no_summary) + len(no_record)} say it's not available until one is published.")
            unexplained = [b["id"] for b in drop["bills"] if not b["key_facts"] and not any(e.get("status") in ("verified", "approved") for e in b["explanations"])]
            add("warn" if unexplained else "ok", "bill_explanations", f"{len(unexplained)} of {len(drop['bills'])} bills have no checked explanation of what passing or rejecting them means, so they show “Explanation coming soon”." if unexplained else "Every bill has a checked explanation.")
    sync = _read(SYNC.status_path(cfg))
    if sync:
        level = {"imported": "ok", "current": "ok", "not_configured": "warn"}.get(sync["state"], "error")
        add(level, f"drop_sync_{sync['state']}", sync["detail"])

    # the official record
    c = RV.compare(cfg)
    conflict = sorted(k for k, v in c["votes"].items() if v["status"] == "conflict")
    pending = sorted(k for k, v in c["votes"].items() if v["status"] == "pending")
    add("error" if conflict else "ok", "record_conflicts", f"{len(conflict)} roll calls differ from the Congressional Record with no official explanation: {', '.join(conflict[:10])}." if conflict else f"{c['counts']['verified']} roll calls match the Congressional Record.")
    add("warn" if pending else "ok", "record_pending", f"{len(pending)} roll calls haven't been found in the Congressional Record yet: {', '.join(pending[:10])}." if pending else "No roll call is waiting on the Congressional Record.")
    if c["unread_changes"]:
        add("error", "record_notices_unread", f"{len(c['unread_changes'])} change-of-vote notices couldn't be read automatically: {', '.join(c['unread_changes'][:5])}")
    rec = _read(RV.status_path(cfg))
    if rec:
        if rec["state"] != "ok":
            add("warn", "record_unreachable", f"The Congressional Record couldn't be read in this run, so the last saved results are in use. {rec['detail']}")
        if rec.get("pages_changed"):
            add("warn", "record_pages_changed", f"The Congressional Record changed its pages for these roll calls, and they were read again: {', '.join(rec['pages_changed'][:10])}.")
        if rec.get("ahead_of_voteview"):
            add("warn", "voteview_behind", f"{len(rec['ahead_of_voteview'])} roll calls are in the Congressional Record but not in Voteview yet: {', '.join(rec['ahead_of_voteview'][:10])}.")

    # the roster: vacancies, and committee lists that still name departed senators (both normal around a new Congress)
    for item in roster_items(cfg):
        add(*item)

    # official Senate records used over the community roster (senator_corrections.json)
    from . import senate_records as SR
    if SR.path(cfg).exists():
        try:
            recs = SR.load(cfg, today.isoformat())
        except SR.RecordError as e:
            add("error", "senator_corrections", f"The official Senate corrections file is refused: {e}.")
        else:
            seated = {p["id"]["bioguide"] for p in json.loads(cfg.roster_json.read_text()) if p["terms"][-1]["type"] == "sen"} if cfg.roster_json.exists() else set()
            listed = json.loads(cfg.committees_json.read_text()) if cfg.committees_json.exists() else {}
            drop_ends = {s["id"]: max((t["end"] for t in s["terms"]), default=None) for s in L.load(cfg)["senators"]} \
                if any((p / "MANIFEST.json").exists() for p in L.root(cfg).glob("*")) else {}
            used = [f"{r['name']}'s last day ({r['term_end']})" for r in recs["service_end"].values()] + \
                   [f"{r['name']} on the {r.get('committee', code)} committee" for code, ms in SR.committee_additions(cfg, listed, seated, today.isoformat()).items()
                    for r in (recs["committee_members"][code][m["bioguide"]] for m in ms)]
            done = SR.retired(cfg, listed, seated, drop_ends, today.isoformat())
            old = [f"{r['name']} on the {r.get('committee', code)} committee (checked {r['verified']})" for code, ms in recs["committee_members"].items() for sid, r in ms.items()
                   if sid in seated and sid not in {m.get("bioguide") for m in listed.get(code, [])}
                   and (today - date.fromisoformat(r["verified"])).days > CORRECTION_RECHECK_DAYS]
            if done or old:
                add("warn", "senator_corrections",
                    (f"These official Senate corrections can be removed from senator_corrections.json: {'; '.join(done)}. " if done else "")
                    + (f"Recheck against the official Senate committee list (over {CORRECTION_RECHECK_DAYS} days old): {'; '.join(old)}." if old else ""))
            elif used:
                add("ok", "senator_corrections", f"Official Senate records used where the other sources disagree: {'; '.join(used)}.")

    # senator photos
    from . import photos as PH
    pics = PH.read_manifest(cfg)
    if pics["photos"] or pics["unavailable"] or pics["retry"]:
        bad = PH.verify(cfg)
        if bad:
            add("error", "photos_broken", f"Saved senator photos don't match their records: {'; '.join(bad[:5])}.")
        missing = [f"{p['name']} (since {p['since']})" for p in pics["unavailable"].values()]
        retry = [f"{p['name']} (since {p['since']}: {p['error']})" for p in pics["retry"].values()]
        if missing or not retry:
            add("warn" if missing else "ok", "photos_missing",
                f"{len(missing)} {'senator has' if len(missing) == 1 else 'senators have'} no official photo yet, so the site shows initials: {', '.join(missing)}. Each run asks again." if missing
                else f"Every senator has an official photo ({len(pics['photos'])}).")
        if retry:
            add("warn", "photos_retry",
                f"{len(retry)} {'senator' if len(retry) == 1 else 'senators'}' photo couldn't be downloaded because the source didn't respond, "
                f"so the site shows initials until the next run tries again: {'; '.join(retry)}.")

    # the verified snapshot and the Senate's own site
    old = sorted(s["name"] for s in snap["sources"] if s["checked_utc"][:10] < snap["run_utc"][:10])
    add("warn" if old else "ok", "sources_older", f"These sources couldn't be refreshed in the latest snapshot: {', '.join(old)}." if old else "Every source was checked in the latest snapshot.")
    senate = json.loads((cfg.explain_raw_dir / "senate" / "PROVENANCE.json").read_text())
    stored = sum(1 for r in senate["records"].values())
    pulled = min((r["checked_utc"] for r in senate["records"].values()), default="")[:10]
    add("warn", "senate_blocked", f"senate.gov refuses automated requests, so {stored} passage-vote records are stored copies from {pulled}. The Congressional Record is checked instead.")

    top = max((i["level"] for i in items), key=LEVELS.get, default="ok")
    return {"level": top, "checked": today.isoformat(), "items": items}


def summary(result: dict) -> str:
    marks = {"ok": "OK", "warn": "Attention", "error": "PROBLEM"}
    return "\n".join([f"### Data health: {marks[result['level']]}", "", "| Status | Check |", "|---|---|"] + [f"| {marks[i['level']]} | {i['text']} |" for i in result["items"]]) + "\n"


def _get(url: str) -> tuple[int, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "CivicAlign monitor", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(request, timeout=60) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


def watch(base: str = LIVE_SITE, today: date | None = None, get=_get) -> list[str]:
    """Problems with the published site. Empty means it's up and recent."""
    today = today or datetime.now(timezone.utc).date()
    problems = []
    def body(path, must):
        status, text = get(base + path)
        if status != 200:
            problems.append(f"/{path} returned {status}.")
        elif must not in text:
            problems.append(f"/{path} doesn't contain {must!r}.")
        return text
    body("", "url=civicalign.html")
    body("senator-check.html", "civicalign.html")
    body("senator-check-original.html", "Where do your senators stand")
    page = body("civicalign.html", 'id="data"')
    m = re.search(r'"snapshot":"(\d{4}-\d{2}-\d{2})"', page)
    if page and not m:
        problems.append("The live page has no snapshot date.")
    elif m and (today - date.fromisoformat(m.group(1))).days > LIVE_STALE_DAYS:
        problems.append(f"The live site's data is from {m.group(1)}, more than {LIVE_STALE_DAYS} days ago, so daily updates may have stopped.")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--watch", action="store_true")
    a = ap.parse_args()
    if a.watch:
        problems = watch()
        print("\n".join(problems) or "The live site is up and recent.")
        return 1 if problems else 0
    result = report(DEFAULT)
    report_path().parent.mkdir(parents=True, exist_ok=True)
    report_path().write_text(json.dumps(result, indent=1) + "\n")
    text = summary(result)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as fh:
            fh.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
