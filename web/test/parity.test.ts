/** The page against the Python tool: the same question must give the same query, the same SQL and the same answer. */
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { Plan, summary, type Load } from "../src/engine.ts";
import { toSql } from "../src/query.ts";
import { Reader } from "../src/reader.ts";

const data = new URL("../public/data/", import.meta.url);
const load: Load = async (p) => JSON.parse(await readFile(new URL(p, data), "utf-8"));
type Case = { q: string; query: Record<string, unknown>; unread: string[]; notes: string[]; sql?: string; summary?: string; n?: number; m2?: number; rows?: (string | number)[][] };
const cases = await load<Case[]>("parity.json");
const { plan, rules } = await Plan.open(load);
const reader = new Reader(rules, plan.names);
const close = (a: number, b: number, what: string) => assert.ok(Math.abs(a - b) <= 0.02 + 1e-6 * Math.abs(b), `${what}: ${a} is not ${b}`);

test("the same reading", () => {
  const wrong = cases.filter((c) => { try { assert.deepEqual({ ...reader.read(c.q).query }, c.query); return false; } catch { return true; } });
  assert.deepEqual(wrong.slice(0, 8).map((c) => ({ q: c.q, python: c.query, page: reader.read(c.q).query })), []);
  assert.ok(cases.length > 1500);
});

test("the same words left over, and the same notes", () => {
  const said = (r: { unread: string[]; notes: string[] }) => [...r.unread, "|", ...r.notes].join();
  assert.deepEqual(cases.filter((c) => said(reader.read(c.q)) !== said(c)).slice(0, 8).map((c) => [c.q, said(c), said(reader.read(c.q))]), []);
});

test("the same SQL", () => {
  assert.deepEqual(cases.filter((c) => c.sql && toSql(reader.read(c.q).query) !== c.sql).slice(0, 3).map((c) => [c.sql, toSql(reader.read(c.q).query)]), []);
});

test("the same answer", async () => {
  let n = 0;
  for (const c of cases) {
    if (!c.sql) continue;
    const a = await plan.run(reader.read(c.q).query);
    assert.equal(a.parcels, c.n, c.q);
    close(a.m2, c.m2!, c.q);
    assert.equal(summary(a), c.summary, c.q);
    if (a.query.op === "list") {
      const t = await plan.table();
      const got = a.rows.slice(0, 60);
      assert.deepEqual(got.map((r) => t.id[r.parcel]), c.rows!.map((r) => r[0]), c.q);
      got.forEach((r, i) => close(r.m2, c.rows![i][1] as number, c.q));
    } else if (a.groups) {
      const got = a.groups.slice(0, 60);
      assert.deepEqual(got.map((g) => [g.name, g.parcels]), c.rows!.map((r) => [r[0], r[1]]), c.q);
      got.forEach((g, i) => close(g.m2, c.rows![i][2] as number, c.q));
    }
    n++;
  }
  assert.ok(n > 700, `${n} answers compared`);
});
