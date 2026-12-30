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
# Runs the command in place, as systemd-run would.
printf '#!/usr/bin/env bash
printf "run\n" >>"%s/log"
shift 3
"$@"
' "$tmp" >"$tmp/systemd-run"
chmod +x "$tmp/systemd-run"
export ARMADA_SYSTEMD_RUN="$tmp/systemd-run"

ARMADA_UDEVADM="$tmp/udevadm" bash "$HOOK" pre suspend
[[ ! -e "$tmp/log" ]]
ARMADA_UDEVADM="$tmp/udevadm" bash "$HOOK" post suspend
[[ "$(<"$tmp/log")" == $'run
trigger --action=change --subsystem-match=power_supply' ]]
# Without systemd-run the trigger still happens.
rm -f "$tmp/log"
ARMADA_SYSTEMD_RUN=false ARMADA_UDEVADM="$tmp/udevadm" bash "$HOOK" post suspend
[[ "$(<"$tmp/log")" == "trigger --action=change --subsystem-match=power_supply" ]]
# A failing udevadm does not fail the sleep.
ARMADA_UDEVADM=false bash "$HOOK" post suspend

printf 'power supply refresh hook test passed\n'
