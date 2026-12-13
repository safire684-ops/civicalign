# Website corrections prepared for approval (December 12, 2026)

**Nothing here is published yet.** Each correction is a line in `factcheck/results/corrections.jsonl` with `approved_by` left empty, so the site shows the current wording until the owner approves it. The legislative drop that holds the original facts is not edited, and the earlier review findings are kept as they are.

These are the four findings from PR #31, with the owner's refinements, plus the S. 1383 fact 14 correction from PR #28 that the owner asked to handle together with fact 7.

**How each was checked:**
- Every proposed word comes from official text on govinfo.gov.
- The program found each new quote in its official source.
- A test confirms each `before` is exactly the wording on the site today.
- Approving all five would change only these five facts' wording. No other fact, bill field or calculation changes, and the fact numbers, sections and sides stay the same.

| # | Fact | Finding | What changes |
|---|---|---|---|
| 1 | S.J.Res. 124 fact 6 | Potentially Incorrect | claim |
| 2 | S. 1383 fact 1 | Material Omission | claim and quote |
| 3 | S. 1383 fact 7 | Material Omission | claim and quote |
| 4 | S. 1383 fact 14 | Material Omission | claim |
| 5 | S. 9 fact 5 | Material Omission | claim and quote |

## 1. S.J.Res. 124, fact 6 (Potentially Incorrect)

*From:* PR #31, Part A, item A1

**Why:** The fact repeated the resolution's description of the law as if it were the law. The resolution's finding says "imminent engagement in hostilities"; the law says "engaged in hostilities outside the territory of the United States". The new wording keeps the attribution to the resolution and states what the law itself says.

**Before (published now):**

> S.J.Res. 124 notes that a federal law (section 1013 of the Department of State Authorization Act, Fiscal Years 1984 and 1985) gives a faster path to a vote, "expedited procedures", to any bill or joint resolution removing U.S. forces from imminent fighting that Congress has not approved.

**After (proposed):**

> S.J.Res. 124's findings say that a federal law (section 1013 of the Department of State Authorization Act, Fiscal Years 1984 and 1985) gives a faster path to a vote, "expedited procedures", to any bill or joint resolution requiring the removal of U.S. forces from "imminent engagement in hostilities" without a declaration of war or a law specifically allowing it. The law itself (50 U.S.C. 1546a) is worded differently: it covers the removal of U.S. forces "engaged in hostilities outside the territory of the United States", and it does not mention imminent hostilities.

**Quote shown under "Show the source":** unchanged. Source stays `bill`.

**Official sources:**

