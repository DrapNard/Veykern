# Session v2 and host service mediation (experimental)

This supersedes the global launcher's previous audio startup and static
microphone consent for session v2. Rebuild `localhost/veykern-runtime:dev`
using `examples/runtime/Containerfile`. The previous low-level `run` and
legacy image transports are retained. `VEYKERN_SESSION_V2=0` explicitly
selects the old bootstrap for troubleshooting; no automatic fallback occurs.
The host uses the same rootless Podman/crun configuration, dropped host
capabilities, explicit exports and existing four VSOCK ports. No crun patch
is needed. No host session bus, GPU socket, or microphone device is shared.

## 1. Guest-only copy-on-write

Set `VEYKERN_COW=1` for an explicitly selected or consented automatic bundle.
`VEYKERN_COW_MIB=2048` limits the temporary guest tmpfs upper layer (16–65536
MiB). The original OCI bundle export is read-only. Inside the VM a private
mount namespace overlays that path using the Linux kernel OverlayFS driver.
`upperdir` and `workdir` are on guest tmpfs, never the host installation.
The VM must provide mount/unshare and OverlayFS support; failure stops launch
without changing to a writable host export. The upper is volatile and discarded
on VM termination. Saves in the normal private data volume remain persistent.
OverlayFS copies an individual file on first modification; this is not block
level copy-on-write. Modifying a huge archive may exceed the upper budget.
There is no full-install copy or persistent payload cache. DAX is not assumed.

```sh
VEYKERN_BUNDLE="$HOME/Games/Example" VEYKERN_COW=1 VEYKERN_CWD=ro \
    veykern -- "$HOME/Games/Example/play"
```

## 2. Guest user

`VEYKERN_GUEST_UID=1000` is an explicit preview. The image provides UID/GID
1000 and the guest bootstrap uses setpriv with no-new-privs and cleared
supplementary groups/capabilities before starting the private bus, audio,
Waypipe and application. A root launch remains the default until target
validation. Only a tiny generated launch script is copied to private guest
scratch space; app assets remain mounted. For a persistent workload, a new
`/var/lib/veykern/user-1000` home is used; existing root application data is
not migrated or recursively chowned. The parent volume must be traversable.
VirtioFS UID mapping, root-owned mode-0700 application trees and GPU device
permissions can prevent this mode from working. No host user namespace or
capability is relaxed to make it work. COW and UID 1000 do not make every
lower file writable; normal guest permissions continue to apply.

## 3. Session supervision

Prepare guest machine ID and private HOME/runtime, establish the D-Bus session,
then start audio and Waypipe. Update only guest D-Bus activation environment
with the proxied display. The default local portal configuration uses GTK;
optional Veykern portal routing is selected explicitly. The image includes
English and French UTF-8 locales and NSS/PKCS#11 runtime modules. Owned guest
children receive termination and are reaped. A short shutdown grace on the
host preserves the real application exit status when audio or Waypipe exits
just before the VM. Graphical native Ctrl+C requests stop through a private
host-only marker; the backend uses its invocation-owned CID and then reaps
services. A timeout or repeated interruption falls back to the process group.
Abrupt host process death still requires runtime lifecycle cleanup validation. The VM is ephemeral as a final boundary.

## 4. XDG and explicit host services

The existing VSOCK 41003 file service accepts a limited set of typed requests.
A user-selected file (64 MiB maximum, non-hidden regular file under HOME) is
transferred as a private guest copy. This voluntary import is not application
staging. `VEYKERN_FILES=0` denies OPEN at the host even when notifications or
URI handling are enabled. Cancellation shuts down the connection and closes
the host picker when the VSOCK proxy reports disconnect.

