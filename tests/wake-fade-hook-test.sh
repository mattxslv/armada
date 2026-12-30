#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
HOOK="$ROOT/system_files/usr/lib/systemd/system-sleep/46-armada-wake-fade"
[[ -x "$HOOK" ]]
bash -n "$HOOK"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

bl="$tmp/sys/class/backlight/panel"
mkdir -p "$bl" "$tmp/bin"
# Records every level written to the panel.
printf '#!/usr/bin/env bash\ncat "%s/brightness" >>"%s/levels"\n' "$bl" "$tmp" >"$tmp/bin/sleep"
# Runs the ramp in place, as systemd-run would.
printf '#!/usr/bin/env bash\nshift 5\n"$@"\n' >"$tmp/bin/systemd-run"
chmod +x "$tmp/bin"/*

hook() {
    ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_RUN_DIR="$tmp/run" ARMADA_SLEEP="$tmp/bin/sleep" \
        ARMADA_SYSTEMD_RUN="$tmp/bin/systemd-run" ARMADA_SLEEP_GUARD="${GUARD:-false}" \
        bash "$HOOK" "$@" suspend
}

# Sleep saves the level and darkens the panel.
echo 800 >"$bl/brightness"
hook pre
[[ "$(<"$bl/brightness")" == 0 && "$(<"$tmp/run/wake-brightness")" == 800 ]]

# Wake rises through the steps to the saved level.
rm -f "$tmp/levels"
hook post
[[ "$(tr '\n' ' ' <"$tmp/levels")" == "240 440 600 704 768 " ]]
[[ "$(<"$bl/brightness")" == 800 && ! -e "$tmp/run/wake-brightness" ]]

# A shutdown or sleep-again wake stays dark and keeps the level for later.
hook pre
GUARD=true hook post
[[ "$(<"$bl/brightness")" == 0 && "$(<"$tmp/run/wake-brightness")" == 800 ]]
hook pre
[[ "$(<"$tmp/run/wake-brightness")" == 800 ]]
hook post
[[ "$(<"$bl/brightness")" == 800 ]]

# A very low level never ramps through 0.
echo 2 >"$bl/brightness"
hook pre
rm -f "$tmp/levels"
hook post
[[ "$(tr '\n' ' ' <"$tmp/levels")" == "1 1 2 2 2 " && "$(<"$bl/brightness")" == 2 ]]

# Only suspend is handled.
echo 500 >"$bl/brightness"
ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_RUN_DIR="$tmp/run" bash "$HOOK" pre hibernate
[[ "$(<"$bl/brightness")" == 500 ]]

echo "wake fade hook test passed"
