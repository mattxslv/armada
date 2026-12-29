import assert from "node:assert/strict";
import test from "node:test";
import { elements } from "./helpers/elements.ts";
import { loadModule } from "./helpers/loadModule.ts";
import * as fanCurve from "../src/lib/fanCurve.ts";

function setup(initial: string) {
  let curve: any = { label: "Custom", curve: initial, min_pwm: 51, smoothing: 0.5, ramp_up: 255, ramp_down: 255 };
  const slots: any[] = [];
  let cursor = 0;
  const components = (names: string[]) => Object.fromEntries(names.map((name) => [name, name]));
  const exports = loadModule("components/FanCurveEditor.tsx", (id: string) => {
    if (id === "@decky/ui") return components(["DialogButton", "DialogControlsSection", "DialogControlsSectionHeader", "Focusable", "SliderField", "ToggleField"]);
    if (id === "./AnimatedCollapse") return components(["AnimatedCollapse"]);
    if (id === "./FanCurveGraph") return components(["FanCurveGraph"]);
    if (id === "./widgets") return components(["CompactButton", "SupportingText", "TextEdit"]);
    if (id === "../i18n") return { t: (key: string) => key, translateLabel: (label: string) => label };
    if (id === "../lib/fanCurve") return fanCurve;
    if (id === "../lib/util") return { clamp: (value: number, low: number, high: number) => Math.min(high, Math.max(low, value)) };
    if (id === "react") return {
      useState: (initialValue: any) => {
        const index = cursor++;
        if (!(index in slots)) slots[index] = initialValue;
        return [slots[index], (next: any) => { slots[index] = typeof next === "function" ? next(slots[index]) : next; }];
      },
      useRef: (initialValue: any) => {
        const index = cursor++;
        if (!(index in slots)) slots[index] = { current: initialValue };
        return slots[index];
      },
    };
  });
  let tree: any;
  const render = () => {
    cursor = 0;
    tree = exports.FanCurveEditor({ curve, setCurve: (next: any) => { curve = typeof next === "function" ? next(curve) : next; },
      custom: true, profiles: [], currentTemp: null });
    // Expand local function components (PointNumber) so their props are reachable.
    const expand = (node: any): any => {
      if (Array.isArray(node)) return node.map(expand);
      if (!node || typeof node !== "object") return node;
      if (typeof node.type === "function") return { ...node, rendered: expand(node.type(node.props)) };
      return { ...node, props: { ...node.props, children: expand(node.props?.children) } };
    };
    tree = expand(tree);
  };
  const find = (predicate: (node: any) => boolean) => elements(tree).find(predicate)!;
  render();
  return {
    render,
    get curve() { return curve.curve; },
    toggleFanStop: (on: boolean) => { find((n) => n.type === "ToggleField" && n.props.label === "fanCurve.stop").props.onChange(on); render(); },
    stopUntil: (temp: number) => { find((n) => typeof n.type === "function" && n.props.label === "fanCurve.stopUntil").props.onChange(temp); render(); },
    editGraph: (points: any[]) => { find((n) => n.type === "FanCurveGraph").props.onChange(points); render(); },
  };
}

test("editing the curve while fan stop is on survives Stop until and turning fan stop off", () => {
  const app = setup("40:60,70:150,96:255");
  app.toggleFanStop(true);
  const edited = fanCurve.parseCurve(app.curve).map((point) => point.temp === 96 ? { ...point, pwm: 180 } : point);
  app.editGraph(edited);
  app.stopUntil(50);
  assert.ok(app.curve.includes("96:180"), `edit lost after Stop until: ${app.curve}`);
  app.toggleFanStop(false);
  assert.ok(app.curve.includes("96:180"), `edit lost after turning fan stop off: ${app.curve}`);
  assert.ok(!fanCurve.parseCurve(app.curve).some((point) => point.pwm === 0));
});

test("turning fan stop on and off without edits restores the original curve", () => {
  const app = setup("40:60,70:150,96:255");
  app.toggleFanStop(true);
  app.stopUntil(55);
  app.toggleFanStop(false);
  assert.equal(app.curve, fanCurve.formatCurve(fanCurve.parseCurve("40:60,70:150,96:255")));
});
