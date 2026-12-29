import assert from "node:assert/strict";
import test from "node:test";
import { elements } from "./helpers/elements.ts";
import { loadModule } from "./helpers/loadModule.ts";

function setup() {
  const slots: any[] = [];
  let cursor = 0;
  const effects: Array<() => void> = [];
  let modal: any;
  let tree: any;
  let resetResult: () => Promise<any> = async () => ({ supported: true, canApply: true, controls: {} });
  let saveResult: () => Promise<any> = async () => ({ supported: true, canApply: true, controls: {} });
  const components = (names: string[]) => Object.fromEntries(names.map((name) => [name, name]));
  const exports = loadModule("components/Calibration.tsx", (id: string) => {
    if (id === "@decky/ui") return components(["DialogButton", "DialogButtonPrimary", "ProgressBar"]);
    if (id === "./ArmadaModalRoot") return components(["ArmadaModalRoot", "ArmadaDialogBody", "ArmadaDialogHeader", "ArmadaDialogFooter"]);
    if (id === "./widgets") return components(["SupportingText"]);
    if (id === "./modalFocusView") return { showArmadaModal: (view: any) => { modal = view; } };
    if (id === "../i18n") return { t: (key: string) => key };
    if (id === "../lib/calibration") return { normalizedValue: () => 0, triggerPercent: () => 0 };
    if (id === "../backend") return {
      beginCalibrationSession: async () => {},
      endCalibrationSession: async () => {},
      getControllerState: async () => ({ supported: true, canApply: true, controls: {} }),
      startCalibrationRecording: async () => ({ supported: true, canApply: true, controls: {}, progress: { ready: true } }),
      saveCalibration: () => saveResult(),
      resetCalibration: () => resetResult(),
    };
    if (id === "react") return {
      useState: (initial: any) => {
        const index = cursor++;
        if (!(index in slots)) slots[index] = typeof initial === "function" ? initial() : initial;
        return [slots[index], (next: any) => { slots[index] = typeof next === "function" ? next(slots[index]) : next; }];
      },
      useRef: (initial: any) => {
        const index = cursor++;
        if (!(index in slots)) slots[index] = { current: initial };
        return slots[index];
      },
      useEffect: (effect: () => void) => {
        const index = cursor++;
        if (!(index in slots)) { slots[index] = true; effects.push(effect); }
      },
    };
  }, { window: { setInterval: () => 0, clearInterval: () => {} } });
  const render = () => {
    cursor = 0;
    tree = modal.type(modal.props);
    for (const effect of effects.splice(0)) effect();
  };
  const button = (text: string) => elements(tree).find((item) => typeof item.type === "string" && item.type.startsWith("DialogButton") && item.props.children === text)!.props;
  const errorText = () => {
    const note = elements(tree).find((item) => item.type === "SupportingText" && item.props.className === "armada-note-error");
    return note ? [note.props.children].flat().join("") : null;
  };
  return {
    open: () => { exports.openCalibration(); render(); },
    settle: async () => { await new Promise((resolve) => setImmediate(resolve)); render(); },
    button, errorText,
    failReset: (message: string) => { resetResult = async () => { throw new Error(message); }; },
    failSave: (message: string) => { saveResult = async () => { throw new Error(message); }; },
    passReset: () => { resetResult = async () => ({ supported: true, canApply: true, controls: {} }); },
  };
}

test("a failed reset is shown and cleared by the next successful action", async () => {
  const app = setup();
  app.open();
  await app.settle();
  assert.equal(app.errorText(), null);
  app.failReset("could not write update_params");
  await app.button("calibration.resetDefaults").onClick();
  await app.settle();
  assert.equal(app.errorText(), "calibration.error: Error: could not write update_params");
  app.passReset();
  await app.button("calibration.resetDefaults").onClick();
  await app.settle();
  assert.equal(app.errorText(), null);
});

test("a failed save is shown after returning to idle", async () => {
  const app = setup();
  app.open();
  await app.settle();
  await app.button("calibration.start").onClick();
  await app.settle();
  app.failSave("could not read the current controller calibration");
  await app.button("calibration.save").onClick();
  await app.settle();
  assert.ok(app.button("calibration.start"), "modal returned to the idle phase");
  assert.equal(app.errorText(), "calibration.error: Error: could not read the current controller calibration");
});
