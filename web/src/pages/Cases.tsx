import { useState } from "react";
import { Link, useLocation } from "wouter";
import { type Recount, useApi } from "../api";
import { type Case, openExample, recountUrl, remove, restore, useCases } from "../cases";
import { EXAMPLES } from "../example";
import { capital, car, count, years } from "../text";
import { Bar, Spark, useTitle } from "../ui";

export function CasesPage() {
  const cases = useCases();
  const [gone, setGone] = useState<Case | null>(null);
  useTitle("Cases");
  const sorted = cases.toSorted((a, b) => b.changed - a.changed);
  const unopened = EXAMPLES.filter(({ file }) => !cases.some((c) => c.example && c.make === file.make && c.family === file.family));

  return (
    <div className="page">
      <Bar />
      <main id="main" className="body">
        <h1 className="mid enter" style={{ padding: "16px 0 26px" }}>
          {cases.length ? "Your cases" : "No cases yet."}
        </h1>
        {cases.length ? (
          <ul className="card rows cases enter" style={{ padding: "4px clamp(20px, 3vw, 40px)" }}>
            {sorted.map((c) => (
              <Row
                key={c.id}
                c={c}
                onRemove={() => {
                  setGone(c);
                  remove(c.id);
                }}
              />
            ))}
          </ul>
        ) : (
          <div className="card enter" style={{ padding: "clamp(24px, 4vw, 48px)" }}>
            <p style={{ maxWidth: 560 }}>
              A case starts when you open a car's reports. It keeps what you read, what you set aside and what you
              decided, in this browser only.
            </p>
            <p style={{ display: "flex", flexWrap: "wrap", gap: 10, marginTop: 28 }}>
              <Link href="/" className="btn">
                Ask a question
              </Link>
            </p>
          </div>
        )}
        <p className="tools soft" aria-live="polite">
          {gone ? (
            <span>
              {car(gone.make, gone.family)} removed.{" "}
              <button
                type="button"
                className="link"
                onClick={() => {
                  restore(gone);
                  setGone(null);
                }}
              >
                Undo
              </button>
            </span>
          ) : cases.length ? (
            "Kept in this browser only. Clearing its data removes them."
          ) : null}
        </p>
        {unopened.length ? (
          <section style={{ marginTop: 32 }}>
            <h2 className="sub">{unopened.length > 1 ? "Two finished examples" : "A finished example"}</h2>
            <ul className="proofs" style={{ marginTop: 16 }}>
              {unopened.map((example, i) => (
                <Example key={example.file.family} {...example} dark={i === 0} />
              ))}
            </ul>
          </section>
        ) : null}
      </main>
    </div>
  );
}

function Example({ file, about, quote, dark }: (typeof EXAMPLES)[number] & { dark: boolean }) {
  const [, go] = useLocation();
  const now = useApi<Recount>(recountUrl(file)).data;
  return (
    <li className={`example ${dark ? "dark" : "card"}`}>
      <button type="button" onClick={() => go(`/case/${openExample(file).id}/read`)}>
        <span className="owners">“{quote}”</span>
        <span className="foot">
          <span>
            <span className="strong">
              {car(file.make, file.family)} {years(file.first, file.last)}
            </span>
            <span className="soft fine">{about}</span>
          </span>
          <Spark line={now?.status === "TESTED" ? now.line : []} />
        </span>
      </button>
    </li>
  );
}

function Row({ c, onRemove }: { c: Case; onRemove: () => void }) {
  const watching = c.decision?.on && c.decision.choice === "watch";
  const now = useApi<Recount>(watching ? recountUrl(c) : null).data;
  const more = now?.status === "TESTED" && c.seen ? now.reports + now.removed - c.seen : 0;
  const state = c.decision?.on
    ? { raise: "Raised", watch: more > 0 ? `${capital(count(more))} new since you looked` : "Watching", aside: "Set aside" }[c.decision.choice]
    : { read: "Reading", compare: "Comparing", doubt: "Questioning", decide: "Deciding" }[c.step];
  return (
    <li className="case">
      <div>
        <Link href={`/case/${c.id}/${c.decision?.on ? "file" : c.step}`}>
          <h2 className="sub">
            {car(c.make, c.family)} {years(c.first, c.last)}
          </h2>
        </Link>
        <p className="soft">
          {capital(c.text)}
          {c.example ? ". Worked example" : ""}
        </p>
      </div>
      <Spark line={c.line} />
      <p className="state">{state}</p>
      <button type="button" className="btn round pale" style={{ width: 44, minHeight: 44 }} aria-label={`Remove ${car(c.make, c.family)}`} onClick={onRemove}>
        <span aria-hidden="true">×</span>
      </button>
    </li>
  );
}

