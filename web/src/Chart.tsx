import { type PointerEvent, useLayoutEffect, useRef, useState } from "react";
import { month } from "./text";

export type Event = { month: string; label: string };
export type Other = { name: string; line: number[] };

type Props = {
  months: string[];
  line: number[];
  usual: number[];
  name: string;
  since: string | null;
  events: Event[];
  other: Other | null;
  /** Last month shown, when looking back. */
  at: number;
};

export function Chart({ months, line, usual, name, since, events, other, at }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [over, setOver] = useState<number | null>(null);
  useLayoutEffect(() => {
    const el = box.current!;
    const watch = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  const { w, h } = size;
  const small = w < 640;
  const right = small ? 4 : 156;
  const top = small ? 34 : 24;
  const last = months.length - 1;
  const x = (i: number) => 2 + (i / Math.max(last, 1)) * (w - right - 8);
  // Records sit under the years, on as many lines as they need.
  const lanes: number[] = [];
  const seen = (small ? [] : events)
    .map((e) => ({ text: `${e.label}, ${month(e.month)}`, i: months.indexOf(e.month) }))
    .filter((e) => e.i >= 0 && e.i <= at)
    .sort((a, b) => b.i - a.i)
    .map((e) => {
      const wide = e.text.length * 7.6 + 20;
      const flip = x(e.i) + wide > w;
      const from = flip ? x(e.i) - wide : x(e.i);
      let lane = lanes.findIndex((edge) => from + wide < edge);
      if (lane === -1) lane = lanes.length;
      lanes[lane] = from;
      return { ...e, flip, lane };
    });
  const bottom = 36 + (lanes.length ? lanes.length * 26 + 6 : 0);
  const most = Math.max(...line, ...(other?.line ?? []), ...usual, 4) * 1.06;
  const y = (v: number) => h - bottom - (v / most) * (h - bottom - top);
  const steps = (values: number[]) =>
    values.slice(0, at + 1).reduce((d, v, i) => d + (i ? `H${x(i).toFixed(1)}V${y(v).toFixed(1)}` : `M${x(0)} ${y(v).toFixed(1)}`), "");
  const smooth = (values: number[]) =>
    values.slice(0, at + 1).map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join("");

  const ends = [
    { text: name, v: line[at]!, on: true },
    ...(other ? [{ text: other.name, v: other.line[at] ?? 0, on: false }] : []),
    { text: "Average car", v: usual[at]!, on: false },
  ]
    .map((e) => ({ ...e, y: y(e.v) }))
    .sort((a, b) => b.y - a.y);
  for (let i = 1; i < ends.length; i++) ends[i]!.y = Math.min(ends[i]!.y, ends[i - 1]!.y - 22);

  const from = since ? months.indexOf(since) : -1;
  // Above the line on its left, or below it on its right when the left is too short.
  const roomy = x(from) > 140;
  const beside = x(from) + (roomy ? -14 : 16);
  const track = (event: PointerEvent) => {
    const left = box.current!.getBoundingClientRect().left;
    const i = Math.round(((event.clientX - left - 2) / (w - right - 8)) * last);
    setOver(i >= 0 && i <= at ? i : null);
  };

  return (
    <div className="chart" ref={box} onPointerMove={track} onPointerLeave={() => setOver(null)}>
      {w ? (
        <svg role="img" aria-label={`${name}: ${line[at]} reports by ${month(months[at]!)}, where ${usual[at]} would be usual.`}>
          <path d={`M2 ${h - bottom}H${w - right - 6}`} stroke="var(--line)" />
          {months.map((m, i) =>
            m.endsWith("-01") && (!small || last < 60 || Number(m.slice(0, 4)) % 2 === 0) ? (
              <text key={m} x={x(i)} y={h - bottom + 26}>
                {m.slice(0, 4)}
              </text>
            ) : null,
          )}
          <path d={`${steps(line)}V${h - bottom}H${x(0)}Z`} fill="var(--rise)" opacity=".07" />
          <path d={smooth(usual)} fill="none" stroke="var(--soft)" strokeDasharray="3 4" strokeWidth="1.5" />
          {other ? <path d={steps(other.line)} fill="none" stroke="#8b979c" strokeWidth="1.75" /> : null}
          <path d={steps(line)} fill="none" stroke="var(--rise)" strokeWidth="2.5" strokeLinejoin="round" />
          {seen.map((e) => {
            const base = h - bottom + 52 + e.lane * 26;
            return (
              <g key={e.text}>
                <path d={`M${x(e.i)} ${y(line[e.i]!)}V${base + 2}`} stroke="#8b979c" strokeDasharray="1 3" />
                <text x={x(e.i) + (e.flip ? -8 : 8)} y={base} textAnchor={e.flip ? "end" : undefined}>
                  {e.text}
                </text>
              </g>
            );
          })}
          {from >= 0 && from <= at ? (
            <g>
              {small ? null : (
                <text x={beside} y={y(line[from]!) + (roomy ? -26 : 24)} textAnchor={roomy ? "end" : undefined}>
                  Stands out from
                  <tspan x={beside} dy="20">
                    {month(since!)}
                  </tspan>
                </text>
              )}
              <circle cx={x(from)} cy={y(line[from]!)} r="5.5" fill="var(--card)" stroke="var(--rise)" strokeWidth="2.5" />
            </g>
          ) : null}
          {ends.map((e) => (
            <text
              key={e.text}
              className={e.on ? "on" : undefined}
              x={small ? x(at) : x(at) + 14}
              y={small ? e.y - 10 : e.y + 5}
              textAnchor={small && x(at) > w / 2 ? "end" : undefined}
            >
              {e.text}
            </text>
          ))}
          {over === null ? null : (
            <g>
              <path d={`M${x(over)} ${top - 10}V${h - bottom}`} stroke="var(--ink)" opacity=".3" />
              <text x={Math.min(Math.max(x(over), 90), w - 90)} y={top - 12} textAnchor="middle" className="on">
                {month(months[over]!)}: {line[over]} against {usual[over]!.toFixed(1)}
              </text>
            </g>
          )}
        </svg>
      ) : null}
    </div>
  );
}
