/** The map: OneMap's grey base map, the parcels of an answer, or places shaded by their total. */
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, MapLayerMouseEvent } from "maplibre-gl";
import { toLonLat, type Answer, type Plan } from "./engine.ts";
import { box, type Ring, type Shape } from "./geo.ts";
import type { Load } from "./engine.ts";
import { codeName, groupOf, ha, placeName, whole } from "./words.ts";

type Feature = { type: "Feature"; id?: number; properties: Record<string, string | number>; geometry: { type: string; coordinates: unknown } };
type Places = { type: "FeatureCollection"; features: Feature[] };
const HOME: [[number, number], [number, number]] = [[103.6, 1.2], [104.05, 1.48]];
const SHADES = ["#e3efe9", "#b5d8cc", "#79b8a6", "#3b8f7c", "#115e59"];

const line = (r: Ring) => {
  const c: [number, number][] = [];
  for (let i = 0; i < r.length; i += 2) c.push(toLonLat(r[i], r[i + 1]));
  c.push(c[0]);
  return c;
};
const geometry = (s: Shape) => ({ type: "MultiPolygon", coordinates: s.map((p) => p.map(line)) });
const empty: Places = { type: "FeatureCollection", features: [] };

export class AnswerMap {
  private readonly map: maplibregl.Map;
  private readonly ready: Promise<void>;
  private readonly plan: Plan;
  private readonly load: Load;
  private readonly legend: HTMLElement;
  private turn = 0;
  private popup?: maplibregl.Popup;
  private readonly pins: maplibregl.Marker[] = [];

