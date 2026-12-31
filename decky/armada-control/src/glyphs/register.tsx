import { beforePatch, findModuleExport } from "@decky/ui";
import { getDeviceId } from "../backend";
import { DeviceDrawing } from "./DeviceDrawing";
import { deviceDrawings } from "./devices";

// Steam minifies its names, so components are found by strings they keep.
function findComponent(...markers: string[]) {
  return findModuleExport((value) => typeof value === "function"
    && markers.every((marker) => value.toString().includes(marker)));
}

// The configurator outline is a CSS background, so its class comes from that rule.
function findOutlineClass() {
  for (const sheet of Array.from(document.styleSheets)) {
    // Cross-origin sheets throw on read.
    let rules: CSSRule[] = [];
    try { rules = Array.from(sheet.cssRules); } catch { continue; }
    for (const rule of rules as CSSStyleRule[]) {
      const match = rule.selectorText?.match(/\.controller_steamos_handheld \.([\w-]+)$/);
      if (match && rule.style.backgroundImage.includes("controller_config")) return match[1];
    }
  }
  return undefined;
}

// "viewBox" keeps the test drawing off the component that picks a drawing per
// controller type, which passes the same props on.
const TEST_MARKERS = ["touchpadLeftTouchPressure", "highlightL4Grip", "viewBox"];
const LAUNCH_MARKERS = ["ThumbstickMoveAnimation", "highlightAButton"];
// The outline's stylesheet can also arrive late; it is read again at most this often.
const OUTLINE_RETRY_MS = 5000;

function patchDrawings(svg: string) {
  // Steam loads these screens' code on first use, so a plugin (re)loaded
  // before then finds none of them up front. Components not found then are
  // recognised as they first render; each new component is read once.
  let testDrawing: unknown = findComponent(...TEST_MARKERS);
  let launchDrawing: unknown = findComponent(...LAUNCH_MARKERS);
  let outlineClass = findOutlineClass();
  let outlineLookup = Date.now();
  const seen = new WeakSet<Function>();
  const recognise = (type: unknown) => {
    if (typeof type !== "function" || seen.has(type)) return;
    seen.add(type);
    const source = type.toString();
    if (!testDrawing && TEST_MARKERS.every((marker) => source.includes(marker))) testDrawing = type;
    if (!launchDrawing && LAUNCH_MARKERS.every((marker) => source.includes(marker))) launchDrawing = type;
  };

  // Steam's handheld drawing only gets the D-pad as a whole, so the directions
  // are read from its controller store.
  const TestDrawing = (props: Record<string, unknown>) => {
    const input = window.ControllerStore?.ControllerSupportFlowState;
    return (
      <DeviceDrawing svg={svg} variant="test" state={{
        ...props,
        highlightDPadUp: input?.bDPadUp,
        highlightDPadDown: input?.bDPadDown,
        highlightDPadLeft: input?.bDPadLeft,
        highlightDPadRight: input?.bDPadRight,
      }} />
    );
  };
  const LaunchDrawing = ({ animationName }: { animationName?: string }) =>
    <DeviceDrawing svg={svg} variant="launch" animation={animationName} />;

  const replace = (args: any[]) => {
    const [type, props] = args;
    if (!testDrawing || !launchDrawing) recognise(type);
    if (!outlineClass && Date.now() - outlineLookup >= OUTLINE_RETRY_MS) {
      outlineLookup = Date.now();
      outlineClass = findOutlineClass();
    }
    if (testDrawing && type === testDrawing) {
      args[0] = TestDrawing;
    } else if (launchDrawing && type === launchDrawing
      // The launch screen is the only place that passes no input state.
      && Object.keys(props).every((key) => key === "className" || key === "animationName")) {
      args[0] = LaunchDrawing;
    } else if (outlineClass && type === "div" && !props.children
      && typeof props.className === "string" && props.className.split(" ").includes(outlineClass)) {
      // Scoped to Steam's handheld type so external controllers keep their art.
      const scope = `.controller_steamos_handheld .${outlineClass}`;
      args[1] = {
        ...props,
        children: (
          <>
            <style>{`.${outlineClass} > .armada-drawing { display: none; }
              ${scope} { background-image: none !important; }
              ${scope} > .armada-drawing { display: flex; }`}</style>
            <DeviceDrawing svg={svg} variant="outline" />
          </>
        ),
      };
    }
  };

  // Every element Steam renders passes through here, so a failure must leave
  // Steam's own element in place.
  let warned = false;
  const guarded = (args: any[]) => {
    try {
      replace(args);
    } catch (error) {
      if (!warned) console.warn("armada: device drawing skipped", error);
      warned = true;
    }
  };

  const jsx = (window as any).SP_JSX;
  const patches = [beforePatch(jsx, "jsx", guarded), beforePatch(jsx, "jsxs", guarded)];
  return () => patches.forEach((patch) => patch.unpatch());
}

export function registerDeviceDrawings() {
  let cancelled = false;
  let unpatch = () => {};
  getDeviceId()
    .then((id) => {
      const svg = deviceDrawings[id];
      if (svg && !cancelled) unpatch = patchDrawings(svg);
    })
    .catch((error) => console.warn("armada: device drawings unavailable", error));
  return () => {
    cancelled = true;
    unpatch();
  };
}
