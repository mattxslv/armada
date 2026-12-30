#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
HOOK="$ROOT/system_files/usr/lib/systemd/system-sleep/35-armada-sleep-guard"
[[ -x "$HOOK" ]]
bash -n "$HOOK"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

ps="$tmp/sys/class/power_supply"
bat="$ps/battery" usb="$ps/usb" rtc="$tmp/sys/class/rtc/rtc0/wakealarm"
bl="$tmp/sys/class/backlight/panel"
mkdir -p "$bat" "$usb" "$(dirname -- "$rtc")" "$tmp/bin" "$bl"
echo 0 >"$bl/bl_power"
echo Battery >"$bat/type"; echo USB >"$usb/type"
echo 10000000 >"$bat/charge_full"
: >"$rtc"

for cmd in systemctl systemd-run logger; do
    printf '#!/usr/bin/env bash\nprintf "%s %%s\\n" "$*" >>"$LOG"\n' "$cmd" >"$tmp/bin/$cmd"
done
chmod +x "$tmp/bin"/*
export LOG="$tmp/log"

hook() {
    : >"$LOG"
    PATH="$tmp/bin:$PATH" ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_RUN_DIR="$tmp/run" \
        ARMADA_STATE_DIR="$tmp/state" ARMADA_SLEEP_GUARD_CONFIG="$tmp/sleep-guard.conf" \
        ARMADA_SLEEP_GUARD_HOLD=0 ARMADA_NOW="$NOW" bash "$HOOK" "$@" suspend
}
battery() { echo "$1" >"$bat/charge_counter"; echo "$2" >"$usb/online"; }

# Plugged in: no alarm.
battery 8000000 1; NOW=1000
hook pre
[[ ! -s "$rtc" && ! -e "$tmp/run/sleep-guard" ]]

# On battery: the 24 h cap is sooner than 1%/h down to 10% (70 h).
battery 8000000 0
hook pre
[[ "$(<"$rtc")" == "+86400" ]]
[[ "$(<"$tmp/run/sleep-guard")" == "1000 8000000 87400" ]]

# Woken early by the user: alarm cleared, nothing powered off.
battery 7990000 0; NOW=2000
hook post
[[ "$(<"$rtc")" == 0 && ! -s "$LOG" && ! -e "$tmp/run/sleep-guard" ]]
# Not a shutdown or re-sleep wake.
hook due && exit 1
# Under 30 min asleep teaches nothing.
[[ ! -e "$tmp/state/sleep-drain" ]]

# A 10 h sleep that used 1% teaches 10000 uAh/h.
NOW=10000; battery 8000000 0
hook pre
NOW=46000; battery 7900000 0
hook post
[[ "$(<"$tmp/state/sleep-drain")" == 10000 ]]

# The learned rate sets the deadline: (2000000 - 1000000) uAh at 10000/h = 100 h,
# capped at a configured 48 h; then the battery floor wins at 1% left.
printf 'hours=48\nfloor=10\n' >"$tmp/sleep-guard.conf"
battery 2000000 0
hook pre
[[ "$(<"$rtc")" == "+172800" ]]
battery 1100000 0
hook pre
[[ "$(<"$rtc")" == "+36000" ]]
# Below the floor already: shortest window.
battery 900000 0
hook pre
[[ "$(<"$rtc")" == "+1800" ]]

# Woken by the alarm on battery: power off.
NOW=50000; battery 2000000 0
hook pre
NOW=$(( 50000 + 172800 )); battery 1500000 0
hook post
grep -qx 'systemctl --no-block poweroff' "$LOG"

# The panel goes dark before the shutdown starts.
[[ "$(<"$bl/bl_power")" == 4 ]]
grep -q '^logger -t armada-sleep-guard asleep 2880 min on battery; powering off$' "$LOG"
# The rate averages with what was learned: (500000/48 h + 10000) / 2.
[[ "$(<"$tmp/state/sleep-drain")" == 10208 ]]
# Other hooks see this wake ends in a shutdown, whichever runs first.
hook due

# Woken by the alarm on external power: sleep again, no power off.
NOW=300000; battery 2000000 0
hook pre
NOW=$(( 300000 + 172800 )); battery 2000000 1
hook post
grep -q -- '^systemd-run .*--on-active=10s systemctl suspend$' "$LOG"
grep -q poweroff "$LOG" && exit 1

# Disabled.
printf 'hours=0\n' >"$tmp/sleep-guard.conf"
: >"$rtc"; battery 8000000 0
hook pre
[[ ! -s "$rtc" ]]

printf 'sleep guard hook test passed\n'
