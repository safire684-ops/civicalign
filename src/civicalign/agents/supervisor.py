"""The supervisor: an independent recount of every published number before publishing.

WHY THIS EXISTS
---------------
The Engine B code reads the raw files with one set of code and most tests check
that the pages agree with it. If that code misreads a file, both agree and both
are wrong. This module reads the same raw files with its own, deliberately
separate code, recomputes each published figure from scratch, and compares. Any
disagreement fails the update, so nothing is published.

Engine B (Pillars 4-6), from the raw snapshot files and the stored records:
  * every senator's nominate_dim1 re-read from Voteview, for every stored row and
    every seated senator in the result; every state public estimate and its
    standard error re-read from the American Ideology Project file
  * Pillar 5: the Senate mean, the population-weighted Senate mean and their
    difference, and in details the Senate median, the population-weighted
    median and their difference, recomputed with separate arithmetic from the
    roster, Voteview and the Census file
  * Pillar 6: every standing committee's median and its drift from the Senate
    median, recomputed from the committee membership file
  * the three Pillar 4 anchors against the Voteview file, and on the page
  * the committee names against the official congress-legislators list
  * the Pillar 5 legislative-outcome counts (passed the Senate, enacted, by
    sponsor class, public-law number recorded or pending), recounted bill by
    bill from each bill's own XML actions and the Voteview file, and the
    scorecard built from the current, verified versions of both bill tables
  * Pillar 6 bills handled by each committee (referred, reported, reported
    without a referral, each by sponsor class), recounted bill by bill from each
    bill's own committee activities in the XML and the Voteview file; every
    listed bill's sponsor, committee action dates and current sponsor score
  * the page's presentation: every 0-100 display position equals (Voteview
    score + 1) x 50 with half-up rounding, no survey estimate carries one, every
    side label and every Senate and committee sentence follows its published
    wording rule, and every party label matches the verified Senate roster
  * gating: no senator-to-state distance while the bridge is NONE; no
    Senate-to-public gap and no committee-to-public drift while the national
    estimate is unresolved -- in the record and on the page
  * every displayed number has a methodology registry entry and equals the
    record's value with that entry's rounding; every entry is on the page and
    has a methodology section
  * every stored record valid and hash-chained, the result index intact and
    current, nothing committed rewritten (append-only against the last commit),
    and the published pages equal to the builder's output

The integrated site (site_checks), from the raw files and the legislative drop itself:
  * every drop file against its manifest, and the published copies byte for byte
  * every senator, vote, bill and nomination id resolves across the files
  * every roll call's totals and party counts recounted from the senators' positions
  * every direct, procedural and nomination label (issue_votes_v1), every party-majority
    count, and every official policy area re-read from the bill's own XML
  * the comparison with Voteview's raw roll calls and every data date, recounted, so a
    disagreement or an older snapshot can't go undisclosed
  * every senator's position and party, every committee's members, chair, ranking
    member, midpoint and Senate-bill counts, and every passage and law status
    against the raw files
  * no senator-to-state comparison while the bridge is NONE and no display position
    on any survey estimate; bill facts carry their label, source and quote; the page
    carries none of the banned wording; the published site is the builder's output

Pillar 1 (Engine A), unchanged: every vote binding and every context record and
packet re-derived from Pillar 1's own cached first-party files (pillar1_checks).

Run:  PYTHONPATH=src python -m civicalign.agents.supervisor
Exit 0 means every figure was independently confirmed.
"""
import csv
import json
import re
import sys
from dataclasses import dataclass
from fractions import Fraction
from math import fsum
from pathlib import Path

from ..config import DEFAULT, Config

TOL = 1e-6
DEMO = Path(__file__).resolve().parents[3] / "demo"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""

    def line(self) -> str:
        return f"  {'ok  ' if self.ok else 'FAIL'}  {self.name:46s} {self.detail}"


# ---- independent readers shared with Pillar 1 --------------------------------------

def _roster(cfg: Config) -> dict[str, dict]:
    people = json.loads(cfg.roster_json.read_text())
    out = {}
    for p in people:
        term = p["terms"][-1]
        if term["type"] == "sen":
            out[p["id"]["bioguide"]] = {"state": term["state"], "party": term.get("party", ""), "caucus": term.get("caucus")}
    return out


def _scores(cfg: Config, roster: dict) -> dict[str, float]:
    out = {}
    with cfg.members_csv.open() as fh:
        for row in csv.DictReader(fh):
            if row["chamber"] != "Senate" or row["congress"] != str(cfg.congress):
                continue
            b = row["bioguide_id"]
            if b not in roster:
                continue
            try:
                cast = int(row.get("nominate_number_of_votes") or 0)
            except ValueError:
                cast = 0
            if cast < cfg.min_roll_calls or row.get(cfg.score_column, "") in ("", None):
                continue
            out[b] = float(row[cfg.score_column])
    return out


# ==== Engine B (Pillars 4-6): an independent recount of every published number ====================
#
# The readers below parse the raw snapshot files with their own code: they do not
# call ideology/ingest.py or ideology/pillars.py. Their results are compared with
# the stored input tables, the latest saved result record, the stored anchors and
# committee names, and the numbers embedded in the published page.

def _eb_members(cfg: Config) -> list[dict]:
    with cfg.members_csv.open() as fh:
        return list(csv.DictReader(fh))


def _eb_seated(cfg: Config) -> dict[str, str]:
    """bioguide -> state for every senator the roster lists as seated."""
    out = {}
    for p in json.loads(cfg.roster_json.read_text()):
        t = p["terms"][-1]
        if t["type"] == "sen":
            out[p["id"]["bioguide"]] = t["state"]
    return out


def _eb_populations(cfg: Config) -> dict[str, int]:
    from ..sources.population import USPS    # a name -> code table, not a calculation
    col = f"POPESTIMATE{cfg.pillar5_population_year}"
    out = {}
    with cfg.population_csv.open(encoding="latin-1") as fh:
        for row in csv.DictReader(fh):
            if row.get("SUMLEV") == "040" and row["NAME"] in USPS:
                out[USPS[row["NAME"]]] = int(row[col])
    return out


def _eb_publics(cfg: Config) -> dict[str, tuple[float, float]]:
    out = {}
    with cfg.ideology_tab.open() as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if int(row["presidential_year"]) == cfg.pillars_aip_wave:
                out[row["abb"].strip().strip('"')] = (float(row["mrp_ideology"]), float(row["mrp_ideology_se"]))
    return out


def _eb_committees(cfg: Config) -> dict[str, list[str]]:
    data = json.loads(cfg.committees_json.read_text())
    p = cfg.standing_committee_prefix
    return {c: [m["bioguide"] for m in ms if m.get("bioguide")] for c, ms in data.items() if c.startswith(p) and len(c) == 4}


def _eb_committee_names(cfg: Config) -> dict[str, str]:
    """code -> official name for every Senate standing committee in the official list."""
    return {c["thomas_id"]: c["name"].strip() for c in json.loads(cfg.committee_list_json.read_text())
            if c.get("type") == "senate" and str(c.get("thomas_id", "")).startswith(cfg.standing_committee_prefix)}


def _eb_short_name(official: str) -> str | None:
    for prefix in ("Senate Committee on the ", "Senate Committee on "):
        if official.startswith(prefix) and len(official) > len(prefix):
            return official[len(prefix):]
    return None


def _eb_median(xs: list[float]) -> float:
    s = sorted(xs); n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _eb_weighted_median(points: list[tuple[float, Fraction]]) -> float:
    pts = sorted(points, key=lambda p: p[0])
    half, run = sum(w for _, w in pts) / 2, Fraction(0)
    for i, (x, w) in enumerate(pts):
        run += w
        if run == half:
            return (x + pts[i + 1][0]) / 2
        if run > half:
            return x
    raise ValueError("weights never reached half")


def _eb_close(a, b, tol: float = 1e-9) -> bool:
    return a is not None and b is not None and abs(a - b) <= tol


