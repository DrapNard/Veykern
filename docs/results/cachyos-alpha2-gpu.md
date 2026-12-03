# CachyOS GPU synchronization evidence — 2026-12-03

Maintainer-reported observations on a GeForce RTX 3060, NVIDIA 615.78.08,
crun 1.30.1, libkrun 1.19.8, libkrunfw 5.6.2 and virglrenderer 1.3.0.
The Arch guest used Mesa Venus 26.3.1; the host vtest used Mesa 26.2.6.

- Native Vulkan enumeration succeeded. A host Bubblewrap reproduction with
  only `/dev/dri` failed, and adding the NVIDIA device nodes succeeded.
- The maintainer built a separate crun/krun with the NVIDIA renderer patch
  (upstream [PR #2417](https://github.com/containers/crun/pull/2417), reported
  commit `116ded538f201129b025c730d416d9b76d170d7f`). No system replacement
  is required for direct Podman tests.
- Venus vtest on the host enumerated the physical RTX 3060 and passed the
  minimal device/queue probe.
- The same probe in the guest with GPU flags 704 reached `vkQueueWaitIdle`
  and timed out (137). With flags 962 it reported VK_SUCCESS for queue and
  device idle and printed `SUCCESS` after destroying the device and instance.
  The only intended configuration change was adding both synchronization flags.

The observation does not isolate which of the two flags is necessary, prove
that all Vulkan features work, or demonstrate rendering throughput. The queue
probe submitted no application rendering workload. The final process exit code
for the successful run was not supplied. Full `vulkaninfo`, GPU execution and
readback, desktop presentation and performance remain separate gates.

Flag definitions: [virglrenderer header, immutable revision](https://chromium.googlesource.com/chromiumos/third_party/virglrenderer/+/510ba56777b34cb6a57f13965ab908380f03adaa/src/virglrenderer.h).
No anti-cheat or attestation validation is implied.
