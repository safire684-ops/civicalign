"""Rehearse a Senate changeover (such as January 3, 2027) on scratch copies, one scenario at a time. Nothing is published.

    PYTHONPATH=src python scripts/rehearse_congress_transition.py SCRATCH_DIR [--only NAME ...]

Each scenario copies this working tree (with its verified data/raw snapshot) into SCRATCH_DIR/<name>, edits the copy's
source files the way that day could look, re-stamps SNAPSHOT.json with the scenario's date and the edited files, and runs
the daily update's steps after the download exactly as the workflow does: the snapshot check first, and the build,
the full test suite and the supervisor only if it passes. Every scenario states in advance whether the update must
continue or stop, and which check must stop it. Test senators use ids Z9xxxxx and departure records point at
example.invalid: they are rehearsal fixtures, not predictions about real people.

  dec31_no_change          December 31: today's roster and votes.                           continue
  jan3_changeover          January 3, the new Congress's first day, before its data exists:  continue
                           senators whose terms end are replaced by new senators with no
                           votes, the rest start new terms, a special-election seat changes
                           hands, two seats are vacant (departures confirmed by a record),
                           and the committee file still lists departed senators.
  jan3_first_120th_rollcalls  days later, Voteview adds 120th-Congress rows: the site must     continue,
                           not use them for positions before the deliberate switch.           positions unchanged
  jan3_unconfirmed_departure  two seats empty with no official record of the departures.     stop
  jan3_missing_senator     a continuing senator vanishes from the roster without a record.    stop
  jan4_source_lag          January 4, but the roster source still shows the 119th Senate.    stop
  jan3_bogus_committee     a committee lists someone who never sat in this Congress.         stop
  jan3_missing_vote        a continuing senator's vote is missing from a roll call.          stop
  jan3_missing_rollcall    a roll call is missing from the middle of the roll-call file.     stop
  jan3_photo_outage        January 3 with the photo source down for every new senator, then  continue, then
                           back the next day.                                                photos arrive

The photo step never touches the network here. In each copy it gets a planned answer for every test senator (the
download fails, the source has no photo, or a photo arrives), so failed photo downloads are rehearsed on purpose:
in jan3_changeover every third new senator's download fails. A failed download must not stop the update: the senator
is listed to retry, shown with initials, and named in the health report.

For the scenarios that continue it also checks the built site: every departed senator is kept with their votes and
score, new senators are unscored with no caution, every continuing senator's Voteview score is the one from December 31,
and committees list only seated senators. For the ones that stop, it checks that nothing was built, that the accepted
roster didn't move, and that the data alert names the failed check. Exit status 0 only if every scenario behaved as
expected.
"""
import argparse
import csv
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERIFY = "civicalign.agents.verify"
STEPS = ["civicalign.explain.bind", "civicalign.explain.context --check-fresh", "civicalign.ideology.ingest",
         "civicalign.ideology.bridge", "civicalign.ideology.anchors", "civicalign.ideology.bills", "civicalign.ideology.bill_outcomes",
         "civicalign.ideology.bill_outcomes --verify", "civicalign.ideology.compute", "civicalign.photos", "civicalign.build_pages",
         "civicalign.build_site"]
BOUNDARY = "2027-01-03"
NEXT_END = "2033-01-03"
FIXTURE_SOURCE = "https://example.invalid/rehearsal-fixture"

# What the built site is summarised to, for comparisons between scenarios.
SUMMARY = r"""
import json
from civicalign import build_site as BS
core = BS.assemble()[0]
print(json.dumps({
  "senators": {s["id"]: {"seated": s["seated"], "photo": s["photo"], "score": (s["position"] or {}).get("v"), "status": (s["position"] or {}).get("s"),
                         "votes": s["votes"], "tally": s["tally"], "term_end": s["term_end"], "left_early": s["left_early"]}
               for s in core["senators"]},
  "senate": {k: v.get("v") if isinstance(v, dict) and "v" in v else v for k, v in core["senate"].items()},
  "committees": {c["code"]: {"members": sorted(m["id"] for m in c["members"]), "median": (c.get("committee_median") or {}).get("v")}
                 for c in core["committees"]},
  "record": len(json.dumps(core["record"])),
}, sort_keys=True))
"""


