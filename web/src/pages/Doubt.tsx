import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link } from "wouter";
import { type OfficialRecord, type Opinions, type Segment, useApi, url } from "../api";
import { type Case, type Kept, QUESTIONS, type Question, change, opinionsUrl, where } from "../cases";
import { Count, about, capital, car, count, day, month, plain, plural, sentences, snippet, years } from "../text";
import { Marked, Problem } from "../ui";
import { type StepProps, compareReadings, tally } from "./Case";

type Records = { total: number; relevant: number; items: OfficialRecord[] };
type Alike = { compared: number; total: number; pairs: { first: string; second: string; why: string; shared: number | null }[] };

const ASKED: Record<Question, string> = {
  same: "Are they all the same problem?",
  popular: "Is it just a popular car?",
  repeat: "Is it one person many times?",
  known: "Has someone already dealt with it?",
};

export function Doubt(props: StepProps) {
  const { c, counted } = props;
  const [open, setOpen] = useState<Question>("known");
  const card = useRef<HTMLElement>(null);
  const first = useRef(true);
  useEffect(() => {
    // The button that opened the card is gone, so the keyboard moves into the card.
    if (!first.current) card.current?.focus({ preventScroll: true });
    first.current = false;
  }, [open]);
  const alike = useApi<Alike>(url("/word-tests/alike", where(c)));
  const records = useApi<Records>(url("/word-tests/records", where(c)));
  const { fit, out, unread } = tally(c, props.reports);
  const readings = compareReadings(c, props.reports, useApi<Opinions>(opinionsUrl(c)).data);

  const short: Record<Question, string> = {
    same: unread
      ? `${Count(unread)} not read yet.`
      : `${Count(fit)} ${plural(fit, "fits", "fit")}. ${out ? `${Count(out)} set aside.` : "None set aside."}${
          readings.differ.length ? ` ${c.example ? "A second AI" : "An AI"} reads ${count(readings.differ.length)} differently.` : ""
        }`,
    popular: counted ? "We compare rates, not totals." : "Too few complaints to say.",
    repeat: c.checked.repeat
      ? c.example ? "Checked." : "Checked by you."
      : alike.data
        ? alike.data.pairs.length
          ? `${Count(alike.data.pairs.length)} ${plural(alike.data.pairs.length, "pair")} to look at.`
          : "Not checked yet."
        : "",
    known: c.kept.length
      ? `${Count(c.kept.length)} ${plural(c.kept.length, "record")} kept.`
      : records.data
        ? `${Count(records.data.relevant)} ${plural(records.data.relevant, "record")} to read.`
        : "",
  };

  return (
    <>
      <h1 className="mid enter" style={{ padding: "16px 0 32px" }}>
        What would make this wrong?
      </h1>
      <div className="doubts">
        {QUESTIONS.map((q) =>
          q === open ? (
            <section key={q} className="doubt dark open" aria-label={ASKED[q]} tabIndex={-1} ref={card}>
              <h2 className="sub" style={{ fontSize: "clamp(26px, 2.6vw, 34px)" }}>
                {ASKED[q]}
              </h2>
              {q === "same" ? <Same {...props} readings={readings} /> : null}
              {q === "popular" ? <Popular {...props} /> : null}
              {q === "repeat" ? <Repeat {...props} alike={alike} /> : null}
              {q === "known" ? <Known c={c} records={records} /> : null}
              <Note c={c} question={q} />
            </section>
          ) : (
            <button key={q} type="button" className="card doubt" onClick={() => setOpen(q)}>
              <span className="sub" style={{ fontFamily: "var(--serif)", fontWeight: 300 }}>
                {ASKED[q]}
              </span>
              <span className="answer">{short[q]}</span>
            </button>
          ),
        )}
      </div>
      <div className="tools">
        <p className="soft">Leave a question open if you can't answer it. The case file will say so.</p>
        <Link href={`/case/${c.id}/decide`} className="btn last" style={{ textDecoration: "none" }}>
          Decide what to do
        </Link>
      </div>
    </>
  );
}