def _eb_half_up(value: float, decimals: int, signed: bool) -> str:
    """The page's display rule, re-implemented: half-up from the stored decimal text, U+2212 for minus."""
    from decimal import ROUND_HALF_UP, Decimal
    d = Decimal(repr(value)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    if d == 0:
        d = abs(d)
    return ("−" if d < 0 else "+" if signed and d > 0 else "") + f"{abs(d):.{decimals}f}"


def eb_raw(cfg: Config) -> dict:
    """Everything the Engine B recount reads from the raw snapshot files."""
    return {"members": _eb_members(cfg), "seated": _eb_seated(cfg), "populations": _eb_populations(cfg),
            "publics": _eb_publics(cfg), "committees": _eb_committees(cfg), "names": _eb_committee_names(cfg)}


def eb_recount_checks(cfg: Config, raw: dict, record: dict, senator_rows: list[dict]) -> list[Check]:
    """Senator scores, the Pillar 5 centres and every committee median and drift, recomputed from the raw files."""
    out: list[Check] = []
    col = "nominate_dim1"
    res = record["results"]
    rows = {r["bioguide_id"]: r for r in raw["members"] if r["chamber"] == "Senate" and r["congress"] == str(cfg.congress)}
    seated = raw["seated"]
    scores = {b: float(rows[b][col]) for b in seated if b in rows and rows[b][col] not in ("", None)}
    per = {}
    for st in seated.values():
        per[st] = per.get(st, 0) + 1
    filled = len(seated) <= 100 and len(per) == 50 and max(per.values()) <= 2 and len(seated) >= 95
    out.append(Check("Engine B: seated senators fill the Senate (vacancies allowed)", filled,
                     f"{len(seated)} seated" + (f"; vacant {sorted(s for s, n in per.items() if n < 2)}" if len(seated) < 100 else "")))

    stored = {r["bioguide_id"]: r for r in senator_rows if r["congress"] == cfg.congress}
    bad = [b for b, r in rows.items() if b not in stored or not ((r[col] in ("", None) and stored[b][col] is None)
                                                                  or _eb_close(float(r[col] or "nan"), stored[b][col], 0))]
    bad += [b for b, s in stored.items() if s["seated"] != (b in seated)]
    # a seated senator Voteview has no row for yet (sworn in days ago) is stored with no score, never anyone else's
    bad += [b for b, s in stored.items() if b not in rows and (not s["seated"] or s[col] is not None or s.get("voteview_row"))]
    out.append(Check("Engine B: every stored senator nominate_dim1 re-read from Voteview", not bad and set(stored) == set(rows) | {b for b in seated if b not in rows},
                     f"{len(rows)} Voteview Senate rows" + (f"; mismatches {bad[:5]}" if bad else "")))
    shown = {s["bioguide_id"]: s["senator_score"]["value"] for s in res["pillar4"]}
    bad = [b for b in seated if (shown.get(b) if b in shown else "missing") != scores.get(b)]
    out.append(Check("Engine B: every seated senator's score in the result", not bad and set(shown) == set(seated),
                     f"{len(shown)} senators" + (f"; mismatches {bad[:5]}" if bad else "")))
    pub = raw["publics"]
    bad = [s["state"] for s in res["pillar4"] if not (_eb_close(s["state_public_estimate"]["value"], pub.get(s["state"], (None,))[0], 0)
                                                      and _eb_close(s["state_public_estimate"]["standard_error"], pub[s["state"]][1], 0))]
    out.append(Check("Engine B: every state public estimate and standard error re-read", not bad,
                     f"AIP wave {cfg.pillars_aip_wave}" + (f"; mismatches {bad[:5]}" if bad else "")))

    # Pillar 5: weights = state population / senators the state has seated; an unscored senator's share is left out
    pops = raw["populations"]
    per_state: dict[str, int] = {}
    for b, st in seated.items():
        per_state[st] = per_state.get(st, 0) + 1
    active = sorted(scores)
    xs = [scores[b] for b in active]
    ws = [Fraction(pops[seated[b]], per_state[seated[b]]) for b in active]
    plain_mean = fsum(xs) / len(xs)
    weighted_mean = float(sum(Fraction(x) * w for x, w in zip(xs, ws)) / sum(ws))
    median = _eb_median(xs)
    wmedian = _eb_weighted_median(list(zip(xs, ws)))
    p5 = res["pillar5"]
    m_mean = p5["details"]["methods"]["population_weighted_mean_v1"]
    m_med = p5["details"]["methods"]["population_weighted_median_v1"]
    pairs = [
        ("Pillar 5 Senate mean (each senator counted equally)", plain_mean, [p5["plain_center"], p5["details"]["chamber_mean"], m_mean["plain_center"]]),
        ("Pillar 5 population-weighted Senate mean", weighted_mean, [p5["population_weighted_center"], m_mean["population_weighted_center"]]),
        ("Pillar 5 population weighting difference", plain_mean - weighted_mean,
         [p5["population_weighting_difference"], m_mean["population_weighting_difference"]]),
        ("Pillar 5 details: Senate median", median, [p5["details"]["chamber_median"], m_med["plain_center"]]),
        ("Pillar 5 details: population-weighted median", wmedian, [m_med["population_weighted_center"]]),
        ("Pillar 5 details: median difference", median - wmedian, [m_med["population_weighting_difference"]]),
    ]
    for name, mine, stored_qs in pairs:
        ok = all(_eb_close(mine, q["value"]) for q in stored_qs)
        out.append(Check(f"Engine B: {name}", ok, f"{mine:+.6f} vs record " + ", ".join(f"{q['value']:+.6f}" for q in stored_qs)))
    out.append(Check("Engine B: Pillar 5 senators included", p5["active_senators"] == len(active),
                     f"{len(active)} recounted, {p5['active_senators']} in the record"))
    out.append(Check("Engine B: Pillar 5 main result is the primary method", p5["configured_method"] == "population_weighted_mean_v1"
                     and p5["population_weighted_center"]["role"] == "PRIMARY", p5["configured_method"]))

    # Pillar 6: every standing committee's median and its drift from the Senate median
    p6 = res["pillar6"]
    bad_median, bad_drift = [], []
    for code, members in raw["committees"].items():
        sc = [scores[b] for b in members if b in scores]
        rec = p6.get(code)
        if rec is None:
            bad_median.append(f"{code} missing from the record"); bad_drift.append(code); continue
        cm = _eb_median(sc) if sc else None
        if rec["members_listed"] != len(members) or rec["members_scored"] != len(sc):
            bad_median.append(f"{code} member counts")
        if not _eb_close(cm, rec["committee_median"]["value"]):
            bad_median.append(f"{code} median")
        if not _eb_close(cm - median if cm is not None else None, rec["committee_senate_drift"]["value"]):
            bad_drift.append(code)
    bad_median += [f"{c} not in the membership file" for c in p6 if c not in raw["committees"]]
    out.append(Check("Engine B: every committee median recomputed", not bad_median,
                     f"{len(raw['committees'])} committees" + (f"; {bad_median[:5]}" if bad_median else "")))
    out.append(Check("Engine B: every committee-to-Senate drift recomputed", not bad_drift,
                     "committee median - Senate median, sign kept" + (f"; mismatches {bad_drift[:5]}" if bad_drift else "")))
    return out


def eb_anchor_checks(cfg: Config, raw: dict, anchor_rows: list[dict], page_data: dict | None) -> list[Check]:
    """The three Pillar 4 anchors against the Voteview file: one Senate id each, one career score each."""
    from ..ideology.anchors import ANCHORS
    bad = []
    stored = {a["anchor_id"]: a for a in anchor_rows}
    for spec in ANCHORS:
        ids = {r["icpsr"] for r in raw["members"] if r["bioguide_id"] == spec["bioguide_id"] and r["chamber"] == "Senate"}
        vals = {r["nominate_dim1"] for r in raw["members"] if r["icpsr"] in ids and r["chamber"] in ("House", "Senate") and r["nominate_dim1"]}
        a = stored.get(spec["anchor_id"])
        if len(ids) != 1 or len(vals) != 1 or a is None or a["nominate_dim1"] != float(next(iter(vals))) or a["voteview_icpsr"] != next(iter(ids)):
            bad.append(spec["anchor_id"])
    ok = not bad and len(ANCHORS) == 3 and set(stored) == {s["anchor_id"] for s in ANCHORS}
    out = [Check("Engine B: three anchors match the Voteview source", ok,
                 ", ".join(f"{a['display_name']} {a['nominate_dim1']:+.3f}" for a in anchor_rows) + (f"; mismatches {bad}" if bad else ""))]
    if page_data is not None:
        shown = {a["id"]: a["score"]["v"] for a in page_data["p4"]["anchors"]}
        ok = (shown == {k: v["nominate_dim1"] for k, v in stored.items()} and len(shown) == 3
              and all(a["score"]["m"] == "p4.reference_anchor" for a in page_data["p4"]["anchors"])
              and "reference_anchor" not in json.dumps({k: page_data[k] for k in ("p5", "p6")}))
        out.append(Check("Engine B: page shows exactly the stored anchors, in Pillar 4 only", ok, f"{len(shown)} on the page"))
    return out


def eb_name_checks(raw: dict, name_rows: list[dict], record: dict, page_data: dict | None) -> list[Check]:
    stored = {r["committee_id"]: r for r in name_rows}
    bad = [c for c, official in raw["names"].items() if c not in stored or stored[c]["official_name"] != official
           or stored[c]["display_name"] != _eb_short_name(official)]
    bad += [c for c in stored if c not in raw["names"]]
    missing = sorted(c for c in record["results"]["pillar6"] if c not in stored)
    out = [Check("Engine B: committee names match the official list", not bad and not missing,
                 f"{len(stored)} names" + (f"; mismatches {bad}" if bad else "") + (f"; no name for {missing}" if missing else ""))]
    if page_data is not None:
        pbad = [c["code"] for c in page_data["p6"]["committees"] if c["code"] not in stored or c["name"] != stored[c["code"]]["display_name"]
                or c["official_name"] != stored[c["code"]]["official_name"]]
        out.append(Check("Engine B: page committee names are the official names", not pbad, f"mismatches {pbad}" if pbad else ""))
    return out


def eb_gating_checks(record: dict, bridge_status: str, page_data: dict | None) -> list[Check]:
    """Nothing that needs the bridge or a national estimate may carry a value while they are unavailable."""
    res = record["results"]
    na = lambda q: q["status"] == "NOT_AVAILABLE" and q["value"] is None and bool(q["reason"])
    out = []
    if bridge_status == "NONE":
        bad = [s["bioguide_id"] for s in res["pillar4"] if not (na(s["distance"]) and na(s["state_on_senator_scale"]))]
        out.append(Check("Engine B: no senator-to-state distance while the bridge is NONE", not bad,
                         f"{len(res['pillar4'])} senators" + (f"; values present {bad[:5]}" if bad else "")))
    p5 = res["pillar5"]
    out.append(Check("Engine B: no Senate-to-public gap while the national estimate is unresolved",
                     na(p5["national_public"]) and na(p5["chamber_public_gap"]) and p5["national_public"].get("definition_status") == "UNRESOLVED"))
    bad = [c for c, v in res["pillar6"].items() if not na(v["committee_public_drift"])]
    out.append(Check("Engine B: no committee-to-public drift while bridge and national estimate are unavailable", not bad,
                     f"values present {bad}" if bad else f"{len(res['pillar6'])} committees"))
    if page_data is not None:
        nums = list(_eb_numbers(page_data))
        gated = [n for n in nums if n["m"] in ("p4.distance", "p4.state_on_senator_scale", "p5.national_public",
                                               "p5.chamber_public_gap", "p6.committee_public_drift")]
        bad = [n["p"] for n in gated if n["s"] != "NOT_AVAILABLE" or n["v"] is not None or n["d"] is not None or not n["r"]]
        out.append(Check("Engine B: the page shows those as not available, with a reason", not bad and bool(gated),
                         f"{len(gated)} gated numbers" + (f"; shown with a value {bad[:5]}" if bad else "")))
    return out


def _eb_numbers(obj):
    if isinstance(obj, dict):
        if "m" in obj and "s" in obj:
            yield obj
        else:
            for v in obj.values():
                yield from _eb_numbers(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _eb_numbers(v)


def _eb_resolve(results: dict, path: str):
    node = results
    for part in path.split("."):
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def eb_page_data(page_html: str) -> dict | None:
    m = re.search(r'<script id="data" type="application/json">(.*?)</script>', page_html, re.S)
    return json.loads(m.group(1)) if m else None


def eb_methodology_checks(record: dict, anchor_rows: list[dict], page_data: dict | None, methodology_html: str | None) -> list[Check]:
    """Every displayed number has a registry entry, and the page shows the record's value with that entry's rounding."""
    from ..ideology import methodology as M
    probs = M.problems() + M.coverage(record) + M.anchor_problems(anchor_rows)
    out = [Check("Engine B: methodology registry covers every number in the record", not probs, "; ".join(probs[:3]))]
    if page_data is None:
        out.append(Check("Engine B: the published page carries its data", False, "no embedded data found"))
        return out
    nums = list(_eb_numbers(page_data))
    signed = {"p5.weighting_difference", "p5.median_difference", "p6.committee_senate_drift", "p4.distance",
              "p5.chamber_public_gap", "p6.committee_public_drift"}
    bad = []
    for n in nums:
        e = M.REGISTRY.get(n["m"])
        if e is None:
            bad.append(f"{n['p']}: no entry"); continue
        if n["p"].startswith("reference_anchors."):
            continue
        if n["p"].startswith("outcomes."):      # bill-table counts: display checked here, values in eb_outcome_checks
            if e["kind"] != "outcome" or n["d"] != f"{n['v']:,}" or len(n.get("ids", [])) != n["v"]:
                bad.append(f"{n['p']}: outcome count, display or bill ids")
            continue
        if n["p"].startswith("committee_bills."):   # committee bill-flow numbers: display here, values in eb_committee_bill_checks
            if e["kind"] != "billflow":
                bad.append(f"{n['p']}: not a bill-flow entry")
            elif n["p"].endswith(".sponsor_score"):
                if n["v"] is not None and n["d"] != _eb_half_up(n["v"], e["decimals"], False):
                    bad.append(f"{n['p']}: display {n['d']}")
            elif n["d"] != f"{n['v']:,}" or len(n.get("ids", [])) != n["v"]:
                bad.append(f"{n['p']}: bill-flow count, display or bill ids")
            continue
        try:
            q = _eb_resolve(record["results"], n["p"])
        except (KeyError, IndexError, ValueError):
            bad.append(f"{n['p']}: not in the record"); continue
        v = q if isinstance(q, int) and not isinstance(q, bool) else q["value"]
        if v != n["v"]:
            bad.append(f"{n['p']}: page {n['v']} vs record {v}")
        elif v is not None and n["d"] != (f"{v:,}" if e["decimals"] is None else _eb_half_up(v, e["decimals"], e["id"] in signed)):
            bad.append(f"{n['p']}: display {n['d']}")
    out.append(Check("Engine B: every displayed number has methodology and equals the record", not bad,
                     f"{len(nums)} numbers" + (f"; {bad[:5]}" if bad else "")))
    ids = {n["m"] for n in nums}
    missing_page = sorted(set(M.REGISTRY) - ids)
    missing_doc = sorted(i for i in M.REGISTRY if methodology_html is None or f'id="{i}"' not in methodology_html)
    out.append(Check("Engine B: every registry entry is on the page and in the methodology page", not missing_page and not missing_doc,
                     f"{len(M.REGISTRY)} entries" + (f"; not shown {missing_page}" if missing_page else "") + (f"; no methodology section {missing_doc}" if missing_doc else "")))
    return out


def _eb_bill_outcomes(cfg: Config, raw: dict) -> dict[str, dict]:
    """Each Senate bill's passage, enactment and sponsor class, re-read from its own XML
    with separate code (a text search of the bill's own <actions>, not its related bills)."""
    import re as _re
    import zipfile as _zip
    scores = {r["bioguide_id"]: r["nominate_dim1"] for r in raw["members"]
              if r["chamber"] == "Senate" and r["congress"] == str(cfg.congress)}
    out = {}
    with _zip.ZipFile(cfg.billflow_zip) as z:
        for n in z.namelist():
            text = z.read(n).decode()
            if f"<congress>{cfg.congress}</congress>" not in text or "<type>S</type>" not in text:
                continue
            num = _re.search(r"<bill>.*?<number>(\d+)</number>", text, _re.S).group(1)
            own = _re.search(r"<actions>(.*?)</actions>", text, _re.S)
            own = own.group(1) if own else ""
            laws = _re.search(r"<laws>(.*?)</laws>", text, _re.S)
            sponsor = _re.search(r"<sponsors>\s*<item>\s*<bioguideId>(\w+)</bioguideId>", text)
            s = scores.get(sponsor.group(1)) if sponsor else None
            s = float(s) if s not in (None, "") else None
            out[f"S{num}"] = {"sponsor": sponsor.group(1) if sponsor else None, "passed": "<actionCode>17000</actionCode>" in own,
                              "enacted": "<text>Signed by President." in own or "<text>Became Public Law" in own
                                         or bool(laws and "<item>" in laws.group(1)),
                              "numbered": "<text>Became Public Law" in own or bool(laws and "<item>" in laws.group(1)),
                              "class": "UNKNOWN" if s is None else "LIBERAL_SPONSOR" if s < 0 else "CONSERVATIVE_SPONSOR" if s > 0
                                       else "ZERO_SCORE_SPONSOR"}
    return out


def eb_outcome_checks(cfg: Config, raw: dict, page_data: dict | None) -> list[Check]:
    """The Pillar 5 legislative-outcome counts on the page, recounted from the raw bill-status archive and Voteview."""
    if page_data is None or "outcomes" not in page_data.get("p5", {}):
        return [Check("Engine B: Pillar 5 outcome counts on the page", False, "no outcome data on the page")]
    if not cfg.billflow_zip.exists():
        return [Check("Engine B: Pillar 5 outcome counts recounted from the bill-status archive", False, "no local archive")]
    bills = _eb_bill_outcomes(cfg, raw)
    O = page_data["p5"]["outcomes"]
    passed = sorted(b for b, x in bills.items() if x["passed"])
    enacted = sorted(b for b in passed if bills[b]["enacted"])
    expect = {"passed_senate": passed, "enacted": enacted}
    bad = []
    for part, ids in expect.items():
        if sorted(O[part]["total"]["ids"]) != ids or O[part]["total"]["v"] != len(ids):
            bad.append(f"{part} total")
        for cls in ("LIBERAL_SPONSOR", "CONSERVATIVE_SPONSOR", "ZERO_SCORE_SPONSOR", "UNKNOWN"):
            mine = sorted(b for b in ids if bills[b]["class"] == cls)
            if sorted(O[part][cls]["ids"]) != mine or O[part][cls]["v"] != len(mine):
                bad.append(f"{part} {cls}")
    if sorted(O["enacted"]["public_law_number_recorded"]["ids"]) != sorted(b for b in enacted if bills[b]["numbered"]) or \
            sorted(O["enacted"]["public_law_number_pending"]["ids"]) != sorted(b for b in enacted if not bills[b]["numbered"]):
        bad.append("public-law number recorded / pending")
    missing = [b for b in passed if b not in O.get("bills", {})]
    if missing:
        bad.append(f"bills behind the counts not listed: {missing[:5]}")
    out = [Check("Engine B: Pillar 5 outcome counts recounted from the bill-status archive", not bad,
                 f"passed Senate {len(passed)}, enacted {len(enacted)}" + (f"; mismatches {bad}" if bad else ""))]
    from ..ideology import bill_outcomes as BO
    from ..ideology import bills as BL
    # every stored classification (not only the counted ones), against the raw files: (1) the sponsor's Bioguide id
    # in the bill's own XML, (2) that senator's latest nominate_dim1 in the raw Voteview file, (3) its sign,
    # (4) the stored class equals that sign's class
    raw_scores = {r["bioguide_id"]: (float(r["nominate_dim1"]) if r["nominate_dim1"] not in ("", None) else None)
                  for r in raw["members"] if r["chamber"] == "Senate" and r["congress"] == str(cfg.congress)}
    stale, wrong_sponsor = [], []
    rows = BL.current(cfg)
    for r in rows:
        if bills.get(r["bill_id"], {}).get("sponsor") != r["sponsor_bioguide_id"]:
            wrong_sponsor.append(r["bill_id"])
        now = raw_scores.get(r["sponsor_bioguide_id"]) if r["sponsor_bioguide_id"] else None
        cls = "UNKNOWN" if now is None else "LIBERAL_SPONSOR" if now < 0 else "CONSERVATIVE_SPONSOR" if now > 0 else "ZERO_SCORE_SPONSOR"
        if r["sponsor_classification"] != cls:
            stale.append(r["bill_id"])
    out.append(Check("Engine B: every bill's sponsor is the one in its own bill-status record", not wrong_sponsor and len(rows) == len(bills),
                     f"{len(rows)} bills" + (f"; mismatches {wrong_sponsor[:5]}" if wrong_sponsor else "")))
    out.append(Check("Engine B: every bill classification matches the sign of the latest Voteview sponsor score", not stale,
                     f"{len(rows)} bills" + (f"; stale {stale[:5]}" if stale else "")))
    # (5) the page names the exact input versions it was built from
    meta = O.get("meta", {})
    tables = BO.verify(cfg)
    current = meta.get("table_fingerprints") == BO.table_fingerprints(cfg) and meta.get("input_versions") == BO.input_versions(cfg)
    out.append(Check("Engine B: scorecard uses the current, verified input versions", current and not tables,
                     ("page built from other input versions; " if not current else "") + "; ".join(tables[:3])))
    return out


def _eb_committee_flow(cfg: Config) -> dict[str, dict]:
    """Each Senate bill's sponsor and, per Senate standing committee (systemCode ssXX00), whether the
    committee was referred it ("Referred To") or reported it ("Reported By", "Reported Original
    Measure") and the earliest date of each, re-read from the bill's own <committees> element with
    separate code. Subcommittee activities are not read."""
    import re as _re
    import xml.etree.ElementTree as _ET
    import zipfile as _zip
    out = {}
    with _zip.ZipFile(cfg.billflow_zip) as z:
        for n in z.namelist():
            root = _ET.fromstring(z.read(n))
            bill = root.find("bill")
            if bill is None or (bill.findtext("congress") or "").strip() != str(cfg.congress) or (bill.findtext("type") or "").strip() != "S":
                continue
            sp = bill.find("sponsors/item/bioguideId")
            flow = {}
            for item in (bill.find("committees") if bill.find("committees") is not None else []):
                code = (item.findtext("systemCode") or "").strip().lower()
                if not _re.fullmatch(r"ss[a-z]{2}00", code) or (item.findtext("chamber") or "").strip() != "Senate":
                    continue
                acts = [((a.findtext("name") or "").strip(), (a.findtext("date") or "").strip()[:10])
                        for a in (item.find("activities") if item.find("activities") is not None else [])]
                f = flow.setdefault(code[:4].upper(), {"referred": [], "reported": []})
                f["referred"] += [d for name, d in acts if name == "Referred To"]
                f["reported"] += [d for name, d in acts if name in ("Reported By", "Reported Original Measure")]
            out[f"S{bill.findtext('number').strip()}"] = {"sponsor": sp.text.strip() if sp is not None and sp.text else None, "flow": flow}
    return out


def eb_committee_bill_checks(cfg: Config, raw: dict, page_data: dict | None) -> list[Check]:
    """The Pillar 6 committee bill counts on the page, recounted from the raw bill-status archive and Voteview."""
    name = "Engine B: Pillar 6 committee bill counts recounted from the bill-status archive"
    if page_data is None or "bills" not in page_data.get("p6", {}):
        return [Check(name, False, "no committee bill data on the page")]
    if not cfg.billflow_zip.exists():
        return [Check(name, False, "no local archive")]
    bills = _eb_committee_flow(cfg)
    scores = {r["bioguide_id"]: (float(r["nominate_dim1"]) if r["nominate_dim1"] not in ("", None) else None)
              for r in raw["members"] if r["chamber"] == "Senate" and r["congress"] == str(cfg.congress)}

    def cls(b):
        s = scores.get(bills[b]["sponsor"]) if bills[b]["sponsor"] else None
        return "UNKNOWN" if s is None else "LIBERAL_SPONSOR" if s < 0 else "CONSERVATIVE_SPONSOR" if s > 0 else "ZERO_SCORE_SPONSOR"

    P6 = page_data["p6"]
    codes = sorted({c for x in bills.values() for c, f in x["flow"].items() if f["referred"] or f["reported"]})
    shown = {c["code"]: c for c in P6["committees"]}
    bad = [f"committees with bills but no card: {sorted(set(codes) - set(shown))}"] if set(codes) - set(shown) else []
    totals = {"referred": 0, "reported": 0, "reported_without_referral": 0}
    for code, c in sorted(shown.items()):
        F = c.get("bills")
        if F is None:
            bad.append(f"{code}: no bill section"); continue
        mine = {part: sorted((b for b, x in bills.items() if x["flow"].get(code, {}).get(part)), key=lambda b: int(b[1:]))
                for part in ("referred", "reported")}
        mine["reported_without_referral"] = [b for b in mine["reported"] if not bills[b]["flow"][code]["referred"]]
        for part, ids in mine.items():
            totals[part] += len(ids)
            node = F[part] if part == "reported_without_referral" else F[part]["total"]
            if sorted(node["ids"], key=lambda b: int(b[1:])) != ids or node["v"] != len(ids):
                bad.append(f"{code} {part}")
            if part == "reported_without_referral":
                continue
            for k in ("LIBERAL_SPONSOR", "CONSERVATIVE_SPONSOR", "ZERO_SCORE_SPONSOR", "UNKNOWN"):
                want = [b for b in ids if cls(b) == k]
                if sorted(F[part][k]["ids"], key=lambda b: int(b[1:])) != want or F[part][k]["v"] != len(want):
                    bad.append(f"{code} {part} {k}")
    out = [Check(name, not bad, f"{len(shown)} committees; referred {totals['referred']}, reported {totals['reported']}, "
                                f"reported without referral {totals['reported_without_referral']}" + (f"; mismatches {bad[:5]}" if bad else ""))]
    # every listed bill: its sponsor, its committee action dates, and its sponsor's current score, against the raw files
    wrong = []
    counted = {b for c in shown.values() for part in ("referred", "reported") for b in c["bills"][part]["total"]["ids"]}
    if set(P6["bills"]) != counted:
        wrong.append("the listed bills are not exactly the counted bills")
    for b in sorted(counted & set(P6["bills"]), key=lambda b: int(b[1:])):
        x, r = P6["bills"][b], bills.get(b)
        if r is None or x["sp"] != r["sponsor"]:
            wrong.append(f"{b} sponsor"); continue
        for code, (ref, rep) in x["a"].items():
            f = r["flow"].get(code, {"referred": [], "reported": []})
            if (ref is not None) != bool(f["referred"]) or (rep is not None) != bool(f["reported"]) \
                    or (ref is not None and min(f["referred"]) and ref != min(f["referred"])) \
                    or (rep is not None and min(f["reported"]) and rep != min(f["reported"])):
                wrong.append(f"{b} {code} action dates")
        s = P6["sponsors"].get(x["sp"], {}).get("score") if x["sp"] else None
        if x["sp"] and (s is None or s["v"] != scores.get(x["sp"])):
            wrong.append(f"{b} sponsor score")
    out.append(Check("Engine B: every committee bill list matches its bill's sponsor, action dates and current Voteview score",
                     not wrong, f"{len(counted)} bills" + (f"; mismatches {wrong[:5]}" if wrong else "")))
    from ..ideology import bill_outcomes as BO
    current = P6.get("bill_meta", {}).get("input_versions") == BO.input_versions(cfg)
    probs = BO.verify(cfg)
    out.append(Check("Engine B: committee bill counts use the current, verified input versions", current and not probs,
                     ("page built from other input versions; " if not current else "") + "; ".join(probs[:3])))
    return out


# ---- presentation: display positions, wording and identity, re-derived with separate code ----

_EB_POSITION_IDS = {"p4.senator_score", "p4.reference_anchor", "p5.plain_mean", "p5.weighted_mean", "p5.plain_median",
                    "p5.weighted_median", "p6.committee_median", "p6.bill_sponsor_score"}
_EB_POINT_IDS = {"p5.weighting_difference", "p5.median_difference", "p6.committee_senate_drift"}
_EB_SURVEY_IDS = {"p4.state_public_estimate", "p4.state_on_senator_scale", "p4.distance", "p5.national_public",
                  "p5.chamber_public_gap", "p6.committee_public_drift"}
_EB_RULE_IDS = {"display_position_v1", "side_label_v1", "senate_position_wording_v1", "population_shift_wording_v1",
                "committee_comparison_wording_v1"}


def _eb_pos(v, decimals: int) -> str:
    from decimal import ROUND_HALF_UP, Decimal
    d = (Decimal(repr(v)) + 1) * 50
    return f"{d.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP):.{decimals}f}"


def _eb_points(v) -> str:
    from decimal import ROUND_HALF_UP, Decimal
    return f"{(abs(Decimal(repr(v))) * 50).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP):.1f}"


def _eb_words(v) -> dict:
    """The published wording rules, re-implemented: sign and exact display-point distance of a raw value."""
    from decimal import Decimal
    d = Decimal(repr(v))
    return {"side": "liberal" if d < 0 else "conservative" if d > 0 else "zero", "points": abs(d) * 50}


def _eb_side_label(v):
    if v is None:
        return None
    s = _eb_words(v)["side"]
    return "At Voteview’s zero point" if s == "zero" else ("Liberal" if s == "liberal" else "Conservative") + " side of the voting scale"


def eb_display_checks(cfg: Config, raw: dict, record: dict, page_data: dict | None, methodology_html: str | None) -> list[Check]:
    """Presentation only: the 0-100 display positions, the survey exclusion, the wording rules and the party labels."""
    if page_data is None:
        return [Check("Engine B: every display position equals (Voteview score + 1) × 50", False, "no page data")]
    nums = list(_eb_numbers(page_data))
    bad, survey, n_pos = [], [], 0
    for n in nums:
        shown = [k for k in ("p0", "p1", "pts") if k in n]
        if n["m"] in _EB_SURVEY_IDS:
            if shown:
                survey.append(n["p"])
            continue
        if n["m"] in _EB_POSITION_IDS and n["v"] is not None:
            n_pos += 1
            if (n.get("p0"), n.get("p1")) != (_eb_pos(n["v"], 0), _eb_pos(n["v"], 1)):
                bad.append(f"{n['p']}: {n.get('p0')}/{n.get('p1')}")
        elif n["m"] in _EB_POINT_IDS and n["v"] is not None:
            if n.get("pts") != _eb_points(n["v"]):
                bad.append(f"{n['p']}: points {n.get('pts')}")
        elif shown:
            bad.append(f"{n['p']}: a display position on something that is not a Voteview position")
    # the sponsor positions in the passed-Senate bill lists, from each bill's own sponsor and the raw Voteview file
    scores = {r["bioguide_id"]: (float(r["nominate_dim1"]) if r["nominate_dim1"] not in ("", None) else None)
              for r in raw["members"] if r["chamber"] == "Senate" and r["congress"] == str(cfg.congress)}
    if cfg.billflow_zip.exists():
        sponsor = {b: x["sponsor"] for b, x in _eb_bill_outcomes(cfg, raw).items()}
        for b, x in page_data["p5"]["outcomes"].get("bills", {}).items():
            s = scores.get(sponsor.get(b))
            if x.get("sponsor_score") != s or x.get("sponsor_p0") != (_eb_pos(s, 0) if s is not None else None):
                bad.append(f"{b}: sponsor position")
            else:
                n_pos += s is not None
    out = [Check("Engine B: every display position equals (Voteview score + 1) × 50", not bad,
                 f"{n_pos} positions" + (f"; mismatches {bad[:5]}" if bad else "")),
           Check("Engine B: no survey estimate is shown on the display scale", not survey,
                 f"{sum(1 for n in nums if n['m'] in _EB_SURVEY_IDS)} survey and unavailable values" + (f"; with a position: {survey[:5]}" if survey else ""))]
    # wording: side labels from the raw Voteview file; Senate and committee sentences from the recount-confirmed record
    wrong = []
    for st in page_data["p4"]["states"]:
        for s in st["senators"]:
            if s.get("side") != _eb_side_label(scores.get(s["id"])):
                wrong.append(f"{s['id']} side label")
    p5 = record["results"]["pillar5"]
    plain, diff = p5["plain_center"]["value"], p5["population_weighting_difference"]["value"]
    pw, dw = _eb_words(plain), _eb_words(diff)
    want_pos = ("The Senate sits close to Voteview’s zero point." if pw["points"] < 2
                else f"The Senate sits on the {pw['side']} side of the voting scale.")
    toward = "liberal" if dw["side"] == "conservative" else "conservative"   # plain - weighted > 0: the weighted average sits lower
    how = (None if dw["side"] == "zero" else
           (f"slightly toward the {toward} side" if dw["points"] < 5 else f"toward the {toward} side"))
    want_shift = ("Weighting senators by state population does not move it." if how is None
                  else f"Weighting senators by state population moves it {how}.")
    want_detail = ("In plain terms, population weighting does not move the Senate average." if how is None
                   else f"In plain terms, population weighting moves the Senate average {how} of the voting scale.")
    W = page_data["p5"].get("wording", {})
    if W.get("position") != want_pos:
        wrong.append("Senate position sentence")
    if W.get("shift") != want_shift or W.get("shift_words") != how or W.get("shift_detail") != want_detail:
        wrong.append("population-shift sentence")
    for c in page_data["p6"]["committees"]:
        drift = record["results"]["pillar6"][c["code"]]["committee_senate_drift"]["value"]
        if drift is None:
            want = None
        else:
            w = _eb_words(drift)
            want = ("This committee sits close to the Senate midpoint." if w["points"] < 2
                    else f"This committee sits to the {w['side']} side of the Senate midpoint.")
        if c.get("sentence") != want:
            wrong.append(f"{c['code']} sentence")
    rules = {r["id"] for r in page_data.get("display_rules", [])}
    if rules != _EB_RULE_IDS:
        wrong.append(f"display rules on the page: {sorted(rules)}")
    if methodology_html is not None:
        wrong += [f"no methodology section for {r}" for r in sorted(_EB_RULE_IDS) if f'id="{r}"' not in methodology_html]
    out.append(Check("Engine B: every side label and sentence follows its published wording rule", not wrong,
                     f"{sum(len(st['senators']) for st in page_data['p4']['states'])} senators, Senate, "
                     f"{len(page_data['p6']['committees'])} committees" + (f"; {wrong[:5]}" if wrong else "")))
    # identity: party from the verified roster, and the roster version named in the page's provenance
    import hashlib
    party_of = {"Republican": "R", "Democrat": "D", "Independent": "I"}
    roster = _roster(cfg)
    pbad = [s["id"] for st in page_data["p4"]["states"] for s in st["senators"]
            if s.get("party") != (party_of.get(roster[s["id"]]["party"], roster[s["id"]]["party"] or None) if s["id"] in roster else None)]
    src = page_data["meta"].get("identity_source", {})
    snap = json.loads((cfg.raw_dir / "SNAPSHOT.json").read_text())
    entry = next((e for e in snap["sources"] if e["file"] == cfg.roster_json.name), {})
    disk = hashlib.sha256(cfg.roster_json.read_bytes()).hexdigest()
    if not (src.get("source_sha256") == entry.get("sha256") == disk and src.get("source_version") == str(entry.get("content_key"))):
        pbad.append("the page's roster version is not the verified roster")
    out.append(Check("Engine B: party labels match the verified Senate roster", not pbad,
                     f"{sum(len(st['senators']) for st in page_data['p4']['states'])} senators" + (f"; {pbad[:5]}" if pbad else "")))
    return out


def _eb_git_head(path: Path) -> str | None:
    import subprocess
    root = Path(__file__).resolve().parents[3]
    try:
        rel = path.resolve().relative_to(root)
        r = subprocess.run(["git", "-C", str(root), "show", f"HEAD:{rel.as_posix()}"], capture_output=True, text=True, timeout=30)
    except (ValueError, OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def eb_store_checks(cfg: Config) -> list[Check]:
    """Every versioned table re-verified, the result index intact, and nothing committed rewritten or removed."""
    from ..ideology import compute as C
    from ..ideology import records as R
    from ..ideology.store import Table
    out = []
    probs = {t: Table(cfg.ideology_dir, t).verify() for t in R.TABLES}
    bad = {t: p[:2] for t, p in probs.items() if p}
    out.append(Check("Engine B: every stored record valid and hash-chained", not bad, f"{len(R.TABLES)} tables" + (f"; {bad}" if bad else "")))
    cp = C.verify(cfg)
    out.append(Check("Engine B: result records indexed, unaltered and current", not cp, "; ".join(cp[:3])))
    rewritten = []
    files = sorted(cfg.ideology_dir.glob("*.jsonl")) + sorted((cfg.ideology_dir / "metrics").glob("*.json"))
    for f in files:
        head = _eb_git_head(f)
        if head is None:
            continue           # not committed yet: nothing to be append-only against
        now = f.read_text()
        if f.suffix == ".json" and now != head:
            rewritten.append(f.name)
        elif f.suffix == ".jsonl" and not now.startswith(head):
            rewritten.append(f.name)
    out.append(Check("Engine B: stored records append-only against the last commit", not rewritten,
                     f"{len(files)} files" + (f"; rewritten {rewritten}" if rewritten else "")))
    return out


def eb_page_current_checks(cfg: Config, page_dir: Path) -> list[Check]:
    from ..build_pages import build
    try:
        expected = build(cfg)
    except Exception as e:                      # a build refusal is itself a failed check
        return [Check("Engine B: published pages are the builder's output", False, f"build refused: {e}")]
    stale = [n for n, t in expected.items() if not (page_dir / n).exists() or (page_dir / n).read_text() != t]
    return [Check("Engine B: published pages are the builder's output", not stale, f"stale {stale}" if stale else "")]


def engine_b_checks(cfg: Config = DEFAULT, page_dir: Path | None = None) -> list[Check]:
    from ..ideology import bridge as BR
    from ..ideology import compute as C
    from ..ideology.store import Table
    page_dir = page_dir if page_dir is not None else DEMO
    idx = C.index(cfg)
    if not idx:
        return [Check("Engine B: a saved result record exists", False, "run compute")]
    record = C.load_record(cfg, idx[-1]["input_key"])
    raw = eb_raw(cfg)
    anchors = Table(cfg.ideology_dir, "reference_anchors").current()
    names = Table(cfg.ideology_dir, "committee_names").current()
    page = page_dir / "senator-check.html"
    page_data = eb_page_data(page.read_text()) if page.exists() else None
    meth = (page_dir / "methodology.html").read_text() if (page_dir / "methodology.html").exists() else None
    out = eb_recount_checks(cfg, raw, record, Table(cfg.ideology_dir, "senator_ideology").current())
    out += eb_anchor_checks(cfg, raw, anchors, page_data)
    out += eb_name_checks(raw, names, record, page_data)
    out += eb_gating_checks(record, BR.active(cfg)["status"], page_data)
    out += eb_methodology_checks(record, anchors, page_data, meth)
    out += eb_outcome_checks(cfg, raw, page_data)
    out += eb_committee_bill_checks(cfg, raw, page_data)
    out += eb_display_checks(cfg, raw, record, page_data, meth)
    out += eb_store_checks(cfg)
    out += eb_page_current_checks(cfg, page_dir)
    return out


# ==== The integrated site ================================================================
def site_evidence(v: dict) -> str:
    """issue_votes_v1 recounted with separate code."""
    m = v.get("meaning") or {}
    if m.get("outcome_kind") == "unexplained" or not (m.get("yes_means") and m.get("no_means")):
        return "insufficient"
    if v["measure_type"] == "nomination":
        return "nomination"
    return "direct" if v["question_type"] in ("passage", "amendment", "motion_to_concur") else "procedural"


def site_majorities(bp: dict) -> str:
    """party_majorities_v1 recounted with separate code."""
    d = bp.get("D", {}).get("Yea", 0) - bp.get("D", {}).get("Nay", 0)
    r = bp.get("R", {}).get("Yea", 0) - bp.get("R", {}).get("Nay", 0)
    return "no_majority" if d == 0 or r == 0 else "opposed" if (d > 0) != (r > 0) else "together"


def site_drop_checks(drop_dir: Path, published: dict[str, bytes] | None = None) -> list[Check]:
    """The drop's files against their manifest, and the copies the site publishes."""
    import hashlib as _h
    manifest = json.loads((drop_dir / "MANIFEST.json").read_text())
    bad = [n for n, want in manifest["files"].items() if _h.sha256((drop_dir / n).read_bytes()).hexdigest() != want]
    out = [Check("Site: legislative files match their manifest", not bad and len(manifest["files"]) == 8, f"changed {bad}" if bad else f"{len(manifest['files'])} files")]
    if published is not None:
        differ = [n for n in ("votes.json", "positions.json", "committee_votes.json", "nominations.json") if published.get(f"data/{n}") != (drop_dir / n).read_bytes()]
        out.append(Check("Site: published data files are the verified copies", not differ, f"differ {differ}" if differ else ""))
        out.append(site_factcheck_gate_check(json.loads((drop_dir / "bills.json").read_text()), published.get("data/bills.json", b""), (drop_dir / "bills.json").read_bytes()))
    return out


def site_factcheck_gate_check(drop_bills: list[dict], published: bytes, drop_bytes: bytes, results: Path | None = None) -> Check:
    """The published bills are the verified copy, except AI-written claims that aren't cleared: already published when
    the fact checker arrived, found Verified by its AI review, or approved by a person. Recounted here with separate
    code from factcheck_gate.py, from the checker's committed results."""
    import hashlib as _h
    from ..config import ROOT as _ROOT
    results = results or _ROOT / "factcheck" / "results"
    key = lambda *parts: _h.sha256(json.dumps(list(parts), ensure_ascii=False).encode()).hexdigest()
    rows = lambda name: [json.loads(x) for x in (results / name).read_text().splitlines() if x.strip()] if (results / name).exists() else []
    base = results / "published_before_checker.json"
    ok = set(json.loads(base.read_text())["keys"]) if base.exists() else set()
    last = {}
    for v in rows("ai_verdicts.jsonl"):
        last[v["key"]] = v["status"]
    ok |= {k for k, s in last.items() if s == "Verified"} | {a["key"] for a in rows("approvals.jsonl") if a.get("approved_by")}
    if published == drop_bytes:
        uncleared = [b["id"] for b in drop_bills for f in (b.get("key_facts") or {}).get("facts", []) if key(b["id"], f.get("claim"), f.get("quote"), f.get("source")) not in ok]
        uncleared += [b["id"] for b in drop_bills for e in b.get("explanations") or [] if e.get("text") and key(b["id"], e["text"], None, "explanation") not in ok]
        return Check("Site: AI-written claims are shown only once cleared by the fact checker or a person", not uncleared,
                     f"uncleared claims shown in {sorted(set(uncleared))[:5]}" if uncleared else "all shown claims cleared; none held")
    try:
        shown = json.loads(published)
    except ValueError:
        return Check("Site: AI-written claims are shown only once cleared by the fact checker or a person", False, "published bills file unreadable")
    wrong, held = [], 0
    if [b["id"] for b in shown] != [b["id"] for b in drop_bills]:
        wrong.append("bill list differs")
    for b, d in zip(shown, drop_bills):
        if {k: v for k, v in b.items() if k not in ("key_facts", "explanations")} != {k: v for k, v in d.items() if k not in ("key_facts", "explanations")}:
            wrong.append(b["id"])
        want = [f for f in (d.get("key_facts") or {}).get("facts", []) if key(d["id"], f.get("claim"), f.get("quote"), f.get("source")) in ok]
        held += len((d.get("key_facts") or {}).get("facts", [])) - len(want)
        got = (b.get("key_facts") or {}).get("facts", [])
        if got != want or (bool(b.get("key_facts")) != bool(want)):
            wrong.append(b["id"])
        for e, de in zip(b.get("explanations") or [], d.get("explanations") or []):
            if de.get("text") and key(d["id"], de["text"], None, "explanation") not in ok:
                held += 1
                if e.get("text") or e.get("status") != "held":
                    wrong.append(b["id"])
            elif e != de:
                wrong.append(b["id"])
    return Check("Site: AI-written claims are shown only once cleared by the fact checker or a person", not wrong,
                 f"wrong in {sorted(set(wrong))[:5]}" if wrong else f"{held} held")


def site_join_checks(drop: dict, scored: set[str]) -> list[Check]:
    """Every id resolves, and every roll call's totals recount from the senators' positions."""
    who = {s["id"]: s for s in drop["senators"]}
    votes = {v["id"]: v for v in drop["votes"]}
    bills, noms = {b["id"] for b in drop["bills"]}, {n["id"] for n in drop["nominations"]}
    broken = [i for m in drop["positions"].values() for i in m if i not in who]
    broken += [i for i in who if i not in scored]
    broken += [v["bill"] for v in drop["votes"] if v["bill"] and v["bill"] not in bills]
    broken += [x for v in drop["votes"] for x in v["nominations"] if x not in noms]
    broken += [x for r in drop["bills"] + drop["nominations"] for x in r["votes"] if x not in votes]
    broken += [v for v in drop["positions"] if v not in votes] + [v for v in votes if v not in drop["positions"]]
    out = [Check("Site: every senator, vote, bill and nomination id joins", not broken, f"{len(broken)} broken, e.g. {broken[:3]}" if broken else f"{len(votes)} votes")]
    wrong = []
    letter = {"Democrat": "D", "Republican": "R", "Independent": "I"}
    names = {"yea": "Yea", "nay": "Nay", "present": "Present", "not_voting": "Not Voting"}
    for vid, v in votes.items():
        pos = drop["positions"].get(vid, {})
        if any(sum(1 for p in pos.values() if p == name) != v["counts"][key] for key, name in names.items()):
            wrong.append(vid)
            continue
        recount: dict[str, dict[str, int]] = {}
        for b, p in pos.items():
            if b not in who:
                continue
            party = letter.get(who[b]["party"], who[b]["party"])
            recount.setdefault(party, {})
            recount[party][p] = recount[party].get(p, 0) + 1
        if recount != v["by_party"]:
            wrong.append(vid)
    out.append(Check("Site: every roll call's counts recount from positions", not wrong, f"wrong {wrong[:5]}" if wrong else f"{len(votes)} roll calls"))
    return out


def _bill_archives(cfg: Config) -> dict:
    """Every bill-status archive on disk, opened directly (the snapshot itself is checked elsewhere)."""
    import zipfile as _zip
    zips = {"s": cfg.billflow_zip, "hr": cfg.billflow_house_zip, "sjres": cfg.billstatus_sjres_zip, "hjres": cfg.billstatus_hjres_zip,
            "sres": cfg.billstatus_sres_zip, "sconres": cfg.billstatus_sconres_zip, "hconres": cfg.billstatus_hconres_zip}
    return {k: _zip.ZipFile(p) for k, p in zips.items() if p.exists()}


def site_photo_checks(cfg: Config, core: dict, pages: dict) -> list[Check]:
    """Every senator's published photo is the saved official file, byte for byte, and a JPEG; a senator with
    no photo is one the photo record lists as unavailable. Reads data/photos directly, not through photos.py."""
    import hashlib as _h
    folder = cfg.ideology_dir.parent / "photos"
    record = json.loads((folder / "PHOTOS.json").read_text()) if (folder / "PHOTOS.json").exists() else {"photos": {}, "unavailable": {}}
    wrong, missing = [], []
    for s in core["senators"]:
        sid, path = s["id"], s.get("photo")
        if path is None:
            if sid not in record["unavailable"]:
                missing.append(sid)
            continue
        body = pages.get(path)
        entry = record["photos"].get(sid)
        if (path != f"photos/{sid}.jpg" or body is None or entry is None or body[:3] != b"\xff\xd8\xff"
                or _h.sha256(body).hexdigest() != entry["sha256"] or (folder / f"{sid}.jpg").read_bytes() != body):
            wrong.append(sid)
    extra = sorted(k for k in pages if k.startswith("photos/") and k[7:-4] not in record["photos"])
    shown = sum(1 for s in core["senators"] if s.get("photo"))
    return [Check("Site: every senator photo is the saved official file, or listed as unavailable", not wrong and not missing and not extra,
                  f"wrong {wrong[:5]} unlisted {missing[:5]} extra {extra[:3]}" if wrong or missing or extra else
                  f"{shown} photos; {len(core['senators']) - shown} listed as unavailable")]


# The owner's voting-history display policy (December 2026), held here independently of the builder:
# 1-99 recorded career votes -> red caution; 100-299 -> yellow caution; 300+ -> none. Display only.
POLICY_VERY_LIMITED_BELOW, POLICY_LIMITED_BELOW = 100, 300


def site_roster_checks(cfg: Config, core: dict) -> list[Check]:
    """Who the site calls a current senator, their term dates and the votes behind each position, re-read from the
    raw roster and Voteview member files (not through the builder)."""
    roster = {}
    for p in json.loads(cfg.roster_json.read_text()):
        if p["terms"][-1]["type"] == "sen":
            sen = [t for t in p["terms"] if t["type"] == "sen"]
            roster[p["id"]["bioguide"]] = (min(t["start"] for t in sen), sen[-1]["start"], sen[-1]["end"])
    by = {s["id"]: s for s in core["senators"]}
    seated = {i for i, s in by.items() if s["seated"]}
    wrong = sorted(i for i in roster if i not in by or (by[i]["since"], by[i]["term_start"], by[i]["term_end"]) != roster[i])
    out = [Check("Site: current senators and their terms match the roster", seated == set(roster) and not wrong and len(seated) <= 100,
                 f"seated but not on the roster {sorted(seated - set(roster))[:5]}; on the roster but not seated {sorted(set(roster) - seated)[:5]}; wrong dates {wrong[:5]}"
                 if seated != set(roster) or wrong else f"{len(seated)} seated senators")]
    votes: dict[str, list[int]] = {}
    with cfg.members_csv.open() as fh:
        for r in csv.DictReader(fh):
            if r["bioguide_id"] and (r.get("nominate_number_of_votes") or "").strip():
                v = votes.setdefault(r["bioguide_id"], [0, 0])
                v[0] += int(float(r["nominate_number_of_votes"]))
                if r["congress"] == str(cfg.congress) and r["chamber"] == "Senate":
                    v[1] += int(float(r["nominate_number_of_votes"]))
    policy = core["meta"].get("voting_history") == {"very_limited_below": POLICY_VERY_LIMITED_BELOW, "limited_below": POLICY_LIMITED_BELOW}
    want = lambda n: "very_limited" if 0 < n < POLICY_VERY_LIMITED_BELOW else "limited" if POLICY_VERY_LIMITED_BELOW <= n < POLICY_LIMITED_BELOW else None
    bad = [s["id"] for s in core["senators"] if s["position"] and (
        not s.get("votes") or [s["votes"]["career"], s["votes"]["congress"]] != votes.get(s["id"]) or s["votes"].get("caution") != want(votes[s["id"]][0]))]
    tiers = {t: sum(1 for s in core["senators"] if s.get("votes") and s["votes"].get("caution") == t) for t in ("very_limited", "limited")}
    out.append(Check("Site: votes behind each position and the voting-history cautions recounted", policy and not bad,
                     ("the published thresholds aren't the approved policy's; " if not policy else "") + (f"wrong {bad[:5]}" if bad else
                     f"{tiers['very_limited']} red (1-{POLICY_VERY_LIMITED_BELOW - 1} votes), {tiers['limited']} yellow ({POLICY_VERY_LIMITED_BELOW}-{POLICY_LIMITED_BELOW - 1})")))
    return out


def site_bill_detail_checks(cfg: Config, drop: dict, details: dict) -> list[Check]:
    """Each bill's sponsor, latest action and official summary re-read from its XML with regular
    expressions (separate code from the builder's parser), and compared with what the site publishes."""
    import html as _html
    opened = _bill_archives(cfg)
    flat = lambda t: re.sub(r"\s+", "", _html.unescape(re.sub(r"<[^>]+>", " ", t)))     # the words, ignoring spacing
    one = lambda pat, t: (m.group(1).strip() if (m := re.search(pat, t, re.S)) else "")
    wrong, missing, summarised, sponsored = [], [], 0, 0
    for b in drop["bills"]:
        z, n = opened.get(b["type"]), f"BILLSTATUS-{cfg.congress}{b['type']}{b['number']}.xml"
        got = details.get(b["id"], "absent")
        if z is None or n not in z.namelist():
            (missing if got is None else wrong).append(b["id"])
            continue
        if not got:
            wrong.append(b["id"])
            continue
        # the bill's own fields only: related bills and amendments carry their own sponsors and actions
        x = z.read(n).decode()
        for tag in ("amendments", "relatedBills", "actions", "committees", "cosponsors"):      # outermost first
            x = re.sub(rf"<{tag}>.*</{tag}>", "", x, flags=re.S)
        sp = one(r"<sponsors>\s*<item>(.*?)</item>", x)
        want_sp = (one(r"<bioguideId>(.*?)</bioguideId>", sp), one(r"<party>(.*?)</party>", sp)) if sp else None
        have_sp = (got["sponsor"]["id"], got["sponsor"]["party"]) if got["sponsor"] else None
        la = one(r"<latestAction>(.*?)</latestAction>", x)
        want_la = (one(r"<actionDate>(.*?)</actionDate>", la)[:10], _html.unescape(one(r"<text>(.*?)</text>", la))) if la else None
        have_la = (got["latest_action"]["date"], got["latest_action"]["text"]) if got["latest_action"] else None
        sums = re.findall(r"<summary>(.*?)</summary>", one(r"<summaries>(.*?)</summaries>", x), re.S)
        want_sum = None
        if sums:
            key = lambda t: (one(r"<actionDate>(.*?)</actionDate>", t), one(r"<updateDate>(.*?)</updateDate>", t), one(r"<versionCode>(.*?)</versionCode>", t))
            pick = max(sums, key=key)
            text = one(r"<text>(.*?)</text>", pick)
            text = one(r"<!\[CDATA\[(.*?)\]\]>", text) or _html.unescape(text)
            want_sum = (key(pick)[0][:10], flat(text))
        have_sum = (got["summary"]["date"], flat(" ".join(got["summary"]["paragraphs"]))) if got["summary"] else None
        titles = re.findall(r"<item>\s*<titleType>([^<]*)</titleType>.*?<title>([^<]*)</title>", one(r"<titles>(.*?)</titles>", x), re.S)
        if got.get("short_title") != next((_html.unescape(t).strip() for k, t in titles if "Short Title" in k and t.strip()), None):
            wrong.append(b["id"])
        party_ok = not got["sponsor"] or got["sponsor"]["party_name"] == {"D": "Democrat", "R": "Republican", "I": "Independent", "ID": "Independent"}.get(got["sponsor"]["party"])
        if want_sp != have_sp or want_la != have_la or want_sum != have_sum or not party_ok:
            wrong.append(b["id"])
        summarised += bool(have_sum)
        sponsored += bool(have_sp)
    extra = sorted(set(details) - {b["id"] for b in drop["bills"]})
    return [Check("Site: bill sponsors, summaries and latest actions re-read from each bill's XML", not wrong and not extra,
                  f"wrong {wrong[:5]} extra {extra[:3]}" if wrong or extra else
                  f"{sponsored} sponsors, {summarised} official summaries; {len(missing)} bills with no record available")]


def site_derived_checks(cfg: Config, raw: dict, drop: dict, derived: dict, extra: dict | None = None) -> list[Check]:
    """The split labels, policy areas and bill status, recounted from the raw files."""
    import html as _html
    import zipfile as _zip
    wrong = [v["id"] for v in drop["votes"] if derived["evidence"].get(v["id"]) != site_evidence(v) or derived["parties"].get(v["id"]) != site_majorities(v["by_party"])]
    out = [Check("Site: every evidence and party-majority label recounted", not wrong and len(derived["evidence"]) == len(drop["votes"]) + len(derived.get("supplement", [])), f"wrong {wrong[:5]}" if wrong else f"{sum(1 for x in derived['evidence'].values() if x == 'direct')} direct votes")]
    opened = _bill_archives(cfg)
    wrong = []
    for b in drop["bills"]:
        z, n = opened.get(b["type"]), f"BILLSTATUS-{cfg.congress}{b['type']}{b['number']}.xml"
        area = None
        if z is not None and n in z.namelist():
            m = re.search(r"<policyArea>\s*<name>([^<]+)</name>", z.read(n).decode())
            area = _html.unescape(m.group(1)).strip() if m else None
        if derived["policy_area"].get(b["id"], "missing") != area:
            wrong.append(b["id"])
    out.append(Check("Site: policy areas re-read from each bill's XML", not wrong, f"wrong {wrong[:5]}" if wrong else f"{sum(1 for x in derived['policy_area'].values() if x)} of {len(drop['bills'])} have one"))
    own = _eb_bill_outcomes(cfg, raw)
    newer = (extra or {"votes": []})["votes"]
    votes = {v["id"]: v for v in drop["votes"] + newer}
    wrong = []
    for b in drop["bills"]:
        st = derived["status"][b["id"]]
        last = max((votes[v] for v in b["votes"] + [n["id"] for n in newer if n["bill"] == b["id"]]), key=lambda v: (v["date"], v["session"], v["number"]), default=None)
        if (st["last_vote"], st["last_result"]) != ((last["id"], last["result"]) if last else (None, None)):
            wrong.append(b["id"])
        rec = own.get(b["id"].upper()) if b["type"] == "s" else None
        if rec and (st.get("passed_senate") != rec["passed"] or st.get("enacted") != rec["enacted"]):
            wrong.append(b["id"])
    out.append(Check("Site: bill status recounted from votes and XML", not wrong, f"wrong {wrong[:5]}" if wrong else f"{len(drop['bills'])} measures"))
    return out


def site_core_checks(cfg: Config, raw: dict, core: dict, bridge_status: str) -> list[Check]:
    """Senators and committees on the page against the raw files; every gated comparison still gated."""
    rows = {r["bioguide_id"]: r for r in raw["members"] if r["chamber"] == "Senate" and r["congress"] == str(cfg.congress)}
    roster, seated = _roster(cfg), raw["seated"]
    wrong = []
    for s in core["senators"]:
        p, row = s["position"], rows.get(s["id"])
        unscored = row is None or row["nominate_dim1"] in ("", None)
        if unscored or p is None:
            if unscored != (p is None):        # a score must be shown; no score must show no position
                wrong.append(s["id"])
        elif not _eb_close(p["v"], float(row["nominate_dim1"])) or p["p1"] != _eb_pos(p["v"], 1) or p["p0"] != _eb_pos(p["v"], 0):
            wrong.append(s["id"])
        if s["seated"] != (s["id"] in seated) or (s["seated"] and s["state"] != seated[s["id"]]):
            wrong.append(s["id"])
        if s["seated"] and {"Democrat": "D", "Republican": "R", "Independent": "I"}.get(roster[s["id"]]["party"]) != s["party"]:
            wrong.append(s["id"])
    missing = [b for b in seated if b not in {s["id"] for s in core["senators"]}]
    out = [Check("Site: every senator's position and party match the sources", not wrong and not missing, f"wrong {wrong[:5]} missing {missing[:5]}" if wrong or missing else f"{len(core['senators'])} senators")]

    data = json.loads(cfg.committees_json.read_text())
    flow = _eb_committee_flow(cfg)
    wrong, scores = [], {b: float(r["nominate_dim1"]) for b, r in rows.items() if r["nominate_dim1"] not in ("", None)}
    standing = [c for c in core["committees"] if not c.get("votes_only")]
    if {c["code"] for c in standing} != set(raw["committees"]):
        wrong.append("set of committees")
    for c in standing:
        # seated members only (methodology: "seated, scored members"); a departed senator can stay in the file for weeks
        ms = {m["bioguide"]: m for m in data[c["code"]] if m.get("bioguide") and m["bioguide"] in seated}
        got = {m["id"]: m for m in c["members"]}
        if set(got) != set(ms) or any(got[b]["title"] != ms[b].get("title") for b in got):
            wrong.append(c["code"])
        if not _eb_close(c["committee_median"]["v"], _eb_median([scores[b] for b in ms if b in scores])):
            wrong.append(c["code"])
        ref = sum(1 for f in flow.values() if f["flow"].get(c["code"], {}).get("referred"))
        rep = sum(1 for f in flow.values() if f["flow"].get(c["code"], {}).get("reported"))
        if (str(ref), str(rep)) != (str(c["referred"]), str(c["reported"])):
            wrong.append(c["code"])
    out.append(Check("Site: committee members, leaders, midpoints and bill counts", not wrong, f"wrong {wrong[:5]}" if wrong else f"{len(standing)} committees"))

    bad = []
    if bridge_status == "NONE":
        for s in core["senators"]:
            for key in ("state_on_senator_scale", "distance"):
                if s["public"] and (s["public"][key]["s"] != "NOT_AVAILABLE" or s["public"][key]["v"] is not None):
                    bad.append(s["id"])
        if core["senate"]["national"]["s"] != "NOT_AVAILABLE" or core["senate"]["gap"]["s"] != "NOT_AVAILABLE":
            bad.append("national")
    bad += [s["id"] for s in core["senators"] if s["public"] and ({"p0", "p1"} & set(s["public"]["state_public_estimate"]))]
    out.append(Check("Site: state and public comparisons stay unavailable", not bad, f"wrong {bad[:5]}" if bad else f"bridge {bridge_status}"))
    return out


def site_reconcile_checks(cfg: Config, raw: dict, drop: dict, core: dict) -> list[Check]:
    """The comparison with Voteview and every data date on the page, recounted from the raw files."""
    who = {r["icpsr"]: r["bioguide_id"] for r in raw["members"] if r["chamber"] == "Senate" and r["congress"] == str(cfg.congress)}
    with cfg.rollcalls_csv.open() as fh:
        rolls = {f"{r['congress']}-{r['session']}-{r['clerk_rollnumber']}": r for r in csv.DictReader(fh)}
    number = {r["rollnumber"]: k for k, r in rolls.items()}
    words = {"1": "Yea", "2": "Yea", "3": "Yea", "4": "Nay", "5": "Nay", "6": "Nay", "7": "Present", "8": "Present"}
    differ: dict[str, set] = {}
    total = 0
    with cfg.votes_csv.open() as fh:
        for r in csv.DictReader(fh):
            vote, sid = number.get(r["rollnumber"]), who.get(r["icpsr"])
            if vote in drop["positions"] and sid:
                total += 1
                if drop["positions"][vote].get(sid, "Not Voting") != words.get(r["cast_code"], "Not Voting"):
                    differ.setdefault(vote, set()).add(sid)
    rec = core["reconcile"]
    shown = {v: {x["id"] for x in xs} for v, xs in rec["positions"].items()}
    tallies = {v["id"]: {"yea": int(rolls[v["id"]]["yea_count"]), "nay": int(rolls[v["id"]]["nay_count"])} for v in drop["votes"]
               if v["id"] in rolls and (int(rolls[v["id"]]["yea_count"]), int(rolls[v["id"]]["nay_count"])) != (v["counts"]["yea"], v["counts"]["nay"])}
    ours = {v["id"] for v in drop["votes"]}
    newer = [r["date"] for k, r in rolls.items() if k not in ours]
    ok = shown == differ and rec["tallies"] == tallies and rec["positions_compared"] == total and rec["newer_count"] == len(newer)
    out = [Check("Site: every difference from Voteview is disclosed", ok, f"{len(differ)} differ of {total} senator votes; {len(newer)} newer roll calls")]
    snap = json.loads((cfg.raw_dir / "SNAPSHOT.json").read_text())
    today = snap["run_utc"][:10]
    checked = {s["name"]: s["checked_utc"][:10] for s in snap["sources"]}
    made = drop_made = json.loads((L_dir(cfg) / "MANIFEST.json").read_text())["generated_at"][:10]
    senate = json.loads((cfg.explain_raw_dir / "senate" / "PROVENANCE.json").read_text())
    pulled = max(r["checked_utc"] for r in senate["records"].values())[:10]
    want = {"Senator positions": checked["senator scores"], "Who is seated": checked["seated senators"], "State survey estimates": checked["state ideology"],
            "Floor votes, senator votes, bills and nominations": made, "Committee votes": drop_made, "Official Senate vote records (used for cross-checks)": pulled}
    rows = {r["label"]: r for r in core["dates"]["rows"]}
    bad = [k for k, d in want.items() if rows[k]["checked"] != d]
    bad += [k for k, r in rows.items() if r["status"] != ("Latest available" if r["checked"] >= today else "Older snapshot")]
    out.append(Check("Site: every data date and status matches its source", not bad and core["dates"]["snapshot"] == today, f"wrong {bad}" if bad else f"snapshot {today}"))
    return out


def site_supplement_checks(cfg: Config, raw: dict, drop: dict, extra: dict, derived: dict) -> list[Check]:
    """The provisional votes recounted from Voteview, and every difference's explanation."""
    who, party = {}, {}
    for r in raw["members"]:
        if r["chamber"] == "Senate" and r["congress"] == str(cfg.congress):
            who[r["icpsr"]] = r["bioguide_id"]
            party[r["bioguide_id"]] = {"100": "D", "200": "R"}.get(r["party_code"], "I")
    with cfg.rollcalls_csv.open() as fh:
        rolls = {f"{r['congress']}-{r['session']}-{r['clerk_rollnumber']}": r for r in csv.DictReader(fh)}
    ours = {v["id"] for v in drop["votes"]}
    want_ids = {k for k in rolls if k not in ours}
    by_number = {rolls[k]["rollnumber"]: k for k in want_ids}
    words = {"1": "Yea", "2": "Yea", "3": "Yea", "4": "Nay", "5": "Nay", "6": "Nay", "7": "Present", "8": "Present"}
    cast: dict[str, dict[str, str]] = {k: {} for k in want_ids}
    with cfg.votes_csv.open() as fh:
        for r in csv.DictReader(fh):
            if r["rollnumber"] in by_number and r["icpsr"] in who:
                cast[by_number[r["rollnumber"]]][who[r["icpsr"]]] = words.get(r["cast_code"], "Not Voting")
    wrong = [] if {v["id"] for v in extra["votes"]} == want_ids else ["set of votes"]
    for v in extra["votes"]:
        r, pos = rolls.get(v["id"]), cast.get(v["id"], {})
        recount: dict[str, dict[str, int]] = {}
        for sid, p in pos.items():
            recount.setdefault(party[sid], {}).setdefault(p, 0)
            recount[party[sid]][p] += 1
        if (not r or extra["positions"].get(v["id"]) != pos or v["by_party"] != recount or v["result"] != r["vote_result"]
                or (v["counts"]["yea"], v["counts"]["nay"]) != (int(r["yea_count"]), int(r["nay_count"]))
                or not v["provisional"] or v["meaning"] is not None or derived["evidence"].get(v["id"]) != "insufficient"):
            wrong.append(v["id"])
    out = [Check("Site: provisional votes recounted and marked", not wrong and sorted(derived["supplement"]) == sorted(want_ids), f"wrong {wrong[:5]}" if wrong else f"{len(want_ids)} votes")]
    return out


def site_difference_checks(core: dict, notes: dict) -> list[Check]:
    """A confirmed difference names an official source; anything else on the page says unresolved."""
    live = {(v, x["id"]) for v, xs in core["reconcile"]["positions"].items() for x in xs}
    known = {(n["vote"], n["senator"]) for n in notes["entries"]}
    bad = [str(k) for k in known - live]
    for v, xs in core["reconcile"]["positions"].items():
        for x in xs:
            if x["status"] == "confirmed":
                host = (x.get("source") or {}).get("url", "")
                if (v, x["id"]) not in known or not re.match(r"https://www\.(govinfo|congress|senate)\.gov/", host) or not x.get("explanation"):
                    bad.append(f"{v} {x['id']}")
            elif x["status"] != "unresolved" or (v, x["id"]) in {(n["vote"], n["senator"]) for n in notes["entries"] if n["status"] == "confirmed"}:
                bad.append(f"{v} {x['id']}")
    return [Check("Site: every vote difference is explained or marked unresolved", not bad, f"wrong {bad[:5]}" if bad else f"{sum(1 for xs in core['reconcile']['positions'].values() for x in xs if x['status'] == 'confirmed')} confirmed of {len(live)}")]


def L_dir(cfg: Config) -> Path:
    return sorted(p for p in (cfg.ideology_dir.parent / "legislative" / str(cfg.congress)).glob("*") if (p / "MANIFEST.json").exists())[-1]


def senate_record_checks(cfg: Config) -> list[Check]:
    """The stored official Senate records: unchanged since retrieval, and the ones the bindings name."""
    import hashlib as _h
    d = cfg.explain_raw_dir / "senate"
    prov = json.loads((d / "PROVENANCE.json").read_text())["records"]
    bad = [n for n, r in prov.items() if not (d / n).exists() or _h.sha256((d / n).read_bytes()).hexdigest() != r["sha256"]]
    named = []
    for f in sorted(cfg.bindings_dir.glob("vote_*.json")):
        got = json.loads(f.read_text())["vote"].get("senate_sha256")
        name = f.name.replace(".json", ".xml")
        if name in prov and got != prov[name]["sha256"]:
            named.append(f.name)
    index = json.loads((cfg.bindings_dir / "index.json").read_text())
    how = index.get("senate_records") or {}
    per_vote = [b.get("senate_record") for b in index.get("bound", [])]
    labelled = bool(how) and None not in per_vote and all(per_vote.count(k) == n for k, n in how.items()) and set(per_vote) <= {"retrieved", "stored copy", "unavailable"}
    return [Check("Pillar 1: every Senate record is labelled stored or retrieved", labelled, str(how)),
            Check("Pillar 1: stored Senate records unchanged", not bad, f"changed {bad[:5]}" if bad else f"{len(prov)} records"),
            Check("Pillar 1: bindings name the stored Senate records", not named, f"differ {named[:5]}" if named else "")]


SITE_BANNED = ("/100", "moderate", "centrist", "political center", "liberal bills", "conservative bills", "extreme", "biased", "alignment score", "% aligned")


def site_page_checks(drop: dict, page: str) -> list[Check]:
    """What the drop's rules require of the content, and wording the page must never carry."""
    bad = [b["id"] for b in drop["bills"] if b["key_facts"] and (not b["key_facts"].get("about") or any(
        not f.get("claim") or not f.get("quote") or not f.get("source") or f.get("side") not in ("passes", "fails", "change") for f in b["key_facts"]["facts"]))]
    out = [Check("Site: every bill fact has its label, quote and source", not bad, f"wrong {bad[:5]}" if bad else f"{sum(1 for b in drop['bills'] if b['key_facts'])} bills")]
    held = [b["id"] for b in drop["bills"] for e in b["explanations"] if e.get("status") not in ("verified", "approved") and e.get("text")]
    gate = 'e.status=="verified"||e.status=="approved"' in page and "Explanation coming soon" in page
    out.append(Check("Site: only verified explanations can be shown", not held and gate, f"held text in {held[:5]}" if held else ""))
    script_end = page.rfind('<script id="data"')
    shell = page[:script_end].lower() + page[page.find("</script>", script_end):].lower()
    found = [w for w in SITE_BANNED if w in shell]
    out.append(Check("Site: none of the banned wording on the page", not found, f"found {found}" if found else ""))
    return out


def record_page_totals(text: str, number: str) -> tuple[int, int] | None:
    """(yeas, nays) printed for one roll call on a Congressional Record page, or None if its heading isn't there.
    Reading stops at the next roll call's heading: a unanimous vote prints no NAYS line, and the next vote's
    count must never be taken for it."""
    at = re.search(rf"(?im)^\s*\[Rollcall vote No\.\s*{number}\b[^\]]*\]\s*$", text)
    if not at:
        return None
    tail = text[at.end():]
    following = re.search(r"(?im)^\s*\[Rollcall vote No\.", tail)
    tail = tail[:following.start()] if following else tail
    yeas = re.search(r"(?m)^\s*YEAS\s*-+\s*(\d+)\s*$", tail)
    nays = re.search(r"(?m)^\s*NAYS\s*-+\s*(\d+)\s*$", tail)
    return (int(yeas.group(1)) if yeas else 0, int(nays.group(1)) if nays and (not yeas or nays.start() > yeas.start()) else 0)


def site_record_checks(cfg: Config, raw: dict, core: dict, extra: dict, store: Path | None = None) -> list[Check]:
    """The Congressional Record comparison redone with separate code: stored lists against
    Voteview, every published status, and any saved page read by a separate parser."""
    import hashlib as _h
    base = store if store is not None else cfg.ideology_dir.parent / "legislative" / str(cfg.congress)
    rows = [json.loads(l) for l in (base / "record_votes.jsonl").read_text().splitlines() if l.strip()]
    notices = [json.loads(l) for l in (base / "record_changes.jsonl").read_text().splitlines() if l.strip()]
    latest = {r["id"]: r for r in rows}
    words = {"1": "Yea", "2": "Yea", "3": "Yea", "4": "Nay", "5": "Nay", "6": "Nay", "7": "Present", "8": "Present"}
    who = {r["icpsr"]: r["bioguide_id"] for r in raw["members"] if r["chamber"] == "Senate" and r["congress"] == str(cfg.congress)}
    with cfg.rollcalls_csv.open() as fh:
        rolls = {f"{r['congress']}-{r['session']}-{r['clerk_rollnumber']}": r for r in csv.DictReader(fh)}
    number = {r["rollnumber"]: k for k, r in rolls.items()}
    cast: dict[str, dict[str, str]] = {k: {} for k in rolls}
    with cfg.votes_csv.open() as fh:
        for r in csv.DictReader(fh):
            if r["rollnumber"] in number and r["icpsr"] in who:
                cast[number[r["rollnumber"]]][who[r["icpsr"]]] = words.get(r["cast_code"], "Not Voting")
    corrected: dict[str, dict[str, str]] = {}
    for n in notices:
        if not n.get("unread") and n.get("senator") and n.get("granted"):
            corrected.setdefault(n["id"], {})[n["senator"]] = n["to"]
    status, malformed = {}, []
    for vote, roll in rolls.items():
        rec = latest.get(vote)
        if rec is None or not rec["complete"] or rec["unknown"]:
            status[vote] = "pending"
            continue
        printed: dict[str, str] = {}
        for position in ("Yea", "Nay", "Present", "Not Voting"):
            for sid in rec.get(position, []):
                if sid in printed:
                    malformed.append(vote)
                printed[sid] = position
        said = rec["announced"]
        if said and (said["yea"], said["nay"]) != (len(rec["Yea"]), len(rec["Nay"])):
            malformed.append(vote)
        if not rec["url"].startswith("https://www.govinfo.gov/content/pkg/CREC-") or len(rec["sha256"]) != 64:
            malformed.append(vote)
        mine = cast[vote]
        final = {**printed, **corrected.get(vote, {})}
        gap = {s for s in set(printed) | set(mine) if printed.get(s, "Not Voting") != mine.get(s, "Not Voting")}
        gap2 = {s for s in set(final) | set(mine) if final.get(s, "Not Voting") != mine.get(s, "Not Voting")}
        same = (len(rec["Yea"]), len(rec["Nay"])) == (int(roll["yea_count"]), int(roll["nay_count"]))
        status[vote] = "verified" if same and (not gap or not gap2 or gap2 <= set(corrected.get(vote, {}))) else "conflict"
    tally = {s: sum(1 for x in status.values() if x == s) for s in ("verified", "conflict", "pending")}
    shown = core["record"]
    wrong = sorted(v["id"] for v in extra["votes"] if v["official_record"]["status"] != status[v["id"]])
    ok = (not malformed and tally == shown["counts"] and shown["total"] == len(rolls) and not wrong
          and shown["conflicts"] == sorted(k for k, x in status.items() if x == "conflict") and shown["pending"] == sorted(k for k, x in status.items() if x == "pending"))
    out = [Check("Site: Congressional Record comparison recounted", ok, f"{tally}; malformed {malformed[:5]}; wrong {wrong[:5]}" if not ok else f"{tally}")]
    read, bad = 0, []
    for vote, rec in latest.items():
        path = cfg.raw_dir / "congressional_record" / rec["issue"] / f"{rec['granule']}.htm"
        if not path.exists():
            continue
        body = path.read_bytes()
        if _h.sha256(body).hexdigest() != rec["sha256"]:
            continue                                  # a page saved before a later correction; its own line covers it
        read += 1
        totals = record_page_totals(body.decode("utf-8", "replace").replace("&#x27;", "'"), vote.split("-")[2])
        if totals != (len(rec["Yea"]), len(rec["Nay"])):
            bad.append(vote)
    out.append(Check("Site: saved Congressional Record pages re-read separately", not bad, f"disagree {bad[:5]}" if bad else f"{read} pages' vote totals"))
    return out


def site_financial_checks(cfg: Config, pages: dict) -> list[Check]:
    """Separately confirm that published ranges and holdings equal the saved attributed source snapshot."""
    path = cfg.ideology_dir.parent / "financials" / "senate.json"
    try:
        saved = json.loads(path.read_text())
        published = json.loads(pages["data/financials.json"])
        rows = saved["entries"]
        bad = []
        for sid, r in rows.items():
            if not re.fullmatch(r"[A-Z][0-9]{6}", sid):
                bad.append(sid)
                continue
            if (r.get("profile_url") != f"https://senatefiles.org/senator/{sid}"
                or r.get("source_url") != "https://efdsearch.senate.gov/search/"
                or not isinstance(r.get("year"), int) or r["year"] < 2012
                or not isinstance(r.get("net_worth"), str)
                or "$" not in r["net_worth"] or len(r["net_worth"]) > 80):
                bad.append(sid)
            for holding in r.get("stocks", []) + r.get("other_holdings", []) + r.get("largest", []):
                if not all(isinstance(holding.get(k), str) and holding.get(k) for k in ("name", "kind", "owner", "range")):
                    bad.append(sid)
        ok = (saved.get("schema") == "civicalign.senate_financials/1"
              and saved == published and not bad
              and 'worthCard(s,FIN)' in pages["civicalign.html"].decode())
        return [Check("Site: financial disclosures sourced and published unchanged", ok,
                      f"incorrect {bad[:5]}" if bad else f"{len(rows)} disclosed profiles")]
    except (ValueError, KeyError, TypeError, OSError) as e:
        return [Check("Site: financial disclosures sourced and published unchanged", False, str(e)[:180])]


REFERENCE_HOSTS = ("https://www.govinfo.gov/", "https://bioguide.congress.gov/", "http://www.wikidata.org/entity/", "https://www.wikidata.org/entity/",
                   "https://www.senate.gov/states/", "https://www.dgraham.senate.gov/")


def site_reference_checks(cfg: Config, core: dict) -> list[Check]:
    """Backgrounds and committee jurisdictions: the page carries the reference files unchanged, every background fact
    names its source and links an official or open record, and only the 16 standing committees have a jurisdiction."""
    ref = cfg.ideology_dir.parent / "reference"
    try:
        bios = json.loads((ref / "senator_bios.json").read_text())
        jur = json.loads((ref / "committee_jurisdiction.json").read_text())
    except (OSError, ValueError) as e:
        return [Check("Site: backgrounds and committee jurisdictions read from their reference files", False, str(e)[:180])]
    sen = {s["id"]: s for s in core["senators"]}
    com = {c["code"]: c for c in core["committees"]}
    wrong = [i for i, s in sen.items() if s.get("bio") != bios.get(i)]
    loose = [i for i, b in bios.items() for f in b["facts"]
             if not (f.get("text") and f.get("source") and str(f.get("url", "")).startswith(REFERENCE_HOSTS))]
    unknown = sorted(set(bios) - set(sen))
    out = [Check("Site: every background equals the reference file, and every fact names its source", not wrong and not loose and not unknown,
                 f"differ {wrong[:5]}; unsourced {loose[:5]}; not on the site {unknown[:5]}" if wrong or loose or unknown
                 else f"{sum(1 for s in sen.values() if s.get('bio'))} of {len(sen)} senators have a background; {sum(len(b['facts']) for b in bios.values())} facts")]
    standing = sorted(c for c in com if c.startswith("SS"))
    jwrong = [c for c in com if com[c].get("jurisdiction") != jur.get(c)]
    jbad = [c for c, e in jur.items() if not (e.get("source", {}).get("url", "").startswith("https://www.rules.senate.gov/")
                                               and (e.get("subjects") or e.get("intro")) and (e.get("summary") or {}).get("approved"))]
    out.append(Check("Site: what each committee handles is Rule XXV as filed, for exactly the 16 standing committees",
                     sorted(jur) == standing and len(standing) == 16 and not jwrong and not jbad,
                     f"file {sorted(jur)[:3]}..; site standing {len(standing)}; differ {jwrong[:5]}; incomplete {jbad[:5]}" if jwrong or jbad or sorted(jur) != standing
                     else f"{len(jur)} committees, {sum(len(e['subjects']) for e in jur.values())} subjects"))
    return out


def site_checks(cfg: Config = DEFAULT, page_dir: Path | None = None) -> list[Check]:
    from .. import build_site as BS
    from .. import legislative as L
    from ..ideology import bridge as BR
    try:
        pages = BS.build(cfg)
    except Exception as e:                      # a build refusal is itself a failed check
        return [Check("Site: the site builds", False, f"build refused: {e}")]
    drop_dir = L.latest_dir(cfg)
    drop = {n: json.loads((drop_dir / f"{n}.json").read_text()) for n in ("senators", "votes", "positions", "bills", "nominations")}
    raw = eb_raw(cfg)
    page = pages[BS.PAGE].decode()
    core = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', page, re.S).group(1))
    derived = json.loads(pages["data/derived.json"])
    scored = {r["bioguide_id"] for r in raw["members"] if r["chamber"] == "Senate" and r["congress"] == str(cfg.congress)}
    extra = json.loads(pages["data/supplement.json"])
    notes = json.loads((drop_dir.parent.parent / "vote_differences.json").read_text())
    out = site_drop_checks(drop_dir, pages) + site_join_checks(drop, scored) + site_derived_checks(cfg, raw, drop, derived, extra)
    out += site_supplement_checks(cfg, raw, drop, extra, derived) + site_difference_checks(core, notes)
    out += site_bill_detail_checks(cfg, drop, json.loads(pages["data/bill_details.json"]))
    out += site_photo_checks(cfg, core, pages)
    out += site_roster_checks(cfg, core)
    out += site_financial_checks(cfg, pages) + site_reference_checks(cfg, core)
    out += site_core_checks(cfg, raw, core, BR.active(cfg)["status"]) + site_page_checks(drop, page) + site_reconcile_checks(cfg, raw, drop, core) + site_record_checks(cfg, raw, core, extra)
    where = page_dir if page_dir is not None else DEMO
    if page_dir is None or (where / BS.PAGE).exists():
        stale = [n for n, b in pages.items() if not (where / n).exists() or (where / n).read_bytes() != b]
        out.append(Check("Site: published site is the builder's output", not stale, f"stale {stale}" if stale else ""))
    return out


# ==== Pillar 1 (Engine A): unchanged ==========================================================

def _binding_checks(cfg: Config, roster: dict, scores: dict[str, float]) -> list[Check]:
    """Re-derive every tracked binding from the cached first-party files with
    separate code. Bindings that could not be verified by the runner are
    reported, not failed; a binding the runner marked VERIFIED or eligible that
    this code cannot reproduce fails."""
    import hashlib
    from ..explain import binding as B
    from ..sources.senate_votes import parse_senate_vote
    from ..sources import billstatus
    out: list[Check] = []
    bdir = cfg.bindings_dir
    files = sorted(bdir.glob("vote_*.json")) if bdir.exists() else []
    if not files:
        out.append(Check("Pillar 1 bindings present", True, "none yet"))
        return out
    vv = {}
    with cfg.rollcalls_csv.open() as fh:
        for row in csv.DictReader(fh):
            if row["chamber"] == "Senate" and row["congress"] == str(cfg.congress):
                vv[(int(row["session"]), int(row["clerk_rollnumber"]))] = row
    bills = billstatus.load_records(cfg.billflow_zip, cfg.billflow_house_zip, cfg.billstatus_sjres_zip, cfg.billstatus_hjres_zip)
    raw = cfg.explain_raw_dir
    manifest = json.loads((raw / "MANIFEST.json").read_text()) if (raw / "MANIFEST.json").exists() else {}
    problems, checked, eligible, unverifiable = [], 0, 0, 0
    kinds = {}
    for f in files:
        b = json.loads(f.read_text()); v = b["vote"]; checked += 1
        key = (v["session"], v["clerk_number"]); row = vv.get(key)
        if row is None:
            problems.append(f"{f.name}: no Voteview row"); continue
        # classification from the official question alone must agree with the stored base kind
        q = row["vote_question"].strip(); base = B.QUESTION_KINDS.get(q, B.OTHER)
        stored = b["classification"]["kind"]
        if not (stored == base or (base == B.PASSAGE and stored == B.PASSAGE_AS_AMENDED) or stored == B.OTHER):
            problems.append(f"{f.name}: kind {stored} not derivable from {q!r}")
        if b["classification"]["summary_eligible"] and stored not in B.SUPPORTED_KINDS:
            problems.append(f"{f.name}: eligible but kind {stored} unsupported")
        kinds[stored] = kinds.get(stored, 0) + 1
        senate_path = raw / f"senate/vote_{v['congress']}_{v['session']}_{v['clerk_number']:05d}.xml"
        if b["verification"]["status"] in ("UNAVAILABLE",):
            unverifiable += 1; continue
        if not senate_path.exists():
            problems.append(f"{f.name}: Senate XML not cached"); continue
        data = senate_path.read_bytes()
        if v["senate_sha256"] and hashlib.sha256(data).hexdigest() != v["senate_sha256"]:
            problems.append(f"{f.name}: Senate XML hash changed since binding")
        s = parse_senate_vote(senate_path)
        if (s.congress, s.session, s.number) != (v["congress"], v["session"], v["clerk_number"]) or s.date != row["date"] \
                or (s.yeas, s.nays) != (int(row["yea_count"]), int(row["nay_count"])) or s.question != q:
            problems.append(f"{f.name}: Senate record disagrees with Voteview on identity/date/tallies/question")
        if stored == B.PASSAGE_AS_AMENDED and not s.as_amended:
            problems.append(f"{f.name}: PASSAGE_AS_AMENDED but Senate title lacks 'As Amended'")
        measure = "".join(ch for ch in row["bill_number"].upper() if ch.isalnum())
        if measure and s.measure != measure:
            problems.append(f"{f.name}: measure {s.measure!r} vs Voteview {measure!r}")
        if b["object"]["id"] and b["object"]["id"] != measure:
            problems.append(f"{f.name}: object id {b['object']['id']} vs {measure}")
        bill = bills.get(measure)
        ver = b["verification"]["status"]
        if ver == "VERIFIED":
            if bill is None:
                problems.append(f"{f.name}: VERIFIED without a bill-status record")
            else:
                linked = any(rv.chamber == "Senate" and rv.number == v["clerk_number"] for a in bill.actions for rv in a.recorded_votes)
                if not linked:
                    problems.append(f"{f.name}: VERIFIED but bill status has no recorded-vote link to vote {v['clerk_number']}")
                if bill.sha256 != b["object"]["billstatus_sha256"]:
                    problems.append(f"{f.name}: bill-status hash changed since binding")
        tb = b["text_binding"]
        if tb["status"] == "TEXT_BOUND":
            if bill is None:
                problems.append(f"{f.name}: TEXT_BOUND without a bill record")
            else:
                match = [tv for tv in bill.text_versions if tv.url == tb["govinfo_url"]]
                if len(match) != 1:
                    problems.append(f"{f.name}: selected text URL not in the bill's text versions")
                elif tb["version_code"] in B.NEVER or match[0].code in B.NEVER:
                    problems.append(f"{f.name}: an enrolled/public-law text was selected")
                elif match[0].date and match[0].date > row["date"] and (
                        __import__("datetime").date.fromisoformat(match[0].date) - __import__("datetime").date.fromisoformat(row["date"])).days > 3:
                    problems.append(f"{f.name}: selected text dated more than 3 days after the vote")
                elif B.select_text(stored, bill, row["date"]).version != match[0]:
                    problems.append(f"{f.name}: selection rule does not reproduce the stored version")
                tpath = raw / f"text/{tb['govinfo_url'].rsplit('/', 1)[-1]}"
                if not tpath.exists():
                    problems.append(f"{f.name}: selected text not cached")
                elif hashlib.sha256(tpath.read_bytes()).hexdigest() != tb["sha256"]:
                    problems.append(f"{f.name}: text hash changed since binding")
                elif B.stage_matches(tb["version_code"], tpath.read_bytes()[:4000]) is False:
                    problems.append(f"{f.name}: cached text's bill-stage does not match the selected version")
        if b["classification"]["summary_eligible"]:
            eligible += 1
            if ver != "VERIFIED" or tb["status"] != "TEXT_BOUND":
                problems.append(f"{f.name}: eligible without VERIFIED + TEXT_BOUND")
        cra = b["cra"]
        if bill is not None and b["object"]["type"] == "joint_resolution":
            own = B.cra_from_title(bill.title)
            if (own.is_cra, own.agency, own.rule_title) != (cra["is_cra"], cra["agency"], cra["rule_title"]):
                problems.append(f"{f.name}: CRA fields differ from the official title")
        if cra["is_cra"] and cra["underlying_rule_source"] is None:
            for k in ("rule_summary", "rule_effects", "if_succeeds", "if_fails"):
                if k in b:
                    problems.append(f"{f.name}: underlying-rule description without an underlying-rule source")
        for k in ("decision", "if_succeeds", "if_fails", "summary"):
            if k in b:
                problems.append(f"{f.name}: generated field {k!r} present in a Stage 2 binding")
        exp = _expected_next_step(b, bill, s, row)
        got = b["receipt"]
        have = (got["next_step"]["case"], got["vote_result"]["outcome"], got["vote_result"]["statement"], got["next_step"]["actual"], got["next_step"]["hypothetical"])
        if have != exp:
            problems.append(f"{f.name}: vote result / next step {have} does not reproduce {exp}")
        if got["vote_result"]["outcome"] == "REJECTED" and any(w in (got["next_step"]["actual"] or "") for w in ("next goes", "presentment", "must agree")):
            problems.append(f"{f.name}: a failed vote is described as advancing")
        if b["object"]["id"] and b["object"]["id"][0] == "S" and "back to the House" in json.dumps(got):
            problems.append(f"{f.name}: a Senate-origin measure is said to go back to the House")
        for rec in b["history"]:
            if rec.get("vote", {}).get("clerk_number") != v["clerk_number"]:
                problems.append(f"{f.name}: history entry for a different vote")
    out.append(Check("Pillar 1 bindings re-derived from cached first-party files", not problems,
                     f"{checked} bindings, {eligible} eligible, {unverifiable} unverifiable; kinds {kinds}" + (f"; problems {problems[:6]}" if problems else "")))
    return out


def _expected_next_step(b: dict, bill, s, row: dict) -> tuple:
    """Separate code for the receipt's actual result and next step, from the raw
    records: the measure number, the bill status (origin, House passage, this
    vote's action), the Senate's own record (title, result) and Voteview's tally.
    Returns (case, outcome, result statement, actual, hypothetical)."""
    import re as _re
    mid = b["object"]["id"] or ""
    prefix = _re.sub(r"\d", "", mid)
    noun = {"S": "bill", "HR": "bill", "SJRES": "joint resolution", "HJRES": "joint resolution"}.get(prefix)
    origin = {"S": "Senate", "SJRES": "Senate", "HR": "House", "HJRES": "House"}.get(prefix)
    last = row["vote_result"].strip().lower().split()[-1] if row["vote_result"].strip() else ""
    y, n, req = int(row["yea_count"]), int(row["nay_count"]), row["majority_requirement"]
    outcome = "PASSED" if last in ("passed",) or row["vote_result"].strip().lower().endswith("agreed to") and "not agreed" not in row["vote_result"].lower() \
        else "REJECTED" if last in ("defeated", "rejected", "failed") or "not agreed to" in row["vote_result"].lower() else None
    fits = {("1/2", "PASSED"): y >= n, ("1/2", "REJECTED"): y <= n, ("3/5", "PASSED"): 5 * y >= 3 * (y + n), ("3/5", "REJECTED"): y < 60,
            ("2/3", "PASSED"): 3 * y >= 2 * (y + n), ("2/3", "REJECTED"): 3 * y < 2 * (y + n)}.get((req, outcome), False)
    if b["classification"]["kind"] not in ("PASSAGE", "PASSAGE_AS_AMENDED", "JOINT_RESOLUTION_PASSAGE") or noun is None or bill is None \
            or bill.origin_chamber != origin or outcome is None or not fits:
        return ("UNDETERMINED", outcome if fits else None, None, None, None)
    if noun == "joint resolution" and "proposing an amendment to the constitution" in (bill.title or "").lower():
        return ("UNSUPPORTED_CONSTITUTIONAL_AMENDMENT", outcome, None, None, None)
    this_action = next((a.text for a in bill.actions for rv in a.recorded_votes if rv.chamber == "Senate" and rv.number == b["vote"]["clerk_number"] and a.date == row["date"]), "")
    changed = b["classification"]["kind"] == "PASSAGE_AS_AMENDED" or s.title.strip().endswith("As Amended") \
        or "with an amendment" in this_action.lower() or "with amendments" in this_action.lower() or b["text_binding"]["version_code"] == "eas"
    pres = "proceed to presentment to the President"
    if origin == "Senate":
        case, yes, act = "SENATE_ORIGIN", f"The Senate passed the {noun}.", f"The Senate passed the {noun}. It next goes to the House."
        hyp = f"If the Senate had passed it, the {noun} would next have gone to the House."
    elif not any(a.text.startswith("Passed/agreed to in House") and a.date and a.date <= row["date"] for a in bill.actions):
        return ("UNDETERMINED", outcome, None, None, None)
    elif changed:
        case, yes = "HOUSE_ORIGIN_AMENDED", f"The Senate passed an amended version of the {noun}."
        act = f"The Senate passed an amended version. The House must agree to the Senate changes before the measure can {pres}."
        hyp = f"If the Senate had passed it, the House would have had to agree to the Senate changes before the measure could {pres}."
    else:
        case, yes = "HOUSE_ORIGIN_SAME_TEXT", f"The Senate passed the House-passed text of the {noun}."
        act = f"The Senate passed the House-passed text. Because both chambers have approved the same text, it can {pres}."
        hyp = "If the Senate had passed it, both chambers would have approved the same text and it could have proceeded to presentment to the President."
    if outcome == "PASSED":
        return (case, outcome, yes, act, None)
    no = f"The {noun} did not pass the Senate in this vote."
    return (case, outcome, no, no, hyp)


_NEEDS_CONTENT = {"AMENDED_TARGET", "REPLACED_TEXT", "DEFINITION_REQUIRED", "CROSS_REFERENCE_REQUIRED", "SUPPORTING_CONTEXT"}


def _own_start(xml: bytes, ident: str) -> tuple[int, bytes] | None:
    """Start offset and tag name of the element carrying identifier=ident."""
    for idv in (ident, ident.replace("-", "\u2013")):
        at = xml.find(b'identifier="' + idv.encode("utf8") + b'"')
        if at >= 0:
            lt = xml.rfind(b"<", 0, at)
            name = xml[lt + 1:at].split()[0]
            return lt, name
    return None


def _own_node(sec: bytes, ident: str) -> bytes | None:
    """A node cut from a section by counting its own open and close tags."""
    st = _own_start(sec, ident)
    if st is None:
        return None
    start, name = st
    depth, i = 0, start
    while True:
        o = sec.find(b"<" + name, i); c = sec.find(b"</" + name + b">", i)
        if c < 0:
            return None
        if 0 <= o < c and sec[o + 1 + len(name):o + 2 + len(name)] in (b" ", b">"):
            depth += 1; i = o + 1
        else:
            depth -= 1; i = c + 1
            if depth == 0:
                return sec[start:c + len(name) + 3]


def _own_lead_in(sec: bytes, ident: str) -> bytes | None:
    """A provision's bytes up to its first child provision (children's
    identifiers extend the parent's with a slash)."""
    st = _own_start(sec, ident)
    if st is None:
        return None
    child = sec.find(b'identifier="' + ident.encode("utf8") + b"/", st[0])
    el = _own_node(sec, ident) if st[1] != b"section" else sec
    if el is None:
        return None
    return sec[st[0]:sec.rfind(b"<", 0, child)] if 0 <= child < st[0] + len(el) else el


def _own_metrics(pk: dict) -> dict:
    law = pk["existing_law_context"]
    cons = (pk.get("cra_context") or {}).get("statutory_consequence_source")
    summ = len(pk["official_summary"].get("content") or "")
    ctx = sum(len(e["content"]) for e in law) + sum(len(h["content"]) for e in law for h in e.get("hierarchy", [])) + (len(cons["content"]) if cons else 0)
    vt = len(pk["voted_text"]["content"])
    return {"voted_text_chars": vt, "context_chars": ctx, "official_summary_chars": summ, "total_source_chars": vt + ctx + summ,
            "source_count": 1 + len(law) + (1 if cons else 0) + (1 if summ else 0),
            "included_context_fragment_count": len(law) + (1 if cons else 0),
            "hierarchy_fragment_count": sum(len(e.get("hierarchy", [])) for e in law),
            "tracked_reference_count": len(pk.get("tracked_references", [])) + len(pk["cited_public_laws_not_included"])}


def _own_group(content: str) -> list[tuple[str, tuple]] | None:
    """'1231(a), or 1357' -> [('1231', ('a',)), ('1357', ())], or None if any
    piece is outside the narrow grammar (dashes, ranges, words)."""
    import re as _re
    pieces = [p for p in _re.split(r",\s+or\s+|,\s+and\s+|\s+or\s+|\s+and\s+|,\s+", content)]
    out = []
    for p in pieces:
        m = _re.fullmatch(r"(\d+[a-z]{0,3})((?:\([0-9A-Za-z]{1,4}\))*)", p)
        if not m:
            return None
        out.append((m.group(1), tuple(_re.findall(r"\(([0-9A-Za-z]+)\)", m.group(2)))))
    return out


def _close(text: str, start: int) -> int | None:
    """Index of the ")" closing a parenthetical whose content starts at `start`."""
    depth = 1
    for i in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return i
    return None


def _fallback_problems(name: str, root, parent, c: dict, b: dict) -> list[str]:
    """Separate reading of the two fallback forms: a whole parenthetical
    "(T U.S.C. A, B(x), or C)" in untagged text, and a tagged citation whose
    parenthetical list continues untagged. The recovered set must equal the
    recorded fallback citations, each tied to the voted text's hash."""
    import re as _re
    own = set()
    for el in root.iter():
        chunks = [] if el.tag == "external-xref" else [el.text or ""]
        chunks += [el.tail or ""] if parent.get(el) is not None and el.tag != "external-xref" else []
        for chunk in chunks:
            for m in _re.finditer(r"\((\d{1,2}) U\.S\.C\. ", chunk):
                end = _close(chunk, m.start() + 1)
                group = _own_group(chunk[m.end():end]) if end is not None else None
                for sec, pins in group or []:
                    own.add((f"usc/{m.group(1)}/{sec}", pins, "R1", chunk[m.start():end + 1]))
        if el.tag == "external-xref" and el.get("legal-doc") == "usc":
            shown = " ".join("".join(el.itertext()).split())
            head = _re.fullmatch(r"(\d{1,2}) U\.S\.C\. [0-9A-Za-z]+(?:\([0-9A-Za-z]+\))*", shown)
            prev = parent[el]
            kids = list(prev)
            i = kids.index(el)
            preceding = (kids[i - 1].tail if i else prev.text) or ""
            tail = el.tail or ""
            end = _close(tail, 0)
            lead = _re.match(r"(?:,\s+or\s+|,\s+and\s+|\s+or\s+|\s+and\s+|,\s+)", tail)
            if head and preceding.rstrip().endswith("(") and end is not None and lead:
                group = _own_group(tail[lead.end():end])
                if group and el.get("parsable-cite", "").split("/")[1:2] == [head.group(1)]:
                    for sec, pins in group:
                        own.add((f"usc/{head.group(1)}/{sec}", pins, "R2", "(" + shown + tail[:end + 1]))
    recorded = {(r["cite"], tuple(r["pinpoint"]), r["rule"][:2], r["source_fragment"]) for r in c["references"] if r.get("source") == "fallback_explicit_usc"}
    out = []
    if own != recorded:
        out.append(f"{name}: fallback citations {sorted(recorded ^ own)[:4]} do not reproduce")
    for r in c["references"]:
        if r.get("source") == "fallback_explicit_usc" and r["source_sha256"] != b["text_binding"]["sha256"]:
            out.append(f"{name}: fallback citation {r['text']} not tied to the voted text's hash")
    for g in c.get("citation_gaps", []):
        found = {r["text"] for r in c["references"] if r.get("source") == "fallback_explicit_usc" and r["location"] == g["location"]}
        if g["resolved"] and not (g["untagged_provisions"] and set(g["untagged_provisions"]) <= found):
            out.append(f"{name}: resolved group {g['text']!r} does not account for each untagged provision")
    return out


def _relevance_problems(name: str, c: dict, b: dict, text_path) -> list[str]:
    """Separate checks of the relevance rules against the voted XML: an 'et seq.'
    or whole-law citation is never given content; a citation under a header that
    says 'defin…' is DEFINITION_REQUIRED; a pinpoint in the citation's visible
    text is the node selected; every untagged 'U.S.C.' citation is recorded as a
    gap; a READY non-CRA record has no gap in a location that needs content."""
    import io as _io, re as _re, xml.etree.ElementTree as _ET
    out = []
    if text_path is None or not c["references"] and not c.get("citation_gaps"):
        return out
    root = _ET.parse(_io.BytesIO(text_path.read_bytes())).getroot()
    parent = {ch: p for p in root.iter() for ch in p}
    xrefs = list(root.iter("external-xref"))
    structured = [r for r in c["references"] if r.get("source", "structured_xref") == "structured_xref"]
    if len(xrefs) != len(structured):
        return [f"{name}: {len(xrefs)} citations in the XML, {len(structured)} recorded"]
    out += _fallback_problems(name, root, parent, c, b)
    sel = c["selection"] or {}
    for x, r in zip(xrefs, structured):
        shown = " ".join("".join(x.itertext()).split())
        if shown != r["text"] or x.get("parsable-cite", "") != r["cite"]:
            out.append(f"{name}: citation {shown!r} recorded as {r['text']!r}"); continue
        anc, p = [], parent.get(x)
        while p is not None:
            anc.append(p); p = parent.get(p)
        quoted = any(a.tag in ("quoted-block", "quote") for a in anc)
        in_def = any(a.find("header") is not None and _re.search(r"defin", "".join(a.find("header").itertext()), _re.I) for a in anc)
        if r["legal_doc"] == "usc" and _re.search(r"et\.?\s*seq", shown) and r["relationship"] not in ("CROSS_REFERENCE_ONLY", "AMENDED_TARGET", "REPLACED_TEXT"):
            out.append(f"{name}: {shown!r} cites a whole Act but is {r['relationship']}")
        if in_def and not quoted and r["relationship"] not in ("DEFINITION_REQUIRED", "AMENDED_TARGET", "REPLACED_TEXT", "CROSS_REFERENCE_ONLY"):
            out.append(f"{name}: {shown!r} sits in a definition but is {r['relationship']}")
        m = _re.match(r"^(\d+[a-zA-Z]?) U\.S\.C\. ([0-9A-Za-z\-\u2013.]+?)((?:\([0-9A-Za-z]+\))+)$", shown)
        if r["legal_doc"] == "usc" and m and r["relationship"] in _NEEDS_CONTENT:
            node = f"/us/usc/t{m.group(1)}/s{m.group(2)}" + "".join("/" + q for q in _re.findall(r"\(([0-9A-Za-z]+)\)", m.group(3)))
            covered = [k for k in sel.get("required", []) if node == k or node.startswith(k + "/")]
            if not covered and sel.get("status") == "ok" and not b["cra"]["is_cra"]:
                out.append(f"{name}: pinpoint {node} is not among the selected provisions")
    # untagged citations: own scan of text outside external-xref
    own_gaps = 0
    for el in root.iter():
        for chunk in ([] if el.tag == "external-xref" else [el.text]) + ([el.tail] if parent.get(el) is not None else []):
            own_gaps += len(_re.findall(r"\d+[a-zA-Z]?\s+U\.S\.C\.\s+[0-9A-Za-z]", chunk or ""))
        if el.tag == "external-xref" and el.get("legal-doc") == "usc":
            own_gaps += bool(_re.match(r"^(?:,\s*|,?\s+or\s+|,?\s+and\s+)[0-9][^\s,;)]*(?=[\s,;)]|$)(?!\s+U\.S\.C\.)", el.tail or ""))
            shown = " ".join("".join(el.itertext()).split()); sec = (el.get("parsable-cite", "").split("/") + ["", "", ""])[2]
            pat = r"^(?:\d+[a-zA-Z]? U\.S\.C\.|[Ss]ection) " + _re.escape(sec).replace("\\-", "[-\u2013]") + r"(?:\([0-9A-Za-z]+\))*(?: et\.? ?seq\.?)?$"
            own_gaps += not _re.match(pat, shown)
    if own_gaps != len(c.get("citation_gaps", [])):
        out.append(f"{name}: {own_gaps} unstructured citations found, {len(c.get('citation_gaps', []))} recorded")
    if c["generation"]["status"] in ("READY_FOR_GENERATION", "READY_WITH_LIMITS") and not b["cra"]["is_cra"]:
        if any(g["relationship"] in _NEEDS_CONTENT and not g.get("resolved") for g in c.get("citation_gaps", [])):
            out.append(f"{name}: READY with an unresolved citation that needs content")
        for rec in c["existing_law_context"]:
            if rec.get("inclusion") == "CONTENT_INCLUDED_FOR_GENERATION" and rec["status"] != "fetched":
                out.append(f"{name}: READY but required {rec['identifier']} is {rec['status']}")
    return out


def _context_checks(cfg: Config) -> list[Check]:
    """Re-derive every Stage 2.5 context record and packet from tracked and
    cached artefacts with separate code: references really occur in the voted
    XML; the release point precedes the vote; selected sections exist in the
    cached archive and their bytes reproduce the stored hash; packet content
    hashes match; the CRS relationship recomputes; the CRA mode follows the
    rule status; generation state follows completeness; no generated prose."""
    import hashlib
    from ..explain import binding as B, context as C
    from ..sources import uscode
    out: list[Check] = []
    cdir = cfg.bindings_dir / "context"; pdir = cfg.bindings_dir / "packets"; raw = cfg.explain_raw_dir
    files = sorted(cdir.glob("vote_*.context.json")) if cdir.exists() else []
    if not files:
        out.append(Check("Pillar 1 context records present", True, "none yet")); return out
    points = []
    for rel in ("uscode/priorreleasepoints.htm", "uscode/download.shtml"):
        if (raw / rel).exists():
            points += uscode.parse_release_points((raw / rel).read_text(errors="ignore"))
    points = sorted(set(points), key=lambda p: (p.date, p.congress, p.law))
    problems, n, gen = [], 0, {}
    for f in files:
        c = json.loads(f.read_text()); n += 1; v = c["vote"]
        bpath = cfg.bindings_dir / f.name.replace(".context.json", ".json")
        if not bpath.exists():
            problems.append(f"{f.name}: no binding"); continue
        b = json.loads(bpath.read_text()); tb = b["text_binding"]
        gen[c["generation"]["status"]] = gen.get(c["generation"]["status"], 0) + 1
        for k in ("decision", "if_succeeds", "if_fails", "summary", "explanation"):
            if k in c:
                problems.append(f"{f.name}: generated field {k!r}")
        tpath = raw / "text" / (tb["govinfo_url"] or "").rsplit("/", 1)[-1]
        if c["references"] and tpath.exists():
            xml = tpath.read_bytes()
            own = C.extract_references(xml)
            if sorted(r["cite"] for r in own) != sorted(r["cite"] for r in c["references"]):
                problems.append(f"{f.name}: references differ from the voted XML")
            sel = C.select_sections(own, bool(b["cra"]["is_cra"]), C.citation_gaps(xml))
            if sel["required"] != c["selection"]["required"] or sel["status"] != c["selection"]["status"]:
                problems.append(f"{f.name}: selection policy does not reproduce")
        rp = c.get("release_point")
        if rp:
            if rp["date"] > v["date"]:
                problems.append(f"{f.name}: release point {rp['label']} is after the vote")
            if points and uscode.in_force(points, v["date"]).label != rp["label"]:
                problems.append(f"{f.name}: release point {rp['label']} is not the one in force")
        published = {}
        for p in points:
            page = raw / f"uscode/usc-rp@{p.label}.htm"
            if page.exists():
                published[p.label] = uscode.archives_listed(page.read_text(errors="ignore"), p)
        classification = {}
        for s in ("1st", "2nd"):
            page = raw / f"uscode/tbl{cfg.congress}pl_{s}.htm"
            if page.exists():
                for k, val in uscode.parse_classification(page.read_text(errors="ignore")).items():
                    classification.setdefault(k, set()).update(val)
        problems += _relevance_problems(f.name, c, b, tpath if tpath.exists() else None)
        for rec in c["existing_law_context"] + ([c["cra"]["consequence_source"]] if c["cra"]["consequence_source"] else []):
            if rec["status"] != "fetched":
                continue
            if rec["as_of"]["date"] > v["date"]:
                problems.append(f"{f.name}: law context {rec['identifier']} dated after the vote")
            if published and classification:
                own = uscode.in_force_for_section(points, published, classification, v["date"], rec["title"], rec["section"])
                if own["status"] != "ok" or own["release_point"].label != rec["as_of"]["release_point"]:
                    problems.append(f"{f.name}: in-force archive for {rec['identifier']} does not reproduce ({own['status']})")
            arch = raw / "uscode" / uscode.archive_name(rec["title"], uscode.ReleasePoint(*map(int, rec["as_of"]["release_point"].split("-")), __import__("datetime").date.fromisoformat(rec["as_of"]["date"])))
            if arch.exists():
                data = uscode.read_title(arch)
                sec_id = rec.get("section_identifier", rec["identifier"])
                sec = uscode.extract_section(data, sec_id)
                frag = sec if (sec is None or sec_id == rec["identifier"]) else _own_node(sec, rec["identifier"])
                if frag is None or hashlib.sha256(frag).hexdigest() != rec["fragment_sha256"]:
                    problems.append(f"{f.name}: {rec['identifier']} does not reproduce from the cached archive")
                for h in rec.get("hierarchy", []):
                    li = _own_lead_in(sec, h["identifier"]) if sec is not None else None
                    if li is None or hashlib.sha256(li).hexdigest() != h["sha256"]:
                        problems.append(f"{f.name}: lead-in of {h['identifier']} does not reproduce")
                if hashlib.sha256(arch.read_bytes()).hexdigest() != rec["archive_sha256"]:
                    problems.append(f"{f.name}: archive hash changed for {rec['identifier']}")
        st = c["generation"]["status"]; comp = c["completeness"]["status"]
        expect = {"COMPLETE": "READY_FOR_GENERATION", "LIMITED": "READY_WITH_LIMITS", "PENDING": "SOURCE_CONTEXT_PENDING", "AMBIGUOUS": "SOURCE_CONTEXT_AMBIGUOUS"}
        if b["classification"]["kind"] in B.SUPPORTED_KINDS and b["verification"]["status"] == "VERIFIED" and tb["status"] == "TEXT_BOUND":
            if expect.get(comp) != st:
                problems.append(f"{f.name}: generation {st} does not follow completeness {comp}")
            if comp in ("COMPLETE", "LIMITED") and c["completeness"]["missing"]:
                problems.append(f"{f.name}: complete with missing items")
            if comp == "COMPLETE" and b["cra"]["is_cra"]:
                problems.append(f"{f.name}: CRA marked COMPLETE (full mode is not allowed yet)")
        elif st not in ("UNSUPPORTED", "SOURCE_CONTEXT_PENDING", "SOURCE_CONTEXT_AMBIGUOUS"):
            problems.append(f"{f.name}: unverified binding with generation {st}")
        cra = c["cra"]
        if b["cra"]["is_cra"]:
            if cra["mode"] == "rule_bound" and not (cra["underlying_rule"] and cra["underlying_rule"].get("sha256")):
                problems.append(f"{f.name}: rule_bound without a hashed rule")
            if cra["mode"] == "resolution_only" and cra["underlying_rule"] and cra["underlying_rule"].get("sha256"):
                problems.append(f"{f.name}: hashed rule but mode resolution_only")
            if cra["rule_status"] == "GAO_RULE_DETERMINATION" and not cra["gao_determination"]:
                problems.append(f"{f.name}: GAO status without a determination record")
        elif cra["mode"] != "not_cra":
            problems.append(f"{f.name}: CRA mode on a non-CRA measure")
        if b["object"]["id"] == "S5" and st != "SOURCE_CONTEXT_AMBIGUOUS":
            problems.append(f"{f.name}: S.5 must remain SOURCE_CONTEXT_AMBIGUOUS")
        ppath = pdir / f.name.replace(".context.json", ".packet.json")
        if st in ("READY_FOR_GENERATION", "READY_WITH_LIMITS"):
            if not ppath.exists():
                problems.append(f"{f.name}: READY without a packet"); continue
            pk = json.loads(ppath.read_text())
            if hashlib.sha256(pk["voted_text"]["content"].encode()).hexdigest() != tb["sha256"]:
                problems.append(f"{f.name}: packet text does not hash to the bound text")
            for rec in pk["existing_law_context"]:
                if hashlib.sha256(rec["content"].encode()).hexdigest() != rec["sha256"]:
                    problems.append(f"{f.name}: packet law fragment {rec['identifier']} does not match its hash")
                for h in rec.get("hierarchy", []):
                    if hashlib.sha256(h["content"].encode()).hexdigest() != h["sha256"]:
                        problems.append(f"{f.name}: packet lead-in {h['identifier']} does not match its hash")
                if not set(rec["relationships"]) & _NEEDS_CONTENT or rec["inclusion"] != "CONTENT_INCLUDED_FOR_GENERATION":
                    problems.append(f"{f.name}: {rec['identifier']} included without a relationship that needs content")
                if rec.get("scope") == "section" and len(rec["content"]) > 50000:
                    problems.append(f"{f.name}: whole section {rec['identifier']} over 50,000 characters injected")
            for rec in pk.get("tracked_references", []) + pk["cited_public_laws_not_included"]:
                if "content" in rec or rec.get("content_included") is not False:
                    problems.append(f"{f.name}: tracked reference {rec['identifier']} carries content")
            own = _own_metrics(pk)
            if own != pk.get("metrics"):
                problems.append(f"{f.name}: packet metrics {pk.get('metrics')} do not recompute ({own})")
            if (pk.get("budget") or {}).get("status") != ("REVIEW_REQUIRED" if own["total_source_chars"] > 150000 else "WITHIN_BUDGET"):
                problems.append(f"{f.name}: packet budget status does not follow its size")
            if pk["receipt_scaffold"] != b["receipt"]:
                problems.append(f"{f.name}: packet receipt differs from the binding's")
            cons = pk["cra_context"].get("statutory_consequence_source")
            if cons and hashlib.sha256(cons["content"].encode()).hexdigest() != cons["sha256"]:
                problems.append(f"{f.name}: packet CRA consequence does not match its hash")
            if pk["cra_context"]["mode"] != "not_cra" and pk["cra_context"].get("underlying_rule") and pk["cra_context"]["underlying_rule"].get("content_included"):
                problems.append(f"{f.name}: underlying rule content included before validation")
            summ = pk["official_summary"]
            if summ.get("content") and summ["version_relationship"] not in ("MATCHED", "EARLIER_SAME_TEXT"):
                problems.append(f"{f.name}: mismatched summary content in packet")
            if summ.get("content") and hashlib.sha256(summ["content"].encode()).hexdigest() != summ["sha256"]:
                problems.append(f"{f.name}: summary content does not match its hash")
        elif ppath.exists():
            problems.append(f"{f.name}: packet exists for a non-ready vote")
    out.append(Check("Pillar 1 context and packets re-derived from tracked artefacts", not problems,
                     f"{n} records; generation {gen}" + (f"; problems {problems[:6]}" if problems else "")))
    return out


# ---- the comparison ------------------------------------------------------------

def pillar1_checks(cfg: Config = DEFAULT) -> list[Check]:
    """Only the Pillar 1 (Engine A) checks: the vote bindings, and the context and
    packets, each re-derived from Pillar 1's own cached first-party files. They
    need neither the pipeline report nor any page. The same functions, with the
    same inputs and the same condition, that checks() runs."""
    roster = _roster(cfg)
    scores = _scores(cfg, roster)
    if not (cfg.rollcalls_csv.exists() and scores):
        return []
    return _binding_checks(cfg, roster, scores) + _context_checks(cfg) + senate_record_checks(cfg)


def checks(cfg: Config = DEFAULT, page_dir: Path | None = None) -> list[Check]:
    """Everything: the Engine B recount, the integrated site and the Pillar 1 checks."""
    return engine_b_checks(cfg, page_dir) + site_checks(cfg, page_dir) + pillar1_checks(cfg)


def main() -> int:
    print("Supervisor: independent recount of every published figure\n")
    results = checks(DEFAULT)
    for c in results:
        print(c.line())
    failed = [c for c in results if not c.ok]
    print()
    if failed:
        print(f"  {len(failed)} figure(s) could not be confirmed. Nothing should be published until this is resolved.")
        return 1
    print(f"  all {len(results)} checks confirmed independently.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
