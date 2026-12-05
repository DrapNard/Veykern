//! Validated workload requests. Keep policy independent of process execution.

use std::path::{Component, Path, PathBuf};

pub const OWNER_LABEL: &str = "io.veykern.managed";
pub const MODE_LABEL: &str = "io.veykern.mode";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    Native,
    Isolated,
    Trusted,
}

impl Mode {
    pub fn parse(value: &str) -> Result<Self, String> {
        match value {
            "native" => Ok(Self::Native),
            "isolated" => Ok(Self::Isolated),
            "trusted" => Ok(Self::Trusted),
            _ => Err(format!("unknown isolation mode: {value}")),
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::Native => "native",
            Self::Isolated => "isolated",
            Self::Trusted => "trusted",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WorkloadName(String);

impl WorkloadName {
    pub fn parse(value: &str) -> Result<Self, String> {
        let bytes = value.as_bytes();
        let valid = !bytes.is_empty()
            && bytes.len() <= 48
            && bytes[0].is_ascii_alphanumeric()
            && bytes[bytes.len() - 1].is_ascii_alphanumeric()
            && bytes
                .iter()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || *b == b'-');
        if !valid {
            return Err("name must contain 1–48 lowercase ASCII letters, digits or hyphens; start and end with a letter or digit".into());
        }
        Ok(Self(value.to_owned()))
    }

    pub fn container_name(&self) -> String {
        format!("veykern-{}", self.0)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ReadOnlyMount {
    source: PathBuf,
    target: String,
    writable: bool,
}

impl ReadOnlyMount {
    pub fn parse(value: &str, home: &Path) -> Result<Self, String> {
        let (source, target) = value.split_once(':').ok_or("expected HOST:GUEST mount")?;
        if source.is_empty() || source.contains(',') || source.chars().any(char::is_control) {
            return Err("invalid mount source".into());
        }
        if target.contains(':') || target.contains(',') || target.chars().any(char::is_control) {
            return Err("invalid mount target".into());
        }
        // Reject normalization tricks, duplicate slashes and reserved guest paths.
        if !(target.starts_with("/mnt/") || target.starts_with("/opt/veykern/"))
            || target
                .split('/')
                .skip(1)
                .any(|p| p.is_empty() || p == "." || p == "..")
        {
            return Err("mount target must be a canonical path below /mnt or /opt/veykern".into());
        }
        let home = home
            .canonicalize()
            .map_err(|e| format!("cannot resolve HOME: {e}"))?;
        let source = Path::new(source);
        if !source.is_absolute() {
            return Err("mount source must be absolute".into());
        }
        let source = source
            .canonicalize()
            .map_err(|e| format!("cannot resolve mount source: {e}"))?;
        let relative = source
            .strip_prefix(&home)
            .map_err(|_| "mount source must be below HOME")?;
        if relative.as_os_str().is_empty() {
            return Err("exporting the entire home directory is forbidden".into());
        }
        let private = [
            ".ssh",
            ".gnupg",
            ".aws",
            ".config",
            ".local",
            ".kube",
            ".password-store",
        ];
        if relative.components().any(|c| match c {
            Component::Normal(name) => private.iter().any(|p| name == std::ffi::OsStr::new(p)),
            _ => true,
        }) {
            return Err(
                "mount source is inside a restricted credential or configuration directory".into(),
            );
        }
        let source_text = source.to_str().ok_or("mount path must be UTF-8")?;
        if source_text.contains(':')
            || source_text.contains(',')
            || source_text.chars().any(char::is_control)
        {
            return Err("resolved mount source contains an unsupported delimiter".into());
        }
        let metadata = source
            .metadata()
            .map_err(|e| format!("mount source metadata: {e}"))?;
        if !(metadata.is_file() || metadata.is_dir()) {
            return Err("only regular files and directories can be exported".into());
        }
        Ok(Self {
            source,
            target: target.to_owned(),
            writable: false,
        })
    }

    /// A live read-only application export, separate from user document mounts.
    /// The caller chooses the source; the guest destination is derived, never
    /// supplied by the workload. This does not grant the whole host filesystem.
    pub fn parse_application(value: &str, home: &Path, bundle: bool) -> Result<Self, String> {
        #[cfg(unix)]
        use std::os::unix::fs::PermissionsExt;
        fn canonical_text(value: &str) -> bool {
            value.starts_with('/')
                && !value.contains(':')
                && !value.contains(',')
                && !value.chars().any(char::is_control)
                && !value
                    .split('/')
                    .skip(1)
                    .any(|p| p.is_empty() || p == "." || p == "..")
        }
        fn scoped(path: &Path, home: &Path, bundle: bool) -> bool {
            if let Ok(rel) = path.strip_prefix(home) {
                let blocked = [
                    ".ssh",
                    ".gnupg",
                    ".aws",
                    ".config",
                    ".kube",
                    ".password-store",
                ];
                if rel.as_os_str().is_empty()
                    || rel.components().any(|c| match c {
                        Component::Normal(name) => {
                            blocked.iter().any(|p| name == std::ffi::OsStr::new(p))
                        }
                        _ => true,
                    })
                {
                    return false;
                }
                return !bundle
                    || ![
                        ".local",
                        ".local/share",
                        ".steam",
                        ".steam/steam",
                        ".local/share/Steam",
                    ]
                    .iter()
                    .any(|p| rel == Path::new(p));
            }
            // External installations require a selected subtree, not a disk or mount root.
            for (base, depth) in [("/opt", 1), ("/mnt", 2), ("/media", 2), ("/run/media", 3)] {
                if let Ok(rel) = path.strip_prefix(base) {
                    return rel.components().count() >= depth + if bundle { 0 } else { 1 };
                }
            }
            // Individual installed files only. Never export a system directory.
            !bundle
                && [
                    "/usr/bin",
                    "/usr/lib",
                    "/usr/lib32",
                    "/usr/lib64",
                    "/usr/share",
                    "/usr/local/bin",
                    "/usr/local/lib",
                    "/usr/local/share",
                    "/lib",
                    "/lib64",
                    "/bin",
                ]
                .iter()
                .any(|base| path.starts_with(base) && path != Path::new(base))
        }
        if !canonical_text(value) {
            return Err("invalid application mount path".into());
        }
        let requested = Path::new(value);
        let home = home
            .canonicalize()
            .map_err(|e| format!("resolve HOME: {e}"))?;
        let source = requested
            .canonicalize()
            .map_err(|e| format!("resolve application mount: {e}"))?;
        let text = source.to_str().ok_or("application path must be UTF-8")?;
        if !canonical_text(text)
            || !scoped(requested, &home, bundle)
            || !scoped(&source, &home, bundle)
        {
            return Err("application mount outside permitted installation paths".into());
        }
        if bundle && source != requested {
            return Err("bundle path must be canonical".into());
        }
        let metadata = source
            .metadata()
            .map_err(|e| format!("application mount metadata: {e}"))?;
        if (bundle && !metadata.is_dir()) || (!bundle && !metadata.is_file()) {
            return Err(
                "application export must be a regular file or explicit bundle directory".into(),
            );
        }
        #[cfg(unix)]
        if metadata.permissions().mode() & 0o6000 != 0 {
            return Err("privileged application mount forbidden".into());
        }
        let target = format!("/opt/veykern/launch/root{value}");
        Ok(Self {
            source,
            target,
            writable: false,
        })
    }

    /// Explicit writable data directory. No whole-home or hidden path exports.
    pub fn parse_rw(value: &str, home: &Path) -> Result<Self, String> {
        let mut mount = Self::parse(value, home)?;
        let home = home
            .canonicalize()
            .map_err(|e| format!("cannot resolve HOME: {e}"))?;
        let relative = mount
            .source
            .strip_prefix(home)
            .map_err(|_| "mount must be below HOME")?;
        if !mount.source.is_dir()
            || relative
                .components()
                .any(|c| c.as_os_str().to_string_lossy().starts_with('.'))
        {
            return Err(
                "writable export must be a selected non-hidden directory below HOME".into(),
            );
        }
        mount.writable = true;
        Ok(mount)
    }

    /// A single explicitly selected executable, not the host root or libraries.
    #[cfg(unix)]
    pub fn host_executable(path: &Path, home: &Path) -> Result<Self, String> {
        use std::io::Read;
        use std::os::unix::fs::PermissionsExt;
        if !path.is_absolute() {
            return Err("--host-exec requires an absolute host executable path".into());
        }
        let source = path
            .canonicalize()
            .map_err(|e| format!("resolve host executable: {e}"))?;
        let name = path
            .file_name()
            .and_then(|n| n.to_str())
            .ok_or("invalid executable name")?;
        if name.is_empty()
            || !name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"-_.+".contains(&b))
        {
            return Err("unsupported executable filename".into());
        }
        let target = format!("/opt/veykern/host-app/{name}");
        let text = source
            .to_str()
            .ok_or("host executable path must be UTF-8")?;
        if text.contains(':') || text.contains(',') || text.chars().any(char::is_control) {
            return Err("unsupported executable path".into());
        }
        let metadata = source
            .metadata()
            .map_err(|e| format!("executable metadata: {e}"))?;
        if !metadata.is_file()
            || metadata.permissions().mode() & 0o111 == 0
            || metadata.permissions().mode() & 0o6000 != 0
        {
            return Err(
                "host executable must be a regular executable without setuid/setgid bits".into(),
            );
        }
        // Do not execute shell wrappers in this first preview. ELF interpreter and
        // shared libraries must be present in the compatible guest filesystem.
        let mut magic = [0; 4];
        std::fs::File::open(&source)
            .and_then(|mut f| f.read_exact(&mut magic))
            .map_err(|e| format!("read executable: {e}"))?;
        if &magic != b"\x7fELF" {
            return Err("host execution preview supports ELF executables only".into());
        }
        if source.starts_with("/usr/bin")
            || source.starts_with("/usr/local/bin")
            || source.starts_with("/opt")
        {
            Ok(Self {
                source,
                target,
                writable: false,
            })
        } else {
            Self::parse(&format!("{text}:{target}"), home)
        }
    }

    #[cfg(not(unix))]
    pub fn host_executable(_: &Path, _: &Path) -> Result<Self, String> {
        Err("host executable exports require Unix".into())
    }

    /// Optional portable application tree; keep its relative resource layout.
    pub fn host_bundle(self, directory: &Path, home: &Path) -> Result<(Self, String), String> {
        if !directory.is_absolute() {
            return Err("host bundle must be an absolute directory".into());
        }
        let source = directory
            .canonicalize()
            .map_err(|e| format!("resolve host bundle: {e}"))?;
        if !source.is_dir() {
            return Err("host bundle must be a directory".into());
        }
        let relative = self
            .source
            .strip_prefix(&source)
            .map_err(|_| "host executable must be inside the selected bundle")?;
        let relative = relative
            .to_str()
            .ok_or("host executable relative path must be UTF-8")?;
        if relative.is_empty()
            || relative.contains(':')
            || relative.contains(',')
            || relative.chars().any(char::is_control)
        {
            return Err("invalid bundle executable path".into());
        }
        let target = "/opt/veykern/host-app".to_owned();
        let guest = format!("{target}/{relative}");
        let text = source.to_str().ok_or("host bundle path must be UTF-8")?;
        if text.contains(':') || text.contains(',') || text.chars().any(char::is_control) {
            return Err("invalid bundle path".into());
        }
        let mount = if source.starts_with("/opt") && source != Path::new("/opt") {
            Self {
                source,
                target,
                writable: false,
            }
        } else {
            Self::parse(&format!("{text}:{target}"), home)?
        };
        Ok((mount, guest))
    }

    pub fn volume_argument(&self) -> String {
        format!(
            "{}:{}:{}",
            self.source.display(),
            self.target,
            if self.writable { "rw" } else { "ro" }
        )
    }

    pub(crate) fn is_regular_file(&self) -> bool {
        !self.writable && self.source.is_file()
    }

    pub fn target(&self) -> &str {
        &self.target
    }
}

#[derive(Debug, Clone)]
pub struct WorkloadSpec {
    pub name: WorkloadName,
    pub image: String,
    pub mode: Mode,
    pub cpus: u8,
    pub cpu_quota: bool,
    pub ram_mib: u32,
    pub network: bool,
    pub services: crate::services::Services,
    pub mounts: Vec<ReadOnlyMount>,
    pub gpu_flags: Option<u32>,
    pub process_name: String,
    pub opengl: bool,
    pub xwayland: bool,
    pub file_portal: bool,
    pub host_exec: bool,
    pub runtime: Option<PathBuf>,
    pub wayland: bool,
    pub wayland_vsock: bool,
    pub detach: bool,
    pub ephemeral: bool,
    pub tty: bool,
    pub command: Vec<String>,
}

impl WorkloadSpec {
    pub fn validate(&self) -> Result<(), String> {
        if self.mode == Mode::Trusted {
            return Err(
                "trusted mode is unavailable: no independently attested backend is implemented"
                    .into(),
            );
        }
        if self.image.is_empty()
            || self.image.starts_with('-')
            || self
                .image
                .chars()
                .any(|c| c.is_whitespace() || c.is_control())
        {
            return Err("image must be an explicit, non-option OCI reference".into());
        }
        if !(1..=16).contains(&self.cpus) {
            return Err("cpus must be between 1 and 16".into());
        }
        if !(128..=1_048_576).contains(&self.ram_mib) {
            return Err("ram-mib must be between 128 and 1048576".into());
        }
        if self.gpu_flags.is_some() && self.mode != Mode::Isolated {
            return Err("gpu-flags is only available in isolated mode".into());
        }
        if self.gpu_flags == Some(0) {
            return Err("gpu-flags must be nonzero".into());
        }
        if let Some(path) = &self.runtime {
            if self.mode != Mode::Isolated || !path.is_absolute() || path.to_str().is_none() {
                return Err(
                    "runtime override requires an absolute UTF-8 path in isolated mode".into(),
                );
            }
        }
        if self.file_portal && !self.wayland_vsock {
            return Err("--file-portal requires --display wayland-vsock".into());
        }
        if self.wayland_vsock && (!self.wayland || self.runtime.is_none() || !self.ephemeral) {
            return Err("Wayland VSOCK requires --display wayland-vsock, an explicit patched --runtime and --ephemeral".into());
        }
        if self.wayland {
            if self.mode != Mode::Isolated || self.detach || self.tty || self.command.is_empty() {
                return Err("Wayland requires isolated mode, an explicit command, foreground execution and no tty".into());
            }
        }
        if self.services.playback && !self.wayland_vsock {
            return Err("--audio requires --display wayland-vsock".into());
        }
        if self.services.playback
            && (self.services.audio.is_some() || self.services.audio_cookie.is_some())
        {
            return Err("--audio cannot be combined with --audio-server or --audio-cookie".into());
        }
        if self.services.microphone && !self.wayland_vsock {
            return Err("--microphone requires --display wayland-vsock".into());
        }
        if self.services.microphone && self.services.audio.is_some() {
            return Err("--microphone cannot be combined with --audio-server".into());
        }
        if self.xwayland && !self.wayland_vsock {
            return Err("--xwayland requires --display wayland-vsock".into());
        }
        if self.opengl && (!self.wayland_vsock || self.gpu_flags.is_none()) {
            return Err("--opengl requires Wayland VSOCK and explicit --gpu-flags".into());
        }
        if !self.process_name.is_empty()
            && (self.process_name.len() > 15
                || !self
                    .process_name
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_' || b == b'.'))
        {
            return Err(
                "process name must be 1–15 ASCII letters, digits, dots, underscores or hyphens"
                    .into(),
            );
        }
        self.services.validate(self.network, &self.mounts)?;
        if self.detach && self.tty {
            return Err("detach and tty cannot be combined".into());
        }
        for (index, mount) in self.mounts.iter().enumerate() {
            let target = Path::new(mount.target());
            if self.mounts[..index].iter().any(|other| {
                let other = Path::new(other.target());
                target.starts_with(other) || other.starts_with(target)
            }) {
                return Err("guest mount targets must not overlap".into());
            }
        }
        if self.command.iter().any(|argument| argument.contains('\0')) {
            return Err("command contains a NUL byte".into());
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_reject_options_and_paths() {
        for name in ["", "-x", "x-", "../x", "X", "a b", "a/b"] {
            assert!(WorkloadName::parse(name).is_err(), "accepted {name}");
        }
        assert_eq!(
            WorkloadName::parse("game-1").unwrap().container_name(),
            "veykern-game-1"
        );
    }

    #[test]
    fn mount_policy_rejects_sensitive_or_traversing_targets() {
        let home = std::env::temp_dir();
        for target in ["/", "/etc", "/mnt/../etc", "/mnt//data", "/mnt/data:rw"] {
            assert!(ReadOnlyMount::parse(&format!("{}:{target}", home.display()), &home).is_err());
        }
        assert!(ReadOnlyMount::parse(&format!("{}:/mnt/data", home.display()), &home).is_err());
    }
}
