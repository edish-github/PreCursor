/**
 * The landscape. Every complaint is one dot: across is the vehicle, front to back is the month it
 * became public, and height is how many more of its owners report the problem than is usual.
 */

import type { GroundReply, Rise } from "./api";

export type Land = {
  months: number;
  counts: Uint16Array;
  /** Left edge of each vehicle. Its width is its share of all complaints. */
  edges: Float64Array;
  total: number;
  /** Position and month of every dot. */
  dots: Float32Array;
};

export type Relief = { all: Float32Array; flagged: Float32Array };

export type View = { wide: number; zoom: number; up: number; cx: number; night: number };

export const VIEWS = {
  flat: { wide: 8, zoom: 2.1, up: -0.76, cx: 0.5, night: 0 },
  risen: { wide: 5, zoom: 2, up: -0.2, cx: 0.5, night: 0 },
  replay: { wide: 5, zoom: 2, up: -0.32, cx: 0.5, night: 0 },
  night: { wide: 6.2, zoom: 1.9, up: -0.9, cx: 0.5, night: 1 },
  cover: { wide: 7, zoom: 3.6, up: -1, cx: 0.5, night: 0 },
  phoneFlat: { wide: 6, zoom: 1.5, up: -0.62, cx: 0.5, night: 0 },
  phone: { wide: 5, zoom: 1.5, up: -0.3, cx: 0.5, night: 0 },
} satisfies Record<string, View>;

const ACROSS = 1200;
const LOW = 0.13;

export async function unpack(reply: GroundReply): Promise<Land> {
  const packed = Uint8Array.from(atob(reply.counts), (c) => c.charCodeAt(0));
  const stream = new Blob([packed]).stream().pipeThrough(new DecompressionStream("deflate"));
  const counts = new Uint16Array(await new Response(stream).arrayBuffer());
  const { months } = reply;
  const places = reply.vehicles.length;
  const edges = new Float64Array(places + 1);
  for (let p = 0; p < places; p++) {
    let own = 0;
    for (let m = 0; m < months; m++) own += counts[p * months + m]!;
    edges[p + 1] = edges[p]! + own / reply.complaints;
  }
  // A fixed seed, so each dot keeps its place between visits.
  let seed = 7;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const dots = new Float32Array(reply.complaints * 2);
  let at = 0;
  for (let p = 0; p < places; p++) {
    const width = edges[p + 1]! - edges[p]!;
    for (let m = 0; m < months; m++) {
      for (let n = counts[p * months + m]!; n > 0; n--) {
        dots[at++] = edges[p]! + random() * width;
        dots[at++] = (m + random()) / months;
      }
    }
  }
  return { months, counts, edges, total: reply.complaints, dots };
}

export const middle = (land: Land, place: number) => (land.edges[place]! + land.edges[place + 1]!) / 2;

/**
 * Reports above the usual number, month by month, using only what was known by each month.
 * Hills that don't stand out are kept low, so height is never a false alarm. With `even`, every
 * hill keeps its true height, which a replay needs: nobody knows yet which will stand out.
 */
export function relief(land: Land, rise: Rise, flagged: ReadonlySet<number>, even = false): Relief {
  const { months, counts, edges } = land;
  const hits = new Map<number, Float64Array>();
  const matched = new Float64Array(months);
  for (const [place, m, n] of rise) {
    if (!hits.has(place)) hits.set(place, new Float64Array(months));
    hits.get(place)![m]! += n;
    matched[m]! += n;
  }
  const rate = new Float64Array(months);
  let seen = 0;
  let found = 0;
  for (let m = 0; m < months; m++) {
    for (let p = 0; p < edges.length - 1; p++) seen += counts[p * months + m]!;
    found += matched[m]!;
    rate[m] = found / Math.max(seen, 1);
  }
  const lines: { place: number; line: Float64Array }[] = [];
  let peak = 0;
  for (const [place, own] of hits) {
    const above = new Float64Array(months);
    let reports = 0;
    let complaints = 0;
    for (let m = 0; m < months; m++) {
      reports += own[m]!;
      complaints += counts[place * months + m]!;
      above[m] = Math.max(0, reports - complaints * rate[m]!);
    }
    // Smoothed over earlier months only, so a hill never starts before its reports.
    const line = above.map((_, m) => {
      let sum = 0;
      let weight = 0;
      for (let back = 0; back <= 6; back++) {
        const w = Math.exp((-back * back) / 9);
        sum += w * (above[m - back] ?? 0);
        weight += w;
      }
      return sum / weight;
    });
    if (even || flagged.has(place)) peak = Math.max(peak, ...line);
    lines.push({ place, line });
  }
  const scale = 1.25 * Math.max(peak, 10);
  const all = new Float32Array(ACROSS * months);
  const only = new Float32Array(ACROSS * months);
  for (const { place, line } of lines) {
    const centre = middle(land, place);
    const spread = 0.0135 + (edges[place + 1]! - edges[place]!) * 0.5;
    const from = Math.max(0, Math.floor((centre - 4 * spread) * ACROSS));
    const to = Math.min(ACROSS, (centre + 4 * spread) * ACROSS);
    for (let m = 0; m < months; m++) {
      const height = even || flagged.has(place) ? line[m]! / scale : LOW * Math.tanh(line[m]! / scale / LOW);
      if (height < 0.004) continue;
      for (let i = from; i < to; i++) {
        const h = height * Math.exp(-(((i / ACROSS - centre) / spread) ** 2));
        all[m * ACROSS + i]! += h;
        if (flagged.has(place)) only[m * ACROSS + i]! += h;
      }
    }
  }
  return { all, flagged: only };
}

