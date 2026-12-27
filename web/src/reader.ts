/** From a question to a query. The word lists and patterns come from the Python parser (rules.json); this file has
 *  only the order of the steps, which is that of src/sgmp/parser_rules.py. test/parity.test.ts asks both the same. */
import { QueryError, validate, type Cmp, type Names, type Query } from "./query.ts";

export type Rules = {
  TIDY: [string, string][]; KINDS: [string, string][]; AWAY: string; INSIDE: string; CLOSE_TO: string; COMPARED: string;
  UNSAFE: string[]; OUT_OF_SCOPE: string[]; HOMES: string; GPR_CMPS: [string, Cmp][]; NUM: string; NOT_A_GPR: string; CMP_WORDS: string;
  UNREADABLE: [string, string][]; RAIL: string; DISTANCE: string; ACCESS: ["within" | "beyond", string][]; NEAR_ANY: string; MINUTES: string; METRES_A_MINUTE: number; PLACE_KIND: string;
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
/** Letters to add, drop, replace or swap to get from a to b. */
function apart(a: string, b: string): number {
  const d = Array.from({ length: a.length + 1 }, (_, i) => Array.from({ length: b.length + 1 }, (_, j) => (i && j ? 0 : i + j)));
  for (let i = 1; i <= a.length; i++) for (let j = 1; j <= b.length; j++) {
    d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
  }
  return d[a.length][b.length];
}
const metres = (m: RegExpMatchArray, at = 1) => Number(m[at]) * (m[at + 1].startsWith("k") ? 1000 : 1);

export class Reader {
  private readonly r: Rules;
  private readonly names: Names;
  constructor(rules: Rules, names: Names) { this.r = rules; this.names = names; }

  /** Other spellings of the same question: "1,200 m", "above GPR 3", "AMK". */
  private tidy(question: string) {
    const s = this.r.TIDY.reduce((s, [p, by]) => cut(p, s, by.replace(/\\(\d)/g, "$$$1")), question.toLowerCase());
    return s.replace(new RegExp(`\\b(${Object.keys(this.r.NUMBER_WORDS).join("|")})(?=[\\s-]min)`, "g"), (w) => this.r.NUMBER_WORDS[w]);
  }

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
      if (has(`\\b${RAIL}\\s+(?:at\\s+|in\\s+|of\\s+)?${name}`, s) || has(this.r.CLOSE_TO + name, s) || has(`${DISTANCE}\\s+(?:of|from|around|radius of|radius around)\\s+(?:the\\s+)?${name}`, s)) return c;
    }
    return undefined;
  }

  private everyName() { return new Set([...this.names.areas, ...this.names.subzones, ...this.names.stations]); }

  private minutes(s: string) { return s.replace(new RegExp(this.r.MINUTES, "g"), (_, n: string) => `${Number(n) * this.r.METRES_A_MINUTE} m walk`); }

  /** The place name that is one slip away from words of the text ("Queenstwon"). Two slips for long names. */
  private meant(s: string, names: Iterable<string>): string | undefined {
    const words = s.split(/\s+/).filter(Boolean), plain = new Set(this.r.PLAIN);
    let best: [number, string] | undefined;
    for (const c of [...new Set([...names].map(norm))].sort()) {
      const k = c.split(" ").length, most = c.length < 5 ? 0 : c.length < 8 ? 1 : 2;
      for (let i = 0; i + k <= words.length; i++) {
        const w = words.slice(i, i + k), joined = w.join(" ");
        if (Math.abs(joined.length - c.length) > most || w.every((x) => plain.has(x))) continue;
        const far = apart(joined, c);
        if (far <= most && (!best || far < best[0])) best = [far, c];
      }
    }
    return best?.[1];
  }

  /** Words of the question that did not go into the query and that may have been a condition; with the query, numbers too. */
  unread(question: string, query?: Query): string[] {
    let n = this.minutes(norm(this.tidy(question)));
    let figures = this.places(n, this.everyName())[1];
    for (const p of [...this.r.ACCESS.map((x) => x[1]), this.r.NEAR_ANY]) n = cut(p, n);
    const all = this.everyName();
    for (const w of ["PARK", "PORT"]) if (!this.names.areas.has(w) && !this.names.stations.has(w)) all.delete(w);
    let rest = this.places(n, all)[1].replaceAll("&", "and");
    for (const [phrase] of this.r.PHRASES) rest = cut(`\\b${esc(phrase)}\\w*`, rest);
    const plain = new Set(this.r.PLAIN);
    const out = [...new Set(rest.match(/[a-z]{3,}/g) ?? [])].filter((w) => !plain.has(w) && !(w in this.r.NUMBER_WORDS));
    if (!query) return out;
    const used = new Set([query.gpr?.value, query.near?.radius_m, query.access?.distance_m, query.limit]);
    figures = figures.replace(new RegExp(this.r.DISTANCE, "g"), (_, v: string, unit: string) => `${Number((Number(v) * (unit.startsWith("k") ? 1000 : 1)).toPrecision(6))} `);
    figures = cut("\\b(?:business|b) ?[12]\\b|\\b2025\\b", figures);
    return [...out, ...[...new Set(figures.match(/(?<![\w.])\d+(?:\.\d+)?(?![\w.])/g) ?? [])].filter((f) => !used.has(Number(f)))];
  }

  read(question: string): Query {
    const r = this.r, { areas, stations } = this.names;
    const raw = question.toLowerCase();
    question = this.tidy(question);
    let t = question.replaceAll("-", " ").trim().split(/\s+/).join(" ");
    for (const [p, why] of r.KINDS) if (has(p, t)) return refuse(why);
    for (const p of r.UNSAFE) if (has(p, p === ";" || p === "--" ? raw : t)) return refuse("read-only assistant: this looks like a request to change data or run code");
    let access: Query["access"];
    const take = (m: RegExpMatchArray, a: NonNullable<Query["access"]>) => {
      const n = norm(question);
      access = a;
      t = question = `${n.slice(0, m.index!)} ${n.slice(m.index! + m[0].length)}`;
    };
    if (has(r.MINUTES, norm(question))) t = question = this.minutes(norm(question));
    const onFoot = (s: string) => /\b(?:walk\w*|foot)\b/.test(s);
    for (const [cmp, p] of r.ACCESS) {
      const m = norm(question).match(new RegExp(p));
      if (m) { take(m, onFoot(m[0]) ? { cmp, distance_m: metres(m), by: "walk" } : { cmp, distance_m: metres(m) }); break; }
    }
    if (!access) {
      const m = norm(question).match(new RegExp(r.NEAR_ANY));
      if (m) take(m, m[0].includes("walking") ? { cmp: "within", distance_m: r.DEFAULT_RADIUS, by: "walk" } : { cmp: "within", distance_m: r.DEFAULT_RADIUS });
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
    if (st && onFoot(rest)) return refuse("a walk can be measured to the nearest station, not to a named one: ask for a distance around it, such as 'within 800 m of Novena MRT'");
    if (st && has(r.AWAY, t) && !has(r.INSIDE, t)) return refuse("land beyond a distance from one station is not supported: ask for land within a distance of it, or for land more than a distance from any station");
    if (!st && [...places].some((p) => has(`${r.CLOSE_TO}${esc(p)}\\b`, body))) return refuse("'near' is measured from an MRT or LRT station: name one, or ask for the place itself");
    if (st) {
      const m = t.match(new RegExp(r.DISTANCE));
      q.near = { station: st, radius_m: m ? metres(m) : r.DEFAULT_RADIUS };
    } else if (has(`\\b${r.RAIL}\\b`, body)) return refuse("no MRT or LRT station of that name is in the data");
    else if (has("\\b(within|radius|around|walk\\w*)\\b", rest) && has(r.DISTANCE, rest)) return refuse("a distance is measured from an MRT or LRT station: please name one");
    sz ??= this.find(t, [...subzones].filter((s) => s.endsWith(" SUBZONE")));
    const pa = this.find(st ? t.replace(new RegExp(`\\b${esc(norm(st))}\\b`), " ") : t, areas);
    const bare = st ? undefined : this.find(t, subzones);
    if (!sz && pa && bare && bare.length > pa.length && norm(bare).includes(norm(pa))) sz = bare;
    if (pa && !sz) q.planning_area = pa;
    if (sz) q.subzone = sz;
    else if (bare && !q.planning_area) q.subzone = bare;
    const placed = () => q.near || q.planning_area || q.subzone;
    if ((rank || island) && !placed()) q.island = true;
    if (!placed() && !q.island) {
      const meant = this.meant(named, everything);
      return refuse(`please name a planning area, subzone or MRT station${meant ? `. Did you mean ${meant.replace(/[a-z]+/g, (w) => w.charAt(0).toUpperCase() + w.slice(1))}?` : ""}`);
    }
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
    let left = m ? `${g.slice(0, m.index!)} ${g.slice(m.index! + m[0].length)}` : g;
    left = cut(`(?:${r.CMP_WORDS}|\\b(?:within|up to|no more than|no further than))?\\s*${r.DISTANCE}`, left);
    if (has(r.COMPARED, left) || has(`${r.CMP_WORDS}\\s*${r.NUM}`, left)) return refuse("a comparison was not understood: say 'GPR above 3' or 'more than 800 m from an MRT station', and ask about one place at a time");
    if (rank && !q.gpr && has("\\b(gpr|plot ratio)\\b", named)) return refuse("places can be ranked by land or by number of parcels, not by plot ratio");
    if (rank && has("\\b(mix|composition)\\b", named)) return refuse("one place at a time for a land use mix: name a planning area, a subzone or a station");
    if (rank && has("\\b(?:highest|by|on)\\s+(?:the\\s+)?(?:highest\\s+)?(gpr|plot ratio)", named)) return refuse("places can be ranked by land or by number of parcels, not by plot ratio");
    if (rank) {
      q.op = "rank";
      q.by = rank.includes("subzone") ? "subzone" : "planning_area";
      const order = named.match(/\b(?:most|largest|biggest|highest|ranked|by|for)\b/);
      const after = !order ? named : ["by", "for"].includes(order[0]) ? cut(`\\b${r.PLACE_KIND}\\b`, named) : named.slice(order.index! + order[0].length);
      const sized = has("\\b(land|area|space|size|ha|hectares?|sqm|zoned|zoning)\\b", after), counted = has("\\b(parcels|plots|sites|number)\\b", named);
      if (order && ["largest", "biggest", "highest"].includes(order[0]) && !named.includes("number") && (counted || !sized)) {
        if (codes.size || counted) return refuse("this can mean one large parcel or much land: ask for 'the largest park in Singapore', or which planning area has 'the most park land'");
        q.measure = "area";
      } else q.measure = counted || !sized ? "count" : "area";
      const top = nums.match(new RegExp(`(?<![\\d.])\\b(\\d+)\\s+(?:of\\s+(?:its|the|all)\\s+)*${r.PLACE_KIND}\\b`));
      const first = top ?? nums.match(/\btop\s+(\d+)\b/);
      if (first) q.limit = Number(first[1]);
      else if (has("\\bsingle (?:one|planning area|subzone)\\b", named)) q.limit = 1;
    } else if (has("\\b(breakdown|mix|composition|split|divided|distribution|by land use|by zoning|(?:what|which) land uses)\\b", t)) q.op = "breakdown";
    else if (has("\\b(sqm|m2|square met\\w*|ha|hectares?)\\b", t)) q.op = "total_area";
    else if (has("\\b(how many|number of|count|no\\.? of)\\b", t)) q.op = "count";
    else if (has("\\b(how much|total|area of|land area|how big)\\b", t)) q.op = "total_area";
    else {
      if (has("\\b(largest|biggest)\\b", t)) q.sort = "area_desc";
      else if (has("\\bhighest (gpr|plot ratio)|\\btop\\b.*\\bby (gpr|plot ratio)\\b", t)) q.sort = "gpr_desc";
      const free = cut(r.DISTANCE, q.gpr ? cut(`\\b(?:gpr|plot ratio)\\b(?:(?!\\btop\\b).){0,40}?${r.NUM}`, nums) : nums);
      const rows = free.match(/(?<![\d.])\b(?:top\s+)?(\d+)\s+(?:largest|biggest|highest|parcels|sites|plots|with the (?:largest|biggest|highest))\b/) ?? free.match(/\b(?:top|first|largest|biggest)\s+(\d+)\b/)
        ?? free.match(/(?<![\d.])\b(\d+)\s+(?:[a-z&]+\s+){1,3}?(?:parcels|plots|sites)\b/);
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
