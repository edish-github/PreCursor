import { useSyncExternalStore } from "react";
import { url } from "./api";
import { EXAMPLES } from "./example";

export const STEPS = ["read", "compare", "doubt", "decide"] as const;
export type Step = (typeof STEPS)[number];
export const QUESTIONS = ["same", "popular", "repeat", "known"] as const;
export type Question = (typeof QUESTIONS)[number];
export type Choice = "raise" | "watch" | "aside";

/** A record the person kept, from NHTSA's files or from anywhere else. */
export type Kept = { from: string; day: string; what: string; url: string; quote: string };

/** Everything a person did with a vehicle. The counts themselves always come from the server. */
export type CaseFile = {
  text: string;
  groups: string[][];
  make: string;
  family: string;
  first: number;
  last: number;
  marks: Record<string, "same" | "other">;
  notes: Partial<Record<Question, string>>;
  checked: Partial<Record<Question, boolean>>;
  kept: Kept[];
  /** The person's own sentence, or null while the suggested one stands. */
  finding: string | null;
  decision: { choice: Choice; why: string; on: string } | null;
  example?: boolean;
};

export type Case = CaseFile & {
  id: string;
  step: Step;
  changed: number;
  others: { make: string; family: string }[];
  /** Reports over time and in total when last opened, for the list of cases. */
  line: number[];
  seen: number;
};

const KEY = "precursor.cases.1";
let cases: Case[] = load();
let stored = true;
const listeners = new Set<() => void>();

function load(): Case[] {
  try {
    const found: unknown = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(found) ? (found as Case[]) : [];
  } catch {
    return [];
  }
}

/** Another tab may have saved since, so every edit starts from what is stored. */
function save(edit: (now: Case[]) => Case[]) {
  cases = edit(stored ? load() : cases);
  try {
    localStorage.setItem(KEY, JSON.stringify(cases));
    stored = true;
  } catch {
    // Storage can be full, or refused in a private window. The case works until the tab closes.
    stored = false;
  }
  listeners.forEach((tell) => tell());
}

addEventListener("storage", (event) => {
  if (event.key !== KEY) return;
  cases = load();
  listeners.forEach((tell) => tell());
});

const subscribe = (tell: () => void) => {
  listeners.add(tell);
  return () => listeners.delete(tell);
};

export const useCases = () => useSyncExternalStore(subscribe, () => cases);
export const useStored = () => useSyncExternalStore(subscribe, () => stored);
export const useCase = (id: string) => useCases().find((c) => c.id === id);

const same = (a: CaseFile, b: Pick<CaseFile, "make" | "family" | "groups">) =>
  a.make === b.make && a.family === b.family && JSON.stringify(a.groups) === JSON.stringify(b.groups);

type Start = Pick<CaseFile, "text" | "groups" | "make" | "family" | "first" | "last">;

/** The case for these words and this vehicle, continued if there already is one. */
export function openCase(start: Start, more: Partial<CaseFile> = {}): Case {
  const known = cases.find((c) => same(c, start) && !c.example === !more.example);
  return known ?? newCase(start, more);
}

export const openExample = (file: CaseFile) => openCase(file, file);

export function newCase(start: Start, more: Partial<CaseFile> = {}): Case {
  const made: Case = {
    marks: {},
    notes: {},
    checked: {},
    kept: [],
    finding: null,
    decision: null,
    others: [],
    line: [],
    seen: 0,
    ...start,
    ...more,
    id: crypto.randomUUID().slice(0, 8),
    step: "read",
    changed: Date.now(),
  };
  save((now) => [made, ...now]);
  return made;
}

export function change(id: string, edit: Partial<Case> | ((c: Case) => Partial<Case>)) {
  save((now) =>
    now.map((c) =>
      c.id === id ? { ...c, ...(typeof edit === "function" ? edit(c) : edit), changed: Date.now() } : c,
    ),
  );
}

/** Remembers what the list of cases shows, without counting as a change by the person. */
export function remember(id: string, facts: Pick<Case, "line" | "seen">) {
  const known = cases.find((c) => c.id === id);
  if (!known || (known.seen === facts.seen && known.line.length === facts.line.length)) return;
  save((now) => now.map((c) => (c.id === id ? { ...c, ...facts } : c)));
}

export const remove = (id: string) => save((now) => now.filter((c) => c.id !== id));
export const restore = (gone: Case) => save((now) => [...now, gone]);

export const aside = (c: CaseFile) =>
  Object.keys(c.marks).filter((odino) => c.marks[odino] === "other").sort(); // prettier-ignore

