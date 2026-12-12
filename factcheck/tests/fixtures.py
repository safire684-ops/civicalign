"""A small published site and small official sources, entirely offline, for the checker's tests."""
import copy
import json

from factcheck import official as O
from factcheck.fetch import LocalFetcher
from factcheck.site import LIVE

C = 119
SENATORS = [  # id, name, party, state, dim1, career, senate votes this congress
    ("A000001", "Ann Able", "D", "AA", -0.4, 5000, 600),
    ("B000002", "Bob Baker", "R", "AA", 0.5, 250, 250),
    ("C000003", "Cy Cole", "R", "BB", 0.3, 80, 80),
    ("D000004", "Di Dunn", "D", "BB", -0.2, 900, 600),
]
STATE_NAMES = {"AA": "Alabama", "BB": "Alaska"}   # names the Census file uses; postal codes come from official.STATES
POSTAL = {"AA": "AL", "BB": "AK"}


def tier(n):
    return "very_limited" if n < 100 else "limited" if n < 300 else None


def site_core():
    senators = []
    for i, name, party, st, d, career, now in SENATORS:
        senators.append({"id": i, "name": name, "party": party, "state": POSTAL[st], "seated": True, "term_end": "2029-01-03",
                         "position": {"v": d, "p1": f"{(d + 1) * 50:.1f}", "s": "AVAILABLE"},
                         "votes": {"career": career, "congress": now, "caution": tier(career)},
                         "committees": [{"code": "SSAF"}] if i in ("A000001", "B000002") else []})
    dims = sorted(s[4] for s in SENATORS)
    pops = {"AL": 1000, "AK": 3000}
    w = {s[0]: pops[POSTAL[s[3]]] / 2 for s in SENATORS}
    weighted = sum(w[s[0]] * s[4] for s in SENATORS) / sum(w.values())
    median = (dims[1] + dims[2]) / 2
    return {"meta": {"congress": C, "voting_history": {"very_limited_below": 100, "limited_below": 300},
                     "identity_source": {"retrieved_at": "2026-12-11T00:00:00Z"}, "legislative": {"generated_at": "2026-12-05T00:00:00+00:00"}},
            "health": {"checked": "2026-12-12"}, "senators": senators,
            "senate": {"median": {"v": median, "p1": f"{(median + 1) * 50:.1f}"}, "weighted": {"v": weighted, "p1": f"{(weighted + 1) * 50:.1f}"}},
            "committees": [{"code": "SSAF", "name": "Agriculture", "members": [{"id": "A000001", "title": "Chairman"}, {"id": "B000002", "title": None}]},
                           {"code": "SLIN", "name": "Intelligence", "members": [], "votes_only": True}],
            "reconcile": {"positions": {}, "tallies": {}}}


BILL_TEXT = "<html><pre>SECTION 1. SHORT TITLE.\n\nThis Act may be cited as the ``Example Act''.\n\nSEC. 2. FUNDING.--The Secretary shall\nprovide $5,000,000 for fiscal year 2026 [[Page 2]] to each State.</pre></html>"


def site_files():
    votes = [{"id": f"{C}-1-1", "date": "2025-01-09", "question": "On Passage", "result": "Bill Passed", "required_majority": "1/2",
              "counts": {"yea": 3, "nay": 1}, "by_party": {"D": {"Yea": 2}, "R": {"Yea": 1, "Nay": 1}}},
             {"id": f"{C}-1-2", "date": "2025-01-10", "question": "On the Amendment", "result": "Amendment Rejected", "required_majority": "1/2",
              "counts": {"yea": 1, "nay": 3}, "by_party": {"D": {"Nay": 2}, "R": {"Yea": 1, "Nay": 1}}}]
    positions = {f"{C}-1-1": {"A000001": "Yea", "D000004": "Yea", "B000002": "Yea", "C000003": "Nay"},
                 f"{C}-1-2": {"A000001": "Nay", "D000004": "Nay", "B000002": "Yea", "C000003": "Nay"}}
    bills = [{"id": "s5", "label": "S. 5", "type": "s", "number": "5", "title": "A bill to fund the States.", "text_version": "es",
              "url": "https://www.congress.gov/bill/119th-congress/senate-bill/5", "explanations": [],
              "key_facts": {"text_version": "es", "facts": [
                  {"id": 1, "claim": "S. 5 provides $5 million for 2026 to each state.", "quote": "The Secretary shall provide $5,000,000 for fiscal year 2026 to each State.", "source": "bill", "must_say": True},
                  {"id": 2, "claim": "It is the Example Act.", "quote": "may be cited as the \"Example Act\"", "source": "bill", "must_say": False},
                  {"id": 3, "claim": "It provides $9 million.", "quote": "The Secretary shall provide $9,000,000 for fiscal year 2026", "source": "bill", "must_say": True}]}}]
    details = {"s5": {"sponsor": {"id": "A000001"}, "introduced": "2025-01-03", "latest_action": {"date": "2025-02-01", "text": "Passed Senate."}}}
    return {"votes": votes, "positions": positions, "bills": bills, "nominations": [], "supplement": {"votes": [], "positions": {}}, "bill_details": details}


