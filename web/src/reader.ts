/** From a question to a query. The word lists and patterns come from the Python parser (rules.json); this file has
 *  only the order of the steps, which is that of read() in src/sgmp/parser_rules.py. test/parity.test.ts asks both the same. */
import { QueryError, validate, type Cmp, type Names, type Query } from "./query.ts";

type Texts = "HOMES" | "NUM" | "BESIDE_USE" | "ALSO_USE" | "BOTH_SIDES" | "COMPARED" | "CMP_WORDS" | "NEAR_ANY" | "MINUTES" | "AWAY" | "INSIDE" | "CLOSE_TO" | "RAIL"
  | "DISTANCE" | "THING" | "RANK_KIND" | "ISLAND" | "ASKED_USE" | "GPR" | "GPR_IS" | "AFTER_GPR" | "BY_GPR" | "BY_AREA" | "ONE_LARGEST" | "ORDINAL" | "PLACE_KIND"
  | "PLACE_ONLY" | "USE" | "ONE_PLACE" | "ONE_LIMIT" | "STATIONS_ONLY" | "ONE_USE" | "NOT_PLACES" | "BUILDINGS";
export type Rules = Record<Texts, string> & {
  UNSAFE: string[]; OUT_OF_SCOPE: string[]; TIDY: [string, string][]; KINDS: [string, string][]; UNREADABLE: [string, string][]; ABOUT_PLACES: string[]; RANK: string[];
  ACCESS: ["within" | "beyond", string][]; GPR_CMPS: [string, Cmp][]; METRES_A_MINUTE: number; PHRASES: [string, string[]][]; HARMLESS: string[]; USED_BY: Record<string, string[]>;
  COMMON_WORDS: string[]; ZONING_WORDS: string[]; LRT_TOWNS: string[]; NUMBER_WORDS: Record<string, string>;
  DEFAULT_RADIUS: number; RADIUS: [number, number]; ACCESS_RANGE: [number, number]; LAND_USE_CODES: string[];
};
export type Reading = { query: Query; unread: string[]; notes: string[] };

const patterns = new Map<string, RegExp>();
/** A pattern once made is kept: a question tries a few hundred. */
function re(p: string, flags = ""): RegExp {
  const key = flags + p;
  let r = patterns.get(key);
  if (!r) { r = new RegExp(p, flags); if (patterns.size < 9000) patterns.set(key, r); }
  r.lastIndex = 0;
  return r;
}
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const has = (p: string, s: string) => re(p).test(s);
const cut = (p: string, s: string, by = " ") => s.replace(re(p, "g"), by);
const known = new Map<string, string>();
const longest = (a: string, b: string) => b.length - a.length;

