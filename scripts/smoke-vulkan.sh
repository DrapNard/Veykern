#!/usr/bin/env bash
# Opt-in Venus device enumeration; not a rendering benchmark.
set -euo pipefail
cli=${VEYKERN_BIN:-veykern}
image=${VEYKERN_VULKAN_IMAGE:-localhost/veykern-vulkan:dev}
# Upstream virgl flags: THREAD_SYNC (1<<1), VENUS (1<<6), NO_VIRGL (1<<7),
# ASYNC_FENCE_CB (1<<8), RENDER_SERVER (1<<9).
# See docs/VULKAN.md. Override for a different verified renderer build.
flags=${VEYKERN_GPU_FLAGS:-962}
limit=${VEYKERN_GPU_TIMEOUT:-30}
runtime_args=()
[[ -z ${VEYKERN_RUNTIME:-} ]] || runtime_args+=(--runtime "$VEYKERN_RUNTIME")
[[ "$limit" =~ ^[1-9][0-9]{0,2}$ ]] || { echo "Invalid timeout in seconds" >&2; exit 2; }
command -v timeout >/dev/null
command -v "$cli" >/dev/null
command -v podman >/dev/null
[[ "$flags" =~ ^[1-9][0-9]{0,9}$ ]] || { echo 'Invalid decimal GPU flags' >&2; exit 2; }
(( flags <= 4294967295 )) || { echo 'GPU flags exceed u32' >&2; exit 2; }
podman --remote=false image exists "$image" || {
    echo 'Build the Vulkan diagnostic image first (see docs/VULKAN.md).' >&2
    exit 1
}
if [[ ! -d /dev/dri ]]; then
    echo 'No /dev/dri on host; cannot request virtio-gpu.' >&2
    exit 1
fi
if (( flags & 512 )) && [[ ! -x /usr/libexec/virgl_render_server ]]; then
    echo 'Warning: krun upstream expects /usr/libexec/virgl_render_server.' >&2
    if [[ -x /usr/lib/virgl_render_server ]]; then
        echo 'Arch renderer found at /usr/lib/virgl_render_server; check runtime packaging.' >&2
    fi
fi
name="vulkan-$$"
output=$(mktemp)
cleanup() {
    timeout -k 2s 5s "$cli" remove "$name" >/dev/null 2>&1 || true
    rm -f -- "$output"
}
trap cleanup EXIT
printf 'Requesting experimental GPU flags: %s\n' "$flags" >&2
if timeout -k 5s "${limit}s" "$cli" run --name "$name" --image "$image" --mode isolated \
    --gpu-flags "$flags" --cpus 2 --ram-mib 4096 --ephemeral "${runtime_args[@]}" -- sh -ec '
        uname -r >&2
        ls -l /dev/dri >&2
        export LC_ALL=C
        export VK_LOADER_LAYERS_DISABLE="~implicit~"
        vulkaninfo --summary
    ' | tee "$output"; then
    :
else
    status=$?
    printf 'Vulkan probe failed (exit %s). No fallback attempted.\n' "$status" >&2
    printf 'Check remaining workload with: %s inspect %s\n' "$cli" "$name" >&2
    exit "$status"
fi
# Check the driver identifier and hardware device type within the SAME device.
# Reject software-only enumeration and unrelated devices.
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
if ! awk -f "$script_dir/lib/venus-summary.awk" "$output"; then
    echo 'No Venus hardware-type Vulkan device reported; probe not passed.' >&2
    exit 1
fi
echo 'Venus device enumeration passed. Rendering and GPU performance still unverified.' >&2
