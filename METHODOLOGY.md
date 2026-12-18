# Methodology and known limits — Pillars 4–6 (Engine B)

Written to be published, not hidden. It describes the system that exists now.
Every displayed number also has its own entry in the methodology registry
(`src/civicalign/ideology/methodology.py`), shown on the published
`methodology.html` with the versions it was built from. Figures quoted below are
illustrations from result record `e0f5b6d9…` (measured 2026-09-27) and the bill
tables of the same day; the site rebuilds daily and the page carries the current
figures.

Engine A (Pillar 1: vote bindings and source packets) is documented in
`README.md` and `HANDOFF.md`; nothing here applies to it.

## Rules that apply to every number

1. Senator scores and state public estimates come from different measurement
   systems. They are never rescaled onto one scale and never compared directly.
2. No senator-to-state distance until a validated bridge exists (the active
   bridge is `none-v0`, status NONE).
3. No Senate-to-public gap and no committee-to-public drift until a national
   public estimate is defined and a bridge exists.
4. The population-weighted mean is the primary Pillar 5 method; the weighted
   median is a secondary comparison shown in details only. Both are candidate
   methods, not final.
5. Committee drift is committee median − Senate median.
6. `nominate_dim1` is the score; `nokken_poole_dim1` is stored only.
7. No 0–100 score, grade, rating or rank. The only 0–100 number is the display
   position, (`nominate_dim1` + 1) × 50: presentation only, never written as
   "/100", never applied to survey estimates, with 50 meaning Voteview's zero
   point and nothing more; the raw value is always available beneath it.
8. No evaluative labels, no ordering of politicians by score, and no causal
   claims about what a committee or the Senate did.
9. Bill counts group bills by their primary sponsor's voting position only. A
   sponsor's position is never presented as the bill's ideology, and CivicAlign
   does not classify any bill as liberal or conservative.
10. No LLM or other model is used anywhere in Engine B: every classification is
   fixed arithmetic or fixed text matching on official records.
11. Inputs and results are versioned and append-only; nothing old is
   overwritten or deleted.
12. Committee membership dates are observed dates, labelled as such.

## The one-dimension assumption

Every Engine B number places voting records on a single line, Voteview's first
DW-NOMINATE dimension, from −1 (the liberal end of roll-call voting) to +1 (the
conservative end). One dimension explains most of the variation in modern
congressional roll-call voting, so a senator's score is a real measurement of
one summary of their voting. It is not a measurement of everything they stand
for, it is relative to other members of Congress, and its zero is not "the
centre of the public".

## Senator scores

Source: Voteview (UCLA), member file `HSall_members.csv`, column
`nominate_dim1`, every Senate row of the 119th Congress, joined to the
congress-legislators roster (which decides who is seated).

- `nominate_dim1` is one score per legislator for a whole congressional career,
  on one scale across Congresses and chambers. It cannot show change within a
  career. `nokken_poole_dim1` (re-estimated per Congress) is stored beside it as
  extra data only.
- Voteview re-estimates scores as new votes are recorded, so a score can shift
  between snapshots. Every stored score names the snapshot version, SHA-256 and
  retrieval date of the file it came from.
- A seated senator Voteview has not scored yet is recorded with no score, never
  a predecessor's, and is left out of every centre and median.
- Voteview does not publish per-member standard errors in the member file, so
  score uncertainty is not propagated into any figure. Senators with few
  recorded votes have less certain scores.

## Pillar 4 — senator and state

Shown for every seated senator: their score, and separately their state
public's estimated ideology from the American Ideology Project (Tausanovitch &
Warshaw, v2022a, `mrp_ideology`, doi:10.7910/DVN/BQKU4M), 2020 wave (surveys
2017–2021), with its standard error, in the survey's own units.

**Why the senator-to-state distance is not available.** Voteview places senators
by how they vote on bills; the survey places the public by what respondents tell
a pollster. Two rulers with different units and different zero points.
Subtracting one from the other returns a number that means nothing. A distance
needs a bridge: a stated, validated method (for example published estimates
built to be comparable with legislator scores, or survey items on the bills
Congress voted on, modelled together with the roll calls) that places the
public estimate on the legislator scale. The bridge registry
(`ideology/bridge.py`) records the active bridge; today it is `none-v0`, status
NONE, and no conversion method exists, so "state public on the senator scale"
and "distance" are NOT_AVAILABLE for every senator, with that reason. A bridge
could later be recorded as PROVISIONAL (shown labelled provisional) or
VALIDATED (with its validation results); a bridge naming a method that is not
implemented still yields NOT_AVAILABLE, never a guess.

