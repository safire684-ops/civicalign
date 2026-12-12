"""Rehearse a Senate roster changeover (such as January 3, 2027) on a scratch copy. Nothing is published.

    PYTHONPATH=src python scripts/rehearse_congress_transition.py SCRATCH_DIR

Copies this working tree (with its verified data/raw snapshot) to SCRATCH_DIR, then edits the copy's roster the way a
new Congress's first days can look:
  * three senators whose terms end next are replaced by test senators (ids Z900001-Z900003) with no Voteview record;
  * one more senator leaves with no successor yet (a vacancy);
  * the committee file is left alone, so departed senators are still listed, as happens until the Senate reorganizes.
It re-stamps SNAPSHOT.json for the edited roster, runs the download check on it, every pipeline step after the fetch,
the full test suite and the supervisor, and prints what failed. Exit status 0 only if everything passed.
"""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEPS = ["civicalign.agents.verify", "civicalign.explain.bind", "civicalign.explain.context --check-fresh", "civicalign.ideology.ingest",
         "civicalign.ideology.bridge", "civicalign.ideology.anchors", "civicalign.ideology.bills", "civicalign.ideology.bill_outcomes",
         "civicalign.ideology.bill_outcomes --verify", "civicalign.ideology.compute", "civicalign.photos", "civicalign.build_pages",
         "civicalign.build_site"]


def changeover(root: Path) -> list[str]:
    raw = root / "data" / "raw"
    path = raw / "legislators-current.json"
    people = json.loads(path.read_text())
    sen = [p for p in people if p["terms"][-1]["type"] == "sen"]
    soonest = min(p["terms"][-1]["end"] for p in sen)
    ending = sorted((p for p in sen if p["terms"][-1]["end"] == soonest), key=lambda p: p["id"]["bioguide"])
    if len(ending) < 4:
        ending = sorted(sen, key=lambda p: (p["terms"][-1]["end"], p["id"]["bioguide"]))
    leave, vacate = ending[:3], ending[3]
    gone = {p["id"]["bioguide"] for p in leave + [vacate]}
    kept = [p for p in people if p["id"]["bioguide"] not in gone]
    for n, p in enumerate(leave, 1):
        t = p["terms"][-1]
        kept.append({"id": {"bioguide": f"Z90000{n}"}, "name": {"first": "Test", "last": f"Senator{n}", "official_full": f"Test Senator{n}"},
                     "bio": {}, "terms": [{"type": "sen", "start": t["end"], "end": "2099-01-03", "state": t["state"], "party": t["party"]}]})
    path.write_text(json.dumps(kept))
    snap_path = raw / "SNAPSHOT.json"
    snap = json.loads(snap_path.read_text())
    body = path.read_bytes()
    for s in snap["sources"]:
        if s["file"] == path.name:
            s.update(sha256=hashlib.sha256(body).hexdigest(), bytes=len(body), content_key=hashlib.sha256(body).hexdigest())
    snap_path.write_text(json.dumps(snap, indent=1))
    return [f"left: {sorted(p['id']['bioguide'] for p in leave)}; vacancy: {vacate['id']['bioguide']} ({vacate['terms'][-1]['state']})"]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    dest = Path(sys.argv[1])
    if dest.exists():
        print(f"{dest} exists; choose an empty scratch folder")
        return 2
    if not (ROOT / "data" / "raw" / "SNAPSHOT.json").exists():
        print("no verified snapshot in data/raw: run the fetch first (scripts/update.sh, step 1)")
        return 2
    shutil.copytree(ROOT, dest, symlinks=True, ignore=shutil.ignore_patterns(".git", "_site"))
    notes = changeover(dest)
    py = sys.executable
    env = {"PYTHONPATH": "src", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"}
    failed = []
    sys.path.insert(0, str(dest / "src"))
    from civicalign.agents import sources
    problem = sources._roster(dest / "data" / "raw" / "legislators-current.json")
    if problem:
        failed.append(f"download check refuses the roster: {problem}")
    for step in STEPS:
        r = subprocess.run([py, "-m", *step.split()], cwd=dest, env=env, capture_output=True, text=True)
        if r.returncode:
            failed.append(f"{step}: " + " | ".join(l for l in (r.stdout + r.stderr).splitlines() if "FAIL" in l or "Error" in l)[:300])
    r = subprocess.run([py, "-m", "pytest", "-q"], cwd=dest, env=env, capture_output=True, text=True)
    failed += [l for l in r.stdout.splitlines() if l.startswith("FAILED")]
    summary = next((l for l in reversed(r.stdout.splitlines()) if "passed" in l or "failed" in l), "")
    r = subprocess.run([py, "-m", "civicalign.agents.supervisor"], cwd=dest, env=env, capture_output=True, text=True)
    failed += [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("FAIL")]
    print("\n".join(notes))
    print(f"tests: {summary}")
    print("REHEARSAL PASSED" if not failed else "REHEARSAL FAILED:\n  " + "\n  ".join(failed))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
