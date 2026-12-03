# CachyOS alpha.4 desktop validation — 2026-12-03

Maintainer-reported observations on the RTX 3060 system, not independently
reproduced. The upstream alpha.4 tag is `d0b1824`.

- The maintainer imported the alpha.4 bundle, ran `cargo fmt`, and reported
  10 unit tests and 7 integration tests passing. The installed binary reported
  `veykern 0.1.0-alpha.4`. Formatting was committed locally as `c08b088`.
- Both the CLI `--display wayland` demo and `scripts/smoke-wayland.sh` launched
  `weston-simple-shm` and subsequently printed `simple-shm exiting` and a socat
  SIGTERM message. No process-leak inspection was reported.
- The original alpha.4 CLI rejected combining `--display wayland` and
  `--gpu-flags`. An experimental local patch lifted this restriction. The
  maintainer subsequently supplied a screenshot of the `vkcube` window.
  The proposed launch used patched krun, flags 962, Venus ICD selection,
  `MESA_VK_WSI_DEBUG=sw`, and Waypipe's SHM-only path. The exact local patch
  commit and post-patch test output were not supplied.

This supports a working visible Vulkan application with the experimental
SHM desktop path. The screenshot itself does not independently establish the
active ICD, actual GPU utilization, frame pacing, or absence of leaked
resources. Previous [vkpeak](cachyos-alpha3-vkpeak.md) and
[vkmark](cachyos-alpha3-desktop.md) data establish separate hardware compute
and headless rendering evidence. No cross-VM DMA-BUF sharing, zero-copy,
security certification, game compatibility or VR claim follows.
