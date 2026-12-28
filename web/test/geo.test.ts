import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { circle, clipShape, ringArea, shapeArea, toLonLat, type Ring } from "../src/geo.ts";

const ring = (...p: number[]): Ring => Float64Array.from(p);

test("areas with holes", () => {
  assert.equal(ringArea(ring(0, 0, 10, 0, 10, 10, 0, 10)), 100);
  assert.equal(shapeArea([[ring(0, 0, 10, 0, 10, 10, 0, 10), ring(2, 2, 2, 4, 4, 4, 4, 2)]]), 96);
});

test("the circle has 64 sides, like that of PostGIS", () => {
  assert.equal(circle(0, 0, 1).length, 128);
  assert.ok(Math.abs(ringArea(circle(5, 7, 100)) - 32 * 1e4 * Math.sin(Math.PI / 32)) < 1e-6);
});

test("clipping: inside, outside, across, and a ring that comes in twice", () => {
  const c = circle(0, 0, 100), square = (x: number, y: number, s: number) => ring(x, y, x + s, y, x + s, y + s, x, y + s);
  assert.equal(shapeArea(clipShape([[square(-10, -10, 20)]], c)), 400);
  assert.equal(clipShape([[square(200, 200, 20)]], c).length, 0);
  assert.ok(Math.abs(shapeArea(clipShape([[square(0, -500, 1000)]], c)) - ringArea(c) / 2) < 1e-6);
  const u = ring(-20, 0, -10, 0, -10, 300, 10, 300, 10, 0, 20, 0, 20, 400, -20, 400);     // both legs of the U are in the circle, its top is not
  const legs = shapeArea(clipShape([[u]], c)), one = shapeArea(clipShape([[ring(-20, 0, -10, 0, -10, 400, -20, 400)]], c));
  assert.ok(Math.abs(legs - 2 * one) < 1e-6 && one > 900 && one < 1000);
  assert.ok(Math.abs(shapeArea(clipShape([[square(-500, -500, 1000), square(-10, -10, 20)]], c)) - (ringArea(c) - 400)) < 1e-6);
});

test("SVY21 to longitude and latitude, against PROJ", () => {
  for (const [x, y, lon, lat] of JSON.parse(readFileSync(new URL("../public/data/proj.json", import.meta.url), "utf-8"))) {
    const [a, b] = toLonLat(x, y);
    assert.ok(Math.abs(a - lon) < 2e-9 && Math.abs(b - lat) < 2e-9, `${x} ${y}: ${a} ${b} is not ${lon} ${lat}`);
  }
});