def roster():
    party = {"D": "Democrat", "R": "Republican"}
    out = []
    for i, name, p, st, *_ in SENATORS:
        out.append({"id": {"bioguide": i}, "name": {"official_full": name, "first": name.split()[0], "last": name.split()[1]},
                    "terms": [{"type": "sen", "party": party[p], "state": POSTAL[st], "start": "2025-01-03", "end": "2029-01-03"}]})
    return out


def members_csv():
    rows = ["congress,chamber,icpsr,bioguide_id,nominate_dim1,nominate_number_of_votes"]
    for n, (i, _, _, _, d, career, now) in enumerate(SENATORS, 1):
        rows.append(f"{C},Senate,{n},{i},{d},{now}")
        if career > now:
            rows.append(f"118,House,{n},{i},{d},{career - now}")
    return "\n".join(rows) + "\n"


def rollcalls_csv():
    return ("congress,chamber,rollnumber,date,session,clerk_rollnumber,yea_count,nay_count,vote_result\n"
            f"{C},Senate,1,2025-01-09,1,1,3,1,Bill Passed\n{C},Senate,2,2025-01-10,1,2,1,3,Amendment Rejected\n")


def votes_csv():
    code = {"Yea": 1, "Nay": 6}
    rows = ["congress,chamber,rollnumber,icpsr,cast_code"]
    for roll, vid in ((1, f"{C}-1-1"), (2, f"{C}-1-2")):
        for n, s in enumerate(SENATORS, 1):
            rows.append(f"{C},Senate,{roll},{n},{code[site_files()['positions'][vid][s[0]]]}")
    return "\n".join(rows) + "\n"


def census_csv():
    return "SUMLEV,NAME,POPESTIMATE2024\n010,United States,4000\n040,Alabama,1000\n040,Alaska,3000\n"


BILLSTATUS = """<billStatus><bill><title>To fund the States.</title><titles><item><title>Example Act</title></item></titles>
<introducedDate>2025-01-03</introducedDate><sponsors><item><bioguideId>A000001</bioguideId></item></sponsors>
<latestAction><actionDate>2025-02-01</actionDate><text>Passed Senate.</text></latestAction></bill></billStatus>"""


def pages(core=None, files=None, **override):
    core = core or site_core()
    files = files or site_files()
    html = f'<html><script id="data" type="application/json">{json.dumps(core)}</script></html>'
    p = {LIVE + "civicalign.html": html, **{f"{LIVE}data/{k}.json": json.dumps(v) for k, v in files.items()},
         O.ROSTER: json.dumps(roster()), O.COMMITTEE_MEMBERS: json.dumps({"SSAF": [{"bioguide": "A000001", "title": "Chairman"}, {"bioguide": "B000002"}]}),
         f"{O.VOTEVIEW}/members/HSall_members.csv": members_csv(), f"{O.VOTEVIEW}/rollcalls/S{C}_rollcalls.csv": rollcalls_csv(),
         f"{O.VOTEVIEW}/votes/S{C}_votes.csv": votes_csv(), O.CENSUS: census_csv(),
         O.billstatus_url(C, "s", "5"): BILLSTATUS, O.text_url("bill", C, "s", "5", "es"): BILL_TEXT}
    p.update(override)
    return {k: v for k, v in p.items() if v is not None}


def fetcher(**kw):
    return LocalFetcher(pages(**kw))


def changed():
    """A deep copy of the site's core and files to edit in a test."""
    return copy.deepcopy(site_core()), copy.deepcopy(site_files())
