# Changelog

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
