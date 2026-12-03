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

## Desktop: Wayland SHM (alpha.4)

The manual Waypipe bridge has been [demonstrated on KDE Plasma](results/cachyos-alpha3-desktop.md).
Alpha.4 implements its automatic foreground launch using a private Unix socket
and a bidirectional, non-TTY Podman stdio channel. The host Rust launcher
connects Waypipe directly to Podman via the socket's file descriptors; the guest
uses socat to connect those streams to its local Waypipe server. No network or
host compositor socket mount is required. The guest application is passed as
literal arguments to a fixed shell wrapper, and its stdout is sent to stderr so
it cannot accidentally corrupt the transport. Container log storage is disabled
for this mode to avoid recording the binary display stream.

The host needs a running Wayland compositor and `waypipe` in PATH. On Arch:

```sh
sudo pacman -S --needed waypipe
podman build -t localhost/veykern-wayland:dev -f examples/wayland/Containerfile examples/wayland
```

Run from the logged-in graphical user's terminal (no sudo):

```sh
veykern run --name demo --image localhost/veykern-wayland:dev \
  --mode isolated --display wayland --ephemeral -- weston-simple-shm
```

For the previously tested local krun build, add `--runtime "$HOME/Dev/crun-veykern/krun"`
before `--`. Or run `VEYKERN_RUNTIME="$HOME/Dev/crun-veykern/krun" ./scripts/smoke-wayland.sh`.
The original manual test image can also be reused; no guest entrypoint changes
are necessary. The image must contain `/bin/sh`, Waypipe, socat, mktemp, seq,
chmod, sleep and the requested application. Use compatible Waypipe versions at
both ends (`waypipe --version`). The CLI refuses `--tty`, `--detach`, native
mode and omitted commands. Explicit GPU flags may enable guest rendering,
while presentation remains SHM-only. This combination is experimental.

The compositor is selected through `XDG_RUNTIME_DIR` and `WAYLAND_DISPLAY`,
not via desktop-specific APIs. KDE is the only manually validated compositor;
GNOME, Hyprland, Sway, Niri, COSMIC and other Wayland sessions are candidates,
not tested compatibility claims. X11-only hosts and remote/SSH sessions without
access to an existing Wayland session are outside this prototype's scope.

The host creates a mode-0700 session directory, waits up to five seconds for its
Waypipe socket, and supervises the Waypipe and Podman children. On normal exit
or handled errors it reaps its children and removes its session directory. If
the bridge fails, it attempts to stop only the container identified by its
private Podman CID file. `--ephemeral` requests automatic container removal;
without it, stopped metadata is retained. The guest also removes its socket
on orderly exit. A signal that terminates the launcher itself (including Ctrl-C
or SIGKILL) can bypass Rust destructors; signal-safe cleanup and automatic stale
session recovery are not implemented. If needed, use `veykern stop demo`, then
`veykern remove demo` after inspection. Only remove a stale `veykern-*` runtime
subdirectory after confirming the corresponding session is no longer active.

