import { Plan, type Answer, type Load } from "./engine.ts";
import { AnswerMap } from "./map.ts";
import { toSql, type Cmp, type Query } from "./query.ts";
import { Reader } from "./reader.ts";
import { codeName, groupOf, ha, metres, placeName, sentence, upper, whole } from "./words.ts";

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
type Child = Node | string | false | undefined | null;
function el<K extends keyof HTMLElementTagNameMap>(tag: K, props: Partial<HTMLElementTagNameMap[K]> & { data?: Record<string, string> } = {}, ...kids: Child[]): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag), { data, ...rest } = props;
  Object.assign(e, rest);
  if (data) Object.assign(e.dataset, data);
  e.append(...kids.filter((k): k is Node | string => !!k));
  return e;
}

const load: Load = async (path) => {
  const r = await fetch(`data/${path}`);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
};
const EXAMPLES: [string, string][] = [
  ["Around a station", "What is the land use mix within 800 m of Woodlands MRT?"], ["Far from the MRT", "Which planning areas have the most residential land more than a 10-minute walk from a station?"],
  ["Industry", "Which planning area has the most Business 2 land?"], ["High plot ratio", "Residential parcels in Queenstown with GPR of at least 4"],
  ["Largest sites", "20 largest white sites in Singapore"], ["Parks", "Which subzone in Bedok has the most parks?"],
];

let plan: Plan, reader: Reader, map: AnswerMap | undefined, last: Answer | undefined, turn = 0, lastAsked = "";

function say(answer: Child[], more: Child[] = []) { $("answer").replaceChildren(...answer.filter((x): x is Node => !!x)); $("result").replaceChildren(...more.filter((x): x is Node => !!x)); }

async function ask(question: string, push = true) {
  $<HTMLInputElement>("question").value = question;
  if (!question.trim()) return;
  go(`#q=${encodeURIComponent(question)}`, push);
  const { query, unread, notes } = reader.read(question);
  await run(query, { question, unread, notes });
}

/** The address of a question, kept so that the tab "Ask" comes back to it. */
function go(hash: string, push: boolean) {
  lastAsked = hash;
  if (push) history.pushState(null, "", hash);
}
const sayNote = (text: string) => el("p", { className: "note", textContent: text });

async function run(q: Query, from: { question?: string; unread?: string[]; notes?: string[]; changed?: string } = {}) {
  const mine = ++turn;
  const busy = (on: boolean) => { for (const id of ["answer", "result"]) $(id).setAttribute("aria-busy", String(on)); };
  busy(true);
  let a: Answer;
  try { a = await plan.run(q); } catch {
    busy(false);
    if (mine === turn) {                                                     // nothing of the last answer may stay under the new question
      last = undefined;
      say([sayNote("The data could not be loaded. Check your connection and ask again.")]);
      $("reading").hidden = true;
      $("how").replaceChildren();
      map?.clear();
    }
    return;
  }
  if (mine !== turn) return;
  busy(false);
  last = a;
  const [before, strong, after] = sentence(a), refused = q.op === "refuse";
  const reason = (q.reason ?? "").replace(/^./, (c) => c.toUpperCase());
  const homes = !!q.land_use?.length && q.land_use.every((c) => HOMES.includes(c));
  const parcels = !refused && a.parcels > 0 && (q.op === "count" || q.op === "list" || q.measure === "count");
  say([
    el("p", { className: "print" }, el("b", { textContent: "Question: " }), from.question ?? "changed by hand, see \u201cHow I read it\u201d"),
    !refused && !!from.unread?.length && el("p", { className: "note" }, "I did not understand ", el("b", { textContent: from.unread.join(", ") }), ". The answer below leaves it out."),
    el("p", { className: "big" }, before, el("b", { textContent: strong }), after),
    refused && sayNote(/[.?]$/.test(reason) ? reason : `${reason}.`),
    from.changed && sayNote(from.changed),
    ...[...(from.notes ?? []), ...a.notes].map(sayNote),
    !refused && !!q.access && a.parcels > 0 && el("p", { className: "small", textContent: q.access!.cmp === "within"
      ? "A parcel counts as a whole when its nearest edge is within the distance, so this includes land that is further away." + (homes && q.access!.distance_m === 800 ? " The area brief and \u201cNear or far?\u201d count the land itself and give lower figures." : "")
      : "A parcel counts only when all of it is further away than the distance. Land in parcels that are partly nearer is left out, so the total is on the low side." }),
    parcels && el("p", { className: "small", textContent: "A parcel is one piece of land on the plan. A hotel, school or park can have several." }),
  ], refused ? [] : [await details(a)]);
  if (mine !== turn) return;
  fields(q);
  how(a);
  await showMap(a);
}