function Note({ c, question }: { c: Case; question: Question }) {
  return (
    <label style={{ marginTop: "auto", paddingTop: 20, display: "block" }}>
      <span className="soft fine">Your note</span>
      <textarea
        className="field"
        style={{ marginTop: 8, minHeight: 76, fieldSizing: "content", maxHeight: 168 }}
        placeholder="What do you conclude?"
        value={c.notes[question] ?? ""}
        onChange={(event) => {
          const text = event.target.value;
          change(c.id, (now) => ({ notes: { ...now.notes, [question]: text } }));
        }}
      />
    </label>
  );
}

function Same({ c, reports, readings }: StepProps & { readings: ReturnType<typeof compareReadings> }) {
  const { fit, unread } = tally(c, reports);
  const gone = reports.filter((r) => c.marks[r.odino] === "other");
  const agreed = gone.filter((r) => !readings.differ.some((d) => d.report === r));
  return (
    <>
      <p className="soft" style={{ margin: "14px 0 18px", maxWidth: 620 }}>
        {c.example ? "With AI help, we read" : "You read"} {unread ? `${count(reports.length - unread)} of ${count(reports.length)}` : `all ${count(reports.length)}`}. {Count(fit)}{" "}
        {plural(fit, "describes", "describe")} the same problem.
        {gone.length ? ` ${Count(gone.length)} ${plural(gone.length, "doesn't", "don't")}, so ${plural(gone.length, "it no longer counts", "they no longer count")}.` : ""}
        {readings.both ? ` ${c.example ? "A second AI" : "An AI"} read ${readings.both === reports.length - unread ? "them all" : `${count(readings.both)} of them`} too, without being told the car. ${verdictOn(readings, c.example)}` : ""}
      </p>
      <div className="scroller" tabIndex={0} role="group" aria-label="Reports to look at again">
        {readings.differ.length ? <h3 className="group">{c.example ? "The second AI" : "The AI"} reads these differently</h3> : null}
        <ul className="rows">
          {readings.differ.map(({ report, mine, quote }) => (
            <li key={report.odino} className="record">
              <span className="soft day">{month(report.month)}</span>
              <span>
                {snippet(sentences(report.segments, c.groups), 200)}
                <br />
                <span className="soft">
                  {mine === "other" ? `Set aside. The AI would count it, going by “${quote}”.` : "Counted. The AI says it is about something else."}
                </span>
              </span>
              <button
                type="button"
                className="link"
                onClick={() => change(c.id, (now) => ({ marks: { ...now.marks, [report.odino]: mine === "other" ? "same" : "other" } }))}
              >
                {mine === "other" ? "Count it again" : "Set aside"}
              </button>
            </li>
          ))}
        </ul>
        {agreed.length && readings.differ.length ? <h3 className="group">Also set aside</h3> : null}
        <ul className="rows">
          {agreed.map((r) => (
            <li key={r.odino} className="record">
              <span className="soft day">{month(r.month)}</span>
              <span>{snippet(sentences(r.segments, c.groups), 200)}</span>
              <button
                type="button"
                className="link"
                onClick={() => change(c.id, (now) => ({ marks: { ...now.marks, [r.odino]: "same" } }))}
              >
                Count it again
              </button>
            </li>
          ))}
        </ul>
        {unread ? (
          <Link href={`/case/${c.id}/read`} className="btn white">
            Read the rest
          </Link>
        ) : null}
      </div>
    </>
  );
}

function verdictOn({ both, differ, unsure }: ReturnType<typeof compareReadings>, example?: boolean) {
  const agreed = both - differ.length - unsure;
  const rest = unsure ? ` It gave no usable answer on ${count(unsure)}.` : "";
  const agree = example ? "The two readings agree" : "It agrees with you";
  return agreed === both ? `${agree} on all of them.` : `${agree} on ${count(agreed)}.${rest}`;
}

