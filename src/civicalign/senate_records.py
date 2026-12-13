"""Official U.S. Senate records that take priority over the community roster and the legislative files.

data/legislative/senator_corrections.json is maintained by hand (owner decision of December 13, 2026, Issue #33): when
an official Senate page and the community roster (unitedstates/congress-legislators) or the legislative files disagree,
the official record is used. Every entry names its official senate.gov source and the date it was checked; a file with
an entry that doesn't is refused, so the build stops instead of publishing an unsourced date or member.

  service_end        a departed senator's last day in office, replacing the date the legislative files give
  committee_members  a member the official Senate committee list names but the community roster doesn't yet; used
                     only while the roster still lacks that member, so the entry retires itself when the roster
                     catches up (the health report then says it can be removed)
"""
import hashlib
import json
import re
from datetime import date
from pathlib import Path

from .config import DEFAULT, Config

OFFICIAL = re.compile(r"https://([a-z]+\.)*senate\.gov/")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
SOURCE_NAME = "U.S. Senate official committee membership list (data/legislative/senator_corrections.json)"


class RecordError(Exception):
    pass


def path(cfg: Config = DEFAULT) -> Path:
    return cfg.ideology_dir.parent / "legislative" / "senator_corrections.json"


def load(cfg: Config = DEFAULT, today: str | None = None) -> dict:
    """The checked file, or an empty one if there is none. Raises RecordError for an entry without an official
    source, a check date (not in the future) or a well-formed value."""
    p = path(cfg)
    if not p.exists():
        return {"sources": {}, "service_end": {}, "committee_members": {}}
    data = json.loads(p.read_text())
    today = today or date.today().isoformat()
    sources = data.get("sources", {})
    for k, s in sources.items():
        if not OFFICIAL.match(s.get("url", "")):
            raise RecordError(f"source {k} is not an official Senate page: {s.get('url')}")

    def check(where: str, r: dict) -> None:
        if not r.get("sources") or any(x not in sources for x in r["sources"]):
            raise RecordError(f"{where}: needs official sources listed in 'sources'")
        if not DAY.fullmatch(r.get("verified") or "") or r["verified"] > today:
            raise RecordError(f"{where}: needs the date it was checked (YYYY-MM-DD, not in the future)")
        if not r.get("official_record"):
            raise RecordError(f"{where}: needs the official record's wording")

    for sid, r in data.get("service_end", {}).items():
        check(f"service end for {sid}", r)
        if not DAY.fullmatch(r.get("term_end") or ""):
            raise RecordError(f"service end for {sid}: term_end must be YYYY-MM-DD")
    for code, members in data.get("committee_members", {}).items():
        for sid, r in members.items():
            check(f"committee {code} member {sid}", r)
            if r.get("side") not in ("majority", "minority") or not isinstance(r.get("rank"), int) or not STAMP.fullmatch(r.get("verified_utc") or ""):
                raise RecordError(f"committee {code} member {sid}: needs side (majority/minority), rank and verified_utc")
    data.setdefault("service_end", {})
    data.setdefault("committee_members", {})
    return data


def service_end(cfg: Config = DEFAULT, today: str | None = None) -> dict[str, dict]:
    """bioguide -> {"term_end", "verified", "sources": [{url, title}]} for departed senators' official last days."""
    data = load(cfg, today)
    return {sid: {"term_end": r["term_end"], "verified": r["verified"], "sources": [data["sources"][x] for x in r["sources"]]}
            for sid, r in data["service_end"].items()}


def committee_additions(cfg: Config, listed: dict[str, list[dict]], seated: set[str], today: str | None = None) -> dict[str, list[dict]]:
    """Members to add to the community roster's committee lists: an official entry whose senator is seated and not
    already listed on that committee. Each comes in the roster's own shape plus its official provenance."""
    data = load(cfg, today)
    out: dict[str, list[dict]] = {}
    for code, members in data["committee_members"].items():
        have = {m.get("bioguide") for m in listed.get(code, [])}
        for sid, r in members.items():
            if sid in have or sid not in seated:
                continue
            body = json.dumps({code: {sid: r}}, sort_keys=True).encode()
            out.setdefault(code, []).append({
                "bioguide": sid, "name": r["name"], "party": r["side"], "rank": r["rank"], "title": r["title"],
                "official": {"source": SOURCE_NAME, "source_url": data["sources"][r["sources"][-1]]["url"],
                             "source_version": f"checked {r['verified']}", "source_sha256": hashlib.sha256(body).hexdigest(),
                             "retrieved_at": r["verified_utc"], "fixture": False}})
    return out


def retired(cfg: Config, listed: dict[str, list[dict]], seated: set[str], terms_end: dict[str, str], today: str | None = None) -> list[str]:
    """Entries the sources now agree with (or that no longer apply), so they can be removed from the file."""
    data, out = load(cfg, today), []
    for code, members in data["committee_members"].items():
        have = {m.get("bioguide") for m in listed.get(code, [])}
        out += [f"{r['name']} on the {r.get('committee', code)} committee: " + ("the community roster now lists them" if sid in have else "no longer seated")
                for sid, r in members.items() if sid in have or sid not in seated]
    out += [f"{r['name']}'s last day: the legislative files now agree" for sid, r in data["service_end"].items() if terms_end.get(sid) == r["term_end"]]
    return out
