"""Seat and vote integrity for the daily check (agents/verify.py), safe across a Senate changeover such as January 3, 2027.

The old rule asked for at least 80 senators with a score. After a new Congress opens, up to a third of the seats can be
held by people with no votes yet, and a vacancy or two more would stop every update even though nothing was wrong. These
checks ask the precise questions instead, one senator and one roll call at a time:

  * Votes: the roll-call numbers run without gaps, every roll call records at least MIN_FILLED senators, and every
    seated senator has a recorded vote (Yea, Nay, Present or Not Voting) on every roll call held after they took their
    seat. A senator who simply hasn't had MIN_SCORED_VOTES roll calls yet is new, not missing.
  * Scores: an unscored senator is allowed when they are new. A senator with a full record but no score is "awaiting
    Voteview's estimate"; a few are tolerated, more means the member file is broken.
  * Roster dates: no seated senator's term has already ended (a roster that hasn't caught up with a changeover) and no
    term starts in the future (a successor listed before taking office).
  * Departures: every senator who was seated at the last accepted check and isn't now either reached the end of their
    term or is confirmed by an official record in data/legislative/roster_departures.json. Nobody is dropped from the
    roster early on the community roster file's word alone.
  * Identity: a continuing senator keeps their state; a new senator has a well-formed Bioguide id, a name and a state.

Nothing here reads or changes a score, a caution threshold, an average, a median or a graph. It decides only whether a
snapshot is safe to build from; if not, the run stops and the last verified site stays up.
"""
from __future__ import annotations

import csv
import json
import re
from datetime import date
from pathlib import Path

from ..sources.rosters import MIN_FILLED

MAX_AWAITING_ESTIMATE = 2      # seated senators with a full voting record but no Voteview score yet, before it's an error
CONTINUOUS_GAP_DAYS = 7        # Senate terms this close together count as one continuous service
STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA "
             "RI SC SD TN TX UT VT VA WA WV WI WY".split())
BIOGUIDE = re.compile(r"^[A-Z]\d{6}$")


def seated_people(roster_json: Path) -> dict[str, dict]:
    """bioguide -> the roster entry, for everyone whose latest term is a Senate term (the roster's rule for 'seated')."""
    return {p["id"]["bioguide"]: p for p in json.loads(roster_json.read_text()) if p["terms"][-1]["type"] == "sen"}


def service_start(person: dict) -> str:
    """The first day of the senator's current continuous Senate service."""
    sen = [t for t in person["terms"] if t["type"] == "sen"]
    start = sen[-1]["start"]
    for t in reversed(sen[:-1]):
        if (date.fromisoformat(start) - date.fromisoformat(t["end"])).days <= CONTINUOUS_GAP_DAYS:
            start = t["start"]
        else:
            break
    return start


def accepted_entry(person: dict) -> dict:
    t = person["terms"][-1]
    return {"state": t["state"], "term_start": t["start"], "term_end": t["end"], "lis": person["id"].get("lis"),
            "name": person["name"].get("official_full") or person["name"].get("last", "")}


def accepted_record(seated: dict[str, dict], previous: dict | None) -> dict:
    """The accepted roster to keep: who is seated now, and everyone seated at an earlier accepted check who has left
    since ("former"), with the Senate's own member id (LIS) they had on the roster. The official vote records name
    senators by that id; keeping it lets a departed senator's past votes still be matched exactly (explain/bind.py),
    where a name match fails on everyday first names such as "Mitch" or "Tommy"."""
    now = {b: accepted_entry(p) for b, p in sorted(seated.items())}
    former = dict((previous or {}).get("former", {}))
    former.update({b: e for b, e in (previous or {}).get("seated", {}).items() if b not in now})
    return {"seated": now, "former": {b: e for b, e in sorted(former.items()) if b not in now}}


def vote_records(rollcalls_csv: Path, votes_csv: Path, members_csv: Path, congress: int):
    """(roll number -> date, roll number -> members recorded, bioguide -> roll numbers recorded). Cast codes 1-9 are
    a record (Yea, Nay, Present, Not Voting); 0 means not a member at the time."""
    dates = {int(r["rollnumber"]): r["date"] for r in csv.DictReader(rollcalls_csv.open())}
    icpsr: dict[str, str] = {}
    with members_csv.open() as fh:
        for r in csv.DictReader(fh):
            if r["chamber"] == "Senate" and r["congress"] == str(congress) and r["bioguide_id"]:
                icpsr[r["icpsr"]] = r["bioguide_id"]
    per_roll: dict[int, int] = {}
    per_senator: dict[str, set[int]] = {}
    for r in csv.DictReader(votes_csv.open()):
        if 1 <= int(float(r["cast_code"])) <= 9:
            n = int(r["rollnumber"])
            per_roll[n] = per_roll.get(n, 0) + 1
            per_senator.setdefault(icpsr.get(r["icpsr"], f"icpsr:{r['icpsr']}"), set()).add(n)
    return dates, per_roll, per_senator


