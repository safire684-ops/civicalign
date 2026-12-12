"""The deterministic checks: published claims compared with official sources by fixed rules, no AI.

Each check reads the published site and the official sources itself. None of them uses CivicAlign's code, its
stored copies of the sources or its own verification results, so a mistake there can't hide a mistake here.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import statistics
from collections import Counter, defaultdict
from datetime import date

from . import official as O
from .fetch import Fetcher, SourceError
from .model import (CheckResult, INCONSISTENT, INCORRECT, MINOR, MODERATE, OUTDATED, SERIOUS, UNVERIFIABLE)
from .site import Site
from .text import loose, normal

METHODOLOGY = "https://github.com/safire684-ops/civicalign/blob/main/METHODOLOGY.md"
# The owner's display policy for voting history (METHODOLOGY.md, "Voting history"): career votes across House and
# Senate below 100 carry a red caution, 100-299 a yellow one. Written here independently of the site's code.
VERY_LIMITED_BELOW, LIMITED_BELOW = 100, 300
PARTY = {"Democrat": "D", "Republican": "R", "Independent": "I"}
STALE_SITE_DAYS = 3        # the site rebuilds daily; older than this means updates stopped
STALE_FILES_DAYS = 14      # the legislative files (bills, bill facts, vote meanings, nominations)


def tier(career: int) -> str | None:
    if 0 < career < VERY_LIMITED_BELOW:
        return "very_limited"
    if VERY_LIMITED_BELOW <= career < LIMITED_BELOW:
        return "limited"
    return None


def _congress(site: Site) -> int:
    return int(site.core["meta"]["congress"])


def _label(s: dict) -> str:
    return f"{s.get('name', s.get('id'))} ({s.get('party', '?')}-{s.get('state', '?')})"


# --- Senators -------------------------------------------------------------------------------------------------

def roster(site: Site, fetch: Fetcher) -> CheckResult:
    r = CheckResult("roster", "Current senators: who is seated, party, state and term end", "deterministic")
    off, sen = O.senators(fetch), site.senators
    seated = {i for i, s in sen.items() if s.get("seated")}
    copied = (site.core["meta"].get("identity_source") or {}).get("retrieved_at", "")[:10]
    for i, o in sorted(off.items()):
        who = f"{o['name']} ({PARTY.get(o['party'], o['party'][:1])}-{o['state']})"
        if i in seated:
            r.ok()
            continue
        newer = bool(copied) and o["start"] >= copied
        r.flag(status=OUTDATED if newer else INCORRECT, severity=MODERATE if newer else SERIOUS,
               claim=f"The site's list of current senators does not include {who}.", where=site.link("senators"),
               sources=[O.ROSTER], evidence=f"The official roster lists {who} as a senator, term {o['start']} to {o['end']}.",
               reason="A sitting senator is missing from the current roster." + (f" Their term began {o['start']}, after the site's roster copy of {copied}." if newer else ""),
               site_value="not seated" if i in sen else "absent", source_value="seated")
    for i in sorted(seated - off.keys()):
        r.flag(status=INCORRECT, severity=SERIOUS, claim=f"The site lists {_label(sen[i])} as a current senator.",
               where=site.link(f"senators/{i}"), sources=[O.ROSTER],
               evidence=f"The official roster's current senators do not include Bioguide ID {i}.",
               reason="Someone who is not a sitting senator is shown as one.", site_value="seated", source_value="not seated")
    for i in sorted(seated & off.keys()):
        s, o = sen[i], off[i]
        for field, mine, theirs, sev in (("party", s.get("party"), PARTY.get(o["party"], o["party"][:1]), SERIOUS),
                                         ("state", s.get("state"), o["state"], SERIOUS),
                                         ("current term end", s.get("term_end"), o["end"], MODERATE)):
            if mine == theirs:
                r.ok()
            else:
                r.flag(status=INCORRECT, severity=sev, claim=f"{_label(s)}: {field} is {mine}.", where=site.link(f"senators/{i}"),
                       sources=[O.ROSTER], evidence=f"The official roster gives {field} {theirs}.",
                       reason=f"The {field} on the site differs from the official roster.", site_value=str(mine), source_value=str(theirs))
    return r


def scores(site: Site, fetch: Fetcher) -> CheckResult:
    r = CheckResult("scores", "Voting positions, vote counts and voting-history cautions", "deterministic")
    url, c = f"{O.VOTEVIEW}/members/HSall_members.csv", _congress(site)
    rows = defaultdict(list)
    for m in O.members(fetch):
        if m.get("bioguide_id"):
            rows[m["bioguide_id"]].append(m)
    policy = (site.core["meta"].get("voting_history") or {})
    if policy != {"very_limited_below": VERY_LIMITED_BELOW, "limited_below": LIMITED_BELOW}:
        r.flag(status=INCONSISTENT, severity=SERIOUS, claim=f"The site's voting-history thresholds are {policy}.", where=site.link("about/read"),
               sources=[METHODOLOGY], evidence=f"The owner's policy: red below {VERY_LIMITED_BELOW} career votes, yellow below {LIMITED_BELOW}.",
               reason="The thresholds the site applies differ from the published policy.")
    else:
        r.ok()
    for i, s in sorted(site.senators.items()):
        mine, where = s.get("position"), site.link(f"senators/{i}")
        this = [m for m in rows.get(i, []) if m["congress"] == str(c)]
        dims = sorted({float(m["nominate_dim1"]) for m in this if m.get("nominate_dim1")})
        theirs = dims[-1] if dims else None
        if len(dims) > 1:
            r.notes.append(f"Voteview gives {i} more than one score this Congress: {dims}; the largest is compared.")
        if theirs is None and mine:
            r.flag(status=INCORRECT, severity=SERIOUS, claim=f"{_label(s)} has a voting position of {mine.get('p1')}.", where=where, sources=[url],
                   evidence=f"Voteview has no published score for {i} in the {c}th Congress.", reason="A score is shown that the source doesn't publish.")
        elif theirs is not None and not mine:
            r.flag(status=OUTDATED, severity=MODERATE, claim=f"{_label(s)}: \"Not enough voting data\".", where=where, sources=[url],
                   evidence=f"Voteview now publishes nominate_dim1 = {theirs} for {i}.", reason="A published score isn't shown yet.",
                   site_value="no score", source_value=str(theirs))
        elif theirs is not None:
            shown = (theirs + 1) * 50
            if abs(mine["v"] - theirs) <= 0.0005 and abs(float(mine["p1"]) - shown) <= 0.051:
                r.ok()
            else:
                r.flag(status=INCORRECT, severity=SERIOUS, claim=f"{_label(s)} has a voting position of {mine['p1']} (score {mine['v']}).",
                       where=where, sources=[url], evidence=f"Voteview nominate_dim1 = {theirs}, which is {shown:.1f} on the 0-100 line.",
                       reason="The position differs from Voteview's score.", site_value=str(mine["v"]), source_value=str(theirs))
        else:
            r.ok()
        votes = s.get("votes")
        if not rows.get(i) or not votes:
            continue
        career = sum(int(float(m.get("nominate_number_of_votes") or 0)) for m in rows[i])
        # The profile says "N of them in the Senate this Congress", so this Congress's Senate rows are compared.
        now = sum(int(float(m.get("nominate_number_of_votes") or 0)) for m in this if m["chamber"] == "Senate")
        for field, have, want in (("career votes", votes.get("career"), career), ("Senate votes this Congress", votes.get("congress"), now)):
            if have == want:
                r.ok()
            else:
                later = isinstance(have, int) and want > have
                r.flag(status=OUTDATED if later else INCORRECT, severity=MODERATE if later else SERIOUS,
                       claim=f"{_label(s)}'s score rests on {have} {field}.", where=where, sources=[url],
                       evidence=f"Voteview's nominate_number_of_votes adds up to {want} {field}.",
                       reason="Voteview has counted more votes since the site was built." if later else "The vote count differs from Voteview.",
                       site_value=str(have), source_value=str(want))
        expect = tier(career)
        if votes.get("caution") == expect:
            r.ok()
        else:
            r.flag(status=INCORRECT, severity=SERIOUS, claim=f"{_label(s)} carries caution {votes.get('caution')!r}.", where=where,
                   sources=[url, METHODOLOGY], evidence=f"{career} career votes call for {expect!r} under the published policy.",
                   reason="The voting-history caution doesn't match the vote count.", site_value=str(votes.get("caution")), source_value=str(expect))
    return r


def senate_figures(site: Site, fetch: Fetcher) -> CheckResult:
    """The Senate median and the population-weighted average, recomputed from Voteview, the official roster and
    the Census file, by the rule METHODOLOGY.md documents: a state's population is split among the senators it has
    seated, and an unscored seated senator's share is left out with them."""
    r = CheckResult("senate", "Senate median and population-weighted average", "deterministic")
    c, off = _congress(site), O.senators(fetch)
    dims = {}
    for m in O.members(fetch):
        if m.get("bioguide_id") in off and m["congress"] == str(c) and m.get("nominate_dim1"):
            dims[m["bioguide_id"]] = max(dims.get(m["bioguide_id"], -9), float(m["nominate_dim1"]))
    pops = O.state_populations(fetch)
    seats = Counter(o["state"] for o in off.values())
    sources = [O.ROSTER, f"{O.VOTEVIEW}/members/HSall_members.csv", O.CENSUS, METHODOLOGY]
    median = statistics.median(dims.values())
    w = {i: pops[o["state"]] / seats[o["state"]] for i, o in off.items() if i in dims}
    weighted = sum(w[i] * dims[i] for i in w) / sum(w.values())
    senate = site.core["senate"]
    for name, mine, theirs, route in (("Senate median", senate["median"], median, "senate"),
                                      ("population-weighted average", senate["weighted"], weighted, "senate")):
        if abs(mine["v"] - theirs) <= 0.0005:
            r.ok()
        else:
            r.flag(status=INCORRECT, severity=SERIOUS, claim=f"The {name} is {mine['p1']} (score {mine['v']}).", where=site.link(route),
                   sources=sources, evidence=f"Recomputed from the sources: {theirs:.4f} ({(theirs + 1) * 50:.1f} on the 0-100 line), "
                   f"from {len(dims)} scored of {len(off)} seated senators.", reason=f"The {name} differs from an independent recomputation.",
                   site_value=str(mine["v"]), source_value=f"{theirs:.6f}")
    r.notes.append(f"{len(off) - len(dims)} seated senators have no Voteview score; their share is left out, as METHODOLOGY.md says.")
    return r


