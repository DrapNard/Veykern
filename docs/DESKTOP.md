# Desktop, graphics and gaming

## Graphics

Use existing virtio-gpu implementations. Venus serializes Vulkan commands and
renders on the host via virglrenderer. Unlike PCI passthrough it can allow the
host desktop to retain its GPU. The guest needs a compatible kernel driver,
Mesa userspace and a backend supporting the required capsets and memory features.
Driver, VMM, kernel and renderer versions must be tested as a combination.

Veykern's experimental `--gpu-flags N` passes a documented krun annotation to
the installed runtime. Values depend on the upstream renderer ABI and feature
configuration. Do not assume a bitmask or feature set from a different version.
Consult `man krun` and the installed virglrenderer headers. A successful command
alone does not demonstrate hardware acceleration: check `vulkaninfo`, renderer
identity and actual rendering. No physical GPU is passed through by Veykern.

See [the experimental Vulkan probe](VULKAN.md) for a minimal guest image and
explicit device-enumeration test.

An alternative GPU backend (crosvm/rutabaga, DRM native context) may be evaluated
later. NVIDIA, AMD and Intel support must be tracked separately. Direct GPU ioctl
forwarding would expand the trust base and may require guest-side changes, so it
is not the baseline. Avoid new kernel code until profiling identifies a need.

## Desktop and audio

Evaluate Sommelier or an equivalent Wayland proxy for surface forwarding and
input. Preserve normal host compositing; no guest desktop is required. Do not
bind a Unix socket into a VM and assume it works: host and guest kernels have
separate socket namespaces. A forwarding transport or supported virtual device
is necessary. PipeWire integration should use a scoped broker or virtio-snd;
audio output and capture grants must be independent. No broker ships yet.

## Steam and Proton

Reuse a user's installation only via explicit exports and compatible userspace.
Keep immutable game assets separate from writable per-workload prefixes and
caches. Steam credentials, overlay, IPC, DRM and Proton's loader/wineserver
require actual testing. Host-resident libraries can be mapped into the guest
if ABI-compatible, but their instructions execute in guest context. Avoid mounting
all of `/usr`, `$HOME` or the whole Steam data directory as a default shortcut.
Steam integration is a roadmap item, not an available command.

## VR

Evaluate OpenXR, Monado, WiVRn and ALVR with authorized test workloads. Compare
headset transport latency, frame pacing, dropped frames, reprojection, audio and
input. USB and network forwarding are distinct from GPU virtualization. No VR
backend is implemented. A shared physical GPU is not a guarantee of native VR
performance.

## Performance targets

The design minimizes redundant userspace and avoids a second compositor where
possible. Do not publish speculative overhead percentages. Use matched workloads,
record p50/p95/p99 frame times and memory, and document driver and runtime versions.