/** One spelling for "People's Park", "Peoples Park", "One-North" and "Lakeside (Business)". */
export function norm(s: string): string {
  let n = known.get(s);
  if (n === undefined) {
    n = s.toLowerCase().replace(/['\u2019`]/g, "").replaceAll("&", " and ").replace(/[-()/]/g, " ").trim().split(/\s+/).join(" ");
    if (known.size < 5000) known.set(s, n);
  }
  return n;
}

const metres = (m: RegExpMatchArray, at = 1) => Number(m[at]) * (m[at + 1].startsWith("k") ? 1000 : 1);
const title = (s: string) => s.toLowerCase().replace(/[a-z]+/g, (w) => w.charAt(0).toUpperCase() + w.slice(1));

/** Letters to add, drop, replace or swap to get from a to b. */
function apart(a: string, b: string): number {
  const d = Array.from({ length: a.length + 1 }, (_, i) => Array.from({ length: b.length + 1 }, (_, j) => (i && j ? 0 : i + j)));
  for (let i = 1; i <= a.length; i++) for (let j = 1; j <= b.length; j++) {
    d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
  }
  return d[a.length][b.length];
}

export class Reader {
  private readonly r: Rules;
  private readonly names: Names;
  private readonly harmless: Set<string>;
  private readonly numberWords: string;
  constructor(rules: Rules, names: Names) {
    this.r = rules; this.names = names; this.harmless = new Set(rules.HARMLESS);
    this.numberWords = Object.keys(rules.NUMBER_WORDS).join("|");
  }

  /** Other spellings of the same question: "1,200 m", "above GPR 3", "AMK". */
  private tidy(question: string) {
    const s = this.r.TIDY.reduce((s, [p, by]) => cut(p, s, by.replace(/\\(\d)/g, "$$$1")), question.toLowerCase());
    return s.replace(re(`\\b(${this.numberWords})(?=[\\s-]min)`, "g"), (w) => this.r.NUMBER_WORDS[w]);
  }

  private digits(s: string) { return s.replace(re(`\\b(${this.numberWords})\\b`, "g"), (w) => this.r.NUMBER_WORDS[w]); }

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
    for (const c of [...new Set([...names].map(norm))].sort(longest)) {
      if (!s.includes(c)) continue;
      const rest = cut(`\\b${esc(c)}\\b`, s);
      if (rest !== s) { found.add(c); s = rest; }
    }
    return [found, s];
  }

  private station(s: string, stations: Iterable<string>): string | undefined {
    const { RAIL, DISTANCE, CLOSE_TO } = this.r;
    const best = this.find(s, stations, `\\s+${RAIL}`);
    if (best) return best;
    for (const c of [...stations].sort(longest)) {
      const n = norm(c);
      if (!s.includes(n)) continue;
      const name = `${esc(n)}\\b`;
      if (has(`\\b${RAIL}\\s+(?:at\\s+|in\\s+|of\\s+)?${name}`, s) || has(CLOSE_TO + name, s) || has(`${DISTANCE}\\s+(?:of|from|around|radius of|radius around)\\s+(?:the\\s+)?${name}`, s)) return c;
    }
    return undefined;
  }

  /** The place name that is one slip away from words of the text ("Queenstwon"). Two slips for long names. */
  private meant(s: string, names: Iterable<string>): string | undefined {
    const words = s.split(/\s+/).filter(Boolean);
    let best: [number, string] | undefined;
    for (const c of [...new Set([...names].map(norm))].sort()) {
      const k = c.split(" ").length, most = c.length < 5 ? 0 : c.length < 8 ? 1 : 2;
      for (let i = 0; i + k <= words.length; i++) {
        const w = words.slice(i, i + k), joined = w.join(" ");
        if (Math.abs(joined.length - c.length) > most || w.every((x) => this.harmless.has(x))) continue;
        const far = apart(joined, c);
        if (far <= most && (!best || far < best[0])) best = [far, c];
      }
    }
    return best?.[1];
  }

  read(question: string): Reading {
    const r = this.r, no = (reason: string): Reading => ({ query: { op: "refuse", reason }, unread: [], notes: [] });
    const raw = question.toLowerCase();
    let n = norm(this.tidy(question));
    for (const [p, why] of r.KINDS) if (has(p, n)) return no(why);
    for (const p of r.UNSAFE) if (has(p, p === ";" || p === "--" ? raw : n)) return no("read-only assistant: this looks like a request to change data or run code");
    n = n.replace(re(r.MINUTES, "g"), (_, m: string) => `${Number(m) * r.METRES_A_MINUTE} m walk`);

    // 1. The distance to any station
    let access: Query["access"], said = "";
    for (const [cmp, p] of [...r.ACCESS, ["near", r.NEAR_ANY]] as [string, string][]) {
      const m = n.match(re(p));
      if (!m) continue;
      said = m[0];
      access = cmp === "near" ? { cmp: "within", distance_m: r.DEFAULT_RADIUS } : { cmp: cmp as "within" | "beyond", distance_m: metres(m) };
      if (/\b(?:walk\w*|foot)\b/.test(said)) access.by = "walk";
      const tail = n.slice(m.index! + said.length);
      if (has(`^(?:${r.ALSO_USE})`, tail)) return no(r.STATIONS_ONLY);
      n = `${n.slice(0, m.index!)} ${tail}`;
      break;
    }

    // 2. Places
    let areas = [...this.names.areas], stations = [...this.names.stations];
    let subzones = [...this.names.subzones].filter((s) => !r.ZONING_WORDS.includes(norm(s)) || n.includes(`${norm(s)} subzone`));
    for (const w of r.COMMON_WORDS) {
      if (!has(`\\b${w}\\s+(?:land|sites?|plots?|parcels?|areas?)\\b`, n)) continue;
      if (!has(r.ISLAND, n) && ![...this.places(n, [...areas, ...subzones, ...stations])[0]].some((p) => p !== w)) continue;
      [areas, subzones, stations] = [areas, subzones, stations].map((s) => s.filter((x) => norm(x) !== w));
    }
    let sz = this.find(n, subzones, "\\s+subzone");
    const body = sz ? n.replaceAll(`${norm(sz)} subzone`, " ") : n;
    const everything = new Set([...areas, ...subzones, ...stations]);
    const [places, withoutNames] = this.places(body, everything);
    let rest = withoutNames;
    const named = this.digits(rest);
    if ([...places].some((p) => has(`\\b${esc(p)}\\s+${r.THING}`, body))) return no(r.BUILDINGS);
    if (r.OUT_OF_SCOPE.some((p) => has(p, rest))) return no("out of scope: only Master Plan 2025 zoning, GPR and parcel area are available");
    if (has(r.HOMES, rest)) return no("the number and place of homes are not in the Master Plan data: ask for residential land or parcels");
    for (const [p, why] of r.UNREADABLE) if (has(p, named)) return no(why);
    if (r.ABOUT_PLACES.some((p) => has(p, named))) return no(r.NOT_PLACES);
    if (has(r.BESIDE_USE, named)) return no(r.STATIONS_ONLY);
    const q: Query = { op: "list" };
    if (access) q.access = access;
    const island = has(r.ISLAND, rest);
    const label = [...places].sort(longest).map(esc).join("|");
    let kinds = label ? cut(`\\b(?:${label})\\s+(?:planning area|subzone|town|area|district)\\b`, this.digits(body)) : this.digits(body);
    kinds = this.places(kinds, everything)[1];
    const kind = kinds.match(re(r.RANK_KIND));
    let rank = kind && r.RANK.some((p) => has(p, kinds)) ? kind[0] : undefined;
    const usesAsked = has(r.ASKED_USE, named);
    if (usesAsked && !has(r.PLACE_ONLY, kinds)) rank = undefined;
    const st = this.station(body, stations);
    if (st && has("\\b(?:walk\\w*|foot)\\b", rest)) return no("a walk can be measured to the nearest station, not to a named one: ask for a distance around it, such as 'within 800 m of Novena MRT'");
    if (st && has(r.AWAY, n) && !has(r.INSIDE, n)) return no("land beyond a distance from one station is not supported: ask for land within a distance of it, or for land more than a distance from any station");
    if (st) {
      const others = body.replaceAll(norm(st), " ");
      if (stations.some((s) => places.has(norm(s)) && norm(s) !== norm(st) && has(`\\b${esc(norm(s))}\\s+${r.RAIL}\\b`, others))) return no(r.ONE_PLACE);
    } else if ([...places].some((p) => has(`${r.CLOSE_TO}${esc(p)}\\b`, body))) return no("'near' is measured from an MRT or LRT station: name one, or ask for the place itself");
    const span = n.match(re(r.DISTANCE));
    if (st) q.near = { station: st, radius_m: span ? metres(span) : r.DEFAULT_RADIUS };
    else if (has(`\\b${r.RAIL}\\b`, body)) return no("no MRT or LRT station of that name is in the data");
    else if (has("\\b(within|radius|around|walk\\w*)\\b", rest) && has(r.DISTANCE, rest)) return no("a distance is measured from an MRT or LRT station: please name one");
    sz ??= this.find(n, subzones.filter((s) => s.endsWith(" SUBZONE")));
    const pa = this.find(st ? n.replace(re(`\\b${esc(norm(st))}\\b`), " ") : n, areas);
    const bare = st ? undefined : this.find(n, subzones);
    if (!sz && pa && bare && bare.length > pa.length && norm(bare).includes(norm(pa))) sz = bare;
    if (pa && !sz) q.planning_area = pa;
    if (sz) q.subzone = sz;
    else if (bare && !q.planning_area) q.subzone = bare;
    const placed = () => q.near || q.planning_area || q.subzone;
    if ((rank || island) && !placed()) q.island = true;
    if (!placed() && !q.island) {
      const meant = this.meant(rest, everything);
      return no(`please name a planning area, subzone or MRT station, or add 'in Singapore'${meant ? `. Did you mean ${title(meant)}?` : ""}`);
    }
    const used = new Set([pa, st, q.subzone].filter((x) => x !== undefined).map(norm));
    if ([...places].some((p) => !used.has(p))) return no(r.ONE_PLACE);

    // 3. The plot ratio
    let left = cut(r.ISLAND, named);
    let g = left.replace(/\b(business |b)([12])\b/g, (_, b: string, d: string) => b + "ij"[Number(d) - 1]);
    let m = g.match(re(r.GPR_IS));
    if (m && m[1] === "of" && /^\s+(?:[a-z]+\s+){0,3}(?:parcels|plots|sites)\b/.test(g.slice(m.index! + m[0].length))) m = null;
    if (m) {
      let cmp = new Map(r.GPR_CMPS).get(m[1] ?? "")!;
      const before = g.slice(0, m.index!), after = g.slice(m.index! + m[0].length), bound = m[3] ?? m[4];
      if (bound) {
        if (cmp !== "=") return no(r.ONE_LIMIT);
        cmp = ["above", "over", "more", "higher", "greater", "up", "upwards", "at least", "minimum", "min"].includes(bound) ? ">=" : "<=";
      }
      if (has(r.AFTER_GPR, after) || /\bor\s+(?:with\s+|having\s+)?(?:an?\s+)?$/.test(before)) return no(r.ONE_LIMIT);
      q.gpr = { cmp, value: Number(m[2]) };
      g = `${before} ${after}`;
      left = g.replace(/\b(business |b)([ij])\b/g, (_, b: string, d: string) => b + "12"["ij".indexOf(d)]);
    }
    const byGpr = has(r.BY_GPR, g), askedGpr = has(`\\b${r.GPR}\\b`, g) && !byGpr;
    if (rank && (askedGpr || byGpr)) return no("places can be ranked by land or by number of parcels, not by plot ratio");
    if (askedGpr && !has(`\\b(?:parcels?|plots?|sites?)\\b|\\b${r.USE}`, g)) return no(`${r.ONE_LIMIT}, or ask for the 'highest plot ratio'`);
    const clean = cut(`(?:${r.CMP_WORDS}|\\b(?:within|up to|no more than|no further than))?\\s*${r.DISTANCE}`, g);
    if (has(r.COMPARED, clean) || has(`${r.CMP_WORDS}\\s*${r.NUM}`, clean)) return no("a comparison was not understood: say 'GPR above 3' or 'more than 800 m from an MRT station', and ask about one place at a time");

    // 4. Land use: longest phrases first, each span used once
    const codes = new Set<string>(), odd: string[] = [];
    let spans = 0;
    rest = left;
    for (const [phrase, list] of r.PHRASES) {
      const p = `\\b${esc(phrase)}(?:s|es)?\\b`;
      if (!has(p, rest)) continue;
      rest = cut(p, rest);
      if (list.length) { list.forEach((c) => codes.add(c)); spans++; } else odd.push(phrase);
    }
    if (codes.size) q.land_use = [...codes].sort();
    if ((spans > 1 && has(r.BOTH_SIDES, rank ? cut("\\bcompared?\\b", rest) : rest)) || /\bhow (?:much|many)\b.*\bhow (?:much|many)\b/.test(rest)) return no(r.ONE_USE);
    if (spans > 1 && q.gpr && (rest.match(/\b(?:parcels?|plots?|sites?)\b/g) ?? []).length > 1) return no(r.ONE_USE);
    if (has(r.ORDINAL, rest)) return no("only the first ones can be shown: ask for the top 5, for example");

    // 5. What to do
    const nums = cut(r.DISTANCE, g), top = nums.match(/\btop\s+(\d+)\b/);
    const many = /\b(how many|number of|count|no\.? of)\b/.test(rest), much = /\b(how much|total|area of|land area|how big)\b/.test(rest), units = /\b(sqm|m2|ha|hectares?)\b/.test(rest);
    if (rank) {
      if (usesAsked || /\b(mix|composition|breakdown|split)\b/.test(rest)) return no("one place at a time for a land use mix: name a planning area, a subzone or a station");
      if (/\b(?:less|fewer)\b/.test(rest)) return no("only 'most', 'largest' and 'highest GPR' are supported");
      const order = left.match(/\b(?:most|largest|biggest|highest|ranked|by|for)\b/);
      let word = order?.[0] ?? "", after = order ? left.slice(order.index! + order[0].length) : left;
      const by = left.match(re(`\\bby\\s+(?!${r.PLACE_ONLY})(.*)`));
      if (by && word !== "most") { word = "by"; after = by[1]; } else if (["by", "for", "ranked"].includes(word)) after = left;
      after = cut(`\\b${r.PLACE_ONLY}\\b`, after);
      const sized = /\b(land|area|space|size|ha|hectares?|sqm|zoned|zoning)\b/.test(after), counted = /\b(parcels|plots|sites|number)\b/.test(after);
      const first = /^\s*(?:the\s+|total\s+|amount of\s+)*(land|area|space|ha|hectares?|sqm)\b/.test(after);
      let measure: "area" | "count";
      if (["largest", "biggest", "highest"].includes(word)) {
        if (/^\s*(?:total\s+)?number\b/.test(after)) measure = "count";
        else if ((sized && !counted) || first || !(codes.size || counted)) measure = "area";
        else return no("this can mean one large parcel or much land: ask for 'the largest park in Singapore', or which planning area has 'the most park land'");
      } else if (word === "most" || (word === "by" && by)) measure = first || (sized && !counted) ? "area" : "count";
      else measure = many || (counted && !first && !units) ? "count" : sized || much || units ? "area" : "count";
      Object.assign(q, { op: "rank", by: rank.includes("subzone") ? "subzone" : "planning_area", measure });
      const rows = nums.match(re(`(?<![\\d.])\\b(\\d+)\\s+(?:of\\s+(?:its|the|all)\\s+)*${r.PLACE_KIND}\\b`)) ?? top;
      if (rows) q.limit = Number(rows[1]);
      else if (/\bsingle (?:one|1|planning area|subzone)\b/.test(rest)) q.limit = 1;
    } else if (usesAsked || /\b(breakdown|break down|mix|composition|split|divided|distribution|by land use|by zoning|(?:what|which) land uses)\b|^\W*(?:the\s+|show\s+)*land ?uses?\b/.test(rest)) {
      if (byGpr) return no("a breakdown is by land use only");
      q.op = "breakdown";
    } else {
      const rows = top ?? nums.match(/(?<![\d.])\b(\d+)\s+(?:largest|biggest|highest|parcels|sites|plots|with the (?:largest|biggest|highest))\b/) ?? nums.match(/\b(?:first|largest|biggest)\s+(\d+)\b/)
        ?? nums.match(/(?<![\d.])\b(\d+)\s+(?:[a-z&]+\s+){1,3}?(?:parcels|plots|sites)\b/);
      const sort = byGpr ? "gpr_desc" : has(r.BY_AREA, left) || top ? "area_desc" : undefined;
      const one = has(r.ONE_LARGEST, left) || has(`\\bwhich\\s+(?:(?:${r.USE}|single)\\s+)*(?:parcel|plot|site)\\b`, left)
        || r.PHRASES.some(([p]) => has(`\\b(?:largest|biggest)\\s+(?:single\\s+)?${esc(p)}\\b(?!\\s+(?:parcels|plots|sites|land|area))`, left));
      const listed = /^\W*(?:please\s+)?(?:list|show|which)\b/.test(rest) && /\b(?:parcels|plots|sites)\b/.test(rest);
      if (sort && (units || much) && /\b(?:total|sum|combined|altogether)\b/.test(rest)) return no("a total of the largest ones is not supported: ask for a list of them, or for the total of all");
      if ((sort && (one || rows || !(units || much || many))) || (listed && !much)) {
        if (sort) q.sort = sort;
        if (rows) q.limit = Number(rows[1]);
        else if ((one && (units || much)) || (q.island && sort && !/\b(parcels|plots|sites|parks|hotels|schools)\b/.test(nums))) q.limit = 1;
      } else if (units || (much && !many)) q.op = "total_area";
      else if (many) q.op = "count";
      else if (rows) q.limit = Number(rows[1]);
    }
    const checked = this.checked(q);
    if (checked.op === "refuse") return no(checked.reason!);

    // 6. What is left over
    const usedBy = new Set([checked.op, checked.sort ?? "", checked.gpr ? "gpr" : "", checked.near ? "near" : "", askedGpr && checked.op === "list" ? "gpr" : ""].flatMap((k) => r.USED_BY[k] ?? []));
    const numbers = new Set([checked.gpr?.value, checked.near?.radius_m, checked.limit, top && checked.op === "breakdown" ? Number(top[1]) : undefined]);
    let text = (st ? rest.replace(re(r.DISTANCE, "g"), (...a: string[]) => `${Number((Number(a[1]) * (a[2].startsWith("k") ? 1000 : 1)).toPrecision(6))} `) : rest).trim().split(/\s+/).join(" ");
    const unread = [...odd, ...new Set(text.match(/\d+(?:\.\d+)?(?![\p{L}\p{N}])|[\p{L}\p{N}]+/gu) ?? [])]
      .filter((w) => !(w === "1" && !/(?<![\w.])1(?![\w.])/.test(n)))                                       // "which one"
      .filter((w) => !(/^\d+(?:\.\d+)?$/.test(w) && w !== "2025" ? numbers.has(Number(w)) : this.harmless.has(w) || usedBy.has(w)));

    text += odd.map((w) => ` ${w} land`).join("");
    if (!codes.size) for (const w of unread) {
      if (!/^\d/.test(w) && has(`\\b${esc(w)}\\s+(?:land|sites?|plots?|parcels?|zones?|space)\\b|\\bland for ${esc(w)}\\b|\\bhow (?:much|many) ${esc(w)}\\b`, text)) return no(`'${w}' is not a land use that the plan names: ask for example for residential, commercial, industrial, park or school land`);
    }

    // 7. What a careful reader should know
    const notes: string[] = [];
    if (st && !pa && areas.some((a) => norm(a) === norm(st)) && !has(`\\b${r.RAIL}\\b`, n) && !span) notes.push(`Read as ${r.DEFAULT_RADIUS} m around ${title(st)} station. For the whole planning area ask 'in ${title(st)}'.`);
    if (/\bmrts?\b/.test(said) !== /\blrts?\b/.test(said) && pa && r.LRT_TOWNS.includes(pa)) notes.push("MRT and LRT stations are counted together.");
    if (/\bcommercial and residential\b/.test(left)) notes.push("Read as two zones. For the mixed zone write 'Commercial & Residential'.");
    return { query: checked, unread, notes };
  }

  checked(q: Query): Query {
    try { return validate(q, this.names); } catch (e) {
      if (e instanceof QueryError) return { op: "refuse", reason: e.message };
      throw e;
    }
  }
}
