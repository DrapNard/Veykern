#!/usr/bin/env bash
# Offline parser tests; synthetic output, not hardware evidence.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
parser=lib/venus-summary.awk
accept() { awk -f "$parser" >/dev/null; }
reject() { if awk -f "$parser" >/dev/null; then echo 'Unexpected parser acceptance' >&2; exit 1; fi; }
accept <<'SAMPLE'
GPU0:
    deviceType = PHYSICAL_DEVICE_TYPE_DISCRETE_GPU
    driverID = DRIVER_ID_MESA_VENUS
SAMPLE
accept <<'SAMPLE'
GPU0:
    driverID = DRIVER_ID_MESA_VENUS
    deviceType = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU
SAMPLE
reject <<'SAMPLE'
GPU0:
    deviceType = PHYSICAL_DEVICE_TYPE_CPU
    driverID = DRIVER_ID_MESA_VENUS
GPU1:
    deviceType = PHYSICAL_DEVICE_TYPE_DISCRETE_GPU
    driverID = DRIVER_ID_NVIDIA_PROPRIETARY
SAMPLE
reject <<'SAMPLE'
GPU0:
    deviceType = PHYSICAL_DEVICE_TYPE_CPU
    driverID = DRIVER_ID_MESA_LLVMPIPE
SAMPLE
reject <<'SAMPLE'
    deviceType = PHYSICAL_DEVICE_TYPE_DISCRETE_GPU
    driverID = DRIVER_ID_MESA_VENUS
SAMPLE
reject </dev/null
printf '6 synthetic Vulkan parser cases passed.\n'