# The photo step in a copy: planned answers instead of the network (rehearsal_photo_plan.json: ids to fail, ids that
# get a photo; anyone else has none). Saved photos aren't asked for, as in the real step.
PHOTO_STEP = r"""
import json, struct, sys
from pathlib import Path
from civicalign import photos as PH
from civicalign.config import DEFAULT
plan = json.loads(Path("rehearsal_photo_plan.json").read_text()) if Path("rehearsal_photo_plan.json").exists() else {}
sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 275, 225, 1) + b"\x01\x11\x00"
JPEG = b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + sof + b"\x00" * 4000 + b"\xff\xd9"
def get(url):
    pid = url.rsplit("/", 1)[1][:-4]
    if pid in plan.get("fail", []):
        raise PH.PhotoError(f"{url}: <urlopen error timed out> (rehearsal)")
    return JPEG if pid in plan.get("photo", []) else None
r = PH.update(DEFAULT, get=get)
bad = PH.verify(DEFAULT)
print(f"photos: {len(r['saved'])} new, {len(r['unavailable'])} unavailable, retry {r['retry']}, errors {len(r['errors'])}")
sys.exit(1 if bad else 0)
"""


def photo_plan(root: Path, fail=(), photo=()) -> None:
    (root / "rehearsal_photo_plan.json").write_text(json.dumps({"fail": sorted(fail), "photo": sorted(photo)}))


def photo_record(root: Path) -> dict:
    m = json.loads((root / "data" / "photos" / "PHOTOS.json").read_text())
    m.setdefault("retry", {})
    return m


def health_items(root: Path) -> dict:
    r = run(root, "-c", "import json; from civicalign import health as H; print(json.dumps(H.report()))")
    return {i["code"]: i for i in json.loads(r.stdout)["items"]} if r.returncode == 0 else {}


def photo_checks(root: Path, site: dict, failing: list[str], arrived: list[str] = ()) -> list[str]:
    """A failed download is listed to retry (not as 'no photo'), shown with initials, and named in the health report."""
    out, m = [], photo_record(root)
    for b in failing:
        if b not in m["retry"] or b in m["unavailable"] or b in m["photos"]:
            out.append(f"{b}: a failed photo download isn't listed to retry")
        if site["senators"].get(b, {}).get("photo") is not None:
            out.append(f"{b}: shown with a photo although the download failed")
    for b in arrived:
        if b in m["retry"] or site["senators"].get(b, {}).get("photo") != f"photos/{b}.jpg":
            out.append(f"{b}: the photo that arrived isn't shown, or the retry wasn't cleared")
    h = health_items(root).get("photos_retry")
    if failing and not (h and h["level"] == "warn" and all(m["retry"][b]["name"] in h["text"] for b in failing if b in m["retry"])):
        out.append(f"the health report doesn't name the failed photo downloads: {h}")
    if not failing and h:
        out.append(f"the health report still lists photo retries: {h}")
    return out


# ---- editing a copy's sources ----
def raw(root: Path) -> Path:
    return root / "data" / "raw"


def load_roster(root: Path) -> list[dict]:
    return json.loads((raw(root) / "legislators-current.json").read_text())


def save_roster(root: Path, people: list[dict]) -> None:
    (raw(root) / "legislators-current.json").write_text(json.dumps(people))


def seated(people: list[dict]) -> list[dict]:
    return [p for p in people if p["terms"][-1]["type"] == "sen"]