export function heightAt(grid: Float32Array, months: number, x: number, z: number): number {
  const m = Math.min(months - 1, Math.max(0, z * months - 0.5));
  const a = Math.floor(m);
  const b = Math.min(months - 1, a + 1);
  const q = Math.min(ACROSS - 1.01, Math.max(0, x * ACROSS));
  const i = Math.floor(q);
  const u = q - i;
  const near = grid[a * ACROSS + i]! * (1 - u) + grid[a * ACROSS + i + 1]! * u;
  const far = grid[b * ACROSS + i]! * (1 - u) + grid[b * ACROSS + i + 1]! * u;
  return near * (1 - m + a) + far * (m - a);
}

/** Where a point of the landscape lands on a canvas of this size. */
/** The order of cars across the ground means nothing, so it can roll to centre any of them. */
const roll = (x: number) => x - Math.floor(x + 0.5);

export function project(v: View, x: number, z: number, h: number, width: number, height: number): [number, number] {
  const y = h * 0.74 - 1.02;
  const depth = 1.6 + z * 2.4;
  const yy = y * 0.92 + depth * 0.392;
  const zz = depth * 0.92 - y * 0.392;
  return [
    ((1 + (roll(x - v.cx) * v.wide * v.zoom) / (width / height) / zz) * width) / 2,
    ((1 - ((yy * v.zoom) / zz + v.up)) * height) / 2,
  ];
}

const VERTEX = `
attribute vec2 dot; attribute vec2 lift;
uniform float rise, asp, px, wide, up, zoom, cx, until;
varying float h, f;
void main() {
  float q = dot.y / until;
  h = lift.y; f = q;
  float z = 1.6 + q * 2.4, y = lift.x * rise * .74 - 1.02;
  float yy = y * .92 + z * .392, zz = z * .92 - y * .392;
  gl_Position = q > 1. ? vec4(9., 9., 9., 1.)
    : vec4((fract(dot.x - cx + .5) - .5) * wide * zoom / asp / zz, yy * zoom / zz + up, 0., 1.);
  gl_PointSize = px * (1. + min(1., lift.y * 1.4) * rise * .7) * 3.1 / zz;
}`;

const FRAGMENT = `
precision highp float;
varying float h, f;
uniform float rise, night, lifted;
void main() {
  if (length(gl_PointCoord - .5) > .5) discard;
  float t = smoothstep(.01, .42, h * rise);
  vec3 lo = mix(vec3(.47, .54, .575), vec3(.44, .50, .53), night);
  vec3 mi = mix(vec3(.16, .53, .60), vec3(.36, .66, .70), night);
  vec3 hi = mix(vec3(.02, .30, .36), vec3(.74, .94, .93), night);
  vec3 c = t < .5 ? mix(lo, mi, t * 2.) : mix(mi, hi, t * 2. - 1.);
  float a = mix(.42, .86, t) * smoothstep(0., .16, f) * mix(1., .62, f * (1. - t))
    * mix(1. - smoothstep(.45, 1., f), 1., lifted);
  gl_FragColor = vec4(c * a, a);
}`;

const LIGHT = ["150,170,245", "110,190,235", "70,205,200"] as const;

export type Scene = {
  view: View;
  /** How far the hills have risen, 0 to 1. */
  rise: number;
  /** 0 while the front of the ground fades into the page, 1 when it reaches the viewer. */
  lifted: number;
  /** The month at the front, as a share of the whole period. Later dots are not drawn. */
  until: number;
  peaks: number[];
};