async function showMap(a: Answer) {
  try { await map!.show(a); } catch { map!.clear(); await Promise.resolve(); $("legend").textContent = "The map could not be loaded. The answer and the table do not need it."; }
}

function table(head: string[], rows: (string | number)[][], right: number[]) {
  const cls = (i: number) => (right.includes(i) ? "n" : "");
  return el("div", { className: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...head.map((h, i) => el("th", { textContent: h, className: cls(i), scope: "col" })))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((c, i) => el("td", { textContent: String(c), className: cls(i) })))))));
}

const SHOWN = 12, HOMES = ["RESIDENTIAL", "RESIDENTIAL / INSTITUTION", "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY", "COMMERCIAL & RESIDENTIAL"];
async function details(a: Answer): Promise<Node | undefined> {
  const q = a.query;
  if (a.groups) {
    const count = q.measure === "count", value = (g: { parcels: number; m2: number }) => (count ? g.parcels : g.m2), max = Math.max(...a.groups.map(value), 1);
    const bars = (n: number) => el("div", { className: "bars" }, ...a.groups!.slice(0, n).map((g) => {
      const i = el("i");
      i.style.width = `${(100 * value(g)) / max}%`;
      i.style.background = q.op === "breakdown" ? groupOf(g.name).colour : "#115e59";
      return el("div", { className: "bar" }, el("span", { textContent: q.op === "breakdown" ? codeName(g.name) : placeName(g.name) }), el("span", { textContent: count ? `${whole(g.parcels)} parcels, ${ha(g.m2)} ha` : `${ha(g.m2)} ha, ${whole(g.parcels)} ${g.parcels === 1 ? "parcel" : "parcels"}` }), i);
    }));
    const box = el("div", {}, bars(SHOWN));
    if (a.groups.length > SHOWN) {
      const more = el("button", { type: "button", textContent: `Show all ${a.groups.length}` });
      more.onclick = () => box.replaceChildren(bars(a.groups!.length));
      box.append(el("div", { className: "tools" }, more));
    }
    return box;
  }
  if (!a.rows.length || q.op === "count" || q.op === "total_area") return;
  const pins = a.rows.length <= 60 && (q.island || q.sort);
  const row = async (r: Answer["rows"][number], i: number) => { const p = await plan.parcel(r.parcel); return [...(pins ? [i + 1] : []), p.id, codeName(p.code), p.gpr || "\u2013", placeName(p.subzone) || "\u2013", whole(r.m2)]; };
  const head = [...(pins ? ["No."] : []), "Parcel", "Land use", "Plot ratio", "Subzone", q.near ? "m\u00b2 in the circle" : "m\u00b2"];
  const box = el("div", {}, table(head, await Promise.all(a.rows.slice(0, SHOWN).map(row)), [head.length - 1]));
  if (a.rows.length > SHOWN) {
    box.append(el("p", { className: "print", textContent: `${SHOWN} of ${whole(a.rows.length)} rows shown.` }));
    const n = Math.min(a.rows.length, 500), more = el("button", { type: "button", textContent: a.rows.length > 500 ? "Show the first 500" : `Show all ${n}` });
    more.onclick = async () => box.replaceChildren(table(head, await Promise.all(a.rows.slice(0, n).map(row)), [head.length - 1]));
    box.append(el("div", { className: "tools" }, more));
  }
  return box;
}

const OPS: [string, string][] = [["list", "List the parcels"], ["count", "Count the parcels"], ["total_area", "Add up the land"], ["breakdown", "Split by land use"],
  ["rank planning_area area", "Compare planning areas by land"], ["rank planning_area count", "Compare planning areas by parcels"], ["rank subzone area", "Compare subzones by land"], ["rank subzone count", "Compare subzones by parcels"]];
const ISLAND = "All of Singapore";
let placeOf: Map<string, Pick<Query, "planning_area" | "subzone" | "island"> & { station?: string }>;

