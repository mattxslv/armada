#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
HOOK="$ROOT/system_files/usr/lib/systemd/system-sleep/45-armada-rgb"
[[ -x "$HOOK" ]]
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

rgb="$tmp/armada-rgb"
calls="$tmp/calls"
printf '%s\n' \
    '#!/usr/bin/env bash' \
    'printf '\''%s\n'\'' "$*" >>"$CALLS"' \
    'exit "${RGB_STATUS:-0}"' \
    >"$rgb"
printf '%s\n' \
    '#!/usr/bin/env bash' \
    'printf '\''systemctl %s\n'\'' "$*" >>"$CALLS"' \
    >"$tmp/systemctl"
printf '%s\n' \
    '#!/usr/bin/env bash' \
    'printf '\''lights %s\n'\'' "$*" >>"$CALLS"' \
    >"$tmp/lights"
printf '%s\n' \
    '#!/usr/bin/env bash' \
    'printf '\''run %s\n'\'' "$*" >>"$CALLS"' \
    >"$tmp/systemd-run"
chmod +x "$rgb" "$tmp/systemctl" "$tmp/lights" "$tmp/systemd-run"
mkdir -p "$tmp/run"

watcher=armada-rgb-brightness-watch.service
sleep_calls="systemctl stop $watcher"$'\n'sleep$'\n'"lights off"
wake_calls=wake$'\n'"systemctl start --no-block $watcher"

run_hook() {
    rm -f -- "$calls"
    env PATH="$tmp:$PATH" ARMADA_RGB="$rgb" CALLS="$calls" ARMADA_SLEEP_GUARD="${GUARD:-false}" \
        ARMADA_STICK_LIGHT_FADE="$tmp/lights" ARMADA_SYSTEMD_RUN="$tmp/systemd-run" ARMADA_RUN_DIR="$tmp/run" \
        bash "$HOOK" "$@" 2>"$tmp/hook.log"
}

run_hook pre suspend
[[ "$(<"$calls")" == "$sleep_calls" ]]

run_hook post suspend
[[ "$(<"$calls")" == "$wake_calls" ]]

# A wake that only powers off or sleeps again leaves the light off.
GUARD=true run_hook post suspend
[[ ! -e "$calls" ]]
GUARD=true run_hook pre suspend
[[ "$(<"$calls")" == "$sleep_calls" ]]

run_hook pre hibernate
[[ ! -e "$calls" ]]
run_hook post hibernate
[[ ! -e "$calls" ]]

RGB_STATUS=1 run_hook pre suspend
[[ "$(<"$calls")" == "$sleep_calls" ]]
grep -q 'armada-rgb sleep failed' "$tmp/hook.log"
RGB_STATUS=1 run_hook post suspend
[[ "$(<"$calls")" == "$wake_calls" ]]
grep -q 'armada-rgb wake failed' "$tmp/hook.log"

# Saved stick lights: the wake fade starts the watcher instead.
echo "x 5" >"$tmp/run/stick-lights"
run_hook post suspend
[[ "$(<"$calls")" == wake$'\n'"run --no-block --quiet --collect --unit=armada-stick-light-fade-in $tmp/lights fade-in" ]]
rm "$tmp/run/stick-lights"

bash -n "$HOOK"
printf 'rgb sleep hook test passed\n'
