# Precursor

Precursor finds overlooked vehicle-safety problems in public NHTSA complaints and shows an analyst the evidence.

In November 2004 a Jeep Grand Cherokee owner told NHTSA that a knee touching the ignition shut the vehicle off while driving. More owners reported the same thing. In April 2005 one of them cited two earlier complaints by number. NHTSA opened an investigation in June 2014, and the recall followed that July.

NHTSA files complaints by component. The same failure can be spread across several components, and one component holds many different failures. Precursor groups complaints by what happened instead: what stopped working, how, and under what condition.

It reports signals, not defects. Complaints are unverified, and nothing here proves a cause.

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

- **Two models must agree** before a complaint counts. A third settles disagreements.
- **Quotes are checked by code.** If the words are not in the complaint, the answer is thrown out.
- **Private details are removed first.** Phone numbers, emails and VINs never reach a model.
- **Every reply is stored,** so results can be rebuilt without calling a model again.

## Run it

You need Python 3.12 and [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run precursor serve      # http://127.0.0.1:8000/api/docs
```

`serve` needs a results file at `data/release/results.sqlite`. To build one from the official files:

```
uv run precursor ingest
uv run precursor build
uv run precursor read key-contact-shutoff screen     # then: rejects, second, audit, tie_breaker, detail, joined
uv run precursor stats key-contact-shutoff
uv run precursor release
uv run precursor verify     # rebuilds everything from stored replies and compares
```

Reading needs a free `GEMINI_API_KEY` in `.env`. Free limits spread it over more than one day, and every command can be stopped and run again.

## Checks

```
uv run pytest -n 4
uv run ruff check . && uv run mypy
```

- Tests use real NHTSA records with private fields blanked.
- The evidence test is compared with SciPy, simulated 10,000 times with no real effect, and recomputed by a second program that shares no code with it.
- The test assumes complaints in the same month do not arrive in clumps. We measured it on 20 words that describe no failure: monthly counts spread 0.99 to 1.19 times what the test assumes, where 1.0 is exact.
- The benchmark rules in [benchmark/protocol.md](benchmark/protocol.md) were committed before any case was drawn.

## Data

Complaints, investigations and recalls come from the [NHTSA Office of Defects Investigation](https://www.nhtsa.gov/nhtsa-datasets-and-apis). This project is not affiliated with NHTSA.
