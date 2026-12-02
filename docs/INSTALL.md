# Installing on Linux

Reference target: x86-64 Arch/CachyOS with a user session and hardware virtualization.
Other Linux distributions are candidates, not validated targets.

1. Install Rust (1.74 or newer), Podman and crun through your distribution.
2. For isolated mode, install a compatible krun, libkrun and libkrunfw stack.
   On Arch, consult `pacman -Ss krun` and `man krun`; package names/build features
   can change. Do not install untrusted AUR builds without reviewing their recipe.
3. Enable CPU virtualization in firmware if necessary and ensure your normal
   user can open `/dev/kvm`. Use your distribution's documented device access
   mechanism; do not make device nodes world-writable.
4. Check `podman info` and run `veykern doctor` after building the CLI.
5. Pull a known test image explicitly and use the smoke test in `scripts/`.

```sh
cargo install --path . --locked
veykern doctor
podman pull docker.io/library/alpine:3.22
scripts/smoke-linux.sh
```

The included Arch PKGBUILD is a local-source packaging template, not an AUR
submission. No kernel module, UEFI key enrollment, TPM change or root-level
installation is performed by Veykern. Building the package requires the local source tarball described in the
[packaging README](../packaging/arch/README.md).
