# Test and benchmark plan

## Local unit and command tests

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo build --locked --release
```

Unit tests exercise request validation, mount policy, deterministic argument
planning, mode selection and explicit rejection of trusted mode. Integration
CLI tests use `plan` and a temporary fake Podman executable to verify argument
forwarding and error propagation without pretending that a VM was started.

## Real Linux smoke test

With local rootless Podman, an installed krun runtime, accessible KVM and an
explicitly pulled test image, run `scripts/smoke-linux.sh` after installing the
CLI. It checks native and isolated execution, captures boot IDs as a sanity
check, confirms a selected file can be read but not modified, and cleans up.
Different boot IDs are an indicator, not cryptographic proof of isolation.
Check networking, GPU and rootfs enforcement independently before trusting them.
The smoke test never accesses a game, an anti-cheat service or a TPM.

## Benchmark protocol

Run a fixed workload on native and isolated modes; match CPU count, memory,
resolution, driver, rendering API and quality settings. Use at least five
warm runs, plus separately measured cold starts. Record host kernel, Podman,
krun/libkrun, Mesa, GPU driver and CPU model. Use median and tail latency, not
only average FPS. Capture host RSS/PSS, guest memory, GPU usage and peak I/O.
For VR, record application and compositor frame timing plus dropped frames and
reprojection. Do not compare a GPU software renderer with hardware results.

Suggested report columns: mode, workload, version, run ID, startup_ms, p50_ms,
p95_ms, p99_ms, peak_host_rss_mib, guest_ram_mib, gpu_driver, notes.

## Validation status at delivery

The build environment does not provide Rust/Cargo, Podman, krun or `/dev/kvm`.
The Rust compiler, Clippy, unit tests and runtime tests have therefore not been
executed in this environment. CI and tests are supplied for execution by the
maintainer. No GPU or game benchmark is claimed. Shell syntax and repository
packaging can be checked locally without those tools.

A small reproducible startup measurement is also provided:

```sh
scripts/benchmark-startup.sh 10 > startup.csv
```

This measures full end-to-end CLI start/run/cleanup latency, not just guest boot.
It alternates execution order and reports raw observations; it does not invent a
native-versus-VM speedup. Run it on an otherwise idle machine.

## Alpha.4 desktop smoke test

From a Wayland session, build the image as described in [Desktop](DESKTOP.md),
then run `scripts/smoke-wayland.sh` (optional `VEYKERN_RUNTIME` override). Confirm
the window appears and animates; close it, record the CLI exit code, and check
that the temporary runtime directory and ephemeral container are gone. Repeat
with a deliberately invalid application and confirm failure without a fallback.
The unit tests cover private directory cleanup and binary stream round-trip;
CLI tests cover offline plan generation, literal argument preservation and
unsupported combinations. These are not compositor or isolation tests.

An additional local transport test uses Python 3 and real socat with a mock
Waypipe peer: `python3 scripts/test-wayland-guest.py`. It exercises the exact
embedded guest shell, not the host Rust launcher or actual Wayland protocol.
