#!/usr/bin/env bash
# Interactive desktop smoke test: close the demo window to finish.
set -euo pipefail
cli=${VEYKERN_BIN:-veykern}
image=${VEYKERN_WAYLAND_IMAGE:-localhost/veykern-wayland:dev}
args=()
if [[ -n ${VEYKERN_RUNTIME:-} ]]; then
    args+=(--runtime "$VEYKERN_RUNTIME")
fi
command -v "$cli" >/dev/null
command -v waypipe >/dev/null
podman --remote=false image exists "$image" || {
    echo 'Build the Wayland example image first (see docs/DESKTOP.md).' >&2
    exit 1
}
exec "$cli" run --name "wayland-$$" --image "$image" --display wayland \
    --ephemeral "${args[@]}" -- weston-simple-shm
