/** Names, colours and sentences. */
import type { Answer } from "./engine.ts";
import type { Query } from "./query.ts";

/** Colours follow the habit of the printed plan: homes orange, business purple, commerce blue, parks green. */
const GROUPS: [string, string, string[]][] = [
  ["Homes", "#f4b57c", ["RESIDENTIAL", "RESIDENTIAL / INSTITUTION"]],
  ["Homes with shops", "#d9804f", ["RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY", "COMMERCIAL & RESIDENTIAL"]],
  ["Commerce", "#3f7fd1", ["COMMERCIAL", "COMMERCIAL / INSTITUTION"]],
  ["Hotel", "#1b4b91", ["HOTEL"]],
  ["White site (mixed use, open)", "#f59ac1", ["WHITE", "BUSINESS 1 - WHITE", "BUSINESS 2 - WHITE", "BUSINESS PARK - WHITE"]],
  ["Business 1 and business park", "#cfa3dc", ["BUSINESS 1", "BUSINESS PARK"]],
  ["Business 2", "#8b55a5", ["BUSINESS 2"]],
  ["Schools, health, community, worship", "#e4606b", ["CIVIC & COMMUNITY INSTITUTION", "EDUCATIONAL INSTITUTION", "HEALTH & MEDICAL CARE", "PLACE OF WORSHIP"]],
  ["Park", "#4f9d55", ["PARK"]],
  ["Open space, sports, beach", "#b4d87f", ["OPEN SPACE", "SPORTS & RECREATION", "BEACH AREA"]],
  ["Road", "#c3c8cd", ["ROAD"]],
  ["Rail, port, airport, utility", "#7d8790", ["MASS RAPID TRANSIT", "LIGHT RAPID TRANSIT", "PORT / AIRPORT", "TRANSPORT FACILITIES", "UTILITY"]],
  ["Water", "#9fd3ec", ["WATERBODY"]],
  ["Reserve site", "#f5eaa0", ["RESERVE SITE"]],
  ["Farm, cemetery, special use", "#b7a88a", ["AGRICULTURE", "CEMETERY", "SPECIAL USE"]],
];
const byCode = new Map(GROUPS.flatMap(([name, colour, codes]) => codes.map((c) => [c, { name, colour }] as const)));
export const groupOf = (code: string) => byCode.get(code) ?? { name: "Other", colour: "#999" };

