#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
HOOK="$ROOT/system_files/usr/lib/systemd/system-sleep/30-armada-wifi-unbind"
[[ -x "$HOOK" ]]
bash -n "$HOOK"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

drv="$tmp/sys/bus/pci/drivers/ath12k_wifi7_pci"
dev=0000:01:00.0
mkdir -p "$drv"
printf '%s\n' '#!/usr/bin/env bash' 'printf "ARMADA_WIFI_SLEEP_UNBIND=%q\n" "${UNBIND:-}"' >"$tmp/device-env"
chmod +x "$tmp/device-env"

run_hook() {
    : >"$drv/unbind"; : >"$drv/bind"
    ARMADA_DEVICE_ENV="$tmp/device-env" ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_RUN_DIR="$tmp/run" \
        bash "$HOOK" "$@"
}

# Disabled devices are left alone.
mkdir "$drv/$dev"
UNBIND= run_hook pre suspend
[[ ! -s "$drv/unbind" && ! -e "$tmp/run/wifi-unbound" ]]

UNBIND=1 run_hook pre hibernate
[[ ! -s "$drv/unbind" ]]

UNBIND=1 run_hook pre suspend
[[ "$(<"$drv/unbind")" == "$dev" ]]
[[ "$(<"$tmp/run/wifi-unbound")" == "$drv $dev" ]]

# The kernel removes the link on unbind; post binds it back once.
rmdir "$drv/$dev"
UNBIND=1 run_hook post suspend
[[ "$(<"$drv/bind")" == "$dev" ]]
[[ ! -e "$tmp/run/wifi-unbound" ]]

# Nothing recorded, nothing bound.
UNBIND=1 run_hook post suspend
[[ ! -s "$drv/bind" ]]

printf 'wifi unbind sleep hook test passed\n'
