# Precursor

**Ask what is going wrong in cars, in your own words. See which ones stand out in 236,021 complaints owners sent the US road-safety agency, with the evidence to check it.**

**[Open the live site](https://precursor-two.vercel.app)**. No account, nothing to install.

![Asking about seat belts makes the cars that stand out rise from a field of 236,021 complaints](docs/images/ask.gif)

> "My grandson was sitting in his booster seat when the seatbelt unlatched! It was a frightening ordeal!"

The owner of a 2021 Hyundai Palisade sent that to NHTSA, the US road-safety agency, in January 2025 ([complaint 11634742](https://www.nhtsa.gov/complaints?nhtsaId=11634742)). Other Palisade owners had been writing in about the same thing for more than a year. Read alone, each report looks like bad luck.

Precursor searches all 236,021 at once. You describe a problem, it compares every car, and it raises the ones whose owners report it far more than others do. It is made for people who have to answer "is this a real pattern?": safety analysts, reporters, lawyers and owners.

## Try it in two minutes

1. **[Ask about seat belts](https://precursor-two.vercel.app/?q=my+seat+belt+comes+undone+while+driving)**, or type a problem of your own.
2. **[Open the finished Palisade case](https://precursor-two.vercel.app/cases)** and go through its four steps.
3. **[See how often we're wrong](https://precursor-two.vercel.app/proof)**, including where simpler methods did as well.
4. **[Watch the AI read one report](https://precursor-two.vercel.app/proof/reader)**, with what it was given beside what it quoted.

## The case we tested it on

![Palisade seat belt reports climb to 117 against 6 for an average car, and the evidence passes the level needed in January 2024](docs/images/evidence.png)

Using only what was public at the time, the Palisade stands out in January 2024. That is seven months before NHTSA opened its investigation and twenty before the recall. We picked this case knowing how it ended, so it checks the method and doesn't count as a discovery. The recall names the front seats and the second-row window seats. Seven owners report the same failure in the third row.

A second case is still open. Owners of 2016 to 2018 Kia Sorentos have filed 37 reports of headlights going out while driving, where about three would be usual. Canada recalled the car in August 2023, a month before it stands out in our data. We found no US recall in NHTSA's file as of 21 December 2026.

Both cases were prepared with AI help.

## From a question to a case file

![Code matches words and tests every car. The AI reads with the car hidden and code checks its quotes. A person reads the reports before seeing its view, then decides](docs/images/how-it-works.png)

A search only matches words, so the next step is to read what owners wrote and set aside the reports about something else. The result is worked out again without them. You can go back to any month and see only what was public then.

After that you try to prove the pattern wrong. Is it just a popular car? One person writing many times? Already recalled? NHTSA's recalls, investigations and makers' notices are searched for you. What survives is your decision, with your reason.

| Compare | Case file |
|---|---|
| ![Thirty-seven reports where three would be usual](docs/images/compare.jpg) | ![The finished case file](docs/images/file.jpg) |

The case file is a link, a PDF or a spreadsheet. The link carries your notes and not the numbers, so whoever opens it sees every count worked out again from NHTSA's files. Cases stay in your browser.

## What the AI does

![What the AI was given, beside what it quoted](docs/images/reader.jpg)

**It has to show its evidence.** The AI answers one question about each complaint, with the make, model and year removed so it can't lean on recalls it remembers. It must copy the owner's exact words, and code looks for them in the original. So far 4,926 quotes were found and 165 were thrown out.

**It speaks second.** On a watched problem you see its view of a report only after giving yours. It never sets a number, never changes a count and never decides. Searches on the site use no AI at all.

**It can be attacked, so we tried.** We hid four kinds of hostile instructions in ten real complaints, and none of the 40 answers changed. Phone numbers, emails and VINs are stripped before any model sees the text.

## How the statistics work

Checking thousands of cars again and again will turn up flukes, and an ordinary p-value isn't built for that. We use an e-process, a running score of evidence that stays valid however often you look:

$$E_t = \frac{1}{4} \sum_{\psi} \prod_{i \le t} \frac{P_{\psi}(a_i)}{P_{2}(a_i)}$$

Here $a_i$ is the number of matching reports for one car in one month and model year, given how many complaints everyone filed. The top asks how likely that is if its owners report the problem 3, 4, 6 or 10 times as readily as others (as an odds ratio). The bottom allows them twice as readily, so small differences don't count. A car stands out only if its score also survives a correction for every group of cars searched.

The dates need care too. NHTSA adds text to old complaints, so a 2023 report can contain words written in 2025. Each complaint stays hidden until its last known update, even though that makes our dates later than they could be.

## Does it hold up?

We [committed the rules](benchmark/protocol.md), then drew twelve past NHTSA investigations by lot. Would the same car have stood out before each one opened? The AI has read six so far, and the other six are listed as not read.

![How many months ahead each method made the car stand out, and how many other models each one flagged](docs/images/past-investigations.png)

All three methods caught three of the six. The difference is what else they flagged: three other models for the AI, 54 for a plain word search and 74 for NHTSA's own part codes. Six cases can't settle it, and the AI may have met some of them in its training.

**One result went against us.** We froze 83 early signals at the end of 2024 and followed them for two years, with [the method written down first](docs/lookahead-protocol.md). Twelve were followed by a recall or investigation using the same words, and only three of those were clearly the same fault. Simply picking the most-reported car and problem pairs did about as well, with ten. So we don't claim to predict recalls. Precursor gives you the reason a car stands out and the reports behind it.

**Chance shows up as well.** We ran twenty words that describe no failure. One of them, "daughter", made one car stand out.

## Limits

Complaints are unverified, and publicity makes people write. A car that stands out needs a closer look, nothing more, and nothing here proves a cause.

The test assumes complaints in the same month don't arrive in clumps. On the twenty words that describe no failure, monthly counts spread 0.99 to 1.19 times what the test assumes, where 1.0 is exact.

## Under the hood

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

Python and DuckDB build the ledger and run the statistics. Google Gemini reads the complaints. FastAPI serves one read-only results file to a React and WebGL interface.

Every official file and every model reply is stored, so `precursor verify` can rebuild the published numbers without asking a model again and compare them with the released file. The statistical test is compared with SciPy, simulated 10,000 times with no real effect, and recomputed by a second program that shares no code with it. The 170 tests run on real NHTSA records with private fields blanked. Browser tests follow one question to a shared case file, on a desktop and a phone, and check the screens against WCAG 2.2 AA.

## Run it

You need Python 3.12, [uv](https://docs.astral.sh/uv/), Node 24 and [pnpm](https://pnpm.io/). Reading complaints also needs a free `GEMINI_API_KEY` in `.env`.

```
uv sync
pnpm -C web install && pnpm -C web build
```

Build a results file from the official data, then open the site:

```
uv run precursor ingest
uv run precursor build
uv run precursor read key-contact-shutoff screen     # then: rejects, second, audit, tie_breaker, detail, joined
uv run precursor stats key-contact-shutoff
uv run precursor release
uv run precursor serve      # http://127.0.0.1:8000, API at /api/docs
```

Free limits spread the reading over more than one day. Every command can be stopped and run again.

To check the code:

```
uv run pytest -n 4
uv run ruff check . && uv run mypy
pnpm -C web check
pnpm -C web test            # needs a results file and Chrome
uv run precursor verify
```

## Data and licence

Complaints, investigations, recalls and makers' notices come from the [NHTSA Office of Defects Investigation](https://www.nhtsa.gov/nhtsa-datasets-and-apis). They are public records and are not covered by the licence. This project is not affiliated with NHTSA.

The code is under the [MIT licence](LICENSE).
