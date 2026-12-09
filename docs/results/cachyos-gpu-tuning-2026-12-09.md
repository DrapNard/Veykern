# CachyOS GPU tuning, 2026-12-09

## Host and method

- Ryzen 5 5500 (6 cores / 12 threads), GeForce RTX 3060, NVIDIA 615.78.08.
- CachyOS kernel 7.3.0-4-cachyos; Podman 6.1.4; patched crun/libkrun 1.19.8;
  virglrenderer 1.3.0; Mesa Venus guest 26.3.1.
- KVM, rootless Podman and `/dev/dri` were available. Tests ran in a graphical
  desktop with background load, so individual WSI outliers were discarded only
  when clearly inconsistent with the other repeats.
- Three repeats per candidate, 100 fence samples, five seconds per vkmark scene.
  The benchmark runner records the host, runtime, image and results under the
  ignored `reports/` directory. The checked-in conclusion is summarized here.

## Findings

`no_timeline_sync` reduced the median VM fence total latency by roughly 10–16%
versus the default across the CPU-count trials. At 8 vCPUs, the median fell from
about 0.0804 ms to 0.0722 ms (about 10%). This is a repeatable synchronization
latency result, not a claim that every game gains 10% frame rate.

At 8 vCPUs, median vkmark score moved from 118 to 121 (+2.5%); Clear moved from
142 to 146 (+2.8%), and Phong stayed around 95–96. Other CPU counts showed
similar WSI medians but greater variance and occasional desktop-load outliers.
Eight vCPUs was the best observed configuration on this six-core / twelve-thread
host, not a universal recommendation. The default automatic CPU policy remains
unchanged.

`no_async_present` consistently reduced throughput and is not recommended.
`no_async_queue_submit` did not show a clear repeatable win. `no_event_feedback`
produced one large but non-repeating outlier. Combining it with
`no_timeline_sync` did not yield a reliable rendering improvement. Disabling
render-server flag 512 made Venus device enumeration fail, so flags 962 and the
render server remain required for this setup. `no_tiled_wsi_image` crashed the
benchmark and is not recommended.

## Opt-in profile

Copy `examples/runtime/profiles/gpu-latency.toml` to
`~/.config/veykern/profiles/gpu-latency.toml`, then launch an application with:

```sh
VEYKERN_PROFILE=gpu-latency VN_PERF=no_timeline_sync veykern -- /path/to/app
```

This limits the experimental setting to that application's Veykern VM. Leave
`VN_PERF` unset to use Venus defaults. Re-measure after GPU, driver, runtime,
Mesa or workload changes. This profile does not select GPU flags; it preserves
the validated 962 flags when GPU acceleration is explicitly enabled.

## Validation caveat

The Veykern CLI `scripts/smoke-vulkan.sh` passed with an explicit
`VEYKERN_RUNTIME` override and enumerated the RTX 3060 through Venus. The
script now passes that override through to the CLI runtime option; otherwise
this machine silently selected its unpatched default runtime. A further
three-run comparison through `veykern run` at 8 vCPUs gave default scores
116, 117, 119 (median 117) and `no_timeline_sync` scores 127, 125, 118
(median 125, +6.8%). Clear medians were 138 FPS and 145 FPS; Phong medians were
96 FPS for both. One tuned run had an isolated Phong outlier, so no Phong gain
is claimed. Background desktop load still affects results.

`scripts/smoke-linux.sh` also passed with a native workload, an isolated
workload, read-only host export enforcement and distinct guest boot IDs. This
completes the local GPU acceptance gate for headless Vulkan rendering and
comparative frame timing; game/Steam performance, presentation on a real
desktop surface, and other GPUs remain separate gates.
