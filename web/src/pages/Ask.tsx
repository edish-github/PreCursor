import { type FormEvent, useMemo, useState } from "react";
import { useLocation, useSearchParams } from "wouter";
import { type Search, type Watchlist, useApi, url } from "../api";
import { openCase, openExample, searchUrl } from "../cases";
import { EXAMPLES } from "../example";
import { type Hill, Landscape, tall } from "../Landscape";
import { Count, about, car, count, looking, month, plural, years } from "../text";
import { Arrow, Bar, Problem, Sheet, WORD, useTitle } from "../ui";

type Named = { make: string; family: string | null };
type Words = { groups: string[][]; left_out: string[]; named: Named | null };
type Found = Search["vehicles"][number];

const idOf = (v: { make: string; family: string }) => `${v.make}|${v.family}`;

export function Ask() {
  const [params, setParams] = useSearchParams();
  const text = params.get("q")?.trim() ?? "";
  const chosen = useMemo(() => params.getAll("g").map((g) => g.split(",").filter(Boolean)), [params]);
  const suggested = useApi<Words>(
    text && !chosen.length ? url("/word-tests/words", { text }) : null,
  );
  const groups = chosen.length ? chosen : suggested.data?.groups;
  const search = useApi<Search>(groups?.length ? searchUrl(groups) : null);
  const [, go] = useLocation();
  const [picked, setPicked] = useState<string>();
  const [sheet, setSheet] = useState<"words" | "list" | null>(null);
  useTitle(text);

  const ask = (q: string, g: string[][] = []) => {
    setPicked(undefined);
    setParams([["q", q], ...g.map((words) => ["g", words.join(",")])]);
  };
  const found = search.data;
  const rising = useMemo(() => found?.vehicles.filter((v) => v.state === "FLAGGED") ?? [], [found]);
  const hills = useMemo<Hill[]>(
    () => rising.map((v) => ({ id: idOf(v), name: car(v.make, v.family), place: v.place })),
    [rising],
  );
  const named = suggested.data?.named ?? null;
  const own = named && found?.vehicles.find((v) => v.make === named.make && (!named.family || v.family === named.family));
  const lead = rising.find((v) => idOf(v) === picked) ?? own ?? rising[0] ?? found?.vehicles[0];
  const read = (v: Found) => {
    const start = { text, groups: groups!, make: v.make, family: v.family, first: v.first_year, last: v.last_year };
    go(`/case/${openCase(start).id}/read`);
  };

  const error = suggested.error ?? search.error;
  const retry = suggested.error ? suggested.retry : search.retry;
  const risen = !!found;
  const view = risen ? (tall() ? "phone" : "risen") : tall() ? "phoneFlat" : "flat";

  return (
    <div className="page sky">
      <main id="main" className="ask">
        <Landscape
          view={view}
          rise={found?.rise}
          hills={hills}
          picked={lead && idOf(lead)}
          onPick={setPicked}
        />
        <Bar />
        {!text ? (
          <Question ask={ask} />
        ) : (
          <>
            <div className="asked enter">
              <Again key={text} text={text} ask={ask} />
              {groups?.length ? (
                <span className="soft">
                  Looking for {looking(groups)}.{" "}
                  <button type="button" className="link" onClick={() => setSheet("words")}>
                    Change words
                  </button>
                </span>
              ) : null}
            </div>
            <div className="found" aria-live="polite">
              {error ? (
                <Problem error={error} retry={retry} />
              ) : groups && !groups.length ? (
                <Say title="We need a word that says what went wrong.">
                  Try the way you would tell a friend, such as “brakes go soft on the highway”.
                </Say>
              ) : !found ? (
                <p className="soft waiting-line">Searching every complaint</p>
              ) : found.status === "NO_EVIDENCE" ? (
                <>
                  <Say title="No one has written that.">Try fewer words, or the way an owner might say it.</Say>
                  <div className="acts">
                    <button type="button" className="btn" onClick={() => setSheet("words")}>
                      Change the words
                    </button>
                  </div>
                </>
              ) : (
                <Result found={found} rising={rising} lead={lead} named={named} picked={!!picked || (!!own && own.state === "FLAGGED")} read={read} list={() => setSheet("list")} />
              )}
            </div>
          </>
        )}
      </main>
      {sheet === "words" && groups ? (
        <ChangeWords
          groups={groups}
          leftOut={suggested.data?.left_out ?? []}
          onClose={() => setSheet(null)}
          onUse={(next) => {
            setSheet(null);
            ask(text, next);
          }}
        />
      ) : null}
      {sheet === "list" && found ? (
        <Sheet title={rising.length ? "Cars that stand out" : "Most reported"} onClose={() => setSheet(null)}>
          <ul className="rows">
            {(rising.length ? rising : found.vehicles).map((v) => (
              <li key={idOf(v)}>
                <button type="button" className="pick" onClick={() => read(v)}>
                  <span className="strong">
                    {car(v.make, v.family)} {years(v.first_year, v.last_year)}
                  </span>
                  <Arrow />
                  <span className="soft fine">
                    {Count(v.reports)} {plural(v.reports, "report")}, where {about(v.expected)} would be usual.
                    {v.corrected_month ? ` Stands out from ${month(v.corrected_month)}.` : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </Sheet>
      ) : null}
    </div>
  );
}

const Say = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <div className="enter">
    <h1 className="mid">{title}</h1>
    <p className="soft">{children}</p>
  </div>
);

function Result({ found, rising, lead, named, picked, read, list }: {
  found: Search; rising: Found[]; lead?: Found; named: Named | null; picked: boolean; read: (v: Found) => void; list: () => void;
}) {
  const name = lead ? car(lead.make, lead.family) : "";
  const n = found.flagged;
  const closest = found.vehicles[0]!;
  const missing = named && !rising.some((v) => v.make === named.make && (!named.family || v.family === named.family));
  return (
    <>
      {picked && lead ? (
        <Say title={`${name}, ${years(lead.first_year, lead.last_year)}.`}>
          {Count(lead.reports)} {plural(lead.reports, "owner reports", "owners report")} this. For an average car it
          would be {about(lead.expected)}.
        </Say>
      ) : rising.length ? (
        <Say title={`${Count(n)} ${plural(n, "car stands", "cars stand")} out.`}>
          {missing
            ? `${named.family ? "The" : "No"} ${car(named.make, named.family ?? "")} ${named.family ? "isn't one of them" : "is one of them"}. These cars' owners report it more often than other owners do.`
            : `${n === 1 ? "Its" : "Their"} owners report this more often than other owners do.`}{" "}
          We matched words, so read the reports before you believe it.
        </Say>
      ) : lead ? (
        <Say title="Nothing stands out.">
          {found.matched.toLocaleString("en-US")} complaints use these words, but no car has clearly more than its share. The{" "}
          {car(closest.make, closest.family)} comes closest, with {count(closest.reports)}.
          {lead === closest ? "" : ` The ${name} has ${count(lead.reports)}.`}
        </Say>
      ) : (
        <Say title="Too early to say.">
          {found.matched === 1 ? "One complaint uses" : `${Count(found.matched)} complaints use`} these words. No car
          we can compare has three of them, and we wait for three.
        </Say>
      )}
      {lead ? (
        <div className="acts">
          <button type="button" className={`btn ${rising.length ? "" : "white"}`} onClick={() => read(lead)}>
            Read the {name} reports
          </button>
          <button type="button" className="btn white" onClick={list}>
            List
          </button>
        </div>
      ) : null}
    </>
  );
}

function Question({ ask }: { ask: (q: string, g?: string[][]) => void }) {
  const [draft, setDraft] = useState("");
  const [, go] = useLocation();
  const watch = useApi<Watchlist>(url("/watchlist", { limit: 1 })).data;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (draft.trim().length > 1) ask(draft.trim());
  };
  return (
    <>
      <div className="question enter">
        <h1 className="big">What are drivers reporting?</h1>
        <p className="lede soft">
          Describe a problem. We compare every car, and show you whose owners report it far more than others do.
        </p>
        <form className="search" role="search" onSubmit={submit}>
          <input
            aria-label="Describe a problem in your own words"
            placeholder="headlights go out at night"
            value={draft}
            maxLength={300}
            autoComplete="off"
            enterKeyHint="search"
            onChange={(event) => setDraft(event.target.value)}
          />
          <button className="btn round" aria-label="Search">
            <Arrow />
          </button>
        </form>
        {watch ? (
          <div className="watched enter">
            <p className="soft fine">
              Or open a problem we already watch, or{" "}
              <button type="button" className="link" onClick={() => go(`/case/${openExample(EXAMPLES[0]!.file).id}/read`)}>
                go through a finished case
              </button>
            </p>
            <div className="pills">
              {watch.patterns.map((p) => (
                <button key={p.id} type="button" className="pill" onClick={() => ask(p.title, p.groups)}>
                  {p.title}
                </button>
              ))}
            </div>
          </div>
        ) : null}
      </div>
      {watch ? (
        <p className="dots soft fine">
          {watch.searched.toLocaleString("en-US")} complaints to NHTSA since 2023. Each dot is one.
        </p>
      ) : null}
    </>
  );
}

function Again({ text, ask }: { text: string; ask: (q: string) => void }) {
  const [draft, setDraft] = useState(text);
  return (
    <form
      role="search"
      onSubmit={(event) => {
        event.preventDefault();
        if (draft.trim().length > 1 && draft.trim() !== text) ask(draft.trim());
      }}
    >
      <input
        aria-label="Describe a problem in your own words"
        value={draft}
        maxLength={300}
        autoComplete="off"
        onChange={(event) => setDraft(event.target.value)}
      />
      <button className="btn round pale" aria-label="Search">
        <Arrow />
      </button>
    </form>
  );
}

function ChangeWords({ groups, leftOut, onClose, onUse }: {
  groups: string[][]; leftOut: string[]; onClose: () => void; onUse: (groups: string[][]) => void;
}) {
  const [draft, setDraft] = useState(groups);
  const edit = (i: number, words: string[]) => setDraft(draft.map((g, j) => (j === i ? words : g)));
  const usable = draft.filter((g) => g.length);
  const add = (i: number, event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const box = event.currentTarget.elements.namedItem("word") as HTMLInputElement;
    const word = box.value.trim().toLowerCase();
    if (WORD.test(word) && !draft[i]!.includes(word) && draft[i]!.length < 10) edit(i, [...draft[i]!, word]);
    box.value = "";
  };
  return (
    <Sheet title="The words we look for" onClose={onClose}>
      <p className="soft">A complaint counts when it has at least one word from every row.</p>
      <ul className="rows">
        {draft.map((words, i) => (
          <li key={i} className="wordrow">
            {words.map((word) => (
              <button
                key={word}
                type="button"
                className="chip"
                aria-label={`Remove ${word}`}
                onClick={() => edit(i, words.filter((w) => w !== word))}
              >
                {word} <span aria-hidden="true">×</span>
              </button>
            ))}
            <form onSubmit={(event) => add(i, event)}>
              <input name="word" aria-label={`Add a word to row ${i + 1}`} placeholder="Add a word" maxLength={40} />
            </form>
          </li>
        ))}
      </ul>
      {leftOut.length ? <p className="soft fine">Left out, to keep the search simple: {leftOut.join(", ")}.</p> : null}
      <div className="split">
        <button
          type="button"
          className="link"
          disabled={draft.length >= 4}
          onClick={() => setDraft([...draft, []])}
        >
          {draft.length < 4 ? "Add a row" : ""}
        </button>
        <button type="button" className="btn" disabled={!usable.length} onClick={() => onUse(usable)}>
          Search again
        </button>
      </div>
    </Sheet>
  );
}
