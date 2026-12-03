# Changelog

## 0.1.0-alpha.4 — experimental Wayland SHM

- Add `--display wayland` foreground transport using Waypipe and Podman stdio.
- Add explicit `--runtime PATH` for locally patched krun builds.
- Add a demo image, smoke test, private socket lifecycle and negative CLI tests.
- Record manual KDE and headless vkmark evidence; new automatic bridge untested.
- Keep accelerated display, audio, protocol policy and signal-safe cleanup pending.

## 0.1.0-alpha.3 — GPU synchronization

- Default the experimental Venus diagnostic to flags 962.
- Bound the diagnostic runtime and stream output.
- Record maintainer-reported NVIDIA and queue synchronization evidence.
- Full rendering and attestation remain unverified.

## 0.1.0-alpha.2 — Vulkan validation milestone

- Record maintainer-reported native and isolated smoke tests and raw timings.
- Add an opt-in Arch Venus diagnostic image and Vulkan enumeration script.
- Add six offline parser tests and document renderer packaging constraints.
- Preserve the original alpha.1 source snapshot in Git.
- No new Rust runtime feature, hardware rendering or attestation is claimed.

## 0.1.0-alpha.1 — initial development snapshot

- Native and krun command planning and local rootless Podman lifecycle CLI.
- Explicit file exports, resource requests, network opt-in, experimental GPU flags.
- Architecture, threat model, upstream provenance and future implementation gates.
- Unit/CLI test sources and an opt-in Linux smoke test; Rust and KVM validation
  pending on the target system.

## Unreleased — desktop services preview

- Dedicated persistent application home and guarded data volume lifecycle.
- Explicit private networking when requested.
- Opt-in Pulse-compatible TCP endpoint and explicit cookie file export.
- Browser image and service smoke test. No host audio server changes.

## Unreleased — Wayland VSOCK preview

- Opt-in multi-connection Wayland transport with a private per-launch endpoint,
  LZ4, and unchanged STDIO compatibility path.
- Offline plan metadata, foreground lifecycle, and guest wrapper tests.
- Requires the existing Veykern crun patch; no host audio socket exposure.
