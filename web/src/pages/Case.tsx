import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "wouter";
import { type Opinions, type Recount, type Report, type Tested, allReports, useApi } from "../api";
import {
  type Case, STEPS, type Step, aside, change, recountUrl, remember, reportsUrl, useCase, useStored, where,
} from "../cases"; // prettier-ignore
import { capital, car, years } from "../text";
import { Bar, Mark, Problem, Waiting, useTitle } from "../ui";
import { Compare } from "./Compare";
import { Decide } from "./Decide";
import { Doubt } from "./Doubt";
import { OwnFile } from "./File";
import { Read } from "./Read";

export type StepProps = {
  c: Case;
  /** Null when the vehicle has too few complaints of any kind to compare. */
  counted: Tested | null;
  recount: Recount;
  reports: Report[];
};

/** The latest answer, kept on screen while a recount is on its way. */
function useLatest<T>(value: T | undefined): T | undefined {
  const last = useRef(value);
  if (value !== undefined) last.current = value;
  return last.current;
}

export function CasePage({ id, step }: { id: string; step: string }) {
  const c = useCase(id);
  if (!c) {
    return (
      <div className="page">
        <Bar />
        <main id="main" className="notice">
          <h1 className="mid">This case isn't in this browser.</h1>
          <p className="soft">Cases are kept only where they were made. Ask for a shared link instead.</p>
          <Link href="/" className="btn">
            Ask a question
          </Link>
        </main>
      </div>
    );
  }
  return step === "file" ? <OwnFile c={c} /> : <Steps c={c} step={STEPS.find((s) => s === step) ?? "read"} />;
}

export function useReports(c: Case) {
  const [reports, setReports] = useState<Report[]>();
  const [failed, setFailed] = useState<unknown>();
  const [attempt, setAttempt] = useState(0);
  const key = JSON.stringify(where(c));
  useEffect(() => {
    let live = true;
    setFailed(undefined);
    allReports(reportsUrl(c)).then(
      (all) => live && setReports(all),
      (error: unknown) => live && setFailed(error),
    );
    return () => {
      live = false;
    };
    // The address of the reports is all that matters here, not the person's marks.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [key, attempt]);
  return { reports, failed, again: () => setAttempt((n) => n + 1) };
}

function Steps({ c, step }: { c: Case; step: Step }) {
  const answer = useApi<Recount>(recountUrl(c));
  const recount = useLatest(answer.data);
  const { reports, failed, again } = useReports(c);
  const stored = useStored();
  const name = `${car(c.make, c.family)} ${years(c.first, c.last)}`;
  useTitle(`${capital(step)}: ${name}`);

  useEffect(() => {
    if (c.step !== step) change(c.id, { step });
    // Only when this tab moves. Two tabs on different steps would otherwise answer each other forever.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [c.id, step]);
  useEffect(() => {
    if (answer.data?.status === "TESTED") {
      remember(c.id, { line: answer.data.line, seen: answer.data.reports + answer.data.removed });
    }
  }, [answer.data, c.id]);

  const props = useMemo(
    () =>
      recount && reports ? { c, recount, reports, counted: recount.status === "TESTED" ? recount : null } : null,
    [c, recount, reports],
  );
  const Now = { read: Read, compare: Compare, doubt: Doubt, decide: Decide }[step];

  return (
    <div className="page">
      <header className="bar casebar">
        <div className="named">
          <Mark short />
          <p className="title">
            <span className="strong">{name}</span> <span className="soft">{c.text}</span>
          </p>
        </div>
        <nav className="tabs" aria-label="Steps of this case">
          {STEPS.map((s) => (
            <Link key={s} href={`/case/${c.id}/${s}`} aria-current={s === step ? "step" : undefined}>
              {capital(s)}
            </Link>
          ))}
        </nav>
        <p className="end">{!stored ? "Not saved" : c.example ? "Worked example" : "Saved"}</p>
      </header>
      <main id="main" className="body incase">
        {props && !answer.error ? (
          <Now key={step} {...props} />
        ) : answer.error || failed ? (
          <Problem
            error={answer.error ?? (failed as never)}
            retry={() => {
              answer.retry();
              again();
            }}
          />
        ) : (
          <Waiting>Fetching the reports</Waiting>
        )}
      </main>
    </div>
  );
}

/** Where the AI's reading and the person's differ, among the reports both have read. */
export function compareReadings(c: Case, reports: Report[], opinions: Opinions | undefined) {
  const both = reports.flatMap((report) => {
    const mine = c.marks[report.odino];
    const [verdict, quote] = opinions?.items[report.odino] ?? [];
    return mine && verdict ? [{ report, mine, verdict, quote: quote ?? "" }] : [];
  });
  return {
    both: both.length,
    differ: both.filter((r) => r.verdict !== "unclear" && (r.verdict === "yes") !== (r.mine === "same")),
    unsure: both.filter((r) => r.verdict === "unclear").length,
  };
}

/** Reports still counted, and how many of them the person has read. */
export function tally(c: Case, reports: Report[]) {
  const out = new Set(aside(c));
  const listed = reports.filter((r) => out.has(r.odino)).length;
  const fit = reports.filter((r) => c.marks[r.odino] === "same").length;
  return { out: listed, fit, unread: reports.length - listed - fit, total: reports.length };
}