def vote_checks(seated: dict[str, dict], scores: set[str], dates: dict[int, str], per_roll: dict[int, int],
                per_senator: dict[str, set[int]], min_votes: int) -> list[tuple[str, bool, str]]:
    out = []
    numbers = sorted(dates)
    gaps = sorted(set(range(1, numbers[-1] + 1)) - set(numbers)) if numbers else []
    out.append(("roll-call numbers run without gaps", not gaps, f"missing {gaps[:5]}" if gaps else f"{len(numbers)} roll calls"))
    thin = sorted(n for n in numbers if per_roll.get(n, 0) < MIN_FILLED)
    out.append((f"every roll call records at least {MIN_FILLED} senators", not thin,
                f"too few on {[(n, per_roll.get(n, 0)) for n in thin[:5]]}" if thin else
                (f"{min(per_roll.get(n, 0) for n in numbers)}-{max(per_roll.get(n, 0) for n in numbers)} per roll call" if numbers else "no roll calls yet")))
    missing, new, awaiting = [], [], []
    for b, p in sorted(seated.items()):
        start = service_start(p)
        since = {n for n, d in dates.items() if d > start}
        lacking = since - per_senator.get(b, set())
        if lacking:
            missing.append(f"{b} ({len(lacking)} of {len(since)})")
        if b in scores:
            continue
        (new if len(since) < min_votes else awaiting).append(b)
    out.append(("every seated senator has a vote recorded on every roll call since taking their seat", not missing,
                f"votes missing for {missing[:5]}" if missing else f"{len(seated)} senators complete"))
    out.append((f"unscored senators are new (fewer than {min_votes} roll calls yet) or briefly awaiting Voteview's estimate",
                len(awaiting) <= MAX_AWAITING_ESTIMATE,
                f"{len(scores)} scored; new: {len(new)}{' ' + str(new[:5]) if new else ''}; awaiting an estimate: {len(awaiting)}"
                f"{' ' + str(awaiting[:5]) if awaiting else ''} (limit {MAX_AWAITING_ESTIMATE})"))
    return out


def roster_checks(seated: dict[str, dict], today: str, accepted: dict[str, dict] | None,
                  departures: list[dict]) -> list[tuple[str, bool, str]]:
    out = []
    ended, overrun, early = [], [], []
    for b, p in sorted(seated.items()):
        sen = [t for t in p["terms"] if t["type"] == "sen"]
        if any(t["start"] <= today <= t["end"] for t in sen):
            continue
        last = max((t for t in sen if t["start"] <= today), key=lambda t: t["start"], default=None)
        if last is None:
            early.append(f"{b} (starts {min(t['start'] for t in sen)})")
        elif last.get("end-type") == "special-election":
            # A special-election term lasts until the winner is sworn in; the roster's end date is only an estimate.
            overrun.append(f"{b} (recorded to {last['end']})")
        else:
            ended.append(f"{b} ({last['end']})")
    out.append(("no seated senator's term has already ended (the roster has caught up)", not ended,
                f"terms ended before {today}, so the roster is out of date: {ended[:5]}{' and more' if len(ended) > 5 else ''}" if ended else
                f"as of {today}" + (f"; special-election terms past their estimated end, serving until a successor is sworn in: {overrun}" if overrun else "")))
    out.append(("no one is listed as seated before their term starts", not early, f"not yet in office: {early[:5]}" if early else ""))
    if accepted is None:
        out.append(("departures since the last accepted roster are confirmed", True, "no accepted roster recorded yet; this run records one"))
        return out
    moved = sorted(f"{b} {accepted[b]['state']}->{p['terms'][-1]['state']}" for b, p in seated.items()
                   if b in accepted and accepted[b]["state"] != p["terms"][-1]["state"])
    out.append(("continuing senators keep their state", not moved, str(moved[:5]) if moved else f"{len(set(seated) & set(accepted))} continuing"))
    newcomers = sorted(set(seated) - set(accepted))
    bad = [b for b in newcomers if not BIOGUIDE.match(b) or not (seated[b]["name"].get("official_full") or seated[b]["name"].get("last"))
           or seated[b]["terms"][-1]["state"] not in STATES]
    out.append(("new senators have a Bioguide id, a name and a state", not bad,
                f"malformed: {bad[:5]}" if bad else f"{len(newcomers)} new: {newcomers[:5]}" if newcomers else "none new"))
    confirmed = {d["bioguide"]: d for d in departures if d.get("official_source", "").startswith("https://") and d.get("confirmed_by")}
    gone = sorted(set(accepted) - set(seated))
    scheduled = [b for b in gone if accepted[b]["term_end"] <= today]
    unconfirmed = [b for b in gone if b not in scheduled and b not in confirmed]
    out.append(("senators who left before their term ended are confirmed by an official record", not unconfirmed,
                f"not confirmed: {[f'{b} ({accepted[b]['name']}, {accepted[b]['state']}, term to {accepted[b]['term_end']})' for b in unconfirmed[:5]]}; "
                "add an official record to data/legislative/roster_departures.json, or wait for the roster to be corrected"
                if unconfirmed else f"{len(gone)} left: {len(scheduled)} at the end of their term, {len(gone) - len(scheduled)} confirmed" if gone else "nobody left"))
    return out
