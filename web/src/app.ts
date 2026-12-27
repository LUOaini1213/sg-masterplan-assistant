import { Plan, type Answer, type Load } from "./engine.ts";
import { AnswerMap } from "./map.ts";
import { toSql, type Cmp, type Query } from "./query.ts";
import { Reader } from "./reader.ts";
import { codeName, groupOf, ha, placeName, sentence, whole } from "./words.ts";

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
  ["Around a station", "What is the land use mix within 800 m of Woodlands MRT?"], ["Far from the MRT", "Which subzones have the most residential land more than 800 m from an MRT station?"],
  ["Industry", "Which planning area has the most Business 2 land?"], ["High plot ratio", "Residential parcels in Queenstown with GPR of at least 4"],
  ["Largest sites", "20 largest white sites in Singapore"], ["Parks", "Which subzone in Bedok has the most parks?"],
];

let plan: Plan, reader: Reader, map: AnswerMap, last: Answer | undefined, turn = 0;

function say(answer: Child[], more: Child[] = []) { $("answer").replaceChildren(...answer.filter((x): x is Node => !!x)); $("result").replaceChildren(...more.filter((x): x is Node => !!x)); }

async function ask(question: string, push = true) {
  $<HTMLInputElement>("question").value = question;
  if (!question.trim()) return;
  if (push) history.pushState(null, "", `#q=${encodeURIComponent(question)}`);
  await run(reader.read(question), { question, unread: reader.unread(question) });
}

async function run(q: Query, from: { question?: string; unread?: string[] } = {}) {
  const mine = ++turn;
  const busy = (on: boolean) => { for (const id of ["answer", "result"]) $(id).setAttribute("aria-busy", String(on)); };
  busy(true);
  let a: Answer;
  try { a = await plan.run(q); } catch {
    busy(false);
    if (mine === turn) say([el("p", { className: "note", textContent: "The data could not be loaded. Check your connection and ask again." })]);
    return;
  }
  if (mine !== turn) return;
  busy(false);
  last = a;
  const [before, strong, after] = sentence(a), refused = q.op === "refuse";
  const reason = (q.reason ?? "").replace(/^./, (c) => c.toUpperCase());
  say([
    el("p", { className: "big" }, before, el("b", { textContent: strong }), after),
    refused && el("p", { className: "note", textContent: `${reason}.` }),
    !refused && !!from.unread?.length && el("p", { className: "note" }, "I did not use: ", el("b", { textContent: from.unread.join(", ") }), ". If that was a condition, the answer leaves it out."),
    ...a.notes.map((n) => el("p", { className: "note", textContent: n })),
  ], refused ? [] : [await details(a)]);
  fields(q);
  how(a);
  await map.show(a);
}

function table(head: string[], rows: (string | number)[][], right: number[]) {
  const cls = (i: number) => (right.includes(i) ? "n" : "");
  return el("div", { className: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...head.map((h, i) => el("th", { textContent: h, className: cls(i), scope: "col" })))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((c, i) => el("td", { textContent: String(c), className: cls(i) })))))));
}

