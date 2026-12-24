import { useEffect, useState } from "react";

export type Segment = { text: string; marks: number[] };
export type Rise = [place: number, month: number, reports: number][];

export type Vehicle = {
  make: string;
  family: string;
  first_year: number;
  last_year: number;
  state: "FLAGGED" | "WATCH" | "BELOW";
  corrected_month: string | null;
  alone_month: string | null;
  reports: number;
  expected: number;
  complaints: number;
  log10_e: number;
  components: { label: string; complaints: number }[];
};

export type Search = {
  status: "FOUND" | "NO_EVIDENCE";
  groups: string[][];
  searched: number;
  matched: number;
  tested?: number;
  flagged: number;
  vehicles: (Vehicle & { place: number })[];
  rise: Rise;
};

export type GroundReply = {
  first_month: string;
  months: number;
  complaints: number;
  vehicles: [make: string, family: string][];
  counts: string;
};

export type Span = { first_year: number; last_year: number; reports: number; complaints: number };

export type Recount = {
  removed: number;
  months: string[];
  choices: Span[];
  tested: number;
  settings: { null_odds_ratio: number; alpha: number; fdr_q: number; min_incidents: number };
} & ({ status: "TOO_FEW_COMPLAINTS" } | ({ status: "TESTED"; line: number[]; usual: number[] } & Vehicle));

export type Tested = Extract<Recount, { status: "TESTED" }>;

/** What an AI made of a report: its verdict, and the owner's words it rests on. */
export type Opinions = { items: Record<string, [verdict: "yes" | "no" | "unclear", quote: string]> };

export type Report = {
  odino: string;
  model_year: number;
  month: string;
  components: string[];
  segments: Segment[];
};

export type OfficialRecord = {
  source: "RECALL" | "NOTICE" | string;
  number: string;
  campaign: string;
  day: string;
  last_day: string;
  copies: number;
  kind: string | null;
  title: string;
  affected: number | null;
  url: string | null;
  relevant: boolean;
  matched_groups: number[];
  segments: Segment[];
};

export type Pattern = { id: string; title: string; groups: string[][]; seen_before: boolean };
export type Watchlist = {
  visible_to: string;
  searched: number;
  patterns: Pattern[];
  placebo: { words: string[]; tested: number; flagged: { word: string; make: string; family: string }[] };
  items: (Vehicle & { pattern: string })[];
  total: number;
};

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

type Params = Record<string, string | number | (string | number)[] | null | undefined>;

export function url(path: string, params: Params = {}): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    for (const item of Array.isArray(value) ? value : [value]) {
      if (item !== null && item !== undefined) query.append(key, String(item));
    }
  }
  const text = query.toString();
  return `/api/v1${path}${text ? `?${text}` : ""}`;
}

// Results only change with a new deployment, so one answer per address is enough for a visit.
const answers = new Map<string, Promise<unknown>>();

export function get<T>(address: string): Promise<T> {
  let answer = answers.get(address);
  if (!answer) {
    answer = ask(address);
    answers.set(address, answer);
    answer.catch(() => answers.delete(address));
  }
  return answer as Promise<T>;
}

async function ask(address: string): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch(address, { headers: { Accept: "application/json" } });
  } catch {
    throw new ApiError(0, "We couldn't reach the server. Check your connection and try again.");
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const message = (body as { error?: { message?: string } } | null)?.error?.message;
    throw new ApiError(response.status, message ?? "Something went wrong on our side.");
  }
  return body;
}

export type Answer<T> = { data?: T; error?: ApiError; retry: () => void };

/** The answer for an address. While a new address loads, the previous answer is not shown. */
export function useApi<T>(address: string | null): Answer<T> {
  const [state, setState] = useState<{ address: string; data?: T; error?: ApiError }>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!address) return;
    let live = true;
    get<T>(address).then(
      (data) => live && setState({ address, data }),
      (error: unknown) =>
        live &&
        setState({ address, error: error instanceof ApiError ? error : new ApiError(0, String(error)) }),
    );
    return () => {
      live = false;
    };
  }, [address, attempt]);
  const retry = () => {
    setState(undefined);
    setAttempt((n) => n + 1);
  };
  return state?.address === address ? { ...state, retry } : { retry };
}

export async function allReports(address: (offset: number) => string): Promise<Report[]> {
  type Page = { total: number; items: Report[] };
  const first = await get<Page>(address(0));
  const rest: Promise<Page>[] = [];
  for (let at = first.items.length; at < first.total; at += 100) rest.push(get<Page>(address(at)));
  return [first, ...(await Promise.all(rest))].flatMap((page) => page.items);
}
