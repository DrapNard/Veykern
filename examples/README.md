# Examples

These commands use a locally available OCI image; pull it explicitly first.

```sh
veykern plan --name demo --image docker.io/library/alpine:3.22 -- uname -a
veykern run --name native-demo --mode native --image docker.io/library/alpine:3.22 -- uname -a
veykern run --name vm-demo --image docker.io/library/alpine:3.22 -- uname -a
veykern run --name interactive --tty --ephemeral --image docker.io/library/alpine:3.22 -- sh
```

For GPU experiments, select a trusted image containing a compatible Mesa Vulkan
loader and tools, and inspect `man krun` and your renderer headers before choosing
`--gpu-flags`. Use `plan` to inspect the resulting command. Veykern does not
bundle graphics drivers or promise a working display path in this release.

## Wayland demo

Build `examples/wayland/Containerfile` and run the [SHM display smoke test](../docs/DESKTOP.md).
No accelerated presentation or untrusted workload use is claimed.
