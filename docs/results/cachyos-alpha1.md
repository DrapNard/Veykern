# CachyOS validation — alpha.1

Maintainer-provided terminal output and [raw startup measurements](startup-cachyos-alpha1.csv). The tests were run on the target machine; they were not independently reproduced in the authoring environment.

- Podman 6.1.4, rootless; crun and krun 1.30.1-dirty.
- `/dev/kvm` openable; `/dev/dri` present.
- Isolated guest: Linux 6.12.109 x86_64, PREEMPT_DYNAMIC.
- Native boot ID: `c33a6ab5-8da0-47eb-86a3-1c078749ca28`.
- Isolated boot ID: `f857aeba-7446-4eea-8142-9ba7e65557bf`.
- `smoke-linux.sh` passed, including its selected read-only export test.

| Mode | Samples | Mean (ms) | Median (ms) | Min (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|
| native | 10 | 1278.8 | 1292.5 | 1237 | 1312 |
| isolated | 10 | 1430.2 | 1418 | 1372 | 1536 |

Mean overhead: 151.4 ms (11.84% relative to native). The benchmark times the complete CLI invocation, workload and cleanup, not guest boot alone. Host load, CPU/GPU utilization and cache state were not separately recorded. No throughput, GPU or attestation conclusion follows from this measurement.
