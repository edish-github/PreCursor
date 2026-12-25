# Precursor

**Ask what is going wrong in cars, in your own words. See which one stands out in what owners told the government.**

**[Open the live site](https://precursor-two.vercel.app)**. No account, nothing to install.

![Typing a question makes one car rise out of 236,021 complaints](docs/images/ask.gif)

> "My grandson was sitting in his booster seat when the seatbelt unlatched! It was a frightening ordeal!"
>
> The owner of a 2021 Hyundai Palisade, writing to NHTSA, the US road-safety agency, in January 2025 ([complaint 11634742](https://www.nhtsa.gov/complaints?nhtsaId=11634742))

Owners have sent NHTSA 236,021 complaints that became public since January 2023. Each is filed under a part of the car, so one failure can be spread over several parts, and one part holds many different failures. Read one at a time, each looks like bad luck.

Precursor searches what owners wrote instead. It compares every car, shows the ones that stand out, and takes you from a question to a case file someone else can check. It is made for people who have to answer "is this a real pattern?": safety analysts, reporters, lawyers and owners.

It reports signals, not defects. Complaints are unverified, and nothing here proves a cause.

## See it in two minutes

1. **[Ask about seat belts](https://precursor-two.vercel.app/?q=my+seat+belt+comes+undone+while+driving).** One car rises above the rest. Or type a problem of your own.
2. **[Open a finished case](https://precursor-two.vercel.app/cases).** Choose the Hyundai Palisade and go through its four steps.
3. **[Ask how often we're wrong](https://precursor-two.vercel.app/proof).** The misses are on the page, and so are the simpler methods that did as well.
4. **[See the AI read one report](https://precursor-two.vercel.app/proof/reader).** The left side is what it was given. The right side is what it had to quote.

## What it shows

| | Reported by owners | In an average car | Stands out from | What happened |
|---|---|---|---|---|
| **Hyundai Palisade**, 2021 to 2023: seat belts come undone | 117 | about 6 | January 2024 | NHTSA investigated in August 2024 and the recall came in September 2025 |
| **Kia Sorento**, 2016 to 2018: headlights go out while driving | 37 | about 3 | September 2023 | Canada recalled it in August 2023. No US recall found in NHTSA's file as of 21 December 2026 |

![Palisade seat belt reports climb to 117 against 6 for an average car, and the evidence passes the level needed in January 2024](docs/images/evidence.png)

We chose the Palisade knowing how it ended, so it tests the method and is not a discovery. Its search words were fixed before they were first run. The recall names the front seats and the second-row window seats. Seven owners report the same failure in the third row. Both cases were prepared with AI help.

## From a question to a case file

1. **Ask.** Describe a problem in your own words, or open one already being watched.
2. **Read.** Go through the owners' reports. Set aside the ones about something else, and the result is worked out again without them.
3. **Compare.** See how many reports an average car would have, and go back to any month to see only what was public then.
4. **Doubt.** Try to prove it wrong. Is it one problem? Just a popular car? One person writing many times? Already recalled? NHTSA's recalls, investigations and makers' notices are searched for you.
5. **Decide.** Raise it, keep watching or set it aside, and say why. The decision belongs to a person.

![Code matches words and tests every car. The AI reads with the car hidden and code checks its quotes. A person reads the reports before seeing its view, then decides](docs/images/how-it-works.png)

| Compare | Case file |
|---|---|
| ![Thirty-seven reports where three would be usual](docs/images/compare.jpg) | ![The finished case file](docs/images/file.jpg) |

The case file is a link, a PDF or a spreadsheet. The link holds the person's notes, not the numbers: whoever opens it sees every count worked out again from NHTSA's files. Cases stay in the browser.

## Does it work?

**Twelve past investigations, drawn by lot.** The [rules were committed](benchmark/protocol.md) before the draw. Would the same car have stood out before NHTSA opened each investigation? Free limits have let the AI finish the first six.

| First six cases | Car stood out in time | Other models also flagged |
|---|---|---|
| AI reading | 3 | 3 |
| NHTSA's own part codes | 3 | 74 |
| Plain word search | 3 | 54 |

![How many months ahead each method made the car stand out, and how many other models each one flagged](docs/images/past-investigations.png)

All three found as many. The AI reading left far fewer other cars to check. Six cases are a rough picture, not a rate, and the AI may have met some of them in its training.

**27 watched problems, frozen at December 2024 and followed for two years.** Of 83 car and problem pairs that stood out with nothing official on record, 12 were followed by a recall or investigation using the same words: 14%, against 5% for similar vehicles. Picking pairs by raw complaint count did as well, with 10 of 83, and only 3 of our 12 are clearly the same fault. The method was [written down first](docs/lookahead-protocol.md).

**20 words that describe no failure,** such as "Tuesday". One of them made one car stand out. Chance does that, so we show it.

## How AI is used, and where it is not

![What the AI was given, beside what it quoted](docs/images/reader.jpg)

| The AI does | The AI never does |
|---|---|
| Says whether a complaint describes the failure | Sees the make, model, year or complaint number |
| Copies the owner's words that support its answer | Counts, tests, ranks or writes the case file |
| Lists what else failed in the same complaint | Decides that a defect exists |

- **It speaks second.** On a watched problem, its view of a report appears only after you have given yours, and *Doubt* lists where you differ. It never changes a count. It has read 3,897 of these reports.
- **Quotes are checked by code.** 4,926 were found letter for letter in the owners' text. 165 were missing or matched more than one place, and were thrown out.
- **Two models must agree** before a complaint counts in the test on past investigations. A third settles disagreements.
- **It resists instructions hidden in complaints.** We added four kinds of hostile text to ten real complaints. None of the 40 answers changed.
- **Private details are removed first.** Phone numbers, emails and VINs are stripped before any model sees the text.
- **Searches on the site use no AI.** They match words, answer from stored data, and say so.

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

1. **Ledger.** Every official file is stored by its hash. One complaint counts once per vehicle, however many rows it has. Each record carries the date it became public, so past views never use later information. NHTSA adds text to old complaints, so a complaint stays hidden until its last known update.
2. **AI reading.** A model answers one question about each candidate complaint and must quote the owner's exact words. Every reply is stored, so results can be rebuilt without asking a model again.
3. **Statistics.** Each vehicle is compared with others of the same model year in the same month, with a sequential test that stays valid when it is looked at every month. A vehicle is flagged only if it still stands out after correcting for every vehicle tested.
4. **Results.** One read-only file, served by FastAPI to a React and WebGL interface.

## Checks

- `precursor verify` rebuilds every published number from the stored replies and compares it with the released file.
- The statistical test is compared with SciPy, simulated 10,000 times with no real effect, and recomputed by a second program that shares no code with it.
- 170 tests run on real NHTSA records with private fields blanked.
- Browser tests follow one question to a shared case file, on a desktop and a phone, and check every screen against WCAG 2.2 AA with axe.

```
uv run pytest -n 4
uv run ruff check . && uv run mypy
pnpm -C web check
pnpm -C web test            # needs a results file and Chrome
```

## Limits

- Complaints are unverified, and publicity makes people write. A car that stands out needs a closer look, nothing more.
- The search matches words. Someone has to read the reports, which is why reading is the second step.
- The test assumes complaints in the same month do not arrive in clumps. On 20 words that describe no failure, monthly counts spread 0.99 to 1.19 times what the test assumes, where 1.0 is exact.
- Six of the twelve past investigations have not been read yet. They are listed as not read.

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

## Data

Complaints, investigations, recalls and makers' notices come from the [NHTSA Office of Defects Investigation](https://www.nhtsa.gov/nhtsa-datasets-and-apis). This project is not affiliated with NHTSA.

## Licence

The code is under the [MIT licence](LICENSE). The NHTSA records are public and are not covered by it.
