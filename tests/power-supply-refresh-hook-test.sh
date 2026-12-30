#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
HOOK="$ROOT/system_files/usr/lib/systemd/system-sleep/36-armada-power-supply-refresh"
[[ -x "$HOOK" ]]
bash -n "$HOOK"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
printf '#!/usr/bin/env bash\nprintf "%%s\n" "$*" >>"%s/log"\n' "$tmp" >"$tmp/udevadm"
chmod +x "$tmp/udevadm"

ARMADA_UDEVADM="$tmp/udevadm" bash "$HOOK" pre suspend
[[ ! -e "$tmp/log" ]]
ARMADA_UDEVADM="$tmp/udevadm" bash "$HOOK" post suspend
[[ "$(<"$tmp/log")" == "trigger --action=change --subsystem-match=power_supply" ]]
# A failing udevadm does not fail the sleep.
ARMADA_UDEVADM=false bash "$HOOK" post suspend

printf 'power supply refresh hook test passed\n'