const SHOWN = 12;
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
  const row = async (r: Answer["rows"][number]) => { const p = await plan.parcel(r.parcel); return [p.id, codeName(p.code), p.gpr || "\u2013", placeName(p.subzone) || "\u2013", whole(r.m2)]; };
  const head = ["Parcel", "Land use", "Plot ratio", "Subzone", q.near ? "m\u00b2 in the circle" : "m\u00b2"];
  const box = el("div", {}, table(head, await Promise.all(a.rows.slice(0, SHOWN).map(row)), [4]));
  if (a.rows.length > SHOWN) {
    const n = Math.min(a.rows.length, 500), more = el("button", { type: "button", textContent: a.rows.length > 500 ? "Show the first 500" : `Show all ${n}` });
    more.onclick = async () => box.replaceChildren(table(head, await Promise.all(a.rows.slice(0, n).map(row)), [4]));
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
  const pick = (options: [string, string][], value: string, label: string) => { const s = el("select", { ariaLabel: label }, ...options.map(([v, t]) => el("option", { value: v, textContent: t }))); s.value = value; return s; };
  const number = (v: number | undefined, label: string, max: number, step = 1) => el("input", { type: "number", value: v === undefined ? "" : String(v), ariaLabel: label, min: "0", max: String(max), step: String(step) });
  const op = pick(OPS, q.op === "rank" ? `rank ${q.by} ${q.measure}` : q.op, "What to do");
  const name = q.near ? `${placeName(q.near.station)} (station)` : q.subzone ? `${placeName(q.subzone)} (subzone)` : q.planning_area ? `${placeName(q.planning_area)} (planning area)` : ISLAND;
  const place = el("input", { value: name, ariaLabel: "Where", spellcheck: false });
  place.setAttribute("list", "places");
  const codes = plan.index.codes.map((c) => el("label", {}, el("input", { type: "checkbox", value: c, checked: q.land_use?.includes(c) ?? false }), codeName(c)));
  const uses = el("details", {}, el("summary", { textContent: q.land_use ? q.land_use.map(codeName).join(", ") : "Any land use" }), el("div", { className: "codes" }, ...codes));
  const cmp = pick([["", "any"], [">=", "at least"], [">", "above"], ["<=", "at most"], ["<", "below"], ["=", "exactly"]], q.gpr?.cmp ?? "", "Plot ratio condition"), gpr = number(q.gpr?.value, "Plot ratio", 30, 0.1);
  const reach = pick([["", "any distance"], ["within", "at most"], ["beyond", "more than"]], q.access?.cmp ?? "", "Distance condition"), far = number(q.near?.radius_m ?? q.access?.distance_m, "Distance in metres", 5000, 50);
  const rows = number(q.limit, "Number of rows", 500);
  const change = () => {
    const p = placeOf.get(place.value.trim().toLowerCase());
    const list = [...uses.querySelectorAll<HTMLInputElement>("input:checked")].map((i) => i.value), [what, by, measure] = op.value.split(" ");
    const next: Query = { op: what as Query["op"] };
    if (!p) { place.setCustomValidity("Pick a place from the list"); place.reportValidity(); return; }
    place.setCustomValidity("");
    if (p.station) next.near = { station: p.station, radius_m: Number(far.value) || 400 };
    else { if (p.island) next.island = true; if (p.subzone) next.subzone = p.subzone; if (p.planning_area) next.planning_area = p.planning_area; if (reach.value) next.access = { cmp: reach.value as "within" | "beyond", distance_m: Number(far.value) || 400 }; }
    if (what === "rank") {
      next.by = by as Query["by"]; next.measure = measure as Query["measure"];
      if (by === "planning_area" || !next.planning_area) { delete next.near; delete next.subzone; delete next.planning_area; next.island = true; if (p.station && reach.value) next.access = { cmp: reach.value as "within" | "beyond", distance_m: Number(far.value) || 400 }; }
    }
    if (list.length) next.land_use = list;
    if (cmp.value && gpr.value !== "") next.gpr = { cmp: cmp.value as Cmp, value: Number(gpr.value) };
    if (what === "list") { if (q.sort) next.sort = q.sort; if (next.island && !rows.value) { next.limit = 20; next.sort ??= "area_desc"; } }
    if (rows.value && (what === "list" || what === "rank")) next.limit = Number(rows.value);
    const checked = reader.checked(next);
    history.pushState(null, "", `#x=${encodeURIComponent(JSON.stringify(checked))}`);
    void run(checked);
  };
  const near = !!q.near;
  if (near) reach.replaceChildren(el("option", { value: "", textContent: "inside" }));
  const f = el("div", { className: "fields" },
    el("span", { textContent: "Do" }), op, el("span", { textContent: "Where" }), place, el("span", { textContent: "Land use" }), uses,
    el("span", { textContent: "Plot ratio" }), el("div", { className: "pair" }, cmp, gpr),
    el("span", { textContent: "Distance" }), el("div", { className: "pair" }, reach, far, el("span", { className: "unit", textContent: near ? "m of it" : "m from a station" })),
    (q.op === "list" || q.op === "rank") && el("span", { textContent: "Rows" }), (q.op === "list" || q.op === "rank") && rows);
  [op, place, cmp, gpr, reach, far, rows].forEach((c) => c.addEventListener("change", change));
  uses.addEventListener("change", change);
  if (openUses) uses.open = true;
  uses.addEventListener("toggle", () => { openUses = uses.open; });
  const said = [OPS.find(([v]) => v === op.value)![1], name, q.land_use ? (q.land_use.length > 3 ? `${q.land_use.length} land uses` : q.land_use.map(codeName).join(", ")) : "any land use",
    q.gpr && `plot ratio ${q.gpr.cmp} ${q.gpr.value}`, q.near && `inside ${q.near.radius_m} m`, q.access && `${q.access.cmp === "within" ? "at most" : "more than"} ${q.access.distance_m} m from a station`, q.limit !== undefined && `${q.limit} rows`].filter(Boolean).join(" \u00b7 ");
  const all = el("details", { open: openFields }, el("summary", {}, el("b", { textContent: "How I read it: " }), said, el("span", { className: "change", textContent: " Change" })), f);
  all.addEventListener("toggle", (e) => { if (e.target === all) openFields = all.open; });
  box.replaceChildren(all);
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
    el("p", { textContent: "The same question in SQL, for PostGIS. The tests run this SQL in a real database and compare it with this page." }), el("pre", { textContent: sql }),
    el("ul", {}, ...[plan.index.vintage, "Land is measured in SVY21 (EPSG:3414). Plot ratio is the gross plot ratio of the plan; codes such as LND or EVA are not numbers and never meet a plot ratio condition.",
      a.query.near ? "Around a station, only the part of a parcel inside the circle counts. The centre is the middle of the station's exits." : "", a.query.access ? "The distance is a straight line from the edge of the parcel to the middle of the exits of the nearest MRT or LRT station. The walk is longer." : "",
      "Subzones are those of the Master Plan 2019; no newer layer was found."].filter(Boolean).map((t) => el("li", { textContent: t })))));
}

