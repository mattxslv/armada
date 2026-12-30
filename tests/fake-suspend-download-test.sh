#!/usr/bin/env bash
# Sleeping during a Steam download keeps Steam running until the download
# ends, stalls or the battery runs low; then the full sleep follows.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$ROOT/system_files/usr/libexec/armada/fake-suspend"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

eval "$(sed -n '/^DL_HOLD=0/,/^DL_TICK=/p' "$SCRIPT")"
eval "$(sed -n '/^steam_updating() {/,/^}/p; /^rx_bytes() {/,/^}/p; /^battery_low() {/,/^}/p; /^download_hold_start() {/,/^}/p; /^download_tick() {/,/^}/p' "$SCRIPT")"

fail() { echo "FAIL: $*" >&2; exit 1; }
log() { :; }
SETTLED=0
settle() { SETTLED=$((SETTLED + 1)); }

STEAM_DIR="$WORK/steam" SYSFS="$WORK/sys" SAVE_DIR="$WORK/save"
DL_TICK=0
mkdir -p "$STEAM_DIR/logs" "$SAVE_DIR" "$SYSFS/class/net/wlan0/statistics" \
    "$SYSFS/class/net/lo/statistics" "$SYSFS/class/power_supply/battery" "$SYSFS/class/power_supply/usb"
LOG="$STEAM_DIR/logs/content_log.txt"
echo Battery >"$SYSFS/class/power_supply/battery/type"
echo 80 >"$SYSFS/class/power_supply/battery/capacity"
echo USB >"$SYSFS/class/power_supply/usb/type"
echo 0 >"$SYSFS/class/power_supply/usb/online"
echo 1000 >"$SYSFS/class/net/wlan0/statistics/rx_bytes"
echo 999999999 >"$SYSFS/class/net/lo/statistics/rx_bytes"
rx() { echo "$1" >"$SYSFS/class/net/wlan0/statistics/rx_bytes"; }
state() { echo "[2026-12-30 23:33:32] AppID $1 state changed : $2" >>"$LOG"; }

[[ "$(rx_bytes)" == 1000 ]] || fail "rx_bytes counted loopback"

# Nothing updating: no hold.
state 10 "Fully Installed,"
download_hold_start && fail "held with no download"

# A running update holds, and keeps holding while bytes arrive.
state 20 "Update Required,Update Queued,Update Running,Update Started,"
download_hold_start || fail "no hold while Steam downloads"
[[ -e "$SAVE_DIR/download" ]] || fail "no hold marker"
rx 999999
download_tick && fail "hold ended mid-download"
(( DL_HOLD == 1 && SETTLED == 0 )) || fail "settled mid-download"

# The update finishing ends the hold into the full sleep.
state 20 "Fully Installed,"
download_tick || fail "hold outlived the download"
(( DL_HOLD == 0 && SETTLED == 1 )) || fail "no full sleep after the download"
[[ ! -e "$SAVE_DIR/download" ]] || fail "hold marker left behind"

# Low battery: no hold, unless charging.
state 30 "Update Running,"
echo 10 >"$SYSFS/class/power_supply/battery/capacity"
download_hold_start && fail "held on a low battery"
echo 1 >"$SYSFS/class/power_supply/usb/online"
download_hold_start || fail "no hold on a low battery while charging"
echo 0 >"$SYSFS/class/power_supply/usb/online"
download_tick || fail "hold outlived the battery"
(( SETTLED == 2 )) || fail "no full sleep on a low battery"

# A stalled download (no bytes) ends the hold.
echo 80 >"$SYSFS/class/power_supply/battery/capacity"
download_hold_start || fail "no hold"
ARMADA_DOWNLOAD_STALL_SEC=0 download_tick || fail "hold outlived a stall"

# Disabled by setting.
ARMADA_SLEEP_DOWNLOADS=0 download_hold_start && fail "held while disabled"

echo "fake-suspend download test passed"
