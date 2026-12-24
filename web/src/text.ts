import type { Segment } from "./api";

const MONTHS = [
  "January", "February", "March", "April", "May", "June", "July",
  "August", "September", "October", "November", "December",
]; // prettier-ignore
const ONES = [
  "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
  "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
]; // prettier-ignore
const TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];

/** "2023-09" or "2023-09-14" as "September 2023". */
export const month = (value: string) => {
  const [year, number] = value.split("-");
  return `${MONTHS[Number(number) - 1]} ${year}`;
};

export const day = (value: string) => `${Number(value.slice(8, 10))} ${month(value)}`;

export const today = () => {
  const now = new Date();
  return `${now.getDate()} ${MONTHS[now.getMonth()]} ${now.getFullYear()}`;
};

/** Small whole numbers as words, the rest as digits. */
export const count = (n: number) => {
  if (n < 20) return ONES[n]!;
  if (n < 100) return TENS[Math.floor(n / 10)]! + (n % 10 ? `-${ONES[n % 10]}` : "");
  return n.toLocaleString("en-US");
};

export const Count = (n: number) => capital(count(n));
export const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
export const plural = (n: number, one: string, many = `${one}s`) => (n === 1 ? one : many);

/** "about three", for an average that is rarely a whole number. */
export const about = (n: number) => (n < 0.75 ? "less than one" : `about ${count(Math.round(n))}`);

const WORDS = new Set(["KIA", "RAM", "FIT", "RIO", "ION", "BOX", "NEW", "VAN", "MAX", "ACE", "FE"]);
const part = (w: string) => {
  if (/^\d+[A-Z]{2,}$/.test(w)) return w.replace(/[A-Z]+/, (s) => s[0] + s.slice(1).toLowerCase());
  const short = w.length < 4 && !WORDS.has(w);
  return short || /\d/.test(w) ? w : w.charAt(0) + w.slice(1).toLowerCase();
};

/** Official names are in capitals. "KIA", "SORENTO" becomes "Kia Sorento". */
export const car = (make: string, family = "") =>
  (family.startsWith(`${make} `) ? family : `${make} ${family}`).trim().split(" ").map((w) => w.split("-").map(part).join("-")).join(" "); // prettier-ignore

export const years = (first: number, last: number) =>
  first === last ? String(first) : `${first} to ${last}`;

const join = (words: string[], last: string) =>
  words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} ${last} ${words.at(-1)}`;

/** The first word of each group, except short groups, which are written out. */
export const looking = (groups: string[][]) =>
  join(groups.map((g) => (g.length === 2 ? `${g[0]} or ${g[1]}` : (g[0] ?? ""))), "and"); // prettier-ignore

export type Sentence = { segments: Segment[]; main: boolean };

/**
 * An owner's text by sentence. The sentences holding the most different matched words are the ones
 * to read first. Nothing is cut or reworded.
 */
export function sentences(segments: Segment[], groups: string[][]): Sentence[] {
  const found: Segment[][] = [[]];
  for (const segment of segments) {
    if (segment.marks.length) {
      found.at(-1)!.push(segment);
      continue;
    }
    for (const piece of segment.text.split(/(?<=[.!?]["”')]?\s)|(?<=\n)/)) {
      found.at(-1)!.push({ text: piece, marks: [] });
      if (/[.!?]["”')]?\s$|\n$/.test(piece)) found.push([]);
    }
  }
  const kept = found.filter((s) => s.some((p) => p.text.trim()));
  const scores = kept.map((s) => {
    const words = s.filter((p) => p.marks.length).map((p) => p.text.toLowerCase());
    return new Set(words.map((w) => groupOf(w, groups))).size;
  });
  const best = Math.max(...scores, 1);
  return kept.map((s, i) => ({ segments: s, main: scores[i] === best }));
}

/** Words are matched by their stem, so "headlights" and "darkness" belong to a group too. */
const groupOf = (word: string, groups: string[][]) => {
  const at = groups.findIndex((g) => g.some((w) => word.startsWith(w.slice(0, Math.max(3, w.length - 2)))));
  return at === -1 ? word : at;
};

export const plain = (segments: Segment[]) => segments.map((s) => s.text).join("");

/** The main sentence, shortened around its first matched word, for a list. */
export function snippet(all: Sentence[], length = 88): string {
  const main = all.find((s) => s.main);
  if (!main) return "";
  const text = plain(main.segments).replace(/\s+/g, " ").trim();
  if (text.length <= length) return text;
  const first = main.segments.findIndex((s) => s.marks.length);
  const before = plain(main.segments.slice(0, first)).replace(/\s+/g, " ").trimStart().length;
  let start = Math.max(0, Math.min(before - 24, text.length - length));
  if (start > 0) start = text.indexOf(" ", start) + 1;
  const cut = text.slice(start, start + length);
  const end = start + length < text.length ? `${cut.slice(0, cut.lastIndexOf(" "))} …` : cut;
  return start > 0 ? `… ${end}` : end;
}