const SMALL = new Set(["with", "at", "and"]);
/** "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY" to "Residential with commercial at 1st storey", "ANG MO KIO" to "Ang Mo Kio". */
export const codeName = (c: string) => c.charAt(0) + c.slice(1).toLowerCase();
export const placeName = (p: string) => p.toLowerCase().replace(/[^\s(-]+/g, (w) => (SMALL.has(w) ? w : w.charAt(0).toUpperCase() + w.slice(1)));
export const whole = (v: number) => Math.round(v).toLocaleString("en-SG");
export const ha = (m2: number) => { const h = m2 / 1e4; return h.toLocaleString("en-SG", { maximumFractionDigits: h >= 100 ? 0 : h >= 10 ? 1 : 2 }); };
export const metres = (d: number) => (d >= 1000 && d % 100 === 0 ? `${d / 1000} km` : `${d} m`);
const and = (x: string[]) => (x.length < 2 ? x.join("") : `${x.slice(0, -1).join(", ")} and ${x[x.length - 1]}`);

const CMP = { ">": "above", ">=": "of at least", "<": "below", "<=": "of at most", "=": "of exactly" };
/** What was asked for, without the place: "residential parcels with a plot ratio of at least 2.8". */
function what(q: Query, noun: string) {
  const kinds = q.land_use ? (q.land_use.length > 4 ? `${noun} of ${q.land_use.length} kinds` : `${and(q.land_use.map((c) => codeName(c).toLowerCase()))} ${noun}`) : noun;
  const gpr = q.gpr ? ` with a plot ratio ${CMP[q.gpr.cmp]} ${q.gpr.value}` : "";
  const near = q.access?.cmp === "within", far = q.access && metres(q.access.distance_m);
  const way = q.access?.by === "walk" ? `${/^(8|11 |18 |11\.|18\.)/.test(far as string) ? "an" : "a"} ${far} walk` : far;
  const reach = !q.access ? "" : `${gpr ? "," : ""} ${near ? "within" : "more than"} ${way} ${near ? "of" : "from"} an MRT or LRT station`;
  return kinds + gpr + reach;
}
function where(q: Query) {
  if (q.island) return "in Singapore";
  const near = q.near ? `within ${metres(q.near.radius_m)} of ${placeName(q.near.station)} station` : "";
  const area = q.subzone ? `in the ${placeName(q.subzone.replace(/ SUBZONE$/, ""))} subzone` : q.planning_area ? `in ${placeName(q.planning_area)}` : "";
  return [near, area].filter(Boolean).join(", ");
}

export const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const count = (n: number, one: string, many = `${one}s`) => `${whole(n)} ${n === 1 ? one : many}`;
/** Hectares, and square kilometres for large areas. */
const land = (m2: number) => (m2 >= 1e7 ? `${ha(m2)} ha (${(m2 / 1e6).toLocaleString("en-SG", { maximumFractionDigits: m2 >= 1e8 ? 0 : 1 })} km\u00b2)` : `${ha(m2)} ha`);

/** The answer as [plain, strong, plain] parts of one sentence. */
export function sentence(a: Answer): [string, string, string] {
  const q = a.query, n = whole(a.parcels), one = a.parcels === 1, everything = !q.land_use && !q.gpr && !q.access;
  if (q.op === "refuse") return ["", "I cannot answer that.", ""];
  if (q.op === "rank") {
    const g = a.groups!, kind = q.by === "subzone" ? "subzone" : "planning area", scope = q.planning_area ? ` in ${placeName(q.planning_area)}` : "";
    if (!g.length) return ["No ", kind, `${scope} has ${what(q, "parcels")}.`];
    if (everything && q.measure === "area") return ["", placeName(g[0].name), ` is the largest ${kind}${scope}: the plan covers ${land(g[0].m2)} there.`];
    if (q.access && q.measure === "area") {
      const near = what({ ...q, land_use: undefined, gpr: undefined }, "").trim(), { access, ...rest } = q;
      return ["", placeName(g[0].name), ` is the ${kind}${scope} with the most ${what(rest, "land")} in parcels that ${access.cmp === "within" ? "reach" : "lie wholly"} ${near}: ${land(g[0].m2)}.`];
    }
    return ["", placeName(g[0].name), ` is the ${kind}${scope} with the most ${q.measure === "count" ? `${what(q, "parcels")}: ${whole(g[0].parcels)}` : `${what(q, "land")}: ${land(g[0].m2)}`}.`];
  }
  if (!a.parcels) return ["There are ", "no", ` ${what(q, "parcels")} ${where(q)}.`];
  if (q.op === "count") return ["There ", `${one ? "is" : "are"} ${n}`, ` ${what(q, one ? "parcel" : "parcels")} ${where(q)}.`];
  if (q.op === "total_area" || q.op === "breakdown") {
    if (q.access) {                                                          // whole parcels: say so in the sentence itself
      const kinds = q.op === "breakdown" ? `, with ${count(a.groups!.length, "kind")} of use` : "";
      const { access, ...rest } = q, near = what({ ...q, land_use: undefined, gpr: undefined }, "").trim();
      return ["There are ", land(a.m2), ` of ${what(rest, "land")} ${where(q)} in ${count(a.parcels, "parcel")} ${access.cmp === "within" ? `that ${one ? "reaches" : "reach"} ${near}` : `that ${one ? "lies" : "lie"} wholly ${near}`}${kinds}.`];
    }
    const kinds = q.op === "breakdown" ? `, with ${count(a.groups!.length, "kind")} of use` : `, in ${count(a.parcels, "parcel")}`;
    if (everything) return [`${upper(where(q))}, the plan covers `, land(a.m2), `, water and reserve sites included${kinds}.`];
    return ["There are ", land(a.m2), ` of ${what(q, "land")} ${where(q)}${kinds}.`];
  }
  const all = a.total!, asked = q.limit, of = `${what(q, all === 1 ? "parcel" : "parcels")} ${where(q)}`;
  if (asked === undefined || all < asked) return [`There ${all === 1 ? "is" : "are"}${asked === undefined ? "" : " only"} `, whole(all), ` ${of}${q.sort === "gpr_desc" ? ", highest plot ratio first" : q.sort === "area_desc" ? (q.near ? ", most land inside the circle first" : ", largest first") : ""}.`];
  if (q.sort === "gpr_desc" && a.best) return [`The highest plot ratio of ${all === 1 ? "the" : `the ${whole(all)}`} ${of} is `, a.best.gpr, `, on ${count(a.best.tied, "parcel")}${asked > 1 ? `. These are the first ${asked}` : ""}.`];
  if (q.sort === "area_desc" && q.near) return asked === 1 ? [`Of the ${whole(all)} ${of}, the one with the most land inside the circle has `, land(a.rows[0].m2), " there."] : [`Of the ${whole(all)} ${of}, these `, String(asked), " have the most land inside the circle."];
  if (q.sort === "area_desc") return asked === 1 ? [`The largest of the ${whole(all)} ${of} has `, land(a.rows[0].m2), "."] : ["These are the ", `${asked} largest`, ` of the ${whole(all)} ${of}.`];
  return ["Here " + (asked === 1 ? "is " : "are "), `${asked} of the ${whole(all)}`, ` ${of}, in the order of their numbers.`];
}
