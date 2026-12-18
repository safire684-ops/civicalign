# From the 119th to the 120th Congress (January 3, 2027)

The 120th Congress begins at noon on January 3, 2027. Two different things happen, on different schedules:

1. **The roster changes on January 3.** Returning senators start new terms, departing senators leave, newly elected
   senators are sworn in, and seats can sit vacant for days or weeks. CivicAlign follows this automatically. No one
   has to do anything.
2. **The 120th Congress's data arrives later.** Voteview scores and roll calls, official bill records and a 50degrees
   export for the 120th appear only after the new Senate starts voting. Switching the site to the 120th is a
   deliberate change, made once that data exists (see "Switching to the 120th" below).

## What happens automatically on January 3

The daily update keeps running on the 119th Congress's data with the new roster. Before it builds anything, the
snapshot check (`civicalign.agents.verify`, with the seat and vote checks in `agents/seats.py`) asks precise questions
about each senator and each roll call. It no longer asks for a fixed number of scored senators: the old "at least 80
scored" rule would have stopped every update after January 3, when about 18 seats change hands and a vacancy or two
takes the count below 80.

| Change | What the check does | What the site does |
|---|---|---|
| A senator's term ends and they leave | Allowed: the last accepted roster shows their term ended. | Listed under "not on the current roster", with every vote and their score kept. |
| A senator leaves before their term ends (death, resignation, an appointment ended by an election) | **Stops the update** until an official record confirms it (see below). The roster file alone is never enough. | The last good site stays up. |
| A new senator is sworn in | Allowed: fewer than 30 roll calls since they took their seat. Their votes must still be recorded on every roll call held since. | Listed as a current senator. No Voteview score yet: "Not enough voting data", never an empty, estimated or borrowed number, and no caution. Once Voteview publishes a 119th-Congress score, the voting-history display policy applies unchanged (red caution on 1–99 career votes, yellow on 100–299). |
| A returning senator starts a new term | Allowed. Their state must not change. | The new term dates appear the day the roster records them. |
| A seat is vacant | Allowed, up to five, with one or two senators in every state. | The weighted average follows the documented rule. |
| The roster source hasn't caught up (it still shows terms that ended) | **Stops the update.** A special-election term past its estimated end is only reported: it lasts until the winner is sworn in. | The last good site stays up. |
| The roster lists someone before their term starts | **Stops the update.** | The last good site stays up. |
| A seated senator's vote is missing from a roll call held after they took their seat, a roll-call number is missing, or a roll call records fewer than 95 senators | **Stops the update.** | The last good site stays up. |
| More than two senators have a full voting record but no score | **Stops the update** (the member file looks broken). One or two is reported as "awaiting Voteview's estimate". | — |
| Committee lists still name departed senators | Reported. Someone listed who never sat in this Congress **stops the update**. | Committees show only seated senators. |
| Voteview publishes 120th-Congress rows | Nothing changes until the deliberate switch. | Positions, this Congress's vote counts, averages and medians stay the 119th's. Career vote totals count every recorded vote in Voteview's member file (the documented definition), so they grow when the 120th's votes are added. |

When a check stops the update, nothing is rebuilt or published, the accepted roster doesn't move, and the data alert
issue names the check that failed and why.

### Confirming an early departure (the one step that needs a person)

`data/legislative/roster_departures.json` holds the official records that confirm a senator left before their term
ended. It starts empty. Add a line only from an official source (senate.gov, a governor's or state election office's
record, or the Congressional Record), never from news reports:

```json
{"bioguide": "X000000", "name": "...", "state": "XX", "left_on": "YYYY-MM-DD", "reason": "resigned",
 "official_source": "https://...", "confirmed_by": "...", "confirmed_on": "YYYY-MM-DD"}
```

### Matching departed senators' past votes

The official Senate vote records name senators by their Senate (LIS) id. The pipeline matches those ids through the
roster, so a departed senator's id would be lost when they leave the roster, and matching by name fails on everyday
first names ("Mitch", "Tommy", "Dan", "Tom"). The rehearsal found this would have marked 58 verified votes as failed on
January 3 and stopped the update. The accepted roster (`data/legislative/roster_accepted.json`, written by the check
and committed only when the whole run passes) now keeps each departed senator's id, so their past votes stay matched
exactly. It needs at least one accepted daily run before January 3 to record the ids.

### New senators' photos

About 18 new senators arrive on January 3, and each needs an official photo downloaded. Before this change, a brief
network error during that download left a new senator neither photographed nor listed as having no photo, so the photo
test and the supervisor stopped the whole update (the rehearsal hit this with 2 of 17 test senators). Now a senator
with no saved photo whose download fails is listed under `retry` in `data/photos/PHOTOS.json`, with the error and the
date it started. The site shows their initials, the About page says the photo couldn't be downloaded on the last
update, the health report names them, and every run asks again until the photo arrives. Senators who already have a
photo keep it. "No official photo" still means only that the sources answered and have none.

