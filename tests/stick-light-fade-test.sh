#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
FADE="$ROOT/system_files/usr/libexec/armada/stick-light-fade"
[[ -x "$FADE" ]]
bash -n "$FADE"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

leds="$tmp/sys/class/leds"
mkdir -p "$leds/l:r1" "$leds/r:b2" "$leds/mmc0::" "$tmp/bin"
echo 0 >"$leds/mmc0::/brightness"
# Records the l:r1 level at every pause; a blank pre hook can land at step $STOP_AT.
cat >"$tmp/bin/sleep" <<EOF2
#!/usr/bin/env bash
cat "$leds/l:r1/brightness" >>"$tmp/levels"
[[ -n "\${STOP_AT:-}" && "\$(wc -l <"$tmp/levels")" == "\$STOP_AT" ]] &&
    ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_RUN_DIR="$tmp/run" bash "$FADE" off
exit 0
EOF2
printf '#!/usr/bin/env bash\nprintf "%%s\n" "$*" >>"%s/systemctl"\n' "$tmp" >"$tmp/bin/systemctl"
# Emits one PrepareForSleep, as gdbus monitor would.
printf '#!/usr/bin/env bash\necho "/org/freedesktop/login1: org.freedesktop.login1.Manager.PrepareForSleep (true,)"\n' >"$tmp/bin/gdbus"
chmod +x "$tmp/bin"/*

fade() {
    ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_RUN_DIR="$tmp/run" ARMADA_SLEEP="$tmp/bin/sleep" \
        ARMADA_SYSTEMCTL="$tmp/bin/systemctl" ARMADA_GDBUS="$tmp/bin/gdbus" \
        ARMADA_LIGHT_FADE_OUT_STEPS=4 ARMADA_LIGHT_FADE_IN_STEPS=4 bash "$FADE" "$@"
    wait
}
set_leds() { echo "$1" >"$leds/l:r1/brightness"; echo "$2" >"$leds/r:b2/brightness"; }
levels() { tr '\n' ' ' <"$tmp/levels"; rm -f "$tmp/levels"; }

# Sleep requested: watcher stopped, a pause, then down to 0 easing in.
set_leds 100 40
fade monitor
sleep 0.2
[[ "$(<"$tmp/systemctl")" == "stop armada-rgb-brightness-watch.service" ]]
[[ "$(levels)" == "100 56 25 6 " ]]
[[ "$(<"$leds/l:r1/brightness")" == 0 && "$(<"$leds/r:b2/brightness")" == 0 ]]

# The pre hook keeps the lit levels; wake rises on the screen curve and hands back.
fade off
[[ "$(<"$tmp/run/stick-lights")" == "$leds/l:r1 100"$'\n'"$leds/r:b2 40" ]]
rm -f "$tmp/systemctl"
fade fade-in
[[ "$(levels)" == "44 75 94 " && "$(<"$leds/l:r1/brightness")" == 100 && "$(<"$leds/r:b2/brightness")" == 40 ]]
[[ ! -e "$tmp/run/stick-lights" && "$(<"$tmp/systemctl")" == "start --no-block armada-rgb-brightness-watch.service" ]]

# A pre hook during the fade blanks at once and the fade writes nothing after.
STOP_AT=2 fade monitor
sleep 0.2
[[ "$(levels)" == "100 56 " && "$(<"$leds/l:r1/brightness")" == 0 ]]
[[ "$(head -1 "$tmp/run/stick-lights")" == "$leds/l:r1 100" ]]
fade fade-in >/dev/null; rm -f "$tmp/levels"

# A sleep with no fade (no animation) is blanked by the pre hook alone.
set_leds 80 20
fade off
[[ "$(<"$leds/l:r1/brightness")" == 0 && "$(head -1 "$tmp/run/stick-lights")" == "$leds/l:r1 80" ]]
# Asleep again after a dark wake: the saved levels hold.
fade monitor; sleep 0.2; fade off
[[ "$(head -1 "$tmp/run/stick-lights")" == "$leds/l:r1 80" ]]
fade fade-in; rm -f "$tmp/levels"
[[ "$(<"$leds/l:r1/brightness")" == 80 ]]

# Lights already off: nothing saved, nothing to fade in.
set_leds 0 0
fade off
fade fade-in
[[ "$(<"$leds/l:r1/brightness")" == 0 ]]

echo "stick light fade test passed"