function Popular({ c, counted, recount }: StepProps) {
  if (!counted) return <p className="soft">Too few complaints of any kind to compare rates.</p>;
  const single = recount.choices.filter((s) => s.first_year === s.last_year && s.first_year >= c.first && s.last_year <= c.last);
  const most = Math.max(...single.map((s) => s.reports / s.complaints), counted.expected / counted.complaints);
  const share = (n: number, of: number) => `${((n / of) * 100).toFixed(1)}%`;
  return (
    <>
      <p className="soft" style={{ margin: "14px 0 26px", maxWidth: 620 }}>
        A popular car gets more complaints about everything. Owners made {counted.complaints.toLocaleString("en-US")}{" "}
        complaints of every kind about this one. At the average rate, {about(counted.expected)} would be about this
        problem. There are {count(counted.reports)}.
      </p>
      <p className="soft fine" style={{ marginBottom: 14 }}>
        Share of each car's complaints that are about this problem
      </p>
      <div className="bars">
        {single.map((s) => (
          <Row key={s.first_year} name={`${s.first_year}`} share={s.reports / s.complaints / most} said={`${share(s.reports, s.complaints)}, ${count(s.reports)} ${plural(s.reports, "report")}`} />
        ))}
        <Row name="Average car" share={counted.expected / counted.complaints / most} said={share(counted.expected, counted.complaints)} usual />
      </div>
    </>
  );
}

const Row = ({ name, share, said, usual }: { name: string; share: number; said: string; usual?: boolean }) => (
  <>
    <span>{name}</span>
    <i className={usual ? "usual" : undefined} style={{ width: `${share * 100}%` }} />
    <span className="soft">{said}</span>
  </>
);

function Repeat({ c, reports, alike }: StepProps & { alike: ReturnType<typeof useApi<Alike>> }) {
  const found = alike.data;
  const text = (odino: string) => {
    const report = reports.find((r) => r.odino === odino);
    return report ? plain(report.segments) : "";
  };
  return (
    <>
      <p className="soft" style={{ margin: "14px 0 18px", maxWidth: 620 }}>
        NHTSA doesn't publish names, so nobody can be certain. We compared the wording of{" "}
        {found ? count(found.compared) : "the"} reports, and looked for ones that mention another by its number.{" "}
        {found
          ? found.pairs.length
            ? "These may be one event reported twice. Set one aside if you agree."
            : "None share their wording, and none mentions another."
          : ""}
      </p>
      {alike.error ? <Problem error={alike.error} retry={alike.retry} /> : null}
      <div className="scroller">
        <ul className="rows">
          {found?.pairs.map((p) => (
            <li key={p.first + p.second} className="pairs">
              {[p.first, p.second].map((odino) => (
                <div key={odino}>
                  <p>{text(odino)}</p>
                  <p className="soft" style={{ marginTop: 8 }}>
                    Complaint {odino}.{" "}
                    <button
                      type="button"
                      className="link"
                      onClick={() =>
                        change(c.id, (now) => ({
                          marks: { ...now.marks, [odino]: now.marks[odino] === "other" ? "same" : "other" },
                        }))
                      }
                    >
                      {c.marks[odino] === "other" ? "Count it again" : "Set aside"}
                    </button>
                  </p>
                </div>
              ))}
            </li>
          ))}
        </ul>
        <button
          type="button"
          className="btn white"
          onClick={() => change(c.id, (now) => ({ checked: { ...now.checked, repeat: !now.checked.repeat } }))}
        >
          {c.checked.repeat ? "Mark as not checked" : "I have checked this"}
        </button>
      </div>
    </>
  );
}

const SOURCES: Record<string, string> = { RECALL: "Recall", NOTICE: "Maker's notice" };
const nameOf = (r: OfficialRecord) => `${SOURCES[r.source] ?? "NHTSA investigation"} ${r.campaign}`;

