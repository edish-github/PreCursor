import { useMemo, useState } from "react";
import { Link } from "wouter";
import { type GroundReply, type Recount, type Search, type Span, useApi, url } from "../api";
import { type Case, change, searchUrl, where } from "../cases";
import { Chart } from "../Chart";
import { Count, about, car, count, month, plural, years } from "../text";
import { Sheet } from "../ui";
import { type StepProps, tally } from "./Case";

export function Compare({ c, counted, recount, reports }: StepProps) {
  const [sheet, setSheet] = useState<"years" | "car" | "how" | null>(null);
  const [back, setBack] = useState<number | null>(null);
  const added = c.others[0] ?? null;
  const other = useApi<Recount>(
    added ? url("/word-tests/case", { ...where(c), make: added.make, family: added.family }) : null,
  ).data;
  const { unread } = tally(c, reports);
  const name = car(c.make, c.family);
  const last = recount.months.length - 1;
  const at = back ?? last;
  const until = recount.months[at]!;

  const events = useMemo(
    () => c.kept.filter((k) => k.day).map((k) => ({ month: k.day.slice(0, 7), label: k.from })),
    [c.kept],
  );
  const years_ = (
    <button type="button" className="btn white" onClick={() => setSheet("years")}>
      Model {plural(c.first === c.last ? 1 : 2, "year")} {years(c.first, c.last)}
    </button>
  );

  return (
    <>
      <section className="card compare enter">
        {counted ? (
          <>
            <h1 className="mid">{headline(counted, at, back === null ? "" : month(until), recount.removed)}</h1>
            <p className="soft fine" style={{ marginTop: 12 }}>
              {aboutState(counted, at, recount)}
              {unread && back === null ? ` You haven't read ${count(unread)} of these yet.` : ""}
            </p>
            <Chart
              months={recount.months}
              line={counted.line}
              usual={counted.usual}
              name={name}
              since={counted.corrected_month}
              events={events}
              other={other?.status === "TESTED" ? { name: car(other.make, other.family), line: other.line } : null}
              at={at}
            />
            {back === null ? null : (
              <div className="back enter">
                <span className="strong" style={{ minWidth: 132 }}>{month(until)}</span>
                <input
                  type="range"
                  min={0}
                  max={last}
                  value={at}
                  aria-label="Month"
                  aria-valuetext={month(until)}
                  onChange={(event) => setBack(Number(event.target.value))}
                />
                <button type="button" className="link fine" onClick={() => setBack(null)}>
                  Back to now
                </button>
              </div>
            )}
          </>
        ) : (
          <div className="notice">
            <h1 className="mid">Too early to say.</h1>
            <p className="soft">
              Fewer than thirty complaints of any kind exist for these model years, so a comparison would mean little.
            </p>
          </div>
        )}
      </section>
      <div className="tools">
        {years_}
        <button
          type="button"
          className="btn white"
          onClick={() => (added ? change(c.id, { others: [] }) : setSheet("car"))}
        >
          {added ? `Remove ${car(added.make, added.family)}` : "Add a car to compare"}
        </button>
        {counted && back === null ? (
          <button type="button" className="btn white" onClick={() => setBack(Math.min(last, Math.max(0, start(counted.line) + 2)))}>
            Go back in time
          </button>
        ) : null}
        <button type="button" className="link last" onClick={() => setSheet("how")}>
          How this is worked out
        </button>
        <Link href={`/case/${c.id}/doubt`} className="btn">
          Try to prove it wrong
        </Link>
      </div>
      {added && other && other.status !== "TESTED" ? (
        <p className="soft fine" style={{ marginTop: 12 }}>
          The {car(added.make, added.family)} has too few complaints for {years(c.first, c.last)} to compare.
        </p>
      ) : null}
      {sheet === "years" ? <Years c={c} choices={recount.choices} onClose={() => setSheet(null)} /> : null}
      {sheet === "car" ? <AddCar c={c} onClose={() => setSheet(null)} /> : null}
      {sheet === "how" ? <How c={c} counted={counted} recount={recount} onClose={() => setSheet(null)} /> : null}
    </>
  );
}

type Counted = NonNullable<StepProps["counted"]>;

const start = (line: number[]) => line.findIndex((n) => n > 0);

export function headline(v: Counted, at = v.line.length - 1, by = "", removed = 0) {
  const reports = v.line[at]!;
  const usual = Math.round(v.usual[at]!);
  if (!reports) return by ? `By ${by}, no one had reported it.` : removed ? "No reports are left." : "No owner has reported this.";
  if (reports < 3) return "Too early to say.";
  if (by) {
    return `By ${by}, ${count(reports)} ${plural(reports, "owner")} had reported it. ${usual ? Count(usual) : "Less than one"} would be usual.`;
  }
  const typical = usual ? `${count(usual)} ${plural(usual, "report")}` : "less than one report";
  return `An average car would have ${typical}. This one has ${count(reports)}.`;
}

function aboutState(v: Counted, at: number, recount: Recount) {
  const until = recount.months[at]!;
  const reports = v.line[at]!;
  if (reports < 3) {
    const who = reports ? `${Count(reports)} ${plural(reports, "owner reports", "owners report")} this. ` : "";
    return `${who}We wait for three before we compare.`;
  }
  if (v.corrected_month && v.corrected_month <= until) {
    return `It stands out from ${month(v.corrected_month)}, after allowing for every other car we compared.`;
  }
  if (v.alone_month && v.alone_month <= until) {
    return `Unusual on its own, but not once we allow for having compared ${recount.tested.toLocaleString("en-US")} groups of cars.`;
  }
  return "That is within what chance can produce.";
}

