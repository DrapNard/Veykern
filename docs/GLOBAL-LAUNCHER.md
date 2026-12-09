# Global application launcher and permission preview

Veykern is a generic isolated application runtime, not an integration for a
particular launcher or application. The existing Rust OCI CLI stays available.
The embedded host frontend uses Python 3.11+ (standard library only), binutils
(`readelf`), optional pacman metadata, and the local rootless Podman backend.
It never runs `ldd`, application scripts, or application binaries on the host.
The shared runtime is a local image, not a shared running VM. Each launch has
its own kernel, private data, service endpoints, and live read-only application mounts.

## Setup

Install `python`, `binutils`, and either `kdialog` (KDE) or `zenity` (GTK) on
Arch. Use the existing patched krun with the new file portal annotation. Build
from the repository root, using the existing local Wayland base image:

```sh
podman build --pull=never -t localhost/veykern-runtime:dev \
    -f examples/runtime/Containerfile .
cargo fmt && cargo test --locked && cargo install --path . --locked
```

The runtime override defaults to `~/.local/libexec/veykern/krun` or the current
maintainer checkout `~/Dev/crun-veykern/krun` if present; set `VEYKERN_RUNTIME`
to another absolute executable path when needed. No launch pulls images or
installs packages. The shared image build uses Arch packages and is not pinned
byte-for-byte; the local image ID is pinned for each actual launch.

```sh
veykern app-plan firefox
veykern firefox
veykern -- /usr/bin/blender
VEYKERN_NETWORK=1 VEYKERN_MICROPHONE=0 veykern -- firefox --no-remote
veykern desktop-install firefox
veykern permissions list
veykern permissions reset ID
```

For the measured experimental Venus tuning on one RTX 3060 host, copy
`examples/runtime/profiles/gpu-latency.toml` to
`~/.config/veykern/profiles/gpu-latency.toml`, then launch only the selected app
with `VEYKERN_PROFILE=gpu-latency VN_PERF=no_timeline_sync veykern -- PROGRAM`.
This profile pins 8 guest vCPUs and forwards `VN_PERF`; see the
[measurement and caveats](results/cachyos-gpu-tuning-2026-12-09.md). Re-measure
on other hardware before using it there.

In another launcher, use `veykern -- PROGRAM ARG...`, e.g. `veykern -- %command%`
in a launch-options field. `--` also allows executables whose names collide with
Veykern management verbs. `env KEY=value ... PROGRAM` literal assignments are
supported; arbitrary shell evaluation and `env` option parsing on the host are
not. The frontend passes argument vectors, forwards INT/TERM/HUP to its backend
process group, and returns the backend exit status. Interactive terminal I/O,
concurrent launches of the same stable workload name, and forced-kill cleanup
are not complete; the low-level CLI remains available.

## Environment and profiles

Precedence: built-in defaults < `~/.config/veykern/config.toml` < selected
`~/.config/veykern/profiles/NAME.toml` < explicit `VEYKERN_*` environment values.
The config directory must be user-owned and mode 0700. Use
`examples/runtime/config.toml` as a starting point. For permission values `ask`
(or absent where that is the default), a remembered matching decision takes
precedence over a new dialog. Explicit 0/1 takes precedence over remembered
choices. Cancellation and missing dialog utilities are denial. A headless
terminal can request a textual decision; noninteractive headless execution
fails closed for unknown sensitive permissions.

