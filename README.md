# Precursor

Precursor finds overlooked vehicle-safety problems in public NHTSA complaints and shows an analyst the evidence.

**Try it: [precursor-two.vercel.app](https://precursor-two.vercel.app)**

Drivers write to NHTSA in their own words. NHTSA files each complaint by component, so one failure can be spread across several parts of the car, and one component holds many different failures. Precursor searches what owners wrote instead. Ask "headlights go out at night" and it compares every car with complaints since January 2023, names the ones that stand out, and opens the reports behind them.

![Six cars stand out when asked about headlights going out at night](docs/images/ask.jpg)

It reports signals, not defects. Complaints are unverified, and nothing here proves a cause.

## From a question to a case file

1. **Ask.** Describe a problem in your own words, or open one already being watched.
2. **Read.** Go through the owners' reports one at a time. Set aside the ones about something else, and the result is worked out again without them.
3. **Compare.** See how many reports an average car would have, and go back to any month to see what was public then.
4. **Doubt.** Try to prove it wrong. Is it one problem? Just a popular car? One person writing many times? Already recalled? NHTSA's recalls, investigations and makers' notices are searched for you.
5. **Decide.** Raise it, keep watching or set it aside, and say why. The decision belongs to a person.

| Compare | Case file |
|---|---|
| ![Thirty-seven reports where three would be usual](docs/images/compare.jpg) | ![The finished case file](docs/images/file.jpg) |

The case file can be shared as a link, a PDF or a spreadsheet. The link holds the person's notes, not the numbers: whoever opens it sees every count worked out again from NHTSA's files. There are no accounts, and cases stay in the browser.

**Proof** shows how often the method is wrong, next to a case that ended in a recall. Owners of 2021 to 2023 Hyundai Palisades wrote that seat belts came undone while driving. With words fixed before they were first run, the car stands out from January 2024. NHTSA opened an investigation that August, and the recall followed in September 2025. We chose the case knowing how it ended, so it tests the method and is not a discovery. The recall names the front seats and the second-row window seats. Seven owners report the same failure in the third row.

We also drew twelve past NHTSA investigations by lot, with [rules committed before the draw](benchmark/protocol.md), and asked whether the same car would have stood out before each one opened. Daily limits have let the AI finish the first six. With the AI reading, the car stood out in time in three of them. NHTSA's component codes also managed three, and so did a plain word search. The difference is what else they pointed at: 74 other models for the codes, 54 for the words and three for the AI. Six cases are a rough picture, not a rate, and the AI may have met some of them in its training.

## How it works

```mermaid
flowchart LR
  N[Official NHTSA files] --> L[Evidence ledger<br/>what was public, and when]
  L --> F[Word filter<br/>never sees the vehicle]
  F --> M[Mask vehicle<br/>and private details]
  M --> A[First AI reader]
  A --> B[Second AI reader]
  B -->|disagree| C[Third AI reader]
  B & C --> Q[Exact-quote check<br/>in code]
  Q --> S[Statistics<br/>every vehicle, every month]
  L --> S
  L --> W[Word test and watchlist<br/>no AI]
  S --> D[Dossier<br/>evidence for and against]
  O[Recalls, investigations<br/>and makers' notices] --> R
  D & W --> R[(Read-only results)]
  R --> P[API and site]
```

1. **Ledger.** Every official file is stored by its hash. One complaint counts once per vehicle, however many component rows it has. Each record carries the date it became public, so past views never use later information.
2. **AI reading.** A model reads each candidate complaint and answers one question: does it describe this failure? It must quote the owner's exact words.
3. **Statistics.** Each vehicle is compared with others of the same model year in the same month. A vehicle is flagged only if it still stands out after correcting for every vehicle tested.
4. **Dossier.** Fixed sentences filled from stored records. Each one links to the complaints, test or recall behind it, and evidence against the signal is listed next to the evidence for it.

## Two tools that need no AI

- **Word test.** Type any failure, such as "headlights go out at night". The site runs the same statistical test on every complaint made public since January 2023 and shows which vehicles stand out, since when, and the complaints behind it. It takes about a tenth of a second.
- **Watchlist.** 27 failure patterns, fixed before the first run and tested together on the same complaints. Each vehicle is shown with NHTSA recalls and investigations that use the same words.

Both count words, not confirmed reports, and both say so. As a check, 20 words that describe no failure ("Tuesday", "neighbor") go through the same test. One vehicle was flagged for one of them.

We also froze the watchlist at December 2024 and followed it for two years. Of 83 flagged pairs with no earlier official action, 12 were followed by a recall or investigation using the same words: 14%, against 5% for similar vehicles. Two cautions belong with that number. Picking vehicles by raw complaint count did as well (10 of 83). Read one by one, only 3 of the 12 are clearly about the same fault. The method and its limits were [written down first](docs/lookahead-protocol.md).

## How AI is used, and where it is not

| The AI does | The AI never does |
|---|---|
| Says whether a complaint describes the failure | Sees the make, model, year or complaint number |
| Copies the words that support its answer | Counts, tests, ranks or writes the dossier |
| Lists what else failed in the same complaint | Decides that a defect exists |

- **A second opinion, after yours.** For some watched problems an AI has also read the reports, without being told the car. Its view appears only once you have marked a report yourself, and *Doubt* lists the ones where you differ. It never changes a count. In the seat belt example it agreed with our marks, which were also made with AI help, on 124 of 129 reports. It differed on two and gave no usable answer on three.
- **Two models must agree** before a complaint counts. A third settles disagreements.
- **Quotes are checked by code.** If the words are not in the complaint, the answer is thrown out.
- **Private details are removed first.** Phone numbers, emails and VINs never reach a model.
- **Every reply is stored,** so results can be rebuilt without calling a model again.

## Run it

You need Python 3.12, [uv](https://docs.astral.sh/uv/), Node 24 and [pnpm](https://pnpm.io/).

```
uv sync
pnpm -C web install && pnpm -C web build
uv run precursor serve      # http://127.0.0.1:8000, API at /api/docs
```

`serve` needs a results file at `data/release/results.sqlite`. To build one from the official files:

```
uv run precursor ingest
uv run precursor build
uv run precursor read key-contact-shutoff screen     # then: rejects, second, audit, tie_breaker, detail, joined
uv run precursor stats key-contact-shutoff
uv run precursor release
uv run precursor read-watched seatbelt-fails         # optional second opinion; run release again after it
uv run precursor verify     # rebuilds everything from stored replies and compares
```

Reading needs a free `GEMINI_API_KEY` in `.env`. Free limits spread it over more than one day, and every command can be stopped and run again.

## Checks

```
uv run pytest -n 4
uv run ruff check . && uv run mypy
pnpm -C web check
pnpm -C web test            # needs a results file and Chrome
```

- Tests use real NHTSA records with private fields blanked.
- The browser tests follow one question to a shared case file, on a desktop and a phone, and check every screen against WCAG 2.2 AA with axe.
- The evidence test is compared with SciPy, simulated 10,000 times with no real effect, and recomputed by a second program that shares no code with it.
- The test assumes complaints in the same month do not arrive in clumps. We measured it on 20 words that describe no failure: monthly counts spread 0.99 to 1.19 times what the test assumes, where 1.0 is exact.
- The benchmark rules in [benchmark/protocol.md](benchmark/protocol.md) were committed before any case was drawn.

## Data

Complaints, investigations, recalls and makers' notices come from the [NHTSA Office of Defects Investigation](https://www.nhtsa.gov/nhtsa-datasets-and-apis). This project is not affiliated with NHTSA.

## Licence

The code is under the [MIT licence](LICENSE). The NHTSA records are public and are not covered by it.
