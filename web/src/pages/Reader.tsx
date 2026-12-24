import { Link } from "wouter";
import { type Segment, useApi, url } from "../api";
import { count } from "../text";
import { Bar, Marked, Problem, Waiting, useTitle } from "../ui";

type Share = { hits: number; total: number; share: number | null };
type Rate = { value: number | null; low: number | null; high: number | null };
type Method = { precision: Rate; recall: Rate };
type Labels = { labelled_by: string; labelled: number; unsure: number; methods: Record<string, Method> };
type Trust = {
  read: Record<string, number>;
  outcomes: Record<string, number>;
  filter_miss_rate: Share;
  first_reader_miss_rate: Share;
  labels: Labels | null;
};
type Reading = {
  reports: number;
  quotes: number;
  rejected: number;
  example: { odino: string; sent: string; segments: Segment[] } | null;
};

export function Reader() {
  useTitle("How the AI reads");
  const reading = useApi<Reading>(url("/word-tests/reader"));
  const jeep = useApi<{ items: unknown[] }>(url("/signals", { mechanism: "key-contact-shutoff", limit: 1 }));
  const counted = Boolean(jeep.data?.items.length);
  const trust = useApi<Trust>(counted ? url("/trust", { mechanism: "key-contact-shutoff" }) : null);
  const r = reading.data;
  const t = trust.data;
  const n = (value: number) => value.toLocaleString("en-US");

  return (
    <div className="page">
      <Bar />
      <main id="main" className="body">
        <h1 className="mid enter" style={{ padding: "16px 0 12px", maxWidth: 820 }}>
          The AI reads and quotes. It never counts, and it isn't told which car it is.
        </h1>
        {reading.error ? (
          <Problem error={reading.error} retry={reading.retry} />
        ) : !r || !(jeep.data || jeep.error) || (counted && !t && !trust.error) ? (
          <Waiting>Fetching a report</Waiting>
        ) : (
          <>
            {r.example ? (
              <div className="proofs enter" style={{ marginTop: 24 }}>
                <section className="card">
                  <h2 className="fine soft" style={{ fontFamily: "var(--sans)", fontWeight: 400 }}>
                    What the AI was given
                  </h2>
                  <p className="owners" style={{ marginTop: 14 }}>{r.example.sent}</p>
                  <p className="soft fine">Make, model, year, dates and contact details are taken out first. An odd nickname can slip through.</p>
                </section>
                <section className="dark">
                  <h2 className="fine soft" style={{ fontFamily: "var(--sans)", fontWeight: 400 }}>
                    What it quoted, found again in the owner's own text
                  </h2>
                  <p className="owners soft reading" style={{ marginTop: 14 }}>
                    <Marked segments={r.example.segments} />
                  </p>
                  <p className="soft fine">NHTSA complaint {r.example.odino}</p>
                </section>
              </div>
            ) : null}
            <dl className="parts" style={{ maxWidth: 900 }}>
              <dt>One question</dt>
              <dd>
                <p>
                  Does the owner report this problem, as something that happened to their car? The AI answers yes, no or unclear,
                  and must copy the words that show it.
                </p>
              </dd>
              <dt>Every quote is checked</dt>
              <dd>
                <p>
                  The AI has read {n(r.reports)} reports behind the problems we watch. Ordinary code looks for each quote in the
                  owner's text, letter for letter. {n(r.quotes)} were found. {n(r.rejected)} were missing or matched more than one
                  place, and were thrown away.
                </p>
              </dd>
              <dt>It speaks second</dt>
              <dd>
                <p>
                  On a case, its view of a report appears only after you have given yours. It never changes a count, and where you
                  differ is listed for you to look at.
                </p>
              </dd>
              {t ? (
                <>
                  <dt>Two readers must agree</dt>
                  <dd>
                    <p>
                      Where the AI's answers are counted, as in the Jeep case, a second model reads every yes without seeing the
                      first answer. A third settles any disagreement. Of {n(t.read.screen ?? 0)} complaints read,{" "}
                      {n(t.outcomes.COUNTED ?? 0)} were counted.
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
                </>
              ) : null}
              <dt>Where AI isn't used</dt>
              <dd>
                <p>
                  Searches on this site match words and don't use AI. All counts, comparisons and dates come from code. The
                  decision is always a person's.
                </p>
              </dd>
            </dl>
            <p className="tools">
              {t ? (
                <Link href="/proof/replay" className="btn">
                  Replay the Jeep case
                </Link>
              ) : (
                <Link href="/proof" className="btn">
                  Back to the proof
                </Link>
              )}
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