**Reference figures (visual only).** Three recognisable figures are drawn on
the senator scale so a reader can place a score: Bernie Sanders (his Voteview
score, which covers his House service 1991–2007 and his Senate service since
2007 together), Joe Biden (his Senate voting record, Delaware 1973–2009 — not
his presidency; Voteview's separate President estimate, built from positions a
president announced rather than votes cast, is excluded) and JD Vance (his
Senate voting record, Ohio 2023–2025 — not his vice presidency). Each value is
read from the same verified Voteview file and must be identical on every House
and Senate row of the person's Voteview id, or the anchor is refused rather than
averaged. They are never an input to any calculation, weight, centre, median or
drift, and are not part of the result key. Limits: Vance's record is short, so
his score is less certain; comparing records from different decades relies on
DW-NOMINATE's assumptions about how the scale holds over time; the choice of
figures is editorial and says nothing about any senator being like or unlike
them. Sanders is also a seated senator and so also appears in his own right,
with the same number.

## Pillar 5 — the Senate, counted two ways

Active senators are the seated senators with a score (100 today).

**Weights.** Each active senator is weighted by their state's resident
population (Census Vintage 2024, July 1 2024 estimate) divided by the number of
senators the state has seated. A state with a vacancy gives its whole weight to
the sitting senator; an unscored seated senator's share is left out with them.

**Primary method — `population_weighted_mean_v1`.** The main comparison is the
plain Senate mean (each senator counted equally, 0.120) against the
population-weighted mean (the sum of each score times its weight, divided by the
total weight, 0.085), and their difference, plain − weighted, sign kept
(+0.035). A positive difference means the weighted average sits lower on the
scale, toward its liberal end. The published page explains this in plain words
and says that it describes Senate voting records and state populations only,
not which laws passed, what voters believe, or why Congress made a decision.

**Secondary comparison — `population_weighted_median_v1`, details only.** The
first score at which the running total of weight reaches half the total weight
(exactly half averages that score with the next), compared with the plain
Senate median (0.3195). Why it is only secondary: the Senate is split by an
empty stretch between the two parties. Senators with negative scores are 47 of
100 but represent 53.5% of the population, so the weighted median jumps across
the gap and lands at −0.216; a median can move a long way when a few senators
change. The mean moves smoothly.

Both methods are labelled CANDIDATE_METHOD_NOT_FINAL. Open questions: median or
mean; residents or adults, citizens or voters; how to treat unscored senators.

**National public estimate — unresolved.** The survey publishes state
estimates. A national centre could be the population-weighted mean of the
state estimates, a population-weighted median of them, an individual-level
national estimate from the underlying survey (not in the state file), or any of
these weighted by adults, citizens, registered voters or voters. None has been
chosen, a population-weighted average of states is not treated as the national
median, and even a defined national estimate would need a bridge. So the
national public centre and the Senate-to-public gap are NOT_AVAILABLE.

