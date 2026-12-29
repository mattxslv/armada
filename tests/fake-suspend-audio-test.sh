#!/usr/bin/env bash
# Wake unmutes the sink fake-suspend muted, even when the default sink changed while asleep.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$ROOT/system_files/usr/libexec/armada/fake-suspend"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

eval "$(sed -n '/^mute_audio() {/,/^}/p; /^unmute_audio() {/,/^}/p' "$SCRIPT")"

SAVE_DIR="$WORK/save"
DEFAULT=52
declare -A MUTED=()
as_session() {
    [[ "$1" == wpctl ]] || return 1
    local node="${3:-}"
    [[ "$node" == @DEFAULT_AUDIO_SINK@ ]] && node="$DEFAULT"
    case "$2" in
        inspect) echo "id $node, type PipeWire:Interface:Node" ;;
        get-volume) echo "Volume: 0.50${MUTED[$node]:+ [MUTED]}" ;;
        set-mute) if [[ "$4" == 1 ]]; then MUTED[$node]=1; else unset "MUTED[$node]"; fi ;;
    esac
}

fail() { echo "FAIL: $*" >&2; exit 1; }

mkdir -p "$SAVE_DIR"
mute_audio
[[ -n "${MUTED[52]:-}" ]] || fail "sleep did not mute the default sink"
DEFAULT=61  # headphones unplugged while asleep
unmute_audio
[[ -z "${MUTED[52]:-}" ]] || fail "the sink muted at sleep stayed muted"
[[ -z "${MUTED[61]:-}" ]] || fail "wake muted another sink"

rm -rf "$SAVE_DIR"; mkdir -p "$SAVE_DIR"
DEFAULT=52; MUTED=([52]=1)
mute_audio
DEFAULT=61
unmute_audio
[[ -n "${MUTED[52]:-}" ]] || fail "a sink the user muted was unmuted on wake"

echo "fake-suspend audio test passed"
