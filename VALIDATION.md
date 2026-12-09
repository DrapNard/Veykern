# Delivery validation

This snapshot contains original Rust source, design documents, tests, shell
scripts and a local Arch packaging template. No binary is included.

Checks recorded for the initial snapshot:

- Shell syntax checks for all three scripts and the PKGBUILD (`bash -n`).
- TOML parsing for Cargo.toml and Cargo.lock.
- YAML parsing for the CI workflow.
- Verification of 11 relative Markdown links.
- Test creation and inspection of the local package tarball layout.

At that snapshot, Rust compilation, rustfmt, Clippy, Rust unit and integration
tests, package installation, Podman execution, KVM boot, networking and mount
isolation validation, GPU benchmarks, Steam/Proton, VR and anti-cheat validation
had not been performed. The authoring environment then had no Rust toolchain,
Podman or KVM device. Later checks are recorded below; do not treat the presence
of CI as a passing run.

The `trusted` mode is reserved and deliberately unavailable. Only the native and
krun CLI integration paths are implemented, and both require real Linux tests.

## Subsequent maintainer validation

The maintainer reported successful local execution of both modes and a passing
smoke test on CachyOS. See [the recorded evidence](docs/results/cachyos-alpha1.md).
This supersedes the original absence of target-machine smoke evidence; Rust lint
and complete test-suite results have not been supplied. It is not a security audit.

## Alpha.2 authoring checks

Six synthetic Vulkan parser cases passed, including a multi-device negative
case. Shell scripts passed `bash -n`. The Vulkan guest image was not built
and the hardware probe was not executed: Podman, KVM and Rust are unavailable
in this environment. No runtime source changes other than the package version.

## Alpha.3 GPU synchronization

The maintainer's alpha.2 GPU investigation is recorded in
[the CachyOS GPU results](docs/results/cachyos-alpha2-gpu.md). The successful
minimal queue probe used a separately patched krun and flags 962. The updated
smoke script and full Vulkan rendering have not been tested on the target.

## Alpha.3 subsequent GPU workload evidence

The maintainer reported full Venus device enumeration and vkpeak arithmetic and
copy workloads through direct Podman with patched krun and flags 962. See
[the benchmark evidence](docs/results/cachyos-alpha3-vkpeak.md) and raw CSV.
The Veykern CLI runtime selection, repeated performance trials, graphics
rendering and desktop presentation remain unvalidated.

## Alpha.4

The maintainer reported 13 successful vkmark headless scenes and a manual
Waypipe SHM window on KDE. See [graphics and desktop evidence](docs/results/cachyos-alpha3-desktop.md).
The automatic Rust display bridge is new; these earlier manual results do not
validate it. Rust compiler, rustfmt, Clippy, Podman, KVM and real compositor tests
remain unavailable in the authoring environment. Run `cargo fmt`, `scripts/check.sh`
and `scripts/smoke-wayland.sh` on the target machine.

Authoring checks passed: six existing Vulkan parser cases, shell syntax for
all scripts and the embedded guest shell, Cargo TOML parsing, relative
Markdown links, and a real socat binary-stream round trip with a mock Waypipe
peer (`python3 scripts/test-wayland-guest.py`). The latter confirmed literal
arguments including shell metacharacters, bidirectional binary data, stderr
separation and exit status 42. The host Rust bridge and real VM remain untested.

Current target validation (2026-12-09): `cargo build --release --locked` and
the seven GPU summary parser tests passed. `scripts/smoke-linux.sh` passed with
native and isolated guests, read-only host export enforcement and distinct boot
IDs. Repeated direct Podman Venus fence and vkmark runs are summarized in
[GPU tuning results](docs/results/cachyos-gpu-tuning-2026-12-09.md). The
Veykern CLI `scripts/smoke-vulkan.sh` passed device enumeration when given the
patched runtime through `VEYKERN_RUNTIME`; it now forwards that override to the
CLI. Repeated vkmark runs through `veykern run` also passed. Local headless GPU
validation is complete; desktop presentation and game workloads remain open.
`scripts/smoke-desktop-services.sh` passed persistent data across guest boots,
opt-in HTTPS and the no-network HTTPS negative check. Audio and GUI were not
tested by that script.

## Desktop services development preview

Source changes and offline test cases supplied. Rust compilation, real volume persistence in krun, positive/negative networking, audio, and Firefox require target validation. See `docs/SERVICES.md`.

## Wayland VSOCK preview

Maintainer reports direct Firefox over VSOCK works with crun commit 1a34fb42.
Desktop services smoke test passed persistence and positive/negative HTTPS.
Automated CLI transport and concurrent sessions still require target validation.
The guest wrapper mock is not a real Waypipe/VSOCK test.

### Audio preview

The maintainer validated manual playback using `krun.veykern_audio=1` and
PulseAudio system mode. This automated implementation uses a guest user-mode
server with private state instead; real krun playback, offline playback,
concurrent sessions and long-running clock stability remain to be tested.

### Native workload preview

The maintainer validated automatic playback after replacing the invalid
PulseAudio option with `--disable-shm=yes`. New host-derived resource policy,
process naming, writable exports, host ELF exports, XWayland, Zink and
microphone require real host validation. Mock tests cover literal argument
forwarding, PCM directions and optional service policy; they do not prove
VM isolation, graphics acceleration or host memory reclamation.

### Global launcher preview

The embedded frontend passed nine local tests as an unprivileged user, including a real recursively linked synthetic ELF, permission persistence and backend argv construction. Six file-import tests passed over real Unix streams using a mock picker. Existing Wayland/audio guest mock tests passed. Rust compilation, actual desktop dialogs, patched crun, real VSOCK file transfers, native Firefox/AppImage launch and third-party launcher compatibility remain unverified.

### Live application mount preview

The Python tests check recursive ELF resolution, wrapper relocation, generated
mount arguments, the separate control directory, bundle path rejection and a
16 GiB sparse asset that is never opened or copied. Synthetic execution uses
symlinks only in the test fixture to model the layout; production uses OCI bind
mounts. Rust plan tests cover read-only targets and invalid/overlapping exports.
Actual krun guest mounts, enforcement and large real-game compatibility require
validation on the target machine. No performance or DAX claim is made.

### Session v2 preview

Local tests cover frontend policy and automatic bundle selection, denial before
recording, the bounded host-service wire protocol over Unix sockets, capture
demand transitions, and a headless bootstrap with a real private D-Bus session
and literal argv. The legacy guest wrapper mocks still pass. The actual Rust
compilation, KVM, guest OverlayFS/UID mapping, PipeWire and desktop portal
activation have not been tested in this environment.

### Local CI validation — 2026-12-08

The current source passed the CI commands locally: six Vulkan parser cases;
Wayland, VSOCK, audio and native preview guest checks; 17 native launcher tests;
11 file portal tests; five Session v2 tests; `cargo fmt --check`; Clippy with
warnings denied; all Rust unit and integration tests; and a locked release
build. Clippy initially identified a collapsible conditional in
`src/model.rs`; the equivalent condition was simplified and the full check
script then passed.

This does not validate building the runtime Containerfile or running the new
session against krun/KVM, guest OverlayFS and UID switching, real PipeWire,
activated desktop portals, or a full host compositor workload. Those remain
target-machine checks.