/** What the tool understood, as fields that can be changed. A change runs at once; no text is read again. */
function fields(q: Query) {
  const box = $("reading");
  box.hidden = q.op === "refuse";
  if (box.hidden) return;
  const was = document.activeElement as HTMLInputElement | null, focus = was && box.contains(was) ? { label: was.ariaLabel, tag: was.tagName === "SUMMARY" ? (was.closest(".fields") ? ".fields summary" : "summary") : "", code: was.type === "checkbox" ? was.value : "", scroll: box.querySelector(".codes")?.scrollTop ?? 0 } : undefined;
  const pick = (options: [string, string][], value: string, label: string) => { const s = el("select", { ariaLabel: label }, ...options.map(([v, t]) => el("option", { value: v, textContent: t }))); s.value = value; return s; };
  const number = (v: number | undefined, label: string, max: number, step = 1) => el("input", { type: "number", value: v === undefined ? "" : String(v), ariaLabel: label, min: "0", max: String(max), step: String(step) });
  const op = pick(OPS, q.op === "rank" ? `rank ${q.by} ${q.measure}` : q.op, "What to do");
  const name = q.near ? `${placeName(q.near.station)} (station)` : q.subzone ? `${placeName(q.subzone)} (subzone)` : q.planning_area ? `${placeName(q.planning_area)} (planning area)` : ISLAND;
  const inside = q.near && (q.subzone ?? q.planning_area);                                              // "within 800 m of Marymount MRT, in Bishan"
  const place = el("input", { value: name, ariaLabel: "Where", spellcheck: false });
  place.setAttribute("list", "places");
  const codes = plan.index.codes.map((c) => el("label", {}, el("input", { type: "checkbox", value: c, checked: q.land_use?.includes(c) ?? false }), codeName(c)));
  const uses = el("details", {}, el("summary", { textContent: q.land_use ? q.land_use.map(codeName).join(", ") : "Any land use" }), el("div", { className: "codes" }, ...codes));
  const cmp = pick([["", "any"], [">=", "at least"], [">", "above"], ["<=", "at most"], ["<", "below"], ["=", "exactly"]], q.gpr?.cmp ?? "", "Plot ratio condition"), gpr = number(q.gpr?.value, "Plot ratio", 30, 0.1);
  const reach = pick([["", "any distance"], ["within", "at most"], ["beyond", "more than"]], q.access?.cmp ?? "", "Distance condition"), far = number(q.near?.radius_m ?? q.access?.distance_m, "Distance in metres", 5000, 50);
  const way = pick([["", "m, straight line"], ["walk", "m, on foot"]], q.access?.by ?? "", "Straight line or on foot");
  const access = () => ({ cmp: reach.value as "within" | "beyond", distance_m: far.value === "" ? 400 : Number(far.value), ...(way.value === "walk" ? { by: "walk" as const } : {}) });
  const rows = number(q.limit, "Number of rows", 500);
  const wrong = el("p", { className: "note", hidden: true });
  wrong.setAttribute("role", "alert");
  const change = (e: Event) => {
    let changed = "";
    if (e.target === far && far.value && !reach.value && !near) reach.value = "within";      // a number without a condition
    if (e.target === gpr && gpr.value !== "" && !cmp.value) cmp.value = ">=";
    if (e.target === reach && reach.value && !far.value) far.value = "400";
    const p = placeOf.get(place.value.trim().toLowerCase());
    const list = [...uses.querySelectorAll<HTMLInputElement>("input:checked")].map((i) => i.value), [what, by, measure] = op.value.split(" ");
    const next: Query = { op: what as Query["op"] };
    if (!p) { place.setCustomValidity("Pick a place from the list"); place.reportValidity(); return; }
    place.setCustomValidity("");
    const stop = (why: string) => { wrong.textContent = why; wrong.hidden = false; };
    if (p.station && reach.value === "beyond" && what !== "rank") return stop("From one station only the land inside a distance can be shown. Choose \u201cat most\u201d, or another place.");
    if (p.station) next.near = { station: p.station, radius_m: far.value === "" ? 400 : Number(far.value) };
    if (inside && what !== "rank") {
      if (e.target === place) { /* the new place stands alone */ }
      else if (q.subzone) next.subzone = q.subzone; else next.planning_area = q.planning_area;
    }
    if (p.station) { /* placed above */ }
    else { if (p.island) next.island = true; if (p.subzone) next.subzone = p.subzone; if (p.planning_area) next.planning_area = p.planning_area; if (reach.value) next.access = access(); }
    if (what === "rank") {
      next.by = by as Query["by"]; next.measure = measure as Query["measure"];
      if (by === "planning_area" || !next.planning_area) { delete next.near; delete next.subzone; delete next.planning_area; next.island = true; if (p.station && reach.value) next.access = access(); }
      if (!p.island && next.island) changed = `Planning areas are compared for the whole island, so ${place.value.replace(/ \(.*/, "")} was replaced by all of Singapore.`;
      if (by === "subzone" && !p.island && next.island) changed = `Subzones are compared for one planning area or for the whole island, so ${place.value.replace(/ \(.*/, "")} was replaced by all of Singapore.`;
    }
    if (list.length) next.land_use = list;
    if (cmp.value && gpr.value !== "") next.gpr = { cmp: cmp.value as Cmp, value: Number(gpr.value) };
    if (what === "list") { if (q.sort) next.sort = q.sort; if (next.island && !rows.value) { next.limit = 20; next.sort ??= "area_desc"; } }
    if (rows.value && (what === "list" || what === "rank")) next.limit = Number(rows.value);
    const checked = reader.checked(next), lost: string[] = [];
    if (q.near && !checked.near && !checked.access) lost.push(`the ${metres(q.near.radius_m)} around ${placeName(q.near.station)} station`);
    if (q.access && checked.near) lost.push(q.access.by === "walk" ? "the walk (around one station only a circle can be shown)" : "the distance to any station");
    if (q.access && !checked.access && !checked.near && reach.value) lost.push("the distance to a station");
    if (inside && ![checked.planning_area, checked.subzone].includes(inside)) lost.push(`the limit to ${placeName(inside)}`);
    if (lost.length) changed = [changed, `Dropped with this change: ${lost.join(", and ")}.`].filter(Boolean).join(" ");
    if (checked.op === "refuse") return stop(`${upper(checked.reason!)}.`);
    const question = $<HTMLInputElement>("question");
    question.value = "";
    question.placeholder = "Changed below. Type here to ask something new";
    go(`#x=${encodeURIComponent(JSON.stringify(checked))}`, true);
    void run(checked, { changed });
  };
  const near = !!q.near;
  if (near) reach.replaceChildren(el("option", { value: "", textContent: "at most" }));
  const f = el("div", { className: "fields" },
    el("span", { textContent: "Do" }), op, el("span", { textContent: "Where" }), place, el("span", { textContent: "Land use" }), uses,
    el("span", { textContent: "Plot ratio" }), el("div", { className: "pair" }, cmp, gpr),
    el("span", { textContent: "Distance" }), el("div", { className: "pair" }, reach, far, near && el("span", { className: "unit", textContent: "m away" })),
    !near && el("span"), !near && el("div", { className: "pair" }, way, el("span", { className: "unit", textContent: "to a station" })),
    (q.op === "list" || q.op === "rank") && el("span", { textContent: "Rows" }), (q.op === "list" || q.op === "rank") && rows);
  f.append(wrong);
  [op, place, cmp, gpr, reach, far, way, rows].forEach((c) => c.addEventListener("change", change));
  uses.addEventListener("change", change);
  if (openUses) uses.open = true;
  uses.addEventListener("toggle", () => { openUses = uses.open; });
  const said = [OPS.find(([v]) => v === op.value)![1], name, inside && `only the part in ${placeName(inside)}`, q.land_use ? (q.land_use.length > 3 ? `${q.land_use.length} land uses` : q.land_use.map(codeName).join(", ")) : "any land use",
    q.gpr && `plot ratio ${q.gpr.cmp} ${q.gpr.value}`, q.near && `inside ${q.near.radius_m} m`, q.access && `${q.access.cmp === "within" ? "at most" : "more than"} ${q.access.distance_m} m ${q.access.by === "walk" ? "on foot" : "in a straight line"} from a station`, q.limit !== undefined && `${q.limit} rows`].filter(Boolean).join(" \u00b7 ");
  const all = el("details", { open: openFields }, el("summary", {}, el("b", { textContent: "How I read it: " }), said, el("span", { className: "change", textContent: " Change" })), f);
  all.addEventListener("toggle", (e) => { if (e.target === all) openFields = all.open; });
  box.replaceChildren(all);
  if (focus) {
    const back = focus.tag ? box.querySelector<HTMLElement>(focus.tag) : [...box.querySelectorAll<HTMLInputElement>("select, input")].find((c) => (focus.code ? c.value === focus.code : !!focus.label && c.ariaLabel === focus.label));
    const list = box.querySelector(".codes");
    if (list) list.scrollTop = focus.scroll;
    back?.focus({ preventScroll: true });
  }
}
let openUses = false, openFields = false;

