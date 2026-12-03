# Upstream provenance and licenses

Veykern uses upstream tools rather than reimplementing their functionality.
No upstream source files were copied into this repository. The CLI command
construction is newly written against public documentation. External tools are
installed and distributed independently by the user or distribution.

| Project | Role | License / provenance |
|---|---|---|
| [Podman](https://github.com/containers/podman) | Actual runtime orchestration | Apache-2.0; [run CLI](https://docs.podman.io/en/stable/markdown/podman-run.1.html) |
| [crun / krun](https://github.com/containers/crun) | Actual OCI / microVM runtime | GPL-2.0-or-later / LGPL terms for applicable library files; check exact release and file; [krun manual](https://man.archlinux.org/man/extra/krun/krun.1.en) |
| [libkrun](https://github.com/libkrun/libkrun) | Indirect VMM dependency | Apache-2.0; [workloads](https://github.com/libkrun/libkrun/blob/main/docs/workloads.md) |
| [libkrunfw](https://github.com/libkrun/libkrunfw) | Indirect guest payload | Mixed components including GPL-2.0-only kernel; check distribution terms |
| [Kata Containers](https://github.com/kata-containers/kata-containers) | Design reference / possible future backend | Apache-2.0; [guest assets](https://github.com/kata-containers/kata-containers/blob/main/docs/design/architecture/guest-assets.md) |
| [Qubes OS](https://github.com/QubesOS) | Policy and compartmentalization inspiration | Per-component licenses; [qrexec design](https://doc.qubes-os.org/en/latest/developer/services/qrexec.html) |
| [muvm](https://github.com/AsahiLinux/muvm) | Graphics integration reference | Check selected upstream release before copying; not redistributed |
| [Mesa Venus](https://docs.mesa3d.org/drivers/venus.html) | GPU protocol reference | Mesa primarily MIT; check component-specific terms |
| [crosvm](https://github.com/google/crosvm) | Candidate VMM/backend | BSD-3-Clause; not linked |
| [Sommelier](https://chromium.googlesource.com/chromiumos/platform2/+/HEAD/vm_tools/sommelier/) | Candidate Wayland proxy | Check component license before reuse |
| [Waypipe](https://gitlab.freedesktop.org/mstoeckl/waypipe) | External Wayland proxy (host and guest) | Rust version GPL-3.0-or-later; protocol/dependency terms vary; [manual](https://man.archlinux.org/man/extra/waypipe/waypipe.1.en) |
| [socat](http://www.dest-unreach.org/socat/) | Guest-side stream-to-Unix-socket adapter | GPL-2.0 family with applicable exceptions; verify exact package; separately installed |
| [Weston](https://gitlab.freedesktop.org/wayland/weston) | Demo application package | MIT and component-specific terms; separately installed |
| [PipeWire](https://pipewire.org/) | Candidate audio backend | MIT and component-specific terms |
| [Xen](https://xenproject.org/) | Future trust architecture reference | GPL and component-specific licenses |
| [Monado](https://monado.freedesktop.org/) | VR research reference | Check selected component and release |

References consulted on 2026-12-02. Upstream `main` and rolling distribution
manuals may describe features not present in your installed build. Pin actual
versions when validating a release. The project's own license is Apache-2.0,
not a relicensing of external components. No bundled firmware or kernel is
provided. The list is not a legal opinion or a complete dependency SBOM.

## Contribution rules for reuse

1. Prefer supported upstream interfaces and unmodified distribution packages.
2. For copied code, record repository, immutable commit/tag, original path,
   license identifier, copyright, modifications and relevant notices.
3. Preserve upstream license headers and include required license/source offers.
4. Review copyleft and linking/redistribution obligations for the exact component.
   Process boundaries are not an automatic legal exemption.
5. Never copy proprietary game, driver or anti-cheat binaries into Veykern.
6. Generate a release SBOM and audit the actual binary/package dependencies.

No third-party Rust crates are linked in the initial implementation.
