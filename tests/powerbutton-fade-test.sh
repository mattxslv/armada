#!/usr/bin/env bash
# The power-button sleep mute fades the playing streams out and wake fades them
# back in; the sink volume never changes, so Steam shows no volume overlay.
set -euo pipefail
export ARMADA_POWERBUTTON_FADE_STEPS=4

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
eval "$(sed -n '/^FADE_STEPS=/p; /^FADE_STEP_SEC=/p; /^declare -A FADE_STREAMS/p;
    /^node_volume() {/,/^}/p; /^fade_level() {/,/^}/p; /^fade_streams() {/,/^}/p;
    /^powerbutton_fade_out() {/,/^}/p; /^powerbutton_fade_in() {/,/^}/p' \
    "$ROOT/system_files/usr/libexec/armada/powerbuttond")"

LOG=()
declare -A VOL=([52]=0.40 [70]=0.80 [71]=1.00)
MUTED=0
STREAMS="70 71"
playback_streams() { printf '%s\n' $STREAMS; }
wpctl() {
    case "$1" in
        get-volume) [[ -n "${VOL[$2]:-}" ]] || return 1; echo "Volume: ${VOL[$2]}" ;;
        set-volume) [[ -n "${VOL[$2]:-}" ]] || return 1; VOL[$2]=$3; LOG+=("$2=$3") ;;
        set-mute) MUTED=$3; LOG+=("mute $3") ;;
    esac
}
sleep() { :; }
fail() { echo "FAIL: $*" >&2; exit 1; }
sorted() { printf '%s\n' "$@" | sort | tr '\n' ' '; }

powerbutton_fade_out 52
[[ "$(sorted "${LOG[@]}")" == "$(sorted 70=0.4500 71=0.5625 70=0.2000 71=0.2500 70=0.0500 71=0.0625 70=0 71=0)" ]] ||
    fail "fade out: ${LOG[*]}"
[[ "${LOG[-1]}" == 7?=0 && "${LOG[-2]}" == 7?=0 ]] || fail "streams silenced before the fade ended"
[[ "${VOL[52]}" == 0.40 ]] || fail "sink volume changed"

LOG=()
powerbutton_fade_in 52
[[ " ${LOG[*]} " != *" mute "* ]] || fail "the sink was muted or unmuted: ${LOG[*]}"
[[ "${VOL[70]}" == 0.80 && "${VOL[71]}" == 1.00 && "${VOL[52]}" == 0.40 ]] ||
    fail "levels after fade in: ${VOL[*]}"
[[ " ${LOG[*]} " == *" 70=0.0500 "*" 70=0.2000 "*" 70=0.4500 "*" 70=0.80 "* ]] || fail "fade in: ${LOG[*]}"

# A stream that ended while asleep is skipped.
powerbutton_fade_out 52
unset "VOL[71]"
LOG=()
powerbutton_fade_in 52
[[ " ${LOG[*]} " != *" 71="* && "${VOL[70]}" == 0.80 ]] || fail "gone stream: ${LOG[*]}"

# Nothing playing: the sink is left alone, so Steam's sleep and wake sounds play.
STREAMS=""
LOG=()
powerbutton_fade_out 52
powerbutton_fade_in 52
(( ${#LOG[@]} == 0 )) || fail "silent: ${LOG[*]}"

echo "powerbutton fade test passed"
