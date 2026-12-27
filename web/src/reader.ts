/** From a question to a query. The word lists and patterns come from the Python parser (rules.json); this file has
 *  only the order of the steps, which is that of read() in src/sgmp/parser_rules.py. test/parity.test.ts asks both the same. */
import { QueryError, validate, type Cmp, type Names, type Query } from "./query.ts";

type Texts = "HOMES" | "NUM" | "BESIDE_USE" | "ALSO_USE" | "BOTH_SIDES" | "COMPARED" | "CMP_WORDS" | "NEAR_ANY" | "MINUTES" | "AWAY" | "INSIDE" | "CLOSE_TO" | "RAIL"
  | "DISTANCE" | "THING" | "RANK_KIND" | "ISLAND" | "ASKED_USE" | "GPR" | "GPR_IS" | "AFTER_GPR" | "BY_GPR" | "BY_AREA" | "ONE_LARGEST" | "ORDINAL" | "PLACE_KIND"
  | "PLACE_ONLY" | "USE" | "ONE_PLACE" | "ONE_LIMIT" | "STATIONS_ONLY" | "ONE_USE" | "NOT_PLACES" | "BUILDINGS"
  | "HAS_GPR" | "USE_ROAD" | "JOIN" | "TWO_CONDITIONS" | "SIDE_BY_SIDE" | "INTRO";