# --- Floor votes ----------------------------------------------------------------------------------------------

_PASS = re.compile(r"\b(Agreed to|Passed|Confirmed|Adopted|Sustained|Ratified|Overridden)\b", re.I)
_FAIL = re.compile(r"\b(Not Agreed|Rejected|Failed|Not Sustained|Defeated|Not Confirmed|Not Invoked)\b", re.I)


def _disclosed(site: Site, vote_id: str) -> list[dict]:
    rec = site.core.get("reconcile") or {}
    return list((rec.get("positions") or {}).get(vote_id, []))


def floor_votes(site: Site, fetch: Fetcher) -> CheckResult:
    r = CheckResult("votes", "Floor roll calls: dates, counts and results", "deterministic")
    c = _congress(site)
    url = f"{O.VOTEVIEW}/rollcalls/S{c}_rollcalls.csv"
    rc = {f"{c}-{x['session']}-{x['clerk_rollnumber']}": x for x in O.rollcalls(fetch, c)}
    tallies = (site.core.get("reconcile") or {}).get("tallies") or {}
    positions = site.positions
    mine_ids = set()
    for v in site.votes:
        mine_ids.add(v["id"])
        where, x = site.link(f"vote/{v['id']}"), rc.get(v["id"])
        if x is None:
            r.flag(status=UNVERIFIABLE, severity=MINOR, claim=f"Roll call {v['id']}: {v.get('question')}.", where=where, sources=[url],
                   evidence="Voteview has no Senate roll call with this session and clerk number.", reason="No source record to compare with.")
            continue
        have, want = (v["counts"]["yea"], v["counts"]["nay"]), (int(x["yea_count"]), int(x["nay_count"]))
        if have == want:
            r.ok()
        else:
            told = _disclosed(site, v["id"])
            note = " ".join(d.get("explanation", "") for d in told)
            links = [url] + [d["source"]["url"] for d in told if d.get("source", {}).get("url")]
            r.flag(status=INCONSISTENT if told else INCORRECT, severity=MINOR if told else SERIOUS,
                   claim=f"Roll call {v['id']} was {have[0]} to {have[1]}.", where=where, sources=links,
                   evidence=f"Voteview records {want[0]} to {want[1]}." + (f" The site explains the difference: {note}" if note else ""),
                   reason="Disclosed difference between sources." if told else "The count differs from Voteview with no explanation on the site.",
                   site_value=f"{have[0]}-{have[1]}", source_value=f"{want[0]}-{want[1]}")
            if told and v["id"] not in tallies:
                r.notes.append(f"{v['id']}: the site explains individual votes but doesn't list the tally difference.")
        if v.get("date") == x["date"]:
            r.ok()
        else:   # Voteview and the site disagree: the Senate's own roll-call record settles it
            senate_url = O.senate_vote_url(v["id"])
            try:
                senate = O.senate_vote_date(fetch, v["id"])
            except (SourceError, ValueError, ET.ParseError) as e:
                senate = None
                r.notes.append(f"{v['id']}: the Senate's record couldn't be read to settle the date ({e}).")
            if senate == v.get("date"):
                r.ok()
                r.notes.append(f"{v['id']}: Voteview dates it {x['date']}; the Senate's own record gives {senate}, as the site does.")
            else:
                r.flag(status=INCORRECT, severity=MODERATE, claim=f"Roll call {v['id']} took place on {v.get('date')}.", where=where,
                       sources=[url, senate_url],
                       evidence=f"Voteview dates it {x['date']}." + (f" The Senate's own record gives {senate}." if senate else " The Senate's own record couldn't be read."),
                       reason="The date differs from the official record." if senate else "The date differs from Voteview, and the Senate's record couldn't confirm it.",
                       site_value=v.get("date"), source_value=senate or x["date"])
        # Internal agreement: the count by party and the individual votes must add up to the totals the site prints.
        party = Counter()
        for counts in (v.get("by_party") or {}).values():
            party.update(counts)
        cast = Counter((positions.get(v["id"]) or {}).values())
        for label, tally in (("count by party", party), ("individual votes", cast)):
            if not tally:
                continue
            if (tally["Yea"], tally["Nay"]) == have:
                r.ok()
            else:
                r.flag(status=INCONSISTENT, severity=MODERATE, claim=f"Roll call {v['id']} was {have[0]} to {have[1]}.", where=where, sources=[url],
                       evidence=f"The site's own {label} add up to {tally['Yea']} to {tally['Nay']}.", reason=f"The totals and the {label} disagree on the site.")
        verdict = _PASS.search(v.get("result") or "") and not _FAIL.search(v.get("result") or "")
        failed = bool(_FAIL.search(v.get("result") or ""))
        need = v.get("required_majority")
        if (verdict or failed) and need in ("1/2", "2/3") and not v.get("tie_breaker"):
            yea, nay = have
            passes = yea > nay if need == "1/2" else yea * 3 >= (yea + nay) * 2
            if passes == bool(verdict):
                r.ok()
            else:
                r.flag(status=INCONSISTENT, severity=SERIOUS, claim=f"Roll call {v['id']}: \"{v['result']}\" with {yea} to {nay}.", where=where,
                       sources=[url], evidence=f"A {need} majority {'is' if passes else 'is not'} met by {yea} to {nay}; Voteview's result: {x.get('vote_result')}.",
                       reason="The result shown doesn't follow from the counts shown.")
    missing = [x for k, x in rc.items() if k not in mine_ids]
    if missing:
        latest = max(x["date"] for x in missing)
        r.flag(status=OUTDATED, severity=MODERATE, claim=f"The site's floor votes stop at {max((v.get('date') or '') for v in site.votes)}.",
               where=site.link("senators"), sources=[url], evidence=f"Voteview lists {len(missing)} more Senate roll calls, the latest on {latest}.",
               reason="Newer votes aren't on the site yet.")
    else:
        r.ok()
    return r


