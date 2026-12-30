#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
TOOL="$ROOT/system_files/usr/libexec/armada/charge-passthrough"
[[ -x "$TOOL" ]]
bash -n "$TOOL"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

ps="$tmp/sys/class/power_supply"
bat="$ps/battery" usb="$ps/usb"
mkdir -p "$bat" "$usb"
echo Battery >"$bat/type"; echo USB >"$usb/type"
echo 13000000 >"$bat/constant_charge_current"; echo 13000000 >"$bat/constant_charge_current_max"
echo 72 >"$bat/capacity"; echo 1 >"$usb/online"

tool() {
    ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_CHARGING_CONFIG="$tmp/etc/charging.conf" bash "$TOOL" "$@"
}
current() { cat "$bat/constant_charge_current"; }

[[ "$(tool status)" == '{"supported": true, "enabled": false}' ]]

# Never configured: events leave the charger alone.
echo 5000000 >"$bat/constant_charge_current"
tool apply
[[ "$(current)" == 5000000 ]]
echo 13000000 >"$bat/constant_charge_current"

# Enabled and plugged in: the battery is idle.
tool enable
[[ "$(tool status)" == '{"supported": true, "enabled": true}' ]]
[[ "$(current)" == 0 ]]

# Unplugged: full current, ready for the next plug-in.
echo 0 >"$usb/online"; tool apply
[[ "$(current)" == 13000000 ]]

# Replugged (firmware resets the current): idle again.
echo 1 >"$usb/online"; tool apply
[[ "$(current)" == 0 ]]

# Below the floor it charges, and stops again once the floor is reached.
echo 15 >"$bat/capacity"; tool apply
[[ "$(current)" == 13000000 ]]
echo 20 >"$bat/capacity"; tool apply
[[ "$(current)" == 0 ]]

# Disabled: normal charging.
tool disable
[[ "$(current)" == 13000000 ]]
[[ "$(tool status)" == '{"supported": true, "enabled": false}' ]]
tool apply
[[ "$(current)" == 13000000 ]]

# No charge current control: unsupported, and enable fails.
rm "$bat/constant_charge_current"
[[ "$(tool status)" == '{"supported": false, "enabled": false}' ]]
! tool enable 2>/dev/null

# Reapplied every minute: the firmware rewrites the current while charging.
unit="$ROOT/system_files/usr/lib/systemd/system/armada-charge-passthrough"
grep -qx "ExecStart=/usr/libexec/armada/charge-passthrough apply" "$unit.service"
grep -qx "OnUnitActiveSec=1min" "$unit.timer"
grep -qx "systemctl enable armada-charge-passthrough.timer" "$ROOT/build_files/40-vendor-system-files.sh"

printf 'charge passthrough test passed\n'
