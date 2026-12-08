//! Foreground Wayland SHM transport. No host session socket is mounted into the VM.
//! Waypipe is a protocol proxy, not a security boundary.

use crate::backend::Plan;

// The only shell fragment is fixed, never constructed from workload arguments.
// Keep stdout exclusively for binary protocol data and forward app logs to stderr.
pub const GUEST_BRIDGE: &str = r#"
unset WAYLAND_SOCKET WAYLAND_DISPLAY DISPLAY
XDG_RUNTIME_DIR=$(mktemp -d /tmp/veykern.XXXXXX)
export XDG_RUNTIME_DIR
chmod 700 "$XDG_RUNTIME_DIR"
socket="$XDG_RUNTIME_DIR/bridge.sock"
exec 3<&0
socat UNIX-LISTEN:"$socket" STDIO <&3 &
pid=$!
cleanup() {
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    rm -rf -- "$XDG_RUNTIME_DIR"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
for i in $(seq 1 50); do
    [ -S "$socket" ] && break
    kill -0 "$pid" 2>/dev/null || exit 1
    sleep 0.1
done
test -S "$socket"
waypipe --no-gpu --oneshot -s "$socket" server -- "$@" </dev/null >&2 3<&-
"#;

/// Multi-connection guest transport. No binary protocol on stdout.
pub const GUEST_VSOCK: &str = r#"
unset WAYLAND_SOCKET WAYLAND_DISPLAY DISPLAY
XDG_RUNTIME_DIR=$(mktemp -d /tmp/veykern.XXXXXX)
export XDG_RUNTIME_DIR
chmod 700 "$XDG_RUNTIME_DIR"
trap 'rm -rf -- "$XDG_RUNTIME_DIR"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
if [ "${VEYKERN_XWAYLAND:-0}" = 1 ]; then
    waypipe --no-gpu --compress lz4 --vsock --socket 2:41000 --display wayland-veykern --xwls server -- "$@" </dev/null
else
    waypipe --no-gpu --compress lz4 --vsock --socket 2:41000 --display wayland-veykern server -- "$@" </dev/null
fi
"#;

/// Playback-only PCM from the guest. The guest image supplies the helper.
pub const GUEST_AUDIO: &str = r#"
exec /usr/local/bin/veykern-audio-session "$@"
"#;

#[cfg(not(unix))]
pub fn run(_: &Plan) -> Result<u8, String> {
    Err("Wayland transport requires Unix domain sockets".into())
}

#[cfg(unix)]
mod unix {
    use super::*;
    use std::fs::{self, DirBuilder, File};
    use std::io::{self, Read};
    use std::os::fd::OwnedFd;
    use std::os::unix::fs::{DirBuilderExt, FileTypeExt, PermissionsExt};
    use std::os::unix::net::UnixStream;
    use std::path::{Path, PathBuf};
    use std::process::{Child, Command, ExitStatus, Stdio};
    use std::thread;
    use std::time::{Duration, Instant};

    const POLL: Duration = Duration::from_millis(25);
    const STARTUP: Duration = Duration::from_secs(5);
    const SHUTDOWN: Duration = Duration::from_secs(5);

    fn describe(error: io::Error) -> String {
        format!("Wayland bridge: {error}")
    }

    struct SessionDir(PathBuf);

    impl SessionDir {
        fn create(root: &Path) -> io::Result<Self> {
            let mut random = [0u8; 8];
            File::open("/dev/urandom")?.read_exact(&mut random)?;
            let path = root.join(format!("veykern-{:016x}", u64::from_ne_bytes(random)));
            DirBuilder::new().mode(0o700).create(&path)?;
            Ok(Self(path))
        }
    }

    impl Drop for SessionDir {
        fn drop(&mut self) {
            if let Err(error) = fs::remove_dir_all(&self.0) {
                eprintln!("veykern: cannot clean {}: {error}", self.0.display());
            }
        }
    }

    // Reap the specific children we own, including launch error paths.
    struct ManagedChild(Child);

    impl Drop for ManagedChild {
        fn drop(&mut self) {
            if !matches!(self.0.try_wait(), Ok(Some(_))) {
                let _ = self.0.kill();
                let _ = self.0.wait();
            }
        }
    }

    fn runtime_dir() -> Result<PathBuf, String> {
        let root = std::env::var_os("XDG_RUNTIME_DIR")
            .map(PathBuf::from)
            .ok_or("XDG_RUNTIME_DIR is not set; launch from a Wayland session")?;
        if !root.is_absolute() {
            return Err("XDG_RUNTIME_DIR must be absolute".into());
        }
        let root = root.canonicalize().map_err(describe)?;
        let metadata = root.metadata().map_err(describe)?;
        if !metadata.is_dir() || metadata.permissions().mode() & 0o077 != 0 {
            return Err("XDG_RUNTIME_DIR must be a private directory".into());
        }
        let display = std::env::var_os("WAYLAND_DISPLAY").ok_or("WAYLAND_DISPLAY is not set")?;
        if display.is_empty()
            || !root
                .join(display)
                .metadata()
                .map_err(describe)?
                .file_type()
                .is_socket()
        {
            return Err("WAYLAND_DISPLAY does not identify a live Unix socket".into());
        }
        Ok(root)
    }

    fn connect(socket: &Path, client: &mut ManagedChild) -> Result<UnixStream, String> {
        let deadline = Instant::now() + STARTUP;
        loop {
            if let Some(status) = client.0.try_wait().map_err(describe)? {
                return Err(format!("Waypipe client exited before connecting: {status}"));
            }
            match UnixStream::connect(socket) {
                Ok(stream) => return Ok(stream),
                Err(error)
                    if matches!(
                        error.kind(),
                        io::ErrorKind::NotFound | io::ErrorKind::ConnectionRefused
                    ) && Instant::now() < deadline =>
                {
                    thread::sleep(POLL)
                }
                Err(error) => return Err(format!("cannot connect to Waypipe client: {error}")),
            }
        }
    }

    fn attach(command: &mut Command, stream: UnixStream) -> io::Result<ManagedChild> {
        let input: OwnedFd = stream.try_clone()?.into();
        let output: OwnedFd = stream.into();
        command
            .stdin(Stdio::from(input))
            .stdout(Stdio::from(output))
            .stderr(Stdio::inherit());
        command.spawn().map(ManagedChild)
    }

    fn status_code(status: ExitStatus) -> u8 {
        use std::os::unix::process::ExitStatusExt;
        status
            .code()
            .or_else(|| status.signal().map(|signal| 128 + signal))
            .unwrap_or(1)
            .clamp(0, 255) as u8
    }

    fn wait_until(child: &mut ManagedChild, duration: Duration) -> io::Result<Option<ExitStatus>> {
        let deadline = Instant::now() + duration;
        loop {
            if let Some(status) = child.0.try_wait()? {
                return Ok(Some(status));
            }
            if Instant::now() >= deadline {
                return Ok(None);
            }
            thread::sleep(POLL);
        }
    }

    // Only the ID created by this invocation is eligible for forced cleanup.
    fn stop_container(cidfile: &Path) {
        let Ok(id) = fs::read_to_string(cidfile) else {
            return;
        };
        let id = id.trim();
        if id.len() != 64 || !id.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            eprintln!("veykern: invalid container ID; skipping forced cleanup");
            return;
        }
        let command = Command::new("podman")
            .args(["--remote=false", "stop", "--ignore", "--time=2", id])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .spawn();
        match command {
            Ok(child) => {
                let mut child = ManagedChild(child);
                if !matches!(wait_until(&mut child, SHUTDOWN), Ok(Some(status)) if status.success())
                {
                    eprintln!("veykern: container cleanup failed; inspect the workload manually");
                }
            }
            Err(error) => eprintln!("veykern: cannot stop container: {error}"),
        }
    }

    fn supervise(client: &mut ManagedChild, guest: &mut ManagedChild) -> Result<u8, String> {
        loop {
            if let Some(status) = guest.0.try_wait().map_err(describe)? {
                let peer = wait_until(client, SHUTDOWN).map_err(describe)?;
                if !status.success() {
                    return Ok(status_code(status));
                }
                return match peer {
                    Some(peer) => Ok(status_code(peer)),
                    None => Err("Waypipe client did not exit after guest shutdown".into()),
                };
            }
            if let Some(peer) = client.0.try_wait().map_err(describe)? {
                let status = wait_until(guest, SHUTDOWN).map_err(describe)?;
                return match status {
                    Some(status) if !status.success() => Ok(status_code(status)),
                    Some(_) => Ok(status_code(peer)),
                    None => Err(format!(
                        "Waypipe client exited ({peer}) but guest did not stop"
                    )),
                };
            }
            thread::sleep(POLL);
        }
    }

    // A multi-connection client stays alive after the application exits.
    fn wait_socket(socket: &Path, client: &mut ManagedChild) -> Result<(), String> {
        let deadline = Instant::now() + STARTUP;
        loop {
            if let Some(status) = client.0.try_wait().map_err(describe)? {
                return Err(format!("Waypipe client exited before readiness: {status}"));
            }
            match fs::symlink_metadata(socket) {
                Ok(metadata) if metadata.file_type().is_socket() => return Ok(()),
                Ok(_) => return Err("Waypipe endpoint is not a Unix socket".into()),
                Err(error)
                    if error.kind() == io::ErrorKind::NotFound && Instant::now() < deadline =>
                {
                    thread::sleep(POLL)
                }
                Err(error) => return Err(format!("Waypipe socket unavailable: {error}")),
            }
        }
    }

    // Only the native host frontend can create this marker, outside guest exports.
    fn requested_stop() -> Option<u8> {
        let marker = std::env::var_os("VEYKERN_HOST_STOP_FILE")?;
        let signal = fs::read_to_string(marker).ok()?;
        match signal.trim() {
            "1" => Some(129),
            "2" => Some(130),
            "15" => Some(143),
            _ => None,
        }
    }

    fn supervise_vsock(client: &mut ManagedChild, guest: &mut ManagedChild) -> Result<u8, String> {
        loop {
            if let Some(code) = requested_stop() {
                return Ok(code);
            }
            if let Some(status) = guest.0.try_wait().map_err(describe)? {
                return Ok(status_code(status));
            }
            if let Some(status) = client.0.try_wait().map_err(describe)? {
                return Err(format!("Waypipe client exited before guest: {status}"));
            }
            thread::sleep(POLL);
        }
    }

    struct AudioBridge {
        capture: bool,
        lazy: bool,
        listener: Option<std::os::unix::net::UnixListener>,
        playback: Option<ManagedChild>,
        deadline: Instant,
        next_request: Instant,
        requests: u32,
    }

    impl AudioBridge {
        fn bind(path: &Path, capture: bool, lazy: bool) -> Result<Self, String> {
            let listener = std::os::unix::net::UnixListener::bind(path).map_err(describe)?;
            fs::set_permissions(path, fs::Permissions::from_mode(0o600)).map_err(describe)?;
            listener.set_nonblocking(true).map_err(describe)?;
            Ok(Self {
                capture,
                lazy,
                listener: Some(listener),
                playback: None,
                deadline: Instant::now() + Duration::from_secs(30),
                next_request: Instant::now(),
                requests: 0,
            })
        }

        fn tick(&mut self) -> Result<(), String> {
            if let Some(player) = &mut self.playback {
                if let Some(status) = player.0.try_wait().map_err(describe)? {
                    if self.lazy {
                        // Denial, application stop, or host recorder exit ends only this recording.
                        self.playback = None;
                        self.next_request = Instant::now() + Duration::from_secs(2);
                    } else if !status.success() {
                        let direction = if self.capture { "capture" } else { "playback" };
                        return Err(format!("audio {direction} exited: {status}"));
                    }
                }
                return Ok(());
            }
            let listener = self.listener.as_ref().ok_or("audio listener missing")?;
            match listener.accept() {
                Ok((stream, _)) => {
                    if self.lazy && (self.requests >= 16 || Instant::now() < self.next_request) {
                        // Dropping the connection denies it without opening host audio.
                        return Ok(());
                    }
                    stream.set_nonblocking(false).map_err(describe)?;
                    let fd: OwnedFd = stream.into();
                    let mut command = if self.lazy {
                        let mut gate = Command::new("/usr/bin/python3");
                        gate.args([
                            "-I",
                            "-c",
                            include_str!("native_launcher.py"),
                            "--internal-mic-gate",
                        ]);
                        gate
                    } else {
                        let mut recorder = Command::new("pw-cat");
                        if self.capture {
                            recorder.args([
                                "--record",
                                "--raw",
                                "--rate=48000",
                                "--channels=1",
                                "--format=s16",
                                "--latency=30ms",
                                "-",
                            ]);
                        } else {
                            recorder.args([
                                "--playback",
                                "--raw",
                                "--rate=48000",
                                "--channels=2",
                                "--format=s16",
                                "--latency=30ms",
                                "-",
                            ]);
                        }
                        recorder
                    };
                    if self.capture {
                        command.stdin(Stdio::null()).stdout(Stdio::from(fd));
                    } else {
                        command.stdin(Stdio::from(fd)).stdout(Stdio::null());
                    }
                    let player = command
                        .stderr(Stdio::inherit())
                        .spawn()
                        .map_err(|error| format!("cannot launch audio bridge: {error}"))?;
                    self.playback = Some(ManagedChild(player));
                    if self.lazy {
                        self.requests += 1;
                    } else {
                        self.listener = None;
                    }
                    Ok(())
                }
                Err(error)
                    if error.kind() == io::ErrorKind::WouldBlock
                        && (self.lazy || Instant::now() < self.deadline) =>
                {
                    Ok(())
                }
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => {
                    Err("guest audio connection timed out".into())
                }
                Err(error) => Err(format!("audio listener: {error}")),
            }
        }
    }

    impl Drop for AudioBridge {
        fn drop(&mut self) {
            // A gate may still own a host permission dialog. Give its signal handler time to reap it.
            if self.lazy {
                if let Some(player) = &mut self.playback {
                    if !matches!(player.0.try_wait(), Ok(Some(_))) {
                        let _ = Command::new("/usr/bin/kill")
                            .arg("-TERM")
                            .arg(player.0.id().to_string())
                            .stdout(Stdio::null())
                            .stderr(Stdio::null())
                            .status();
                        let _ = wait_until(player, Duration::from_secs(2));
                    }
                }
            }
        }
    }

    fn supervise_audio(
        client: &mut ManagedChild,
        guest: &mut ManagedChild,
        audio: &mut [AudioBridge],
    ) -> Result<u8, String> {
        loop {
            if let Some(code) = requested_stop() {
                return Ok(code);
            }
            if let Some(status) = guest.0.try_wait().map_err(describe)? {
                return Ok(status_code(status));
            }
            if let Some(status) = client.0.try_wait().map_err(describe)? {
                if let Some(guest_status) = wait_until(guest, SHUTDOWN).map_err(describe)? {
                    return Ok(status_code(guest_status));
                }
                return Err(format!("Waypipe client exited before guest: {status}"));
            }
            for bridge in audio.iter_mut() {
                if let Err(error) = bridge.tick() {
                    if let Some(status) =
                        wait_until(guest, Duration::from_secs(2)).map_err(describe)?
                    {
                        return Ok(status_code(status));
                    }
                    return Err(error);
                }
            }
            thread::sleep(POLL);
        }
    }

    // Give the Python picker time to terminate its own dialog on VM shutdown.
    struct PortalChild(ManagedChild);

    impl Drop for PortalChild {
        fn drop(&mut self) {
            if !matches!(self.0 .0.try_wait(), Ok(Some(_))) {
                let _ = Command::new("/usr/bin/kill")
                    .arg("-TERM")
                    .arg(self.0 .0.id().to_string())
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .status();
                let _ = wait_until(&mut self.0, Duration::from_secs(2));
            }
        }
    }

    fn start_file_portal(plan: &Plan, session: &Path) -> Result<Option<PortalChild>, String> {
        if !plan
            .args
            .iter()
            .any(|arg| arg == "--annotation=krun.veykern_file_portal=1")
        {
            return Ok(None);
        }
        let label = plan
            .args
            .iter()
            .find_map(|arg| arg.strip_prefix("--annotation=krun.veykern_process_name="))
            .unwrap_or("isolated application");
        let socket = session.join("portal.sock");
        let mut broker = PortalChild(ManagedChild(
            Command::new("/usr/bin/python3")
                .args(["-I", "-c", include_str!("file_portal.py"), "serve"])
                .arg(&socket)
                .arg(label)
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::inherit())
                .spawn()
                .map_err(|error| format!("cannot launch file portal: {error}"))?,
        ));
        wait_socket(&socket, &mut broker.0)?;
        Ok(Some(broker))
    }

    fn run_vsock(plan: &Plan) -> Result<u8, String> {
        let root = runtime_dir()?;
        let session = SessionDir::create(&root).map_err(describe)?;
        let path = session.0.to_str().ok_or("session path must be UTF-8")?;
        if path.contains(':') || path.contains(',') || path.chars().any(char::is_control) {
            return Err("session path contains an unsupported volume delimiter".into());
        }
        // Mount only the endpoint directory; never expose the actual compositor socket.
        let socket = session.0.join("client.sock");
        // CID file is deliberately outside the mounted endpoint directory.
        let metadata = SessionDir::create(&root).map_err(describe)?;
        let cidfile = metadata.0.join("container.id");
        let mut client = ManagedChild(
            Command::new("waypipe")
                .args(["--no-gpu", "--compress", "lz4", "--socket"])
                .arg(&socket)
                .arg("client")
                .env_remove("WAYLAND_SOCKET")
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::inherit())
                .spawn()
                .map_err(|error| format!("cannot launch Waypipe client: {error}"))?,
        );
        wait_socket(&socket, &mut client)?;
        let _portal = start_file_portal(plan, &session.0)?;
        let mut audio = Vec::new();
        if plan.audio_playback {
            audio.push(AudioBridge::bind(
                &session.0.join("audio.sock"),
                false,
                false,
            )?);
        }
        if plan.microphone {
            // The command begins after the fixed image and shell bridge arguments.
            let lazy = plan
                .args
                .iter()
                .position(|arg| arg == "--")
                .and_then(|index| plan.args.get(index + 5))
                .is_some_and(|arg| arg == "/usr/local/bin/veykern-session");
            if lazy && std::env::var_os("VEYKERN_HOST_MIC_GATE").is_none() {
                return Err("missing host microphone policy for the new guest session".into());
            }
            audio.push(AudioBridge::bind(
                &session.0.join("microphone.sock"),
                true,
                lazy,
            )?);
        }
        let mut guest = ManagedChild(
            Command::new("podman")
                .args(&plan.args[..2])
                .arg("--cidfile")
                .arg(&cidfile)
                .arg(format!("--volume={path}:/run/veykern-bridge:ro"))
                .args(&plan.args[2..])
                .env_remove("VEYKERN_HOST_MIC_GATE")
                .env_remove("VEYKERN_HOST_PORTAL_POLICY")
                .env_remove("VEYKERN_HOST_STOP_FILE")
                .stdin(Stdio::null())
                .stdout(Stdio::inherit())
                .stderr(Stdio::inherit())
                .spawn()
                .map_err(describe)?,
        );
        let result = if audio.is_empty() {
            supervise_vsock(&mut client, &mut guest)
        } else {
            supervise_audio(&mut client, &mut guest, &mut audio)
        };
        if !matches!(&result, Ok(0)) || !matches!(guest.0.try_wait(), Ok(Some(_))) {
            stop_container(&cidfile);
        }
        result
    }

    pub fn run(plan: &Plan) -> Result<u8, String> {
        if plan.wayland_vsock {
            return run_vsock(plan);
        }
        let root = runtime_dir()?;
        let session = SessionDir::create(&root).map_err(describe)?;
        let socket = session.0.join("display.sock");
        let cidfile = session.0.join("container.id");
        let child = Command::new("waypipe")
            .args(["--no-gpu", "--oneshot", "-s"])
            .arg(&socket)
            .arg("client")
            .env_remove("WAYLAND_SOCKET")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::inherit())
            .spawn()
            .map_err(|error| format!("cannot launch Waypipe client: {error}"))?;
        let mut client = ManagedChild(child);
        let stream = connect(&socket, &mut client)?;
        let mut command = Command::new("podman");
        // Insert the runtime-generated CID file after the `run` subcommand.
        command
            .args(&plan.args[..2])
            .arg("--cidfile")
            .arg(&cidfile)
            .args(&plan.args[2..]);
        let mut guest = attach(&mut command, stream).map_err(describe)?;
        drop(command); // close the parent's duplicate socket descriptors
        let result = supervise(&mut client, &mut guest);
        if !matches!(&result, Ok(0)) || !matches!(guest.0.try_wait(), Ok(Some(_))) {
            stop_container(&cidfile);
        }
        result
    }

    #[cfg(test)]
    mod tests {
        use super::*;
        use std::io::Write;

        #[test]
        fn vsock_readiness_and_guest_exit_do_not_consume_connection() {
            use std::os::unix::net::UnixListener;
            let root = SessionDir::create(&std::env::temp_dir()).unwrap();
            let endpoint = root.0.join("client.sock");
            let _listener = UnixListener::bind(&endpoint).unwrap();
            let mut client = ManagedChild(Command::new("/bin/sleep").arg("30").spawn().unwrap());
            wait_socket(&endpoint, &mut client).unwrap();
            let mut guest = ManagedChild(
                Command::new("/bin/sh")
                    .args(["-c", "exit 42"])
                    .spawn()
                    .unwrap(),
            );
            assert_eq!(supervise_vsock(&mut client, &mut guest).unwrap(), 42);
            assert!(client.0.try_wait().unwrap().is_none());
        }

        #[test]
        fn private_session_is_removed() {
            let path;
            {
                let session = SessionDir::create(&std::env::temp_dir()).unwrap();
                path = session.0.clone();
                assert_eq!(path.metadata().unwrap().permissions().mode() & 0o777, 0o700);
            }
            assert!(!path.exists());
        }

        #[test]
        fn binary_stdio_is_bidirectional_and_preserves_exit_code() {
            let (mut peer, stream) = UnixStream::pair().unwrap();
            peer.set_read_timeout(Some(STARTUP)).unwrap();
            let mut cmd = Command::new("/bin/sh");
            cmd.args(["-c", "cat; exit 42"]);
            let mut child = attach(&mut cmd, stream).unwrap();
            drop(cmd);
            let bytes = b"\x00\x01\xff\n";
            peer.write_all(bytes).unwrap();
            peer.shutdown(std::net::Shutdown::Write).unwrap();
            let mut echoed = Vec::new();
            peer.read_to_end(&mut echoed).unwrap();
            assert_eq!(echoed, bytes);
            assert_eq!(
                status_code(wait_until(&mut child, STARTUP).unwrap().unwrap()),
                42
            );
        }
    }
}

#[cfg(unix)]
pub use unix::run;
