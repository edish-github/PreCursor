import { useEffect, useMemo, useState } from "react";
import { Link, useLocation } from "wouter";
import { type Opinions, type Recount, type Report, type Search, useApi, url } from "../api";
import {
  type Case, type CaseFile, aside, fromLink, newCase, openCase, opinionsUrl, recountUrl, searchUrl, toLink, where,
} from "../cases"; // prettier-ignore
import { Landscape } from "../Landscape";
import { Count, about, car, count, month, plain, plural, sentences, snippet, years } from "../text";
import { Mark, Marked, Problem, Waiting, useTitle } from "../ui";
import { compareReadings, tally, useReports } from "./Case";
import { CHOICES, defaultFinding } from "./Decide";
import { openQuestions } from "./Doubt";

const NHTSA = "https://www.nhtsa.gov/complaints?nhtsaId=";

export function OwnFile({ c }: { c: Case }) {
  const [copied, setCopied] = useState("");
  const copy = async () => {
    const link = await toLink(c);
    try {
      await navigator.clipboard.writeText(link);
      setCopied("Link copied");
    } catch {
      prompt("Copy this link", link);
    }
  };
  return (
    <Sheet c={c}>
      <Link href={`/case/${c.id}/decide`} className="btn white wide-only">
        Back to the case
      </Link>
      <button type="button" className="btn" onClick={() => void copy()} aria-live="polite">
        {copied || "Copy link"}
      </button>
    </Sheet>
  );
}

export function SharedFile() {
  const [file, setFile] = useState<CaseFile | null>();
  const [, go] = useLocation();
  useEffect(() => {
    const open = () => void fromLink(location.hash).then(setFile);
    open();
    addEventListener("hashchange", open);
    return () => removeEventListener("hashchange", open);
  }, []);
  if (file === undefined) return <Waiting>Opening the file</Waiting>;
  if (!file) {
    return (
      <div className="page">
        <main id="main" className="notice">
          <h1 className="mid">This link is incomplete.</h1>
          <p className="soft">Part of it may have been cut off. Ask the sender to copy it again.</p>
          <Link href="/" className="btn">
            Go to Precursor
          </Link>
        </main>
      </div>
    );
  }
  const asCase: Case = { ...file, id: "", step: "read", changed: 0, others: [], line: [], seen: 0 };
  return (
    <Sheet key={JSON.stringify(file)} c={asCase} shared>
      <button
        type="button"
        className="btn"
        onClick={() => {
          // The sender's reading and decision are theirs. Only the question and the records carry over.
          const { make, family, first, last, text, groups, kept } = file;
          const start = { make, family, first, last, text, groups };
          go(`/case/${(file.example ? openCase(start, file) : newCase(start, { kept })).id}/read`);
        }}
      >
        Check it yourself
      </button>
    </Sheet>
  );
}