- [S.J.Res. 124, Sec. 1(5) (the resolution's finding)](https://www.govinfo.gov/content/pkg/BILLS-119sjres124is/html/BILLS-119sjres124is.htm): "requiring the removal of United States Armed Forces from imminent engagement in hostilities without a declaration of war or specific statutory authorization"
- [50 U.S.C. 1546a](https://www.govinfo.gov/link/uscode/50/1546a?year=2024&link-type=html): "Any joint resolution or bill introduced in either House which requires the removal of United States Armed Forces engaged in hostilities outside the territory of the United States, its possessions and territories, without a declaration of war or specific statutory authorization shall be considered in accordance with the procedures of section 601(b)"

## 2. S. 1383, fact 1 (Material Omission)

*From:* PR #31, Part A, item A2

**Why:** The fact said every applicant must hand in the documents with the application. The bill sets a separate rule for people who use a mail registration form: they are not registered until they show the documents in person by the State's deadline, or at the polls in States with registration at the polls. The rewrite states the general rule and the mail rule together so they don't contradict each other. The process for people who lack documents (F4) and the military exception (F17) are already explained on the page.

**Before (published now):**

> S. 1383 changes the National Voter Registration Act so a State may not accept an application to register to vote in federal elections unless the applicant hands in documents proving U.S. citizenship with it.

**After (proposed):**

> S. 1383 changes the National Voter Registration Act to require documents proving U.S. citizenship to register to vote in federal elections. Applicants generally must present the documents with their application. People who apply with the national mail registration form or a State's own mail form are not registered until they show the documents in person to election officials by the State's registration deadline or, in States that allow registering at the polls, at the polling place by election day.

**Quote shown under "Show the source":** changed. Source stays `bill`.

Before:

> Under any method of voter registration in a State, the State shall not accept and process an application to register to vote in an election for Federal office unless the applicant presents documentary proof of United States citizenship with the application.

After:

> Under any method of voter registration in a State, the State shall not accept and process an application to register to vote in an election for Federal office unless the applicant presents documentary proof of United States citizenship with the application. ... An applicant who submits the mail voter registration application form prescribed by the Election Assistance Commission pursuant to section 9(a)(2) or a form described in paragraph (1) or (2) of subsection (a) shall not be registered to vote in an election for Federal office unless— (A) the applicant presents documentary proof of United States citizenship in person to the office of the appropriate election official not later than the deadline provided by State law for the receipt of a completed voter registration application for the election; or (B) in the case of a State which permits an individual to register to vote in an election for Federal office at a polling place on the day of the election ... the applicant presents documentary proof of United States citizenship to the appropriate election official at the polling place not later than the date of the election.

**Official sources:**

- [S. 1383 (EAH), Sec. 2(b), new NVRA Sec. 4(b)](https://www.govinfo.gov/content/pkg/BILLS-119s1383eah/html/BILLS-119s1383eah.htm): "the State shall not accept and process an application to register to vote in an election for Federal office unless the applicant presents documentary proof of United States citizenship with the application"
- [S. 1383 (EAH), Sec. 2(d), new NVRA Sec. 6(e)(1)](https://www.govinfo.gov/content/pkg/BILLS-119s1383eah/html/BILLS-119s1383eah.htm): "shall not be registered to vote in an election for Federal office unless-- "(A) the applicant presents documentary proof of United States citizenship in person to the office of the appropriate election official not later than the deadline provided by State law"

## 3. S. 1383, fact 7 (Material Omission)

*From:* PR #31, Part A, item A3

**Why:** The fact stated the mail-ballot ID rule as if it applied to every mail ballot. The bill exempts two groups. The rewrite names them briefly; F14 (corrected below) explains exactly who they are, so the details aren't repeated.

**Before (published now):**

> Under S. 1383, a mail or other not-in-person ballot in a federal election counts only with a copy of a valid photo ID, or the last four digits of the voter's Social Security number plus a State form swearing the voter could not get a copy of a photo ID despite reasonable efforts.

**After (proposed):**

> Under S. 1383, a mail or other not-in-person ballot in a federal election counts only with a copy of a valid photo ID, or the last four digits of the voter's Social Security number plus a State form swearing the voter could not get a copy of a photo ID despite reasonable efforts. Two groups are exempt: absent uniformed services voters and certain elderly or disabled voters.

**Quote shown under "Show the source":** changed. Source stays `bill`.

Before:

> may not accept any ballot for an election for Federal office provided by an individual who votes other than in person unless the individual submits with the ballot— (i)a copy of a valid photo identification; or(ii)the last four digits of the individual's Social Security number and an affidavit developed and made available to the individual by the State attesting that the individual is unable to obtain a copy of a valid photo identification after making reasonable efforts to obtain such a copy.

After:

> except as provided in subparagraph (B), the appropriate State or local election official may not accept any ballot for an election for Federal office provided by an individual who votes other than in person unless the individual submits with the ballot— (i)a copy of a valid photo identification; or(ii)the last four digits of the individual's Social Security number and an affidavit developed and made available to the individual by the State attesting that the individual is unable to obtain a copy of a valid photo identification after making reasonable efforts to obtain such a copy.

**Official sources:**

- [S. 1383 (EAH), Sec. 3, new HAVA Sec. 303A(b)(2)](https://www.govinfo.gov/content/pkg/BILLS-119s1383eah/html/BILLS-119s1383eah.htm): "except as provided in subparagraph (B), the appropriate State or local election official may not accept any ballot for an election for Federal office provided by an individual who votes other than in person unless"

## 4. S. 1383, fact 14 (Material Omission)

*From:* PR #28, Part A, item 5 (same wording); confirmed by the recheck (PR #30)

**Why:** The fact described the second exception as covering any voter with a federal right to vote other than in person because of age or disability. The law the bill cites gives that right only to elderly or disabled voters assigned to a polling place that is not accessible, who ask in advance. The wording is the same as proposed in PR #28; the military wording matches F17 on the same page.

**Before (published now):**

> S. 1383's mail-ballot ID rule does not apply to absent members of the military (absent uniformed services voters) or to voters with a federal right to vote other than in person because of age or disability.

**After (proposed):**

> S. 1383's mail-ballot ID rule does not apply to absent uniformed services voters, such as members of the military voting away from home. It also does not apply to an elderly or disabled voter who is assigned to a polling place that is not accessible and, after asking in advance, is given another way to vote on election day.

**Quote shown under "Show the source":** unchanged. Source stays `bill`.

**Official sources:**

- [S. 1383 (EAH), Sec. 3, new HAVA Sec. 303A(b)(2)(B)](https://www.govinfo.gov/content/pkg/BILLS-119s1383eah/html/BILLS-119s1383eah.htm): "an individual provided the right to vote otherwise than in person under section 3(b)(2)(B)(ii) of the Voting Accessibility for the Elderly and Handicapped Act (52 U.S.C. 20102(b)(2)(B)(ii))"
- [52 U.S.C. 20102(b)(2)(B)](https://www.govinfo.gov/link/uscode/52/20102?year=2024&link-type=html): "assures that any handicapped or elderly voter assigned to an inaccessible polling place, upon advance request of such voter (pursuant to procedures established by the chief election officer of the State)— (i) will be assigned to an accessible polling place, or (ii) will be provided with an alternative means for casting a ballot on the day of the election"

## 5. S. 9, fact 5 (Material Omission)

*From:* PR #31, Part A, item A4

**Why:** The fact presented a hearing as the only step before a funding cutoff. The law also requires a formal finding on the record, a full written report to the House and Senate committees, and a 30-day wait after that report. F6 on the same page already covers the other step (notice and trying voluntary compliance first).

**Before (published now):**

> Title IX, the federal ban on sex discrimination in federally funded education, is enforced by the federal agencies that fund education. After a chance for a hearing, an agency may end or refuse funding for the specific program found to break Title IX. It may also use other means the law allows.

**After (proposed):**

> Title IX, the federal ban on sex discrimination in federally funded education, is enforced by the federal agencies that fund education. An agency may end or refuse funding for the specific program found to break Title IX, but only after a chance for a hearing and a formal finding on the record that the recipient is not complying. The cutoff cannot take effect until 30 days after the agency sends a full written report on it to the House and Senate committees that oversee the program. The agency may also use other means the law allows.

**Quote shown under "Show the source":** changed. Source stays `20 U.S.C. 1682`.

Before:

> Compliance with any requirement adopted pursuant to this section may be effected (1) by the termination of or refusal to grant or to continue assistance under such program or activity to any recipient as to whom there has been an express finding on the record, after opportunity for hearing, of a failure to comply with such requirement, but such termination or refusal shall be limited to the particular political entity, or part thereof, or other recipient as to whom such a finding has been made, and shall be limited in its effect to the particular program, or part thereof, in which such noncompliance has been so found, or (2) by any other means authorized by law

After:

> Compliance with any requirement adopted pursuant to this section may be effected (1) by the termination of or refusal to grant or to continue assistance under such program or activity to any recipient as to whom there has been an express finding on the record, after opportunity for hearing, of a failure to comply with such requirement, but such termination or refusal shall be limited to the particular political entity, or part thereof, or other recipient as to whom such a finding has been made, and shall be limited in its effect to the particular program, or part thereof, in which such noncompliance has been so found, or (2) by any other means authorized by law ... the head of the Federal department or agency shall file with the committees of the House and Senate having legislative jurisdiction over the program or activity involved a full written report of the circumstances and the grounds for such action. No such action shall become effective until thirty days have elapsed after the filing of such report.

**Official sources:**

- [20 U.S.C. 1682](https://www.govinfo.gov/link/uscode/20/1682?year=2024&link-type=html): "to any recipient as to whom there has been an express finding on the record, after opportunity for hearing, of a failure to comply with such requirement"
- [20 U.S.C. 1682](https://www.govinfo.gov/link/uscode/20/1682?year=2024&link-type=html): "a full written report of the circumstances and the grounds for such action. No such action shall become effective until thirty days have elapsed after the filing of such report."

## How this fits with PR #28 and PR #31

- **S. 1383 fact 14** is PR #28, Part A, item 5. The wording here is the same as proposed there. If this PR is approved, that item is done, and PR #28 doesn't need a separate change for it.
- **S. 9 fact 6** (PR #28, Part C, item 7, optional) would add the formal finding and hearing to fact 6. Fact 5 now states them, so that addition would repeat it. Recommendation: drop PR #28's optional item for fact 6.
- **S. 1383 facts 8 and 12** (PR #28, Part A, items 6 and 8) are different facts on the same page. They don't overlap with these changes and still wait for the owner's decision.
- **S. 1383 facts 4 and 17** are unchanged. They already explain the process for people without documents and the military exception, so fact 1 doesn't repeat them.
- **PR #31's other parts** (optional minor omissions and disagreements) are not included here.

## To publish (after the owner approves)

1. Fill in `approved_by` and `date` on each approved line of `factcheck/results/corrections.jsonl`. Lines left empty stay proposals.
2. Merge. The daily build applies only the approved lines, and its independent check confirms that exactly those facts changed.
3. Check the published page.
