/** Names, colours and sentences. */
import type { Answer } from "./engine.ts";
import type { Query } from "./query.ts";

/** Colours follow the habit of the printed plan: homes orange, business purple, commerce blue, parks green. */
const GROUPS: [string, string, string[]][] = [
  ["Homes", "#f4b57c", ["RESIDENTIAL", "RESIDENTIAL / INSTITUTION"]],
  ["Homes with shops", "#d9804f", ["RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY", "COMMERCIAL & RESIDENTIAL"]],
  ["Commerce", "#3f7fd1", ["COMMERCIAL", "COMMERCIAL / INSTITUTION"]],
  ["Hotel", "#1b4b91", ["HOTEL"]],
  ["White site (mixed use, open)", "#e9f1ff", ["WHITE", "BUSINESS 1 - WHITE", "BUSINESS 2 - WHITE", "BUSINESS PARK - WHITE"]],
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
  const reach = q.access ? `${gpr ? "," : ""} ${q.access.cmp === "within" ? "within" : "more than"} ${metres(q.access.distance_m)} ${q.access.cmp === "within" ? "of" : "from"} a station` : "";
  return kinds + gpr + reach;
}
function where(q: Query) {
  if (q.island) return "in Singapore";
  const near = q.near ? `within ${metres(q.near.radius_m)} of ${placeName(q.near.station)} station` : "";
  const area = q.subzone ? `in the ${placeName(q.subzone.replace(/ SUBZONE$/, ""))} subzone` : q.planning_area ? `in ${placeName(q.planning_area)}` : "";
  return [near, area].filter(Boolean).join(", ");
}

/** The answer as [plain, strong, plain] parts of one sentence. */
export function sentence(a: Answer): [string, string, string] {
  const q = a.query, n = whole(a.parcels), one = a.parcels === 1;
  if (q.op === "refuse") return ["", "I cannot answer that.", ""];
  if (q.op === "rank") {
    const g = a.groups!, kind = q.by === "subzone" ? "subzone" : "planning area", scope = q.planning_area ? ` in ${placeName(q.planning_area)}` : "";
    if (!g.length) return ["No ", kind, `${scope} has ${what(q, "parcels")}.`];
    return ["", placeName(g[0].name), ` is the ${kind}${scope} with the most ${q.measure === "count" ? `${what(q, "parcels")}: ${whole(g[0].parcels)}` : `${what(q, "land")}: ${ha(g[0].m2)} ha`}.`];
  }
  if (!a.parcels) return ["There are ", "no", ` ${what(q, "parcels")} ${where(q)}.`];
  if (q.op === "count") return ["There ", `${one ? "is" : "are"} ${n}`, ` ${what(q, one ? "parcel" : "parcels")} ${where(q)}.`];
  if (q.op === "total_area") return ["There are ", `${ha(a.m2)} ha`, ` of ${what(q, "land")} ${where(q)}, in ${n} ${one ? "parcel" : "parcels"}.`];
  if (q.op === "breakdown") return ["The ", `${ha(a.m2)} ha`, ` of ${what(q, "land")} ${where(q)} have ${a.groups!.length} kinds of use.`];
  const order = q.sort === "area_desc" ? "largest " : "", top = q.limit !== undefined && a.parcels >= q.limit;
  if (top && one) return ["This is the ", `${order || "first "}${what(q, "parcel")}`, ` ${where(q)}.`];
  return [top ? "These are the " : "There are ", n, ` ${top ? order : ""}${what(q, one ? "parcel" : "parcels")} ${where(q)}${q.sort === "gpr_desc" ? ", highest plot ratio first" : ""}.`];
}