def individual_votes(site: Site, fetch: Fetcher) -> CheckResult:
    r = CheckResult("positions", "How each senator voted on each roll call", "deterministic")
    c = _congress(site)
    vurl, rurl, murl = f"{O.VOTEVIEW}/votes/S{c}_votes.csv", f"{O.VOTEVIEW}/rollcalls/S{c}_rollcalls.csv", f"{O.VOTEVIEW}/members/HSall_members.csv"
    ids = {x["rollnumber"]: f"{c}-{x['session']}-{x['clerk_rollnumber']}" for x in O.rollcalls(fetch, c)}
    who = {m["icpsr"]: m["bioguide_id"] for m in O.members(fetch) if m["congress"] == str(c) and m["chamber"] == "Senate" and m.get("bioguide_id")}
    theirs = defaultdict(dict)
    for x in O.votes_cast(fetch, c):
        code = int(float(x["cast_code"]))
        if code in O.CAST and x["rollnumber"] in ids and x["icpsr"] in who:
            theirs[ids[x["rollnumber"]]][who[x["icpsr"]]] = O.CAST[code]
    sen, mine = site.senators, site.positions
    for vid in sorted(set(mine) & set(theirs)):
        told = {d["id"]: d for d in _disclosed(site, vid)}
        for bg in sorted(set(mine[vid]) | set(theirs[vid])):
            a, b = mine[vid].get(bg), theirs[vid].get(bg)
            if a == b:
                r.ok()
                continue
            name = _label(sen.get(bg, {"id": bg}))
            d = told.get(bg)
            r.flag(status=INCONSISTENT if d else INCORRECT, severity=MINOR if d else SERIOUS,
                   claim=f"{name} voted {a or 'nothing recorded'} on roll call {vid}.", where=site.link(f"vote/{vid}"),
                   sources=[vurl] + ([d["source"]["url"]] if d and d.get("source", {}).get("url") else []),
                   evidence=f"Voteview records {b or 'no vote'}." + (f" The site explains: {d.get('explanation')}" if d else ""),
                   reason="Disclosed difference between sources." if d else "This senator's vote differs from Voteview with no explanation on the site.",
                   site_value=a, source_value=b)
    only = sorted(set(mine) - set(theirs))
    if only:
        r.notes.append(f"{len(only)} roll calls on the site have no individual votes on Voteview yet: {only[:5]}.")
    return r