/** The marked words with some text either side, cut at spaces. */
function around(segments: Segment[], length = 300): Segment[] {
  const text = plain(segments);
  if (text.length <= length) return segments;
  const first = segments.findIndex((s) => s.marks.length);
  // Prefer the last mark: notices open with a title that repeats the words.
  const lastMark = segments.findLastIndex((s) => s.marks.length);
  const at = plain(segments.slice(0, Math.max(lastMark, first, 0))).length;
  let from = Math.max(0, Math.min(at - length * 0.7, text.length - length));
  if (from > 0) from = text.indexOf(" ", from) + 1;
  const to = from + length;
  let seen = 0;
  const cut = segments.flatMap((s) => {
    const start = seen;
    seen += s.text.length;
    const piece = s.text.slice(Math.max(0, from - start), Math.max(0, to - start));
    return piece ? [{ ...s, text: piece }] : [];
  });
  if (from > 0) cut.unshift({ text: "… ", marks: [] });
  if (to < text.length) cut.push({ text: " …", marks: [] });
  return cut;
}

function Known({ c, records }: { c: Case; records: ReturnType<typeof useApi<Records>> }) {
  const [all, setAll] = useState(false);
  const [adding, setAdding] = useState(false);
  const about_ = useApi<{ snapshots: Record<string, { observed_at: string }> }>(url("/about")).data;
  const found = records.data;
  const listed = found?.items.filter((r) => all || r.relevant) ?? [];
  const recalled = found?.items.some((r) => r.relevant && r.source === "RECALL");
  const loose = found?.items.filter((r) => !r.relevant && r.source === "RECALL" && r.matched_groups.length) ?? [];
  const kept = (name: string) => c.kept.some((k) => k.from === name);
  const outside = c.kept.filter((k) => !found?.items.some((r) => nameOf(r) === k.from));
  const keep = (item: Kept) =>
    change(c.id, (now) => ({
      kept: [...now.kept, item].sort((a, b) => a.day.localeCompare(b.day)),
    }));
  const drop = (gone: (k: Kept) => boolean) => change(c.id, (now) => ({ kept: now.kept.filter((k) => !gone(k)) }));

  if (adding) {
    return (
      <Attach
        onCancel={() => setAdding(false)}
        onAdd={(item) => {
          keep(item);
          setAdding(false);
        }}
      />
    );
  }
  if (records.error) return <Problem error={records.error} retry={records.retry} />;
  return (
    <>
      <p className="soft" style={{ margin: "14px 0 6px", maxWidth: 640 }}>
        {found
          ? `NHTSA holds ${count(found.total)} ${plural(found.total, "record")} for this car: recalls, investigations and makers' notices. ${
              found.relevant ? `${Count(found.relevant)} ${plural(found.relevant, "uses", "use")} your words.` : "None uses your words."
            } Keep the ones that are about this problem.`
          : "Looking through recalls, investigations and makers' notices."}
      </p>
      <div className="scroller" tabIndex={0} role="group" aria-label="Records">
        <ul className="rows">
          {outside.map((k) => (
            <li key={k.from + k.day + k.what} className="record">
              <span className="soft day">{k.day ? month(k.day) : "No date"}</span>
              <span>
                {k.url ? (
                  <a className="strong" href={k.url} target="_blank" rel="noreferrer">
                    {k.from}
                  </a>
                ) : (
                  <span className="strong">{k.from}</span>
                )}
                <br />
                <span className="soft">{k.what}</span>
              </span>
              <button type="button" className="link" onClick={() => drop((other) => other.from === k.from && other.day === k.day && other.what === k.what)}>
                Remove
              </button>
            </li>
          ))}
          {listed.map((r) => {
            const name = nameOf(r);
            return (
              <li key={r.source + r.number} className="record">
                <span className="soft day">{month(r.day)}</span>
                <span>
                  {r.url ? (
                    <a className="strong" href={r.url} target="_blank" rel="noreferrer">
                      {name}
                    </a>
                  ) : (
                    <span className="strong">{name}</span>
                  )}
                  <br />
                  <span className="soft">
                    <Marked segments={around(r.segments)} />
                    {r.affected ? ` ${r.affected.toLocaleString("en-US")} vehicles.` : ""}
                    {r.copies > 1 ? ` Sent ${count(r.copies)} times, last in ${month(r.last_day)}.` : ""}
                  </span>
                </span>
                {kept(name) ? (
                  <button type="button" className="link" onClick={() => drop((k) => k.from === name)}>
                    Kept. Undo
                  </button>
                ) : (
                  <button
                    type="button"
                    className="link"
                    onClick={() => keep({ from: name, day: r.day, what: plain(around(r.segments)), url: r.url ?? "", quote: "" })}
                  >
                    Keep
                  </button>
                )}
              </li>
            );
          })}
          {found && !recalled ? (
            <li className="record">
              <span className="soft day">{about_ ? month(about_.snapshots.rcl_post_2010!.observed_at) : ""}</span>
              <span>
                <span className="strong">{loose.length ? "No US recall is a close match" : "No US recall found"}</span>
                <br />
                <span className="soft">
                  {loose.length
                    ? `${Count(loose.length)} for this car and these years ${plural(loose.length, "shares", "share")} only everyday words with you, such as “${c.groups[loose[0]!.matched_groups[0]!]![0]}”. Show the others below and read ${plural(loose.length, "it", "them")}`
                    : "None for this car and these years uses your words"}
                  {about_ ? `, as of ${day(about_.snapshots.rcl_post_2010!.observed_at.slice(0, 10))}` : ""}.
                </span>
              </span>
            </li>
          ) : null}
        </ul>
        <p className="fine" style={{ display: "flex", flexWrap: "wrap", gap: "8px 24px", paddingTop: 8 }}>
          <button type="button" className="link" onClick={() => setAdding(true)}>
            Add a record from somewhere else
          </button>
          {found && found.items.length > found.relevant ? (
            <button type="button" className="link" onClick={() => setAll(!all)}>
              {all ? "Show only the ones using your words" : `Show others for this car`}
            </button>
          ) : null}
        </p>
      </div>
    </>
  );
}

