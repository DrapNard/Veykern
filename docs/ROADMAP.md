# Roadmap and acceptance criteria

The following phases are capability gates, not release dates or promises.

| Phase | Deliverable | Acceptance gate | Status |
|---|---|---|---|
| A | CLI and backend contracts | Unit tests, lint, deterministic plans | Local fmt, Clippy, Rust tests, release build and CI guest-mock tests passed |
| B | Native and microVM workloads | Local rootless smoke tests, distinct guest boot | Native and isolated smoke passed; distinct guest boot IDs verified |
| C | Host asset exports and limits | Read-only and network-negative tests, resource measurements | Read-only export and opt-in/negative HTTPS smoke passed; broader network and resource enforcement pending |
| D | Vulkan acceleration | Render a real workload; identify GPU; compare frame times | Local gate complete: Veykern CLI enumerated RTX 3060 Venus and rendered vkmark; repeated latency/WSI comparisons and opt-in tuning documented. Desktop presentation, games and other GPUs remain open |
| E | Desktop services | Wayland surface, audio output, permission/revocation tests | Persistence and opt-in/negative HTTPS smoke passed; real Wayland, audio and permission/revocation checks remain |
| F | Generic application compatibility | X11/OpenGL, profiles, independent application lifecycle | Design only |
| G | VR | Headset test, latency/frame pacing, failure recovery | Design only |
| H | Trusted execution | Independent threat-model review, genuine evidence and relying-party support | Research only |

Current priority: validate desktop services, profiles and application compatibility. GPU tuning is available as an opt-in profile; game workloads and desktop presentation remain validation gates. VR remains secondary.

Prioritize the smallest vertical slice: isolated CLI workload, one explicit
host export, one real GPU application. Extend the existing backend only after
that slice works. Consider Kata or crosvm as alternative backends if requirements
cannot be met by krun; do not combine multiple VMMs inside one workload.

Future decisions must be documented as ADRs: chosen runtime and versions,
external kernel packaging, graphical transport, network isolation, broker IPC,
image and asset provenance, confidential computation. Reject features that
silently relax the selected security mode.

### Current development priority

GPU synchronization tuning is measured on one RTX 3060 host and available as an opt-in per-application profile; it is not a universal default. The local headless GPU acceptance gate is complete; validate desktop presentation and real game workloads separately. Then advance real desktop applications: persistent data, private networking, audio playback broker, application profiles, and X11/OpenGL. VR remains secondary. See [desktop services](SERVICES.md) for the preview and acceptance gates.
