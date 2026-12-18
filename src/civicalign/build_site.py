"""Build the integrated CivicAlign site: Senators, Bills, Committees, Senate as a Whole, About.

    PYTHONPATH=src python -m civicalign.build_site [--out DIR] [--check]

Reuses build_pages.payload() for every Engine B number (nothing is recalculated) and joins
the legislative drop (legislative.load) through verified ids. Writes
    demo/civicalign.html        the page, with the core data embedded
    demo/data/*.json            the drop's files byte for byte, plus derived.json, engine_bills.json and
                                bill_details.json (each bill's sponsor, cosponsors, official summary and latest action)
    demo/photos/*.jpg           official senator photos, byte for byte from data/photos (photos.py)
A failed join stops the build. The senator-to-state comparison stays unavailable while the
bridge is NONE, and survey estimates never receive a display position.
"""
import argparse
import csv
import html.parser
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from . import build_pages as BP
from . import factcheck_gate as FG
from . import health as H
from . import legislative as L
from . import photos as PH
from . import record_votes as RV
from . import senate_records as SR
from .config import DEFAULT, Config
from .ideology import bills as BL
from .ideology import display as DS
from .ideology import ingest as I
from .ideology.store import Table

OUT = BP.OUT
TEMPLATE = Path(__file__).resolve().parent / "templates" / "site.template.html"
PAGE = "civicalign.html"
COPIED = ("votes.json", "positions.json", "bills.json", "committee_votes.json", "nominations.json")
PARTY = {"Democrat": "D", "Republican": "R", "Independent": "I"}
LETTER = {v: k for k, v in PARTY.items()}
ARCHIVES = {"s": "billflow_zip", "hr": "billflow_house_zip", "sjres": "billstatus_sjres_zip", "hjres": "billstatus_hjres_zip",
            "sres": "billstatus_sres_zip", "sconres": "billstatus_sconres_zip", "hconres": "billstatus_hconres_zip"}
# The Census Bureau's four statistical regions (census.gov/geographies/reference-maps, "Census Regions and Divisions").
REGIONS = {"Northeast": "CT ME MA NH RI VT NJ NY PA", "Midwest": "IL IN MI OH WI IA KS MN MO NE ND SD",
           "South": "DE DC FL GA MD NC SC VA WV AL KY MS TN AR LA OK TX", "West": "AZ CO ID MT NV NM UT WY AK CA HI OR WA"}
ARCHIVE_SOURCES = ("bill flow", "bill flow (House bills)", "joint resolutions (Senate)", "joint resolutions (House)",
                   "simple resolutions (Senate)", "concurrent resolutions (Senate)", "concurrent resolutions (House)")
REGION = {st: r for r, sts in REGIONS.items() for st in sts.split()}
PARTY_WORD = {"D": "Democrat", "R": "Republican", "I": "Independent", "ID": "Independent", "L": "Libertarian"}


def _dump(data) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def archives(cfg: Config) -> dict[str, zipfile.ZipFile]:
    """The bill-status archives the snapshot verified. A resolution archive that wasn't fetched is left
    out (its bills show "Not available"); one on disk that differs from the snapshot stops the build."""
    snap = I.snapshot(cfg)
    names = {s.get("file") for s in snap["sources"]}
    out = {}
    for kind, attr in ARCHIVES.items():
        path = getattr(cfg, attr)
        if kind in ("sres", "sconres", "hconres") and path.name not in names:
            continue
        I.source_entry(cfg, snap, path.name)        # refuses a file that is not the verified one
        out[kind] = zipfile.ZipFile(path)
    return out


def policy_areas(cfg: Config, bills: list[dict]) -> dict[str, str | None]:
    """Each bill's official policy area, from the bill-status archives the snapshot verified.
    Measure types with no archive in the snapshot (and bills with no area yet) are None."""
    archives_ = archives(cfg)
    out = {}
    for b in bills:
        z, member = archives_.get(b["type"]), f"BILLSTATUS-{cfg.congress}{b['type']}{b['number']}.xml"
        area = None
        if z is not None and member in z.namelist():
            node = ET.fromstring(z.read(member)).find("bill")
            area = (node.findtext("policyArea/name") or "").strip() or None if node is not None else None
        out[b["id"]] = area
    return out


