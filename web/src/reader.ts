/** From a question to a query. The word lists and patterns come from the Python parser (rules.json); this file has
 *  only the order of the steps, which is that of src/sgmp/parser_rules.py. test/parity.test.ts asks both the same. */
import { QueryError, validate, type Cmp, type Names, type Query } from "./query.ts";

export type Rules = {
  UNSAFE: string[]; OUT_OF_SCOPE: string[]; HOMES: string; GPR_CMPS: [string, Cmp][]; NUM: string; NOT_A_GPR: string; CMP_WORDS: string;
  UNREADABLE: [string, string][]; RAIL: string; DISTANCE: string; ACCESS: ["within" | "beyond", string][]; NEAR_ANY: string; PLACE_KIND: string;
  RANK: string[]; ISLAND: string; NUMBER_WORDS: Record<string, string>; ZONING_WORDS: string[]; PHRASES: [string, string[]][]; PLAIN: string[];
  DEFAULT_RADIUS: number; RADIUS: [number, number]; ACCESS_RANGE: [number, number]; LAND_USE_CODES: string[];
};

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const has = (p: string, s: string) => new RegExp(p).test(s);
const cut = (p: string, s: string, by = " ") => s.replace(new RegExp(p, "g"), by);
const known = new Map<string, string>();

/** One spelling for "People's Park", "Peoples Park", "One-North" and "Lakeside (Business)". */
export function norm(s: string): string {
  let n = known.get(s);
  if (n === undefined) {
    n = s.toLowerCase().replace(/['\u2019`]/g, "").replace(/[-()/]/g, " ").trim().split(/\s+/).join(" ");
    if (known.size < 5000) known.set(s, n);
  }
  return n;
}

const refuse = (reason: string): Query => ({ op: "refuse", reason });
const metres = (m: RegExpMatchArray, at = 1) => Number(m[at]) * (m[at + 1].startsWith("k") ? 1000 : 1);

export class Reader {
  private readonly r: Rules;
  private readonly names: Names;
  constructor(rules: Rules, names: Names) { this.r = rules; this.names = names; }

  private digits(s: string) {
    return s.replace(new RegExp(`\\b(${Object.keys(this.r.NUMBER_WORDS).join("|")})\\b`, "g"), (w) => this.r.NUMBER_WORDS[w]);
  }

  /** The longest of the names that stands in the text, if need be followed by `after`. */
  private find(s: string, names: Iterable<string>, after = ""): string | undefined {
    let best: string | undefined;
    for (const c of names) {
      const n = norm(c);
      if ((best === undefined || c.length > best.length) && s.includes(n) && has(`\\b${esc(n)}\\b${after}`, s)) best = c;
    }
    return best;
  }

  /** All place names in the text, longest first, and the text without them. */
  private places(s: string, names: Iterable<string>): [Set<string>, string] {
    const found = new Set<string>();
    for (const c of [...new Set([...names].map(norm))].sort((a, b) => b.length - a.length)) {
      if (!s.includes(c)) continue;
      const rest = cut(`\\b${esc(c)}\\b`, s);
      if (rest !== s) { found.add(c); s = rest; }
    }
    return [found, s];
  }

  private station(s: string): string | undefined {
    const { RAIL, DISTANCE } = this.r;
    const best = this.find(s, this.names.stations, `\\s+${RAIL}`);
    if (best) return best;
    for (const c of [...this.names.stations].sort((a, b) => b.length - a.length)) {
      const n = norm(c);
      if (!s.includes(n)) continue;
      const name = `${esc(n)}\\b`;
      if (has(`\\b${RAIL}\\s+(?:at\\s+|in\\s+|of\\s+)?${name}`, s) || has(`${DISTANCE}\\s+(?:of|from|around|radius of|radius around)\\s+(?:the\\s+)?${name}`, s)) return c;
    }
    return undefined;
  }

  private everyName() { return new Set([...this.names.areas, ...this.names.subzones, ...this.names.stations]); }

  /** Words of the question that did not go into the query and that may have been a condition. */
  unread(question: string): string[] {
    let n = norm(question);
    for (const p of [...this.r.ACCESS.map((x) => x[1]), this.r.NEAR_ANY]) n = cut(p, n);
    const all = this.everyName();
    for (const w of ["PARK", "PORT"]) if (!this.names.areas.has(w) && !this.names.stations.has(w)) all.delete(w);
    let rest = this.places(n, all)[1].replaceAll("&", "and");
    for (const [phrase] of this.r.PHRASES) rest = cut(`\\b${esc(phrase)}\\w*`, rest);
    const plain = new Set(this.r.PLAIN);
    return [...new Set(rest.match(/[a-z]{3,}/g) ?? [])].filter((w) => !plain.has(w) && !(w in this.r.NUMBER_WORDS));
  }

  read(question: string): Query {
    const r = this.r, { areas, stations } = this.names;
    let t = question.toLowerCase().replaceAll("-", " ").trim().split(/\s+/).join(" ");
    const raw = question.toLowerCase();
    for (const p of r.UNSAFE) if (has(p, p === ";" || p === "--" ? raw : t)) return refuse("read-only assistant: this looks like a request to change data or run code");
    let access: Query["access"];
    const take = (m: RegExpMatchArray, a: NonNullable<Query["access"]>) => {
      const n = norm(question);
      access = a;
      t = question = `${n.slice(0, m.index!)} ${n.slice(m.index! + m[0].length)}`;
    };
    for (const [cmp, p] of r.ACCESS) {
      const m = norm(question).match(new RegExp(p));
      if (m) { take(m, { cmp, distance_m: metres(m) }); break; }
    }
    if (!access) {
      const m = norm(question).match(new RegExp(r.NEAR_ANY));
      if (m) take(m, { cmp: "within", distance_m: r.DEFAULT_RADIUS });
    }
    const n = norm(question);
    const subzones = new Set([...this.names.subzones].filter((s) => !r.ZONING_WORDS.includes(norm(s)) || n.includes(`${norm(s)} subzone`)));
    let sz = this.find(n, subzones, "\\s+subzone");
    const body = sz ? n.replaceAll(`${norm(sz)} subzone`, " ") : n;
    const everything = new Set([...areas, ...subzones, ...stations]);
    let [places, rest] = this.places(body, everything);
    const named = rest;
    rest = rest.replaceAll("&", "and");
    if (r.OUT_OF_SCOPE.some((p) => has(p, rest))) return refuse("out of scope: only Master Plan 2025 zoning, GPR and parcel area are available");
    if (has(r.HOMES, rest)) return refuse("the number and place of homes are not in the Master Plan data: ask for residential land or parcels");
    for (const [p, why] of r.UNREADABLE) if (has(p, t)) return refuse(why);
    t = n;
    const q: Query = { op: "list" };
    if (access) q.access = access;
    const island = has(r.ISLAND, rest);
    const label = [...places].sort((a, b) => b.length - a.length).map(esc).join("|");
    const kinds = label ? cut(`\\b(?:${label})\\s+(?:planning area|subzone|town|area|district)\\b`, this.digits(body)) : this.digits(body);
    const kind = this.places(kinds, everything)[1].match(new RegExp(`\\b${r.PLACE_KIND}\\b`));
    const rank = kind && r.RANK.some((p) => has(p, kinds)) ? kind[0] : undefined;
    const st = this.station(body);
    if (st) {
      const m = t.match(new RegExp(r.DISTANCE));
      q.near = { station: st, radius_m: m ? metres(m) : r.DEFAULT_RADIUS };
    } else if (has(`\\b${r.RAIL}\\b`, body)) return refuse("no MRT or LRT station of that name is in the data");
    else if (has("\\b(within|radius|around|walk\\w*)\\b", rest) && has(r.DISTANCE, rest)) return refuse("a distance is measured from an MRT or LRT station: please name one");
    sz ??= this.find(t, [...subzones].filter((s) => s.endsWith(" SUBZONE")));
    const pa = this.find(t, areas);
    const bare = st ? undefined : this.find(t, subzones);
    if (!sz && pa && bare && bare.length > pa.length && norm(bare).includes(norm(pa))) sz = bare;
    if (pa && !sz && !(st && norm(st).includes(norm(pa)))) q.planning_area = pa;
    if (sz) q.subzone = sz;
    else if (bare && !q.planning_area) q.subzone = bare;
    const placed = () => q.near || q.planning_area || q.subzone;
    if ((rank || island) && !placed()) q.island = true;
    if (!placed() && !q.island) return refuse("please name a planning area, subzone or MRT station");
    const used = new Set([pa, st, q.subzone].filter((x) => x !== undefined).map(norm));
    if ([...places].some((p) => !used.has(p))) return refuse("one place per question: a planning area, a subzone ('Cecil subzone') or an MRT station");
    rest = cut(r.ISLAND, rank ? cut(`\\b${r.PLACE_KIND}\\b`, rest, " area ") : rest);
    const codes = new Set<string>();
    for (const [phrase, list] of r.PHRASES) if (has(`\\b${esc(phrase)}`, rest)) {
      list.forEach((c) => codes.add(c));
      rest = cut(`\\b${esc(phrase)}\\w*`, rest);
    }
    if (codes.size) q.land_use = [...codes].sort();
    const nums = this.digits(cut("\\b(business|b) ?[12]\\b", named, "business"));
    let g = cut("\\btop \\d+\\b", nums);
    g = cut(`\\bmin(?:imum)?\\s+(gpr|plot ratio)\\s+(?:of\\s+)?${r.NUM}`, g, "$1 >= $2");
    g = cut(`${r.NUM}\\s+(?:and|or)\\s+(?:above|over|more|higher|greater)\\b(?!\\s*(?:than\\s*)?\\d)`, g, ">= $1");
    g = cut(`${r.NUM}\\s+(?:and|or)\\s+(?:below|under|less|lower)\\b(?!\\s*(?:than\\s*)?\\d)`, g, "<= $1");
    const once = "GPR condition not understood: give one threshold, e.g. 'GPR above 3'";
    const m = g.match(new RegExp(`\\b(gpr|plot ratio)\\b(.{0,40}?)${r.NUM}${r.NOT_A_GPR}`));
    if (m) {
      const seg = m[2], tail = g.slice(m.index! + m[0].length);
      const cmp = seg.trim() ? r.GPR_CMPS.find(([phrase]) => seg.includes(phrase))?.[1] : "=";
      if (cmp) q.gpr = { cmp, value: Number(m[3]) };
      if (!cmp || has(`^\\s*(and|to|or)\\s+(${r.CMP_WORDS}|\\d|more\\b|less\\b)`, tail) || has(`\\b${r.CMP_WORDS}\\s*${r.NUM}${r.NOT_A_GPR}`, tail)) return refuse(once);
    } else if (has(`${r.NUM}\\s+(gpr|plot ratio)\\b`, g)) return refuse(once);
    if (rank && has("\\b(?:highest|by|on)\\s+(?:the\\s+)?(?:highest\\s+)?(gpr|plot ratio)", named)) return refuse("places can be ranked by land or by number of parcels, not by plot ratio");
    if (rank) {
      q.op = "rank";
      q.by = rank.includes("subzone") ? "subzone" : "planning_area";
      const order = named.match(/\b(?:most|largest|biggest|highest|ranked|by|for)\b/);
      const after = order ? named.slice(order.index! + order[0].length) : named;
      q.measure = has("\\b(parcels|plots|sites|number)\\b", named) || !has("\\b(land|area|space|ha|hectares?|sqm|zoned|zoning)\\b", after) ? "count" : "area";
      const top = nums.match(new RegExp(`\\b(\\d+)\\s+(?:of\\s+(?:its|the|all)\\s+)*${r.PLACE_KIND}\\b`));
      if (top) q.limit = Number(top[1]);
    } else if (has("\\b(breakdown|mix|composition|split|by land use|by zoning)\\b", t)) q.op = "breakdown";
    else if (has("\\b(sqm|m2|square met\\w*|ha|hectares?)\\b", t)) q.op = "total_area";
    else if (has("\\b(how many|number of|count|no\\.? of)\\b", t)) q.op = "count";
    else if (has("\\b(how much|total|area of|land area|how big)\\b", t)) q.op = "total_area";
    else {
      if (has("\\b(largest|biggest)\\b", t)) q.sort = "area_desc";
      else if (has("\\bhighest (gpr|plot ratio)|\\btop\\b.*\\bby (gpr|plot ratio)\\b", t)) q.sort = "gpr_desc";
      const free = () => cut(r.DISTANCE, cut(`\\b(?:gpr|plot ratio)\\b.{0,40}?${r.NUM}`, nums));
      const rows = nums.match(/\b(?:top\s+)?(\d+)\s+(?:largest|biggest|highest|parcels|sites|plots)\b/) ?? nums.match(/\b(?:top|first|largest|biggest)\s+(\d+)\b/)
        ?? free().match(/\b(\d+)\s+(?:[a-z&]+\s+){1,3}?(?:parcels|plots|sites)\b/);
      if (rows) q.limit = Number(rows[1]);
      else if (q.island && q.sort && !has("\\b(parcels|plots|sites|parks|hotels|schools)\\b", nums)) q.limit = 1;
    }
    return this.checked(q);
  }

  checked(q: Query): Query {
    try { return validate(q, this.names); } catch (e) {
      if (e instanceof QueryError) return refuse(e.message);
      throw e;
    }
  }
}
