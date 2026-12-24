import { type CSSProperties, type FormEvent, useState } from "react";
import { Link, useLocation } from "wouter";
import { type Recount, type Watchlist, useApi, url } from "../api";
import { openCase, recountUrl } from "../cases";
import { BELTS } from "../example";
import { Count, capital, car, count, day, month, plural } from "../text";
import { Arrow, Bar, Problem, Sheet, useTitle, WORD } from "../ui";

type Tally = { flagged: number; flagged_followed: number };
type LookAhead = {
  as_of: string;
  followed_until: string;
  main: Tally;
  most_reported: Tally;
  read_by_hand: { pattern: string; make: string; family: string; record: string; same: string; why: string }[];
};
type Way = "ai" | "codes" | "words";
type Outcome = { result: "HIT" | "WEAK" | "MISS"; months_ahead: number | null };
type Drawn = { action_number: string; title: string; opened: string; vehicles: string[] };
type Run = Drawn & { status: "RUN"; other_models_flagged: Record<Way, number> } & Record<Way, Outcome>;
type Bench = { cases: (Run | (Drawn & { status: "NOT_RUN" }))[] };
type About = { built_at: string; code: string; snapshots: Record<string, { url: string; observed_at: string; sha256: string }> };

export function Proof() {
  useTitle("Proof");
  const [, go] = useLocation();
  const [word, setWord] = useState("");
  const [sheet, setSheet] = useState<"bench" | "data" | "read" | null>(null);
  const recount = useApi<Recount>(recountUrl(BELTS));
  const belts = recount.data;
  const watched = useApi<Watchlist>(url("/watchlist", { limit: 1 }));
  const followed = useApi<LookAhead>(url("/watchlist/look-ahead"));
  const drawn = useApi<Bench>(url("/benchmark"));
  const signals = useApi<{ items: unknown[] }>(url("/signals", { mechanism: "key-contact-shutoff", limit: 1 }));
  const [watch, ahead, bench] = [watched.data, followed.data, drawn.data];
  // Shown together, so nothing moves under the reader.
  const ready = [recount, watched, followed, drawn, signals].every((call) => call.data || call.error);
  const about = useApi<About>(url("/about")).data;
  const placebo = watch?.placebo;
  const same = ahead?.read_by_hand.filter((r) => r.same === "yes").length ?? 0;
  const run = bench?.cases.filter((c) => c.status === "RUN") ?? [];
  const hits = (way: Way) => run.filter((c) => c[way].result === "HIT").length;

  return (
    <div className="page">
      <Bar />
      <main id="main" className="body">
        <h1 className="mid enter" style={{ padding: "16px 0 28px" }}>
          How often are we wrong?
        </h1>
        {recount.error ? <Problem error={recount.error} retry={recount.retry} /> : null}
        {ready ? (
          <div className="proofs enter">
            <section className="dark wide">
              <div className="split">
                <div>
                  <h2 className="sub" style={{ fontSize: "clamp(26px, 2.6vw, 34px)" }}>
                    Seat belts that came undone on their own
                  </h2>
                  <p className="soft">
                    Owners of Hyundai Palisades wrote that belts released mid-drive, some with a child in the seat. The words were
                    fixed before we ran them. We chose this case knowing how it ended, so it tests the method. It isn't a
                    discovery.
                  </p>
                </div>
                <button type="button" className="btn white" onClick={() => go(`/case/${openCase(BELTS, BELTS).id}/compare`)}>
                  Go through it
                </button>
              </div>
              {belts?.status === "TESTED" && belts.corrected_month ? (
                <Timeline
                  steps={[
                    { on: belts.months[belts.line.findIndex((v) => v > 0)]!, what: "First report we count" },
                    { on: belts.corrected_month, what: "It stands out" },
                    { on: BELTS.kept[0]!.day, what: "NHTSA investigates" },
                    { on: BELTS.kept[2]!.day, what: "The recall" },
                  ]}
                />
              ) : null}
            </section>

            {placebo ? (
              <section className="card">
                <h2 className="sub">We searched for words that mean nothing</h2>
                <p className="soft">
                  {Count(placebo.words.length)} ordinary words, such as “{(placebo.flagged[0]?.word ?? placebo.words[0]!).toLowerCase()}”.{" "}
                  {placebo.flagged.length
                    ? `${Count(placebo.flagged.length)} of them made a car stand out by chance, the ${car(placebo.flagged[0]!.make, placebo.flagged[0]!.family)}. It can happen, so we show it.`
                    : "None of them made a car stand out."}
                </p>
                <form
                  className="search"
                  style={{ margin: "24px 0 0", width: "100%" }}
                  onSubmit={(event: FormEvent) => {
                    event.preventDefault();
                    const first = word.toLowerCase().split(/[^\p{L}\p{N}_]+/u).find((w) => WORD.test(w));
                    if (first) go(`/?${new URLSearchParams({ q: word.trim(), g: first })}`);
                  }}
                >
                  <input
                    aria-label="Try a meaningless word"
                    placeholder="Try one of your own"
                    style={{ height: 56, fontSize: 16, background: "var(--ground)", padding: "0 64px 0 22px" }}
                    value={word}
                    onChange={(event) => setWord(event.target.value)}
                  />
                  <button className="btn round" style={{ right: 4, top: 4 }} aria-label="Search for it">
                    <Arrow />
                  </button>
                </form>
              </section>
            ) : null}

            {ahead ? (
              <section className="card">
                <h2 className="sub">Simply counting reports did as well</h2>
                <p className="soft">
                  By the end of 2024, {ahead.main.flagged} car and problem pairs stood out with nothing official on record.
                  Official action using the same words followed {count(ahead.main.flagged_followed)} of them, and we read{" "}
                  {count(same)} as clearly the same fault. Picking the {ahead.most_reported.flagged} most reported pairs instead
                  found {count(ahead.most_reported.flagged_followed)}.
                </p>
                <p style={{ marginTop: 20 }}>
                  <button type="button" className="link" onClick={() => setSheet("read")}>
                    The {count(ahead.main.flagged_followed)}, and how we read them
                  </button>
                </p>
              </section>
            ) : null}

            <section className="card">
              <h2 className="sub">An AI read twenty-year-old reports</h2>
              <p className="soft">
                In 2004, a knee against the key could switch off a Jeep. The AI read each report without being told the make of
                car. It had to quote the owner's own words, and code checked every quote. It never writes a number.
              </p>
              {signals.data?.items.length ? (
                <p style={{ marginTop: 20, display: "flex", flexWrap: "wrap", gap: "8px 24px" }}>
                  <Link href="/proof/replay">Replay it month by month</Link>
                  <Link href="/proof/reader">See one report being read</Link>
                </p>
              ) : (
                <p className="soft" style={{ marginTop: 20 }}>
                  A second AI is still checking its answers. The results will be here when it finishes.
                </p>
              )}
            </section>

            {bench ? (
              <section className="card">
                <h2 className="sub">Twelve past investigations, drawn by lot</h2>
                <p className="soft">
                  We fixed the rules before drawing them, and every result is listed, including the misses.{" "}
                  {run.length
                    ? `In ${count(hits("ai"))} of the ${count(run.length)} read so far, the car stood out before the investigation opened. Counting NHTSA's component codes, with no AI, did so in ${count(hits("codes"))}.`
                    : "The AI is still reading these, so there are no results to show yet."}
                </p>
                <p style={{ marginTop: 20 }}>
                  <button type="button" className="link" onClick={() => setSheet("bench")}>
                    See all twelve
                  </button>
                </p>
              </section>
            ) : null}
          </div>
        ) : null}
        <p className="tools soft">
          {about ? `Built on NHTSA's files of ${day(about.snapshots.cmpl!.observed_at.slice(0, 10))}.` : ""}
          <button type="button" className="link" onClick={() => setSheet("data")}>
            Where every number comes from
          </button>
        </p>
      </main>

      {sheet === "read" && ahead ? (
        <Sheet title="Official action that followed" onClose={() => setSheet(null)}>
          <p className="soft">
            Between January 2025 and {month(ahead.followed_until)}. We compared each record with the reports, with AI help.
          </p>
          <ul className="rows">
            {ahead.read_by_hand.map((r) => (
              <li key={r.pattern + r.make + r.family} style={{ padding: "14px 0" }}>
                <p className="strong">
                  {car(r.make, r.family)}, {watch?.patterns.find((p) => p.id === r.pattern)?.title.toLowerCase()}
                </p>
                <p className="soft fine">
                  {{ yes: "Same fault. ", no: "A different fault. " }[r.same] ?? "Unclear. "}
                  {r.why} {r.record}.
                </p>
              </li>
            ))}
          </ul>
        </Sheet>
      ) : null}
      {sheet === "bench" && bench ? (
        <Sheet title="Twelve past investigations" onClose={() => setSheet(null)}>
          <p className="soft">
            NHTSA opened each of these. Using only complaints that were public before that month, would the same car have
            stood out?
          </p>
          <ul className="rows">
            {bench.cases.map((c) => (
              <li key={c.action_number} style={{ padding: "14px 0" }}>
                <p className="strong">{c.title}</p>
                <p className="soft fine">
                  {c.vehicles.slice(0, 3).map((v) => car(v)).join(", ")}
                  {c.vehicles.length > 3 ? ` and ${count(c.vehicles.length - 3)} more` : ""}. Opened {month(c.opened)}, {c.action_number}.{" "}
                  <span style={{ color: "var(--ink)" }}>{outcome(c)}</span>
                </p>
              </li>
            ))}
          </ul>
        </Sheet>
      ) : null}
      {sheet === "data" && about ? (
        <Sheet title="Where every number comes from" onClose={() => setSheet(null)}>
          <p className="soft">
            Everything is counted from files NHTSA publishes. Each file is kept unchanged with a fingerprint, so anyone can
            download the same file and get the same answer.
          </p>
          <ul className="rows">
            {Object.entries(about.snapshots).map(([name, s]) => (
              <li key={name} style={{ padding: "14px 0", overflowWrap: "anywhere" }}>
                <a href={s.url} className="strong">
                  {FILES[name] ?? capital(name)}
                </a>
                <p className="soft fine">
                  {day(s.observed_at.slice(0, 10))}. Fingerprint {s.sha256.slice(0, 16)}
                </p>
              </li>
            ))}
          </ul>
          <p>
            <a href="/api/docs">Use the same data in your own tools</a>
          </p>
        </Sheet>
      ) : null}
    </div>
  );
}

