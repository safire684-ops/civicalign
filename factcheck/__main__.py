"""CivicAlign's independent fact checker.

    python -m factcheck run [--site URL_OR_FOLDER] [--out FOLDER]     deterministic checks (GitHub runs this daily)
    python -m factcheck ai [--bill ID ...] [--limit N] [--model M]    AI review with the signed-in Claude Code
    python -m factcheck issue FOLDER                                  update the GitHub issue from a report

Nothing here changes the website.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import ai, issue, report
from .fetch import Fetcher
from .run import run
from .site import LIVE, load


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m factcheck", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="check the published site against official sources")
    r.add_argument("--site", default=LIVE)
    r.add_argument("--out", type=Path, default=Path("factcheck-report"))
    r.add_argument("--cache", type=Path, default=None, help="keep downloads here (local runs)")
    a = sub.add_parser("ai", help="AI review of AI-written claims, using the signed-in Claude Code")
    a.add_argument("--site", default=LIVE)
    a.add_argument("--bill", action="append", help="only this bill id (repeatable)")
    a.add_argument("--limit", type=int, default=None, help="at most this many claims")
    a.add_argument("--model", default=None)
    a.add_argument("--redo", action="store_true", help="check claims again even if they have a verdict")
    a.add_argument("--cache", type=Path, default=None)
    a.add_argument("--bills", type=Path, default=None, help="check the claims in this bills.json (e.g. a new import the site is holding back)")
    i = sub.add_parser("issue", help="update the GitHub issue from a report folder")
    i.add_argument("folder", type=Path)
    args = ap.parse_args(argv)

    if args.cmd == "run":
        rep, crashes = run(args.site, Fetcher(cache=args.cache))
        report.write(rep, args.out, run_url=os.environ.get("RUN_URL", ""))
        c, s = rep["counts"], rep["by_severity"]
        print(f"{args.out}/report.md: " + ", ".join(f"{k} {v:,}" for k, v in c.items()) + f"; serious {s['serious']}")
        for x in crashes:
            print(f"CHECK FAILED: {x}", file=sys.stderr)
        return 1 if crashes else 0
    if args.cmd == "ai":
        fetch = Fetcher(cache=args.cache)
        bills = json.loads(args.bills.read_text()) if args.bills else None
        tally = ai.check(load(args.site, fetch), fetch, only=set(args.bill or []), limit=args.limit, model=args.model, redo=args.redo, bills=bills)
        print(json.dumps(tally))
        return 1 if "stopped" in tally else 0
    rep = json.loads((args.folder / "report.json").read_text())
    print("fact-check issue:", issue.apply(rep, os.environ.get("RUN_URL", "")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
