/** Runs a validated query on the parcels, in the browser. Same meaning as src/sgmp/engine.py. */
import { box, circle, clipShape, shapeArea, toLonLat, type Ring, type Shape } from "./geo.ts";
import type { Rules } from "./reader.ts";
import type { Names, Query } from "./query.ts";

export type Index = {
  areas: { name: string; region: string; parcels: number; box: [number, number, number, number] }[]; subzones: string[]; codes: string[];
  gprs: string[]; vintage: string; stationFile: string; subzoneArea: Record<string, string>; stations: [string, number, number][];
};
type Columns = { id: number[]; code: number[]; gpr: number[]; subzone: number[]; half_cm2: number[]; cm: number[]; walk: number[]; line: number[] };
export type Row = { parcel: number; m2: number; shape?: Shape };            // shape only where the circle cut it
export type Group = { name: string; parcels: number; m2: number };
export type Answer = { query: Query; rows: Row[]; groups?: Group[]; parcels: number; m2: number; circle?: Ring; notes: string[];
  total?: number; best?: { gpr: string; tied: number }; everyGroup?: Group[] };   // before a limit: how many parcels, the first plot ratio, all places
export type Load = <T>(path: string) => Promise<T>;

export class Plan {
  readonly index: Index;
  readonly names: Names;
  readonly station: Map<string, [number, number]>;
  readonly start: number[] = [];                        // first row of each planning area in the table
  private readonly load: Load;
  private t?: Columns;
  private readonly gprValue: number[];
  private readonly shapes = new Map<number, Promise<Shape[]>>();

  constructor(index: Index, rules: Rules, load: Load) {
    this.index = index;
    this.load = load;
    this.station = new Map(index.stations.map(([s, x, y]) => [s, [x, y]]));
    let n = 0;
    for (const a of index.areas) { this.start.push(n); n += a.parcels; }
    this.start.push(n);
    this.gprValue = index.gprs.map((g) => (/^\d+(\.\d+)?$/.test(g) ? Number(g) : NaN));
    this.names = {
      areas: new Set(index.areas.map((a) => a.name).filter(Boolean)), subzones: new Set(index.subzones.filter(Boolean)), stations: new Set(this.station.keys()),
      codes: new Set(index.codes), radius: rules.DEFAULT_RADIUS, radii: rules.RADIUS, reach: rules.ACCESS_RANGE,
    };
  }

  static async open(load: Load): Promise<{ plan: Plan; rules: Rules }> {
    const [index, rules] = await Promise.all([load<Index>("index.json"), load<Rules>("rules.json")]);
    return { plan: new Plan(index, rules, load), rules };
  }

  async table(): Promise<Columns> { return (this.t ??= await this.load<Columns>("table.json")); }

  areaOf(row: number): number {
    let a = 0, b = this.index.areas.length;
    while (b - a > 1) { const m = (a + b) >> 1; if (this.start[m] <= row) a = m; else b = m; }
    return a;
  }

  /** The parcels of a planning area as shapes, in the order of the table. */
  shapesOf(area: number): Promise<Shape[]> {
    let p = this.shapes.get(area);
    if (!p) {
      p = this.load<{ origin: [number, number]; parcels: number[][][][] }>(`shapes/${area}.json`).then(({ origin, parcels }) =>
        parcels.map((s) => s.map((polygon) => polygon.map((steps) => {
          const r = new Float64Array(steps.length);
          let [x, y] = origin;
          for (let i = 0; i < steps.length; i += 2) { x += steps[i]; y += steps[i + 1]; r[i] = x / 100; r[i + 1] = y / 100; }
          return r;
        }))));
      p.catch(() => this.shapes.delete(area));          // so that a failed download can be tried again
      this.shapes.set(area, p);
    }
    return p;
  }

