import { Link } from "wouter";
import { type Segment, useApi, url } from "../api";
import { Count, car, count, month, plural } from "../text";
import { Bar, Marked, Problem, Waiting, useTitle } from "../ui";

type Share = { hits: number; total: number; share: number | null };
type Rate = { value: number | null; low: number | null; high: number | null };
type Method = { precision: Rate; recall: Rate };
type Labels = { labelled_by: string; labelled: number; unsure: number; methods: Record<string, Method> };
type Trust = {
  example: { key: string; sent: string } | null;
  read: Record<string, number>;
  outcomes: Record<string, number>;
  quotes: { accepted: number; rejected: Record<string, number> };
  agreement: Share;
  filter_miss_rate: Share;
  first_reader_miss_rate: Share;
  labels: Labels | null;
  attack_test: { passed?: number; total?: number } | null;
  models: { model: string; requests: number }[];
};
type Complaint = {
  odino: string;
  make: string;
  family: string;
  model_year: number;
  visible_from: string;
  segments: Segment[];
  marks: { kind: string; quote: string; mechanism_id: string }[];
};

export function Reader() {
  useTitle("How the AI reads");
  const trust = useApi<Trust>(url("/trust", { mechanism: "key-contact-shutoff" }));
  const key = trust.data?.example?.key;
  const complaint = useApi<Complaint>(key ? url(`/complaints/${key}`) : null);
  const t = trust.data;
  const c = complaint.data;
  const rejected = t ? Object.values(t.quotes.rejected).reduce((a, b) => a + b, 0) : 0;
  const wanted = c?.marks.map((m, i) => ({ ...m, i })).filter((m) => m.kind === "MECHANISM" || m.kind === "CONDITION") ?? [];
  const keep = new Set(wanted.map((m) => m.i));

  return (
    <div className="page">
      <Bar />
      <main id="main" className="body">
        <h1 className="mid enter" style={{ padding: "16px 0 12px", maxWidth: 820 }}>
          The AI reads and quotes. It never counts, and it isn't told which car it is.
        </h1>
        {trust.error ? (
          <Problem error={trust.error} retry={trust.retry} />
        ) : !t ? (
          <Waiting>Fetching a report</Waiting>
        ) : (
          <>
            {c && t.example ? (
              <div className="proofs enter" style={{ marginTop: 24 }}>
                <section className="card">
                  <h2 className="fine soft" style={{ fontFamily: "var(--sans)", fontWeight: 400 }}>
                    What the AI was given
                  </h2>
                  <p className="owners" style={{ marginTop: 14 }}>{t.example.sent}</p>
                  <p className="soft fine">Make, model, year, dates and contact details are taken out first. An odd nickname can slip through.</p>
                </section>
                <section className="dark">
                  <h2 className="fine soft" style={{ fontFamily: "var(--sans)", fontWeight: 400 }}>
                    What it quoted, found again in the owner's own text
                  </h2>
                  <p className="owners soft reading" style={{ marginTop: 14 }}>
                    <Marked segments={c.segments.map((s) => ({ ...s, marks: s.marks.filter((m) => keep.has(m)) }))} />
                  </p>
                  <p className="soft fine">
                    {car(c.make, c.family)} {c.model_year}, {month(c.visible_from)}. NHTSA complaint {c.odino}
                  </p>
                </section>
              </div>
            ) : null}
            <dl className="parts" style={{ maxWidth: 900 }}>
              <dt>One question</dt>
              <dd>
                <p>
                  Did touching or moving the key switch the car off? The AI answers yes, no or unclear, and must copy the words
                  that show it.
                </p>
              </dd>
              <dt>Every quote is checked</dt>
              <dd>
                <p>
                  Ordinary code looks for the quote in the owner's text, letter for letter. {t.quotes.accepted.toLocaleString("en-US")}{" "}
                  were found. {Count(rejected)} {plural(rejected, "was", "were")} not, and {plural(rejected, "was", "were")} thrown away.
                </p>
              </dd>
              <dt>Two readers must agree</dt>
              <dd>
                <p>
                  A second AI model reads every yes without seeing the first answer. A third settles any disagreement. Of{" "}
                  {(t.read.screen ?? 0).toLocaleString("en-US")} complaints read, {(t.outcomes.COUNTED ?? 0).toLocaleString("en-US")} were counted.
                </p>
              </dd>
              <dt>What it misses</dt>
              <dd>
                <p>{missed(t)}</p>
              </dd>
              {t.labels ? (
                <>
                  <dt>How often it's right</dt>
                  <dd>
                    <p>{accuracy(t.labels)}</p>
                  </dd>
                </>
              ) : null}
              <dt>Every car is treated alike</dt>
              <dd>
                <p>
                  The same question, models and rules for all cars, with cars mixed in each request. The AI can't favour one,
                  because it isn't told which it is reading.
                </p>
              </dd>
              <dt>Where AI isn't used</dt>
              <dd>
                <p>
                  Searches on this site match words and don't use AI. All counts, comparisons and dates come from code. The
                  decision is always a person's.
                </p>
              </dd>
            </dl>
            <p className="tools">
              <Link href="/proof/replay" className="btn">
                Replay the Jeep case
              </Link>
            </p>
          </>
        )}
      </main>
    </div>
  );
}

/** Says who labelled, and never calls an AI's labels the truth. */
function accuracy({ labelled_by, labelled, unsure, methods }: Labels) {
  const ours = methods["final decision"];
  const words = methods.keywords;
  if (ours?.precision.value == null || ours.recall.value == null) return "The labelled sample is too small to say.";
  const of100 = (r: Rate) => `about ${Math.round((r.value ?? 0) * 100)} of every 100`;
  const range = (r: Rate) => `${Math.round((r.low ?? 0) * 100)} to ${Math.round((r.high ?? 0) * 100)}`;
  return `${labelled_by} labelled ${labelled + unsure} complaints without seeing these answers, and couldn't settle ${count(unsure)}. It agreed with ${of100(ours.precision)} reports counted here (likely range ${range(ours.precision)}). The readers found ${of100(ours.recall)} it said yes to (${range(ours.recall)}).${
    words?.precision.value != null && words.recall.value != null
      ? ` A plain keyword search is right for ${of100(words.precision)} and finds ${of100(words.recall)}.`
      : ""
  }${labelled_by.includes(" AI ") ? " This is one AI checking another. No person has labelled these." : ""}`;
}

function missed(t: Trust) {
  const { filter_miss_rate: filter, first_reader_miss_rate: reader } = t;
  if (!filter.total) return "We have not measured this yet.";
  const some = (n: number, of: number) => (n ? `${count(n)} of ${of.toLocaleString("en-US")}` : `none of ${of.toLocaleString("en-US")}`);
  return `We read a random sample the first filter had skipped: ${some(filter.hits, filter.total)} should have been read.${
    reader.total ? ` We also gave a second model some reports the first had said no to: ${some(reader.hits, reader.total)} should have been a yes.` : ""
  }`;
}
