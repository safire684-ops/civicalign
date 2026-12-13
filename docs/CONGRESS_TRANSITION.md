# From the 119th to the 120th Congress (January 3, 2027)

The 120th Congress begins at noon on January 3, 2027. Two different things happen, on different schedules:

1. **The roster changes on January 3.** Returning senators start new terms, departing senators leave, newly elected
   senators are sworn in, and seats can sit vacant for days or weeks. CivicAlign follows this automatically. No one
   has to do anything.
2. **The 120th Congress's data arrives later.** Voteview scores and roll calls, official bill records and a 50degrees
   export for the 120th appear only after the new Senate starts voting. Switching the site to the 120th is a
   deliberate change, made once that data exists (see "Switching to the 120th" below).

## What happens automatically on January 3

The daily update keeps running on the 119th Congress's data with the new roster. It was rehearsed against a
changeover roster with three departures, three new senators with no Voteview record yet, one vacant seat and an
out-of-date committee file. Every step, every test and every supervisor check passed:

| Change | What the site does |
|---|---|
| A senator leaves | Listed under "not on the current roster", with every vote kept. Their profile says their term ended (or "No longer on the current roster" if it was cut short). |
| A new senator is sworn in | Listed as a current senator, with term dates from the roster. No Voteview score yet: shown as "Not enough voting data", never as an empty, estimated or borrowed number. Once Voteview publishes a score, the voting-history display policy applies: a red caution on 1–99 career votes, a yellow caution on 100–299, and none from 300. Their photo appears once an official one is published, with initials until then. |
| A returning senator starts a new term | The new term dates appear the day the roster records them. |
| A seat is vacant | Allowed. The update checks that every state still has one or two senators and that no more than five seats are empty. More than that looks like a broken file, and the last good site stays up. |
| Committee lists still name departed senators | Committees show only seated senators. Until the Senate reorganizes its committees, the snapshot check reports how many listed members are no longer seated. Someone listed who never sat in this Congress still stops the update. |

**Watch during the first week:**
- The [data alert issue](https://github.com/safire684-ops/civicalign/issues?q=%22CivicAlign+data+alert%22) and each daily run's "Data checks" summary.
- Vacancies are reported in the snapshot verification step.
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

`scripts/rehearse_congress_transition.py` copies the working tree to a scratch folder and edits its roster like a
changeover: three departures replaced by test senators with no Voteview record, plus one vacancy. It then runs every
pipeline step, the tests and the supervisor there, and nothing is published. Run it with fresh data shortly before
January 3:

```
PYTHONPATH=src python scripts/rehearse_congress_transition.py /tmp/civicalign-rehearsal
```
