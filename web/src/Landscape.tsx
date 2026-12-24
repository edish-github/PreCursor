import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { type GroundReply, type Rise, get, url } from "./api";
import {
  type Land, type Relief, type Scene, type View,
  Painter, VIEWS, heightAt, middle, project, relief, unpack,
} from "./ground"; // prettier-ignore

export type Hill = { id: string; name: string; place: number };

const painters = new Map<string, Promise<Painter | null>>();
const painterFor = (window: string) => {
  let made = painters.get(window);
  if (!made) {
    made = get<GroundReply>(url("/word-tests/ground", { window })).then(unpack).then(Painter.open);
    painters.set(window, made);
    made.catch(() => painters.delete(window));
  }
  return made;
};

/** Tall screens show less of the ground, centred on the car that matters. */
export const tall = () => innerWidth < Math.max(700, innerHeight);
const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const ease = (t: number) => 1 - (1 - t) ** 3;
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
const between = (a: Scene, b: Scene, t: number): Scene => ({
  view: Object.fromEntries(
    Object.entries(b.view).map(([k, v]) => [k, mix(a.view[k as keyof View], v, t)]),
  ) as View,
  rise: mix(a.rise, b.rise, t),
  lifted: mix(a.lifted, b.lifted, t),
  until: b.until,
  peaks: b.peaks,
});

type Props = {
  window?: string;
  view: keyof typeof VIEWS;
  /** What to raise. Without it the ground lies flat. */
  rise?: Rise;
  hills?: Hill[];
  picked?: string;
  onPick?: (id: string) => void;
  /** Month at the front, for looking back in time. */
  until?: number;
  /** Rise once when first shown, instead of appearing already risen. */
  animate?: boolean;
  onReady?: (ok: boolean) => void;
};

const NONE: Hill[] = [];

export function Landscape({ window: period = "now", view, rise, hills = NONE, picked, onPick, until, animate = true, onReady }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [painter, setPainter] = useState<Painter | null>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [settled, setSettled] = useState(false);
  const shown = useRef<{ scene: Scene; hills: Relief | null }>(null);

  useEffect(() => {
    let live = true;
    painterFor(period).then(
      (made) => {
        if (!live) return;
        setPainter(made);
        onReady?.(made !== null);
      },
      () => live && onReady?.(false),
    );
    return () => {
      live = false;
    };
  }, [period, onReady]);

  useLayoutEffect(() => {
    const box = canvas.current!;
    const watch = new ResizeObserver(() => setSize({ w: box.clientWidth, h: box.clientHeight }));
    watch.observe(box);
    return () => watch.disconnect();
  }, []);

  const replay = until !== undefined;
  const land: Land | undefined = painter?.land;
  const key = hills.map((h) => h.place).join();
  const shape = useMemo(
    () => (land && rise ? relief(land, rise, new Set(key ? key.split(",").map(Number) : []), replay) : null),
    [land, rise, key, replay],
  );
  const front = land && replay ? (until + 1) / land.months : 1;

  const target = useMemo<Scene>(() => {
    const chosen = { ...VIEWS[view] };
    const top = hills.find((h) => h.id === picked) ?? hills[0];
    // The wide view shows every car. The others are about one, wherever it stands.
    if (view !== "risen" && land && top) chosen.cx = middle(land, top.place);
    return {
      view: chosen,
      rise: rise ? 1 : 0,
      lifted: view === "flat" || view === "phoneFlat" ? 0 : 1,
      until: front,
      peaks: hills.map((h) => h.place),
    };
  }, [view, hills, picked, land, rise, front]);

  const last = useRef<Relief | null>(null);
  useEffect(() => {
    if (!painter || !size.w || !canvas.current) return;
    const box = canvas.current;
    let frame = 0;
    const paint = (scene: Scene, hillsNow: Relief | null) => {
      painter.paint(box, scene, hillsNow);
      shown.current = { scene, hills: hillsNow };
    };
    const finish = () => {
      paint(target, last.current);
      setSettled(true);
    };
    const move = (from: Scene, to: Scene, time: number, then: () => void) => {
      const start = performance.now();
      const step = (now: number) => {
        const t = Math.min(1, (now - start) / time);
        paint(between(from, to, ease(t)), last.current);
        if (t < 1) frame = requestAnimationFrame(step);
        else then();
      };
      frame = requestAnimationFrame(step);
    };
    const swap = () => {
      if (last.current !== shape) {
        last.current = shape;
        if (shape) painter.shape(shape);
      }
    };
    const before = shown.current?.scene;
    const changed = last.current !== shape;
    if (still() || replay || (!before && !animate)) {
      // Another landscape on the page may have shaped the dots since.
      last.current = shape;
      if (shape) painter.shape(shape);
      finish();
    } else if (changed && before && before.rise > 0) {
      setSettled(false);
      const down = { ...before, rise: 0 };
      move(before, down, 420, () => {
        swap();
        move(down, target, target.rise ? 1600 : 420, finish);
      });
    } else if (changed || (before && before.rise !== target.rise)) {
      setSettled(false);
      swap();
      const from = before ?? { ...target, rise: 0, view: { ...target.view, up: target.view.up - 0.25 } };
      move(from, target, 1600, finish);
    } else {
      finish();
    }
    return () => cancelAnimationFrame(frame);
  }, [painter, shape, target, size, animate, replay]);

  const labels = useMemo(() => {
    if (!land || !shape || !size.w) return [];
    return place(land, shape, target.view, hills, size, front, picked);
  }, [land, shape, target.view, hills, size, front, picked]);

  return (
    <div className="ground">
      <canvas ref={canvas} aria-hidden="true" />
      {onPick || labels.length ? (
        <div className={settled ? "hills" : "hills waiting"}>
          {labels.map(({ hill, x, y }, i) =>
            onPick ? (
              <button
                key={hill.id}
                type="button"
                className="hill"
                aria-pressed={hill.id === picked}
                style={{ left: x, top: y }}
                onClick={() => onPick(hill.id)}
              >
                {hill.name}
              </button>
            ) : (
              <span key={hill.id} className={i ? "hill" : "hill first"} style={{ left: x, top: y }}>
                {hill.name}
              </span>
            ),
          )}
        </div>
      ) : null}
    </div>
  );
}

/** Names above their hills, nudged up where two would overlap. */
function place(land: Land, shape: Relief, view: View, hills: Hill[], size: { w: number; h: number }, front: number, picked?: string) {
  const most = size.w < 700 ? 3 : 9;
  const taken: { x: number; y: number; half: number }[] = [];
  const named = hills.filter((h) => h.name);
  // The car someone asked about keeps its name, however many stand out more.
  const asked = named.findIndex((h) => h.id === picked);
  if (asked >= most) named.unshift(...named.splice(asked, 1));
  return named.slice(0, most).flatMap((hill) => {
    const x = middle(land, hill.place);
    const top = heightAt(shape.all, land.months, x, front - 0.01);
    const [cx, cy] = project(view, x, 0.99, top, size.w, size.h);
    const half = hill.name.length * 4.4 + 10;
    if (cx < half || cx > size.w - half) return [];
    let y = cy - 10;
    const over = () => taken.find((t) => Math.abs(t.x - cx) < t.half + half && Math.abs(t.y - y) < 26);
    for (let turn = 0; turn < 2; turn++) y = (over()?.y ?? y + 26) - 26;
    // Crowded out: the list still has it.
    if (over()) return [];
    taken.push({ x: cx, y, half });
    return [{ hill, x: cx, y }];
  });
}