Waypipe's `--oneshot` restricts the connection to one initial Wayland connection;
applications that reopen connections may not work. `--no-gpu` blocks DMA-BUF
protocols. It does **not** make Waypipe a security boundary: a client can still
access compositor protocols exposed to ordinary applications. See
[Waypipe's manual and security notes](https://man.archlinux.org/man/extra/waypipe/waypipe.1.en)
and [our security model](SECURITY.md). Only use trusted demonstration images.
No automatic clipboard filtering, screen-capture restriction, X11 forwarding,
GPU buffer sharing, audio or sandboxed Waypipe process is provided yet.

## Next: desktop services and GPU optimization

Validate the CLI bridge, keyboard/mouse handling and cleanup on KDE first;
then test other compositors, explicit clipboard policy and PipeWire output.
Audio output and capture grants must be independent. Investigate accelerated
presentation and the 95–101 FPS headless plateau with matched Mesa versions,
frame latency distributions, fence and queue timings, and GPU-copy bandwidth.
Do not infer a 10 ms VM overhead from the current vkmark results. GPU
optimization precedes VR, which is deferred until the desktop path is usable.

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

## Multi-connection VSOCK preview

`--display wayland-vsock` selects the opt-in transport validated manually with
Firefox and Waypipe 0.11.3. The existing `--display wayland` retains STDIO SHM
for compatibility. No automatic fallback. Requires an absolute `--runtime`
pointing to the Veykern crun fork with `krun.veykern_wayland=1` (maintainer
commit `1a34fb42`), libkrun with `krun_add_vsock_port2`, and `--ephemeral`.
The runtime creates a fresh private endpoint directory per invocation, mounts
it read-only at `/run/veykern-bridge`, and connects guest port 41000 to its
`client.sock`. The container ID file is outside that mount. Waypipe uses LZ4,
multiple connections, and SHM only; no Weston, no host compositor socket mount,
no DMA-BUF or zero-copy claim. The port is scoped to the VM; concurrent sessions
still require distinct workload names. `plan` is offline and describes the
transport; the transient CID file and bind mount are added only during `run`.
The runtime path is a caller assertion, not attestation of the patch. A runtime
that ignores the annotation may fail or hang when applications connect.
Normal exit cleans owned children and directories; abrupt process termination
can leave resources. This is not a security boundary or an audio broker.

```sh
veykern run --name firefox --image localhost/veykern-desktop:dev \
  --mode isolated --runtime "$HOME/Dev/crun-veykern/krun" \
  --display wayland-vsock --persist --network --gpu-flags 962 \
  --ram-mib 4096 --cpus 4 --ephemeral -- \
  env GDK_BACKEND=wayland MOZ_ENABLE_WAYLAND=1 firefox --no-remote
```

Acceptance: Firefox opens directly, dialogs and multiple windows work, bookmarks
survive relaunch, two distinct named applications run concurrently, and their
socket directories disappear on normal exit. Try `weston-simple-shm` without
`--network` to check that the graphics channel does not require IP networking.
Do not treat this functional test as a network or isolation audit. D-Bus session
setup, generic port mappings and playback/capture permissions remain future work.

References: https://manpages.debian.org/unstable/waypipe/waypipe.1.en.html
and https://github.com/libkrun/libkrun/blob/main/docs/security-model.md

## Playback-only VSOCK audio preview

`--audio` requires `--display wayland-vsock`, an explicit patched runtime and
`--ephemeral`. Build `examples/audio/Containerfile` and use the audio image.
The runtime must support `krun.veykern_audio=1` (guest port 41001 to the private
`audio.sock`). The host Rust listener accepts one PCM connection and feeds it to
`pw-cat` (PipeWire) at 48 kHz, stereo, signed 16-bit. No host PulseAudio or
PipeWire socket, no IP networking, no host microphone or capture source is
exported. The guest virtual sink monitor contains guest audio only. The guest
helper creates a private PulseAudio server and a per-boot D-Bus identity; both
machine-id paths in the image link to a file in writable guest `/run`.
The playback server uses guest user mode rather than the manual system-mode
prototype, to avoid granting extra capabilities. Root-in-guest operation is
experimental. No clock drift compensation, reconnect, or real-time scheduling
guarantee. Normal exit cleans owned processes; forced host termination is not
covered. The runtime patch is a prerequisite, not detected by attestation.
CPU and RAM settings continue to configure the VM; no application-specific
resource management or application launcher integration is introduced.

## Native workload preview (experimental)

Isolated mode defaults to host-visible CPU capacity (capped at 16 vCPUs by
crun/libkrun 1.x) without an additional Podman CPU quota, and host memory
capacity less a 5% or 512 MiB reserve, respecting visible cgroup v2 limits.
Explicit `--cpus N` and `--ram-mib N` remain available. Native mode retains
its previous defaults. These are boot ceilings, not hotplug, exclusive CPU
pinning, or memory guarantees. libkrun supports VirtIO balloon free-page
reporting; the guest must negotiate it. Overcommit can cause host pressure
or OOM; no global memory-pressure controller is provided.

`--process-name` overrides the inferred 15-byte Linux comm label passed to the
patched crun VM leader. Thread names and process grouping depend on the VMM
and task manager. Guest PIDs do not become host PIDs.

`--mount-rw HOST:GUEST` explicitly grants write access to one non-hidden
subdirectory of HOME under guest /mnt or /opt/veykern. The existing read-only
exports remain the default. Only share a dedicated directory containing data
intended for the guest; directory descendants may contain sensitive data,
and concurrent host modification is not prevented. No whole-home export,
implicit host /usr mount, or host service sockets are provided.

`--host-exec /absolute/path -- ARG...` exports one selected ELF executable
read-only under /opt/veykern/host-app and runs it in the guest. The caller must
supply a compatible guest ABI, interpreter, libraries and data. Shell wrappers,
AppImage mounting, automatic dependency discovery, host PATH mirroring and
full desktop application compatibility are not implemented. Optional
`--host-bundle DIR` exports an explicitly selected portable application directory
read-only, preserving its relative resource layout. The ELF must be inside it.
No host code is executed to resolve dependencies. Existing explicit read-only mounts may
provide application assets separately.

`--opengl` selects experimental Zink over Venus with explicit GPU flags;
`--xwayland` requests Waypipe's guest-side xwayland-satellite integration.
The audio example image includes Mesa, Xwayland, satellite and diagnostic
programs. A visible window does not prove hardware rendering; inspect glxinfo
or eglinfo. The guest Vulkan WSI uses the SHM path.

`--microphone` authorizes recording the host PipeWire default source for the
entire foreground VM session, even without `--audio`. A separate VSOCK 41002
mapping carries mono 48 kHz signed 16-bit PCM into a guest PulseAudio pipe
source. No capture is created by default. The current preview has no device
picker, in-app consent broker, clock drift compensation, reconnect, or
on-demand capture; the host recorder starts when the guest connects. Close
the VM to stop capture. Host PipeWire session policy remains in effect.

References:
- https://github.com/libkrun/libkrun (VirtIO devices, security model)
- https://github.com/containers/crun/blob/main/src/libcrun/handlers/krun.c
- https://docs.mesa3d.org/envvars.html
- https://manpages.ubuntu.com/manpages/tenacious/man1/waypipe.1.html
- https://wiki.freedesktop.org/Software/PulseAudio/Documentation/User/Modules/
- https://man.archlinux.org/man/pw-cat.1.en
