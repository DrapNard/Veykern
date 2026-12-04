# Veykern

Isolated Application Runtime

**Status:** 0.1.0-alpha.4 — development prototype. Not a security-certified product.

Veykern is a Linux application runtime designed to combine container-like
workflows with an independent guest kernel. It delegates virtualization to
existing runtimes, keeps host services on the host where practical, and avoids
requiring a second desktop operating system or a reboot for each application.

Maintainer: [DrapNard](https://github.com/DrapNard).

## What exists today

- A Rust CLI with explicit native (`crun`) and microVM (`krun`) backends.
- Rootless local Podman lifecycle management, with no silent fallback to native.
- Explicit CPU/RAM sizing, optional network and read-only file exports.
- Optional experimental virtio-GPU configuration via upstream krun annotations.
- Command planning, host diagnostics, workload inspection and lifecycle control.
- Experimental Wayland SHM display bridge (automatic CLI path; hardware test pending).
- A test suite, host smoke-test script, CI definition and architecture documentation.

The `trusted` mode is reserved: it fails closed. Veykern does not supply or
spoof TPM evidence, Secure Boot, platform identity, or anti-cheat checks.
Application-specific integrations are outside the runtime scope. Playback-only
VSOCK audio is experimental; capture, VR and hardware attestation are not
implemented or validated.
A manual Wayland SHM prototype has been demonstrated on KDE; the automatic
CLI path requires target testing. Waypipe is not a security boundary.
The GPU option is an upstream configuration pass-through, not proof of working
hardware acceleration. A separate guest kernel is not protection from a malicious
host under ordinary KVM.

## Quick start

On Arch/CachyOS, install Rust, Podman, crun and krun (verify the availability
of the packages in your configured repositories). The microVM runtime also
needs its matching libkrun/libkrunfw stack and access to `/dev/kvm`. Do not run
Veykern with sudo. For native mode, krun and KVM are not required.

```sh
cargo fmt
cargo build --locked --release
cargo test --locked
cargo install --path . --locked
veykern doctor
podman pull docker.io/library/alpine:3.22
veykern plan --name hello --image docker.io/library/alpine:3.22 -- uname -a
veykern run --name hello --image docker.io/library/alpine:3.22 -- uname -a
veykern list
veykern remove hello
```

The default backend is `isolated`. The image is never pulled implicitly.
Use `--mode native` to select an ordinary OCI container explicitly. Use
`--network` to opt in to Podman's default network. Use `--mount-ro` for
an explicit host-to-guest read-only file export:

```sh
mkdir -p "$HOME/veykern-demo"
veykern run --name files --image docker.io/library/alpine:3.22 \
  --mount-ro "$HOME/veykern-demo:/mnt/demo" -- ls -la /mnt/demo
```

Workloads persist after exit for inspection; `remove` deletes a stopped
workload, not its shared host files. `--ephemeral` asks Podman to remove it
on exit. `--detach` runs in the background. See `veykern help`.

## Experimental Wayland display

From an existing Wayland session, install Waypipe and build the demo image:

```sh
sudo pacman -S --needed waypipe
podman build -t localhost/veykern-wayland:dev -f examples/wayland/Containerfile examples/wayland
veykern run --name demo --image localhost/veykern-wayland:dev \
  --display wayland --ephemeral -- weston-simple-shm
```

Use `--runtime /absolute/path/to/krun` for a trusted custom runtime. This is
SHM-only and not yet a hardened proxy. See [desktop documentation](docs/DESKTOP.md)
for requirements, limitations and cleanup.

## Desktop services (development preview)

Use `--persist` for a dedicated application home that survives container removal.
`--network` requests an explicit private network. `--audio-server tcp:HOST:PORT`
selects an existing Pulse-compatible endpoint; it does not expose host audio
sockets automatically. See [desktop services](docs/SERVICES.md) for limitations,
volume lifecycle, browser acceptance tests and upstream references.

## Documentation

- [Architecture and design decisions](docs/ARCHITECTURE.md)
- [Security and trust model](docs/SECURITY.md)
- [Runtime interfaces and CLI](docs/INTERFACES.md)
- [Graphics, desktop and gaming](docs/DESKTOP.md)
- [Experimental Vulkan validation](docs/VULKAN.md)
- [Kernel and attestation design](docs/ATTESTATION.md)
- [Development roadmap and acceptance gates](docs/ROADMAP.md)
- [Testing and benchmarks](docs/TESTING.md)
- [Upstream projects and licensing](docs/UPSTREAM.md)
- [Arch installation](docs/INSTALL.md)
- [Contribution guide](CONTRIBUTING.md)
- [Delivery validation](VALIDATION.md)
- [CachyOS alpha.1 results](docs/results/cachyos-alpha1.md)

## License

Apache-2.0 for original Veykern code. External dependencies retain their own
licenses. No affiliation with Valve, Epic Games, Qubes OS or upstream projects
is implied.

### VSOCK playback preview

Use `--display wayland-vsock --audio --ephemeral` with the patched krun runtime
and the image built from `examples/audio/Containerfile`. CPU and RAM are
configured at the VM level using `--cpus` and `--ram-mib`; applications are
ordinary guest workloads, not specially integrated products. See [desktop
transport](docs/DESKTOP.md) for limitations and setup.

### Native workload preview

Omit `--cpus` and `--ram-mib` for host-derived VM boot ceilings. Optional
`--mount-rw`, `--host-exec`, `--host-bundle`, `--opengl`, `--xwayland`, `--microphone` and
`--process-name` are experimental, documented in [desktop transport](docs/DESKTOP.md).
No application-specific integration or implicit host filesystem sharing.

## Global launcher preview

Use `veykern PROGRAM`, `veykern -- PROGRAM ARG...`, and `veykern app-plan PROGRAM`. See [global application launcher and permission preview](docs/GLOBAL-LAUNCHER.md) for setup, security boundaries, compatibility and on-demand file import.
