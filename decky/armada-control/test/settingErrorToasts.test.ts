import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

// configMutation swallows apply errors after rolling back, so a call site without an
// error callback flips the toggle back with no message.
const sites: Array<[string, string, string]> = [
  ["../src/tabs/Settings.tsx", "saveSshEnabled", "settings.sshError"],
  ["../src/tabs/Settings.tsx", "saveMtpEnabled", "settings.usbFileTransferError"],
  ["../src/tabs/Controller.tsx", "saveControllerType", "controller.emulationError"],
];

for (const [file, mutation, key] of sites) {
  test(`${mutation} reports failures with ${key}`, async () => {
    const source = await readFile(new URL(file, import.meta.url), "utf8");
    const call = source.indexOf(`${mutation}(config, setConfig,`);
    assert.notEqual(call, -1, `${mutation} call not found in ${file}`);
    const body = source.slice(call, source.indexOf(";", source.indexOf("})", call)));
    assert.match(body, /\(error\) => \{/, `${mutation} has no error callback`);
    assert.ok(body.includes(`t("${key}")`), `${mutation} does not toast ${key}`);
  });
}