| Variable | Values / default |
| --- | --- |
| VEYKERN_RUNTIME | absolute path, detected from local installation |
| VEYKERN_IMAGE | local image, `localhost/veykern-runtime:dev` |
| VEYKERN_SOURCE | `host` (default) or `guest` (explicit existing image command) |
| VEYKERN_PROFILE | profile name, default `default` |
| VEYKERN_DISPLAY | auto, 0, 1 |
| VEYKERN_AUDIO | 1, 0, ask; default 1 when graphical |
| VEYKERN_MICROPHONE | ask, 0, 1; default ask when graphical |
| VEYKERN_NETWORK | ask, 0, 1; default ask |
| VEYKERN_PERSIST | 1, 0, ask; private volume by default |
| VEYKERN_CPU | auto or 1–16 vCPUs |
| VEYKERN_RAM | auto or MiB (128–1048576) |
| VEYKERN_GPU | auto, 0, or explicit flags; auto uses experimental 962 when a render node exists |
| VEYKERN_XWAYLAND | auto, 0, 1; auto in graphical sessions |
| VEYKERN_OPENGL | auto, zink, software, off; auto selects Zink only without XWayland |
| VEYKERN_CWD | ask, ro, rw, 0; unknown working directory is private |
| VEYKERN_FILES | ask, 0, 1; explicit file argument exports are read-only |
| VEYKERN_FILE_PORTAL | auto, 0, 1; picker capability, not a blanket file grant |
| VEYKERN_PACKAGE_ASSETS | 1, 0; default 1 for the executable's installed Arch package |
| VEYKERN_BUNDLE | optional absolute selected application directory under HOME, /opt or a mounted game drive |
| VEYKERN_APPIMAGE_EXTRACT | 0 by default; 1 explicitly allows guest-side extract-and-run |
| VEYKERN_LOADER | guest (default), host (experimental explicit glibc loader) |
| VEYKERN_FORWARD_ENV | comma-separated explicitly permitted additional variable names |

Locale and a small set of UI variables are inherited. Host display, runtime
sockets, D-Bus, PulseAudio, PipeWire, HOME, PATH, loader variables and host GPU
ICD paths are not blindly copied into the guest. The guest uses its own paths,
loader/graphics stack, D-Bus session and private home. Explicit extra environment
variables and literal `env` assignments are workload data, not host shell syntax.
Do not explicitly forward secrets unless they are intended for the workload.
The frontend also strips loader and arbitrary launcher variables from its host
helper subprocesses. A caller that injects code into the frontend before it
starts is outside this same-user isolation model.

## Permissions and identity

The host renders a KDE or GTK decision dialog with Allow once, Always allow,
Deny once, Always deny; the safe default is deny. The host chooses the application
label and canonical executable, not the guest. The JSON permission store is
mode 0600, locked and atomically replaced in the private config directory.
Remembered grants are bound conservatively to the canonical application key,
application mount metadata fingerprint, local image ID, loader and forwarded environment.
The fingerprint includes path, inode, device, size, mode, mtime and ctime; it is
not a cryptographic content measurement or a frozen snapshot. Ordinary updates
invalidate remembered decisions. Files can change on the host while the VM runs;
this preview assumes the host user and installation directories are trusted.
Generic interpreters, scripts and guest-image commands also bind the exact
arguments. Updates or changed wrapper invocation can prompt again. The
app name/icon and window app_id are presentation metadata, not authorization.
The authority is the whole VM workload, not individually authenticated guest
processes. Profiles and explicit environment grants are user-selected policies.

The frontend reads matching installed `.desktop` metadata without evaluating
its Exec field. Original app IDs and X11 properties remain unmodified. An
optional generated Veykern shortcut uses the matched icon and does not replace
the existing entry. No window-protocol rewriting or automatic AppImage icon
extraction is provided. Taskbar grouping depends on the compositor and the
application's original app_id / WM_CLASS.

The current network and microphone grants must be settled **before VM boot**,
including when set to ask. They are not yet intercepted at first socket or
capture use; network access covers all reachable destinations and is not
separated into internet/LAN grants. The microphone uses the existing capture
channel for the whole session when allowed. Webcam, USB, notifications, screen
capture and generic app-to-app D-Bus permissions are not implemented. No raw
host D-Bus or arbitrary host sockets are forwarded. Implementing transparent
on-demand access needs service-specific mediation, not simply a dialog.

## On-demand file import

The optional `--file-portal` low-level flag enables the VM-private VSOCK 41003
mapping. It starts a dedicated host picker service, accepts only the fixed
`OPEN` operation, and does not accept a path or command from the guest. A user
must select a regular non-hidden file below HOME. The selected file is opened
with no final symlink following and verified through the descriptor. At most
64 MiB per file and 16 requests per VM session, with rate limiting. The response
is a bounded header and file bytes, not a host mount or a credential. Files
arrive in a private guest `/tmp/veykern-import-*` directory. They are copies;
there is no writeback, persistence or grant to other host files.

```sh
VEYKERN_SOURCE=guest VEYKERN_NETWORK=0 VEYKERN_MICROPHONE=0 \
VEYKERN_AUDIO=0 VEYKERN_CWD=0 VEYKERN_XWAYLAND=0 \
veykern -- sh -ec 'p=$(veykern-open-file); wc -c "$p"'
```

