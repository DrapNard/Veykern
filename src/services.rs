//! Explicit application data and audio endpoints. No implicit host service exposure.

use crate::backend::Plan;
use crate::model::{ReadOnlyMount, WorkloadName};

pub const DATA_PATH: &str = "/var/lib/veykern";
const DATA_LABEL: &str = "io.veykern.data";
const WORKLOAD_LABEL: &str = "io.veykern.workload";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PulseEndpoint(String);

impl PulseEndpoint {
    pub fn parse(value: &str) -> Result<Self, String> {
        let address = value
            .strip_prefix("tcp:")
            .ok_or("audio server must be tcp:HOST:PORT")?;
        let (host, port) = address
            .rsplit_once(':')
            .ok_or("audio server must include a port")?;
        let port = port
            .parse::<u16>()
            .map_err(|_| "invalid audio server port")?;
        // A single DNS hostname or IPv4 address, not a Pulse server list,
        // Unix socket, shell expression, or wildcard. IPv6 is deferred.
        if port == 0
            || host.len() > 253
            || host.split('.').any(|label| {
                label.is_empty()
                    || label.len() > 63
                    || label.starts_with('-')
                    || label.ends_with('-')
                    || !label
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || c == b'-')
            })
        {
            return Err(
                "audio server requires a single DNS hostname or IPv4 address and nonzero port"
                    .into(),
            );
        }
        Ok(Self(format!("tcp:{host}:{port}")))
    }
}

#[derive(Debug, Clone, Default)]
pub struct Services {
    pub persist: bool,
    pub playback: bool,
    pub microphone: bool,
    pub audio: Option<PulseEndpoint>,
    pub audio_cookie: Option<String>,
}

impl Services {
    pub fn validate(&self, network: bool, mounts: &[ReadOnlyMount]) -> Result<(), String> {
        if self.audio.is_some() && !network {
            return Err("audio TCP endpoint requires explicit --network".into());
        }
        if let Some(cookie) = &self.audio_cookie {
            if self.audio.is_none() {
                return Err("--audio-cookie requires --audio-server".into());
            }
            if !mounts
                .iter()
                .any(|mount| mount.target() == cookie && mount.is_regular_file())
            {
                return Err("audio cookie must be the exact target of an explicit read-only regular-file export".into());
            }
        }
        Ok(())
    }

    pub fn append_args(&self, name: &WorkloadName, args: &mut Vec<String>) {
        if self.persist {
            args.push(format!(
                "--volume={}:{DATA_PATH}:rw,nocopy,nocreate",
                data_name(name)
            ));
            for (key, value) in [
                ("HOME", DATA_PATH.to_owned()),
                ("XDG_CONFIG_HOME", format!("{DATA_PATH}/.config")),
                ("XDG_DATA_HOME", format!("{DATA_PATH}/.local/share")),
                ("XDG_STATE_HOME", format!("{DATA_PATH}/.local/state")),
                ("XDG_CACHE_HOME", format!("{DATA_PATH}/.cache")),
            ] {
                args.push(format!("--env={key}={value}"));
            }
        }
        if let Some(endpoint) = &self.audio {
            args.push(format!("--env=PULSE_SERVER={}", endpoint.0));
        }
        if let Some(cookie) = &self.audio_cookie {
            args.push(format!("--env=PULSE_COOKIE={cookie}"));
        }
    }
}

fn data_name(name: &WorkloadName) -> String {
    format!("{}-data", name.container_name())
}

pub fn data_create(name: &WorkloadName) -> Plan {
    Plan::local([
        "volume".into(),
        "create".into(),
        "--ignore".into(),
        "--driver=local".into(),
        format!("--label={DATA_LABEL}=true"),
        format!("--label={WORKLOAD_LABEL}={}", name.container_name()),
        data_name(name),
    ])
}

pub fn data_owner_check(name: &WorkloadName) -> Plan {
    Plan::local([
        "volume".into(), "inspect".into(), "--format".into(),
        format!("{{{{.Driver}}}}|{{{{index .Labels \"{DATA_LABEL}\"}}}}|{{{{index .Labels \"{WORKLOAD_LABEL}\"}}}}|{{{{len .Options}}}}"),
        data_name(name),
    ])
}

pub fn expected_data_owner(name: &WorkloadName) -> String {
    format!("local|true|{}|0", name.container_name())
}

pub fn data_list() -> Plan {
    Plan::local([
        "volume".into(),
        "ls".into(),
        format!("--filter=label={DATA_LABEL}=true"),
    ])
}

pub fn data_inspect(name: &WorkloadName) -> Plan {
    Plan::local(["volume".into(), "inspect".into(), data_name(name)])
}

pub fn data_remove(name: &WorkloadName) -> Plan {
    // No --force: Podman refuses removal while the volume is in use.
    Plan::local(["volume".into(), "rm".into(), data_name(name)])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn endpoint_accepts_one_tcp_server_only() {
        for valid in ["tcp:host.containers.internal:4713", "tcp:192.0.2.1:1234"] {
            assert!(PulseEndpoint::parse(valid).is_ok(), "rejected {valid}");
        }
        for invalid in [
            "unix:/run/user/1000/pulse/native",
            "tcp:foo",
            "tcp:foo:0",
            "tcp:foo:65536",
            "tcp:*:4713",
            "tcp:foo:4713 tcp:bar:4713",
            "tcp:foo;id:4713",
            "tcp:[::1]:4713",
        ] {
            assert!(PulseEndpoint::parse(invalid).is_err(), "accepted {invalid}");
        }
    }

    #[test]
    fn volume_scope_and_lifecycle_are_explicit() {
        let name = WorkloadName::parse("test").unwrap();
        let mut args = Vec::new();
        Services {
            persist: true,
            ..Default::default()
        }
        .append_args(&name, &mut args);
        assert!(
            args.contains(&"--volume=veykern-test-data:/var/lib/veykern:rw,nocopy,nocreate".into())
        );
        assert!(args.contains(&"--env=HOME=/var/lib/veykern".into()));
        assert!(!data_remove(&name).args.iter().any(|arg| arg == "--force"));
        assert_eq!(expected_data_owner(&name), "local|true|veykern-test|0");
    }
}
