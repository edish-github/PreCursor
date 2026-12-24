import { useMemo } from "react";
import { useLocation } from "wouter";
import { type Search, useApi } from "../api";
import { type Choice, change, searchUrl } from "../cases";
import { Landscape } from "../Landscape";
import { about, car, count, plural, today } from "../text";
import { type StepProps, tally } from "./Case";
import { openQuestions, subject } from "./Doubt";

export const CHOICES: Record<Choice, { name: string; means: string; done: string }> = {
  raise: { name: "Raise it", means: "It deserves a formal look", done: "Raised for a closer look" },
  watch: { name: "Keep watching", means: "Bring it back when new reports arrive", done: "Being watched" },
  aside: { name: "Set it aside", means: "Explained, or not a safety problem", done: "Set aside" },
};

export const defaultFinding = (c: StepProps["c"], counted: number) =>
  `${counted ? "Owners of" : "No reports counted for"} the ${subject(c)}${counted ? " report" : ""}: ${c.text.toLowerCase()}.`;

export function Decide({ c, counted, reports }: StepProps) {
  const [, go] = useLocation();
  const search = useApi<Search>(searchUrl(c.groups)).data;
  const hills = useMemo(
    () =>
      search?.vehicles
        .filter((v) => v.state === "FLAGGED")
        .map((v) => ({ id: `${v.make}|${v.family}`, name: v.make === c.make && v.family === c.family ? car(v.make, v.family) : "", place: v.place })) ?? [],
    [search, c.make, c.family],
  );
  const { out } = tally(c, reports);
  const open = openQuestions({ c, reports });
  const choice = c.decision?.choice;
  const why = c.decision?.why ?? "";
  const edit = (next: { choice?: Choice; why?: string }) =>
    change(c.id, (now) => ({
      decision: { choice: "raise", why: "", ...now.decision, ...next, on: "" },
    }));
  const ready = c.decision !== null && why.trim().length > 0;

  return (
    <div className="decide enter">
      <h1 className="unseen">Decide what happens next</h1>
      <section className="dark finding" aria-label="Your finding">
        <Landscape view="night" rise={search?.rise} hills={hills} picked={c.make + c.family} />
        <textarea
          className="mid"
          aria-label="What owners report, in one sentence"
          rows={4}
          maxLength={300}
          value={c.finding ?? defaultFinding(c, reports.length - out)}
          onChange={(event) => change(c.id, { finding: event.target.value })}
        />
        <p className="soft" style={{ marginTop: 20, maxWidth: 420 }}>
          {counted
            ? `${count(counted.reports)[0]!.toUpperCase()}${count(counted.reports).slice(1)} ${plural(counted.reports, "report")}, where ${about(counted.expected)} would be usual.`
            : "Too few complaints of any kind to compare."}{" "}
          You can edit the sentence above.
        </p>
      </section>
      <form
        className="card next"
        onSubmit={(event) => {
          event.preventDefault();
          if (!ready) return;
          change(c.id, { decision: { ...c.decision!, why: why.trim(), on: today() } });
          go(`/case/${c.id}/file`);
        }}
      >
        <h2 className="sub">What should happen next?</h2>
        <fieldset className="choices">
          <legend className="unseen">Your decision</legend>
          {(Object.keys(CHOICES) as Choice[]).map((key) => (
            <label key={key} className="choice">
              <input type="radio" name="choice" checked={choice === key} onChange={() => edit({ choice: key })} />
              <span className="strong">{CHOICES[key].name}</span>
              <br />
              <span className="soft fine">{CHOICES[key].means}</span>
            </label>
          ))}
        </fieldset>
        <label>
          <span className="soft fine">Why</span>
          <textarea
            className="field"
            style={{ marginTop: 8 }}
            placeholder="The reason someone else will need"
            value={why}
            disabled={!choice}
            onChange={(event) => edit({ why: event.target.value })}
          />
        </label>
        {open.length ? (
          <p className="soft fine" style={{ marginTop: 14 }}>
            Still open: {open.join(" ")}
          </p>
        ) : null}
        <div className="foot">
          <span className="soft fine">Saved in this browser only</span>
          <button className="btn" disabled={!ready}>
            Record decision
          </button>
        </div>
      </form>
    </div>
  );
}