# --- Committees -----------------------------------------------------------------------------------------------

def committees(site: Site, fetch: Fetcher) -> CheckResult:
    r = CheckResult("committees", "Committee memberships and titles", "deterministic")
    cm, off = O.committee_members(fetch), O.senators(fetch)
    sen = site.senators
    listed = defaultdict(set)
    for c in site.core["committees"]:
        where = site.link(f"committees/{c['code']}")
        if c.get("votes_only"):
            r.notes.append(f"{c['code']} ({c['name']}): the site shows only its votes, not its members, so there is no membership to check.")
            continue
        if c["code"] not in cm:
            r.flag(status=UNVERIFIABLE, severity=MINOR, claim=f"Committee {c['code']} ({c['name']}).", where=where, sources=[O.COMMITTEE_MEMBERS],
                   evidence="The official membership list has no committee with this code.", reason="No source record to compare with.")
            continue
        theirs = {m["bioguide"]: m for m in cm[c["code"]] if m.get("bioguide")}
        mine = {m["id"]: m for m in c["members"]}
        for i in mine:
            listed[i].add(c["code"])
        departed = sorted(set(theirs) - set(off))
        if departed:
            r.notes.append(f"{c['code']}: the official list still names {len(departed)} former senators ({', '.join(departed)}); the site leaves them out.")
        for i in sorted(set(mine) | (set(theirs) & set(off))):
            name = _label(sen.get(i, {"id": i, "name": (theirs.get(i) or {}).get("name", i)}))
            if i not in theirs:
                r.flag(status=INCORRECT, severity=SERIOUS, claim=f"{name} serves on {c['name']}.", where=where, sources=[O.COMMITTEE_MEMBERS],
                       evidence=f"The official membership of {c['code']} does not include {i}.", reason="A member the source doesn't list.")
            elif i not in mine:
                r.flag(status=INCORRECT, severity=MODERATE, claim=f"{c['name']}'s member list leaves out {name}.", where=where, sources=[O.COMMITTEE_MEMBERS],
                       evidence=f"The official membership of {c['code']} includes {i}.", reason="A current member is missing from the site.")
            else:
                a, b = mine[i].get("title") or None, theirs[i].get("title") or None
                if a == b:
                    r.ok()
                else:
                    r.flag(status=INCORRECT, severity=MODERATE, claim=f"{name} on {c['name']}: title {a or 'none'}.", where=where,
                           sources=[O.COMMITTEE_MEMBERS], evidence=f"The official list gives the title {b or 'none'}.",
                           reason="The committee title differs.", site_value=a, source_value=b)
    for i, s in sorted(sen.items()):
        own = {x["code"] for x in s.get("committees") or []} & {c["code"] for c in site.core["committees"]}
        if own == listed.get(i, set()):
            r.ok()
        else:
            r.flag(status=INCONSISTENT, severity=MODERATE, claim=f"{_label(s)}'s profile lists committees {sorted(own)}.", where=site.link(f"senators/{i}"),
                   sources=[O.COMMITTEE_MEMBERS], evidence=f"The site's committee pages list them on {sorted(listed.get(i, set()))}.",
                   reason="The profile and the committee pages disagree.")
    return r


