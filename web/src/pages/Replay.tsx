import { useEffect, useMemo, useState } from "react";
import { Link, Redirect } from "wouter";
import { type Rise, useApi, url } from "../api";
import { Landscape, tall } from "../Landscape";
import { Count, car, count, month, plural, years } from "../text";
import { Bar, Problem, Waiting, useTitle } from "../ui";

export const JEEP = "key-contact-shutoff--jeep-grand-cherokee";

export type Signal = {
  id: string;
  make: string;
  family: string;
  first_year: number;
  last_year: number;
  corrected_month: string | null;
  first_report: string | null;
  recalled_later: string | null;
  recalled_on: string | null;
  months_ahead: number | null;
  reports: number;
};
type Timeline = {
  looks: { month: string; reports: number; corrected: boolean | number }[];
};
type Read = {
  odino: string;
  model_year: number;
  visible_from: string;
  marks: { kind: string; quote: string }[];
};
type Ground = {
  months: string[];
  rise: Rise;
  vehicles: { id: string; make: string; family: string; corrected_month: string; place: number }[];
};

const before = (value: string) => {
  const [y, m] = value.split("-").map(Number) as [number, number];
  return m === 1 ? `${y - 1}-12` : `${y}-${String(m - 1).padStart(2, "0")}`;
};

/** Owners' capitals from 2004 are hard to read at this size. The words are unchanged. */
const sentence = (text: string) => (text === text.toUpperCase() ? text.charAt(0) + text.slice(1).toLowerCase() : text);

/** The Jeep case is published only once every report has been read. Until then there is nothing to replay. */
export function Replay() {
  useTitle("Replay");
  const listed = useApi<{ items: unknown[] }>(url("/signals", { mechanism: "key-contact-shutoff", limit: 1 }));
  if (listed.data) return listed.data.items.length ? <Months /> : <Redirect to="/proof" replace />;
  return (
    <div className="page">
      <Bar />
      <main id="main" className="body">
        {listed.error ? <Problem error={listed.error} retry={listed.retry} /> : <Waiting>Going back to 2004</Waiting>}
      </main>
    </div>
  );
}

function Months() {
  const signal = useApi<Signal>(url(`/signals/${JEEP}`));
  const timeline = useApi<Timeline>(url(`/signals/${JEEP}/timeline`));
  const read = useApi<{ items: Read[] }>(url(`/signals/${JEEP}/reports`, { limit: 100 }));
  const ground = useApi<Ground>(url("/word-tests/ground/key-contact-shutoff"));
  const months = ground.data?.months ?? [];
  const first = signal.data?.first_report ? Math.max(0, months.indexOf(before(signal.data.first_report))) : 0;
  const [at, setAt] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const last = months.length - 1;
  const index = at ?? first;
  const now = months[index];

  useEffect(() => {
    if (!playing) return;
    const tick = setInterval(() => {
      setAt((value) => {
        const next = (value ?? first) + 1;
        if (next >= last) setPlaying(false);
        return Math.min(next, last);
      });
    }, 260);
    return () => clearInterval(tick);
  }, [playing, first, last]);

  const hills = useMemo(
    () =>
      ground.data?.vehicles
        .filter((v) => now && v.corrected_month <= now)
        .map((v) => ({ id: v.id, name: car(v.make, v.family), place: v.place })) ?? [],
    [ground.data, now],
  );

  const failed = [signal, timeline, read, ground].find((a) => a.error);
  const { data: s } = signal;
  const { data: t } = timeline;
  const ready = s && t && read.data && ground.data && now;
  const look = ready ? t.looks.findLast((l) => l.month <= now) : undefined;
  const latest = ready ? read.data!.items.findLast((r) => r.visible_from.slice(0, 7) <= now) : undefined;
  const quote = latest?.marks
    .filter((m) => m.kind === "MECHANISM" || m.kind === "CONDITION")
    .map((m) => m.quote)
    .sort((a, b) => b.length - a.length)[0];
  const stands = s?.corrected_month && now && s.corrected_month <= now;
  const over = index === last && last > 0;

  return (
    <div className="page sky">
      <main id="main" className="replay">
        <Landscape window="past" view={tall() ? "phone" : "replay"} rise={ground.data?.rise} hills={hills} until={index} />
        <Bar />
        {failed?.error ? (
          <Problem error={failed.error} retry={failed.retry} />
        ) : !ready ? (
          <Waiting>Going back to 2004</Waiting>
        ) : (
          <>
            <div className="now">
              <h1 className="mid">{over && s.recalled_on ? "The recall came later still." : `${month(now)}.`}</h1>
              <p style={{ marginTop: 10, maxWidth: 520 }}>
                {over && s.recalled_on && s.months_ahead ? (
                  <>
                    Chrysler recalled these Jeeps in {month(s.recalled_on)}, {Math.round(s.months_ahead / 12)} years after
                    the reports first stood out. We chose this case knowing how it ended, so it tests the method. It doesn't
                    prove we would have caught it.
                  </>
                ) : look?.reports ? (
                  <>
                    {Count(look.reports)} {plural(look.reports, "owner")} of {years(s.first_year, s.last_year)}{" "}
                    {car(s.make, s.family)}s {plural(look.reports, "has", "have")} reported that touching the key switched the
                    car off. {stands ? "It stands out." : "It is too early to say."}
                  </>
                ) : (
                  <>No one has reported it yet for these Jeeps.</>
                )}
              </p>
              {latest && quote && !over ? (
                <p className="latest wide-only">
                  “{sentence(quote)}”
                  <br />
                  <span className="soft fine" style={{ fontFamily: "var(--sans)", fontWeight: 400 }}>
                    Owner of a {latest.model_year} {car(s.make, s.family)}. Complaint {latest.odino}
                  </span>
                </p>
              ) : null}
            </div>
            <div className="line">
              <div className="row">
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    if (over) setAt(first);
                    setPlaying(!playing);
                  }}
                >
                  {playing ? "Pause" : over ? "Play again" : "Play"}
                </button>
                <input
                  type="range"
                  min={0}
                  max={last}
                  value={index}
                  aria-label="Month"
                  aria-valuetext={month(now)}
                  onChange={(event) => {
                    setPlaying(false);
                    setAt(Number(event.target.value));
                  }}
                />
                <Link href="/proof/reader" className="btn white">
                  How the reports were read
                </Link>
              </div>
              <p className="soft fine">
                Only what was public by the chosen month is shown. An AI read each report, and it counts only with the owner's
                exact words. {count(s.reports)[0]!.toUpperCase() + count(s.reports).slice(1)} were counted by February 2014.
              </p>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