**What the Senate actually passed.** Beside the averages, the page counts the
Senate bills (S.) of the current Congress that passed the Senate, and those of
them that were enacted, each grouped by sponsor voting position (see "Sponsor
voting position" below). Source: the GovInfo bill-status archive for the
Congress's Senate bills (`BILLSTATUS-119-s.zip`), read only if its bytes match
the verified snapshot.

- *Passed the Senate* — rule `senate_passage_loc17000_v1`: the bill's own
  record has a Library of Congress action with code 17000 ("Passed/agreed to in
  Senate"), and no later Senate action vitiates the passage. The stored evidence
  is every code-17000 action (date and text), the Senate's own floor action
  saying the bill passed, and whether an "Engrossed in Senate" text exists; a
  bill with several passage actions is one bill, dated by the earliest.
- *Enacted* — rule `enactment_signature_or_public_law_v1`: a passed-Senate bill
  whose record shows a presidential signature ("Signed by President") or a
  recorded public law (its laws element or a "Became Public Law" action, which
  also covers a law enacted without a signature or over a veto). A signed bill
  is law from the signature, so its public-law number is not required: the page
  counts enacted bills with a public-law number and those still awaiting one
  separately.
- Illustration (2026-09-27): 192 Senate bills passed the Senate (72 sponsored by
  senators on the liberal side of the Voteview scale, 120 on the conservative
  side); 41 were enacted (5 and 36), 37 with a public-law number and 4 signed and
  awaiting one.

Every count lists its exact bill ids, and each bill links to its official
record. Limits: Senate bills only (joint, simple and concurrent resolutions and
House bills the Senate passed are not included); a bill passed by unanimous
consent counts the same as one passed by a recorded vote; enactment also depends
on the House and the President. The counts do not show that the Senate's
ideological average, or any senator, caused a bill to pass.

## Pillar 6 — committees and the Senate

For each of the 16 Senate standing committees (codes `SS` + two letters;
subcommittees, select and joint committees are not included):

- **Committee median**: the median score of its current members who are seated
  and scored.
- **Committee median − Senate median**, sign kept, against the plain Senate
  median. Positive means the committee median sits higher on the scale.
- **Committee − national public drift**: NOT_AVAILABLE (no national estimate,
  no bridge).
- **Bills handled by this committee** (below).

Committee names come from the official congress-legislators committee list
(`committees-current.json`); the short name shown is the official name without
its "Senate Committee on (the)" prefix, and a name of any other form stops the
ingest rather than being guessed. Membership comes from congress-legislators
`committee-membership-current.json`, plus any member the official Senate committee list names that it doesn't list
yet (`data/legislative/senator_corrections.json`, see "Official Senate records" below; such a membership is stored with
the Senate page as its source). Its changes are stored as observed events
(joined, left, role changed) dated when CivicAlign first retrieved content
showing them — observed dates, never official appointment dates; the first
observation of a committee is marked as a baseline, since membership may have
begun earlier.

Limits: descriptive only — it says nothing about what a committee did, why a
bill passed or failed, or who controls it. With an even number of members whose
two middle members sit on opposite sides of the party gap (Appropriations,
Budget and Environment and Public Works today), the median falls where no
member sits. A small committee's median can move a long way when one member
changes. Every member the source lists is counted; no title (chair, ranking
member or any other) is treated differently.

**Bills handled by this committee.** From the same bill-status archive, each
committee card counts, for the Senate bills (S.) of the Congress:

- *Referred Senate bills*: bills whose own committee record shows the activity
  "Referred To" for the committee.
- *Reported Senate bills*: bills whose committee record shows "Reported By" or
  "Reported Original Measure" for the committee, meaning the committee formally
  reported the bill back to the Senate.
- *Reported without referral*: reported bills whose record has no "Referred To"
  activity for that committee (for example an original measure the committee
  wrote itself). Referred and reported are kept as separate lists, so the
  reported count is not assumed to be a subset of the referred count, and these
  bills are counted and shown, never hidden or moved.

Each count is split by sponsor voting position (see "Sponsor voting position"
below), lists its exact bill ids, and each listed bill shows its committee
action dates, its sponsor, the sponsor's current score and a link to its
official record. Illustration (2026-09-27): 5,387 referrals and 403 reports
across the 16 standing committees, with 15 reported-without-referral cases in 7
committees. Limits: only the full committee's own activities are read
(subcommittee activities are not); a bill referred to several committees counts
once for each; a discharge is not a report. The counts describe where bills
went, not why: they do not show why a committee reported or did not report any
bill, and they say nothing about a committee's motives.

## Sponsor voting position (bill counts in Pillars 5 and 6)

Every bill count groups bills by their primary sponsor only (rule
`sponsor_nominate_dim1_sign_v1`). The sponsor's Bioguide id in the bill's own
bill-status record is matched to that senator's `nominate_dim1` in the verified
`senator_ideology` table:

- score below zero: "Sponsored by senators on the liberal side of the Voteview
  scale";
- score above zero: "Sponsored by senators on the conservative side of the
  Voteview scale";
- score exactly zero: a separate group;
- no sponsor, no Bioguide id, no Voteview row or no score: UNKNOWN, with the
  reason.

**This is not bill ideology.** The group describes the sponsor's voting record,
never the content of the bill. CivicAlign does not decide whether any bill is
liberal or conservative, and the page never says "liberal bills" or
"conservative bills". Only the primary sponsor counts; cosponsors, including
those from the other party, are not considered. The sponsor's score is their
career-long Voteview score, relative to other members of Congress. No LLM or
other model is used: the rule is the sign of a stored number.

The exact current score shown beside a bill always comes from the latest
verified `senator_ideology` record. A bill's classification record also keeps,
as history, the score it was classified from; see "Storage and versions".

## How the page presents numbers

These rules change only how a stored number is shown; every calculation uses
the stored values. Each is published on `methodology.html` with its id, and the
supervisor re-derives every displayed position, label and sentence from the raw
values with separate code.

- **Display position** (`display_position_v1`): (`nominate_dim1` + 1) × 50, so
  −1 is 0, 0 is 50 and +1 is 100; a whole number on a marker, one decimal in
  details, rounded half-up from the exact decimal value. It is a position on a
  line, not a score, grade, rating or rank; higher is not better. 50 is
  Voteview's zero point, nothing more. Survey estimates of the public are never
  shown on this line.
- **Side label** (`side_label_v1`): from the sign of the raw value, "Liberal
  side of the voting scale", "Conservative side of the voting scale", or "At
  Voteview's zero point".
- **Where the Senate sits** (`senate_position_wording_v1`): from the plain
  Senate mean; within 2 display points of 50, "The Senate sits close to
  Voteview's zero point.", otherwise "The Senate sits on the liberal (or
  conservative) side of the voting scale."
- **What changes with population** (`population_shift_wording_v1`): shift =
  |plain − population-weighted| × 50 display points; exactly 0 "Weighting
  senators by state population does not move it.", under 5 points "… moves it
  slightly toward the <side> side.", 5 or more "… moves it toward the <side>
  side.", the side being where the weighted mean falls.
- **Committee compared with the Senate** (`committee_comparison_wording_v1`):
  under 2 display points from the Senate midpoint, "This committee sits close to
  the Senate midpoint."; otherwise the side it falls on.
- Every threshold is compared on the exact raw value, never on a rounded
  display number, so two committees shown with the same rounded markers can
  read differently when their exact distances fall either side of 2 points.
- **Party** labels (R, D, I) are identity data read from the verified
  congress-legislators roster when the page is built; they are never stored in
  or read from `senator_ideology`, and the roster version is recorded in the
  page's provenance.

## The integrated site: legislative records and Issue Positions

`demo/civicalign.html` joins Engine B's results with a drop of legislative records
(floor votes, how each senator voted, bills, committee votes, nominations) from the
50degrees pipeline. A drop is copied byte for byte into `data/legislative/<congress>/<date>/`
with a manifest of SHA-256 hashes; any changed file is refused. The two systems meet only
through official IDs (Bioguide, roll call, bill, nomination), and a broken ID stops the
build. Engine B's numbers are reused from `build_pages.payload`, never recalculated.

**Issue Positions (rule `issue_votes_v1`).** Votes are grouped by the official policy area of
the bill, read from the verified bill-status archives. A direct vote is a Yes or No on the
measure itself: passage, an amendment, or accepting the other chamber's version. Other votes
are procedural steps, listed separately. Each vote shows how the senator voted, what a Yes and
a No meant, the count by party, and links to the official roll call and the bill's record. Votes
on nominations are kept apart, because they are about a person. If a senator has no direct Yes
or No in an area, or a measure has no official policy area, or a vote has no plain-language
meaning, the page says Insufficient evidence. No score or liberal or conservative label is
worked out. An earlier rule, `vote_division_v1`, labelled votes by which side of the Voteview
scale mostly gave each answer; it was removed because it mostly measured partisan voting.

**Party majorities (rule `party_majorities_v1`).** Senate as a Whole counts the roll calls where
a strict majority of Democrats and a strict majority of Republicans voting Yes or No were on
opposite sides. It describes roll calls and is never applied to one senator.

**Data dates.** Each source shows when it was last checked and what it covers. A source last
retrieved before the current verified snapshot is labelled Older snapshot. The legislative
files are compared with Voteview's raw roll calls on every build, and any newer roll call or
any difference in a tally or a senator's vote is published on the site.

**Bill facts** are shown with the drop's own label as provisional, each with the quote and
source that prove it. Explanations appear only with status `verified` or `approved`. The
senator-to-state comparison stays unavailable while the bridge is NONE. Committee votes are
party totals only, because the records don't say how each member voted.

The supervisor's `site_checks` re-derives all of this from the raw files with separate code.

**Newer votes.** A roll call in Voteview's verified file that the legislative files don't have yet is published as Provisional, with its question, result and counts, and no plain-language meaning. In Issue Positions it counts as Insufficient evidence. Voteview can miss a later vote change, so it stays provisional until a legislative drop includes it.

**Differences from Voteview.** `data/legislative/vote_differences.json` records why a senator's vote differs between the two systems, each with an official source. A difference with no entry is shown as unresolved. The three known differences are confirmed vote changes in the Congressional Record's Daily Digest: Padilla on 119-1-26, Bennet on 119-1-89, Alsobrooks on 119-1-114.

**Stored Senate records.** senate.gov refuses automated requests, so the Pillar 1 cross-checks use
the official vote records stored in `data/raw/explanations/senate/` with their hashes and
retrieval dates. A Senate correction made after retrieval would not be seen, and a new vote
with no stored record stays unverified.

## Storage and versions

All Engine B inputs and results are stored in `data/ideology/` as JSON Lines,
append-only and hash-chained (`record_id = sha256(prev_record_id |
content_sha256)`); a new version is written only when content changes, and old
lines are never rewritten. Each input record carries its source, source URL,
snapshot version, SHA-256, retrieval date and a fixture flag (fixtures live only
under `tests/fixtures/`). Result records are keyed by the record ids of every
input they used plus every setting that changes a number, are written once, and
are indexed in order; only committees whose membership changed are recomputed,
and a carried result always equals a full recompute.

The bill layer has two further tables. `bill_sponsor_classifications` holds one
record per Senate bill: the bill-to-sponsor classification, the bill's committee
activities, and the fingerprint of its official record. A new version is
written only when something that matters changes: the bill's official record,
its sponsor or Bioguide id, the classification rule, the class (the sign of the
sponsor's current score) or the reason a score is unavailable. A Voteview update
that moves a score but keeps it on the same side of zero writes no bill
versions; a change of side re-versions exactly that sponsor's bills. The score
stored in a classification record is historical (the score it was classified
from); current scores come only from `senator_ideology`. `senate_bill_outcomes`
holds each bill's Senate passage and enactment evidence under the two rules
above and never depends on Voteview. Each published page records the
fingerprints of the input versions it was built from (both bill tables,
`senator_ideology`, the Voteview and bill-status source versions, and the rule
versions), so any earlier page can be traced to the exact table contents behind
it. The details are in `docs/ENGINE_B_DATA_FLOW.md`.

## Verification

- The source snapshot is all or nothing, and the ingest refuses any raw file
  whose bytes do not match the snapshot's SHA-256.
- The page builder refuses to build if any number lacks a methodology entry,
  if the saved result does not match its recorded hash, unless exactly the three
  configured reference figures are stored, or if a committee has no official
  name. Displayed values are the saved values rounded half-up to the registry's
  decimals (three on the Voteview scale, two for survey estimates).
- Before anything is computed, both bill tables are verified: valid and
  hash-chained, consistent with each other, every class matching the sign of
  the sponsor's latest score, and current with the verified snapshot (a dry
  refresh would write nothing).
- The supervisor re-reads the raw files with separate code and reproduces every
  senator score and state estimate, the Pillar 5 means and medians and their
  differences, every committee median and drift, the reference figures and the
  committee names; it recounts every Pillar 5 outcome count and every Pillar 6
  committee bill count bill by bill from each bill's own XML and the Voteview
  file, checks each listed bill's sponsor, committee action dates and current
  sponsor score, confirms every stored class matches the sign of the latest
  score, and checks that the page names the current, verified input versions;
  it confirms that nothing needing the bridge or a national
  estimate carries a value, that every displayed number equals the saved record
  with its registry rounding, that every stored record is valid, hash-chained
  and append-only against the last commit, and that the published pages are the
  builder's output. Any disagreement fails the daily update, and nothing is
  published.

## Known scientific limits

- One dimension summarises roll-call voting, not every issue.
- Scores are estimated from recorded roll calls only: missed votes, and bills
  that never reached a vote, are not included. Score uncertainty is not
  propagated (no per-member standard errors are published).
- The survey estimate is a model estimate with a standard error, pooled over
  its survey period; which population it describes (adults, citizens, voters)
  is defined by the American Ideology Project, not by CivicAlign.
- There is no bridge between the two scales, so the central Pillar 4 and
  Pillar 5 comparisons with the public cannot be made yet.
- The Pillar 5 weighting counts residents, not voters, and both methods are
  candidates; the median is sensitive to the gap between the parties.
- Committee medians are sensitive to small and evenly split memberships.
- The bill counts describe sponsors, not bills, and only the primary sponsor;
  they cover Senate bills (S.) only, and the committee counts read only full
  committees' own activities.
- Census vintages revise earlier years; the vintage is part of every population
  record's key.

## Retired methods

Removed from the code and the site, and not coming back: the alignment score
(a voter estimate subtracted from a senator score and scaled to 0–100, with the
signed gap and the ordering built on it); the caucus-group peer comparison; the
seats-versus-nation election figure and the state-vote fit that was kept for
diagnostics only; the old committee bill-flow shares and the Yes/No-split
analysis (the sponsor-based "Bills handled by this committee" counts above are
a separate, new method); landmark bills; and every 0–100 score or grade (the display position above is a
separate, presentation-only transformation). None of them is replaced by a hidden
equivalent. The documents that described them are kept, marked as archived,
under `docs/archive/`.

## Checking votes against the Congressional Record

Voteview supplies the roll calls the site publishes. Every roll call is also checked against the
Congressional Record, the official account of Senate proceedings, read from GovInfo. The Record prints each
vote by name, and prints a CHANGE OF VOTE notice when the Senate lets a senator correct a vote. Each stored
result keeps the page's address and SHA-256, and stored lines are never rewritten.

- **Verified:** the printed totals equal Voteview's, and the names match once any change-of-vote notice granted
  by the Senate is applied.
- **Conflict:** they don't match, and nothing official explains why. The page says the sources differ.
- **Pending:** the vote hasn't been found in the Record, or its list couldn't be read completely.

Limits: this checks who voted how, not what a vote means. A vote in Voteview but not the legislative files stays
Provisional, with no plain-language explanation, even when its list is verified. Every provisional vote's page is
read again on each run, along with a rotating sample of others, so an official correction to an older page may
take some weeks to be noticed. A printed surname is matched to a senator by name and state; when a successor has
the same name and state, Voteview's list of who could vote on that roll call settles which senator it was.

## Bill details and the voter navigation pages

- **Sponsor, official summary, latest action, short title, latest text.** Read from GovInfo's bill-status XML for
  every measure on the site (`build_site.bill_record`), published as `data/bill_details.json`. Summaries are the
  Congressional Research Service's own text, shown in full with the version and date they describe; CivicAlign
  never writes or shortens one into new words. A bill with no summary says "Not available". The supervisor
  (`site_bill_detail_checks`) re-reads each file with regular expressions and fails the run on any difference.
- **What a Yes or No meant** on a bill page is the `meaning` of its main direct vote (fixed rules, not AI). If no
  vote on the bill has a checked meaning, the page says so.
- **What it would change** shows only the checked "change" facts from the legislative files (40 bills).
- **Regions** are the Census Bureau's four statistical regions.
- **Senator and committee ordering** uses Voteview scores (the committee midpoint is the median of its scored
  members). Position bands on the Senators page are equal slices of the 0 to 100 display line, labelled with numbers
  only. A position is never described as a grade, a percentage or agreement.
- **The State vs Senator card** was removed from profiles. The comparison is still unavailable (bridge NONE), and
  the supervisor still fails a build that publishes one.
- **Senator photos** are official portraits in the public domain: the unitedstates/images copy of the Government
  Publishing Office's Member Guide (225 x 275), or the Biographical Directory of the U.S. Congress when that has none
  (and for three senators whose Member Guide copy is a wide shot). `photos.py` saves each one once in
  `data/photos/` with its source, URL and checksum, and the site serves those files, so no photo depends on another
  site being up. A senator with no official photo anywhere shows initials and is listed in Data checks; the
  supervisor fails a build where a saved photo changed, is missing, or was swapped for initials.

## Senator sponsorship (December 14, 2026)

Each senator profile has a Sponsorship row in "At a glance" and a full Sponsorship card. The owner approved these
rules:

- **Which bills.** Senate bills (S.) introduced in this Congress, the same bills and rules as "Legislative Success
  by Party" on the Senate page. Resolutions are not counted. Each bill counts once, for its primary sponsor.
- **Same source, same checks.** `build_site.senate_bills` reads the verified GovInfo bill-status archive once and
  checks it against the saved bill and outcome tables. Both the party rates and the senator counts use it, so the
  senators' counts add up exactly to the party totals. The build stops if any sponsor or current cosponsor isn't a
  senator on the site, or if a senator is listed twice as a current cosponsor of one bill.
- **Stages.** Reported by one of the 16 Senate standing committees, passed the Senate, became law: the same
  definitions as the party rates. Reports from the Indian Affairs and Intelligence committees (not standing
  committees) aren't included in "reported". The owner kept this rule on December 14, 2026 and asked for the label
  to say so; in the December 13, 2026 records, 31 Senate bills were reported only by those two committees (29 by
  Indian Affairs, 2 by Intelligence), and 17 of them passed the Senate. The same wording applies to the party
  success rates. Every percentage uses the bills the senator sponsored as its base and shows the exact numerator and
  denominator. A senator with no sponsored bills gets no percentages.
- **Passed without a standing-committee report.** Shown separately, with the reason: a committee report isn't required to
  pass. This is why "passed" can be larger than "reported". Passage among committee-reported bills is shown as its
  own measure, with its own base.
- **Cosponsorship.** Counted separately from sponsorship and doesn't change any sponsorship figure. It counts
  current cosponsorships of Senate bills (S.), grouped by the party of each bill's sponsor as the official record
  lists it (Democratic, Republican, Independent). Withdrawn cosponsorships aren't counted; their number is shown
  apart. The card also says how many were original cosponsorships (signed when the bill was introduced).
- **Bill list.** `data/sponsored.json` lists each senator's sponsored bills, newest first, with introduction date
  and furthest status on record. It loads only when opened. Each bill links to its CivicAlign page where there is
  one, otherwise to Congress.gov (the same link form the bill pages use).
- **Not shown yet.** No comparison with party averages.

## Legislative sponsorship by committee (December 14, 2026)

Each standing committee's page has a Legislative Sponsorship card below its Legislative Activity counts. It awaits
the owner's review. The rules:

- **Which bills.** Senate bills (S.) of this Congress in the verified GovInfo bill-status archive: the same bills and
  the same committee activity as the Legislative Activity counts (`bill_tallies.committee_tallies`). A bill referred
  to more than one committee counts for each, so committee totals add up to more than the Senate's bill count.
- **Sponsorship isn't committee action.** The sponsor's party (Democratic, Republican, Independent) is the party
  the official record lists for the bill's primary sponsor, checked against the record's sponsor line. What the
  committee did comes only from that committee's own activities in the record: "Referred To", "Reported" and
  "Discharged From". No reason is inferred for a bill the committee didn't report.
- **Share reported.** Of the bills referred to the committee, those it reported, for each sponsor's party and in
  total, always with the exact numerator and denominator. Bills the committee reported with no referral on record
  (for example, original bills it wrote) are shown apart and left out of the shares. Discharged bills are shown
  apart and aren't counted as reported.
- **Exact agreement.** `build_site.committee_sponsorship` stops the build unless every committee's split adds up to
  its existing referred, reported and reported-without-referral counts.
- **Cosponsors.** Current cosponsorships of the bills referred to the committee, by the cosponsor's party as the
  record lists it. Withdrawn cosponsorships aren't counted; their number and the bills with no current cosponsor
  are stated.
- **Bill list.** `data/committee_sponsored.json`, loaded only when opened: each bill's number, title, sponsor and
  party, introduction and referral dates, the committee's own action, and, separately labelled, whether it passed
  the Senate or became law. Links go to the bill's page on the site or to Congress.gov.
- **Not covered.** Select and joint committees (for example Intelligence) aren't in the bill records used here,
  so their pages say "Not available" rather than show a figure.

## Who counts as a current senator, term dates, and voting history (December 11, 2026)

- **Current senators** are exactly the senators in the verified roster (`legislators-current.json`, from the
  unitedstates/congress-legislators project, refreshed daily). A senator sworn in after the 50degrees export was made
  is listed from the roster, even if they already have newer, provisional votes. Kevin Hern (R-OK, sworn in November
  30, 2026) was the case that showed this was missing. Anyone else who voted in this Congress stays on the site as
  "not on the current roster", with their votes kept.
- **Term dates** for current senators come from the roster's current Senate term, so a special-election winner shows the
  new term. A former senator whose term the roster ended early is shown as "No longer on the current roster. This term
  was scheduled to end …", never as having ended on a future date. Term dates come from the community-maintained
  unitedstates/congress-legislators roster, and profiles name that source rather than calling it official.
- **Upcoming changes in status (approved by the owner, December 2026).** "Not returning in 2027" and "Governor-elect"
  come only from a manually maintained record, `data/legislative/senator_status.json`. Each entry names official Senate
  sources (senate.gov pages only; the build rejects any other address), says what they show, and gives the date it was
  checked. The first entries were checked on December 13, 2026 against the Senate Employment Office's and the Senate
  Press Gallery's lists of senators-elect and the Senate's Class II list. A departure is never inferred from a term end
  date: a seated senator with no entry keeps the plain "Current term ends …" label. No successor or date is stated
  unless an official source gives it. An entry is shown only while that senator is on the current roster.
- **Official Senate records over the community roster (approved by the owner, December 13, 2026, Issue #33).** When an
  official senate.gov page and the community roster or the legislative files disagree, the official record is used. These
  records are kept by hand in `data/legislative/senator_corrections.json`; each names its senate.gov source, quotes what
  it shows, and gives the date it was checked, and the build refuses an entry without them. The first entries were
  checked on December 13, 2026, and Jon Husted's on December 17, 2026:
  - Alan Armstrong (R-OK): last day **November 30, 2026** (the Senate's Oklahoma page: appointed, served March 24 to
    November 30, 2026; Kevin Hern was sworn in that day). The legislative files gave January 3, 2027.
  - J.D. Vance (R-OH): last day **January 10, 2025** (the Senate's Ohio page: resigned January 10, 2025, having been
    elected vice president). The legislative files gave January 9, 2025.
  - Jon Husted (R-OH): last day **December 15, 2026** (the Senate's Ohio page: appointed, served January 21, 2025 to
    December 15, 2026; the next row, Sherrod Brown (D), begins December 15, 2026). The legislative files, made on
    October 29, 2026, gave November 3, 2026. Approved by the owner on December 17, 2026.
  - Kevin Hern (R-OK): member of the **Health, Education, Labor, and Pensions** committee, listed 12th of 12 majority
    members (the Senate's committee membership page and its list of committee assignments of the 119th Congress). The
    community roster still lists only his former House committees. This entry is used only while the roster doesn't
    list him on that committee, so it retires itself when the roster catches up; the health report then says it can be
    removed, and asks for a recheck by hand if it is still in use after 30 days. The Senate also lists him on Indian
    Affairs, which isn't shown because the site lists standing committees only.
  Hern's membership was checked twice on December 13, 2026, the date of the data snapshot, against both official pages.
  The Senate pages don't show when he was assigned, so, as for every membership, the stored date is the date CivicAlign
  observed him on the official list, not an appointment date.
  **Effect on the committee midpoint (approved by the owner, December 13, 2026).** Counting Hern changes the midpoint
  of the Health, Education, Labor, and Pensions committee because its membership list was corrected. No senator's
  voting score changed, and the calculation is unchanged: the midpoint is still the median of the committee's seated
  members with a score. On the December 13, 2026 snapshot it moved from 47.4 to 56.2 on the site's 0-100 scale
  (−0.051 to 0.124 on Voteview's scale; 22 to 23 members). Jon Husted left the committee when his Senate service ended
  on December 15, 2026, so on the December 18 snapshot it moves from 38.7 to 47.4 (−0.226 to −0.051; 21 to 22
  members).
- **Votes behind a position:** for each senator the site shows how many votes Voteview's DW-NOMINATE estimate
  uses, summed over every Congress and chamber in Voteview's member file. DW-NOMINATE places House and Senate members on
  one scale, so a new senator who served in the House has those votes behind their position too. Voteview counts only
  Yes and No votes and leaves out nearly unanimous roll calls, so this count is not the same as the profile's "Senate
  roll calls this Congress", which counts every recorded position (Yes, No, Present, Not voting), including the newer
  provisional roll calls. Profiles show both, labelled apart, with a short explanation of the difference. The caution
  thresholds below use Voteview's count only.
- **Voting-history display policy (set by the owner, December 2026).** By recorded career votes, counted across House
  and Senate service as Voteview's scores are:
  - **1–99:** the official Voteview score with a red caution, "Very limited voting history — this score may not be reliable yet."
  - **100–299:** the score with a yellow caution, "Limited voting history — interpret cautiously."
  - **300 or more:** the score, shown normally.
  - **No published Voteview score:** "Not enough voting data". A score is never invented or estimated.

  The exact vote count is shown with every score. Each caution is written out and marked ⚠ (and by a dashed ring on
  the Senate chart), so colour is never the only signal. The thresholds are a display policy, not a statistical
  confidence level, and they change no calculation. The national and state population-weighted figures are
  untouched; the separate question of unscored senators in those averages is still open. The supervisor recounts
  every count and caution from the raw file, and fails if the published thresholds aren't the approved policy's.

## AI-written claims and the independent fact checker (December 12, 2026)

The owner's policy for AI-written content:
- **New AI-written claims** (bill facts, and the text of AI explanations) are held off the site until either the
  independent fact checker's AI review finds them Verified against the official text they cite, or a person
  approves them. The build applies this rule (`src/civicalign/factcheck_gate.py`), and the supervisor recounts it
  with separate code.
- **Claims already published on December 12, 2026** (506 bill facts) stay up. The fact checker reports on them
  for review. Nothing removes or rewrites them automatically, and corrections need a person's approval.

How the fact checker works:
- It lives in `factcheck/`, shares no code with this pipeline, and reads only the published site and the official
  sources.
- Every day it compares the published roster, scores, cautions, Senate figures, roll calls, individual votes,
  committees, bill status and the quotes behind bill facts with their sources.
- It recomputes the population-weighted average by the rule documented above. It never changes a calculation.
- Its findings are classified as Verified, Potentially Incorrect, Outdated, Inconsistent or Unable to Verify, each
  with its evidence and sources, serious ones first.

See `factcheck/README.md`.
