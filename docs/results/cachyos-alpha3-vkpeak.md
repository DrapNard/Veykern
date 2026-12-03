# CachyOS Vulkan compute benchmark — 2026-12-03

Maintainer-provided terminal output, transcribed in [vkpeak-cachyos-alpha3.csv](vkpeak-cachyos-alpha3.csv). One reported run per configuration; not independently reproduced. The guest was launched through direct Podman using the separately patched krun and GPU flags 962, not through the Veykern CLI. See [the preceding GPU investigation](cachyos-alpha2-gpu.md).

Hardware: GeForce RTX 3060, NVIDIA 615.78.08. vkpeak Linux release 20260527. Native uses NVIDIA Vulkan; host Venus vtest uses Mesa 26.2.6-arch3.1; guest Venus uses Mesa 26.3.1-arch1.3. The guest also reported a full `vulkaninfo --summary` with `DRIVER_ID_MESA_VENUS`, discrete GPU and Vulkan 1.4.334.

| Metric | Native | Venus vtest | MicroVM | MicroVM / native |
|---|---:|---:|---:|---:|
| Mean normalized arithmetic score | 100% | 98.51% | 98.35% | 98.35% |
| FP32 scalar (GFLOPS) | 9667.01 | 9499.33 | 9495.97 | 98.23% |
| FP16 matrix (GFLOPS) | 57305.84 | 56365.54 | 56345.92 | 98.32% |
| INT8 matrix (GIOPS) | 114572.00 | 112754.19 | 112699.26 | 98.37% |
| Host-to-host (GB/s) | 12.83 | 13.77 | 11.95 | 93.14% |
| Host-to-device (GB/s) | 12.63 | 12.50 | 11.89 | 94.14% |
| Device-to-host (GB/s) | 4.73 | 4.55 | 4.68 | 98.94% |
| Device-to-device (GB/s) | 150.52 | 111.12 | 110.06 | 73.12% |

Arithmetic score is the unweighted arithmetic mean of the per-test ratios for 16 nonzero arithmetic results; memory copies and three all-zero metrics are excluded. The mean of guest/vtest arithmetic ratios is 99.84%. This is descriptive, not a standardized aggregate benchmark. The device-to-device throughput drop is already present in vtest; its cause has not been established.

GPU compute execution and copy throughput are now demonstrated in this experimental configuration. Differences in Mesa versions, GPU clocks, thermals, host load, and run order were not controlled; no repeatability or confidence interval can be estimated. The additional microVM overhead cannot be isolated causally from these runs. No graphics frame rate, presentation latency, game, VR, security or attestation claim follows. Repeat runs and an offscreen graphics workload are the next gates.
