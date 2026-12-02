# Guest kernels and platform attestation

## Kernel selection

The reference backend uses the installed krun kernel payload. Upstream krun
versions document an opt-in external-kernel mechanism through a VM configuration
file and a `krun.custom_kernel` annotation. External assets must be compatible
with the VMM's boot protocol, guest init, Virtio drivers and root filesystem.
Loading a signed kernel file directly does not prove that UEFI Secure Boot
verified it. A future adapter must check asset provenance, support the required
boot method, and fail if the requested kernel cannot boot. Do not modify the
publisher's kernel or claim equivalence based on a matching release string.

## Trust domains

A TPM quote describes measured state selected by a verifier. Host PCR values
cannot be reused as evidence that a different guest booted an approved image.
A TPM passthrough device alone does not isolate a VM from its host. A vTPM is
not automatically anchored to trustworthy hardware. Freshness, endorsement,
measured event logs, quote verification and relying-party policy all matter.

A future architecture might boot a measured type-1 hypervisor before the desktop
and separate the TPM management domain from general workloads, inspired by Xen
and Qubes. Alternatively, supported confidential-VM hardware may provide guest
memory protection and hardware-backed evidence. Both require careful treatment
of the GPU and other shared I/O devices. Neither is implemented by Veykern 0.1.
A privileged module loaded by the desktop kernel does not create an independent
root of trust.

## Requirements for a trusted backend

- An explicit threat model and independent audit of the trusted computing base.
- Verifiable hypervisor or confidential-VM evidence on supported hardware.
- Documented boot assets, fresh measurements and verifier-controlled policy.
- A policy for mutable host-backed files and shared I/O; no implicit trust.
- Publisher approval for any anti-cheat protected workload and supported
  configurations. Never fabricate, replay or alter attestation evidence.

The reserved `trusted` mode fails closed. No support for EAC v2, Secure Boot
validation, TPM forwarding or remote attestation is claimed by this repository.