function download(c: Case, reports: Report[]) {
  const cell = (v: string | number) => `"${String(v).replaceAll('"', '""').replace(/^([=+\-@])/, "'$1")}"`;
  const rows = reports.map((r) => [
    r.odino, r.model_year, r.month, c.marks[r.odino] === "other" ? "set aside" : (c.marks[r.odino] ?? "unread"),
    r.components.join("; "), plain(r.segments),
  ]); // prettier-ignore
  const head = ["nhtsa_complaint", "model_year", "month_public", "person", "nhtsa_components", "text"];
  const text = [head, ...rows].map((row) => row.map(cell).join(",")).join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/csv" }));
  link.download = `precursor-${c.make}-${c.family}-${c.first}-${c.last}.csv`.toLowerCase().replaceAll(" ", "-");
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function Sheet({ c, shared = false, children }: { c: Case; shared?: boolean; children: React.ReactNode }) {
  const recount = useApi<Recount>(recountUrl(c));
  const search = useApi<Search>(searchUrl(c.groups)).data;
  const { reports, failed, again } = useReports(c);
  useTitle(`${car(c.make, c.family)} ${years(c.first, c.last)}`);
  const hills = useMemo(
    () => search?.vehicles.filter((v) => v.state === "FLAGGED").map((v) => ({ id: v.make + v.family, name: "", place: v.place })) ?? [],
    [search],
  );
  const v = recount.data?.status === "TESTED" ? recount.data : null;
  const error = recount.error ?? (failed as never);

  return (
    <div className="page">
      <header className="bar" style={{ gridTemplateColumns: "1fr auto" }}>
        <div>
          <Mark />
        </div>
        <div className="end">
          {reports ? (
            <button type="button" className="btn white wide-only" onClick={() => download(c, reports)}>
              Reports as a spreadsheet
            </button>
          ) : null}
          <button type="button" className="btn white wide-only" onClick={() => print()}>
            Print or save as PDF
          </button>
          {children}
        </div>
      </header>
      <main id="main" className="body">
        {error ? (
          <Problem
            error={error}
            retry={() => {
              recount.retry();
              again();
            }}
          />
        ) : !reports || !recount.data ? (
          <Waiting>Counting the reports again</Waiting>
        ) : (
          <article className="card paper enter">
            <div className="cover sky">
              <Landscape view="cover" rise={search?.rise} hills={hills} picked={c.make + c.family} animate={false} />
            </div>
            <div className="inside">
              <h1 className="mid">{c.finding?.trim() || defaultFinding(c, reports.length - tally(c, reports).out)}</h1>
              <p className="soft" style={{ marginTop: 12 }}>
                {c.decision?.on ? `${CHOICES[c.decision.choice].done}, ${c.decision.on}.` : "No decision recorded yet."}
                {c.example ? " A worked example, prepared by the Precursor team with AI help." : ""}
              </p>
              <Parts c={c} reports={reports} v={v} />
              <p className="soft fine" style={{ marginTop: 40 }}>
                {shared
                  ? "The counts on this page were worked out again when you opened it, from NHTSA's files. The notes and the decision are the sender's."
                  : "Whoever opens your link sees the counts worked out again from NHTSA's files. The notes and the decision are yours."}
              </p>
            </div>
          </article>
        )}
      </main>
    </div>
  );
}

function Parts({ c, reports, v }: { c: Case; reports: Report[]; v: Extract<Recount, { status: "TESTED" }> | null }) {
  const out = new Set(aside(c));
  const kept = reports.filter((r) => !out.has(r.odino));
  const { out: gone, unread } = tally(c, reports);
  const seen = reports.length - unread;
  const [all, setAll] = useState(false);
  const readings = compareReadings(c, reports, useApi<Opinions>(opinionsUrl(c)).data);
  // The three that say it most fully in one sentence of ordinary length.
  const told = useMemo(() => {
    const score = (r: Report) => {
      const main = sentences(r.segments, c.groups).find((s) => s.main);
      if (!main) return -Infinity;
      const marked = Math.min(main.segments.filter((s) => s.marks.length).length, c.groups.length);
      return marked * 200 - Math.abs(plain(main.segments).length - 120);
    };
    return kept.toSorted((a, b) => score(b) - score(a)).slice(0, 3);
  }, [kept, c.groups]);
  const notes = Object.entries(c.notes).filter(([, text]) => text?.trim());
  const open = openQuestions({ c, reports });

  return (
    <dl className="parts">
      <dt>What owners say</dt>
      <dd>
        {told.length ? null : <p>No reports are counted.</p>}
        {told.map((r) => (
          <div key={r.odino} className="each">
            <p className="owners">“{snippet(sentences(r.segments, c.groups), 260)}”</p>
            <p className="soft fine">
              {r.model_year} {car(c.make, c.family)}, {month(r.month)}. <a href={NHTSA + r.odino}>NHTSA complaint {r.odino}</a>
            </p>
          </div>
        ))}
      </dd>
      <dt>Why it stands out</dt>
      <dd>
        <p>
          {v
            ? `${Count(v.reports)} ${plural(v.reports, "report")}, where ${about(v.expected)} would be usual for a car with as many complaints. ${
                v.corrected_month
                  ? `It stands out from ${month(v.corrected_month)}, after allowing for every other car compared.`
                  : "That isn't enough to stand out from every other car compared."
              }`
            : "There are too few complaints of any kind to compare it with other cars."}
        </p>
      </dd>
      <dt>Already on record</dt>
      <dd>
        {c.kept.length ? (
          c.kept.map((k) => (
            <p key={k.from} className="each">
              {k.url ? <a href={k.url}>{k.from}</a> : k.from}
              {k.day ? `, ${month(k.day)}` : ""}. <span className="soft">{k.what}</span>
            </p>
          ))
        ) : (
          <p>Nothing was kept from the official records.</p>
        )}
      </dd>
      {notes.length || c.decision?.why ? (
        <>
          <dt>{c.example ? "What we concluded" : "What the person concluded"}</dt>
          <dd>
            {c.decision?.why ? <p>{c.decision.why}</p> : null}
            {notes.map(([key, text]) => (
              <p key={key} className="soft">
                {text}
              </p>
            ))}
          </dd>
        </>
      ) : null}
      <dt>What we don't know</dt>
      <dd>
        <p>
          Whether a defect exists. Reports were found by matching words
          {seen ? `, and ${unread ? count(seen) : "all of them"} ${unread && seen === 1 ? "was" : "were"} read${c.example ? "" : " by a person"}` : ""}.{" "}
          {open.join(" ")}
        </p>
      </dd>
      <dt>Every report</dt>
      <dd>
        <p>
          {Count(kept.length)} counted{gone ? `, ${count(gone)} set aside` : ""}.{" "}
          {readings.both ? `${c.example ? "A second AI" : "An AI"} read ${count(readings.both)} of them too and agreed on ${count(readings.both - readings.differ.length - readings.unsure)}. ` : ""}
          <button type="button" className="link no-print" onClick={() => setAll(!all)}>
            {all ? "Hide them" : "Show them"}
          </button>{" "}
          <a className="no-print" href={url("/word-tests/case", { ...where(c), without: aside(c).join(",") || null })} target="_blank" rel="noreferrer">
            See the numbers
          </a>
        </p>
        {all
          ? reports.map((r) => (
              <div key={r.odino} className="each fine">
                <p className="soft">
                  <a href={NHTSA + r.odino}>{r.odino}</a>, {r.model_year}, {month(r.month)}
                  {out.has(r.odino) ? ". Set aside" : ""}
                </p>
                <p>
                  <Marked segments={r.segments} />
                </p>
              </div>
            ))
          : null}
      </dd>
    </dl>
  );
}
