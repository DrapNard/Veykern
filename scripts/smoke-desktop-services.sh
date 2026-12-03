#!/usr/bin/env bash
# Real runtime validation. Performs HTTPS requests to the explicit test URL.
set -euo pipefail
runtime=()
[[ -z ${VEYKERN_RUNTIME:-} ]] || runtime=(--runtime "$VEYKERN_RUNTIME")
image=${VEYKERN_DESKTOP_IMAGE:-localhost/veykern-desktop:dev}
url=${VEYKERN_TEST_URL:-https://example.com/}
name="services-smoke-$$-$(date +%s)"
common=(--name "$name" --mode isolated --image "$image" --ephemeral "${runtime[@]}")
# Retain the uniquely named volume on failure for diagnostics.
veykern run "${common[@]}" --persist -- sh -ec 'test "$HOME" = /var/lib/veykern; printf persistent > "$HOME/marker"; cat /proc/sys/kernel/random/boot_id > "$HOME/boot-id"'
veykern run "${common[@]}" --persist -- sh -ec 'test "$(cat "$HOME/marker")" = persistent; test "$(cat "$HOME/boot-id")" != "$(cat /proc/sys/kernel/random/boot_id)"; echo "Persistent data survived distinct guest boots"'
veykern run "${common[@]}" --network -- curl -fsS --max-time 15 -o /dev/null "$url"
echo "Network opt-in: HTTPS passed"
# Distinguish application failure from a successfully launched guest's curl failure.
veykern run "${common[@]}" -- sh -ec 'if curl -fsS --max-time 8 -o /dev/null "$1"; then echo "ERROR: unexpected network access" >&2; exit 1; fi; echo "Offline HTTPS probe denied (not a complete network audit)"' sh "$url"
veykern data remove "$name" --yes
echo 'Desktop service smoke test passed (audio and GUI not tested).'
