#!/usr/bin/env bash
# setup-steamapps must only leave steamapps behind once it is nodatacow and user-owned,
# so a failed or interrupted run is retried on the next boot.

set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$ROOT/system_files/usr/libexec/armada/setup-steamapps"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/home/armada"

cat > "$tmp/bin/stat" <<'EOF'
#!/bin/bash
echo btrfs
EOF
cat > "$tmp/bin/btrfs" <<'EOF'
#!/bin/bash
case "$1 $2" in
    "subvolume create") mkdir "$3" ;;
    "subvolume delete") rm -rf "$3" ;;
    *) exit 1 ;;
esac
echo "btrfs $*" >> "$CALLS"
EOF
cat > "$tmp/bin/chattr" <<'EOF'
#!/bin/bash
[[ -z "${CHATTR_FAIL:-}" ]] || exit 1
echo "chattr $*" >> "$CALLS"
EOF
cat > "$tmp/bin/chown" <<'EOF'
#!/bin/bash
echo "chown $*" >> "$CALLS"
EOF
cat > "$tmp/bin/install" <<'EOF'
#!/bin/bash
args=()
while (($#)); do
    case "$1" in
        -o|-g|-m) shift 2 ;;
        *) args+=("$1"); shift ;;
    esac
done
mkdir -p "${args[@]:1}"
EOF
printf '#!/bin/bash\nexit 0\n' > "$tmp/bin/logger"
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH" ARMADA_STEAMAPPS_HOME="$tmp/home/armada" CALLS="$tmp/calls"
SA="$tmp/home/armada/.local/share/Steam/steamapps"

fail() { printf 'FAIL: %s\n' "$1" >&2; exit 1; }

# chattr failing leaves nothing that would mark the library as done.
if CHATTR_FAIL=1 bash "$SCRIPT" 2>/dev/null; then fail "chattr failure was not reported"; fi
[[ ! -e "$SA" ]] || fail "steamapps left behind after a failed setup"

# The next run cleans the leftover temporary subvolume and publishes a configured library.
: > "$CALLS"
bash "$SCRIPT"
[[ -d "$SA" ]] || fail "steamapps was not created"
[[ ! -e "$SA.armada-new" ]] || fail "temporary subvolume left behind"
grep -q "btrfs subvolume delete $SA.armada-new" "$CALLS" || fail "stale temporary subvolume not removed"
grep -q "chattr +C $SA.armada-new" "$CALLS" || fail "nodatacow not set before publishing"
grep -q "chown armada:armada $SA.armada-new" "$CALLS" || fail "ownership not set before publishing"

# An existing library is never touched.
: > "$CALLS"
bash "$SCRIPT"
[[ ! -s "$CALLS" ]] || fail "existing library was modified"

echo "setup-steamapps-test: ok"