This is a real guest-initiated file import helper, not an implementation of
`org.freedesktop.portal.FileChooser`. Unmodified GTK/Qt applications do not
automatically call it. Full XDG portal and document FD integration require a
guest portal frontend and a VM-aware host broker. The picker is opt-in in the
raw CLI; the high-level launcher enables it for graphical sessions unless
`VEYKERN_FILE_PORTAL=0` or `VEYKERN_FILES=0`.

## Live application mounts (zero payload staging)

The native launcher resolves executable and ELF metadata without running the
program on the host. It exports individual selected package files and resolved
libraries using read-only OCI bind mounts through the existing krun VirtioFS
root filesystem. The relocated tree remains `/opt/veykern/launch/root`.
A separate small private mount at `/opt/veykern/launch/control` contains the
launch script only. There is no application data copy, reflink, hardlink or
persistent payload cache. The old 2 GiB staging limit is removed. Individual
exports are capped at 512 mounts and a bounded argument list; large installed
packages may need a selected application bundle. No implicit whole-system mount
or writable installation export is introduced.

For portable applications or games, select the installation directory once
with a profile or `VEYKERN_BUNDLE`. The executable must be inside the bundle:

```sh
VEYKERN_BUNDLE="$HOME/Games/Example" VEYKERN_NETWORK=1 \
    veykern -- "$HOME/Games/Example/example"
```

The whole selected directory is one read-only bind mount; external ELF
libraries are additional individual mounts. The resolver walks metadata and
indexes candidate shared libraries without reading large data archives. The
actual executable dependency closure is still inspected with readelf. The
bundle is the explicit authorization to expose its contents, not a document
portal. Select only application data, never a library root or the whole home.
HOME, /opt, and selected directories under /mnt, /media and /run/media are
supported. The frontend rejects special files, privileged files, external or
absolute symlinks, credential directory names and different-device descendants.
It is not a race-free filesystem snapshot or mount namespace auditor; direct
low-level `--mount-bundle-ro` callers are responsible for the chosen subtree.
With CWD enabled the launcher uses the current directory inside the bundle, or
the target executable's directory; `VEYKERN_CWD=0` keeps a private working
directory. Explicit arguments inside the bundle are translated to the existing
mount rather than duplicated. Private saves and configuration continue to use
the existing persistent volume. Programs that must write into their installation
are not transparently supported yet (copy-on-write upper layer is future work).

The runtime glibc and GPU libraries remain the default. The resolver avoids
selecting host GPU drivers in its ELF closure; a full explicitly mounted bundle
can contain its own libraries and RPATHs, so driver/ABI compatibility must still
be tested. `VEYKERN_LOADER=host` selects an explicit mounted glibc loader. Scripts
use guest interpreters. Type-2 AppImages are mounted as original files and run
with their own guest FUSE runtime by default, requiring guest FUSE support;
`VEYKERN_APPIMAGE_EXTRACT=1` is an explicit opt-in to extraction inside the guest
and can consume extra storage. Nothing is silently extracted on the host.
The static resolver is not a complete glibc loader: dlopen plugin dependencies,
32-bit support, absolute host resource paths, arbitrary child executables, and
complex launcher/Proton wrappers remain incomplete. No launcher-specific
compatibility is claimed. No persistent metadata cache is implemented yet.

Read-only enforcement and actual file visibility must be validated in the real
VM. The existing crun mount namespace must remain in place; libkrun alone does
not isolate arbitrary host directory shares. No DAX or zero-copy RAM claim is
made. The file-picker portal still intentionally transfers a user-selected file
(up to 64 MiB); this is independent of application installation mounts.

References:
- https://specifications.freedesktop.org/desktop-entry/latest-single/
- https://man.archlinux.org/man/ld.so.8
- https://docs.appimage.org/user-guide/troubleshooting/fuse.html
- https://flatpak.github.io/xdg-desktop-portal/docs/security-model.html
- https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Documents.html
- https://github.com/libkrun/libkrun/blob/main/docs/security-model.md

The newer [Session v2 preview](SESSION-V2.md) describes the opt-in guest
copy-on-write layer, UID 1000, on-demand microphone consent, restricted host
service requests and automatic bundle discovery. It supersedes the earlier
static microphone/session startup descriptions when enabled.
