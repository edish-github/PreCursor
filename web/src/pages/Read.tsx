import { type PointerEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "wouter";
import { type Opinions, type Recount, useApi, url } from "../api";
import { change, opinionsUrl, where } from "../cases";
import { EXAMPLES } from "../example";
import { capital, car, count, month, plural, sentences, snippet, years } from "../text";
import { Quote } from "../ui";
import { type StepProps, tally } from "./Case";

const VERDICT = { same: "Fits", other: "Set aside" };
const NHTSA = "https://www.nhtsa.gov/complaints?nhtsaId=";

export function Read({ c, counted, reports }: StepProps) {
  const texts = useMemo(() => reports.map((r) => sentences(r.segments, c.groups)), [reports, c.groups]);
  const [at, setAt] = useState(() => {
    const unread = reports.findIndex((r) => !c.marks[r.odino]);
    const opens = c.example && EXAMPLES.find((e) => e.file.family === c.family)?.opens;
    return Math.max(0, unread < 0 ? reports.findIndex((r) => r.odino === opens) : unread);
  });
  const report = reports[at];
  const list = useRef<HTMLUListElement>(null);
  const page = useRef<HTMLDivElement>(null);
  const drag = useRef<number | null>(null);
  const pressed = useRef(false);
  const { out, unread } = tally(c, reports);
  const mark = report && c.marks[report.odino];
  // What it said before anything was set aside, so "no longer" is only said when it did.
  const before = useApi<Recount>(counted?.state === "FLAGGED" ? null : url("/word-tests/case", where(c))).data;
  // Shown only once the person has decided, so it can't lead them.
  const opinion = useApi<Opinions>(opinionsUrl(c)).data?.items[report?.odino ?? ""];

  // The button just pressed gives way to others. Keep the keyboard where it was.
  const acts = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (pressed.current && document.activeElement === document.body) acts.current?.querySelector<HTMLElement>(".btn")?.focus();
    pressed.current = false;
  }, [mark]);

  const move = useCallback((to: number) => setAt(Math.max(0, Math.min(reports.length - 1, to))), [reports.length]);
  const judge = useCallback(
    (verdict: "same" | "other" | null) => {
      if (!report) return;
      change(c.id, (now) => {
        const marks = { ...now.marks };
        if (verdict) marks[report.odino] = verdict;
        else delete marks[report.odino];
        return { marks };
      });
      if (verdict === "same") move(at + 1);
    },
    [report, c.id, at, move],
  );

  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const does: Record<string, () => void> = {
        s: () => judge("same"),
        x: () => judge("other"),
        z: () => judge(null),
        ArrowDown: () => move(at + 1),
        ArrowUp: () => move(at - 1),
      };
      const act = does[event.key];
      if (!act) return;
      const moves = event.key.startsWith("Arrow");
      // Holding a key must not sort a pile of reports, and arrows scroll a long one being read.
      if (event.repeat && !moves) return;
      const text = page.current;
      if (moves && text && text.contains(document.activeElement) && text.scrollHeight > text.clientHeight) return;
      event.preventDefault();
      act();
    };
    addEventListener("keydown", press);
    return () => removeEventListener("keydown", press);
  }, [judge, move, at]);

  useEffect(() => {
    list.current?.children[at]?.scrollIntoView({ block: "nearest" });
    page.current?.scrollTo(0, 0);
  }, [at]);

  if (!report) {
    return (
      <div className="notice enter">
        <h1 className="mid">No reports to read.</h1>
        <p className="soft">
          No owner of a {years(c.first, c.last)} {car(c.make, c.family)} used these words. Try other model years.
        </p>
        <Link href={`/case/${c.id}/compare`} className="btn">
          Choose model years
        </Link>
      </div>
    );
  }
  const release = (event: PointerEvent) => {
    const moved = drag.current === null ? 0 : event.clientX - drag.current;
    drag.current = null;
    if (event.pointerType !== "touch" || Math.abs(moved) < 90) return;
    judge(moved > 0 ? "same" : "other");
  };
  const remain = reports.length - out;
  const stands =
    counted?.state === "FLAGGED"
      ? ", and the car still stands out"
      : before?.status === "TESTED" && before.state === "FLAGGED"
        ? ", and the car no longer stands out"
        : "";
  const done = !unread;
  const lastOne = at === reports.length - 1;

  return (
    <div className="read enter">
      <h1 className="unseen">What owners wrote</h1>
      <ul className="reports" ref={list} aria-label="Reports, oldest first">
        {reports.map((r, i) => (
          <li key={r.odino}>
            <button
              type="button"
              className={`report${c.marks[r.odino] === "other" ? " out" : ""}`}
              aria-current={i === at ? "true" : undefined}
              onClick={() => setAt(i)}
            >
              <span className="when">
                {month(r.month)}
                <span>{c.marks[r.odino] ? VERDICT[c.marks[r.odino]!] : ""}</span>
              </span>
              <span className="said">{snippet(texts[i]!)}</span>
            </button>
          </li>
        ))}
      </ul>
      <article
        className="card words"
        aria-label={`Report ${at + 1} of ${reports.length}`}
        onPointerDown={(event) => {
          drag.current = event.clientX;
        }}
        onPointerUp={release}
        onPointerCancel={() => {
          drag.current = null;
        }}
      >
        <div className="said-in-full enter" key={report.odino} ref={page} tabIndex={0} role="group" aria-label="The owner's words">
          <Quote all={texts[at]!} />
          <p className="source">
            Owner of a {report.model_year} {car(c.make, c.family)}, {month(report.month)}.{" "}
            <a href={NHTSA + report.odino} target="_blank" rel="noreferrer">
              NHTSA complaint {report.odino}
            </a>
          </p>
          {mark && opinion ? <p className="source second">{second(opinion, mark, c.example ? "A second AI" : "An AI")}</p> : null}
        </div>
        <div className="judge" ref={acts} onClick={() => (pressed.current = true)}>
          {mark === "other" ? (
            <>
              <p aria-live="polite">
                Set aside. {capital(count(remain))} {plural(remain, "report remains", "reports remain")}{stands}.{" "}
                <button type="button" className="link" onClick={() => judge(null)}>
                  Undo
                </button>
              </p>
              <div className="acts">
                {done ? <Onward id={c.id} /> : <Next onClick={() => move(lastOne ? firstUnread(reports, c.marks) : at + 1)} />}
              </div>
            </>
          ) : (
            <>
              <div className="acts">
                <button type="button" className={`btn${mark ? " pale" : ""}`} onClick={() => judge("same")}>
                  {mark ? "Fits" : "Same problem"}
                </button>
                <button type="button" className="btn pale" onClick={() => judge("other")}>
                  Something else
                </button>
                {done ? <Onward id={c.id} /> : null}
              </div>
              <p className="soft fine">
                {at + 1} of {reports.length}
                {unread && unread < reports.length ? `, ${count(unread)} left to read` : ""}
              </p>
            </>
          )}
        </div>
      </article>
    </div>
  );
}

function second([verdict, quote]: Opinions["items"][string], mark: "same" | "other", who: string) {
  if (verdict === "unclear") return `${who} read this too, and gave no usable answer.`;
  const agrees = (verdict === "yes") === (mark === "same");
  const why = verdict === "yes" ? `, going by “${quote}”` : "";
  return agrees
    ? `${who} read this too, and agrees${why}.`
    : `${who} read this differently. It would ${verdict === "yes" ? "count it" : "set it aside"}${why}.`;
}

const firstUnread = (reports: StepProps["reports"], marks: Record<string, string>) =>
  Math.max(0, reports.findIndex((r) => !marks[r.odino])); // prettier-ignore

const Next = ({ onClick }: { onClick: () => void }) => (
  <button type="button" className="btn" onClick={onClick}>
    Next report
  </button>
);

const Onward = ({ id }: { id: string }) => (
  <Link href={`/case/${id}/compare`} className="btn">
    Compare with other cars
  </Link>
);
