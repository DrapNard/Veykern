# Security model

## Threat model

Veykern initially reduces exposure of the host to a workload. It is not a
confidential-computing product and does not protect a guest from a privileged
host administrator. The trust base includes host kernel, KVM, Podman, crun,
libkrun, device backends, image supply chain and explicitly exported files.

| Threat | Intended mitigation | Residual risk |
|---|---|---|
| Guest accessing unrelated host files | Explicit, read-only exports | VMM/filesystem bugs; secrets in exported data |
| Guest network access | No network requested by default | Verify backend-specific behavior, including TSI |
| Workload privilege escalation | Rootless Podman, drop capabilities, no-new-privileges | Kernel, VMM and runtime bugs |
| Command injection | Argument vectors; validated identifiers and mount syntax | User-authorized guest command is still arbitrary code |
| Accidental management of other containers | Prefix and ownership label | Same-user Podman access can forge labels or race changes |
| Resource exhaustion | CPU/RAM configuration | Guest RAM is not a host RSS cap; GPU, disk, host caching and other resources require quotas |
| Host manipulating guest memory | Not mitigated by conventional KVM | Future independently attested isolation |
| Malicious graphics/audio protocol | Future scoped broker, renderer sandbox | Complex parser and driver attack surface |

## Defaults

The CLI refuses rootful Podman and forces the local CLI (`--remote=false`). It
requests read-only rootfs, drops all capabilities, requests no-new-privileges,
disables image pulls and uses no network unless explicitly enabled. Runtime
support and actual enforcement must be tested on the target machine. There is
no automatic retry with weaker options. Use trusted, pinned OCI images;
`--pull=never` prevents automatic pulling but does not authenticate a local tag.
A digest reference is preferable.

Host file exports are read-only and restricted to explicit regular files or
directories below the current user's home directory; the home directory itself,
common credential directories and special files are rejected. This is a guard
against mistakes, not a comprehensive secret scanner. A directory can contain
sensitive data, symlinks or nested mounts; review it before export. The source
path is canonicalized, but this is not race-free against an adversarial host
user. Guests receive no automatic home, Steam credentials, TPM, raw physical
GPU device, host agent socket, or entire session runtime directory.

## Desktop service design (experimental)

Adopt the Qubes qrexec principle of narrow, policy-controlled services rather
than transplanting Xen-specific code. Authenticate each request to the owning
workload; allow only specific operations; bound sizes, rates and lifetimes.
Treat file descriptors, shared GPU memory, display events and audio capture as
capabilities. Direct compositor or session socket exposure can weaken isolation.
Broker failures must deny the request rather than fall back to unrestricted access.

Alpha.4 adds an opt-in Waypipe SHM proxy. It forwards Wayland protocol traffic
and is **not a security boundary**. A malicious guest can exercise host-side
Waypipe parsing and compositor protocols available to ordinary clients, possibly
including clipboard, screen capture or session controls. `--no-gpu` disables
GPU buffer protocols, not all privileged protocols. Do not use this path for
untrusted workloads or sensitive desktop sessions. A private socket, no direct
compositor socket mount, and no network are useful transport constraints but do
not provide protocol authorization. Clipboard filtering, process confinement,
resource limits and signal-safe cleanup remain future work. The runtime override
is explicit and user-selected: it must point to a trusted local krun executable.
See [desktop documentation](DESKTOP.md).

## Anti-cheat and relying parties

No attempt is made to forge or replace platform identity, hide virtualization,
replay PCRs, bypass access controls or present an untrusted host as trusted.
Only run protected applications under configurations their publishers authorize.
Compatibility is not inferred from a kernel version, TPM presence, successful
boot or a successful game launch. Veykern's trusted mode remains unavailable
until a complete trust design and relevant third-party approval exist.

## Reporting

Until a dedicated security contact is established, avoid posting exploit details
or secrets publicly. Contact the maintainer through an available private GitHub
channel. Do not rely on this prototype for sensitive production workloads.

## Persistent storage and audio preview

See [desktop services](SERVICES.md) for the opt-in volume, network, audio endpoint and residual risks. A named volume is not a quota or encryption mechanism. Audio TCP is not a permission broker.
