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
        })
    }

    pub fn volume_argument(&self) -> String {
        format!("{}:{}:ro", self.source.display(), self.target)
    }

    pub(crate) fn is_regular_file(&self) -> bool {
        self.source.is_file()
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
    pub ram_mib: u32,
    pub network: bool,
    pub services: crate::services::Services,
    pub mounts: Vec<ReadOnlyMount>,
    pub gpu_flags: Option<u32>,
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