function Years({ c, choices, onClose }: { c: Case; choices: Span[]; onClose: () => void }) {
  return (
    <Sheet title="Which model years?" onClose={onClose}>
      <p className="soft">Single years and three-year groups. They were fixed before any search.</p>
      <ul className="rows">
        {choices.map((s) => (
          <li key={`${s.first_year}-${s.last_year}`}>
            <button
              type="button"
              className="pick"
              aria-pressed={s.first_year === c.first && s.last_year === c.last}
              onClick={() => {
                // A decision was about the years it was made for, so it has to be recorded again.
                change(c.id, (now) => ({
                  first: s.first_year,
                  last: s.last_year,
                  decision: now.decision && { ...now.decision, on: "" },
                }));
                onClose();
              }}
            >
              <span className={s.first_year === c.first && s.last_year === c.last ? "strong" : undefined}>
                {years(s.first_year, s.last_year)}
              </span>
              <span className="soft fine">
                {s.reports ? `${count(s.reports)} of ${s.complaints.toLocaleString("en-US")} complaints` : "none"}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Sheet>
  );
}

function AddCar({ c, onClose }: { c: Case; onClose: () => void }) {
  const [draft, setDraft] = useState("");
  const everyone = useApi<GroundReply>(url("/word-tests/ground", { window: "now" })).data?.vehicles;
  const search = useApi<Search>(searchUrl(c.groups)).data;
  const wanted = draft.trim().toUpperCase().split(/\s+/).filter(Boolean);
  const listed = useMemo<[string, string][]>(() => {
    const own = ([make, family]: [string, string]) => make === c.make && family === c.family;
    const from = wanted.length
      ? (everyone ?? []).filter((v) => wanted.every((w) => v.join(" ").includes(w))).sort()
      : (search?.vehicles ?? []).map((v): [string, string] => [v.make, v.family]);
    return from.filter((v) => !own(v)).slice(0, 12);
  }, [wanted.join(" "), everyone, search, c.make, c.family]); // oxlint-disable-line react-hooks/exhaustive-deps
  return (
    <Sheet title="Add a car to compare" onClose={onClose}>
      <input
        className="field"
        autoFocus
        aria-label="Find a car"
        placeholder="Find a car, such as Honda Pilot"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
      />
      <ul className="rows">
        {listed.map(([make, family]) => (
          <li key={make + family}>
            <button
              type="button"
              className="pick"
              onClick={() => {
                change(c.id, { others: [{ make, family }] });
                onClose();
              }}
            >
              {car(make, family)}
            </button>
          </li>
        ))}
      </ul>
      {listed.length ? null : <p className="soft">No car by that name has a recent complaint.</p>}
    </Sheet>
  );
}

const label = (code: string) => code.charAt(0) + code.slice(1).toLowerCase();

function How({ c, counted, recount, onClose }: { c: Case; counted: Counted | null; recount: Recount; onClose: () => void }) {
  const { settings } = recount;
  return (
    <Sheet title="How this is worked out" onClose={onClose}>
      <dl className="terms">
        <div>
          <dt>What we count</dt>
          <dd>
            Complaints that use the words you searched for, each counted once per car.
            {recount.removed ? ` ${Count(recount.removed)} you set aside ${plural(recount.removed, "is", "are")} already gone.` : ""}{" "}
            Reports can only be taken out, never added, so a person can weaken a case but not strengthen it.
          </dd>
        </div>
        {counted ? (
          <div>
            <dt>What “average” means</dt>
            <dd>
              Owners made {counted.complaints.toLocaleString("en-US")} complaints of every kind about this car. We ask how
              many of those would mention this problem if it came up as often as it does for all cars of the same model year
              in the same month. The answer is {counted.expected}.
            </dd>
          </div>
        ) : null}
        <div>
          <dt>When a car stands out</dt>
          <dd>
            Its owners must report the problem at more than {count(settings.null_odds_ratio)} times the odds of other cars,
            in at least {count(settings.min_incidents)} reports. We test again every month as reports arrive, and allow for
            having compared {recount.tested.toLocaleString("en-US")} groups of cars.
            {counted?.alone_month
              ? ` On its own this car would pass in ${month(counted.alone_month)}. ${
                  counted.corrected_month ? `Allowing for all the others, ${month(counted.corrected_month)}.` : "Allowing for all the others, it doesn't."
                }`
              : ""}
          </dd>
        </div>
        {counted?.components.length ? (
          <div>
            <dt>How NHTSA files these reports</dt>
            <dd>
              {counted.components.map((x) => `${label(x.label)}, ${x.complaints}`).join(". ")}. One report can carry several codes.
            </dd>
          </div>
        ) : null}
        <div>
          <dt>What it can't tell you</dt>
          <dd>
            That a defect exists. Words can match by accident, news can bring in reports, and trying many searches will make
            something stand out by chance. The allowance covers cars, not how many searches you try.
          </dd>
        </div>
        <div>
          <dt>The method by name</dt>
          <dd>
            A conditional hypergeometric e-process against odds of {settings.null_odds_ratio}, by month and model year, with
            e-BH at {settings.fdr_q} across cars.{" "}
            {counted ? `Evidence today is 10 to the power of ${counted.log10_e.toFixed(1)}. Average reports: ${about(counted.expected)}.` : ""}{" "}
            <a href={url("/word-tests/case", { ...where(c) })} target="_blank" rel="noreferrer">
              See the numbers
            </a>
          </dd>
        </div>
      </dl>
    </Sheet>
  );
}