export const where = (c: CaseFile) => ({
  group: c.groups.map((g) => g.join(",")),
  make: c.make,
  family: c.family,
  first_year: c.first,
  last_year: c.last,
});

export const recountUrl = (c: CaseFile) => url("/word-tests/case", { ...where(c), without: aside(c).join(",") || null });
export const opinionsUrl = (c: CaseFile) => url("/word-tests/opinions", where(c));
export const searchUrl = (groups: string[][]) =>
  url("/word-tests", { group: groups.map((g) => g.join(",")) });
export const reportsUrl = (c: CaseFile) => (offset: number) =>
  url("/word-tests/complaints", { ...where(c), limit: 100, offset });

/* A shared link carries the case itself, compressed, after the #. It is never sent to a server. */

const encode64 = (bytes: Uint8Array) =>
  btoa(Array.from(bytes, (b) => String.fromCharCode(b)).join(""))
    .replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", ""); // prettier-ignore

const decode64 = (text: string) =>
  Uint8Array.from(atob(text.replaceAll("-", "+").replaceAll("_", "/")), (c) => c.charCodeAt(0));

const pass = async (bytes: Uint8Array<ArrayBuffer>, through: GenericTransformStream) =>
  new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(through)).arrayBuffer());

export async function toLink(c: CaseFile): Promise<string> {
  const { text, groups, make, family, first, last, marks, notes, checked, kept, finding, decision } = c;
  const file: CaseFile = {
    text, groups, make, family, first, last, marks, notes, checked, kept, finding, decision,
  }; // prettier-ignore
  const bytes = new TextEncoder().encode(JSON.stringify(file));
  const packed = await pass(bytes, new CompressionStream("deflate-raw"));
  return `${location.origin}/file#${encode64(packed)}`;
}

export async function fromLink(hash: string): Promise<CaseFile | null> {
  try {
    const bytes = await pass(decode64(hash.replace(/^#/, "")), new DecompressionStream("deflate-raw"));
    const file = check(JSON.parse(new TextDecoder().decode(bytes)));
    // A link can't claim to be ours. It is an example only if it says exactly what ours says.
    const ours = EXAMPLES.some((e) => JSON.stringify(check(e.file)) === JSON.stringify(file));
    return file && { ...file, example: ours };
  } catch {
    return null;
  }
}

/** A link can be written by anyone, so only the expected shape gets through. */
function check(raw: unknown): CaseFile | null {
  if (typeof raw !== "object" || raw === null) return null;
  const r = raw as Record<string, unknown>;
  const text = (v: unknown, max = 4000) => (typeof v === "string" ? v.slice(0, max) : "");
  const year = (v: unknown) => (Number.isInteger(v) ? (v as number) : 0);
  const object = (v: unknown) => (typeof v === "object" && v !== null ? (v as Record<string, unknown>) : {});
  const groups = Array.isArray(r.groups)
    ? r.groups.filter(Array.isArray).map((g) => g.map((w: unknown) => text(w, 40)).filter(Boolean))
    : [];
  // As many as the server can leave out of a count.
  if (Object.keys(object(r.marks)).length > 1000) return null;
  if (!groups.length || !text(r.make) || !text(r.family) || !year(r.first) || !year(r.last)) return null;
  const marks: CaseFile["marks"] = {};
  for (const [odino, mark] of Object.entries(object(r.marks))) {
    if (/^\d{5,9}$/.test(odino) && (mark === "same" || mark === "other")) marks[odino] = mark;
  }
  const notes = object(r.notes);
  const checked = object(r.checked);
  const decision = object(r.decision);
  const choice = (["raise", "watch", "aside"] as const).find((c) => c === decision.choice);
  return {
    text: text(r.text, 300),
    groups,
    make: text(r.make, 60),
    family: text(r.family, 60),
    first: year(r.first),
    last: year(r.last),
    marks,
    notes: Object.fromEntries(QUESTIONS.map((q) => [q, text(notes[q])])),
    checked: Object.fromEntries(QUESTIONS.map((q) => [q, checked[q] === true])),
    kept: (Array.isArray(r.kept) ? r.kept : []).slice(0, 40).map((k) => {
      const item = object(k);
      const link = text(item.url, 500);
      return {
        from: text(item.from, 200),
        day: /^\d{4}-\d{2}(-\d{2})?$/.test(text(item.day)) ? text(item.day) : "",
        what: text(item.what, 1000),
        url: link.startsWith("https://") ? link : "",
        quote: text(item.quote, 1000),
      };
    }),
    finding: text(r.finding, 500) || null,
    decision: choice ? { choice, why: text(decision.why), on: text(decision.on, 40) } : null,
  };
}
