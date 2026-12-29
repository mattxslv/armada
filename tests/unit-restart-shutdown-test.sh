#!/usr/bin/env bash
# Units that restart within 2 s must not hit systemd's default start limit (5 starts in 10 s),
# and units without default dependencies that conflict with shutdown must order before it.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
shopt -s nullglob
status=0
for unit in "$ROOT"/system_files/usr/lib/systemd/{system,user}/*.service \
        "$ROOT"/packages/*/system/usr/lib/systemd/{system,user}/*.service; do
    name=${unit#"$ROOT"/}
    if grep -Eqx 'Restart=(always|on-failure|on-abnormal)' "$unit"; then
        delay=$(sed -n 's/^RestartSec=\([0-9]*\)\(s\|sec\)\{0,1\}$/\1/p' "$unit" | head -1)
        if (( ${delay:-0} < 2 )) && ! grep -qx 'StartLimitIntervalSec=0' "$unit"; then
            echo "FAIL: $name restarts every ${delay:-0}s but keeps the default start limit" >&2
            status=1
        fi
    fi
    if grep -qx 'DefaultDependencies=no' "$unit" && grep -Eq '^Conflicts=.*\bshutdown\.target\b' "$unit" &&
            ! grep -Eq '^Before=.*\bshutdown\.target\b' "$unit"; then
        echo "FAIL: $name conflicts with shutdown.target without ordering before it" >&2
        status=1
    fi
done
(( status == 0 )) && echo "unit-restart-shutdown-test: ok"
exit "$status"
