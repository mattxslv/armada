import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../../shared/armada-apps/src/useAppManager.tsx", import.meta.url), "utf8");

test("uninstall leaves the Steam shortcut alone until the job is done", () => {
  const start = source.indexOf("const uninstallFlow");
  assert.notEqual(start, -1);
  const flow = source.slice(start, source.indexOf("};", start));
  assert.ok(!flow.includes("removeFromSteam"), "uninstallFlow removes the shortcut before the job runs");
  assert.ok(!flow.includes("clearShortcutRecord"), "uninstallFlow clears the shortcut record before the job runs");
});

test("a finished uninstall removes the Steam shortcut", () => {
  const done = source.indexOf('toast(app.name, t("common.uninstalled"));');
  assert.notEqual(done, -1);
  const branch = source.slice(done, source.indexOf("prevJobs.current", done));
  assert.ok(branch.includes("removeFromSteam(shortcut)"));
  assert.ok(branch.includes("backend.clearShortcutRecord(app.id)"));
});