/** Draws with WebGL off screen, then copies to the page's canvas so soft light can sit behind. */
export class Painter {
  private readonly surface = document.createElement("canvas");
  private readonly gl: WebGLRenderingContext;
  private readonly program: WebGLProgram;
  private readonly lift: WebGLBuffer;
  private readonly places = new Map<string, WebGLUniformLocation | null>();

  static open(land: Land): Painter | null {
    try {
      return new Painter(land);
    } catch {
      return null; // no WebGL here: the list of vehicles stands on its own
    }
  }

  private constructor(readonly land: Land) {
    const gl = this.surface.getContext("webgl", {
      alpha: true,
      premultipliedAlpha: true,
      preserveDrawingBuffer: true,
      antialias: false,
    });
    if (!gl) throw new Error("WebGL is not available");
    this.gl = gl;
    this.program = gl.createProgram();
    for (const [kind, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]] as const) {
      const shader = gl.createShader(kind)!;
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(this.program, shader);
    }
    gl.linkProgram(this.program);
    if (!gl.getProgramParameter(this.program, gl.LINK_STATUS)) {
      throw new Error(gl.getProgramInfoLog(this.program) ?? "The shader did not link");
    }
    gl.useProgram(this.program);
    this.attribute("dot", land.dots);
    this.lift = this.attribute("lift", new Float32Array(land.dots.length));
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  }

  private attribute(name: string, values: Float32Array): WebGLBuffer {
    const { gl } = this;
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, values, gl.STATIC_DRAW);
    const at = gl.getAttribLocation(this.program, name);
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, 2, gl.FLOAT, false, 0, 0);
    return buffer;
  }

  shape(hills: Relief) {
    const { dots, months } = this.land;
    const lift = new Float32Array(dots.length);
    for (let i = 0; i < dots.length; i += 2) {
      lift[i] = heightAt(hills.all, months, dots[i]!, dots[i + 1]!);
      lift[i + 1] = heightAt(hills.flagged, months, dots[i]!, dots[i + 1]!);
    }
    this.gl.bindBuffer(this.gl.ARRAY_BUFFER, this.lift);
    this.gl.bufferData(this.gl.ARRAY_BUFFER, lift, this.gl.STATIC_DRAW);
  }

  private set(name: string, value: number) {
    if (!this.places.has(name)) this.places.set(name, this.gl.getUniformLocation(this.program, name));
    this.gl.uniform1f(this.places.get(name)!, value);
  }

  paint(canvas: HTMLCanvasElement, scene: Scene, hills: Relief | null) {
    const { gl, land, surface } = this;
    const { view, rise, until } = scene;
    const density = Math.min(2, devicePixelRatio || 1);
    const w = Math.floor(canvas.clientWidth * density);
    const h = Math.floor(canvas.clientHeight * density);
    if (!w || !h) return;
    if (surface.width !== w || surface.height !== h) {
      surface.width = w;
      surface.height = h;
    }
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    this.set("asp", w / h);
    // Early in a replay there are few dots, so each is drawn larger.
    const size = Math.max(0.8, Math.min(1.25, canvas.clientWidth / 1100)) * Math.min(2, until ** -0.4);
    this.set("px", density * size);
    this.set("rise", rise);
    this.set("lifted", scene.lifted);
    this.set("until", until);
    this.set("wide", view.wide);
    this.set("zoom", view.zoom);
    this.set("up", view.up);
    this.set("cx", view.cx);
    this.set("night", view.night);
    gl.drawArrays(gl.POINTS, 0, land.total);

    const flat = canvas.getContext("2d")!;
    flat.clearRect(0, 0, w, h);
    if (hills && rise > 0) {
      for (const place of scene.peaks) {
        const x = middle(land, place);
        LIGHT.forEach((colour, i) => {
          const z = [0.55, 0.8, 0.98][i]!;
          const tall = heightAt(hills.flagged, land.months, x, z * until);
          const [cx, cy] = project(view, x, z, tall * rise * 0.55, w, h);
          const radius = (0.02 + 0.24 * Math.min(1, tall)) * view.zoom * h * rise;
          if (radius < 2) return;
          const glow = flat.createRadialGradient(cx, cy, 0, cx, cy, radius);
          const dim = view.night ? 0.5 : 1;
          for (const [stop, a] of [[0, 0.17], [0.3, 0.105], [0.65, 0.03], [1, 0]] as const) {
            glow.addColorStop(stop, `rgba(${colour},${a * dim})`);
          }
          flat.fillStyle = glow;
          flat.fillRect(cx - radius, cy - radius, 2 * radius, 2 * radius);
        });
      }
    }
    flat.drawImage(surface, 0, 0);
  }
}