class _Paragraphs(html.parser.HTMLParser):
    """An official summary's HTML as plain paragraphs: one per <p> or <li>, tags dropped, text kept."""
    BLOCKS = {"p", "li", "h1", "h2", "h3", "h4", "div", "br"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.buf = [], []

    def _flush(self):
        text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        if text:
            self.out.append(text)
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCKS:
            self._flush()

    def handle_endtag(self, tag):
        if tag in self.BLOCKS:
            self._flush()

    def handle_data(self, data):
        self.buf.append(data)

    def close(self):
        super().close()
        self._flush()


def paragraphs(markup: str) -> list[str]:
    p = _Paragraphs()
    p.feed(markup or "")
    p.close()
    return p.out


def bill_record(xml: bytes) -> dict:
    """What the official bill-status record says about one bill: sponsor, latest official summary,
    latest action, introduced date and latest text. Nothing is rewritten or inferred."""
    node = ET.fromstring(xml).find("bill")
    t = lambda e, tag: (e.findtext(tag) or "").strip() if e is not None else ""
    sp = node.find("sponsors/item")
    sponsor = None
    if sp is not None:
        party = t(sp, "party")
        sponsor = {"id": t(sp, "bioguideId"), "name": " ".join(x for x in (t(sp, "firstName"), t(sp, "middleName"), t(sp, "lastName")) if x),
                   "full": t(sp, "fullName"), "party": party, "party_name": PARTY_WORD.get(party), "state": t(sp, "state")}
    # Cosponsors exactly as the record lists them: party and state as printed there, the date each signed on, whether
    # they were an original cosponsor, and the date they withdrew (a withdrawn cosponsor is kept, marked, never counted).
    cosponsors = [{"id": t(c, "bioguideId"), "name": " ".join(x for x in (t(c, "firstName"), t(c, "middleName"), t(c, "lastName")) if x),
                   "party": t(c, "party"), "state": t(c, "state"), "date": t(c, "sponsorshipDate")[:10],
                   "original": t(c, "isOriginalCosponsor").lower() == "true", "withdrawn": t(c, "sponsorshipWithdrawnDate")[:10] or None}
                  for c in node.findall("cosponsors/item")]
    summaries = node.findall("summaries/summary")
    summary = None
    if summaries:
        s = max(summaries, key=lambda x: (t(x, "actionDate"), t(x, "updateDate"), t(x, "versionCode")))
        summary = {"version": t(s, "versionCode"), "action": t(s, "actionDesc"), "date": t(s, "actionDate")[:10],
                   "updated": t(s, "updateDate")[:10],
                   "paragraphs": paragraphs(s.findtext("text") or s.findtext("cdata/text") or ""), "count": len(summaries)}   # some records nest the text in <cdata>
    la = node.find("latestAction")
    texts = [it for it in node.findall("textVersions/item")]
    latest_text = None
    if texts:
        it = max(texts, key=lambda x: t(x, "date"))
        urls = [t(f, "url") for f in it.findall("formats/item") if t(f, "url")]
        url = next((u for ext in (".htm", ".pdf") for u in urls if u.endswith(ext)), urls[0] if urls else None)   # readable formats first
        latest_text = {"name": t(it, "type"), "date": t(it, "date")[:10], "url": url}
    return {"sponsor": sponsor, "cosponsors": cosponsors, "summary": summary, "introduced": t(node, "introducedDate")[:10] or None,
            "latest_action": {"date": t(la, "actionDate")[:10], "text": t(la, "text")} if la is not None and t(la, "text") else None,
            "text": latest_text, "title": t(node, "title"),
            "short_title": next((t(i, "title") for i in node.findall("titles/item") if "Short Title" in t(i, "titleType") and t(i, "title")), None)}


def bill_details(cfg: Config, bills: list[dict]) -> dict[str, dict]:
    """Each bill's official record (bill_record), or None where its archive or file isn't available."""
    zs = archives(cfg)
    out = {}
    for b in bills:
        z, member = zs.get(b["type"]), f"BILLSTATUS-{cfg.congress}{b['type']}{b['number']}.xml"
        if z is None or member not in z.namelist():
            out[b["id"]] = None
            continue
        rec = bill_record(z.read(member))
        rec["source"] = f"https://www.govinfo.gov/bulkdata/BILLSTATUS/{cfg.congress}/{b['type']}/{member}"
        out[b["id"]] = rec
    return out


# CivicAlign's voting-history display policy (set by the owner, December 2026). It changes only how an individual
# score is shown, never any calculation. Recorded career votes (House and Senate):
#   1-99    the score with a red caution     100-299  the score with a yellow caution     300+  the score, normally
# A senator with no published Voteview score shows "Not enough voting data". Not a statistical confidence level.
VERY_LIMITED_VOTES = 100
LIMITED_VOTES = 300


def caution(career: int) -> str | None:
    """The display caution for a score resting on `career` recorded votes."""
    if 0 < career < VERY_LIMITED_VOTES:
        return "very_limited"
    if VERY_LIMITED_VOTES <= career < LIMITED_VOTES:
        return "limited"
    return None


def roster_terms(cfg: Config) -> dict[str, dict]:
    """Each seated senator's Senate service from the verified roster: first Senate start, and the current term."""
    I.source_entry(cfg, I.snapshot(cfg), cfg.roster_json.name)       # refuses a roster that isn't the verified one
    out = {}
    for p in json.loads(cfg.roster_json.read_text()):
        sen = [t for t in p["terms"] if t["type"] == "sen"]
        if p["terms"][-1]["type"] == "sen":
            out[p["id"]["bioguide"]] = {"since": min(t["start"] for t in sen), "term_start": sen[-1]["start"], "term_end": sen[-1]["end"],
                                        "how": sen[-1].get("how")}
    return out


def recorded_votes(cfg: Config) -> dict[str, dict]:
    """Votes behind each senator's Voteview position, from the verified member file: every Congress and chamber the
    score is estimated from (DW-NOMINATE places House and Senate service on one scale), and this Congress alone."""
    I.source_entry(cfg, I.snapshot(cfg), cfg.members_csv.name)
    out: dict[str, dict] = {}
    with cfg.members_csv.open() as fh:
        for r in csv.DictReader(fh):
            n = r.get("nominate_number_of_votes") or ""
            if not r["bioguide_id"] or not n.strip():
                continue
            v = out.setdefault(r["bioguide_id"], {"career": 0, "congress": 0})
            v["career"] += int(float(n))
            if r["congress"] == str(cfg.congress) and r["chamber"] == "Senate":
                v["congress"] += int(float(n))
    for v in out.values():
        v["caution"] = caution(v["career"])
    return out


STATUS_KINDS = ("not_returning", "governor_elect")


def senator_status(cfg: Config, seated: dict[str, dict], today: str) -> dict[str, dict]:
    """Hand-entered upcoming status changes (data/legislative/senator_status.json), officially sourced and dated.
    Shown only for a senator on the current roster in the record's state; nothing is inferred from a term end date."""
    path = L.root(cfg).parent / "senator_status.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    sources = data["sources"]
    for k, s in sources.items():
        if not re.match(r"https://([a-z]+\.)*senate\.gov/", s["url"]):
            raise BP.BuildError(f"senator status source {k} is not an official Senate page: {s['url']}")
    out = {}
    for sid, r in data["senators"].items():
        if r["status"] not in STATUS_KINDS:
            raise BP.BuildError(f"senator status for {sid}: unknown status {r['status']!r}")
        if not r.get("verified") or r["verified"] > today or not r.get("sources") or any(x not in sources for x in r["sources"]):
            raise BP.BuildError(f"senator status for {sid} needs a check date (not in the future) and official sources")
        s = seated.get(sid)
        if s is None or s["state"] != r["state"]:
            continue        # no longer seated (or moved): the record has done its job
        out[sid] = {k: r[k] for k in ("status", "successor", "takes_office", "basis", "verified")} | \
                   {"sources": [sources[x] for x in r["sources"]]}
    return out


def dates(person: dict, current: dict | None, today: str, official: dict | None = None) -> dict:
    """Senate service dates: a seated senator's from the current roster (the drop can predate a special election);
    anyone else's from the drop, noting a term that was scheduled to run past today but the roster no longer lists.
    A departed senator's last day from an official Senate record (senator_corrections.json) replaces the drop's."""
    if current:
        return {"since": current["since"], "term_start": current["term_start"], "term_end": current["term_end"], "left_early": False}
    end = official["term_end"] if official else max((t["end"] for t in person["terms"]), default=None)
    return {"since": min((t["start"] for t in person["terms"]), default=None), "term_start": None, "term_end": end,
            "left_early": bool(end and end > today),
            **({"term_end_source": {"verified": official["verified"], "sources": official["sources"]}} if official else {})}


def committee_members(cfg: Config) -> dict[str, list[dict]]:
    """Current members per committee from the verified membership events (never from the drop)."""
    members: dict[str, list[dict]] = {}
    for e in Table(cfg.ideology_dir, "committee_membership_events").current():
        if e["congress"] == cfg.congress and e["event"] != "observed_left":
            members.setdefault(e["committee_id"], []).append(
                {"id": e["bioguide_id"], "title": e.get("title"), "rank": e.get("rank"), "side": e.get("side")})
    return members


def listed_members(cfg: Config, code: str) -> list[dict]:
    """A committee's members as the verified roster file lists them, for a committee Engine B keeps no membership
    events for. Engine B follows the standing committees only, so a select committee the site shows for its verified
    votes (the Select Committee on Intelligence) would otherwise have an empty member list. Same file, same
    byte-for-byte check against the snapshot; no dates, midpoint or bill counts are derived from it."""
    I.source_entry(cfg, I.snapshot(cfg), cfg.committees_json.name)
    listed = json.loads(cfg.committees_json.read_text()).get(code, [])
    return [{"id": m["bioguide"], "title": m.get("title"), "rank": I._int(m.get("rank")), "side": m.get("party")}
            for m in listed if m.get("bioguide")]


def data_dates(cfg: Config, drop: dict, meta: dict) -> dict:
    """When each source was last checked and what it covers. A source retrieved before the
    current verified snapshot is an older snapshot, and the page says so."""
    snap = I.snapshot(cfg)
    today = snap["run_utc"][:10]
    sources = {s["name"]: s for s in snap["sources"]}
    def row(label, checked, changed, covers, note=None):
        return {"label": label, "checked": checked[:10], "changed": changed[:10] if changed else None, "covers": covers, "note": note,
                "status": "Latest available" if checked[:10] >= today else "Older snapshot"}
    def snapped(label, names, covers, note=None):
        picked = [sources[n] for n in names]
        return row(label, min(p["checked_utc"] for p in picked), max(p["content_changed_utc"] for p in picked), covers, note)
    with cfg.rollcalls_csv.open() as fh:
        last_roll = max(r["date"] for r in csv.DictReader(fh))
    made = drop["manifest"]["generated_at"]
    floor, committee = max(v["date"] for v in drop["votes"]), max(c["date"] for c in drop["committee_votes"])
    senate = json.loads((cfg.explain_raw_dir / "senate" / "PROVENANCE.json").read_text())
    pulled = max(r["checked_utc"] for r in senate["records"].values())
    record = RV.compare(cfg)
    sync = json.loads(RV.status_path(cfg).read_text()) if RV.status_path(cfg).exists() else {}
    record_checked = sync["checked_utc"] if sync.get("state") == "ok" else max((r["retrieved_utc"] for r in RV.read_jsonl(RV.store_path(cfg))), default=today)
    rows = [snapped("Senator positions", ["senator scores"], f"Votes through {last_roll}"),
            snapped("Voteview roll-call list", ["floor roll calls", "senator votes"], f"Votes through {last_roll}"),
            snapped("Who is seated", ["seated senators"], "Current roster"),
            snapped("Committee membership", ["committee rosters", "committee names"], "Current committees"),
            snapped("Senate bills, passage and law, policy areas", ["bill flow", "bill flow (House bills)", "joint resolutions (Senate)", "joint resolutions (House)"], "Official bill-status files"),
            snapped("Bill sponsors, official summaries and status", [n for n in ARCHIVE_SOURCES if n in sources], "Official bill-status files",
                    "Summaries are written by the Congressional Research Service at the Library of Congress."),
            snapped("State survey estimates", ["state ideology"], f"Survey wave {meta['aip_wave']}", "Shown on their own scale only."),
            snapped("State populations", ["state populations"], f"Census {meta['population'].split(',')[0]}"),
            row("Floor votes, senator votes, bills and nominations", made, made, f"Votes through {floor}"),
            snapped("Newer floor votes, provisional", ["floor roll calls"], f"Votes through {last_roll}", "From Voteview, because the files above don't have them yet. Question, result and counts only."),
            row("Committee votes", made, made, f"Votes through {committee}"),
            row("Official vote lists (Congressional Record)", record_checked, record_checked, f"{record['counts']['verified']} of {len(record['votes'])} roll calls match", "The Senate's printed list of how each senator voted, read from GovInfo."),
            row("Official Senate vote records (used for cross-checks)", pulled, pulled, f"{len(senate['records'])} passage votes", senate["note"])]
    return {"snapshot": today, "floor_through": floor, "rows": rows}


def with_record(extra: dict, cfg: Config) -> dict:
    """Each provisional vote with what the Congressional Record says about it."""
    votes = RV.compare(cfg)["votes"]
    for v in extra["votes"]:
        c = votes.get(v["id"], {"status": "pending"})
        v["official_record"] = {"status": c["status"], "url": c.get("url"), "issue": c.get("issue"), "changes": c.get("changes", [])}
    return extra


def record_summary(cfg: Config) -> dict:
    c = RV.compare(cfg)
    return {"counts": c["counts"], "total": len(c["votes"]),
            "conflicts": sorted(k for k, v in c["votes"].items() if v["status"] == "conflict"),
            "pending": sorted(k for k, v in c["votes"].items() if v["status"] == "pending"),
            "changes": sorted(k for k, v in c["votes"].items() if v.get("changes"))}


PARTY_RATE_STAGES = ("reported", "passed", "enacted")


COMMITTEE_PARTIES = ("D", "R", "I")
COMMITTEE_BILL_FIELDS = ["number", "title", "sponsor_id", "sponsor_party", "introduced", "referred", "reported",
                         "discharged", "passed_senate", "enacted", "public_law"]


def committee_sponsorship(cfg: Config, flows: dict[str, dict]) -> tuple[dict, dict]:
    """Legislative sponsorship per Senate standing committee (December 2026, for the owner's review).

    The same Senate bills (S.) and the same committee activity as each committee's "Legislative Activity" counts
    (bill_tallies.committee_tallies), split by the party of the bill's primary sponsor as the official record lists
    it. Sponsorship says who introduced a bill; committee action is what the committee's own record shows:
      referred           the committee's record has a "Referred To" activity (the base for the reported rate)
      reported           of those, the committee's record also has a "Reported" activity
      not_reported       referred, with no "Reported" activity on record (no reason is inferred)
      discharged         referred, and the record has "Discharged From" for this committee
      reported_without_referral  reported with no referral on record (e.g. an original bill); kept out of the rate
    A bill referred to two committees counts for each. Cosponsorships of the referred bills are counted by the
    cosponsor's party as the record lists it; withdrawn cosponsorships are left out and counted apart.
    Every split must add up to the committee's existing counts, or the build stops.
    Returns (summary per committee code, bill list per committee code)."""
    from .ideology import bill_outcomes as BO
    cls, outs = {r["bill_id"]: r for r in BL.current(cfg)}, {r["bill_id"]: r for r in BO.current(cfg)}
    if not cls or set(cls) != set(outs):
        raise BP.BuildError("the saved bill and outcome tables don't cover the same Senate bills")
    if any(cls[b]["bill_fingerprint"] != outs[b]["bill_fingerprint"] for b in cls):
        raise BP.BuildError("bill and outcome tables come from different archive content")
    rec = {}
    with zipfile.ZipFile(cfg.billflow_zip) as z:
        I.source_entry(cfg, I.snapshot(cfg), cfg.billflow_zip.name)     # refuses a file that is not the verified one
        for member in z.namelist():
            if not member.endswith(".xml"):
                continue
            bill = ET.fromstring(z.read(member)).find("bill")
            if bill is None or bill.findtext("type") != "S" or int(bill.findtext("congress") or 0) != cfg.congress:
                continue
            sp = bill.findall("sponsors/item")
            rec["S" + bill.findtext("number")] = (
                (sp[0].findtext("party") or "").strip() if len(sp) == 1 else None,
                [((c.findtext("party") or "").strip(), bool((c.findtext("sponsorshipWithdrawnDate") or "").strip()))
                 for c in bill.findall("cosponsors/item")])
    if set(rec) != set(cls):
        raise BP.BuildError("the bill archive and the saved bill table list different Senate bills")
    for b, (party, cos) in rec.items():
        name = cls[b]["primary_sponsor_name"] or ""
        if party not in COMMITTEE_PARTIES or f"[{party}-" not in name:
            raise BP.BuildError(f"{b}: the sponsor's party ({party!r}) doesn't match the record's sponsor line {name!r}")
        if any(p not in COMMITTEE_PARTIES for p, _ in cos):
            raise BP.BuildError(f"{b}: a cosponsor has an unexpected party")
    zero = lambda: {p: 0 for p in COMMITTEE_PARTIES}
    out, lists = {}, {}
    for code in sorted(flows):
        g = {k: zero() for k in ("referred", "reported", "not_reported", "discharged", "reported_without_referral")}
        cos, rows = {"by_party": zero(), "withdrawn": 0, "bills_with_none": 0}, []
        for b in sorted(cls, key=lambda x: int(x[1:])):
            act = next((c for c in cls[b]["referred_committees"] if c["committee_id"] == code), None)
            if not act or not (act["referred"] or act["reported"]):
                continue
            party, cs = rec[b]
            o = outs[b]
            if act["referred"]:
                g["referred"][party] += 1
                g["reported" if act["reported"] else "not_reported"][party] += 1
                g["discharged"][party] += bool(act["discharged"])
                cur = [p for p, w in cs if not w]
                cos["withdrawn"] += len(cs) - len(cur)
                cos["bills_with_none"] += not cur
                for p in cur:
                    cos["by_party"][p] += 1
            else:
                g["reported_without_referral"][party] += 1
            rows.append([int(b[1:]), cls[b]["title"], cls[b]["sponsor_bioguide_id"], party,
                         cls[b]["introduced_date"], (act["referred_date"] or "")[:10] or None if act["referred"] else None,
                         (act["reported_date"] or "")[:10] or None if act["reported"] else None, int(bool(act["discharged"])),
                         o["passed_senate_date"] if o["passed_senate"] else None, int(bool(o["enacted"])),
                         (o["public_law_number"] or None) if o["enacted"] else None])
        total = lambda k: sum(g[k].values())
        F = flows[code]
        want = (F["referred"]["total"]["v"], F["reported"]["total"]["v"], F["reported_without_referral"]["v"])
        have = (total("referred"), total("reported") + total("reported_without_referral"), total("reported_without_referral"))
        if want != have:
            raise BP.BuildError(f"{code}: the sponsorship split {have} doesn't add up to the committee's counts {want}")
        out[code] = {**g, "cosponsorships": cos}
        rows.sort(key=lambda r: (r[4] or "", r[0]), reverse=True)
        lists[code] = rows
    return out, lists


def senate_bills(cfg: Config) -> tuple[dict, dict, dict]:
    """Every Senate bill (S.) of this Congress, read once from the verified bill-status archive and checked against the
    saved bill and outcome tables (same bills, same archive content, sponsor party matching the record's sponsor line).
    Returns (bill table, outcome table, archive record) keyed by bill id like "S123". The archive record holds the
    sponsor's party and id as the record lists them, the Congress.gov link, and every cosponsorship."""
    from .ideology import bill_outcomes as BO
    cls, outs = {r["bill_id"]: r for r in BL.current(cfg)}, {r["bill_id"]: r for r in BO.current(cfg)}
    if not cls or set(cls) != set(outs):
        raise BP.BuildError("the saved bill and outcome tables don't cover the same Senate bills")
    stale = [b for b in cls if cls[b]["bill_fingerprint"] != outs[b]["bill_fingerprint"]]
    if stale:
        raise BP.BuildError(f"bill and outcome tables come from different archive content: {stale[:5]}")
    rec = {}
    with zipfile.ZipFile(cfg.billflow_zip) as z:
        I.source_entry(cfg, I.snapshot(cfg), cfg.billflow_zip.name)     # refuses a file that is not the verified one
        for member in z.namelist():
            if not member.endswith(".xml"):
                continue
            bill = ET.fromstring(z.read(member)).find("bill")
            if bill is None or bill.findtext("type") != "S" or int(bill.findtext("congress") or 0) != cfg.congress:
                continue
            sp = bill.findall("sponsors/item")
            rec["S" + bill.findtext("number")] = {
                "party": (sp[0].findtext("party") or "").strip() if len(sp) == 1 else None,
                "sponsor": (sp[0].findtext("bioguideId") or "").strip() if len(sp) == 1 else None,
                "url": (bill.findtext("legislationUrl") or "").strip(),
                "cosponsors": [{"id": (c.findtext("bioguideId") or "").strip(), "party": (c.findtext("party") or "").strip(),
                                "original": c.findtext("isOriginalCosponsor") == "True",
                                "withdrawn": bool((c.findtext("sponsorshipWithdrawnDate") or "").strip())}
                               for c in bill.findall("cosponsors/item")]}
    if set(rec) != set(cls):
        raise BP.BuildError("the bill archive and the saved bill table list different Senate bills")
    for b, r in rec.items():
        name = cls[b]["primary_sponsor_name"] or ""
        if not r["party"] or f"[{r['party']}-" not in name:
            raise BP.BuildError(f"{b}: the sponsor's party ({r['party']!r}) doesn't match the record's sponsor line {name!r}")
        if r["sponsor"] != cls[b]["sponsor_bioguide_id"]:
            raise BP.BuildError(f"{b}: the archive's sponsor id doesn't match the saved bill table")
    return cls, outs, rec


SPONSOR_PARTIES = ("D", "R", "I")
SPONSORED_FIELDS = ["number", "title", "introduced", "reported", "passed_senate", "enacted", "public_law", "law_date", "by_request"]


def senator_sponsorship(cfg: Config, senator_ids: set[str]) -> tuple[dict, dict]:
    """Sponsorship per senator (owner-approved, December 2026), on the same Senate bills (S.) and the same rules as
    party_outcomes, so each senator's counts add up exactly to the party totals.

    Primary sponsorship: bills sponsored (the base for every percentage), reported by a Senate standing committee, passed the
    Senate, became law, passed among committee-reported bills, and passed with no committee report on record.
    Cosponsorship, kept apart: current cosponsorships of Senate bills (withdrawn ones excluded and counted separately),
    how many were signed when the bill was introduced, and the party of each bill's sponsor as the record lists it.
    Returns (summary per senator, list of each senator's sponsored bills)."""
    cls, outs, rec = senate_bills(cfg)
    empty = lambda: {"sponsored": 0, "reported": 0, "passed": 0, "enacted": 0, "reported_passed": 0, "passed_unreported": 0,
                     "cosponsored": {"current": 0, "original": 0, "withdrawn": 0, "by_party": {p: 0 for p in SPONSOR_PARTIES}}}
    out = {sid: empty() for sid in senator_ids}
    lists: dict[str, list] = {sid: [] for sid in senator_ids}
    for b in sorted(cls, key=lambda x: int(x[1:])):
        c, o, r = cls[b], outs[b], rec[b]
        if r["sponsor"] not in out:
            raise BP.BuildError(f"{b}: sponsor {r['sponsor']} isn't a senator on the site, so the totals wouldn't add up")
        if r["party"] not in SPONSOR_PARTIES:
            raise BP.BuildError(f"{b}: unexpected sponsor party {r['party']!r}")
        url = f"https://www.congress.gov/bill/{cfg.congress}th-congress/senate-bill/{b[1:]}"   # same form as build_pages
        if r["url"] and r["url"] != url:      # 276 records carry no link; where one is given it must be this one
            raise BP.BuildError(f"{b}: the record's Congress.gov link isn't the expected one: {r['url']!r}")
        g, rep, passed = out[r["sponsor"]], any(x["reported"] for x in c["referred_committees"]), bool(o["passed_senate"])
        g["sponsored"] += 1
        g["reported"] += rep
        g["passed"] += passed
        g["enacted"] += bool(o["enacted"])
        g["reported_passed"] += rep and passed
        g["passed_unreported"] += (not rep) and passed
        lists[r["sponsor"]].append([int(b[1:]), c["title"], c["introduced_date"], int(rep), o["passed_senate_date"] if passed else None,
                                    int(bool(o["enacted"])), (o["public_law_number"] or None) if o["enacted"] else None,
                                    (o["became_public_law_date"] or o["enacted_date"]) if o["enacted"] else None, int(bool(c["sponsor_by_request"]))])
        current = [cs["id"] for cs in r["cosponsors"] if not cs["withdrawn"]]
        if len(current) != len(set(current)):     # a bill counts once per senator (S1383 lists one senator twice, both withdrawn)
            raise BP.BuildError(f"{b}: a senator is listed twice as a current cosponsor")
        for cs in r["cosponsors"]:
            if cs["id"] not in out:
                raise BP.BuildError(f"{b}: cosponsor {cs['id']} isn't a senator on the site, so the totals wouldn't add up")
            k = out[cs["id"]]["cosponsored"]
            if cs["withdrawn"]:
                k["withdrawn"] += 1
                continue
            k["current"] += 1
            k["original"] += cs["original"]
            k["by_party"][r["party"]] += 1
    for sid in lists:
        lists[sid].sort(key=lambda x: (x[2] or "", x[0]), reverse=True)
    return out, lists


def party_outcomes(cfg: Config, caucus: dict[str, str]) -> dict:
    """Legislative success by party (owner's definitions, December 2026).

    Every Senate bill (S.) of this Congress in the verified bill-status archive, counted once under its sponsor's
    party as the official record lists it. For each party: bills introduced (the base for every rate), reported by a
    Senate committee, passed the Senate, and became law, plus the separate "passed among committee-reported bills"
    measure and the bills that passed with no committee report (reporting isn't required to pass). Reported comes
    from the saved bill table (bills.py: a Senate committee activity starting "Reported"); passed and enacted from
    the saved outcome table (bill_outcomes.py), the same rules the Legislative Outcomes card uses. `caucus` maps a
    senator's id to the party they caucus with ("D" or "R"), for the secondary view that groups independents."""
    cls, outs, rec = senate_bills(cfg)
    party = {b: r["party"] for b, r in rec.items()}

    def tally(group_of) -> dict:
        out: dict[str, dict] = {}
        for b in sorted(cls, key=lambda x: int(x[1:])):
            c, o = cls[b], outs[b]
            g = out.setdefault(group_of(b), {"introduced": 0, "reported": 0, "passed": 0, "enacted": 0, "reported_passed": 0,
                                             "passed_unreported": 0, "sponsors": set(), "ids": {"passed": [], "enacted": []}})
            rep = any(x["reported"] for x in c["referred_committees"])
            g["introduced"] += 1
            g["reported"] += rep
            g["passed"] += o["passed_senate"]
            g["enacted"] += o["enacted"]
            g["reported_passed"] += rep and o["passed_senate"]
            g["passed_unreported"] += (not rep) and o["passed_senate"]
            g["sponsors"].add(c["sponsor_bioguide_id"])
            if o["passed_senate"]:
                g["ids"]["passed"].append(b)
            if o["enacted"]:
                g["ids"]["enacted"].append(b)
        for g in out.values():
            g["sponsors"] = len(g["sponsors"])
        return out

    sponsor = {b: cls[b]["sponsor_bioguide_id"] for b in cls}
    by_party = tally(lambda b: party[b])
    by_caucus = tally(lambda b: caucus.get(sponsor[b], party[b]) if party[b] == "I" else party[b])
    intro = sorted(c["introduced_date"] for c in cls.values() if c["introduced_date"])
    return {"congress": cfg.congress, "total": len(cls), "first_introduced": intro[0], "last_introduced": intro[-1],
            "retrieved_at": max(r["retrieved_at"] for r in cls.values()),
            "parties": by_party, "caucus": by_caucus,
            "independents_by_caucus": {g: sum(1 for b in cls if party[b] == "I" and caucus.get(sponsor[b]) == g) for g in ("D", "R")}}


def bill_status(bill: dict, votes: dict[str, dict], outcomes: dict[str, dict]) -> dict:
    """What the data can say: the last Senate floor vote, plus passage and enactment for Senate bills."""
    last = max((votes[v] for v in bill["votes"]), key=lambda v: (v["date"], v["session"], v["number"]), default=None)
    status = {"last_vote": last["id"] if last else None, "last_date": last["date"] if last else None, "last_result": last["result"] if last else None}
    o = outcomes.get(bill["id"].upper()) if bill["type"] == "s" else None
    if o:
        status.update(passed_senate=o["passed_senate"], passed_date=o["passed_senate_date"], enacted=o["enacted"],
                      public_law=o["public_law_number"], law_pending=o["public_law_number_pending"])
    return status


def assemble(cfg: Config = DEFAULT) -> tuple[dict, dict, dict]:
    """(core, derived, engine_bills)."""
    from .ideology import bill_outcomes as BO
    d = BP.payload(cfg)
    drop = L.load(cfg)
    scores = {b: v["score"] for b, v in BL.current_sponsor_scores(cfg).items()}
    bad = L.problems(drop, set(scores))
    if bad:
        raise BP.BuildError("the legislative data does not join: " + "; ".join(bad[:5]))

    extra = with_record(L.supplement(drop, cfg), cfg)
    all_votes = drop["votes"] + extra["votes"]

    # ---- senators: identity and terms from the drop, positions from Engine B ----
    seated = {s["id"]: (st, s) for st in d["p4"]["states"] for s in st["senators"]}
    members = committee_members(cfg)
    names = {c["code"]: c["name"] for c in d["p6"]["committees"]}
    # a committee with verified votes but no Engine B membership (e.g. Intelligence): its members come from the roster file
    votes_only = {}
    for cv in drop["committee_votes"]:
        code = cv["committee"]["code"]
        if code not in names and code not in votes_only:
            votes_only[code] = {"official": cv["committee"]["name"],
                                "name": cv["committee"]["name"].removeprefix("Senate ").replace("Select Committee on ", "")}
            members[code] = listed_members(cfg, code)
    names.update({code: v["name"] for code, v in votes_only.items()})
    on = {}
    for code, ms in members.items():
        for m in ms:
            on.setdefault(m["id"], []).append({"code": code, "name": names.get(code, code), "title": m["title"]})
    senators = []
    tally: dict[str, dict] = {s["id"]: {"Yea": 0, "Nay": 0, "Present": 0, "Not Voting": 0} for s in drop["senators"]}
    for m in [*drop["positions"].values(), *extra["positions"].values()]:
        for sid, pos in m.items():
            tally.setdefault(sid, {"Yea": 0, "Nay": 0, "Present": 0, "Not Voting": 0})[pos] += 1
    # a senator seated after the drop was made isn't in its senator list, though they may already have newer
    # (provisional) votes; they still belong on the site
    in_drop = {s["id"] for s in drop["senators"]}
    people = drop["senators"] + [{"id": i, "name": e["name"], "last_name": e["short"], "party": LETTER.get(e["party"], e["party"]), "caucus": None, "state": st["code"], "terms": []}
                                 for i, (st, e) in seated.items() if i not in in_drop]
    service, counted = roster_terms(cfg), recorded_votes(cfg)
    today = I.snapshot(cfg)["run_utc"][:10]
    try:
        official_end = SR.service_end(cfg, today)
    except SR.RecordError as e:
        raise BP.BuildError(f"senator corrections: {e}") from e
    for s in people:
        tally.setdefault(s["id"], {"Yea": 0, "Nay": 0, "Present": 0, "Not Voting": 0})
        st, e = seated.get(s["id"], (None, None))
        v = scores.get(s["id"])
        pos = e["senator_score"] if e else ({"m": "p4.senator_score", "s": "AVAILABLE", "v": v, "d": BP.fmt(v, 3),
                                             "p0": DS.position_text(v, 0), "p1": DS.position_text(v, 1)} if v is not None else None)
        if pos is not None and pos.get("s") != "AVAILABLE":
            pos = None          # a senator Voteview hasn't scored yet (e.g. sworn in days ago) has no position, never an empty one
        senators.append({
            "id": s["id"], "name": e["name"] if e else s["name"], "last": s["last_name"], "party": e["party"] if e else PARTY.get(s["party"], s["party"]),
            "party_name": LETTER.get(e["party"], e["party"]) if e else s["party"], "caucus": s["caucus"], "state": s["state"], "state_name": BP.STATE_NAMES.get(s["state"], s["state"]),
            "region": REGION.get(s["state"]), "seated": bool(e), **dates(s, service.get(s["id"]) if e else None, today, official_end.get(s["id"])),
            "votes": counted.get(s["id"]) if pos else None,
            "side": DS.side_label(v), "position": pos, "committees": sorted(on.get(s["id"], []), key=lambda c: c["name"]), "tally": tally[s["id"]],
            "public": {k: e[k] for k in ("state_public_estimate", "state_on_senator_scale", "distance")} if e else None})
    status = senator_status(cfg, {s["id"]: s for s in senators if s["seated"]}, today)
    provisional = {}
    for m in extra["positions"].values():
        for sid in m:
            provisional[sid] = provisional.get(sid, 0) + 1
    for s in senators:
        s["status"] = status.get(s["id"])
        s["tally_provisional"] = provisional.get(s["id"], 0)
    senators.sort(key=lambda x: (x["last"], x["name"]))

    # ---- committees: Engine B's cards with their verified members ----
    party = {s["id"]: s for s in senators}
    committees = []
    for c in d["p6"]["committees"]:
        # only seated senators: after a senator leaves, the committee file can list them until the committees are updated
        roster = sorted((m for m in members.get(c["code"], []) if m["id"] in party and party[m["id"]]["seated"]), key=lambda m: (party[m["id"]]["party"], party[m["id"]]["last"]))
        flow = c["bills"]
        committees.append({
            **{k: c[k] for k in ("code", "name", "official_name", "name_source", "name_retrieved", "left_out", "sentence",
                                 "committee_median", "committee_senate_drift", "committee_public_drift", "listed", "scored")},
            "members": roster, "referred": flow["referred"]["total"]["v"], "reported": flow["reported"]["total"]["v"], "reported_without_referral": flow["reported_without_referral"]["v"]})
    csum, clists = committee_sponsorship(cfg, {c["code"]: c["bills"] for c in d["p6"]["committees"]})
    for c in committees:
        if c["code"] in csum:
            c["sponsorship"] = csum[c["code"]]
    for code, v in votes_only.items():
        roster = sorted((m for m in members[code] if m["id"] in party and party[m["id"]]["seated"]), key=lambda m: (party[m["id"]]["party"], party[m["id"]]["last"]))
        committees.append({"code": code, "name": v["name"], "official_name": v["official"], "members": roster, "votes_only": True,
                           **({"members_source": I.COMMITTEES,
                              "members_checked": I.source_entry(cfg, I.snapshot(cfg), cfg.committees_json.name)["checked_utc"][:10]} if roster else {})})

    p5, O = d["p5"], d["p5"]["outcomes"]
    trim = lambda n: {k: n[k] for k in ("v", "d", "m", "p0", "p1", "pts", "s", "r") if k in n}
    core = {
        "meta": {**{k: d["meta"][k] for k in ("input_key", "congress", "measurement_date", "committee_observed", "score_column", "aip_wave",
                                              "population", "bridge", "method_status", "identity_source")},
                 "voting_history": {"very_limited_below": VERY_LIMITED_VOTES, "limited_below": LIMITED_VOTES},
                 "input_versions": O["meta"]["input_versions"], "latest_archive_retrieved": O["meta"]["latest_archive_retrieved"],
                 "legislative": {"generated_at": drop["manifest"]["generated_at"], "imported_at": drop["manifest"]["imported_at"],
                                 "counts": drop["meta"]["counts"], "notes": drop["meta"]["notes"], "files": drop["manifest"]["files"]}},
        "senators": senators, "committees": committees, "anchors": [{"name": a["name"], "short": a["short"], "basis": a["basis"], "score": trim(a["score"])} for a in d["p4"]["anchors"]],
        "senate": {"plain": trim(p5["plain"]), "weighted": trim(p5["weighted"]), "diff": trim(p5["diff"]), "median": trim(p5["median"]), "active": trim(p5["active"]),
                   "wording": p5["wording"], "national": {"s": p5["national"]["s"], "r": p5["national"]["r"]}, "gap": {"s": p5["gap"]["s"], "r": p5["gap"]["r"]},
                   "passed": {k: trim(O["passed_senate"][k]) for k in ("total", "LIBERAL_SPONSOR", "CONSERVATIVE_SPONSOR", "ZERO_SCORE_SPONSOR", "UNKNOWN")},
                   "enacted": {k: trim(O["enacted"][k]) for k in ("total", "LIBERAL_SPONSOR", "CONSERVATIVE_SPONSOR", "ZERO_SCORE_SPONSOR", "UNKNOWN", "public_law_number_recorded", "public_law_number_pending")}},
        "rules": d["display_rules"] + [{"id": L.EVIDENCE_RULE, "label": "Issue Positions: which votes are shown", "rule": L.EVIDENCE_TEXT, "limits": []},
                                       {"id": L.PARTY_RULE, "label": "Votes where party majorities were opposed", "rule": L.PARTY_TEXT, "limits": []}],
        "dates": data_dates(cfg, drop, d["meta"]), "reconcile": L.reconcile(drop, cfg),
        "record": record_summary(cfg), "health": H.report(cfg),
        "photos": {"sources": PH.read_manifest(cfg).get("sources", []), "unavailable": sorted(PH.read_manifest(cfg)["unavailable"]),
                   **({"retry": sorted(PH.read_manifest(cfg)["retry"])} if PH.read_manifest(cfg)["retry"] else {})},
    }
    summary, sponsored = senator_sponsorship(cfg, {s["id"] for s in senators})
    for s in senators:
        s["sponsorship"] = summary[s["id"]]
    pics = PH.read_manifest(cfg)["photos"]
    for s in senators:
        s["photo"] = f"photos/{s['id']}.jpg" if s["id"] in pics else None

    # ---- derived: only what the verified inputs determine ----
    votes = {v["id"]: v for v in all_votes}
    newer = {}
    for v in extra["votes"]:
        if v["bill"]:
            newer.setdefault(v["bill"], []).append(v["id"])
    outcomes = {o["bill_id"]: o for o in BO.current(cfg)}
    derived = {"evidence": {v["id"]: L.vote_evidence(v) for v in all_votes},
               "parties": {v["id"]: L.party_majorities(v["by_party"]) for v in all_votes},
               "supplement": [v["id"] for v in extra["votes"]],
               "policy_area": policy_areas(cfg, drop["bills"]),
               "status": {b["id"]: bill_status({**b, "votes": b["votes"] + newer.get(b["id"], [])}, votes, outcomes) for b in drop["bills"]}}
    engine_bills = {"outcomes": {"passed": {k: O["passed_senate"][k]["ids"] for k in ("LIBERAL_SPONSOR", "CONSERVATIVE_SPONSOR", "ZERO_SCORE_SPONSOR", "UNKNOWN")},
                                 "enacted": {k: O["enacted"][k]["ids"] for k in ("LIBERAL_SPONSOR", "CONSERVATIVE_SPONSOR", "ZERO_SCORE_SPONSOR", "UNKNOWN")}, "bills": O["bills"]},
                    "party_outcomes": party_outcomes(cfg, {s["id"]: PARTY[s["caucus"]] for s in senators if s.get("caucus") in PARTY}),
                    "committee_bills": d["p6"]["bills"], "sponsors": {k: {"p0": v["score"].get("p0"), "d": v["score"].get("d")} for k, v in d["p6"]["sponsors"].items()}}
    engine_bills["sponsored"] = {"retrieved_at": max(r["retrieved_at"] for r in BL.current(cfg)), "fields": SPONSORED_FIELDS,
                                 "link": f"https://www.congress.gov/bill/{cfg.congress}th-congress/senate-bill/", "bills": sponsored}
    engine_bills["committee_sponsored"] = {"retrieved_at": max(r["retrieved_at"] for r in BL.current(cfg)), "fields": COMMITTEE_BILL_FIELDS,
                                           "link": f"https://www.congress.gov/bill/{cfg.congress}th-congress/senate-bill/", "bills": clists}
    return core, derived, engine_bills


def build(cfg: Config = DEFAULT) -> dict[str, bytes]:
    """Published path -> exact bytes."""
    core, derived, engine_bills = assemble(cfg)
    template = TEMPLATE.read_text()
    if template.count("<!--DATA-->") != 1:
        raise BP.BuildError("site template must contain <!--DATA--> exactly once")
    sponsored = engine_bills.pop("sponsored")
    committee_sponsored = engine_bills.pop("committee_sponsored")
    pages = {"data/derived.json": _dump(derived).encode(), "data/engine_bills.json": _dump(engine_bills).encode(),
             "data/sponsored.json": _dump(sponsored).encode(),
             "data/committee_sponsored.json": _dump(committee_sponsored).encode(),
             "data/bill_details.json": _dump(bill_details(cfg, L.load(cfg)["bills"])).encode(), "data/supplement.json": _dump(with_record(L.supplement(L.load(cfg), cfg), cfg)).encode()}
    bad = PH.verify(cfg)
    if bad:
        raise BP.BuildError("senator photos don't match their records: " + "; ".join(bad[:5]))
    for pid in PH.read_manifest(cfg)["photos"]:
        pages[f"photos/{pid}.jpg"] = (PH.home(cfg) / f"{pid}.jpg").read_bytes()
    d = L.latest_dir(cfg)
    for name in COPIED:
        pages[f"data/{name}"] = (d / name).read_bytes()
    # New AI-written claims wait for the fact checker or a person (factcheck_gate.py). With nothing held, the
    # published bills file stays the verified copy byte for byte.
    bills, held = FG.apply(json.loads(pages["data/bills.json"]), FG.cleared())
    if held:
        pages["data/bills.json"] = _dump(bills).encode()
    core["meta"]["factcheck"] = {"held": len(held)}
    embedded = f'<script id="data" type="application/json">{_dump(core).replace("</", "<" + chr(92) + "/")}</script>'
    pages[PAGE] = template.replace("<!--DATA-->", embedded).encode()
    return pages


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--check", action="store_true", help="compare with the files in --out instead of writing")
    a = ap.parse_args()
    try:
        pages = build(DEFAULT)
    except (BP.BuildError, L.LegislativeError, I.SnapshotMismatch) as err:
        print(f"SITE BUILD REFUSED: {err}", file=sys.stderr)
        return 1
    if a.check:
        stale = [n for n, b in pages.items() if not (a.out / n).exists() or (a.out / n).read_bytes() != b]
        print("site is current" if not stale else f"stale: {stale}")
        return 1 if stale else 0
    for n, b in pages.items():
        (a.out / n).parent.mkdir(parents=True, exist_ok=True)
        (a.out / n).write_bytes(b)
    print(f"wrote {len(pages)} files under {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
