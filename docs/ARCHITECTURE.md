# Architecture

Owner: DrapNard | Design revision: 0.1 | Status: proposed unless marked implemented

## Goals

1. Run Linux applications with a separate guest kernel, when requested.
2. Retain the user's Arch/CachyOS desktop and host kernel configuration.
3. Reuse existing OCI images and host-resident assets instead of cloning an OS
   installation for each application.
4. Use hardware virtualization for CPU execution and existing device protocols
   for I/O. Optimize actual frame times rather than assuming native performance.
5. Keep policy, transport, workload management and backend implementations
   replaceable. Never silently weaken the requested isolation mode.

## Non-goals

No new hypervisor, GPU driver, Wine implementation, custom syscall interception,
anti-cheat concealment, or fake attestation. No claim that Veykern makes an
arbitrary host trustworthy. The initial prototype is not a full desktop VM
manager and does not support a multi-kernel process address space.

## Execution model

```mermaid
flowchart TD
  CLI[Veykern CLI] --> POLICY[Typed request and validation]
  POLICY --> OCI[Local rootless Podman]
  OCI --> NATIVE[crun: native container]
  OCI --> KRUN[krun + libkrun: isolated microVM]
  KRUN --> GUEST[Guest kernel + minimal userspace + application]
  GUEST --> VIO[Virtio devices and explicit file exports]
  VIO --> HOST[Host storage, network and GPU backends]
  HOST --> HW[Hardware]
  POLICY -. future .-> TRUST[Independently attested platform]
```

Podman already owns workload metadata, OCI images and lifecycle. Veykern's CLI
builds an argument vector, never a shell command. A separate daemon would add
state synchronization and privilege risks; it is deferred until a persistent
broker is actually necessary. The first implementation uses two explicit
runtime mappings and one reserved mode.

### Native

The process uses the host kernel. Namespaces and cgroups provide process-level
confinement. The requested native mode is not represented as a virtual machine.

### Isolated

Podman invokes krun/crun. libkrun creates a KVM-backed microVM whose guest kernel
owns its workload's memory mappings, threads and scheduling. CPU instructions
run directly on the processor where hardware virtualization permits. The guest
still needs a loader, executable libraries and minimal startup code. Files can
live on the host and be exported via the upstream filesystem backend; that does
not imply guest code executes in the host address space.

The default guest is the kernel selected by the installed krun stack, typically
libkrunfw. Veykern does not call it an official CachyOS kernel. An external
unmodified kernel is a separate compatibility gate (see ATTESTATION.md).

### Trusted (reserved)

A future backend could use an independently measured hypervisor or confidential
VM with an explicit relying-party trust policy. It must not be implemented as
an alias for krun. Requests currently return an error.

## Resource ownership

| Resource | Owner | Sharing mechanism |
|---|---|---|
| Guest page tables / workload threads | Guest kernel | KVM virtual CPUs |
| Physical memory and scheduling | Host and VMM | KVM mappings |
| Application files and libraries | Host image store / explicit export | OCI rootfs, virtio-fs |
| GPU hardware | Host driver | virtio-gpu / renderer (experimental) |
| Display / audio | Host services | Future scoped broker |
| Network | Host network backend | Explicit opt-in; backend-dependent |
| TPM | Platform trust domain | Future genuine attestation protocol |

A Windows executable under Proton cannot generally be separated from Wine's
in-process code: mapped libraries, pointers, shared memory and synchronization
are part of the same execution context. The correct optimization is sharing
immutable backing storage and offloading services, not splitting instructions
between unrelated kernels. Guest RAM and host file cache may still duplicate
resident pages. Zero-copy is a measurement target, not a guarantee.

## Module boundaries (implemented)

- `model.rs`: typed request, workload identifier, mount and policy validation.
- `backend.rs`: deterministic Podman argument generation and lifecycle plans.
- `cli.rs`: user input, diagnostics and dispatch; no shell interpretation.
- `host.rs`: execution of the upstream local runtime, status propagation and
  ownership checks.
- `main.rs`: process entry point.

## Lifecycle

`plan` validates and prints JSON-like argument information without running the
runtime. `run` checks rootless mode, selects the requested runtime, and starts a
named workload. Podman remains the source of truth for running/exited state.
`list`, `inspect`, `logs`, `stop` and `remove` operate on labelled workloads.
Names are namespaced with `veykern-`; the ownership label must also match for
individual operations. The label is an organizational guard, not a boundary
against another process with access to the same user's Podman store.

A later service broker should maintain explicit capability grants, resource
quotas, revocation, peer authentication, bounded requests and audit records.
Use narrowly scoped RPC interfaces instead of exporting the host session bus.
No persistent privileged daemon or host kernel module is needed for phase one.