`VEYKERN_XDG_PORTALS=1` selects a guest-local backend implementing
`org.freedesktop.impl.portal.FileChooser.OpenFile` for one read-only file and
plain-text `org.freedesktop.impl.portal.Notification`. GTK portal use is
requested in this mode. Unsupported folder/multiple/choices requests and
SaveFile/SaveFiles return failure; no host file writeback, filter fidelity,
window parenting, notification actions or general Qt compatibility is claimed.
Notification withdrawal/replacement is best effort on the host notification
server using only IDs returned to this VM broker. Test actual D-Bus service
activation and desktop behavior before enabling it by default.

The explicit guest helpers also work without forcing the XDG backend:

```sh
veykern-open-file
veykern-notify 'Example' 'Hello from the guest'
veykern-open-uri https://example.org
```

Host `libnotify` (notify-send), `glib2` (gdbus), `xdg-utils` (xdg-open), and
KDialog or Zenity are required for their respective operations. Notifications
and URI permissions accept `ask`, `0`, `1`; unknown notifications ask once per
VM session, unknown URI requests ask per link. The host chooses the application
label. Guest input is bounded, plain text, or a validated HTTP(S) URL. Local
paths, custom URI schemes, embedded credentials and arbitrary host commands
are rejected. Opening a URI asks the host browser to open a link, not an IP
network filtering mechanism. A successful response means the opener started,
not that the browser loaded the page. These are restricted interapplication
operations, not a generic D-Bus proxy or arbitrary app-to-app RPC. The broker
limits requests and serializes dialogs; an unknown or unavailable action fails
closed. `VEYKERN_FILE_PORTAL=0` disables this entire service endpoint.

## 5. Capture permission on demand

For high-level session v2 launches, `VEYKERN_MICROPHONE=0` omits the capture
endpoint. `ask` and `1` provide a guest virtual source. A guest monitor watches
for clients of that source; when none are connected it does not open the host
capture socket. Each new stream is subject to the host gate before starting
pw-cat. Explicit allow, saved permissions and new interactive permission
decisions use the existing application identity and fingerprint. Allow once
covers that recording; persistent allow/deny applies to that application
fingerprint. The socket is not itself a grant. If the guest disconnects while
waiting for a decision, the gate cancels its dialog and avoids recording.
When source clients disappear the guest stops its stream; the host recorder
exits on disconnect. Denial does not terminate the application. This is a
per-VM grant, not proof of the identity of an individual in-guest process;
a compromised guest can request consent directly, subject to the same host
gate and rate limits. A denied source may remain visible/silent in the guest.
There is no device selection or in-guest indicator yet. The raw low-level
`run --microphone` still explicitly grants capture for that invocation.

## 6. Automatic installation discovery

The resolver recognizes a single game/application directory under `~/Games`,
`/opt`, or a `steamapps/common/<title>` tree on supported drives. The selected
root is shown in `app-plan`. A host permission prompt explicitly authorizes
that directory before mounting; saved grants use the existing fingerprint.
No arbitrary parent directory or whole game library is automatically mounted.
`VEYKERN_AUTO_BUNDLE=0` disables discovery, and explicit `VEYKERN_BUNDLE` wins.
The existing bundle metadata walk and read-only export policy remain; no
asset payload is read or copied. This is generic path detection, not a Steam
or Proton compatibility claim.

## References and validation boundaries

- https://docs.kernel.org/filesystems/overlayfs.html
- https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.impl.portal.FileChooser.html
- https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.impl.portal.Notification.html
- https://flatpak.github.io/xdg-desktop-portal/docs/portals.conf.html
- https://github.com/libkrun/libkrun/blob/main/docs/security-model.md

Python tests exercise policy, live mounts, recursive ELF closure, bounded
service requests over real Unix streams, microphone demand transitions,
launch argv, private guest D-Bus session in a local fixture, and invalid
bootstrap configurations. The actual Rust build, libkrun guest, mount
namespace, OverlayFS, UID mapping, host dialogs, PipeWire and XDG backend
activation need target-machine validation. The implementation is not an
isolation audit, and host filesystem permission, network and VMM boundaries
remain unchanged.
