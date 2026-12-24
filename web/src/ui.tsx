import { type ReactNode, useEffect, useRef } from "react";
import { Link, useLocation } from "wouter";
import type { ApiError, Segment } from "./api";
import { type Sentence, plain } from "./text";

export const Arrow = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <path d="M2.5 8h11M9 3.5 13.5 8 9 12.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const Dots = () => (
  <svg width="24" height="20" viewBox="0 0 24 20" fill="currentColor" aria-hidden="true">
    <circle cx="2" cy="17" r="1.8" />
    <circle cx="7" cy="16" r="1.8" />
    <circle cx="12" cy="10" r="1.8" />
    <circle cx="17" cy="3" r="1.8" />
    <circle cx="22" cy="12" r="1.8" />
  </svg>
);

export const Mark = ({ short = false }) => (
  <Link href="/" className="mark" aria-label="Precursor, back to the start">
    <Dots />
    {short ? null : "Precursor"}
  </Link>
);

const PLACES = [
  ["/", "Ask"],
  ["/cases", "Cases"],
  ["/proof", "Proof"],
] as const;

export function Bar({ children }: { children?: ReactNode }) {
  const [at] = useLocation();
  return (
    <header className="bar">
      <div>
        <Mark />
      </div>
      <nav className="tabs" aria-label="Main">
        {PLACES.map(([to, name]) => (
          <Link key={to} href={to} aria-current={(to === "/" ? at === to : at.startsWith(to)) ? "page" : undefined}>
            {name}
          </Link>
        ))}
      </nav>
      <div className="end">{children}</div>
    </header>
  );
}

/** Names the page for the tab and moves the reader to its heading. */
export function useTitle(title: string) {
  useEffect(() => {
    document.title = title ? `${title} · Precursor` : "Precursor";
  }, [title]);
}

export const Waiting = ({ children }: { children: ReactNode }) => (
  <p className="notice waiting-line" role="status">
    {children}
  </p>
);

export const Problem = ({ error, retry }: { error: ApiError; retry: () => void }) => (
  <div className="notice" role="alert">
    <h2 className="sub">That didn't load.</h2>
    <p className="soft">{error.message}</p>
    <button type="button" className="btn" onClick={retry}>
      Try again
    </button>
  </div>
);

export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = box.current!;
    const opener = document.activeElement;
    if (!dialog.open) dialog.showModal();
    return () => {
      if (opener instanceof HTMLElement) opener.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={box}
      aria-label={title}
      onClose={onClose}
      onClick={(event) => event.target === box.current && box.current.close()}
    >
      <div className="sheet">
        <header>
          <h2 className="sub">{title}</h2>
          <button type="button" className="link fine" onClick={() => box.current?.close()}>
            Close
          </button>
        </header>
        {children}
      </div>
    </dialog>
  );
}

/** An owner's words in full, with the sentences that matter in black. */
export function Quote({ all }: { all: Sentence[] }) {
  const length = all.reduce((n, s) => n + plain(s.segments).length, 0);
  const size = length > 1100 ? " longest" : length > 520 ? " long" : "";
  return (
    <blockquote className={`quote${size}`}>
      {all.map((sentence, i) => (
        <span key={i} className={sentence.main ? "main" : undefined}>
          <Marked segments={sentence.segments} />
        </span>
      ))}
    </blockquote>
  );
}

export const Marked = ({ segments }: { segments: Segment[] }) =>
  segments.map((s, i) => (s.marks.length ? <mark key={i}>{s.text}</mark> : <span key={i}>{s.text}</span>));

export function Spark({ line }: { line: number[] }) {
  if (line.length < 2) return <span />;
  const top = Math.max(...line, 1);
  const points = line.map((y, i) => `${((i / (line.length - 1)) * 180).toFixed(1)},${(38 - (y / top) * 34).toFixed(1)}`).join(" ");
  return (
    <svg width="180" height="42" viewBox="0 0 180 42" aria-hidden="true">
      <polygon points={`0,40 ${points} 180,40`} fill="var(--rise)" opacity=".12" />
      <polyline points={points} fill="none" stroke="var(--rise)" strokeWidth="1.5" />
    </svg>
  );
}

/** A word the search accepts, in any alphabet. */
export const WORD = /^[\p{L}\p{N}_]{2,40}$/u;
