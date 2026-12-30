import aynOdin3 from "./ayn-odin-3.svg?raw";
import aynOdin3Portal from "./ayn-odin-3-portal.svg?raw";

// Keyed by ARMADA_DEVICE_ID. Devices without an entry keep Steam's drawings.
export const deviceDrawings: Record<string, string | undefined> = {
  "ayn-odin-3": aynOdin3,
  "ayn-odin-3-portal": aynOdin3Portal,
};
