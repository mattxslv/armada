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
# Records each level written; at step $STEER, Steam asks for $STEER_LEVEL.
cat >"$tmp/bin/sleep" <<EOF
#!/usr/bin/env bash
cat "$bl/brightness" >>"$tmp/levels"
n=\$(wc -l <"$tmp/levels")
[[ -n "\${STEER:-}" && "\$n" == "\$STEER" ]] && echo "\$STEER_LEVEL" >"$tmp/run/wake-fade-target"
exit 0
EOF
# Runs the ramp in place, as systemd-run would.
printf '#!/usr/bin/env bash\nshift 5\n"$@"\n' >"$tmp/bin/systemd-run"
chmod +x "$tmp/bin"/*

hook() {
    ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_RUN_DIR="$tmp/run" ARMADA_SLEEP="$tmp/bin/sleep" \
        ARMADA_SYSTEMD_RUN="$tmp/bin/systemd-run" ARMADA_SLEEP_GUARD="${GUARD:-false}" \
        ARMADA_SESSION_USER="$(id -un)" ARMADA_WAKE_FADE_STEPS=4 \
        bash "$HOOK" "$@" suspend
}

# Sleep saves the level and darkens the panel.
echo 800 >"$bl/brightness"
hook pre
[[ "$(<"$bl/brightness")" == 0 && "$(<"$tmp/run/wake-brightness")" == 800 ]]

# Wake rises, easing out, to the saved level; the hand-off file is gone after.
rm -f "$tmp/levels"
hook post
[[ "$(tr '\n' ' ' <"$tmp/levels")" == "350 600 750 800 " ]]
[[ "$(<"$bl/brightness")" == 800 && ! -e "$tmp/run/wake-brightness" && ! -e "$tmp/run/wake-fade-target" ]]

# Steam asks for its own level mid-ramp: the ramp follows it and ends there.
hook pre
rm -f "$tmp/levels"
STEER=1 STEER_LEVEL=400 hook post
[[ "$(tr '\n' ' ' <"$tmp/levels")" == "350 300 375 400 " && "$(<"$bl/brightness")" == 400 ]]
# A request during the last step still wins.
echo 800 >"$bl/brightness"
hook pre
rm -f "$tmp/levels"
STEER=4 STEER_LEVEL=640 hook post
[[ "$(<"$bl/brightness")" == 640 ]]

# A shutdown or sleep-again wake stays dark and keeps the level for later.
echo 800 >"$bl/brightness"
hook pre
GUARD=true hook post
[[ "$(<"$bl/brightness")" == 0 && "$(<"$tmp/run/wake-brightness")" == 800 && ! -e "$tmp/run/wake-fade-target" ]]
hook pre
[[ "$(<"$tmp/run/wake-brightness")" == 800 ]]
hook post
[[ "$(<"$bl/brightness")" == 800 ]]

# A very low level never ramps through 0.
echo 2 >"$bl/brightness"
hook pre
rm -f "$tmp/levels"
hook post
[[ "$(tr '\n' ' ' <"$tmp/levels")" == "1 2 2 2 " && "$(<"$bl/brightness")" == 2 ]]

# Only suspend is handled.
echo 500 >"$bl/brightness"
ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_RUN_DIR="$tmp/run" bash "$HOOK" pre hibernate
[[ "$(<"$bl/brightness")" == 500 ]]

echo "wake fade hook test passed"
