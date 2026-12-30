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

# Stand-ins: systemd-run runs the command inline; the rest log their calls.
bin="$tmp/bin"
mkdir -p "$bin"
cat >"$tmp/systemd-run" <<'EOF'
#!/usr/bin/env bash
printf 'systemd-run %s\n' "$*" >>"$LOG"
while [[ "$1" == --* ]]; do shift; done
exec "$@"
EOF
cat >"$bin/nmcli" <<'EOF'
#!/usr/bin/env bash
printf 'nmcli %s\n' "$*" >>"$LOG"
case "$*" in
    "-g TIMESTAMP,UUID,TYPE connection show")
        printf '%s\n' 300:wired:802-3-ethernet 200:home:802-11-wireless 100:cafe:802-11-wireless ;;
    "-g 802-11-wireless.ssid connection show home") printf '%s\n' 'Home\:Net' ;;
esac
EOF
cat >"$bin/iw" <<'EOF'
#!/usr/bin/env bash
[[ "$*" == "dev wlp1s0 scan dump" ]] || exit 1
[[ -z "${GONE:-}" ]] && printf 'BSS 11:11:11:11:11:11(on wlp1s0)\n\tfreq: 5220.0\n\tSSID: Home:Net\n'
[[ -z "${GONE:-}" ]] && printf 'BSS 22:22:22:22:22:22(on wlp1s0)\n\tfreq: 2412.0\n\tSSID: Home:Net\n'
printf 'BSS 33:33:33:33:33:33(on wlp1s0)\n\tfreq: 5180.0\n\tSSID: Neighbour\n'
EOF
cat >"$bin/busctl" <<'EOF'
#!/usr/bin/env bash
printf 'busctl %s\n' "$*" >>"$LOG"
case "$*" in
    *GetInterface*) echo 'o "/fi/w1/wpa_supplicant1/Interfaces/3"' ;;
    *get-property*) echo 'b false' ;;
esac
EOF
chmod +x "$tmp/systemd-run" "$bin"/*
export LOG="$tmp/log"

# post rebinds in the background; the lock on fd 9 passes to that child, so
# taking it again waits for it.
run_hook() {
    : >"$drv/unbind"; : >"$drv/bind"; : >"$LOG"
    (
        exec 9>"$tmp/hook.lock" && flock 9
        PATH="$bin:$PATH" ARMADA_SYSTEMD_RUN="${SYSTEMD_RUN:-$tmp/systemd-run}" \
            ARMADA_DEVICE_ENV="$tmp/device-env" ARMADA_SYSFS_ROOT="$tmp/sys" ARMADA_RUN_DIR="$tmp/run" \
            bash "$HOOK" "$@"
    )
    flock "$tmp/hook.lock" true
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
# No network interface, no scan hint.
[[ ! -e "$tmp/run/wifi-scan-hint" ]]

# The kernel removes the link on unbind; post binds it back once, in a
# transient unit so the hook does not hold user.slice frozen.
rmdir "$drv/$dev"
UNBIND=1 run_hook post suspend
grep -q -- '^systemd-run --no-block .*--unit=armada-wifi-rebind /bin/bash .*30-armada-wifi-unbind rebind$' "$LOG"
[[ "$(<"$drv/bind")" == "$dev" ]]
[[ ! -e "$tmp/run/wifi-unbound" ]]
grep -q 'Scan ' "$LOG" && exit 1

# Nothing recorded, nothing bound.
UNBIND=1 run_hook post suspend
[[ ! -s "$drv/bind" && ! -s "$LOG" ]]

# The last Wi-Fi network's channels are scanned first after the rebind.
mkdir -p "$drv/$dev/net/wlp1s0"
UNBIND=1 run_hook pre suspend
[[ "$(<"$tmp/run/wifi-scan-hint")" == $'wlp1s0\tHome:Net\t2412 5220' ]]
rm -r "$drv/$dev"
UNBIND=1 run_hook post suspend
[[ "$(<"$drv/bind")" == "$dev" ]]
grep -qF 'GetInterface s wlp1s0' "$LOG"
grep -qF 'Interfaces/3 fi.w1.wpa_supplicant1.Interface AbortScan' "$LOG"
grep -qF 'Scan a{sv} 3 Type s active SSIDs aay 1 8 72 111 109 101 58 78 101 116 Channels a(uu) 2 2412 20 5220 20' "$LOG"
grep -q rescan "$LOG" && exit 1
[[ ! -e "$tmp/run/wifi-scan-hint" ]]

# Network not found on those channels: fall back to a full scan.
mkdir -p "$drv/$dev/net/wlp1s0"
UNBIND=1 run_hook pre suspend
rm -r "$drv/$dev"
GONE=1 UNBIND=1 run_hook post suspend
grep -qF 'nmcli device wifi rescan ifname wlp1s0' "$LOG"

# systemd-run unavailable: rebind inline.
mkdir "$drv/$dev"
UNBIND=1 run_hook pre suspend
rmdir "$drv/$dev"
SYSTEMD_RUN=false UNBIND=1 run_hook post suspend
[[ "$(<"$drv/bind")" == "$dev" ]]
[[ ! -e "$tmp/run/wifi-unbound" ]]

printf 'wifi unbind sleep hook test passed\n'