  async run(q: Query): Promise<Answer> {
    if (q.op === "refuse") return { query: q, rows: [], parcels: 0, m2: 0, notes: [] };
    const t = await this.table(), { areas, subzones, codes } = this.index;
    const codeSet = q.land_use && new Set(q.land_use.map((c) => codes.indexOf(c)));
    const sz = q.subzone === undefined ? -1 : subzones.indexOf(q.subzone);
    const gpr = q.gpr && { ">": (v: number, w: number) => v > w, ">=": (v: number, w: number) => v >= w, "<": (v: number, w: number) => v < w, "<=": (v: number, w: number) => v <= w, "=": (v: number, w: number) => Math.abs(v - w) < 1e-9 }[q.gpr.cmp];
    const fits = (i: number) => (!codeSet || codeSet.has(t.code[i])) && (sz < 0 || t.subzone[i] === sz)
      && (!gpr || gpr(this.gprValue[t.gpr[i]], q.gpr!.value)) && (!q.access || (q.access.by === "walk" ? t.walk[i] <= q.access.distance_m * 10 : t.cm[i] <= q.access.distance_m * 100) === (q.access.cmp === "within"));
    let rows: Row[] = [], ring: Ring | undefined;
    const notes: string[] = [];
    const only = q.planning_area === undefined ? undefined : areas.findIndex((a) => a.name === q.planning_area);
    if (q.near) {
      const [x, y] = this.station.get(q.near.station)!, r = q.near.radius_m;
      ring = circle(x, y, r);
      const touched = areas.map((a, n) => n).filter((n) => { const b = areas[n].box; return b[0] <= x + r && b[2] >= x - r && b[1] <= y + r && b[3] >= y - r; });
      let covered = 0;
      for (const n of touched) {
        const shapes = await this.shapesOf(n);
        shapes.forEach((s, k) => {
          const b = box(s);
          if (b[0] > x + r || b[2] < x - r || b[1] > y + r || b[3] < y - r) return;
          const part = clipShape(s, ring!), m2 = shapeArea(part);
          if (m2 <= 0) return;
          covered += m2;
          const i = this.start[n] + k;
          if ((only === undefined || only === n) && fits(i)) rows.push({ parcel: i, m2, shape: part });
        });
      }
      const outside = 1 - covered / shapeArea([[ring]]);
      if (outside > 0.005) notes.push(`${Math.round(outside * 100)}% of the circle has no parcels: sea, or land outside the plan.`);
    } else {
      const [from, to] = only === undefined ? [0, this.start[areas.length]] : [this.start[only], this.start[only + 1]];
      for (let i = from; i < to; i++) if (fits(i)) rows.push({ parcel: i, m2: t.half_cm2[i] / 20000 });
    }
    let total: number | undefined, best: Answer["best"], everyGroup: Group[] | undefined;
    const id = (r: Row) => t.id[r.parcel], byArea = (a: Row, b: Row) => b.m2 - a.m2 || id(a) - id(b);
    if (q.op === "list") {
      const g = (r: Row) => { const v = this.gprValue[t.gpr[r.parcel]]; return Number.isNaN(v) ? -1 : v; };
      rows.sort(q.sort === "area_desc" ? byArea : q.sort === "gpr_desc" ? (a, b) => g(b) - g(a) || id(a) - id(b) : (a, b) => id(a) - id(b));
      total = rows.length;
      if (rows.length && q.sort === "gpr_desc" && g(rows[0]) >= 0) best = { gpr: this.index.gprs[t.gpr[rows[0].parcel]], tied: rows.filter((r) => g(r) === g(rows[0])).length };
      if (q.limit !== undefined) rows = rows.slice(0, q.limit);
    }
    let groups: Group[] | undefined;
    if (q.op === "breakdown" || q.op === "rank") {
      const key = q.op === "breakdown" ? (i: number) => codes[t.code[i]] : q.by === "subzone" ? (i: number) => subzones[t.subzone[i]] : (i: number) => areas[this.areaOf(i)].name;
      const m = new Map<string, Group>();
      for (const r of rows) {
        const name = key(r.parcel);
        if (!name) continue;
        const g = m.get(name) ?? { name, parcels: 0, m2: 0 };
        g.parcels++; g.m2 += r.m2; m.set(name, g);
      }
      const name = (a: Group, b: Group) => (a.name < b.name ? -1 : 1);
      groups = [...m.values()].sort(q.op === "rank" && q.measure === "count" ? (a, b) => b.parcels - a.parcels || b.m2 - a.m2 || name(a, b) : (a, b) => b.m2 - a.m2 || name(a, b));
      if (q.op === "rank") {
        everyGroup = groups;
        if (q.limit !== undefined) groups = groups.slice(0, q.limit);
        const kept = new Set(groups.map((g) => g.name));
        rows = rows.filter((r) => kept.has(key(r.parcel)));
      }
    }
    return { query: q, rows, groups, parcels: rows.length, m2: rows.reduce((s, r) => s + r.m2, 0), circle: ring, notes, total, best, everyGroup };
  }

  /** What the table of a list and the pop-up of a parcel show. */
  async parcel(i: number) {
    const t = await this.table();
    return { id: t.id[i], code: this.index.codes[t.code[i]], gpr: this.index.gprs[t.gpr[i]], area: this.index.areas[this.areaOf(i)].name, subzone: this.index.subzones[t.subzone[i]], m2: t.half_cm2[i] / 20000, line: t.line[i], walk: t.walk[i] >= 999990 ? undefined : t.walk[i] / 10 };
  }
}

const whole = (v: number) => Math.round(v).toLocaleString("en-SG");
const ha = (m2: number) => (m2 / 1e4).toLocaleString("en-SG", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** The answer in one line, in the words of the Python tool. */
export function summary(a: Answer): string {
  const q = a.query;
  if (q.op === "refuse") return `Refused: ${q.reason}`;
  if (q.op === "count") return `${a.parcels} parcels`;
  if (q.op === "total_area") return `${whole(a.m2)} m2 (${ha(a.m2)} ha) across ${a.parcels} parcels`;
  if (q.op === "breakdown") return `${a.groups!.length} land-use codes, ${ha(a.m2)} ha in total`;
  if (q.op === "rank") return a.groups!.length ? `${a.groups![0].name} comes first with ${a.groups![0].parcels} parcels, ${ha(a.groups![0].m2)} ha; ${a.groups!.length} ${q.by === "planning_area" ? "planning areas" : "subzones"} listed` : "no parcels found";
  return `${a.parcels} parcels listed`;
}

export { toLonLat };
