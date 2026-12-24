import { type FormEvent, useState } from "react";
import { Link, useLocation } from "wouter";
import { type Watchlist, useApi, url } from "../api";
import { Count, capital, car, count, day, month, plural } from "../text";
import { Arrow, Bar, Problem, Sheet, useTitle } from "../ui";
import { JEEP, type Signal } from "./Replay";

type Tally = { flagged: number; flagged_followed: number };
type LookAhead = {
  as_of: string;
  followed_until: string;
  main: Tally;
  most_reported: Tally;
  read_by_hand: { pattern: string; make: string; family: string; record: string; same: string; why: string }[];
};
type Bench = {
  cases: {
    action_number: string; title: string; opened: string; vehicles: string[]; model_years: [number, number];
    status: string; result?: string; months_ahead?: number | null; first?: string; other_models?: number;
  }[];
};
type About = { built_at: string; code: string; snapshots: Record<string, { url: string; observed_at: string; sha256: string }> };

export function Proof() {
  useTitle("Proof");
  const [, go] = useLocation();
  const [word, setWord] = useState("");
  const [sheet, setSheet] = useState<"bench" | "data" | "read" | null>(null);
  const jeep = useApi<Signal>(url(`/signals/${JEEP}`));
  const watch = useApi<Watchlist>(url("/watchlist", { limit: 1 })).data;
  const ahead = useApi<LookAhead>(url("/watchlist/look-ahead")).data;
  const bench = useApi<Bench>(url("/benchmark")).data;
  const about = useApi<About>(url("/about")).data;
  const { data } = jeep;
  const placebo = watch?.placebo;
  const same = ahead?.read_by_hand.filter((r) => r.same === "yes").length ?? 0;
  const run = bench?.cases.filter((c) => c.status !== "NOT_RUN") ?? [];

  return (
    <div className="page">
      <Bar />
      <main id="main" className="body">
        <h1 className="mid enter" style={{ padding: "16px 0 28px" }}>
          How often are we wrong?
        </h1>
        {jeep.error ? <Problem error={jeep.error} retry={jeep.retry} /> : null}
        <div className="proofs enter">
          {data ? (
            <section className="dark wide">
              <div className="split">
                <div>
                  <h2 className="sub" style={{ fontSize: "clamp(26px, 2.6vw, 34px)" }}>
                    A knee against the key could switch off a Jeep
                  </h2>
                  <p className="soft">
                    Go back to any month and see only what the public could see then. We knew how this ended when we chose
                    it, so it tests the method. It isn't a discovery.
                  </p>
                </div>
                <Link href="/proof/replay" className="btn white">
                  Replay it
                </Link>
              </div>
              <div className="ends">
                <div>
                  {data.first_report ? month(data.first_report) : ""}
                  <br />
                  <span className="soft">An owner reports it</span>
                </div>
                {data.corrected_month && data.first_report && data.recalled_on ? (
                  <div className="between" style={{ left: `${along(data.first_report, data.corrected_month, data.recalled_on) * 100}%` }}>
                    {month(data.corrected_month)}
                    <br />
                    <span className="soft">It stands out</span>
                  </div>
                ) : null}
                <div>
                  {data.recalled_on ? month(data.recalled_on) : ""}
                  <br />
                  <span className="soft">The recall</span>
                </div>
              </div>
            </section>
          ) : null}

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
                  if (word.trim().length > 1) go(`/?${new URLSearchParams({ q: word.trim(), g: word.trim().toLowerCase().split(/\W+/)[0]! })}`);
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
            <h2 className="sub">What the AI may and may not do</h2>
            <p className="soft">
              It reads complaints and quotes them. It is never told the make of car, never writes a number, and every quote
              is checked against the owner's own text.
            </p>
            <p style={{ marginTop: 20 }}>
              <Link href="/proof/reader">See one report being read</Link>
            </p>
          </section>

          {bench ? (
            <section className="card">
              <h2 className="sub">Twelve past investigations, drawn by lot</h2>
              <p className="soft">
                We fixed the rules before drawing them, and every result is listed, including the misses.{" "}
                {run.length ? "" : "The AI is still reading these, so there are no results to show yet."}
              </p>
              <p style={{ marginTop: 20 }}>
                <button type="button" className="link" onClick={() => setSheet("bench")}>
                  See all twelve
                </button>
              </p>
            </section>
          ) : null}
        </div>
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
            Between January 2025 and {month(ahead.followed_until)}. We compared each record with the reports by hand.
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
const along = (from: string, at: string, to: string) =>
  (monthsOf(at) - monthsOf(from)) / (monthsOf(to) - monthsOf(from));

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
  if (c.result === "HIT") {
    return `Stood out ${c.months_ahead ? `${count(c.months_ahead)} ${plural(c.months_ahead, "month")} before` : "before"} it opened.`;
  }
  return c.result === "WEAK" ? "Unusual on its own, but not among all cars." : "Missed. It didn't stand out.";
}