**Watch during the first week:**
- The [data alert issue](https://github.com/safire684-ops/civicalign/issues?q=%22CivicAlign+data+alert%22) and each daily run's "Data checks" summary.
- New senators, vacancies and senators awaiting a score are listed in the snapshot check's output.
- If a run fails, the last good site stays published and the alert says why.

## What stays on the 119th until the switch

- **Votes, bills, positions:** floor votes, bills, nominations and Voteview positions remain the 119th Congress's, and
  the site says "119th Congress".
- **New senators:** they have no 119th-Congress Senate votes, so they show "Not enough voting data" until the switch. A new senator who served in the House this Congress also has no *Senate* row for the 119th, so they get no position either; CivicAlign never borrows their House row.
- **Weighted average:** a new, unscored senator is left out of the population-weighted average, never given a value. Their share of their state's weight is left out too (the documented rule; see the decisions table).
- **Committee midpoints:** use seated members only.

## Switching to the 120th (a reviewed change, not automatic)

**Do it only when all of these are true:**
- [ ] Voteview publishes `S120_rollcalls.csv`, `S120_votes.csv` and 120th-Congress Senate rows in `HSall_members.csv` with
      first-dimension scores for most seated senators.
- [ ] GovInfo publishes `BILLSTATUS/120/` archives.
- [ ] The 50degrees operator can produce `civicalign export 120` (or the site runs without a legislative export for a
      while, with that clearly labelled).

**Then, on a branch:**
1. Set `congress: int = 120` in `src/civicalign/config.py`. Source URLs, file names and data folders all derive from it.
2. Check what's still pinned to 119:
   ```
   grep -rn "119" src scripts tests .github --include=*.py --include=*.yml --include=*.html
   ```
   Expected hits:
   - site text ("119th Congress");
   - the Congress.gov link pattern in the committee bill list;
   - `prepare_50degrees_publish.py --congress`;
   - the partner workflow's `drops/119/` path;
   - tests that pin 119th-Congress facts (named senators, roll call ids such as 119-2-92). Keep those as fixtures or skip them for 120.
3. Run `scripts/update.sh`. Engine B's versioned tables are keyed by Congress, so 119th records are kept.
4. Run `scripts/rehearse_congress_transition.py` on a copy to confirm a mid-Congress roster change still works.
5. Run the full branch workflow (all tests and the supervisor). Review the site at desktop and phone width.
6. Merge only with the owner's approval, then confirm the live site.

## Keeping the 119th Congress available after the switch

The site describes one Congress at a time and never combines votes from different Congresses. Nothing is deleted at
the switch: the 119th's raw snapshot history, versioned records (`data/ideology`, keyed by Congress) and legislative
export (`data/legislative/119/`) all stay in the repository. What needs a **decision by the owner** is how
visitors reach the 119th once the site shows the 120th:
- **(a)** Publish a frozen copy of the final 119th-Congress site at a fixed address such as `/congress/119/`, built from
  the last verified 119th snapshot and linked from About. This is simple, nothing mixes, and nothing changes.
- **(b)** Add a Congress selector that rebuilds each Congress from its own records. This is more work, and it needs a
  methodology review of how positions are described across Congresses.

## Decisions and data still needed

| Question | Needed from | Default until decided |
|---|---|---|
| How the 119th stays reachable after the switch ((a) or (b) above) | Owner | No switch yet; the 119th stays live |
| Unscored senators in the population-weighted average: the documented rule leaves an unscored senator's share of their state out. METHODOLOGY.md lists this as an open question. The alternative gives the state's whole weight to the scored colleague. | Owner (methodology) | The documented rule, unchanged |
| A 50degrees export for the 120th | 50degrees operator | Stay on the 119th export |
| Announced retirements and election results | An authoritative source | A hand-entered record from official Senate lists (`data/legislative/senator_status.json`, see METHODOLOGY.md); otherwise term end dates from the roster only |

## Rehearsing again

`scripts/rehearse_congress_transition.py` runs ten scenarios, each on its own scratch copy of the working tree and its
verified snapshot. Nothing is published. Each scenario states in advance whether the update must continue or stop, and
which check must stop it:

| Scenario | Expected |
|---|---|
| December 31, nothing changes | continues |
| January 3, before 120th data exists: terms end and senators are replaced by new ones with no votes, the rest start new terms, a special-election seat changes hands, two vacancies with confirmed departures, committee lists still naming departed senators, and every third new senator's photo download fails | continues; departed senators keep their votes and scores; new senators unscored; continuing senators' scores unchanged; failed photo downloads listed to retry, shown with initials and named in the health report |
| Days later, Voteview adds 120th-Congress rows | continues; every position, average and median unchanged |
| Two seats empty with no official record of the departures | stops |
| A continuing senator vanishes from the roster | stops |
| January 4, roster source still showing the 119th Senate | stops |
| A committee lists someone who never sat in this Congress | stops |
| A senator's vote is missing from a roll call | stops |
| A roll call is missing from the roll-call file | stops |
| January 3 with the photo source down for every new senator, back the next day | continues; all listed to retry with initials; the next run saves every photo and clears the retries |

The photo step in the rehearsal never uses the network: each copy gets planned answers (download fails, no photo, or a
photo arrives), so photo failures are tested on purpose rather than by chance.

Run it with fresh data shortly before January 3 (it takes about 15 minutes with the test suite):

```
PYTHONPATH=src python scripts/rehearse_congress_transition.py /tmp/civicalign-rehearsal
```
