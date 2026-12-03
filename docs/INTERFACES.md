# Runtime interfaces

## CLI contract

```
veykern doctor
veykern plan --name NAME --image IMAGE [OPTIONS] [-- COMMAND ARG...]
veykern run  --name NAME --image IMAGE [OPTIONS] [-- COMMAND ARG...]
veykern list
veykern inspect NAME
veykern logs NAME
veykern stop NAME
veykern remove NAME
veykern version
```

Options: `--mode isolated|native|trusted`, `--cpus N` (1–16), `--ram-mib N`
(128–1048576), `--network`, `--mount-ro HOST:GUEST` (repeatable),
`--gpu-flags N` (isolated only, experimental), `--runtime PATH` (absolute isolated runtime override), `--display none|wayland` (experimental SHM), `--detach`, `--ephemeral`,
`--tty`. Defaults: isolated, 2 CPUs, 2048 MiB, network disabled, foreground,
persistent metadata, no GPU. TTY is incompatible with detach in this prototype.
The workload name must be 1–48 lowercase ASCII letters, digits or hyphens,
starting and ending with an alphanumeric character. Guest exports are restricted
to `/mnt/...` or `/opt/veykern/...`. The image is one explicit OCI reference.
The command after `--` is passed as separate arguments; omitted commands use the
image default for non-desktop workloads. The desktop path uses a fixed guest
shell wrapper with separate literal application arguments, never interpolated shell code.
Wayland requires an explicit command, isolated foreground mode, and no TTY. Explicit GPU flags are experimental. See [desktop documentation](DESKTOP.md).

`plan` prints a JSON object with an argument array and does not execute Podman.
It can resolve and validate local mount paths. Desktop plans include the display and transport metadata; a private runtime-generated CID file is added only when launching. `doctor` reports diagnostics and
returns failure if essential local/rootless prerequisites are absent; optional
KVM/GPU probes are informational. `run` propagates the process exit code. CLI or
validation errors return 2; runtime prerequisites or launch errors return 1;
upstream process status is preserved when a command was actually invoked.

The native backend uses `crun`, OCI resource limits and the requested namespace
policy. The isolated backend uses `krun.cpus`, `krun.ram_mib` and, when explicitly
requested, `krun.gpu_flags`. These are documented upstream krun annotations.
Guest RAM sizing is not a hard host memory limit; the VMM and host page cache
require additional memory. No custom kernel override is exposed by this release because the compatible
asset format, init and boot chain must be validated first.

## Future interface boundaries

A backend should accept a validated `WorkloadSpec` and produce a launch plan
with an explicit isolation class, capability set and requirements. A desktop
broker should be a separate unprivileged process with authenticated channels.
Avoid raw generic host command execution. Define versioned messages for display,
audio and approved data transfer only after selecting the transport. A service
manager can optionally use systemd user units once lifecycle semantics are stable.

## Desktop services extension

`--persist`, `--audio-server tcp:HOST:PORT`, `--audio-cookie GUEST_PATH`, and `data list|inspect|remove` are documented in [desktop services](SERVICES.md). Explicit networking now requests `private`; no network remains `none`.

`--audio` opts into playback-only VSOCK audio (requires Wayland VSOCK, explicit
patched runtime, ephemeral execution, and the audio guest helper). It is
mutually exclusive with `--audio-server` and `--audio-cookie`. Networking is
not required. `--cpus` and `--ram-mib` still set the existing VM annotations;
the host CPU quota is unchanged. No application-specific resource handling.
