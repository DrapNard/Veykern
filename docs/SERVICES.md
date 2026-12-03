# Desktop services preview (alpha.5 development)

## Persistent data

`--persist` creates or reuses one explicitly labelled local Podman named volume
for the workload name. The volume is mounted at `/var/lib/veykern`; HOME and
XDG config, data, state and cache paths point there. The image root filesystem
remains read-only. This is intentionally one home per workload, not arbitrary
read-write host export. The first release targets images whose effective user
can write the volume (including the root-mapped Arch example). Non-root images
may need a dedicated ownership setup; do not broaden host permissions to fix it.

The volume outlives `--ephemeral` and container removal. `veykern data list`,
`veykern data inspect NAME`, and `veykern data remove NAME --yes` are separate
operations; the last permanently deletes the volume and is never forced.
Creation is idempotent and existing volumes must use the local driver, have
matching labels, and have no custom driver options. The `nocopy,nocreate`
options prevent image seeding and automatic creation after inspection.
Labels are an accidental-misuse guard, not a defense against a malicious user
with access to the same Podman store. Disk quotas, encryption, backup, concurrent
session locking and races with same-user Podman operations are not addressed.

## Network

Offline mode explicitly requests `--network=none`. `--network` explicitly
requests Podman's `private` mode instead of inheriting a configured host-network
default. The rootless backend depends on Podman configuration; libkrun may use
TSI to proxy sockets. No ports are published by Veykern. Private is not an
Internet-only firewall; host/LAN reachability, DNS and negative access tests
must be validated for each runtime combination. Never use this as a claim of
complete network isolation. No silent fallback to host networking is provided.

## Audio preview: explicit external Pulse server

Applications using libpulse can connect to an existing, intentionally exposed
PulseAudio-compatible server with `--network --audio-server tcp:HOST:PORT`.
The runtime sets only `PULSE_SERVER`. A single IPv4 address or DNS hostname
and numeric nonzero port is accepted; no implicit Unix socket forwarding,
server creation, anonymous listener, host firewall change or cookie discovery.
If the endpoint requires an authentication cookie, provision a dedicated cookie
outside restricted host directories, export the specific regular file with
`--mount-ro HOST:/mnt/pulse-cookie`, and pass `--audio-cookie /mnt/pulse-cookie`.
Do not export a general desktop cookie to an untrusted guest. Use a scoped,
trusted endpoint reachable from the selected rootless network and protect the
transport appropriately. Pulse native TCP is not inherently encrypted and can
expose recording, controls and more than playback depending on server policy.
This preview is not a playback-only broker or a sandbox for the audio protocol.
Do not expose an unrestricted desktop server or open it to the LAN. PipeWire
native clients are not automatically redirected by `PULSE_SERVER`.

For a previously provisioned endpoint, validate using `pactl info` or `paplay`
from the desktop image. No particular host endpoint has been provisioned or
validated by this change. For experimental playback-only VSOCK audio, see [desktop transport](DESKTOP.md). Capture remains a future gate.

## Browser smoke test

Build a separate image to preserve the Vulkan benchmark environment:

```sh
podman build -t localhost/veykern-desktop:dev -f examples/desktop/Containerfile examples/desktop
VEYKERN_RUNTIME="$HOME/Dev/crun-veykern/krun" ./scripts/smoke-desktop-services.sh
veykern run --name firefox --image localhost/veykern-desktop:dev \
  --runtime "$HOME/Dev/crun-veykern/krun" --display wayland --persist --network \
  --gpu-flags 962 --ram-mib 4096 --cpus 4 --ephemeral -- \
  env MOZ_ENABLE_WAYLAND=1 MESA_VK_WSI_DEBUG=sw firefox --no-remote
```

The Firefox command is an acceptance test, not a claim that Firefox's GPU
compositor or internal process sandbox is already working with Venus. Do not
turn off Firefox's sandbox to make it work. Test bookmarks across two boots,
check `about:support`, and preserve the profile when collecting error logs.
The smoke script checks a positive and a negative HTTPS request and two guest
boot IDs. Its test volume is removed on success and retained on failure.

## Upstream references

- Podman run: https://docs.podman.io/en/stable/markdown/podman-run.1.html
- Podman volume create: https://docs.podman.io/en/latest/markdown/podman-volume-create.1.html
- krun networking: https://github.com/containers/crun/blob/main/krun.1.md
- libkrun security model: https://github.com/libkrun/libkrun/blob/main/docs/security-model.md
- PulseAudio client authentication: https://wiki.freedesktop.org/Software/PulseAudio/Documentation/User/Network/
- PipeWire Pulse protocol: https://docs.pipewire.org/page_module_protocol_pulse.html
