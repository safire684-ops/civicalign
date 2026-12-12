# CivicAlign fact checker

An independent check of what the published website says, against the official sources. It **only reports**.
It never changes the website: every correction needs a person's approval.

## Why it's independent

- It reads the **published website** the way a visitor's browser does, plus the official sources directly.
- It doesn't use CivicAlign's code, its stored copies of the sources, or its own verification checks. A test
  fails if it ever imports them. A mistake in the site's pipeline therefore can't hide a mistake here.
- It uses only Python's standard library, public sources and no keys. It costs nothing to run.

## Two stages

| Stage | Where it runs | What it does |
|---|---|---|
| Deterministic | GitHub, every day (`.github/workflows/factcheck.yml`) | Compares published claims with official sources by fixed rules. No AI. |
| AI review | The owner's computer, signed in to Claude Code | Claude reads each AI-written bill claim next to the official text it cites and says whether the text backs it. |

### What the daily deterministic stage checks

| Check | Official source |
|---|---|
| Who is seated, party, state, term end | congress-legislators roster |
| Voting positions, vote counts, red/yellow voting-history cautions | Voteview member file |
| Senate median and population-weighted average, recomputed by the rule in METHODOLOGY.md | Voteview, roster, Census |
| Every roll call's date, counts and result, and whether the result follows from the counts | Voteview roll calls; the Senate's own record settles date differences |
| How each senator voted on each roll call | Voteview votes |
| Committee members and titles | congress-legislators committee membership |
| Bill titles, sponsors, introduction dates, latest actions | GovInfo bill status |
| The quote behind each AI-drafted bill fact appears in the official text it cites | GovInfo bill text, U.S. Code, Federal Register, public laws |
| How current the data is | the site's own dates |

**Not covered yet:** see `COVERAGE.md` for the full map of the website and a suggested order for expanding
the checker. Every report lists these gaps too.

## Results

Each claim is classified as **Verified**, **Potentially Incorrect**, **Outdated**, **Inconsistent** or
**Unable to Verify**. AI-written claims can also be **Material Omission** or **Minor Omission** (see below). Verified items are counted. Every other result is a finding with:
- the claim;
- where it appears on the site;
- the source links;
- what the source says;
- why it was flagged.

Findings are sorted by severity, serious first. Serious means a wrong vote, count, score, party, state, seat,
caution or bill fact.

Each report has three separate parts:
1. **Checked against official sources by fixed rules** (the daily stage), with its findings.
2. **Reviewed by AI**: how many AI-written claims Claude has reviewed, when, and its findings.
3. **Not yet checked**: AI-written claims still waiting for the AI review, any check that didn't run today and
   why, and the parts of the site the checker doesn't cover yet.

Each report also lists:
- how many items each check compared;
- every source read, with the time it was read and a SHA-256 of what came back.

Where reports appear:
- the daily run page and the run's files (`report.md`, `report.json`, kept 90 days);
- one GitHub issue, **CivicAlign fact-check report**. The issue stays open while anything needs review or any check
  didn't run, and closes itself after a fully clean run.

## AI-written claims: the owner's policy (2026-12-12)

- **Claims already published on 2026-12-12** (the 506 bill facts) stay up. The checker reports on them for a
  person to review. Nothing removes or rewrites them automatically. Their keys are in
  `results/published_before_checker.json`.
- **New AI-written claims are held off the site** until either:
  - the AI review finds them Verified; or
  - a person approves them.

  The website's build does the holding (`src/civicalign/factcheck_gate.py`). It reads only the files in `results/`.

A claim's key is a SHA-256 of its bill, wording, quote and source, so any change to it makes a new claim that
needs checking again.

## Running the AI review

On a computer signed in to Claude Code (run `claude` once and sign in if it asks):

    python -m factcheck ai                     # every published AI-written claim without a verdict yet
    python -m factcheck ai --bill hr1 --limit 20
    python -m factcheck ai --bills data/legislative/119/<date>/bills.json   # new claims the site is holding back

How it runs:
- Claude runs with **no tools**: it can't browse, read files or run anything. It also gets no settings, nothing piped in,
  and runs from an empty folder.
- Every API key, server address and cloud-provider setting is removed first, so it can only use the Claude Code
  sign-in, never a paid API. `claude auth status` should say `"authMethod": "claude.ai"`.

What Claude is shown for each claim (numbered sources S1, S2, ...):
- the source the claim cites, in the right version. A fact about the law *without* the bill gets the U.S. Code as
  it stood before this Congress;
- the bill's own section that the fact names, with its amendment text;
- each law that section changes, as it stood before this Congress, around the words the bill strikes;
- for Federal Register documents and public laws, the document's opening (title, agency, dates).

How a verdict is decided:
- Claude splits the claim into every material statement (each number, date, body, condition, effect, attribution).
  For each one it says: supported, contradicted, a material omission, a minor omission, or not in the sources. It
  quotes the source word for word, and for problems explains their significance.
- This program checks each quote really is in that source. If not, or if an omission's significance isn't given,
  that statement counts as "not in the sources".
- The program, not Claude, sets the verdict (owner's classification, 2026-12-12):

| Verdict | Meaning |
|---|---|
| **Potentially Incorrect** | A factual contradiction: the sources say otherwise, the claim overstates them, or credits the wrong body. |
| **Material Omission** | It leaves out a condition that significantly changes the claim's meaning. |
| **Unable to Verify** | The sources don't give enough evidence for some statement (unsupported, not shown false). |
| **Minor Omission** | It leaves out only a narrow exception that doesn't substantially change the overall meaning. |
| **Verified** | Every material statement is supported by official evidence. A materially incomplete claim is never Verified. |

If a claim has several problems, the verdict is the first in this table. Claude also sees the other facts on the
same bill page. An omission that one of them states is recorded as "covered by" that fact and doesn't lower the
verdict, but only if the words Claude copies from that fact really are in it (owner's decision, 2026-12-12).
Contradictions are always judged on the fact alone. Every statement's finding, evidence,
source and significance is kept in the verdict file. Only "Verified" releases a held new claim. An omission of
either kind keeps a new claim held until a person approves it.

Verdicts are appended to `results/ai_verdicts.jsonl`. Review them, then commit them through a pull request. The
next daily report shows them, and the site build uses them to release held claims.

## Approving a claim by hand

To approve a claim by hand, add one line to `results/approvals.jsonl` and commit it through a pull request:

    {"key": "<claim key from the report or ledger>", "approved_by": "<name>", "date": "2026-12-12", "note": "why"}

An approval without `approved_by` doesn't count.

## Running the daily stage yourself

    python -m factcheck run --out factcheck-report            # against the live site
    python -m factcheck run --site demo --out factcheck-report   # against a local build
    python -m unittest discover -s factcheck/tests -t .       # its tests (offline)