# --- Bills ----------------------------------------------------------------------------------------------------

_OPENING = re.compile(r"^(an? (bill|act|joint resolution|concurrent resolution|resolution))\s+", re.I)


def _title(t: str) -> str:
    """A title for comparison: the printed opening ("A bill", "A joint resolution") dropped, letters and digits only."""
    return loose(_OPENING.sub("", normal(t)))


def bill_status(site: Site, fetch: Fetcher) -> CheckResult:
    r = CheckResult("bills", "Bill titles, sponsors, introduction dates and latest actions", "deterministic")
    c, details = _congress(site), site.files.get("bill_details") or {}
    for b in site.files.get("bills") or []:
        where, url = site.link(f"bills/{b['id']}"), O.billstatus_url(c, b["type"], b["number"])
        try:
            off = O.billstatus(fetch, c, b["type"], b["number"])
        except (SourceError, Exception) as e:  # a malformed official file is reported, not guessed around
            r.flag(status=UNVERIFIABLE, severity=MINOR, claim=f"{b['label']}: {b.get('title', '')[:120]}", where=where, sources=[url],
                   evidence=f"The official bill-status file couldn't be read: {e}", reason="No source record to compare with.")
            continue
        titles = {_title(t) for t in off["titles"]}
        if _title(b.get("title") or "") in titles:
            r.ok()
        else:
            r.flag(status=INCORRECT, severity=MODERATE, claim=f"{b['label']} is titled \"{b.get('title')}\".", where=where, sources=[url],
                   evidence=f"The official titles are: {' | '.join(off['titles'][:4])}.", reason="The title matches none of the official titles.")
        d = details.get(b["id"]) or {}
        sponsor = (d.get("sponsor") or {}).get("id")
        for field, have, want, sev in (("sponsor", sponsor, off["sponsor"], SERIOUS), ("introduction date", d.get("introduced"), off["introduced"], MODERATE)):
            if not d:
                break
            if have == want:
                r.ok()
            else:
                r.flag(status=INCORRECT, severity=sev, claim=f"{b['label']}: {field} {have}.", where=where, sources=[url],
                       evidence=f"The official bill-status file gives {want}.", reason=f"The {field} differs.", site_value=str(have), source_value=str(want))
        have = ((d.get("latest_action") or {}).get("date")) if d else None
        if have and off["latest_date"]:
            if have == off["latest_date"]:
                r.ok()
            else:
                later = off["latest_date"] > have
                r.flag(status=OUTDATED if later else INCORRECT, severity=MODERATE, claim=f"{b['label']}'s latest action is dated {have}.", where=where,
                       sources=[url], evidence=f"The official latest action is {off['latest_date']}: {off['latest_text']}",
                       reason="There is a newer official action." if later else "The latest action differs.", site_value=have, source_value=off["latest_date"])
    return r


