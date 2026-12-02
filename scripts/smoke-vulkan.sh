#!/usr/bin/env bash
# Opt-in Venus device enumeration; not a rendering benchmark.
set -euo pipefail
cli=${VEYKERN_BIN:-veykern}
image=${VEYKERN_VULKAN_IMAGE:-localhost/veykern-vulkan:dev}
# Upstream virgl flags: VENUS (1<<6), NO_VIRGL (1<<7), RENDER_SERVER (1<<9).
# See docs/VULKAN.md. Override for a different verified renderer build.
flags=${VEYKERN_GPU_FLAGS:-704}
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
cleanup() { "$cli" remove "$name" >/dev/null 2>&1 || true; }
trap cleanup EXIT
printf 'Requesting experimental GPU flags: %s\n' "$flags" >&2
if ! output=$("$cli" run --name "$name" --image "$image" --mode isolated \
    --gpu-flags "$flags" --cpus 2 --ram-mib 2048 --ephemeral -- sh -ec '
        uname -r >&2
        ls -l /dev/dri >&2
        export LC_ALL=C
        vulkaninfo --summary
    '); then
    printf '%s\n' "$output"
    echo 'Vulkan probe failed. No fallback attempted.' >&2
    exit 1
fi
printf '%s\n' "$output"
# Check the driver identifier and hardware device type within the SAME device.
# Reject software-only enumeration and unrelated devices.
if ! printf '%s\n' "$output" | awk '
    /^[[:space:]]*GPU[0-9]+:/ { venus=0; hardware=0 }
    /driverID[[:space:]]*=[[:space:]]*DRIVER_ID_MESA_VENUS([[:space:]]|$)/ { venus=1 }
    /deviceType[[:space:]]*=[[:space:]]*PHYSICAL_DEVICE_TYPE_(DISCRETE_GPU|INTEGRATED_GPU)([[:space:]]|$)/ { hardware=1 }
    venus && hardware { found=1 }
    END { exit !found }
'; then
    echo 'No Venus hardware-type Vulkan device reported; probe not passed.' >&2
    exit 1
fi
echo 'Venus device enumeration passed. Rendering and GPU performance still unverified.' >&2