export type Rules = Record<Texts, string> & {
  UNSAFE: string[]; OUT_OF_SCOPE: string[]; TIDY: [string, string][]; KINDS: [string, string][]; UNREADABLE: [string, string][]; ABOUT_PLACES: string[]; RANK: string[];
  ACCESS: ["within" | "beyond", string][]; GPR_CMPS: [string, Cmp][]; METRES_A_MINUTE: number; PHRASES: [string, string[]][]; HARMLESS: string[]; USED_BY: Record<string, string[]>;
  COMMON_WORDS: string[]; VOCABULARY: string[]; NOT_SLIPS: string[]; PART_OF_A_ZONE: string[]; TODAY: string[]; NOT_A_NAME: string[]; ZONING_WORDS: string[]; LRT_TOWNS: string[]; NUMBER_WORDS: Record<string, string>;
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
  private readonly vocabulary: Set<string>;
  private readonly useNo = new Map<string, number>();
  constructor(rules: Rules, names: Names) {
    this.r = rules; this.names = names; this.harmless = new Set(rules.HARMLESS);
    this.numberWords = Object.keys(rules.NUMBER_WORDS).join("|");
    this.vocabulary = new Set(rules.VOCABULARY);
    for (const [, codes] of rules.PHRASES) if (!this.useNo.has(codes.join("|"))) this.useNo.set(codes.join("|"), this.useNo.size);
  }

  /** Other spellings of the same question: "1,200 m", "above GPR 3", "AMK". */
  private tidy(question: string) {
    const s = this.r.TIDY.reduce((s, [p, by]) => cut(p, s, by.replace(/\\(\d)/g, "$$$1")), question.normalize("NFKC").toLowerCase())
      .replace(re(`\\b(a|${this.numberWords}) hundred\\b`, "g"), (_, w: string) => `${this.r.NUMBER_WORDS[w] ?? "1"}00`);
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

  /** Common words with a slip of the pen put right, and the slips: "how mnay comercial sites". */
  private spelled(n: string, placeWords: Set<string>): [string, [string, string][]] {
    const slips: [string, string][] = [], letters = (w: string) => [...w].sort().join("");
    for (const w of new Set(n.match(/[a-z]{4,}/g) ?? [])) {
      if (this.vocabulary.has(w) || placeWords.has(w) || this.r.NOT_SLIPS.includes(w) || this.vocabulary.has(w.replace(/s+$/, ""))) continue;
      let best: [number, string] | undefined;
      for (const t of this.r.VOCABULARY) {
        if (Math.abs(t.length - w.length) > 2) continue;
        const long = w.length > 6 && t.length > 6, swapped = t.length === w.length && letters(t) === letters(w);
        if (!long && !swapped) continue;
        const far = apart(w, t);
        if ((long && far <= (t.length > 9 ? 2 : 1)) || (swapped && far === 1)) if (!best || far < best[0] || (far === best[0] && t < best[1])) best = [far, t];
      }
      if (best) { slips.push([w, best[1]]); n = cut(`\\b${w}\\b`, n, best[1]); }
    }
    return [n, slips];
  }

  /** The question with a mark for each thing that was read: \u00a7 place, \u00a4 distance or station, \u00b6 plot ratio, \u00a5 land use. */
  private marked(n: string, places: Iterable<string>, st?: string): string {
    const r = this.r, rail = "(?:(?:mrt|lrt|station)\\s+(?:at|in|of)\\s+)?";
    for (const [, p] of r.ACCESS) n = cut(p, n, " \u00a4 ");
    n = cut(r.NEAR_ANY, n, " \u00a4 ");
    for (const p of [...places].sort(longest)) n = cut(`\\b${esc(p)}\\b(?:\\s+(?:planning area|subzone|town|mrt|lrt|station|area)\\b)*`, n, " \u00a7 ");
    if (st) {
      n = cut(`(?:\\b(?:within|inside|less than|under|up to|at most|no more than|a|the)\\s+)*${r.DISTANCE}\\s*(?:away\\s+)?(?:radius\\s+)?(?:of|from|around|to)\\s+(?:the\\s+)?${rail}\u00a7`, n, " \u00a4 ");
      n = cut(`${r.CLOSE_TO}${rail}\u00a7`, n, " \u00a4 ");
    }
    n = this.digits(cut(r.ISLAND, n)).replace(/\b(business |b)([12])\b/g, (_, b: string, d: string) => b + "ij"[Number(d) - 1]);
    n = cut(r.GPR_IS, n, " \u00b6 ").replace(/\b(business |b)([ij])\b/g, (_, b: string, d: string) => b + "12"["ij".indexOf(d)]);
    for (const [p, codes] of r.PHRASES) n = cut(`\\b${esc(p)}(?:s|es)?\\b`, n, codes.length ? ` \u00a5${String.fromCharCode(0xe000 + this.useNo.get(codes.join("|"))!)} ` : " ? ");
    n = n.trim().split(/\s+/).join(" ");
    const same = new Set([...n.matchAll(/\u00a5(.)/g)].map((m) => m[1])).size < 2;
    return n.replace(/\u00a5./g, same ? " " : "\u00a5");
  }

  /** The reason why the parts of the question do not belong together in a way that a query can say. */
  private joinedWrongly(t: string): string | undefined {
    const r = this.r;
    if (/\u00a7[\s,]*\b(?:and|or|vs|versus|plus|also)\b\s+(?:(?:the|also|in|near|around|those|within)\s+)*[\u00a7\u00a4]/.test(t)) return r.ONE_PLACE;
    if (/\u00a4[\s,]*\b(?:and|or|vs|versus|plus|also)\b\s+(?:(?:the|also|near|around)\s+)*[\u00a7\u00a4]|\u00a4\s*,\s*[\u00a7\u00a4]/.test(t)) return r.ONE_PLACE;
    if (/\u00a5[^\u00a5]*\u00a4\s*,?\s*(?:and|or)?\s*(?:(?:also|an?|the|some|any|near)\s+)*\u00a5/.test(t)) return r.STATIONS_ONLY;
    if (/\u00a5\s*\u00a5/.test(t)) return r.SIDE_BY_SIDE;
    const conditions = /[\u00a4\u00b6]/.test(t);
    for (const [gap] of t.matchAll(/(?<=\u00a5)[^\u00a5]+(?=\u00a5)/g)) {
      const plain = gap.replace(/\b(?:in|at|for|of)\s+\u00a7/g, " "), words = plain.trim().split(/\s+/).join(" ");
      if (!has(`^(?:${r.JOIN})$`, words && ` ${words} `) || (plain !== gap && conditions) || /[.?]/.test(gap)) return r.ONE_USE;
    }
    t = cut(`\u00a5(?:${r.JOIN}\u00a5)+`, t, "\u00a5").replace(/\b(?:parcels?|plots?|sites?|land|ha|hectares?|sqm)\s+or\s+(?:parcels?|plots?|sites?|land|ha|hectares?|sqm)\b/g, " ");
    return /\bor\b/.test(t) ? r.TWO_CONDITIONS : undefined;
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
    if (!best) for (const c of [...new Set([...names].map(norm))].sort((a, b) => a.length - b.length || (a < b ? -1 : 1))) {   // "Ubi" for Kampong Ubi
      if (c.includes(" ") && words.some((w) => w.length > 2 && !this.vocabulary.has(w) && !this.r.NOT_A_NAME.includes(w) && c.split(" ").includes(w))) return c;
    }
    return best?.[1];
  }

  read(question: string): Reading {
    const r = this.r, no = (reason: string): Reading => ({ query: { op: "refuse", reason }, unread: [], notes: [] });
    const raw = question.toLowerCase();
    const text = this.tidy(question);
    let n = norm(text);
    for (const [p, why] of r.KINDS) if (has(p, n)) return no(why);
    for (const p of r.UNSAFE) if (has(p, p === ";" || p === "--" ? raw : n)) return no("read-only assistant: this looks like a request to change data or run code");
    n = n.replace(re(r.MINUTES, "g"), (_, m: string) => `${Number(m) * r.METRES_A_MINUTE} m walk`);

    let areas = [...this.names.areas], stations = [...this.names.stations];
    const every = [...new Set([...areas, ...this.names.subzones, ...stations].map(norm))];
    const intro = n.match(re(r.INTRO));
    if (intro && !this.places(intro[0], every)[0].size) n = n.slice(intro[0].length);                       // "I'm a student working on a parks project."
    let slips: [string, string][];
    [n, slips] = this.spelled(n, new Set(every.flatMap((x) => x.split(" "))));
    let whole = n;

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
    let subzones = [...this.names.subzones].filter((s) => !r.ZONING_WORDS.includes(norm(s)) || n.includes(`${norm(s)} subzone`));
    for (const c of every) if (n.includes(`${c}s`) && !r.ZONING_WORDS.includes(c) && !r.COMMON_WORDS.includes(c)) [n, whole] = [n, whole].map((x) => cut(`\\b${esc(c)}s\\b`, x, c));
    for (const w of r.COMMON_WORDS) {
      if (!has(`\\b${w}\\b`, n) || has(`\\b(?:in|at|around|near|of|for|within|and)\\s+(?:the\\s+)?${w}\\b|\\b${w}\\s+(?:subzone|planning area|mrt|lrt|station)\\b`, n)) continue;
      if (!has(r.ISLAND, n) && ![...this.places(n, [...areas, ...subzones, ...stations])[0]].some((p) => p !== w)) continue;
      [areas, subzones, stations] = [areas, subzones, stations].map((s) => s.filter((x) => norm(x) !== w));
    }
    let sz = this.find(n, subzones, "\\s+subzone");
    const body = sz ? n.replaceAll(`${norm(sz)} subzone`, " ") : n;
    const everything = new Set([...areas, ...subzones, ...stations]);
    const [places, withoutNames] = this.places(body, everything);
    const st = this.station(body, stations);
    if (st && places.delete(`${norm(st)} station`)) places.add(norm(st));                                   // the subzone "Tiong Bahru Station"
    let rest = withoutNames;
    if (places.size) rest = this.places(body.replace(re(`\\b(${[...places].sort(longest).map(esc).join("|")})\\s+(?:planning area|town|district|estate|area)\\b`, "g"), "$1"), everything)[1];
    const named = this.digits(rest);
    if ([...places].some((p) => has(`\\b${esc(p)}\\s+${r.THING}`, body))
      || [...body.matchAll(re(r.USE_ROAD, "g"))].some(([m]) => ![...places].some((p) => p.includes(m)))) return no(r.BUILDINGS);
    if (r.OUT_OF_SCOPE.some((p) => has(p, rest))) return no("out of scope: only Master Plan 2025 zoning, GPR and parcel area are available");
    if (has(r.HOMES, rest)) return no("the number and place of homes are not in the Master Plan data: ask for residential land or parcels");
    const signs = text.replace(/[\u2018\u2019'`]/g, "").trim().split(/\s+/).join(" ");
    for (const [p, why] of r.UNREADABLE) if (has(p, named) || (p.includes("=/=") && has(p, signs))) return no(why);
    const label = [...places].sort(longest).map(esc).join("|");
    let kinds = label ? cut(`\\b(?:${label})\\s+(?:planning area|subzone|town|area|district)\\b`, this.digits(body)) : this.digits(body);
    kinds = this.places(kinds, everything)[1];
    if (r.ABOUT_PLACES.some((p) => has(p, kinds))) return no(r.NOT_PLACES);
    if (has(r.BESIDE_USE, named)) return no(r.STATIONS_ONLY);
    const q: Query = { op: "list" };
    let assumed = "";
    if (access) q.access = access;
    const island = has(r.ISLAND, rest);
    const kind = kinds.match(re(r.RANK_KIND));
    let first20 = false;
    let rank = kind && r.RANK.some((p) => has(p, kinds)) ? kind[0] : undefined;
    const usesAsked = has(r.ASKED_USE, named);
    if (!rank && has(`\\b(?:which|what)\\s+(?:\\d+\\s+)?${r.PLACE_ONLY}\\b`, kinds)) return no(r.NOT_PLACES);        // "which subzones are only industrial?"
    if (usesAsked && !has(r.PLACE_ONLY, kinds)) rank = undefined;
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
      const only = stations.filter((s) => places.has(norm(s))).sort(longest)[0];
      if (only) return no(`${title(only)} is only the name of a station here: ask for land around it, such as 'within 400 m of ${title(only)} MRT'`);  // "B1 sites in Ubi"
      const meant = this.meant(rest, everything);
      assumed = `please name a planning area, subzone or MRT station, or add 'in Singapore' (buildings are not in the data by name)${meant ? `. Did you mean ${title(meant)}?` : ""}`;
      if (meant) return no(assumed);
      q.island = true;                                                                                       // if every other word is understood; see step 6
    }
    const used = new Set([pa, st, q.subzone].filter((x) => x !== undefined).map(norm));
    if ([...places].some((p) => !used.has(p))) return no(r.ONE_PLACE);

    const wrong = this.joinedWrongly(this.marked(whole, sz && !places.has(norm(sz)) ? [...places, norm(sz)] : places, st));
    if (wrong) return no(wrong);

    // 3. The plot ratio
    let left = cut(r.ISLAND, named);
    let g = left.replace(/\b(business |b)([12])\b/g, (_, b: string, d: string) => b + "ij"[Number(d) - 1]);
    let m = g.match(re(r.GPR_IS));
    if (m && m[1] === "of" && /\bthe\s+$/.test(g.slice(0, m.index!)) && /^\s+(?:[a-z]+\s+){0,3}(?:parcels|plots|sites)\b/.test(g.slice(m.index! + m[0].length))) m = null;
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
    if (askedGpr && !has(`\\b(?:parcels?|plots?|sites?)\\b|\\b${r.USE}`, cut(`\\b${r.GPR}\\b`, g))) return no(assumed || `${r.ONE_LIMIT}, or ask for the 'highest plot ratio'`);
    if (askedGpr && !q.gpr && has(r.HAS_GPR, g)) return no(r.ONE_LIMIT);                                      // "plots that have a plot ratio"
    const clean = cut(`(?:${r.CMP_WORDS}|\\b(?:within|up to|no more than|no further than))?\\s*${r.DISTANCE}`, g);
    if (has(r.COMPARED, clean) || has(`${r.CMP_WORDS}\\s*${r.NUM}`, clean)) return no("a comparison was not understood: say 'GPR above 3' or 'more than 800 m from an MRT station', and ask about one place at a time");

    // 4. Land use: longest phrases first, each span used once
    const codes = new Set<string>(), odd: string[] = [];
    let spans = 0, part: [string, string[]] | undefined;
    rest = left;
    for (const [phrase, list] of r.PHRASES) {
      const p = `\\b${esc(phrase)}(?:s|es)?\\b`;
      if (!has(p, rest)) continue;
      rest = cut(p, rest);
      if (list.length) { list.forEach((c) => codes.add(c)); spans++; if (r.PART_OF_A_ZONE.includes(phrase)) part = [phrase, list]; } else odd.push(phrase);
    }
    if (codes.size) q.land_use = [...codes].sort();
    if ((spans > 1 && has(r.BOTH_SIDES, rank ? cut("\\bcompared?\\b", rest) : rest)) || /\bhow (?:much|many)\b.*\bhow (?:much|many)\b/.test(rest)) return no(r.ONE_USE);
    if (spans > 1 && /\bor\b/.test(rest) && /\b(?:largest|biggest|larger|bigger|most|more)\b/.test(rest)) return no(r.ONE_USE);
    if (spans > 1 && q.gpr && (rest.match(/\b(?:parcels?|plots?|sites?)\b/g) ?? []).length > 1) return no(r.ONE_USE);
    if (has(r.ORDINAL, rest)) return no("only the first ones can be shown: ask for the top 5, for example");

    if ((codes.size !== 1 || !codes.has("ROAD") || q.gpr) && [...places].some((p) => has(`\\b${esc(p)}\\s+(?:road|street|avenue)\\b`, body))) return no(r.BUILDINGS);

    // 5. What to do
    const nums = cut("\\b(?:master plan\\s+)?2025\\b", cut(r.DISTANCE, g)), top = nums.match(/\btop\s+(\d+)\b/);
    const many = /\b(how many|number of|count|no\.? of)\b/.test(rest), much = /\b(how much|total|area of|area for|land area|land size|how big|size of|what size|sum of|sum up|amount of)\b/.test(rest), units = /\b(sqm|m2|ha|hectares?)\b/.test(rest);
    if (rank) {
      if (usesAsked || /\b(mix|composition|breakdown|split)\b/.test(rest)) return no("one place at a time for a land use mix: name a planning area, a subzone or a station");
      if (/\b(?:less|fewer)\b/.test(rest)) return no("only 'most', 'largest' and 'highest GPR' are supported");
      const compared = new Set((kinds.match(re(`\\b${r.PLACE_ONLY}\\b`, "g")) ?? []).map((k) => k.replace(/s+$/, "")));
      if (has(`\\btop\\s+\\d+\\s+(?!${r.PLACE_KIND})(?:[a-z&]+\\s+){0,4}(?:in|per|for|of|by)\\s+(?:each|every)?\\s*${r.PLACE_ONLY}\\b`, left) || (compared.size > 1 && /\b(?:each|every|per)\b/.test(rest))) return no("a list for each place is not supported: name one planning area or subzone");
      const order = left.match(/\b(?:most|largest|biggest|highest|ranked|by|for)\b/);
      let word = order?.[0] ?? "", after = order ? left.slice(order.index! + order[0].length) : left;
      const by = left.match(re(`\\bby\\s+(?!${r.PLACE_ONLY})(.*)`));
      if (by && word !== "most") { word = "by"; after = by[1]; } else if (["by", "for", "ranked"].includes(word)) after = left;
      after = cut(`\\b${r.PLACE_ONLY}\\b`, after);
      const sized = /\b(land|area|space|size|ha|hectares?|sqm|zoned|zoning)\b/.test(after), counted = /\b(parcels|plots|sites|number)\b/.test(after);
      const first = /^\s*(?:the\s+|total\s+|amount of\s+|number of\s+)*(land|area|space|ha|hectares?|sqm)\b(?!\s+(?:parcels|plots|sites|uses?)\b)/.test(after);
      if (["largest", "biggest"].includes(word) && (/^\s*(?:(?:single|land|piece of)\s+)*(?:parcel|plot|site)\b/.test(after) || /\bin (?:one|a single|1) (?:parcel|plot|site|piece)\b/.test(after))) return no("the largest single parcel of each place is not supported: ask for 'the largest parcel in Singapore'");
      const thing = after.match(re(`^\\s*(?:the\\s+)?(${r.USE})`))?.[1], mass = !!thing && !thing.endsWith("s") && !thing.startsWith("places");
      let measure: "area" | "count";
      if (["largest", "biggest", "highest"].includes(word)) {
        if (/^\s*(?:total\s+)?number\b/.test(after) && !first) measure = "count";
        else if ((sized && !counted) || first || !(codes.size || counted)) measure = "area";
        else return no("this can mean one large parcel or much land: ask for 'the largest park in Singapore', or which planning area has 'the most park land'");
      } else if (word === "most" || (word === "by" && by)) measure = first || (!counted && (sized || (word === "most" && mass))) ? "area" : "count";
      else measure = many || (counted && !first && !units) ? "count" : sized || much || units ? "area" : "count";
      Object.assign(q, { op: "rank", by: rank.includes("subzone") ? "subzone" : "planning_area", measure });
      const rows = nums.match(re(`(?<![\\d.])\\b(\\d+)\\s+(?:of\\s+(?:its|the|all)\\s+)*${r.PLACE_KIND}\\b`)) ?? top;
      if (rows) q.limit = Number(rows[1]);
      else if (/\bsingle (?:one|1|planning area|subzone)\b/.test(rest)) q.limit = 1;
    } else if (usesAsked || /\b(breakdown|break down|mix|composition|split|divided|distribution|by land use|by zoning|(?:what|which) land uses)\b|^\W*(?:the\s+|show\s+)*land ?uses?\b/.test(rest)) {
      if (byGpr || (!usesAsked && /\bby\s+(?:size|area|plot|parcel|year|owner)\b/.test(rest) && !/\bby (?:land use|zoning|zone|use)\b/.test(left))) return no("a breakdown is by land use only");
      if (/\b(?:largest|biggest|top \d+)\b.*\b(?:parcels?|plots?|sites?)\b/.test(left)) return no("a question about the largest ones alone is not supported: ask for a list of them, which shows land use and plot ratio");
      if (codes.size === 1 && !usesAsked) return no("with one land use there is nothing to split: ask for its total, or which planning area has the most of it");
      q.op = "breakdown";
    } else {
      const rows = top ?? nums.match(/(?<![\d.])\b(\d+)\s+(?:largest|biggest|highest|parcels|sites|plots|with the (?:largest|biggest|highest))\b/) ?? nums.match(/\b(?:first|largest|biggest)\s+(\d+)\b/)
        ?? nums.match(/(?<![\d.])\b(\d+)\s+(?:[a-z&]+\s+){1,3}?(?:parcels|plots|sites)\b/);
      const sort = byGpr ? "gpr_desc" : has(r.BY_AREA, left) || top ? "area_desc" : undefined;
      const one = has(r.ONE_LARGEST, left) || has(`\\bwhich\\s+(?:(?:${r.USE}|single)\\s+)*(?:parcel|plot|site)\\b`, left)
        || r.PHRASES.some(([p]) => has(`\\b(?:largest|biggest)\\s+(?:single\\s+)?${esc(p)}\\b(?!\\s+(?:parcels|plots|sites|land|area))`, left));
      const listed = /^\W*(?:please\s+)?(?:list|show|which)\b/.test(rest) && /\b(?:parcels|plots|sites)\b/.test(rest)
        || has(`\\b(?:each|every)\\s+(?:${r.USE}|parcel|plot|site)`, left);
      if ((left.match(/\b(?:largest|biggest|highest)\b/g) ?? []).length > 1) return no("one question at a time: ask for the largest or for the highest plot ratio");
      if (sort && (units || much) && /\b(?:total|sum|combined|altogether)\b/.test(rest)) return no("a total of the largest ones is not supported: ask for a list of them, or for the total of all");
      if ((sort && (one || rows || !(units || much || many))) || (listed && (!much || /\b(?:each|every)\b/.test(rest)))) {
        if (sort) q.sort = sort;
        if (rows) q.limit = Number(rows[1]);
        else if ((one && (units || much)) || (q.island && sort && !/\b(parcels|plots|sites|parks|hotels|schools)\b/.test(nums))) q.limit = 1;
      } else if (units || (much && !many) || (many && /\btotal (?:land )?area\b/.test(rest))) q.op = "total_area";
      else if (many) q.op = "count";
      else if (rows) q.limit = Number(rows[1]);
      first20 = q.op === "list" && !!q.island && q.limit === undefined && (!!sort || !!assumed);
      if (first20) { q.sort ??= "area_desc"; q.limit = 20; }                                                   // "the biggest white sites in Singapore"
    }
    const checked = this.checked(q);
    if (checked.op === "refuse") return no(checked.reason!);

    // 6. What is left over
    const usedBy = new Set([checked.op, checked.sort ?? "", checked.gpr ? "gpr" : "", checked.near ? "near" : "", askedGpr && checked.op === "list" ? "gpr" : ""].flatMap((k) => r.USED_BY[k] ?? []));
    const numbers = new Set([checked.gpr?.value, checked.near?.radius_m, checked.limit, top && checked.op === "breakdown" ? Number(top[1]) : undefined]);
    let restText = (st ? rest.replace(re(r.DISTANCE, "g"), (...a: string[]) => `${Number((Number(a[1]) * (a[2].startsWith("k") ? 1000 : 1)).toPrecision(6))} `) : rest).trim().split(/\s+/).join(" ");
    const unread = [...odd, ...new Set(restText.match(/\d+(?:\.\d+)?(?![\p{L}\p{N}])|[\p{L}\p{N}]+|[<>=+!~^\u2191\u2193\u2260\u00b1*]+/gu) ?? [])]
      .filter((w) => !(w === "1" && !/(?<![\w.])1(?![\w.])/.test(n)))                                       // "which one"
      .filter((w) => !(/^\d+(?:\.\d+)?$/.test(w) && w !== "2025" ? numbers.has(Number(w)) : this.harmless.has(w) || r.TODAY.includes(w) || usedBy.has(w) || (w === "big" && /\bhow big\b/.test(rest))));

    if (assumed && (unread.length || !(codes.size || access))) return no(assumed);                              // "what is the plot ratio of Plaza Singapura?"
    restText += odd.map((w) => ` ${w} land`).join("");
    if (!codes.size) for (const w of unread) {
      if (/^\p{L}/u.test(w) && has(`\\b${esc(w)}\\s+(?:land|sites?|plots?|parcels?|zones?|space)\\b|\\bland for ${esc(w)}\\b|\\bhow (?:much|many) ${esc(w)}\\b`, restText)) return no(`'${w}' is not a land use that the plan names: ask for example for residential, commercial, industrial, park or school land`);
    }

    // 7. What a careful reader should know
    const notes = slips.map(([a, b]) => `Read '${a}' as '${b}'.`);
    if (assumed) notes.push("No place was named, so this is about all of Singapore.");
    if (first20) notes.push(checked.sort === "area_desc" ? "The 20 largest are listed. For the number of all, ask 'how many'." : "The first 20 are listed.");
    if (/^\W*(?:and\b|what about\b|how about\b|ok(?:ay)? now\b)/.test(n)) notes.push("Each question is read on its own: the one before is not kept.");
    if (st && (!has(`\\b${r.RAIL}\\b`, body) || (!span && !has(r.CLOSE_TO, n) && !/\bat\b/.test(n))))
      notes.push(`Read as ${Number(checked.near!.radius_m.toPrecision(6))} m around ${title(st)} station.${areas.some((a) => norm(a) === norm(st)) ? ` For the whole planning area ask 'in ${title(st)}'.` : ""}`);
    const mrt = /\bmrts?\b/.test(said), lrt = /\blrts?\b/.test(said);
    if (mrt !== lrt && (lrt || (pa && r.LRT_TOWNS.includes(pa)) || checked.subzone || checked.island)) notes.push("MRT and LRT stations are counted together.");
    if (rank && /\bdistricts?\b/.test(kinds)) notes.push("Read as planning areas, not as postal districts.");
    if (st === "MARINA SOUTH" || (access && [pa, sz].includes("MARINA SOUTH"))) notes.push("Marina South station is in the data but is not open yet.");
    if (part) notes.push(`'${part[0]}' is not a zone of its own: this counts all land zoned ${part[1].map((c) => c.charAt(0) + c.slice(1).toLowerCase()).join(" or ")}.`);
    if (r.TODAY.some((w) => has(`\\b${w}\\b`, rest))) notes.push("This is what the plan allows, not what stands there today.");
    if (spans > 1 && checked.gpr) notes.push("The plot ratio limit is applied to all the land uses.");
    if (checked.subzone && has(`\\b(?:on|along)\\s+(?:the\\s+)?${esc(norm(checked.subzone))}\\b`, body)) notes.push(`Read as the subzone ${title(checked.subzone)}, not as a street.`);
    if (rank && spans > 1) notes.push("The land uses are counted together.");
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
