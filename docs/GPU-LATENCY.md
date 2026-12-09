# GPU synchronization and presentation diagnostics

This experiment is the first step towards alpha.5. It intentionally does not
change Veykern's runtime defaults, package version, or desktop security policy.
The patch is additive so it can be applied on top of the maintainer's local
alpha.4 formatting and GPU+SHM commits using `git am`.

## Why measure this

The existing [vkmark evidence](results/cachyos-alpha3-desktop.md) shows a
95–101 FPS plateau over a 27x pixel-count range. This is not a measurement of
KVM overhead alone. The headless vtest comparison failed during enumeration.
The [vkpeak evidence](results/cachyos-alpha3-vkpeak.md) demonstrates high
arithmetic throughput but a device-copy bandwidth reduction already in vtest.

Mesa 26.3 changed Venus synchronization substantially, including fence
feedback deprecation, sync payloads and timeline support. Do not rely on
`no_fence_feedback` as an available switch in this version. See the
[26.3 release notes](https://docs.mesa3d.org/relnotes/26.3.0.html), and the
[Venus queue timeline ordering fix](https://chromium.googlesource.com/external/gitlab.freedesktop.org/mesa/mesa/+/e6734ed39ec7a085c015c0946e87dc229ffc0af7)
for a related queue ordering fix. The option `no_timeline_sync` is present in
26.2.3's [environment option table](https://fossies.org/dox/mesa-26.2.3/vn__common_8c_source.html)
and [26.3.0-rc3 renderer code](https://fossies.org/linux/misc/mesa-26.3.0-rc3/src/virtio/vulkan/vn_renderer_virtgpu.c).
The other options used by the experiment (`no_async_queue_submit`,
`no_async_present`) are also in the 26.2.3 table. Their effectiveness in the
installed build must be checked; they are diagnostic switches, not recommended
permanent settings.

## Run on the existing CachyOS setup

Requirements: C compiler, Vulkan headers/loader, Python 3, GNU timeout,
rootless Podman, the already patched krun, and the existing
`localhost/veykern-vkmark:dev` image. The binary built on the host is reused
inside the guest; if its loader/libc ABI is incompatible, compile it separately
against matching userspace before comparing. No packages are installed or
images pulled automatically. The guest uses no network.

For the vtest arm, start a separate terminal with the already installed server:

```sh
VK_DRIVER_FILES=/usr/share/vulkan/icd.d/nvidia_icd.json \
VK_LOADER_LAYERS_DISABLE='~implicit~' virgl_test_server --venus
```

Then from the repository:

```sh
VEYKERN_RUNTIME="$HOME/Dev/crun-veykern/krun" \
  ./scripts/benchmark-gpu-latency.sh all
```

The `native`, `vtest`, and `vm` arguments run only that arm. Defaults: 100
samples per mode, 10 untimed warm-ups, one repetition. For repeatability set
`VEYKERN_REPEATS=3`; for faster fence-only runs set `VEYKERN_WSI_SWEEP=0`.
`VEYKERN_SAMPLES`, `VEYKERN_REPORT_DIR`, `VEYKERN_BENCH_IMAGE`,
`VEYKERN_BENCH_TIMEOUT`, `VEYKERN_NATIVE_ICD`, `VEYKERN_VENUS_ICD`, and
`VEYKERN_GUEST_ICD` can override the corresponding settings. Use
`VEYKERN_PERF_PROFILES` to select a space-separated candidate list and
`VEYKERN_WSI_DURATION` to set each headless render scene from 1 to 60 seconds.
`VEYKERN_GPU_FLAGS` selects a nonzero krun renderer flag set (default 962), and
`VEYKERN_VM_CPUS` accepts `auto` or 1–16 vCPUs. Changing GPU flags can also
change the renderer's process isolation; record that tradeoff with results.
The probe requires
exactly one selected physical hardware device and checks the expected Venus
or non-Venus driver identity. VM memory remains fixed at 4096 MiB.

## Metrics and controlled comparisons

The original C probe deliberately uses empty submissions to isolate CPU-visible
synchronization costs from shader execution and presentation. It records
monotonic nanosecond timings for submit, export, wait and total. Reset and
cleanup are excluded; the queue-idle mode records everything as wait time.

- `queue_idle`: idle queue roundtrip, with no explicit workload.
- `fence`: empty queue submission followed by an ordinary fence wait.
- `exportable_wait`: same submission with a SYNC_FD-exportable fence, waited
  through Vulkan, not exported.
- `export_poll`: export the fence payload as SYNC_FD and poll for readiness.
  A descriptor of -1 is the Vulkan already-signaled case. Both external modes
  are skipped if SYNC_FD fence export is not advertised.

`vkWaitForFences` and `poll` use finite waits; the outer process timeout also
covers driver calls that do not return. Each process warms up independently.
The collector retains stdout CSV, stderr, per-run exit status, environment
metadata and a summary with p50/p95/p99 total latency and phase medians.
Partial/failed runs are excluded rather than counted as zero. The VM uses
an isolated container per run, with best-effort cleanup of only the CID it
created; abrupt launcher death can still leave a workload. Inspect Podman if
interrupted.

The VM fence sweep runs each `VN_PERF` profile in its own process. By default
the profiles are `default`, `no_timeline_sync`, `no_async_queue_submit`,
`no_async_present`, and FIFO present mode. `VEYKERN_PERF_PROFILES` accepts a
space-separated list of those names or Mesa options such as `no_multi_ring`;
comma-separated Mesa options can be combined in one profile. The optional WSI
sweep runs vkmark clear and Phong at 1080p for every selected profile.
`VEYKERN_WSI_DURATION` controls each scene from 1 to 60 seconds; use short
durations only to check a candidate launches; they are too short for ranking.
Repeat finalists with the default five seconds or longer. These flags can worsen
performance, affect feature availability, or fail; they never change Veykern's
runtime defaults. No unsupported present mode is forced.

Current CachyOS / RTX 3060 measurements and an opt-in per-application profile
are recorded in [the 2026-12-09 tuning results](results/cachyos-gpu-tuning-2026-12-09.md).

## Interpretation

- A slow ordinary fence in both Venus arms suggests a shared renderer/driver
  or protocol cost. A slow VM only suggests a guest transport/synchronization
  difference, but the Mesa versions must be matched before causal attribution.
- A slow exportable fence or SYNC_FD poll with a fast ordinary fence points
  to a distinct external synchronization path.
- Fast fence probes with a slow headless WSI score shift attention towards
  acquisition/presentation, frame pacing, or vkmark's render loop.
- A faster diagnostic profile is a candidate for a repeat test, not a default
  change. Recheck real rendering, correctness and stability before adopting it.

Keep the GPU load, clocks, compositor state, guest image and renderer version
stable; repeat runs and report distributions rather than a single score.
Neither empty submissions nor headless FPS measure actual display latency or
VRAM bandwidth. Future work: matched Mesa vtest/VM, a common offscreen render
benchmark, GPU-copy timestamp queries, and Waypipe transport profiling. Do not
assume that enabling Waypipe DMA-BUF support makes stdio across the VM zero-copy.

## Validation

Run `python3 scripts/test-gpu-latency-summary.py` for parser tests without GPU.
C compilation and GPU execution were run on CachyOS with an RTX 3060, KVM, and
the patched crun runtime; actual game/Steam performance, desktop presentation
and other GPUs remain separate validation gates. Direct Podman Venus rendering
and Veykern CLI headless Vulkan rendering passed. The smoke script accepts
`VEYKERN_RUNTIME` to select the patched runtime; see the tuning report for
measured comparisons and remaining limits.
