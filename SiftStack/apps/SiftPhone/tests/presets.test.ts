import assert from "node:assert/strict";
import test from "node:test";
import { listPresetsForSoftPhone, presetPage } from "../server/datasift";

test("selection supports partial pages and flat lists", () => {
  const rows = Array.from({length: 56}, (_, i) => ({uuid: String(i), title: "Example " + i}));
  const first = presetPage(rows, 0, 25);
  const middle = presetPage({count: 56, results: rows.slice(25, 50)}, 25, 25);
  const last = presetPage(rows, 50, 25);
  assert.deepEqual([first.more, middle.more, last.more], [true, true, false]);
  assert.deepEqual([...first.results, ...middle.results, ...last.results].map(r => r.uuid), rows.map(r => r.uuid));
  assert.throws(() => presetPage({count: 10, results: []}, 0, 25));
});

test("one call per requested page and a cooldown after a 429", async t => {
  const calls: string[] = [];
  t.mock.method(globalThis, "fetch", async (url: string) => {
    calls.push(url);
    if (calls.length === 1) return Response.json({count: 26, results: [{uuid: "test"}]});
    return new Response("", {status: 429, headers: {"Retry-After":"15"}});
  });
  const page = () => listPresetsForSoftPhone("fake", 25);
  const [first, second] = await Promise.all([page(), page()]);
  assert.deepEqual(first, second);
  assert.equal(calls.length, 1);
  assert.match(calls[0], /offset=25&limit=25/);
  await assert.rejects(page(), /paused/);
  await assert.rejects(page(), /paused/);
  assert.equal(calls.length, 2);
});
