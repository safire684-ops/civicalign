# What the fact checker covers, and what's left

Version 1, December 12, 2026. This is a map of everything the website shows, and whether the fact checker
checks it. Use it to plan the next versions. Every daily report also lists what wasn't checked.

How checking works:
- **Source check:** compared with an official source by fixed rules, every day on GitHub.
- **AI review:** Claude reads a claim next to the official text it cites. This runs on the owner's computer.
- **Not checked:** neither of the above.

## Covered in version 1

| What the site shows | Where | How it's checked | Official source |
|---|---|---|---|
| Who is a current senator, party, state, term end | Senators list, profiles | Source check | congress-legislators roster |
| Voting position and its percentile | Profiles, chart | Source check | Voteview members |
| Vote counts ("N votes, N of them in the Senate this Congress") | Profiles, list | Source check | Voteview members, votes |
| Red/yellow voting-history cautions (100 / 300 votes) | Profiles, list, chart | Source check | Voteview members |
| Senate median and population-weighted average | Senate page | Source check, recomputed by the METHODOLOGY rule | Voteview, roster, Census |
| Roll-call date, totals, totals by party, result | Vote pages | Source check | Voteview roll calls; senate.gov roll-call record when dates differ |
| How each senator voted | Vote pages, profiles, comparisons | Source check | Voteview votes |
| Committee members and titles (chair, ranking member) | Committee pages, profiles | Source check | congress-legislators committee membership |
| Bill title, sponsor, introduction date, latest action | Bill pages | Source check | GovInfo bill status |
| The words each AI-drafted bill fact quotes | Bill pages ("What it would change") | Source check: the quote must appear in the cited text. Facts about the law without the bill are also checked against the U.S. Code edition from before this Congress | GovInfo bill text, U.S. Code, Federal Register, public laws |
| Whether each AI-drafted bill fact is right | Bill pages | AI review (needs the owner's Claude Code sign-in) | Same texts |
| How current the data is | Data dates | Source check against the site's own dates | — |

## Not covered yet, in suggested order

The order puts the most-read and most consequential content first, and the work that reuses the most of
version 1 first.

| # | What the site shows | Where | Why it matters | How it could be checked | Official source |
|---|---|---|---|---|---|
| 1 | Nominations: nominee, position, agency, date received, status, confirmation votes (592) | Nominations, vote pages | Shown with Senate votes; statuses change | Source check of each field. Confirmation votes are already in Voteview | Congress.gov nominations (needs a free key) or Senate executive calendar pages |
| 2 | Plain-language vote meanings ("What a Yes or No vote meant", "What passing or rejecting it means") | Vote pages | Read by most visitors; made by fixed rules from the vote question | Source check that the vote question and type match the Senate's record. AI review of the sentence against that question | Senate roll-call pages (senate.gov), Voteview |
| 3 | Official bill summaries (Congressional Research Service) and bill text links | Bill pages | Copied text; could be for the wrong version | Source check that the summary is the official one for that bill version | GovInfo bill status (summaries section) |
| 4 | Committee roll calls: motion, result, tally, tally by party (537) | Committee pages | Counts and results, like floor votes | Source check of counts and results | Committee records cited in each vote's `source`; Congressional Record |
| 5 | Committee bill flow and sponsor counts | Committee and Senate pages | Derived counts | Recount from official bill status | GovInfo bill status |
| 6 | Senators' "in the Senate since" dates and displayed names | Profiles | Factual identity details | Source check | congress-legislators roster (all terms) |
| 7 | The site's explanations of differences between Voteview and the Congressional Record (3 votes) | Vote pages, Data checks | The site says why its count differs | Source check of the quoted Record text | GovInfo Congressional Record |
| 8 | Cost estimates linked on bill pages | Bill pages | Link to the right estimate | Source check that each link is the CBO estimate for that bill | CBO / GovInfo bill status |
| 9 | State population figures and state survey estimates | State pages | Inputs to state views | Source check of population. Survey estimates are research data with no official source: report as Unable to Verify | Census; American Ideology Project data |
| 10 | Fixed site wording: About pages, methodology, "How to read it", "What we can't show yet", finances note | About pages | General claims about Congress and the data | AI review, one sentence at a time, against cited sources. Anything without a source becomes Unable to Verify | Sources cited on each page |
| 11 | Photos | Profiles | Wrong photo = wrong person | Source check that each photo file is the official one for that senator | congress-legislators / official images |

## Limits that stay

- **Voteview is the main source for votes and scores.** Where Voteview differs from the Senate's own record,
  the checker reports the difference and doesn't decide which is right.
- **The AI review needs the owner's computer to be on and signed in to Claude Code.** Until it runs, every
  report lists the claims still waiting.
- **Laws a bill refers to are fetched only when cited by U.S. Code number** next to the quoted words (for example
  "(52 U.S.C. 20102(b)(2)(B)(ii))"). A law named only by its title, a Statutes at Large page or an uncodified note
  isn't fetched yet, and only the two nearest such citations are fetched per claim.
- **Qualifying words are found by fixed phrases** ("except as provided", "unless", "subject to", "only if", "provided
  that", "to the extent") near the quoted words. A limit worded another way (for example "does not apply to") still
  depends on the AI noticing it.
- **Research estimates** (the voting scale itself, survey-based state estimates) can be recomputed from their
  published data. They can't be proven "true".
