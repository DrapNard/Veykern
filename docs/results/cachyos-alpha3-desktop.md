# CachyOS graphics and manual desktop evidence — 2026-12-03

Maintainer-reported experiments, not independently reproduced. RTX 3060,
NVIDIA 615.78.08, patched krun and flags 962, Mesa Venus 26.3.1 in the guest.

## Rendering

vkmark 2025.01 using the headless backend, requested 1920x1080 resolution,
completed all 13 scenes with a score of 95. Immediate present mode was rejected.
A subsequent mailbox-mode sweep measured 95–101 FPS across clear and Phong
scenes at 640x480, 1920x1080 and 3840x2160. See the [reported data](vkmark-cachyos-alpha3.csv).
The timings are consistent with a fixed per-frame bottleneck, not proof of its
cause. A host Venus vtest comparison failed at physical device enumeration.
No equivalent native graphics score is available. The compute benchmark is
[separate evidence](cachyos-alpha3-vkpeak.md).

## Wayland

A manual bridge using Waypipe with `--no-gpu --oneshot` at both ends,
Unix sockets, socat, and interactive Podman stdio (no TTY, no network) launched
`weston-simple-shm` in the microVM. The maintainer confirmed the window appeared
on KDE Plasma and supplied a screenshot. The host command was moved into a
script to avoid socat's colon parsing; the guest preserved stdin on FD 3 before
starting socat in the background. No direct compositor socket was mounted.

This establishes a working manual SHM display path on that system. It does not
establish accelerated presentation, clipboard/input policy, security of Waypipe,
other compositors, automatic lifecycle management, or the alpha.4 CLI bridge.
