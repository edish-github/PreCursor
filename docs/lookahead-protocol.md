# Look-ahead check for the watchlist

Written on 24 December 2026, before the check was run. The result is reported whichever way it goes.

## Question

If we had stopped the clock at the end of December 2024, would official action have followed more
often for the vehicles the watchlist flagged than for similar vehicles it did not flag?

## Method

1. **Unit.** One failure pattern and one vehicle model. A pair counts only if the model has a
   registered cohort by December 2024, meaning at least 30 visible complaints of any kind.
2. **Flagged.** Any cohort of the model is flagged for the pattern in the December 2024 view, using
   only complaints visible by then, corrected across all patterns and vehicles.
3. **Outcome.** A recall or investigation about that model, model years 2015 to 2027, that became
   public from 1 January 2025 to 21 December 2026 and uses the pattern's `official` words.
4. **Set aside.** Pairs that already had such a record before 2025 are left out of the main result,
   because action had already started. They are reported separately.
5. **Fair comparison.** Models with more complaints get more recalls. Flagged and unflagged pairs are
   compared inside groups with a similar number of complaints (ten equal groups) and the same
   pattern, combined with the Mantel-Haenszel odds ratio. The interval comes from resampling whole
   models 2,000 times, seed 20261224.
6. **Simple alternative.** The same number of pairs picked by raw report count alone, scored the
   same way.

## Limits known in advance

- The patterns were written in December 2026 by people and tools that know which defects became
  news. This is a test on past data, not a forecast.
- Matching words in a recall do not prove it concerns the same fault.
- Manufacturers and NHTSA read the same complaints, so a later recall is not independent of them.
- The `official` words were added after the first watchlist run, before this check.
