# Roadmap and acceptance criteria

The following phases are capability gates, not release dates or promises.

| Phase | Deliverable | Acceptance gate | Status |
|---|---|---|---|
| A | CLI and backend contracts | Unit tests, lint, deterministic plans | Source implemented; execution pending |
| B | Native and microVM workloads | Local rootless smoke tests, distinct guest boot | Maintainer smoke test passed |
| C | Host asset exports and limits | Read-only and network-negative tests, resource measurements | Selected read-only export passed; other enforcement pending |
| D | Vulkan acceleration | Render a real workload; identify GPU; compare frame times | Patched krun: enumeration, compute and headless rendering reported; matched comparative graphics benchmark pending |
| E | Desktop services | Wayland surface, audio output, permission/revocation tests | Manual SHM on KDE reported; alpha.4 CLI bridge implemented, test pending; audio/policy pending |
| F | Steam and Proton | Approved offline test title, prefix persistence and compatibility | Design only |
| G | VR | Headset test, latency/frame pacing, failure recovery | Design only |
| H | Trusted execution | Independent threat-model review, genuine evidence and relying-party support | Research only |

Current priority: desktop integration, then GPU profiling and optimization, then gaming integration. VR is secondary.

Prioritize the smallest vertical slice: isolated CLI workload, one explicit
host export, one real GPU application. Extend the existing backend only after
that slice works. Consider Kata or crosvm as alternative backends if requirements
cannot be met by krun; do not combine multiple VMMs inside one workload.

Future decisions must be documented as ADRs: chosen runtime and versions,
external kernel packaging, graphical transport, network isolation, broker IPC,
image and asset provenance, confidential computation. Reject features that
silently relax the selected security mode.

### Current development priority

Advance real desktop applications before more GPU microbenchmark tuning: persistent data, private networking, audio playback broker, application profiles, X11/OpenGL, then Steam/Proton. VR remains secondary. See [desktop services](SERVICES.md) for the preview and acceptance gates.