  constructor(frame: HTMLElement, legend: HTMLElement, plan: Plan, load: Load) {
    this.plan = plan; this.load = load; this.legend = legend;
    maplibregl.setWorkerUrl(new URL("map-worker.js", document.baseURI).href);
    this.map = new maplibregl.Map({
      container: frame, bounds: HOME, maxBounds: [[103.4, 1.05], [104.25, 1.62]], attributionControl: false, cooperativeGestures: matchMedia("(max-width: 860px)").matches,
      style: {
        version: 8,
        sources: { base: { type: "raster", tiles: ["https://www.onemap.gov.sg/maps/tiles/Grey/{z}/{x}/{y}.png"], tileSize: 256, minzoom: 11, maxzoom: 19, bounds: [103.55, 1.13, 104.15, 1.5] } },
        layers: [{ id: "sea", type: "background", paint: { "background-color": "#c9d3d8" } }, { id: "base", type: "raster", source: "base" }],
      },
    });
    this.map.addControl(new maplibregl.AttributionControl({ compact: false, customAttribution: '<a href="https://www.onemap.gov.sg/" target="_blank" rel="noopener">OneMap</a> &copy; contributors | <a href="https://www.sla.gov.sg/" target="_blank" rel="noopener">Singapore Land Authority</a>' }));
    this.map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    this.ready = new Promise((ok) => this.map.once("load", () => {
      // Land from the plan itself under the base map: OneMap starts at zoom 11, and it may be out of reach
      this.map.addSource("land", { type: "geojson", data: empty as never });
      this.map.addLayer({ id: "land", type: "fill", source: "land", paint: { "fill-color": "#f1f2f0", "fill-outline-color": "#c3cac7" } }, "base");
      void this.load<Places>("areas.json").then((a) => this.set("land", a.features), () => undefined);   // the map works without it
      for (const s of ["places", "scope", "parcels", "circle", "stations"]) this.map.addSource(s, { type: "geojson", data: empty as never });
      this.map.addLayer({ id: "places", type: "fill", source: "places", paint: { "fill-color": ["get", "colour"], "fill-opacity": 0.78 } });
      this.map.addLayer({ id: "places-line", type: "line", source: "places", paint: { "line-color": "#41514e", "line-width": ["case", ["==", ["get", "first"], 1], 2.5, 0.6] } });
      this.map.addLayer({ id: "parcels", type: "fill", source: "parcels", paint: { "fill-color": ["get", "colour"], "fill-opacity": 0.85 } });
      this.map.addLayer({ id: "parcels-line", type: "line", source: "parcels", paint: { "line-color": "#26302e", "line-opacity": ["interpolate", ["linear"], ["zoom"], 13, 0.15, 14.5, 0.3, 16, 0.75], "line-width": ["interpolate", ["linear"], ["zoom"], 12, 0.15, 16, 1] } });
      this.map.addLayer({ id: "scope", type: "line", source: "scope", paint: { "line-color": "#115e59", "line-width": 2, "line-dasharray": [3, 2] } });
      this.map.addLayer({ id: "circle", type: "line", source: "circle", paint: { "line-color": "#b3261e", "line-width": 2 } });
      this.map.addLayer({ id: "stations", type: "circle", source: "stations", paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 11, 2.5, 15, 6], "circle-color": "#fff", "circle-stroke-color": "#b3261e", "circle-stroke-width": 2 } });
      for (const l of ["parcels", "places", "stations"]) {
        this.map.on("mouseenter", l, () => { this.map.getCanvas().style.cursor = "pointer"; });
        this.map.on("mouseleave", l, () => { this.map.getCanvas().style.cursor = ""; });
      }
      this.map.on("click", "parcels", (e) => void this.tell(e));
      this.map.on("click", "places", (e) => { const p = e.features?.[0]?.properties; if (p) this.say(e.lngLat, [placeName(p.name), p.note ?? `${ha(p.m2)} ha in ${whole(p.parcels)} parcels`]); });
      this.map.on("click", "stations", (e) => { const p = e.features?.[0]?.properties; if (p) this.say(e.lngLat, [`${placeName(p.name)} station`]); });
      ok();
    }));
  }

  private say(at: maplibregl.LngLatLike, lines: string[]) {
    const text = document.createElement("div");
    lines.forEach((l, i) => { const p = document.createElement(i ? "div" : "strong"); p.textContent = l; text.append(p); });
    this.popup?.remove();
    this.popup = new maplibregl.Popup({ maxWidth: "280px" }).setLngLat(at).setDOMContent(text).addTo(this.map);
  }

  private async tell(e: MapLayerMouseEvent) {
    await this.tellRow(e.lngLat, Number(e.features?.[0]?.properties.row));
  }

  private async tellRow(at: maplibregl.LngLatLike, row: number) {
    const p = await this.plan.parcel(row);
    this.say(at, [codeName(p.code), `${placeName(p.area)}, ${placeName(p.subzone)}`, `Plot ratio: ${p.gpr || "none given"}`, `Area: ${whole(p.m2)} m\u00b2`, p.walk === undefined ? `Nearest station exit: ${whole(p.line)} m in a straight line, no walking route found` : `Nearest station exit: ${whole(p.walk)} m on foot, ${whole(p.line)} m in a straight line`, `Parcel ${p.id}`]);
  }

  private set(source: string, features: Feature[]) { (this.map.getSource(source) as GeoJSONSource).setData({ type: "FeatureCollection", features } as never); }

  private key(rows: [string, string][]) {
    this.legend.replaceChildren(...rows.map(([colour, name]) => {
      const d = document.createElement("div"), i = document.createElement("i");
      if (colour) i.style.background = colour; else i.style.border = "3px solid #26302e";
      d.append(i, name);
      return d;
    }));
  }

  /** Shade planning areas or subzones by land, or by number of parcels. */
  private async places(kind: "areas" | "subzones", totals: Map<string, { m2: number; parcels: number }>, measure: "area" | "count", turn: number, best?: Set<string>) {
    const all = await this.load<Places>(`${kind}.json`);
    if (turn !== this.turn) return;
    const value = (n: string) => { const t = totals.get(n); return t ? (measure === "count" ? t.parcels : t.m2) : 0; };
    const max = Math.max(...all.features.map((f) => value(f.properties.name as string)));
    const shade = (v: number) => (v <= 0 ? "#ffffff" : SHADES[Math.min(4, Math.floor((v / max) * 5))]);
    for (const s of ["scope", "parcels", "circle", "stations"]) this.set(s, []);
    const shown = all.features.filter((f) => kind === "areas" || value(f.properties.name as string) > 0);
    this.set("places", shown.map((f) => { const n = f.properties.name as string, t = totals.get(n); return { ...f, properties: { name: n, colour: shade(value(n)), m2: t?.m2 ?? 0, parcels: t?.parcels ?? 0, first: best ? Number(best.has(n)) : value(n) === max && max > 0 ? 1 : 0 } }; }));
    const step = (i: number) => { const v = (max * i) / 5; return measure === "count" ? whole(v) : ha(v); };
    this.key(max > 0 ? [...(best ? [["", `thick border: the first ${best.size}`] as [string, string]] : []), ["#ffffff", "none"], ...SHADES.map((c, i): [string, string] => [c, `${i ? step(i) : "up"} to ${step(i + 1)}${measure === "count" ? " parcels" : " ha"}`])] : []);
    this.fit(shown.length < all.features.length ? shown : []);
  }

  /** Nothing to show: the last answer must not stay on the map. */
  clear() {
    const turn = ++this.turn;
    void this.ready.then(() => {
      if (turn !== this.turn) return;
      this.popup?.remove();
      this.pins.splice(0).forEach((p) => p.remove());
      for (const s of ["places", "scope", "parcels", "circle", "stations"]) this.set(s, []);
      this.key([]);
    });
  }

  /** Planning areas shaded by a share that is lost between the straight line and the walk. */
  async gaps(lost: Map<string, number>) {
    const turn = ++this.turn;
    await this.ready;
    const all = await this.load<Places>("areas.json");
    if (turn !== this.turn) return;
    this.popup?.remove();
    this.pins.splice(0).forEach((p) => p.remove());
    for (const s of ["scope", "parcels", "circle", "stations"]) this.set(s, []);
    const shade = (v?: number) => (v === undefined ? "#ffffff" : SHADES[Math.min(4, Math.floor(v * 10))]);
    this.set("places", all.features.map((f) => { const n = f.properties.name as string, v = lost.get(n); return { ...f, properties: { name: n, colour: shade(v), first: 0, note: v === undefined ? "Less than 200 ha for homes" : `${Math.round(100 * v)} points fewer on foot than in a straight line` } }; }));
    this.key([["#ffffff", "less than 200 ha for homes"], ...SHADES.map((c, i): [string, string] => [c, i < 4 ? `${i * 10} to ${i * 10 + 10} points lost on foot` : "40 or more points lost"])]);
    this.fit([]);
  }

  /** Room for the key where it lies on the map. */
  private beside() {
    const over = getComputedStyle(this.legend).position === "absolute" && this.legend.childElementCount > 0, wide = this.map.getContainer().clientWidth;
    return over && wide > 700 ? this.legend.offsetWidth + 24 : 40;
  }

  private fit(features: Feature[], more: [number, number][] = []) {
    const b = new maplibregl.LngLatBounds();
    const add = (c: unknown): void => { if (Array.isArray(c)) { if (typeof c[0] === "number") b.extend(c as [number, number]); else c.forEach(add); } };
    features.forEach((f) => add(f.geometry.coordinates));
    more.forEach((p) => b.extend(p));
    this.map.fitBounds(b.isEmpty() ? HOME : b, { padding: { top: 40, right: 40, bottom: 40, left: b.isEmpty() ? 40 : this.beside() }, maxZoom: 17, animate: !matchMedia("(prefers-reduced-motion: reduce)").matches, duration: 600 });
  }

  async show(a: Answer) {
    const turn = ++this.turn;
    await this.ready;
    if (turn !== this.turn) return;
    this.popup?.remove();
    this.pins.splice(0).forEach((p) => p.remove());
    const q = a.query;
    if (q.op === "refuse") {
      for (const s of ["places", "scope", "parcels", "circle", "stations"]) this.set(s, []);
      this.key([]);
      return this.fit([]);
    }
    if (q.op === "rank") return this.places(q.by === "subzone" ? "subzones" : "areas", new Map((a.everyGroup ?? a.groups!).map((g) => [g.name, g])), q.measure!, turn, a.groups!.length < a.everyGroup!.length ? new Set(a.groups!.map((g) => g.name)) : undefined);
    if (q.island && q.op !== "list") {
      const totals = new Map<string, { m2: number; parcels: number }>();
      for (const r of a.rows) { const n = this.plan.index.areas[this.plan.areaOf(r.parcel)].name, t = totals.get(n) ?? { m2: 0, parcels: 0 }; t.m2 += r.m2; t.parcels++; totals.set(n, t); }
      return this.places("areas", totals, q.op === "count" ? "count" : "area", turn);
    }
    this.set("places", []);                                                          // not the shading of the last answer beside the new one
    this.key([]);
    const t = await this.plan.table(), features: Feature[] = [];
    const need = new Set(a.rows.filter((r) => !r.shape).map((r) => this.plan.areaOf(r.parcel)));
    const shapes = new Map(await Promise.all([...need].map(async (n) => [n, await this.plan.shapesOf(n)] as const)));
    if (turn !== this.turn) return;
    const used = new Map<string, string>();
    for (const r of a.rows) {
      const n = this.plan.areaOf(r.parcel), s = r.shape ?? shapes.get(n)![r.parcel - this.plan.start[n]], g = groupOf(this.plan.index.codes[t.code[r.parcel]]);
      used.set(g.name, g.colour);
      features.push({ type: "Feature", properties: { row: r.parcel, colour: g.colour }, geometry: geometry(s) });
    }
    this.set("parcels", features);
    this.set("circle", a.circle ? [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: line(a.circle) } }] : []);
    const inView = this.plan.index.stations.filter(([name]) => (q.near ? name === q.near.station : !!q.access));
    this.set("stations", inView.map(([name, x, y]) => ({ type: "Feature", properties: { name }, geometry: { type: "Point", coordinates: toLonLat(x, y) } })));
    this.key([...used].map(([name, colour]) => [colour, name]));
    const scope = q.subzone ?? q.planning_area;
    const border = scope ? (await this.load<Places>(q.subzone ? "subzones.json" : "areas.json")).features.filter((f) => f.properties.name === scope) : [];
    if (turn !== this.turn) return;
    this.set("scope", border);
    if (q.op === "list" && a.rows.length <= 60 && (q.island || q.sort)) a.rows.forEach((r, i) => {
      const s = r.shape ?? shapes.get(this.plan.areaOf(r.parcel))![r.parcel - this.plan.start[this.plan.areaOf(r.parcel)]], b = box(s), pin = document.createElement("button");
      const at = toLonLat((b[0] + b[2]) / 2, (b[1] + b[3]) / 2);
      pin.type = "button"; pin.className = "pin"; pin.textContent = String(i + 1); pin.setAttribute("aria-label", `Parcel ${i + 1} of the list`);
      pin.onclick = (e) => { e.stopPropagation(); this.map.fitBounds([toLonLat(b[0], b[1]), toLonLat(b[2], b[3])], { padding: 90, maxZoom: 17 }); void this.tellRow(at, r.parcel); };
      this.pins.push(new maplibregl.Marker({ element: pin }).setLngLat(at).addTo(this.map));
    });
    this.fit(features.length || a.circle ? features : border, a.circle ? line(a.circle) : []);
  }

  resize() { this.map.resize(); }
}