def stamp(root: Path, day: str) -> None:
    """Re-stamp the copy's snapshot as a fetch on `day` that accepted the copy's current files."""
    path = raw(root) / "SNAPSHOT.json"
    snap = json.loads(path.read_text())
    when = f"{day}T11:05:00Z"
    snap["run_utc"] = when
    for s in snap["sources"]:
        f = raw(root) / s["file"]
        if f.exists():
            digest = hashlib.sha256(f.read_bytes()).hexdigest()
            s.update(sha256=digest, content_key=digest, bytes=f.stat().st_size)
        s["checked_utc"] = when
    path.write_text(json.dumps(snap, indent=1))


def changeover(root: Path) -> dict:
    """The January 3 roster: who left, who is new, who continues. Returns the facts the checks below need."""
    people = load_roster(root)
    sen = sorted(seated(people), key=lambda p: p["id"]["bioguide"])
    ending = [p for p in sen if p["terms"][-1]["end"] == BOUNDARY]
    special = [p for p in sen if p["terms"][-1].get("end-type") == "special-election" and p["terms"][-1]["end"] < BOUNDARY]
    newest = max(ending, key=lambda p: p["terms"][-1]["start"])          # the most recently seated returns: still under 30 votes
    leaving = [p for i, p in enumerate(ending) if i % 2 == 0 and p is not newest] + special
    returning = [p for p in ending if p not in leaving]
    continuing = [p for p in sen if p["terms"][-1]["end"] > BOUNDARY]
    states_left = {p["terms"][-1]["state"] for p in leaving}
    vacated, used = [], set()
    for p in continuing:                                                  # two vacancies, in states no one else left
        st = p["terms"][-1]["state"]
        if st not in states_left and st not in used and len(vacated) < 2:
            vacated.append(p)
            used.add(st)
    gone = {p["id"]["bioguide"] for p in leaving + vacated}
    kept = [p for p in people if p["id"]["bioguide"] not in gone]
    for p in kept:
        if p in returning:
            t = p["terms"][-1]
            p["terms"].append({**{k: t[k] for k in ("type", "state", "party") if k in t}, "start": BOUNDARY, "end": NEXT_END, "class": t.get("class")})
    newcomers = []
    for n, p in enumerate(leaving, 1):
        t = p["terms"][-1]
        b = f"Z9{n:05d}"
        newcomers.append(b)
        kept.append({"id": {"bioguide": b}, "name": {"first": "Test", "last": f"Arrival{n}", "official_full": f"Test Arrival{n}"}, "bio": {},
                     "terms": [{"type": "sen", "start": BOUNDARY, "end": NEXT_END, "state": t["state"], "party": t["party"]}]})
    save_roster(root, kept)
    return {"left": sorted(p["id"]["bioguide"] for p in leaving), "vacated": sorted(p["id"]["bioguide"] for p in vacated),
            "returning": sorted(p["id"]["bioguide"] for p in returning), "newcomers": newcomers, "newest_returning": newest["id"]["bioguide"],
            "continuing": sorted(p["id"]["bioguide"] for p in continuing if p not in vacated)}


def record_departures(root: Path, bioguides: list[str]) -> None:
    path = root / "data" / "legislative" / "roster_departures.json"
    body = json.loads(path.read_text())
    body["departures"] = [{"bioguide": b, "left_on": BOUNDARY, "reason": "rehearsal fixture", "official_source": FIXTURE_SOURCE,
                           "confirmed_by": "rehearsal", "confirmed_on": BOUNDARY} for b in bioguides]
    path.write_text(json.dumps(body, indent=1))


def drop_senator(root: Path, bioguide: str) -> None:
    save_roster(root, [p for p in load_roster(root) if p["id"]["bioguide"] != bioguide])


def bogus_committee_member(root: Path) -> None:
    path = raw(root) / "committee-membership-current.json"
    body = json.loads(path.read_text())
    code = sorted(c for c in body if c.startswith("SS"))[0]
    body[code].append({"name": "Not A Senator", "party": "minority", "rank": 99, "bioguide": "Z999999"})
    path.write_text(json.dumps(body))


