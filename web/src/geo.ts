/** Geometry in SVY21 metres (EPSG:3414), and the way to longitude and latitude for the map. */

export type Ring = Float64Array;              // x0, y0, x1, y1, ... not closed
export type Shape = Ring[][];                 // polygons, each with its outer ring first and then its holes

/** Twice the area would be exact in cm; metres in doubles are good to far better than 1 cm2 here. */
export function ringArea(r: Ring): number {
  let s = 0;
  const x0 = r[0], y0 = r[1];
  for (let i = 0, n = r.length, j = n - 2; i < n; j = i, i += 2) s += (r[j] - x0) * (r[i + 1] - y0) - (r[i] - x0) * (r[j + 1] - y0);
  return Math.abs(s) / 2;
}

export const shapeArea = (s: Shape) => s.reduce((t, [outer, ...holes]) => t + ringArea(outer) - holes.reduce((h, r) => h + ringArea(r), 0), 0);

/** The circle as the 64-sided polygon that PostGIS and shapely make with 16 steps a quarter. Counter-clockwise. */
export function circle(x: number, y: number, r: number): Ring {
  const c = new Float64Array(128);
  for (let i = 0; i < 64; i++) { c[2 * i] = x + r * Math.cos((i * Math.PI) / 32); c[2 * i + 1] = y + r * Math.sin((i * Math.PI) / 32); }
  return c;
}

/** The part of a ring inside a convex polygon (Sutherland and Hodgman). Its area is right for any ring;
 *  where a ring leaves and comes back, the pieces hang together along the edge of the circle. */
export function clipRing(ring: Ring, convex: Ring): Ring {
  let pts: number[] = Array.from(ring);
  for (let e = 0, m = convex.length; e < m && pts.length; e += 2) {
    const ax = convex[e], ay = convex[e + 1], dx = convex[(e + 2) % m] - ax, dy = convex[(e + 3) % m] - ay;
    const out: number[] = [];
    let px = pts[pts.length - 2], py = pts[pts.length - 1], ps = dx * (py - ay) - dy * (px - ax);
    for (let i = 0; i < pts.length; i += 2) {
      const x = pts[i], y = pts[i + 1], s = dx * (y - ay) - dy * (x - ax);
      if ((s >= 0) !== (ps >= 0)) { const k = ps / (ps - s); out.push(px + k * (x - px), py + k * (y - py)); }
      if (s >= 0) out.push(x, y);
      px = x; py = y; ps = s;
    }
    pts = out;
  }
  return Float64Array.from(pts);
}

export function clipShape(s: Shape, convex: Ring): Shape {
  const out: Shape = [];
  for (const [outer, ...holes] of s) {
    const o = clipRing(outer, convex);
    if (o.length >= 6) out.push([o, ...holes.map((h) => clipRing(h, convex)).filter((h) => h.length >= 6)]);
  }
  return out;
}

export function box(s: Shape): [number, number, number, number] {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [outer] of s) for (let i = 0; i < outer.length; i += 2) {
    x0 = Math.min(x0, outer[i]); x1 = Math.max(x1, outer[i]); y0 = Math.min(y0, outer[i + 1]); y1 = Math.max(y1, outer[i + 1]);
  }
  return [x0, y0, x1, y1];
}

// SVY21 is a transverse Mercator projection on the WGS 84 ellipsoid (Singapore Land Authority).
const A = 6378137, F = 1 / 298.257223563, LAT0 = (1.3666666666666667 * Math.PI) / 180, LON0 = (103.83333333333333 * Math.PI) / 180, E0 = 28001.642, N0 = 38744.572;
const E2 = F * (2 - F), E4 = E2 * E2, E6 = E4 * E2;
const meridian = (p: number) => A * ((1 - E2 / 4 - (3 * E4) / 64 - (5 * E6) / 256) * p - ((3 * E2) / 8 + (3 * E4) / 32 + (45 * E6) / 1024) * Math.sin(2 * p)
  + ((15 * E4) / 256 + (45 * E6) / 1024) * Math.sin(4 * p) - ((35 * E6) / 3072) * Math.sin(6 * p));
const M0 = meridian(LAT0), MU = A * (1 - E2 / 4 - (3 * E4) / 64 - (5 * E6) / 256), E1 = (1 - Math.sqrt(1 - E2)) / (1 + Math.sqrt(1 - E2));

/** SVY21 metres to [longitude, latitude] in degrees. */
export function toLonLat(x: number, y: number): [number, number] {
  const mu = (M0 + y - N0) / MU;
  const p = mu + ((3 * E1) / 2 - (27 * E1 ** 3) / 32) * Math.sin(2 * mu) + ((21 * E1 ** 2) / 16 - (55 * E1 ** 4) / 32) * Math.sin(4 * mu)
    + ((151 * E1 ** 3) / 96) * Math.sin(6 * mu) + ((1097 * E1 ** 4) / 512) * Math.sin(8 * mu);
  const s = Math.sin(p), c = Math.cos(p), t = Math.tan(p) ** 2, ep = E2 / (1 - E2), k = ep * c * c;
  const nu = A / Math.sqrt(1 - E2 * s * s), rho = (A * (1 - E2)) / (1 - E2 * s * s) ** 1.5, d = (x - E0) / nu;
  const lat = p - ((nu * Math.tan(p)) / rho) * ((d * d) / 2 - ((5 + 3 * t + 10 * k - 4 * k * k - 9 * ep) * d ** 4) / 24
    + ((61 + 90 * t + 298 * k + 45 * t * t - 252 * ep - 3 * k * k) * d ** 6) / 720);
  const lon = LON0 + (d - ((1 + 2 * t + k) * d ** 3) / 6 + ((5 - 2 * k + 28 * t - 3 * k * k + 8 * ep + 24 * t * t) * d ** 5) / 120) / c;
  return [(lon * 180) / Math.PI, (lat * 180) / Math.PI];
}