function Attach({ onAdd, onCancel }: { onAdd: (item: Kept) => void; onCancel: () => void }) {
  const [wrong, setWrong] = useState("");
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const text = (name: string) => String(data.get(name) ?? "").trim();
    if (!text("from") || !text("what")) return setWrong("Say where it is from and what it says.");
    if (text("day") && !/^\d{4}-(0[1-9]|1[0-2])$/.test(text("day"))) return setWrong("Write the month like this: 2023-08.");
    if (text("url") && !text("url").startsWith("https://")) return setWrong("The link must start with https://.");
    onAdd({ from: text("from"), day: text("day"), what: text("what"), url: text("url"), quote: "" });
  };
  return (
    <form className="attach" onSubmit={submit}>
      <p className="soft">A recall in another country, a news report or a forum thread. It goes into the case file.</p>
      <div className="pair">
        <input name="from" className="field" aria-label="Where it is from" placeholder="Where it is from, such as Transport Canada" autoFocus />
        <input name="day" className="field" type="month" aria-label="Month it became public" placeholder="2023-08" />
      </div>
      <input name="what" className="field" aria-label="What it says" placeholder="What it says" />
      <input name="url" className="field" type="url" aria-label="Link" placeholder="Link, starting with https://" />
      <div className="split" style={{ alignItems: "center", flexDirection: "row" }}>
        <p className="soft fine" role="alert">{wrong}</p>
        <span className="split" style={{ flexDirection: "row", gap: 16, alignItems: "center" }}>
          <button type="button" className="link" onClick={onCancel}>
            Cancel
          </button>
          <button className="btn white">Add it</button>
        </span>
      </div>
    </form>
  );
}

/** The questions nobody has settled yet, as they should be listed to a reader. */
export function openQuestions({ c, reports }: Pick<StepProps, "c" | "reports">): string[] {
  const { unread } = tally(c, reports);
  return [
    ...(unread ? [`${capital(count(unread))} ${plural(unread, "report has", "reports have")} not been read.`] : []),
    ...(c.checked.repeat ? [] : ["Repeat reports from the same owner were not checked."]),
    ...(c.kept.length || c.notes.known ? [] : ["Whether someone has already dealt with it was not checked."]),
  ];
}

export const subject = (c: Pick<Case, "make" | "family" | "first" | "last">) =>
  `${years(c.first, c.last)} ${car(c.make, c.family)}`;
