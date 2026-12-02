#!/usr/bin/env bash
# Real, opt-in runtime validation. Requires Podman, krun and KVM.
set -euo pipefail
cli=${VEYKERN_BIN:-veykern}
image=${VEYKERN_TEST_IMAGE:-docker.io/library/alpine:3.22}
command -v "$cli" >/dev/null
command -v podman >/dev/null
"$cli" doctor
podman --remote=false image exists "$image" || {
    printf 'Pull the test image first: podman pull %s\n' "$image" >&2
    exit 1
}
root=$(mktemp -d "$HOME/.veykern-smoke.XXXXXXXX")
name="smoke-$$"
cleanup() {
    for suffix in native isolated; do
        "$cli" remove "$name-$suffix" >/dev/null 2>&1 || true
    done
    rm -rf -- "$root"
}
trap cleanup EXIT
printf '%s\n' 'veykern-read-only' > "$root/marker"
run_case() {
    local mode=$1
    "$cli" run --name "$name-$mode" --image "$image" --mode "$mode" \
        --mount-ro "$root/marker:/mnt/marker" -- sh -ec '
            test "$(cat /mnt/marker)" = veykern-read-only
            if (echo changed > /mnt/marker) 2>/dev/null; then
                echo "ERROR: read-only export is writable" >&2; exit 1
            fi
            cat /proc/sys/kernel/random/boot_id
        '
}
native=$(run_case native)
isolated=$(run_case isolated)
printf 'Native boot ID:   %s\nIsolated boot ID: %s\n' "$native" "$isolated"
if [[ -z "$native" || -z "$isolated" || "$native" == "$isolated" ]]; then
    printf 'Distinct boot ID sanity check failed. Investigate the backend.\n' >&2
    exit 1
fi
test "$(cat "$root/marker")" = veykern-read-only
printf 'Smoke test passed (not attestation or security certification).\n'