function how(a: Answer) {
  const box = $("how");
  if (a.query.op === "refuse") return box.replaceChildren();
  const sql = toSql(a.query);
  const button = (text: string, act: () => void | Promise<void>) => { const b = el("button", { type: "button", textContent: text }); b.onclick = () => void act(); return b; };
  const flash = (b: HTMLButtonElement, text: string) => { const was = b.textContent; b.textContent = text; setTimeout(() => { b.textContent = was; }, 1500); };
  const copy = button("Copy link", async () => { await navigator.clipboard.writeText(location.href); flash(copy, "Copied"); });
  const csv = button("Download table", async () => download(a));
  box.replaceChildren(el("div", { className: "tools" }, csv, copy), el("details", {}, el("summary", { textContent: "Show the evidence" }),
    el("p", { textContent: "The same question in SQL, for PostGIS. The tests run such SQL in a real database and compare it with the Python tool, and compare that tool with this page." }), el("pre", { textContent: sql }),
    el("ul", {}, ...[plan.index.vintage, "Land is measured in SVY21 (EPSG:3414). Plot ratio is the gross plot ratio of the plan; codes such as LND or EVA are not numbers and never meet a plot ratio condition.",
      a.query.near ? "Around a station, only the part of a parcel inside the circle counts. The centre is the middle of the station's exits." : "", a.query.access?.by === "walk" ? "A parcel is measured from its nearest edge and counts as a whole. The walk goes along streets, footpaths and shared paths of OpenStreetMap from that edge to the nearest station exit. Covered walkways that are missing there make the true walk shorter; fences and gates that are missing make it longer. A minute is 80 m." : a.query.access ? "A parcel is measured from its nearest edge and counts as a whole. The distance is a straight line from the edge of the parcel to the nearest exit of an MRT or LRT station. For the walk along streets ask for \"on foot\"." : "",
      "Water and reserve sites are parcels too, so the plan covers more than the land area of Singapore.", "Subzones are those of the Master Plan 2019; no newer layer was found."].filter(Boolean).map((t) => el("li", { textContent: t })))));
}

