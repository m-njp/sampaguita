# Findings and next plans

Written 2026-12-31. This is the current roadmap. The commands are in [runbook.md](runbook.md), and [evidence.md](evidence.md)
lists what is not in the repository.

## In short

- Sampaguita reads the Cagayan and Region I statements it was built on reliably. It is not yet proven on any other region or on companies.
- A new reader was built to understand unfamiliar wording. It failed a safety gate, so the current model stays in use.
- The next step is 100 questions on the [Teach page](../results/dashboard/Teach.html). Anyone who knows COA accounting can help.

## What works

| Finding | Result | Record |
|---|---|---|
| Audited figures | 298 of 308 right, the other 10 rightly left blank, 0 wrong | `results/dashboard/development/ladder.json` |
| Audited highlights | 330 of 330 right | same |
| Moved columns, taller titles, prior year first | 1,345 of 1,347 figures right, 2 blank, 0 wrong | `results/stressTests/layoutStress.json` |
| Amounts in thousands, or one fund only | All left blank instead of read wrongly | same |
| Two digits swapped, workbook with formulas | 247 of 247 found | same |
| Two digits swapped, typed numbers only | 234 of 247 found (188 before) | same |
| False alarms on 33 clean workbooks | 0 | same |

The answer key was reviewed by AI only. The digit errors were planted by us, so they are not proof about real mistakes.

## What it found in the real statements

The Discrepancy Review holds 290 findings: 225 for Cagayan and 65 for Region I. A finding needs an explanation. It is not proof of
wrongdoing.

Out of 5,408 totals checked in 271 workbooks, these do not add up:

| Town | Year | Where | Gap |
|---|---|---|---|
| Santa Teresita | 2014 | Total liabilities and equity, cell E40. It also differs from total assets | ₱45,000.00 |
| Tuao | 2022 | Total current liabilities and total liabilities, off by the same amount in opposite directions. Repeated in the 2023 report | ₱263.67 |
| Lasam | 2014 | Total liabilities, cell G31 | ₱0.10 |

800 accepted figures come from sheets that do not say whether they cover all funds of the town. They are now labelled "Exact Math, Scope
Not Stated" instead of "Proven". The list is `results/stressTests/scopeNotStated.csv`.

## What does not work yet

| Weakness | Measured | Meaning |
|---|---|---|
| New wording | The model in use accepts 73 of 528 reworded lines | Safe, but it misses figures in unfamiliar statements |
| Company wording | 634 of 1,347 figures read, 713 blank, 0 wrong | Not ready for companies |
| Sheets without titles | 66 of 1,347 figures read, the rest blank | A person must say which statement it is |
| Two lines exchanged in one group | About 3 in 10 noticed (35 and 32 of 116) | The total still adds up, so arithmetic cannot see it |
| Personnel booked as other operating expenses | Town history scores 0.739, where 0.5 is chance and 1 is perfect | Good for deciding what to read first, not for publishing |
| Inflated property values | Town history scores 0.511 | No better than chance |

## The new reader

It reads a whole statement at once and matches each line to a written definition. Both models saw the same lines.

| Accepted correctly | Model in use | New reader |
|---|---|---|
| One line reworded (528) | 73 | **156** |
| Paraphrased wording (67) | **60** | 30 |
| Captions split over two rows (192) | **164** | 52 |
| Sealed test, foreign statements (27) | **7** | 0 |

- **Why it was refused:** it accepted 2 of 300 nonsense lines as "surplus". The model in use accepted none. The rule, set before the test,
  was no more wrong acceptances than the model in use.
- **It also left 4 audited figures blank.** None were wrong.
- **What is promising:** before the caution rules, its first choice was right on 496 of 528 reworded lines, against 342.
- **What is missing:** its confidence does not separate right from wrong well enough, so it must stay silent too often.

## Compared with COA's own reports

- 1,496 observations were cut word for word from all 348 Cagayan summaries and sorted into 13 types.
- 117 town-years have a Sampaguita finding. COA wrote about something possibly visible in a statement for 76.1% of them. Luck alone would
  give 69.5%. About 50 comparisons were made, so this small difference is not evidence.
- One amount matches to the centavo: Rizal 2025, ₱377,615.12.
- **Do not present COA's reports as proof that Sampaguita is right.** COA writes mostly about conduct. Sampaguita checks printed arithmetic.
- The types matched 36 of 42 labels that Claude wrote beforehand. No person has checked them yet.

## Next plans, in order

The order matters. A freeze locks the reader's files as well, so all training comes before it.

### 1. People teach it

- **Open to anyone who knows COA accounting:** answer the 40 statement lines and 60 COA findings on the Teach page, then press Save Answers. "Not Sure" is allowed.
- **Then:** `run.py feedback FILE`, and `run.py observation-types` again.
- **Done when:** the answers are stored in `reference/humanFeedback.jsonl` and people's agreement with the COA types is reported.

### 2. Repair the reader's confidence

- Collect a new sealed test from statements never used before, and seal it before any training. The last one is used up.
- Add plain non-accounting lines to what it learns to refuse. Do not use the lines from the 300-line test.
- Add the Teach answers and more real captions, then retrain all five parts. The last training took about 40 minutes.
- Ideas to test, not yet tried: set its confidence on outside wording, or accept a line only when both models agree.
- **Done when:** every existing gate passes and the reader accepts more of the new sealed test than the model in use. The second rule is
  new, because the old gate did not look at outside statements.
- **If it fails again:** keep the model in use and go on. Steps 3 to 5 do not depend on it.

### 3. Check that people understand the findings

- Show 5 to 10 people without accounting training a few cards. Ask what is wrong and where.
- **Done when:** the results are written down and unclear wording is fixed.

### 4. Freeze and blind test

A freeze records the fingerprint of every file that can change a result, so nobody can quietly adjust the system afterwards. The
blind test then runs that locked system once on towns it has never seen, and the score is reported whatever it is.

- The rules of the test are written down and published before the freeze.
- **Owner decides** when to run `run.py freeze write`. The test files stay closed until then.
- The test uses towns outside Regions I and II, and its result counts whatever it is. It can be run only once on those files.
- **Done when:** the result is recorded against those rules.

### 5. New regions, then companies

- Add one region at a time, and test it before changing anything for it.
- Companies come last. They need their own account list, because municipal accounts do not fit them.
- **Done when:** each region has its own measured result.

### 6. The study and the pitch

- Base them on the blind test, not on Cagayan, where the system was developed.
- Ask an accountant or auditor to check a sample of the answer key. Until then, call it AI-reviewed.
- Include what failed. The list above is part of the evidence.

## Decisions for the owner

1. Who can answer the Teach page.
2. Whether step 2 starts now or waits for those answers. Waiting is recommended, because one retraining can then use both.
3. When to freeze and run the blind test.
4. Who can check the answer key as an accountant or auditor.

## Kept as it is

- The model proposes, arithmetic decides, and unproven figures stay blank. No model ever receives a peso amount.
