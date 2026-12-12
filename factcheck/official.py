"""The official and primary sources, read directly. Every address here is public and needs no key."""
from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET

from .fetch import Fetcher
from .text import Text, plain

ROSTER = "https://unitedstates.github.io/congress-legislators/legislators-current.json"
COMMITTEE_MEMBERS = "https://unitedstates.github.io/congress-legislators/committee-membership-current.json"
VOTEVIEW = "https://voteview.com/static/data/out"
CENSUS = "https://www2.census.gov/programs-surveys/popest/datasets/2020-2024/state/totals/NST-EST2024-ALLDATA.csv"
GOVINFO = "https://www.govinfo.gov"

STATES = {"Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
          "Connecticut": "CT", "Delaware": "DE", "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID",
          "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA",
          "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN",
          "Mississippi": "MS", "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
          "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY", "North Carolina": "NC",
          "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR", "Pennsylvania": "PA",
          "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX",
          "Utah": "UT", "Vermont": "VT", "Virginia": "VA", "Washington": "WA", "West Virginia": "WV",
          "Wisconsin": "WI", "Wyoming": "WY"}

# Voteview's cast codes (voteview.com/articles/data_help_votes).
CAST = {1: "Yea", 2: "Yea", 3: "Yea", 4: "Nay", 5: "Nay", 6: "Nay", 7: "Present", 8: "Present", 9: "Not Voting"}


def rows(fetch: Fetcher, url: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(fetch.text(url))))


def senators(fetch: Fetcher) -> dict[str, dict]:
    """Current senators by Bioguide ID: name, party, state and current term, from the congress-legislators roster."""
    out = {}
    for p in json.loads(fetch.text(ROSTER)):
        t = p["terms"][-1]
        if t["type"] == "sen":
            out[p["id"]["bioguide"]] = {"name": p["name"].get("official_full") or f"{p['name']['first']} {p['name']['last']}",
                                        "party": t["party"], "state": t["state"], "start": t["start"], "end": t["end"]}
    return out


def members(fetch: Fetcher) -> list[dict]:
    return rows(fetch, f"{VOTEVIEW}/members/HSall_members.csv")


def rollcalls(fetch: Fetcher, congress: int) -> list[dict]:
    return rows(fetch, f"{VOTEVIEW}/rollcalls/S{congress}_rollcalls.csv")


def votes_cast(fetch: Fetcher, congress: int) -> list[dict]:
    return rows(fetch, f"{VOTEVIEW}/votes/S{congress}_votes.csv")


def committee_members(fetch: Fetcher) -> dict[str, list[dict]]:
    return json.loads(fetch.text(COMMITTEE_MEMBERS))


def state_populations(fetch: Fetcher, year: int = 2024) -> dict[str, int]:
    out = {}
    for r in rows(fetch, CENSUS):
        if r["SUMLEV"] == "040" and r["NAME"] in STATES:
            out[STATES[r["NAME"]]] = int(r[f"POPESTIMATE{year}"])
    return out


def billstatus_url(congress: int, kind: str, number: str) -> str:
    return f"{GOVINFO}/bulkdata/BILLSTATUS/{congress}/{kind}/BILLSTATUS-{congress}{kind}{number}.xml"


def billstatus(fetch: Fetcher, congress: int, kind: str, number: str) -> dict:
    root = ET.fromstring(fetch.get(billstatus_url(congress, kind, number)))
    bill = root.find("bill")
    sponsor = bill.find("sponsors/item")
    actions = [(a.findtext("actionDate") or "", a.findtext("text") or "") for a in bill.findall("actions/item")]
    latest = bill.find("latestAction")
    titles = {(bill.findtext("title") or "").strip()} | {(t.findtext("title") or "").strip() for t in bill.findall("titles/item")}
    return {"title": (bill.findtext("title") or "").strip(), "titles": sorted(t for t in titles if t),
            "introduced": bill.findtext("introducedDate"),
            "sponsor": sponsor.findtext("bioguideId") if sponsor is not None else None,
            "latest_date": latest.findtext("actionDate") if latest is not None else max((d for d, _ in actions), default=None),
            "latest_text": (latest.findtext("text") or "").strip() if latest is not None else None}


def text_url(source: str, congress: int, kind: str, number: str, version: str) -> str | None:
    """The official page a bill fact quotes: the bill's own text version, a U.S. Code section or a Federal
    Register page or a public law, through GovInfo's public link service. None for a source form this checker doesn't know."""
    if source == "bill":
        return f"{GOVINFO}/content/pkg/BILLS-{congress}{kind}{number}{version}/html/BILLS-{congress}{kind}{number}{version}.htm"
    m = re.fullmatch(r"(\d+) U\.S\.C\. ([\w-]+)", source.strip())
    if m:
        return f"{GOVINFO}/link/uscode/{m.group(1)}/{m.group(2)}?link-type=html"
    m = re.fullmatch(r"Public Law (\d+)-(\d+)(?:, section [\w-]+)?", source.strip())
    if m:
        return f"{GOVINFO}/link/plaw/{m.group(1)}/public/{m.group(2)}?link-type=html"
    m = re.fullmatch(r"(\d+) FR (\d+)", source.strip())
    if m:
        return f"{GOVINFO}/link/fr/{m.group(1)}/{m.group(2)}?link-type=html"
    return None


SENATE_VOTES = "https://www.senate.gov/legislative/LIS/roll_call_votes"


def senate_vote_url(vote_id: str) -> str:
    """The Senate's own roll-call record, for example 119-1-74 -> .../vote1191/vote_119_1_00074.xml."""
    congress, session, number = vote_id.split("-")
    return f"{SENATE_VOTES}/vote{congress}{session}/vote_{congress}_{session}_{int(number):05d}.xml"


def senate_vote_date(fetch: Fetcher, vote_id: str) -> str:
    """The date (YYYY-MM-DD) the Senate's own record gives a roll call, e.g. from "February 20, 2025,  11:51 PM"."""
    from datetime import datetime
    raw = ET.fromstring(fetch.get(senate_vote_url(vote_id))).findtext("vote_date") or ""
    day = re.match(r"\s*([A-Za-z]+ \d{1,2}, \d{4})", raw)
    if not day:
        raise ValueError(f"no date in the Senate's record for {vote_id}: {raw!r}")
    return datetime.strptime(day.group(1), "%B %d, %Y").date().isoformat()


def edition_before(url: str | None, congress: int) -> tuple[str, int] | None:
    """For a U.S. Code link: the yearly edition in force when this Congress began, before any of its laws changed
    the Code. A fact about the law *without* a bill describes that edition: once the bill is law, today's Code
    already includes its changes. None for anything that isn't a U.S. Code link."""
    if not url or "/link/uscode/" not in url:
        return None
    year = 1789 + 2 * (congress - 1) - 1          # the 119th Congress began in 2025, so the 2024 edition
    return url.replace("?link-type=html", f"?year={year}&link-type=html"), year


def official_text(fetch: Fetcher, url: str) -> Text:
    return Text(fetch.text(url), is_plain=False)