def bill_fact_quotes(site: Site, fetch: Fetcher) -> CheckResult:
    """Each AI-drafted bill fact cites exact words. This checks the words are in the official text it names. It
    doesn't decide whether the claim is right: that is the AI stage's job, or a person's."""
    r = CheckResult("quotes", "The quotes behind AI-drafted bill facts appear in the official text", "deterministic")
    c, texts, loose_matches, before = _congress(site), {}, 0, 0

    def opened(url):
        if url not in texts:
            try:
                texts[url] = O.official_text(fetch, url)
            except SourceError as e:
                texts[url] = e
        return texts[url]

    for b in site.files.get("bills") or []:
        k = b.get("key_facts")
        for e in b.get("explanations") or []:
            if e.get("status") in ("verified", "approved"):
                r.ok()
            else:
                r.flag(status=INCONSISTENT, severity=SERIOUS, claim=f"{b['label']}: an explanation part with status {e.get('status')!r} is published.",
                       where=site.link(f"bills/{b['id']}"), sources=[b.get("url") or METHODOLOGY],
                       evidence="Only verified or approved explanation text may be shown.", reason="Held AI text is on the site.")
        if not k:
            continue
        version = k.get("text_version") or b.get("text_version")
        for f in k.get("facts", []):
            where = site.link(f"bills/{b['id']}")
            url = O.text_url(f.get("source") or "", c, b["type"], b["number"], version)
            if not url:
                r.flag(status=UNVERIFIABLE, severity=MINOR, claim=f.get("claim", ""), where=where, sources=[b.get("url") or METHODOLOGY],
                       evidence=f"The fact cites \"{f.get('source')}\", a source form this checker can't look up yet.", reason="The cited source couldn't be opened.")
                continue
            text = opened(url)
            if isinstance(text, SourceError):
                r.flag(status=UNVERIFIABLE, severity=MINOR, claim=f.get("claim", ""), where=where, sources=[url],
                       evidence=str(text), reason="The cited source couldn't be opened.")
                continue
            at, how = text.find(f.get("quote") or "")
            if at is not None:
                r.ok()
                loose_matches += how == "loose"
                continue
            older = O.edition_before(url, c) if f.get("side") == "fails" else None
            if older and not isinstance(opened(older[0]), SourceError) and opened(older[0]).find(f.get("quote") or "")[0] is not None:
                r.ok()          # describes the law without the bill, which is the Code before this Congress changed it
                before += 1
                continue
            near = text.anchor(f.get("quote") or "")
            diff = text.differences(f.get("quote") or "", near) if near is not None else []
            closest = (f" Differences from the closest official passage: {'; '.join(diff)}." if diff else "") + \
                      (f" That passage reads: \"{text.plain[near:near + 300]}...\"" if near is not None else " None of its wording was found there.")
            small = 0 < len(diff) <= 2 and not any(ch.isdigit() for d in diff for ch in d) and \
                sum(len(re.findall(r'"([^"]*)"', d)[0].split()) for d in diff if re.findall(r'"([^"]*)"', d)) <= 2
            r.flag(status=UNVERIFIABLE, severity=MINOR if small else MODERATE, claim=f.get("claim", ""), where=where, sources=[url] + ([older[0]] if older else []),
                   evidence=f"The fact quotes \"{(f.get('quote') or '')[:400]}\", but those words aren't in {f.get('source')} "
                            f"(text version {version}{f', nor in its {older[1]} edition' if older else ''}).{closest}",
                   reason="The quote behind this AI-drafted fact isn't word for word in the official text it cites, so the quote "
                          "doesn't prove the claim. The claim may still be right; it needs the AI review or a person.")
    if before:
        r.notes.append(f"{before} facts about the law without the bill match the U.S. Code edition from before this Congress "
                       "(today's Code already includes the bill's changes).")
    if loose_matches:
        r.notes.append(f"{loose_matches} quotes match only when spacing, quotation marks, dash style or capitals are ignored.")
    return r