async function download(a: Answer) {
  const cell = (v: string | number) => (/[",\n]/.test(String(v)) ? `"${String(v).replaceAll('"', '""')}"` : String(v));
  const rows: (string | number)[][] = a.groups ? [[a.query.op === "breakdown" ? "land_use" : a.query.by!, "parcels", "area_m2"], ...a.groups.map((g) => [g.name, g.parcels, g.m2.toFixed(1)])]
    : [["objectid", "land_use", "gpr", "planning_area", "subzone", "area_m2", "nearest_station_m"], ...(await Promise.all(a.rows.map(async (r) => { const p = await plan.parcel(r.parcel); return [p.id, p.code, p.gpr, p.area, p.subzone, r.m2.toFixed(1), p.nearest.toFixed(0)]; })))];
  const link = el("a", { href: URL.createObjectURL(new Blob(["\ufeff", rows.map((r) => r.map(cell).join(",")).join("\r\n")], { type: "text/csv" })), download: "ask-the-plan.csv" });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
}

/** One page about one planning area, from the table alone. */
async function brief(area: string, push = true) {
  if (push) history.pushState(null, "", `#brief=${encodeURIComponent(area)}`);
  const mine = ++turn;
  const box = $("brief"), sum = (q: Query) => plan.run(q).then((a) => a.m2), RES = ["RESIDENTIAL", "RESIDENTIAL / INSTITUTION", "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY", "COMMERCIAL & RESIDENTIAL"];
  const at = { planning_area: area }, green = ["PARK", "OPEN SPACE"], work = ["BUSINESS 1", "BUSINESS 2", "BUSINESS PARK"];
  const reach = (d: number): Query => ({ op: "total_area", ...at, land_use: RES, access: { cmp: "within", distance_m: d } });
  const [mix, homes, near4, near8, order] = await Promise.all([plan.run({ op: "breakdown", ...at }), sum({ op: "total_area", ...at, land_use: RES }), sum(reach(400)), sum(reach(800)), plan.run({ op: "rank", by: "planning_area", measure: "area", island: true, land_use: RES })]);
  if (mine !== turn) return;
  const part = (codes: string[]) => mix.groups!.filter((g) => codes.includes(g.name)).reduce((s, g) => s + g.m2, 0), share = (v: number, of = mix.m2) => (of ? `${Math.round((100 * v) / of)}%` : "0%");
  const rank = order.groups!.findIndex((g) => g.name === area) + 1, big = mix.groups![0], pick = el("select", { ariaLabel: "Planning area" }, ...plan.index.areas.filter((a) => a.name).map((a) => el("option", { value: a.name, textContent: placeName(a.name) })));
  pick.value = area;
  pick.onchange = () => void brief(pick.value);
  const print = el("button", { type: "button", textContent: "Print or save as PDF" });
  print.onclick = () => window.print();
  const tile = (big_: string, small: string) => el("div", { className: "tile" }, el("b", { textContent: big_ }), el("span", { textContent: small }));
  const info = plan.index.areas.find((a) => a.name === area)!, top = Math.max(...mix.groups!.map((g) => g.m2));
  box.replaceChildren(el("div", { className: "tools" }, pick, print), el("h2", { textContent: `${placeName(area)} at a glance` }),
    el("p", {}, `${placeName(area)} is in the ${placeName(info.region)}. The plan has ${ha(mix.m2)} ha of land there, in ${whole(mix.parcels)} parcels. The largest use is ${codeName(big.name).toLowerCase()}, ${share(big.m2)} of the land.`),
    homes > 0 ? el("p", {}, `${rank ? `It is number ${rank} of ${order.groups!.length} planning areas for residential land. ` : ""}${share(near4, homes)} of that land is within 400 m of an MRT or LRT station and ${share(near8, homes)} within 800 m, in a straight line.`) : el("p", { textContent: "The plan has no residential land there." }),
    el("div", { className: "tiles" }, tile(`${ha(homes)} ha`, "for homes, with or without shops"), tile(share(near8, homes), "of it within 800 m of a station"), tile(`${ha(part(green))} ha`, `for parks and open space, ${share(part(green))} of the land`), tile(`${ha(part(work))} ha`, `for industry and business parks, ${share(part(work))}`)),
    el("h3", { textContent: "What the land is for" }), el("div", { className: "bars" }, ...mix.groups!.slice(0, 12).map((g) => { const i = el("i"); i.style.width = `${(100 * g.m2) / top}%`; i.style.background = groupOf(g.name).colour; return el("div", { className: "bar" }, el("span", { textContent: codeName(g.name) }), el("span", { textContent: `${ha(g.m2)} ha, ${share(g.m2)}` }), i); })),
    mix.groups!.length > 12 && el("p", { textContent: `And ${mix.groups!.length - 12} smaller uses.` }) || "",
    el("p", { className: "note", textContent: "The plan shows what land may be used for. It does not show homes, people or what is built today." }));
  await map.show(mix);
}

async function tests() {
  type T = { sets: { name: string; n_answerable: number; n_correct: number; n_refusal_items: number; n_refused: number }[]; sql: { n_queries: number; n_same: number } };
  const t = await load<T>("tests.json"), box = $("tests");
  box.replaceChildren(el("h2", { textContent: "How good is it?" }),
    el("p", { textContent: "Each set of questions was asked once and scored by a separate program. These are the first results, before any of the mistakes were fixed." }),
    table(["Questions", "Right", "Rightly refused"], t.sets.map((s) => [s.name, `${s.n_correct} of ${s.n_answerable}`, `${s.n_refused} of ${s.n_refusal_items}`]), [1, 2]),
    el("p", { className: "note", textContent: "The unseen sets were written by an AI model that was not allowed to see the program. Planners have not tried the tool yet." }),
    el("h3", { textContent: "Why the numbers can be trusted once the question is read correctly" }),
    el("ul", {}, ...[`The SQL shown for ${t.sql.n_queries} questions was run in a spatial database: ${t.sql.n_same} gave the same answer.`, "This page and the Python tool are asked the same 1,674 questions on every change. They must agree on the reading, the SQL and the answer.", "No AI model writes the answer. The page turns words into a checked query, and the plan data give the number."].map((x) => el("li", { textContent: x }))),
    el("h3", { textContent: "What it gets wrong" }),
    el("ul", {}, ...["Unusual wording can be misread. That is why the page shows how it read the question and lets you change it.", "It knows zoning, plot ratio, area and distance to stations. It does not know prices, homes, people or future changes, and says so.", "Distances are straight lines, not walks."].map((x) => el("li", { textContent: x }))));
}

function view(name: string) {
  document.body.dataset.view = name;
  for (const v of ["ask", "brief", "tests"]) $(v).hidden = v !== name;
  document.querySelectorAll<HTMLButtonElement>("nav button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === name)));
}

async function route() {
  const [, kind, value] = location.hash.match(/^#(q|x|brief|tests)=?(.*)$/) ?? [], v = decodeURIComponent(value ?? "");
  if (kind === "brief" && plan.names.areas.has(v)) { view("brief"); return brief(v, false); }
  if (kind === "tests") { view("tests"); return tests(); }
  view("ask");
  if (kind === "x") { try { return await run(reader.checked(JSON.parse(v))); } catch { /* a broken link: show the first example instead */ } }
  return ask(kind === "q" && v ? v : EXAMPLES[0][1], false);
}

async function start() {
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
  $("form").addEventListener("submit", (e) => { e.preventDefault(); void ask($<HTMLInputElement>("question").value).then(() => $("answer").focus({ preventScroll: innerWidth > 860 })); });
  document.querySelectorAll<HTMLButtonElement>("nav button").forEach((b) => { b.onclick = () => {
    const v = b.dataset.view!;
    view(v);
    if (v === "brief") void brief(last?.query.planning_area ?? "PUNGGOL");
    else if (v === "tests") { history.pushState(null, "", "#tests"); void tests(); } else { history.pushState(null, "", "#"); void route(); }
  }; });
  addEventListener("popstate", () => void route());
  addEventListener("resize", () => map.resize());
  await route();
}

start().catch(() => say([el("p", { className: "note", textContent: "The page could not start: the data did not load. Please reload." })]));
