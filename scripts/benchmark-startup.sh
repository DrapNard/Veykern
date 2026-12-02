#!/usr/bin/env bash
# Collect elapsed time of complete CLI launches (not isolated kernel boot time).
# Use a locally pulled test image; no GPU or game data is needed.
set -euo pipefail
cli=${VEYKERN_BIN:-veykern}
image=${VEYKERN_TEST_IMAGE:-docker.io/library/alpine:3.22}
runs=${1:-5}
[[ "$runs" =~ ^([1-9]|[1-9][0-9])$ ]] || { echo 'runs must be 1–99' >&2; exit 2; }
command -v "$cli" >/dev/null
podman --remote=false image exists "$image" || { echo 'Pull the test image first' >&2; exit 1; }
name="bench-$$"
cleanup() {
    for mode in native isolated; do
        "$cli" remove "$name-$mode" >/dev/null 2>&1 || true
    done
}
trap cleanup EXIT
printf 'mode,run,elapsed_ms\n'
for ((i=1; i<=runs; i++)); do
    # Alternate order to reduce systematic warm-cache bias.
    if ((i % 2)); then modes=(native isolated); else modes=(isolated native); fi
    for mode in "${modes[@]}"; do
        begin=$(date +%s%N)
        "$cli" run --name "$name-$mode" --image "$image" --mode "$mode" \
            --ephemeral -- true >/dev/null
        end=$(date +%s%N)
        printf '%s,%s,%s\n' "$mode" "$i" "$(((end-begin)/1000000))"
    done
done
