/** The query language: the same keys, limits and messages as src/sgmp/dsl.py. Only a validated query is run. */

export type Cmp = ">" | ">=" | "<" | "<=" | "=";
export type Query = {
  op: "list" | "count" | "total_area" | "breakdown" | "rank" | "refuse";
  planning_area?: string; subzone?: string; land_use?: string[];
  gpr?: { cmp: Cmp; value: number };
  near?: { station: string; radius_m: number };
  access?: { cmp: "within" | "beyond"; distance_m: number; by?: "line" | "walk" };
  island?: true; by?: "planning_area" | "subzone"; measure?: "area" | "count";
  sort?: "area_desc" | "gpr_desc"; limit?: number; reason?: string;
};
export type Names = { areas: Set<string>; subzones: Set<string>; stations: Set<string>; codes: Set<string>; radius: number; radii: [number, number]; reach: [number, number] };
export class QueryError extends Error {}

const KEYS = ["op", "planning_area", "subzone", "land_use", "gpr", "near", "access", "island", "by", "measure", "sort", "limit", "reason"];
/** An object with these keys and no others; a link can hold anything. */
const only = (o: unknown, keys: string[]) => typeof o === "object" && o !== null && Object.keys(o).every((k) => keys.includes(k));
const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const no = (why: string): never => { throw new QueryError(why); };

/** Check a draft and return it with its numbers and lists in one form. Throws QueryError. */
export function validate(q: Query, names: Names): Query {
  if (q.op === "refuse") return { op: "refuse", reason: (q.reason ?? "").slice(0, 300) };
  const extra = Object.keys(q).filter((k) => !KEYS.includes(k));
  if (extra.length) no(`unknown keys: ${extra.sort().join(", ")}`);
  if (!["list", "count", "total_area", "breakdown", "rank"].includes(q.op)) no("op must be one of ['breakdown', 'count', 'list', 'rank', 'refuse', 'total_area']");
  const out: Query = { op: q.op };
  if (q.planning_area !== undefined) out.planning_area = names.areas.has(q.planning_area) ? q.planning_area : no(`planning area not in the data: ${q.planning_area}`);
  if (q.subzone !== undefined) out.subzone = names.subzones.has(q.subzone) ? q.subzone : no(`subzone not in the data: ${q.subzone}`);
  if (q.land_use !== undefined) {
    if (!Array.isArray(q.land_use) || !q.land_use.length) no("land_use must be a non-empty list");
    out.land_use = [...new Set(q.land_use)].sort();
    if (out.land_use.some((c) => !names.codes.has(c))) no("unknown land-use codes");
  }
  if (q.gpr !== undefined) {
    if (!only(q.gpr, ["cmp", "value"]) || ![">", ">=", "<", "<=", "="].includes(q.gpr.cmp)) no("gpr must be {cmp, value}");
    if (!finite(q.gpr.value)) no("gpr value must be a number");
    if (!(q.gpr.value >= 0 && q.gpr.value <= 30)) no("the plot ratio must be 0 to 30");
    out.gpr = { ...q.gpr };
  }
  if (q.near !== undefined) {
    if (!only(q.near, ["station", "radius_m"])) no("near must be {station, radius_m}");
    if (!names.stations.has(q.near.station)) no(`station not in the data: ${q.near.station}`);
    const r = q.near.radius_m ?? names.radius;
    if (!finite(r)) no("radius_m must be a number");
    if (!(r >= names.radii[0] && r <= names.radii[1])) no(`the distance around a station must be ${names.radii[0]} to ${names.radii[1]} m`);
    out.near = { station: q.near.station, radius_m: r };
  }
  if (q.access !== undefined) {
    if (!only(q.access, ["cmp", "distance_m", "by"]) || !["within", "beyond"].includes(q.access.cmp) || ![undefined, "line", "walk"].includes(q.access.by)) no("access must be {cmp: within or beyond, distance_m, by: line or walk}");
    const d = q.access.distance_m;
    if (!finite(d)) no("distance_m must be a number");
    if (!(d >= names.reach[0] && d <= names.reach[1])) no(`the distance to a station must be ${names.reach[0]} to ${names.reach[1]} m`);
    if (out.near) no("near one station and distance to the nearest station cannot be combined");
    out.access = q.access.by === "walk" ? { cmp: q.access.cmp, distance_m: d, by: "walk" } : { cmp: q.access.cmp, distance_m: d };
  }
  if (q.island !== undefined) {
    if (q.island !== true || out.planning_area || out.subzone || out.near) no("island must be true and stands alone");
    out.island = true;
  }
  if (!out.planning_area && !out.subzone && !out.near && !out.island) no("a planning area, subzone or MRT station is required");
  if (q.op === "rank") {
    if (q.by !== "planning_area" && q.by !== "subzone") no("rank needs by: planning_area or subzone");
    if (out.subzone || out.near || (q.by === "planning_area" && out.planning_area)) no("planning areas are compared for the whole island, and subzones for the island or for one planning area");
    out.by = q.by;
    out.measure = q.measure === undefined ? "area" : ["area", "count"].includes(q.measure) ? q.measure : no("measure must be area or count");
  } else if (q.by !== undefined || q.measure !== undefined) no("by and measure only for rank");
  if (q.sort !== undefined) out.sort = q.op === "list" && ["area_desc", "gpr_desc"].includes(q.sort) ? q.sort : no("sort only for list, one of area_desc/gpr_desc");
  if (q.limit !== undefined) {
    if (q.op !== "list" && q.op !== "rank") no("limit only for list and rank");
    if (!Number.isInteger(q.limit)) no("limit must be an integer");
    if (!(q.limit >= 1 && q.limit <= 500)) no("the number of rows must be 1 to 500");
    out.limit = Math.trunc(q.limit);
  }
  if (q.op === "list" && out.island && out.limit === undefined) no("a list for the whole island needs a number of parcels, e.g. the 20 largest");
  return out;
}