async function download(a: Answer) {
  const cell = (v: string | number) => (/[",\n]/.test(String(v)) ? `"${String(v).replaceAll('"', '""')}"` : String(v));
  const rows: (string | number)[][] = a.groups ? [[a.query.op === "breakdown" ? "land_use" : a.query.by!, "parcels", a.query.near ? "area_in_circle_m2" : "area_m2"], ...a.groups.map((g) => [g.name, g.parcels, g.m2.toFixed(1)])]
    : [["objectid", "land_use", "gpr", "planning_area", "subzone", a.query.near ? "area_in_circle_m2" : "area_m2", "line_to_nearest_exit_m", "walk_to_nearest_exit_m"], ...(await Promise.all(a.rows.map(async (r) => { const p = await plan.parcel(r.parcel); return [p.id, p.code, p.gpr, p.area, p.subzone, r.m2.toFixed(1), p.line, p.walk === undefined ? "no route found" : p.walk.toFixed(0)]; })))];
  const link = el("a", { href: URL.createObjectURL(new Blob(["\ufeff", rows.map((r) => r.map(cell).join(",")).join("\r\n")], { type: "text/csv" })), download: "ask-the-plan.csv" });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
}

/** One page about one planning area, from the table alone. */
const percent = (v: number) => (v > 0 && v < 0.005 ? "under 1%" : `${Math.round(100 * v)}%`);
type Share = { line: number; walk: number; walk_low: number; walk_high: number };
type Walk = { homes_ha: number; open_ha: number; without_open: Share; within: Record<string, Share>; looks_near: number; looks_near_ha: number; of_that_800_to_1000: number; of_that_line_over_600: number; median_detour: number; areas: (Share & { area: string; ha: number; open: number })[] };
const span = (w: Share) => `${percent(w.walk_low)} to ${percent(w.walk_high)}`;

async function brief(area: string, push = true, jump = false, warning = "") {
  if (push) history.pushState(null, "", `#brief=${encodeURIComponent(area)}`);
  const mine = ++turn;
  if (!$("brief").childElementCount) $("brief").replaceChildren(el("p", { textContent: "Working it out\u2026" }));
  try { await writeBrief(area, mine, jump, warning); } catch {
    if (mine !== turn) return;
    map!.clear();
    $("brief").replaceChildren(sayNote("The data could not be loaded. Check your connection and reload the page."));
  }
}

async function writeBrief(area: string, mine: number, jump: boolean, warning: string) {
  const box = $("brief"), sum = (q: Query) => plan.run(q).then((a) => a.m2);
  const w = (await load<Walk>("walk.json")).areas.find((a) => a.area === area);
  const at = { planning_area: area }, green = ["PARK", "OPEN SPACE"], work = ["BUSINESS 1", "BUSINESS 2", "BUSINESS PARK"];
  const [mix, homes, order] = await Promise.all([plan.run({ op: "breakdown", ...at }), sum({ op: "total_area", ...at, land_use: HOMES }), plan.run({ op: "rank", by: "planning_area", measure: "area", island: true, land_use: HOMES })]);
  if (mine !== turn) return;
  const part = (codes: string[]) => mix.groups!.filter((g) => codes.includes(g.name)).reduce((s, g) => s + g.m2, 0), share = (v: number, of = mix.m2) => percent(of ? v / of : 0);
  const rank = order.groups!.findIndex((g) => g.name === area) + 1, big = mix.groups![0], pick = el("select", { ariaLabel: "Planning area" }, ...plan.index.areas.filter((a) => a.name).map((a) => el("option", { value: a.name, textContent: placeName(a.name) })));
  pick.value = area;
  pick.onchange = () => void brief(pick.value).then(() => $("brief").querySelector("select")?.focus());
  const print = el("button", { type: "button", textContent: "Print or save as PDF" });
  print.onclick = () => window.print();
  const tile = (big_: string, small: string) => el("div", { className: "tile" }, el("b", { textContent: big_ }), el("span", { textContent: small }));
  const info = plan.index.areas.find((a) => a.name === area)!, top = Math.max(...mix.groups!.map((g) => g.m2));
  box.replaceChildren(...(warning ? [sayNote(warning)] : []), el("div", { className: "tools" }, pick, print), el("h2", { textContent: `${placeName(area)} at a glance`, tabIndex: -1 }),
    el("p", {}, `${placeName(area)} is in the ${placeName(info.region)}. The plan covers ${ha(mix.m2)} ha there, water and reserve sites included, in ${whole(mix.parcels)} parcels. The largest use is ${codeName(big.name).toLowerCase()}, ${share(big.m2)} of it.`),
    homes > 0 ? el("p", {}, `${rank ? `It is number ${rank} of ${order.groups!.length} planning areas for land for homes, with or without shops. ` : ""}${percent(w?.line ?? 0)} of that land lies within 800 m of an MRT or LRT station exit in a straight line. Along streets and paths it is about ${percent(w?.walk ?? 0)}${w ? ` (${span(w)}, depending on how people get from inside an estate to a path)` : ""}.${w && w.open >= 0.05 ? ` ${percent(w.open)} of the land for homes has the code SDP in place of a plot ratio, read here as \u201csubject to detailed planning\u201d. Such sites may have no streets on the map yet, so their walk will change.` : ""}`) : el("p", { textContent: "The plan has no land for homes there." }),
    el("div", { className: "tiles" }, tile(`${ha(homes)} ha`, "for homes, with or without shops"), homes > 0 && tile(`about ${percent(w?.walk ?? 0)}`, "of it within a 10-minute walk (800 m) of a station exit"), tile(`${ha(part(green))} ha`, `for parks and open space, ${share(part(green))} of the total`), tile(`${ha(part(work))} ha`, `for industry and business parks, ${share(part(work))}`)),
    homes > 0 && el("p", { className: "small", textContent: "Land for homes is Residential, Residential with commercial at 1st storey, Commercial & residential, and Residential / institution." }) || "",
    el("h3", { textContent: "What the land is for" }), el("div", { className: "bars" }, ...mix.groups!.slice(0, 9).map((g) => { const i = el("i"); i.style.width = `${(100 * g.m2) / top}%`; i.style.background = groupOf(g.name).colour; return el("div", { className: "bar" }, el("span", { textContent: codeName(g.name) }), el("span", { textContent: `${ha(g.m2)} ha, ${share(g.m2)}` }), i); })),
    mix.groups!.length > 9 && el("p", { textContent: `And ${mix.groups!.length - 9} smaller ${mix.groups!.length === 10 ? "use" : "uses"}.` }) || "",
    el("p", { className: "note", textContent: "The plan shows what land may be used for. It does not show homes, people or what is built today." }),
    el("p", { className: "small", textContent: `Stations are those whose exits are in LTA's file of ${plan.index.stationFile}. It has Marina South, which is not open yet. Lines still being built, such as the Jurong Region Line, are not counted. These shares count the land itself; a question under \u201cAsk\u201d counts whole parcels and gives higher figures.` }));
  if (jump) { const h = box.querySelector("h2")!; h.scrollIntoView({ block: "center" }); h.focus({ preventScroll: true }); }
  await showMap(mix);
}

/** The finding: land for homes that looks near a station on the map and is far on foot. */
async function walk() {
  const mine = ++turn, box = $("walk"), pc = (v: number) => `${Math.round(100 * v)}%`;
  let w: Walk;
  try { w = await load<Walk>("walk.json"); } catch { map!.clear(); return box.replaceChildren(sayNote("The figures could not be loaded. Please reload the page.")); }
  if (mine !== turn) return;
  const near = w.within["800"], key = (cls: string, text: string) => el("span", {}, el("i", { className: cls }), text);
  box.replaceChildren(el("h2", { textContent: "Near on the map, far on foot" }),
    el("p", { className: "big" }, "Circles of 800 m around the station exits cover ", el("b", { textContent: pc(near.line) }), " of the land for homes. Along streets and paths, about ", el("b", { textContent: pc(near.walk) }), " is within 800 m."),
    el("p", { textContent: `How people get from inside an estate to the nearest path is not on the map. Depending on how that is counted, the share on foot is ${pc(near.walk_low)} to ${pc(near.walk_high)}.` }),
    el("p", { textContent: `So about ${pc(w.looks_near)} (${pc(near.line - near.walk_high)} to ${pc(near.line - near.walk_low)}) of the land for homes looks near on the map and is not. Most of it (${pc(w.of_that_line_over_600)}) is already more than 600 m away in a straight line, so an ordinary detour is enough. For ${pc(w.of_that_800_to_1000)} of it the walk is no more than 1 km.` }),
    el("p", { textContent: `${whole(w.open_ha)} ha of this land has the code SDP in place of a plot ratio. I read that as \u201csubject to detailed planning\u201d: such sites may have no streets on the map yet. Without them the shares are ${pc(w.without_open.line)} and ${pc(w.without_open.walk)}: the gap is about as wide.` }),
    el("h3", { textContent: "Land for homes within 800 m of a station, by planning area" }), el("p", { className: "keys" }, key("foot", "on foot"), key("", "in a straight line")),
    el("div", { className: "gaps" }, ...w.areas.filter((a) => a.ha >= 200).sort((a, b) => a.walk - a.line - b.walk + b.line).map((a) => {
      const line = el("i"), foot = el("b", { className: "foot" }), straight = el("b");
      line.style.left = pc(a.walk); line.style.width = pc(a.line - a.walk); foot.style.left = pc(a.walk); straight.style.left = pc(a.line);
      const row = el("button", { type: "button", className: "gap", title: `On foot ${span(a)}, depending on how it is counted. Open the brief of ${placeName(a.area)}`, ariaLabel: `${placeName(a.area)}: about ${pc(a.walk)} on foot (${span(a)}), ${pc(a.line)} in a straight line. Open its brief` }, el("span", { textContent: placeName(a.area) }), el("span", { className: "track" }, line, straight, foot), el("span", { className: "n", textContent: `${pc(a.walk)} of ${pc(a.line)}`.replace(" of ", " / ") }));
      row.onclick = () => { view("brief"); void brief(a.area, true, true); };
      return row;
    })),
    el("p", { className: "small", textContent: "Areas with at least 200 ha for homes, measured from points every 20 m on that land. Walks follow OpenStreetMap: ways through estates and covered walkways that are missing there make the true walk shorter, fences and gates that are missing make it longer. Land is not people: a tower and a bungalow count by their land. A question under \u201cAsk\u201d counts whole parcels and gives higher figures." }));
  try { await map!.gaps(new Map(w.areas.filter((a) => a.ha >= 200).map((a) => [a.area, a.line - a.walk]))); } catch { $("legend").textContent = "The map could not be loaded."; }
}

async function tests() {
  type T = { sets: { name: string; n_answerable: number; n_correct: number; n_refusal_items: number; n_refused: number }[]; sql: { n_queries: number; n_same: number }; everyday: { n_answerable: number; n_correct: number; n_refusal_items: number; n_refused: number; n_silent_wrong: number } };
  const box = $("tests");
  let t: T;
  try { t = await load<T>("tests.json"); } catch { return box.replaceChildren(sayNote("The results could not be loaded. Please reload the page.")); }
  box.replaceChildren(el("h2", { textContent: "How good is it?" }),
    el("p", { textContent: "Each set of questions was asked once and scored by a separate program. These are the first results, before any of the mistakes were fixed." }),
    table(["Questions", "Right", "Rightly refused"], t.sets.map((s) => [s.name, `${s.n_correct} of ${s.n_answerable}`, `${s.n_refused} of ${s.n_refusal_items}`]), [1, 2]),
    el("p", { className: "note", textContent: "The unseen sets were written by an AI model that was not allowed to see the program. Planners have not tried the tool yet." }),
    el("p", { textContent: `Shortly before the last changes to this page, the tool was asked ${t.everyday.n_answerable + t.everyday.n_refusal_items} everyday questions, also written by AI models, which judged how each was read. ${t.everyday.n_correct} of ${t.everyday.n_answerable} were read as meant, and ${t.everyday.n_refused} of the ${t.everyday.n_refusal_items} that the data cannot answer were refused. ${t.everyday.n_silent_wrong ? `${t.everyday.n_silent_wrong} ${t.everyday.n_silent_wrong === 1 ? "was" : "were"} misread without a sign.` : "None was misread without a sign."}` }),
    el("h3", { textContent: "Why the numbers can be trusted once the question is read correctly" }),
    el("ul", {}, ...[`The SQL of ${t.sql.n_queries} queries was run in a spatial database: ${t.sql.n_same} gave the same answer.`, "This page and the Python tool are asked the same 1,700 questions and more on every change. They must agree on the reading, the SQL and the answer.", "No AI model writes the answer. The page turns words into a checked query, and the plan data give the number."].map((x) => el("li", { textContent: x }))),
    el("h3", { textContent: "What it gets wrong" }),
    el("ul", {}, ...["Unusual wording can be misread. The page names the words that it did not use, apart from common ones, but it can also use a word in the wrong way. Look at \u201cHow I read it\u201d before you use a number.", "It knows zoning, plot ratio, area and distance to stations. It does not know prices, homes, people or future changes, and says so.", "Walks follow OpenStreetMap and come from one calculation. The check on them is that no walk is shorter than the straight line. Nobody has walked them."].map((x) => el("li", { textContent: x }))));
}

function view(name: string) {
  document.body.dataset.view = name;
  for (const v of ["ask", "brief", "walk", "tests"]) $(v).hidden = v !== name;
  document.querySelectorAll<HTMLButtonElement>("nav button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === name)));
}

async function route() {
  const first = opening;                                                                                 // over at once: the map of the first answer can take seconds
  opening = false;
  const [, kind, value] = location.hash.match(/^#(q|x|brief|walk|tests)=?(.*)$/) ?? [];
  let v = value ?? "";
  try { v = decodeURIComponent(v); } catch { /* "50% of land" typed into the address: read it as it is */ }
  if (kind === "brief") {
    const area = v.trim().toUpperCase();
    view("brief");
    return plan.names.areas.has(area) ? brief(area, false) : brief("PUNGGOL", false, false, "No planning area has the name in this link. Pick one from the list.");
  }
  if (kind === "walk") { view("walk"); return walk(); }
  if (kind === "tests") { view("tests"); return tests(); }
  view("ask");
  if (kind === "x") {
    let q: Query | undefined;
    try { q = reader.checked(JSON.parse(v)); } catch { /* not a query */ }
    if (q && q.op !== "refuse") { $<HTMLInputElement>("question").value = ""; go(location.hash, false); return run(q); }
    return say([sayNote("This link does not hold a question that the page can read. Ask one above.")]);  // never show text from a link
  }
  if (kind === "q" && v) return ask(v.slice(0, 300), false);
  const typed = first ? $<HTMLInputElement>("question").value.trim() : "";                                // typed while the data came in
  if (first && (waiting || typed)) return waiting ? ask(typed || EXAMPLES[0][1]) : say([el("p", { textContent: "Ready. Press Ask." })]);
  return ask(EXAMPLES[0][1], false);
}

let waiting = false, opening = true, failed = false;
async function start() {
  $("form").addEventListener("submit", (e) => {
    e.preventDefault();
    if (failed) return say([sayNote("The page could not start: the data did not load. Please reload.")]);
    if (!map) { waiting = true; return say([el("p", { textContent: "Loading the plan. Your question is next\u2026" })]); }
    void ask($<HTMLInputElement>("question").value).then(() => $("answer").focus({ preventScroll: innerWidth > 860 }));
  });
  const early = new URLSearchParams(location.search).get("q");                                          // sent before this script had arrived
  if (early !== null) history.replaceState(null, "", `${location.pathname}#q=${encodeURIComponent(early)}`);
  document.querySelector<HTMLAnchorElement>(".skip")!.onclick = (e) => {                                 // a jump, not a new address
    e.preventDefault();
    const shown = $(document.body.dataset.view === "ask" || !document.body.dataset.view ? "answer" : document.body.dataset.view!);
    shown.tabIndex = -1;
    shown.focus();
    shown.scrollIntoView();
  };
  const opened = await Plan.open(load);
  plan = opened.plan;
  reader = new Reader(opened.rules, plan.names);
  map = new AnswerMap($("map"), $("legend"), plan, load);
  placeOf = new Map([[ISLAND.toLowerCase(), { island: true }]]);
  const list = el("datalist", { id: "places" }, el("option", { value: ISLAND }));
  const add = (label: string, v: Parameters<typeof placeOf.set>[1]) => { placeOf.set(label.toLowerCase(), v); list.append(el("option", { value: label })); };
  [...plan.names.areas].forEach((a) => add(`${placeName(a)} (planning area)`, { planning_area: a }));
  [...plan.names.stations].forEach((s) => add(`${placeName(s)} (station)`, { station: s }));
  [...plan.names.subzones].forEach((s) => add(`${placeName(s)} (subzone)`, { subzone: s }));
  document.body.append(list);
  $("examples").append(...EXAMPLES.map(([short, q]) => { const b = el("button", { type: "button", textContent: short, title: q }); b.onclick = () => void ask(q); return b; }));
  document.querySelectorAll<HTMLButtonElement>("nav button").forEach((b) => { b.onclick = () => {
    const v = b.dataset.view!;
    view(v);
    if (v === "brief") void brief(last?.query.planning_area ?? "PUNGGOL");
    else if (v === "walk") { history.pushState(null, "", "#walk"); void walk(); }
    else if (v === "tests") { history.pushState(null, "", "#tests"); void tests(); } else { history.pushState(null, "", lastAsked || "#"); void route(); }
  }; });
  addEventListener("popstate", () => void route());
  addEventListener("beforeprint", () => { $("printed").textContent = `Ask the Plan, printed on ${new Date().toLocaleDateString("en-SG", { day: "numeric", month: "long", year: "numeric" })}: ${location.href}`; });
  addEventListener("resize", () => map?.resize());
  await route();
}

start().catch(() => { failed = true; say([sayNote("The page could not start: the data did not load. Please reload.")]); });
