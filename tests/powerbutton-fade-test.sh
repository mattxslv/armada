#!/usr/bin/env bash
# The power-button sleep mute fades out, and wake fades back in, at the same level.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
eval "$(sed -n '/^powerbutton_fade_out() {/,/^}/p; /^powerbutton_fade_in() {/,/^}/p' \
    "$ROOT/system_files/usr/libexec/armada/powerbuttond")"

LOG=()
VOL=0.50
MUTED=0
wpctl() {
    case "$1" in
        get-volume) echo "Volume: $VOL$( ((MUTED)) && echo ' [MUTED]')" ;;
        set-volume) VOL=$3; LOG+=("vol $3") ;;
        set-mute) MUTED=$3; LOG+=("mute $3") ;;
    esac
}
sleep() { :; }
fail() { echo "FAIL: $*" >&2; exit 1; }

powerbutton_fade_out 52
expected=("vol 0.3500" "vol 0.2500" "vol 0.1650" "vol 0.1000" "vol 0.0500" "vol 0.0200" "mute 1" "vol 0.50")
[[ "${LOG[*]}" == "${expected[*]}" ]] || fail "fade out: ${LOG[*]}"
(( MUTED == 1 )) || fail "not muted after fade out"
[[ "$VOL" == 0.50 ]] || fail "level not restored under mute"

LOG=()
powerbutton_fade_in 52
expected=("vol 0" "mute 0" "vol 0.0200" "vol 0.0500" "vol 0.1000" "vol 0.1650" "vol 0.2500" "vol 0.3500" "vol 0.50")
[[ "${LOG[*]}" == "${expected[*]}" ]] || fail "fade in: ${LOG[*]}"
(( MUTED == 0 )) || fail "still muted after fade in"

# An unreadable level still mutes and unmutes.
wpctl() {
    case "$1" in
        get-volume) return 1 ;;
        set-mute) MUTED=$3; LOG+=("mute $3") ;;
        set-volume) LOG+=("vol $3") ;;
    esac
}
LOG=()
powerbutton_fade_out 52
[[ "${LOG[*]}" == "mute 1" ]] || fail "fallback out: ${LOG[*]}"
LOG=()
powerbutton_fade_in 52
[[ "${LOG[*]}" == "mute 0" ]] || fail "fallback in: ${LOG[*]}"

echo "powerbutton fade test passed"