const monthsOf = (value: string) => Number(value.slice(0, 4)) * 12 + Number(value.slice(5, 7));

/** Events spaced by the time between them. The ends sit below the line and the rest above it. */
function Timeline({ steps }: { steps: { on: string; what: string }[] }) {
  const from = monthsOf(steps[0]!.on);
  const whole = monthsOf(steps.at(-1)!.on) - from;
  return (
    <ol className="ends">
      {steps.map(({ on, what }, i) => (
        <li
          key={what}
          className={i && i < steps.length - 1 ? "between" : undefined}
          style={{ "--at": `${((monthsOf(on) - from) / whole) * 100}%` } as CSSProperties}
        >
          {month(on)}
          <br />
          <span className="soft">{what}</span>
        </li>
      ))}
    </ol>
  );
}

const FILES: Record<string, string> = {
  cmpl: "Owners' complaints",
  inv: "Investigations",
  rcl_pre_2010: "Recalls before 2010",
  rcl_post_2010: "Recalls since 2010",
  bulletins_2015_2019: "Makers' notices, 2015 to 2019",
  bulletins_2020_2024: "Makers' notices, 2020 to 2024",
  bulletins_2025_2026: "Makers' notices, 2025 to 2026",
};

function outcome(c: Bench["cases"][number]) {
  if (c.status === "NOT_RUN") return "Not read yet.";
  const early = ({ result, months_ahead: n }: Outcome) =>
    result === "HIT" && n !== null ? `${count(n)} ${plural(n, "month")} before it opened` : null;
  const [ai, codes] = [early(c.ai), early(c.codes)];
  const others = c.other_models_flagged;
  return [
    ai ? `Stood out ${ai}.` : c.ai.result === "WEAK" ? "Unusual on its own, but not among all cars." : "Missed. It didn't stand out.",
    codes ? `By component codes alone, ${codes}.` : "Component codes alone missed it.",
    `Other models that stood out: ${count(others.ai)} by reading, ${count(others.codes)} by codes.`,
  ].join(" ");
}
