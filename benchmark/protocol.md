# Benchmark protocol

Written 24 December 2026 and committed before any case was drawn, read or tested. The git history shows the order. Changes after the draw are listed at the end with a reason.

## Question

NHTSA opened investigations into many vehicle problems. Using only complaints that were public before each one opened, would Precursor have flagged the same vehicles? How does that compare with NHTSA's own component codes and with plain word search?

## Pool

Preliminary evaluations (`PE`) in the official investigations file that meet every rule:

1. Opened from 1 January 2015 to 31 December 2025.
2. At least one named model has 100 or more complaints, for the investigated model years, visible in the 36 months before the opening month. Without complaints there is nothing to test. This also removes most equipment, trucks and buses.
3. The subject line names a failure. Subjects about recall handling or paperwork are skipped, and each skip is listed.

## Draw

Cases are ordered by the SHA-256 of `20261224|<action number>`. We take the first 12 that meet the rules. Nobody chooses. If daily limits stop us finishing, we report the cases completed in draw order and say how many were not run.

## For each case

- **Mechanism.** Written from the subject line only, before looking at any complaint, the investigation's summary or any recall. It uses the same file format as every other mechanism.
- **Window.** Complaints visible in the 36 months before the month the investigation opened. The opening month is excluded.
- **Vehicles.** Every vehicle in the file with a model year inside the investigated range, limited to the ten most recent of those years.
- **Reading.** The same models, prompts, settings and quote checks as the main analysis. If the filter selects more than 2,000 complaints, a random 2,000 are read, chosen by a hash of the complaint number. The choice ignores the vehicle, so it lowers our chance of finding a signal but does not favour any vehicle.
- **Test.** The settings in `config/precursor.yaml`, unchanged.

## What counts

| Result | Meaning |
|---|---|
| Hit | A cohort of an investigated model, overlapping its investigated model years, is flagged after correcting for every vehicle tested, in a month before the opening month |
| Weak | It crosses the single-test threshold but not the corrected one |
| Miss | Neither |

Lead time is the number of months from the flag to the opening month.

**False-alarm cost.** For each case we count the other models flagged by the same search. We do not call them false, since some may have real problems, but an analyst would have to look at them.

## Comparisons, through the same test

- **Component codes.** The labels NHTSA itself attached to the investigation, at every depth. We use whichever flags earliest. This favours the baseline, because nobody would know the right label in advance.
- **Words.** Every complaint containing the filter words, with no AI.

An earlier flag wins. The same month is a tie. If both miss, it is a tie on a miss.

## Known limits

- An AI assistant drafts the mechanisms and may remember some of these cases from its training. The reading models may too. They never see the vehicle's name, but a well-known failure could still be familiar. Every case is labelled "may be known to the AI".
- Subject lines were written by investigators after they knew what they were looking for. A real analyst starts with less.
- Twelve cases give a rough picture, not a precise rate. We report counts, not percentages.
- Only investigated problems are tested. This does not measure how Precursor behaves on vehicles with no known problem.

## Reporting

Every case appears on the scoreboard, including misses and cases where codes win. A poor result is reported, not repaired.

## Changes after the draw

1. 24 December 2026, after counting how many complaints each filter selects and before any model read one: the reading limit went from 1,000 to 2,000 per case. Six filters select more than 4,000 complaints, and a sample of 1,000 would have left little chance of seeing anything.
2. 24 December 2026, before any model read a benchmark complaint: the two everyday readers swap places. `gemini-3.1-flash-lite` reads first and `gemini-3.5-flash-lite` checks every yes. In the main analysis, 3.5 reads first and `gemini-3.7-flash` checks. The reason is quota. The free tier allows 500 requests a day for 3.5, and the twelve cases need 717 for the first pass alone. A complaint still counts only when two models agree with exact quotes. We checked the swap on real key-contact complaints. Of 37 that 3.5 passed on and 3.7 confirmed, 3.1 also said yes to 36. Of 200 that 3.5 had rejected, 3.1 said yes to 3, and on reading them all three were 3.1's mistakes. Prompts, settings and quote checks are unchanged.
3. 24 December 2026, after both everyday readers had finished six cases and part of a seventh, and before any tie-break or test: tie-breaks go 50 complaints to a request instead of 25, and ten of the twelve cases use `gemini-4-hydrogen` instead of `gemini-3.8-flash`. PE25008 and PE25009, which have the most to settle, keep `gemini-3.8-flash`. The reason is quota again. Each of these models allows 20 requests a day, and one model alone could not finish the twelve cases. Within a case, every vehicle gets the same model and the same batch size. We compared batches of 10 and 25 on real complaints and saw no difference, but we have not tested 50.
4. 24 December 2026, before any result was computed: daily limits stopped the reading after the first six cases of the draw, so those six are tested and published first, as the draw rule says. The other six are listed as not read. If they are read later, they go through the same rules and are added, and these six stay as they are.
