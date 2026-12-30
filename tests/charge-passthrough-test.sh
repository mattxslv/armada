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
echo 70 >"$bat/charge_control_start_threshold"; echo 80 >"$bat/charge_control_end_threshold"
echo 72 >"$bat/capacity"; echo 1 >"$usb/online"

tool() {
    ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_CHARGING_CONFIG="$tmp/etc/charging.conf" \
        ARMADA_CHARGING_SAVED="$tmp/var/thresholds" ARMADA_RUN_DIR="$tmp/run" bash "$TOOL" "$@"
}
thresholds() { echo "$(<"$bat/charge_control_start_threshold") $(<"$bat/charge_control_end_threshold")"; }

[[ "$(tool status)" == '{"supported": true, "enabled": false}' ]]

# Disabled: plug events change nothing.
tool apply
[[ "$(thresholds)" == "70 80" ]]

# Enabling while plugged in holds the current level.
tool enable
[[ "$(tool status)" == '{"supported": true, "enabled": true}' ]]
[[ "$(thresholds)" == "67 72" ]]
[[ "$(<"$tmp/var/thresholds")" == "70 80" ]]

# Repeated events while still plugged in keep the hold where it was.
echo 74 >"$bat/capacity"
tool apply
[[ "$(thresholds)" == "67 72" ]]

# Unplug, drain, replug: hold at the new level; below 55 it charges to 55.
echo 0 >"$usb/online"; tool apply
echo 60 >"$bat/capacity"; echo 1 >"$usb/online"; tool apply
[[ "$(thresholds)" == "55 60" ]]
echo 0 >"$usb/online"; tool apply
echo 30 >"$bat/capacity"; echo 1 >"$usb/online"; tool apply
[[ "$(thresholds)" == "50 55" ]]

# Disabling restores the thresholds saved at enable time.
tool disable
[[ "$(thresholds)" == "70 80" ]]
[[ ! -e "$tmp/var/thresholds" ]]
[[ "$(tool status)" == '{"supported": true, "enabled": false}' ]]

# No charge control: unsupported, and enable fails.
rm "$bat/charge_control_end_threshold"
[[ "$(tool status)" == '{"supported": false, "enabled": false}' ]]
! tool enable 2>/dev/null

printf 'charge passthrough test passed\n'
