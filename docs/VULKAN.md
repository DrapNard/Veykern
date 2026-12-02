# Experimental Vulkan validation

This diagnostic exercises the existing krun GPU annotation with a minimal
Arch guest image. It uses Mesa Venus and Vulkan Tools rather than implementing
a renderer. No desktop, Steam, host home directory or physical PCI device is
exported. The diagnostic is not an attestation mechanism.

## Build and run

Use local rootless Podman, accessible KVM and a GPU-enabled krun/libkrun build.
The host requires a compatible virglrenderer and Vulkan driver. Build the image
explicitly (this pulls packages; pin a digest and package snapshot for repeatable
release measurements):

```sh
podman build -t localhost/veykern-vulkan:dev -f examples/vulkan/Containerfile examples/vulkan
./scripts/smoke-vulkan.sh
```

The default flags (704) combine Venus, NO_VIRGL and RENDER_SERVER, following the
upstream virglrenderer flag declarations. Verify the values against your installed
renderer/runtime version. `VEYKERN_GPU_FLAGS` allows a verified alternative.
The current upstream krun code expects `/usr/libexec/virgl_render_server` and
`/usr/bin/bwrap` for the render-server mode. Arch's virglrenderer package has
listed `/usr/lib/virgl_render_server` instead. Installed builds may differ.
If the runtime fails with a missing executable, report the package versions and
error; the script does not change host files, permissions or security settings.
The diagnostic does not automatically retry with another mode.

The output must show a Venus driver and a discrete/integrated GPU device type
in the same device summary. This proves enumeration only, not hardware-backed
rendering correctness or performance; the virtual device type is reported by
the driver. A real rendering workload with measured host GPU usage and frame
times is the next gate. No protected game is required for these tests.

## Provenance

- [krun manual](https://man.archlinux.org/man/extra/krun/krun.1.en)
- [crun krun handler](https://github.com/containers/crun/blob/main/src/libcrun/handlers/krun.c)
- [virglrenderer flag declarations, ChromiumOS mirror, immutable revision](https://chromium.googlesource.com/chromiumos/third_party/virglrenderer/+/510ba56777b34cb6a57f13965ab908380f03adaa/src/virglrenderer.h)
- [Arch Venus package](https://archlinux.org/packages/extra/x86_64/vulkan-virtio/)
- [Arch Vulkan Tools](https://archlinux.org/packages/extra/x86_64/vulkan-tools/)
- [Arch virglrenderer files](https://archlinux.org/packages/extra/x86_64/virglrenderer/files/)

The Containerfile and shell script are original Veykern code. External packages
are installed by the user; no third-party binaries or source files are bundled.
