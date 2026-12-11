"""Authoritative current-membership data from unitedstates/congress-legislators.

This is the ONLY thing that decides who currently holds a seat. Voteview's
member file cannot answer that question -- see sources/voteview.py.
"""
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Senator:
    bioguide: str
    name: str
    state: str
    party: str  # "Republican" | "Democrat" | "Independent"
    # The caucus the roster records for an Independent ("Democrat" for Sanders
    # and King today); None for members of the two parties and for anyone whose
    # term carries no caucus field. Read, never inferred.
    caucus: str | None = None


@dataclass(frozen=True)
class CommitteeMember:
    bioguide: str
    title: str | None  # "Chairman", "Ranking Member", "Vice Chairman", or None


# A seat can be vacant for days or weeks (a resignation or death before a successor is sworn in, as Ohio and Florida
# were in January 2025), so the roster is never required to hold exactly 100. It must still look like the Senate:
# every state has one or two senators, and no more than a handful of seats are empty, which catches a truncated file.
MIN_FILLED = 95


def senate_fill_problem(states: list[str]) -> str | None:
    """Why a list of seated senators' states can't be the current Senate, or None if it can (vacancies allowed)."""
    per: dict[str, int] = {}
    for st in states:
        per[st] = per.get(st, 0) + 1
    if len(states) > 100:
        return f"{len(states)} sitting senators; a Senate has at most 100"
    if any(n > 2 for n in per.values()):
        return f"more than two senators for {sorted(s for s, n in per.items() if n > 2)}"
    if len(per) < 50:
        return f"only {len(per)} states have a senator; every state keeps at least one"
    if len(states) < MIN_FILLED:
        return f"only {len(states)} sitting senators; more than {100 - MIN_FILLED} vacancies looks like a broken roster"
    return None


def vacancies(states: list[str]) -> dict[str, int]:
    """state -> empty seats."""
    per: dict[str, int] = {}
    for st in states:
        per[st] = per.get(st, 0) + 1
    return {st: 2 - n for st, n in sorted(per.items()) if n < 2}


def load_current_senators(path: Path) -> dict[str, Senator]:
    """The people seated right now (100 when no seat is vacant), keyed by bioguide id."""
    people = json.loads(path.read_text())
    out: dict[str, Senator] = {}
    for p in people:
        term = p["terms"][-1]
        if term["type"] != "sen":
            continue
        bioguide = p["id"]["bioguide"]
        out[bioguide] = Senator(
            bioguide=bioguide,
            name=p["name"].get("official_full") or p["name"]["last"],
            state=term["state"],
            party=term.get("party", "Unknown"),
            caucus=term.get("caucus"),
        )
    return out


def load_senate_committees(path: Path) -> dict[str, list[CommitteeMember]]:
    """Senate standing (SS*) and select (SL*) committees only.

    Four-character codes are top-level committees; longer codes are
    subcommittees, which would double-count their parent's members.
    """
    raw = json.loads(path.read_text())
    out: dict[str, list[CommitteeMember]] = {}
    for code, members in raw.items():
        if not code.startswith(("SS", "SL")) or len(code) != 4:
            continue
        out[code] = [
            CommitteeMember(bioguide=m["bioguide"], title=m.get("title"))
            for m in members
            if m.get("bioguide")
        ]
    return out