# --- Freshness ------------------------------------------------------------------------------------------------

def freshness(site: Site, fetch: Fetcher, today: date | None = None) -> CheckResult:
    r = CheckResult("freshness", "How current the site's data is", "deterministic")
    today = today or date.today()
    checked = (site.core.get("health") or {}).get("checked")
    if checked and (today - date.fromisoformat(checked)).days <= STALE_SITE_DAYS:
        r.ok()
    else:
        r.flag(status=OUTDATED, severity=SERIOUS, claim=f"The site's data was last checked on {checked}.", where=site.link("about/dates"),
               sources=[site.base], evidence=f"Today is {today}; the site is rebuilt daily.", reason=f"No update in more than {STALE_SITE_DAYS} days.")
    made = ((site.core["meta"].get("legislative") or {}).get("generated_at") or "")[:10]
    if made:
        age = (today - date.fromisoformat(made)).days
        if age <= STALE_FILES_DAYS:
            r.ok()
        else:
            r.flag(status=OUTDATED, severity=MODERATE, claim=f"Bills, bill facts, vote meanings and nominations come from files made {made}.",
                   where=site.link("about/dates"), sources=[site.base + "civicalign.html#/about/dates"],
                   evidence=f"They are {age} days old (limit {STALE_FILES_DAYS}). Newer floor votes are shown as provisional, without plain-language meanings.",
                   reason="The legislative files haven't been refreshed.", site_value=made)
    return r


DETERMINISTIC = (roster, scores, senate_figures, floor_votes, individual_votes, committees, bill_status, bill_fact_quotes, freshness)