def icpsr_of(root: Path, bioguide: str, congress: int = 119) -> str:
    with (raw(root) / "HSall_members.csv").open() as fh:
        return next(r["icpsr"] for r in csv.DictReader(fh) if r["bioguide_id"] == bioguide and r["congress"] == str(congress) and r["chamber"] == "Senate")


def rewrite_csv(path: Path, keep) -> int:
    with path.open() as fh:
        reader = csv.reader(fh)
        header = next(reader)
        rows = list(reader)
    kept = [r for r in rows if keep(dict(zip(header, r)))]
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(kept)
    return len(rows) - len(kept)


def missing_vote(root: Path, bioguide: str) -> None:
    icpsr = icpsr_of(root, bioguide)
    last = max(int(r["rollnumber"]) for r in csv.DictReader((raw(root) / "S119_rollcalls.csv").open()))
    removed = rewrite_csv(raw(root) / "S119_votes.csv", lambda r: not (r["icpsr"] == icpsr and int(r["rollnumber"]) == last))
    assert removed == 1, removed


def missing_rollcall(root: Path) -> None:
    numbers = sorted(int(r["rollnumber"]) for r in csv.DictReader((raw(root) / "S119_rollcalls.csv").open()))
    middle = numbers[len(numbers) // 2]
    assert rewrite_csv(raw(root) / "S119_rollcalls.csv", lambda r: int(r["rollnumber"]) != middle) == 1


def first_120th_rows(root: Path, bioguides: list[str]) -> None:
    """Voteview starts the 120th Congress: Senate rows for 120 appear in HSall_members.csv (and S120 files exist). The
    site stays on the 119th until the owner approves the switch, so none of this may reach it."""
    path = raw(root) / "HSall_members.csv"
    with path.open() as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames
        rows = list(reader)
    template = next(r for r in rows if r["congress"] == "119" and r["chamber"] == "Senate")
    extra = []
    for n, b in enumerate(bioguides):
        old = next((r for r in rows if r["bioguide_id"] == b and r["chamber"] == "Senate"), None)
        row = dict(old or template)
        # Voteview gives a legislator one first-dimension score for a whole career, so a continuing senator's 120th row
        # repeats it; a new senator gets their first score. The 120th vote count (12) differs from every 119th count.
        row.update(congress="120", chamber="Senate", bioguide_id=b, nominate_number_of_votes="12", icpsr=(old or {}).get("icpsr") or str(99000 + n),
                   **({} if old else {"nominate_dim1": f"{0.5 - 0.01 * n:.3f}", "bioname": f"ARRIVAL{n}, Test"}))
        extra.append(row)
    with path.open("a", newline="") as fh:
        csv.DictWriter(fh, fieldnames=header).writerows(extra)
    (raw(root) / "S120_rollcalls.csv").write_text("congress,chamber,rollnumber,date\n" + "".join(f"120,Senate,{i},2027-01-0{5 + i}\n" for i in range(1, 4)))


# ---- running a copy ----
def run(dest: Path, *args: str) -> subprocess.CompletedProcess:
    env = {"PYTHONPATH": "src", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"}
    return subprocess.run([sys.executable, *args], cwd=dest, env=env, capture_output=True, text=True)


def fresh_copy(src: Path, dest: Path) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, symlinks=True, ignore=shutil.ignore_patterns(".git", "_site", "__pycache__", ".pytest_cache"))
    return dest


def fingerprint(dest: Path) -> dict:
    """What a stopped run must leave untouched: the built pages, the versioned records and the accepted roster."""
    out = {}
    for rel in ("demo/senator-check.html", "demo/methodology.html", "data/legislative/roster_accepted.json"):
        p = dest / rel
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
    for p in sorted((dest / "data" / "ideology").rglob("*.jsonl")):
        out[str(p.relative_to(dest))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def full_run(dest: Path, tests: bool) -> list[str]:
    failed = []
    for step in STEPS:
        r = run(dest, "-c", PHOTO_STEP) if step == "civicalign.photos" else run(dest, "-m", *step.split())
        if r.returncode:
            failed.append(f"{step}: " + " | ".join(l for l in (r.stdout + r.stderr).splitlines() if "FAIL" in l or "Error" in l)[:400])
            return failed
    if tests:
        r = run(dest, "-m", "pytest", "-q", "-p", "no:cacheprovider")
        failed += [l for l in r.stdout.splitlines() if l.startswith("FAILED") or l.startswith("ERROR")]
        if r.returncode and not failed:
            failed.append("pytest: " + r.stdout[-400:])
    r = run(dest, "-m", "civicalign.agents.supervisor")
    failed += [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("FAIL")]
    if r.returncode and not failed:
        failed.append("supervisor: " + r.stdout[-400:])
    return failed


def summary(dest: Path) -> dict:
    r = run(dest, "-c", SUMMARY)
    if r.returncode:
        raise RuntimeError(r.stderr[-800:])
    return json.loads(r.stdout)


def alert_lines(dest: Path) -> list[str]:
    spec = importlib.util.spec_from_file_location("rehearsal_data_alert", dest / "scripts" / "data_alert.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    failed_file = dest / "data" / "processed" / "snapshot_checks_failed.json"
    return mod.problems("failure", None, json.loads(failed_file.read_text()) if failed_file.exists() else None)


# ---- the scenarios ----
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("scratch")
    ap.add_argument("--only", nargs="*", default=None, help="run only these scenarios (dec31_no_change and jan3_changeover always run)")
    ap.add_argument("--skip-tests", action="store_true", help="skip pytest inside the copies (faster; not for the final rehearsal)")
    a = ap.parse_args()
    scratch = Path(a.scratch)
    if not (raw(ROOT) / "SNAPSHOT.json").exists() or not (raw(ROOT) / "legislators-current.json").exists():
        print("no verified snapshot in data/raw: run the fetch first (scripts/fetch_data.sh)")
        return 2
    scratch.mkdir(parents=True, exist_ok=True)
    wanted = lambda name: a.only is None or name in a.only
    results: list[tuple[str, bool, str]] = []

    def expect_stop(name: str, base: Path, edit, check: str, day: str = BOUNDARY) -> None:
        if not wanted(name):
            return
        dest = fresh_copy(base, scratch / name)
        edit(dest)
        stamp(dest, day)
        before = fingerprint(dest)
        r = run(dest, "-m", VERIFY)
        failed = [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("FAIL")]
        named = [l for l in failed if check in l]
        alerts = alert_lines(dest)
        problems = []
        if r.returncode == 0:
            problems.append("the snapshot check passed; the update would have continued")
        if not named:
            problems.append(f"expected the check '{check}' to fail; failed: {failed}")
        if fingerprint(dest) != before:
            problems.append("something changed although the run stopped")
        if not any(check in l for l in alerts):
            problems.append(f"the data alert doesn't name the failed check: {alerts}")
        results.append((name, not problems, "; ".join(problems) or f"stopped by: {named[0]} | alert: {alerts[1] if len(alerts) > 1 else alerts}"))

    # December 31: nothing changes; the accepted roster is recorded.
    dec31 = fresh_copy(ROOT, scratch / "dec31_no_change")
    stamp(dec31, "2026-12-31")
    r = run(dec31, "-m", VERIFY)
    accepted_after_dec31 = dec31 / "data" / "legislative" / "roster_accepted.json"
    failed = [] if r.returncode == 0 else [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("FAIL")] or ["verify failed"]
    if not failed and not accepted_after_dec31.exists():
        failed.append("the accepted roster wasn't recorded")
    pristine = fresh_copy(dec31, scratch / "_dec31_checked")             # the state every January scenario starts from
    failed = failed or full_run(dec31, not a.skip_tests)
    results.append(("dec31_no_change", not failed, "; ".join(failed) or "every step, test and supervisor check passed"))
    before = summary(dec31) if not failed else None

    # January 3: the changeover, before any 120th-Congress data exists.
    jan3 = fresh_copy(pristine, scratch / "jan3_changeover")
    facts = changeover(jan3)
    record_departures(jan3, facts["vacated"])
    photo_fail = facts["newcomers"][::3]                                  # every third new senator's photo download fails
    photo_plan(jan3, fail=photo_fail)
    stamp(jan3, BOUNDARY)
    r = run(jan3, "-m", VERIFY)
    failed = [] if r.returncode == 0 else [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("FAIL")] or ["verify failed"]
    check_lines = [l.strip() for l in r.stdout.splitlines() if "unscored senators are new" in l or "left before their term" in l]
    failed = failed or full_run(jan3, not a.skip_tests)
    after = None
    if not failed:
        after = summary(jan3)
        failed += site_checks(before, after, facts)
        failed += photo_checks(jan3, after, photo_fail)
    (scratch / "jan3_facts.json").write_text(json.dumps(facts, indent=1))
    results.append(("jan3_changeover", not failed, "; ".join(failed) or
                    f"{len(facts['left'])} left at the end of their term, {len(facts['newcomers'])} new with no votes, "
                    f"{len(facts['vacated'])} vacancies, {len(facts['returning'])} returning, {len(photo_fail)} photo downloads "
                    f"failed (listed to retry, initials shown, named in the health report); " + " | ".join(check_lines)))

    # The photo source is down for every new senator on January 3 and back the next day.
    if wanted("jan3_photo_outage"):
        dest = fresh_copy(pristine, scratch / "jan3_photo_outage")
        changeover(dest)
        record_departures(dest, facts["vacated"])
        photo_plan(dest, fail=facts["newcomers"])
        stamp(dest, BOUNDARY)
        r = run(dest, "-m", VERIFY)
        failed = [] if r.returncode == 0 else [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("FAIL")] or ["verify failed"]
        failed = failed or full_run(dest, False)
        since = {}
        if not failed:
            failed += photo_checks(dest, summary(dest), facts["newcomers"])
            since = {b: photo_record(dest)["retry"].get(b, {}).get("since") for b in facts["newcomers"]}
        if not failed:                                                    # the next day: the source answers again
            photo_plan(dest, photo=facts["newcomers"])
            failed += full_run(dest, False)
            if not failed:
                failed += photo_checks(dest, summary(dest), [], arrived=facts["newcomers"])
        results.append(("jan3_photo_outage", not failed, "; ".join(failed) or
                        f"all {len(facts['newcomers'])} new senators' downloads failed: the update continued, each listed to retry "
                        f"(since {sorted(set(since.values()))}) with initials and named in the health report; the next run saved "
                        "every photo and cleared the retries"))

    # The same day after Voteview starts the 120th: the site must not change.
    if wanted("jan3_first_120th_rollcalls"):
        dest = fresh_copy(pristine, scratch / "jan3_first_120th_rollcalls")
        changeover(dest)
        record_departures(dest, facts["vacated"])
        first_120th_rows(dest, [b for b in facts["continuing"] + facts["returning"] + facts["newcomers"]])
        stamp(dest, "2027-01-08")
        r = run(dest, "-m", VERIFY)
        failed = [] if r.returncode == 0 else [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("FAIL")] or ["verify failed"]
        failed = failed or full_run(dest, False)
        career, caution = [], []
        if after is None:
            failed.append("no January 3 site to compare with (jan3_changeover failed)")
        if not failed:
            later = summary(dest)
            # The position, this Congress's vote count and the tally must not move. The career total is defined as
            # every recorded vote in Voteview's member file (METHODOLOGY.md), so it grows when Voteview adds the 120th's
            # votes; that is reported, not judged here.
            def fixed(s):
                return s and (s["score"], (s["votes"] or {}).get("congress"), s["tally"])
            moved = [b for b in after["senators"] if fixed(after["senators"][b]) != fixed(later["senators"].get(b))]
            if moved:
                failed.append(f"scores or this Congress's vote counts changed before the switch to the 120th: {moved[:5]}")
            career = [b for b in after["senators"] if (after["senators"][b]["votes"] or {}).get("career") != (later["senators"][b]["votes"] or {}).get("career")]
            caution = [b for b in career if (after["senators"][b]["votes"] or {}).get("caution") != (later["senators"][b]["votes"] or {}).get("caution")]
            if after["senate"] != later["senate"] or after["committees"] != later["committees"]:
                failed.append("Senate averages, medians or committee figures changed before the switch")
            if any(later["senators"][b]["score"] is not None for b in facts["newcomers"]):
                failed.append("a new senator received a score from a 120th-Congress row")
        results.append(("jan3_first_120th_rollcalls", not failed, "; ".join(failed) or
                        "120th-Congress rows present; every score, 119th vote count, tally, average, median and committee figure "
                        f"equals January 3's; new senators still unscored. Noted, not judged: {len(career)} career totals include the "
                        f"new rows, changing {len(caution)} caution(s)"))

    left, cont = facts["left"], facts["continuing"]
    expect_stop("jan3_unconfirmed_departure", pristine, lambda d: changeover(d),
                "senators who left before their term ended are confirmed")
    expect_stop("jan3_missing_senator", pristine, lambda d: (changeover(d), record_departures(d, facts["vacated"]), drop_senator(d, cont[-1])),
                "senators who left before their term ended are confirmed")
    expect_stop("jan4_source_lag", pristine, lambda d: None, "no seated senator's term has already ended", day="2027-01-04")
    expect_stop("jan3_bogus_committee", pristine, lambda d: (changeover(d), record_departures(d, facts["vacated"]), bogus_committee_member(d)),
                "committee members are current or former senators")
    expect_stop("jan3_missing_vote", pristine, lambda d: (changeover(d), record_departures(d, facts["vacated"]), missing_vote(d, cont[0])),
                "every seated senator has a vote recorded")
    expect_stop("jan3_missing_rollcall", pristine, lambda d: (changeover(d), record_departures(d, facts["vacated"]), missing_rollcall(d)),
                "roll-call numbers run without gaps")

    width = max(len(n) for n, _, _ in results)
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name:<{width}}  {detail}")
    bad = [n for n, ok, _ in results if not ok]
    print("REHEARSAL PASSED" if not bad else f"REHEARSAL FAILED: {bad}")
    return 0 if not bad else 1


def site_checks(before: dict, after: dict, facts: dict) -> list[str]:
    """The January 3 site against December 31's: history kept, newcomers unscored, Voteview scores unchanged."""
    out = []
    b, a = before["senators"], after["senators"]
    for x in facts["left"] + facts["vacated"]:
        if x not in a:
            out.append(f"departed senator {x} disappeared from the site")
        elif a[x]["seated"] or a[x]["score"] != b[x]["score"] or a[x]["votes"] != b[x]["votes"] or a[x]["tally"] != b[x]["tally"]:
            out.append(f"departed senator {x}'s record changed")
    for x in facts["newcomers"]:
        s = a.get(x)
        if not s or not s["seated"] or s["score"] is not None or (s["votes"] or {}).get("caution") is not None:
            out.append(f"new senator {x} is not shown seated and unscored: {s}")
    for x in facts["continuing"] + facts["returning"]:
        if a[x]["score"] != b[x]["score"] or a[x]["votes"] != b[x]["votes"]:
            out.append(f"continuing senator {x}'s score or vote counts changed")
    seated_now = {x for x, s in a.items() if s["seated"]}
    for code, c in after["committees"].items():
        if not set(c["members"]) <= seated_now:
            out.append(f"committee {code} lists someone not seated")
    if before["record"] != after["record"]:
        out.append("the roll-call record changed size")
    return out


if __name__ == "__main__":
    sys.exit(main())