const text = (s: string) => `'${s.replaceAll("'", "''")}'`;
const num = (v: number) => String(Number(v.toPrecision(6)));

/** The query in SQL, letter for letter what the Python tool shows and what CI runs in PostGIS. */
export function toSql(q: Query): string {
  if (q.op === "refuse") return `-- refused: ${q.reason ?? ""}`;
  const geom = q.near ? "ST_Intersection(geom, buffer)" : "geom";
  const sums = `COUNT(*) AS parcels, SUM(ST_Area(${geom})) AS area_m2`;
  const select = {
    list: `objectid, lu_desc, gpr, ST_Area(${geom}) AS area_m2`, count: "COUNT(*) AS parcels",
    total_area: `SUM(ST_Area(${geom})) AS area_m2`, breakdown: `lu_desc, ${sums}`, rank: `${q.by}, ${sums}`,
  }[q.op];
  const where: string[] = [];
  let head = "";
  if (q.planning_area) where.push(`planning_area = ${text(q.planning_area)}`);
  if (q.subzone) where.push(`subzone = ${text(q.subzone)}`);
  if (q.land_use) where.push(`lu_desc IN (${q.land_use.map(text).join(", ")})`);
  if (q.gpr) where.push(`gpr_numeric ${q.gpr.cmp} ${num(q.gpr.value)}  -- non-numeric GPR (LND/EVA/SDP) excluded`);
  if (q.near) {
    where.push("ST_Intersects(geom, buffer)");
    head = `WITH around AS (  -- ${num(q.near.radius_m)} m around ${q.near.station} station (centre of its exits)\n` +
      `  SELECT ST_Buffer(geom, ${num(q.near.radius_m)}, 16) AS buffer FROM mrt_stations\n  WHERE station = ${text(q.near.station)})\n`;
  }
  if (q.access?.by === "walk") where.push(`walk_m ${q.access.cmp === "within" ? "<=" : ">"} ${num(q.access.distance_m)}  -- walk to the nearest station exit, worked out beforehand; 99999 where there is no route`);
  else if (q.access) where.push(`${q.access.cmp === "beyond" ? "NOT " : ""}EXISTS (SELECT 1 FROM station_exits AS s\n` +
    `              WHERE ST_DWithin(mp2025_landuse.geom, s.geom, ${num(q.access.distance_m)}))`);
  if (q.op === "rank") where.push(`${q.by} <> ''  -- a few parcels lie in none`);
  let sql = `${head}SELECT ${select}\nFROM mp2025_landuse${head ? ", around" : ""}  -- EPSG:3414, metres`;
  if (where.length) sql += `\nWHERE ${where.join("\n  AND ")}`;
  if (q.op === "breakdown") sql += "\nGROUP BY lu_desc ORDER BY area_m2 DESC";
  else if (q.op === "rank") {
    const [first, then] = q.measure === "area" ? ["area_m2", "parcels"] : ["parcels", "area_m2"];
    sql += `\nGROUP BY ${q.by} ORDER BY ${first} DESC, ${then} DESC, ${q.by}`;
  } else if (q.op === "list") {
    sql += `\nORDER BY ${q.sort === "area_desc" ? "area_m2 DESC, objectid" : q.sort === "gpr_desc" ? "gpr_numeric DESC NULLS LAST, objectid" : "objectid"}`;
  }
  if (q.limit !== undefined) sql += `\nLIMIT ${q.limit}`;
  return sql;
}
