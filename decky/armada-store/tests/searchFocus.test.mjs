import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../src/Content.tsx", import.meta.url), "utf8");

test("a new Android search places focus on the search field", () => {
  const start = source.indexOf("const searchAndroid");
  const body = source.slice(start, source.indexOf("if (category === \"added\")", start));
  assert.match(body, /const changes = category \? androidScreen !== "category" \|\| androidSearch\.category !== category : androidScreen !== "search";/);
  assert.match(body, /if \(changes\) androidFocus = \{ target: category \? null : "search" \}/);
  assert.ok(source.includes('data-focus-id="search"'));
});
