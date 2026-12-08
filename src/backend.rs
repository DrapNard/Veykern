//! Translation of Veykern policy into the documented local Podman CLI.
//!
//! References: docs/UPSTREAM.md; `man krun` for the krun.* annotations.

use crate::model::{Mode, WorkloadName, WorkloadSpec, MODE_LABEL, OWNER_LABEL};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Plan {
    pub args: Vec<String>,
    pub wayland: bool,
    pub wayland_vsock: bool,
    pub audio_playback: bool,
    pub microphone: bool,
}

impl Plan {
    pub fn local(arguments: impl IntoIterator<Item = String>) -> Self {
        let mut args = vec!["--remote=false".to_owned()];
        args.extend(arguments);
        Self {
            args,
            wayland: false,
            wayland_vsock: false,
            audio_playback: false,
            microphone: false,
        }
    }

    /// JSON string array for inspection. This is data, never shell syntax.
    pub fn json(&self) -> String {
        let encoded = self
            .args
            .iter()
            .map(|arg| json_string(arg))
            .collect::<Vec<_>>();
        let display = if self.wayland_vsock {
            r#", "display":"wayland", "transport":"vsock-shm", "runtime_mount":"private session directory""#
        } else if self.wayland {
            r#", "display":"wayland", "transport":"stdio-shm""#
        } else {
            ""
        };
        format!(
            "{{\"program\":\"podman\",\"args\":[{}]{display}}}",
            encoded.join(",")
        )
    }
}

fn json_string(value: &str) -> String {
    let mut result = String::from("\"");
    for ch in value.chars() {
        match ch {
            '"' => result.push_str("\\\""),
            '\\' => result.push_str("\\\\"),
            '\n' => result.push_str("\\n"),
            '\r' => result.push_str("\\r"),
            '\t' => result.push_str("\\t"),
            c if c <= '\u{1f}' => result.push_str(&format!("\\u{:04x}", c as u32)),
            c => result.push(c),
        }
    }
    result.push('"');
    result
}

pub fn launch(spec: &WorkloadSpec) -> Result<Plan, String> {
    spec.validate()?;
    let runtime = match spec.mode {
        Mode::Native => "crun",
        Mode::Isolated => "krun",
        Mode::Trusted => return Err("trusted backend unavailable".into()),
    };
    let runtime = spec
        .runtime
        .as_deref()
        .and_then(std::path::Path::to_str)
        .unwrap_or(runtime);
    let mut args = vec![
        "run".into(),
        format!("--runtime={runtime}"),
        format!("--name={}", spec.name.container_name()),
        format!("--label={OWNER_LABEL}=true"),
        format!("--label={MODE_LABEL}={}", spec.mode.name()),
        "--pull=never".into(),
        "--read-only".into(),
        "--cap-drop=ALL".into(),
        "--security-opt=no-new-privileges".into(),
        "--image-volume=ignore".into(),
    ];
    if spec.cpu_quota {
        args.push(format!("--cpus={}", spec.cpus));
    }
    args.push(
        if spec.network {
            "--network=private"
        } else {
            "--network=none"
        }
        .into(),
    );
    spec.services.append_args(&spec.name, &mut args);
    if spec.mode == Mode::Native {
        args.push(format!("--memory={}m", spec.ram_mib));
    }
    if spec.mode == Mode::Isolated {
        if !spec.process_name.is_empty() {
            args.push(format!(
                "--annotation=krun.veykern_process_name={}",
                spec.process_name
            ));
        }
        args.push(format!("--annotation=krun.cpus={}", spec.cpus));
        args.push(format!("--annotation=krun.ram_mib={}", spec.ram_mib));
        if let Some(flags) = spec.gpu_flags {
            args.push(format!("--annotation=krun.gpu_flags={flags}"));
        }
    }
    for mount in &spec.mounts {
        args.push(format!("--volume={}", mount.volume_argument()));
    }
    if spec.detach {
        args.push("--detach".into());
    }
    if spec.ephemeral {
        args.push("--rm".into());
    }
    if spec.tty {
        args.extend(["--interactive".into(), "--tty".into()]);
    }
    if spec.services.playback {
        args.push("--annotation=krun.veykern_audio=1".into());
    }
    if spec.wayland_vsock {
        args.push(format!(
            "--env=VEYKERN_MICROPHONE={}",
            u8::from(spec.services.microphone)
        ));
        args.push(format!(
            "--env=VEYKERN_PLAYBACK={}",
            u8::from(spec.services.playback)
        ));
        args.push(format!(
            "--env=VEYKERN_XWAYLAND={}",
            u8::from(spec.xwayland)
        ));
    }
    if spec.file_portal {
        args.push("--annotation=krun.veykern_file_portal=1".into());
    }
    if spec.services.microphone {
        args.push("--annotation=krun.veykern_microphone=1".into());
    }
    if spec.opengl {
        for env in [
            "MESA_LOADER_DRIVER_OVERRIDE=zink",
            "GALLIUM_DRIVER=zink",
            "MESA_VK_WSI_DEBUG=sw",
        ] {
            args.push(format!("--env={env}"));
        }
    }
    if spec.wayland_vsock {
        args.extend([
            "--annotation=krun.veykern_wayland=1".into(),
            "--entrypoint=/bin/sh".into(),
        ]);
    } else if spec.wayland {
        args.extend([
            "--interactive".into(),
            "--log-driver=none".into(),
            "--entrypoint=/bin/sh".into(),
        ]);
    }
    if spec.host_exec && !spec.wayland {
        args.push("--entrypoint=/bin/sh".into());
    }
    args.push("--".into());
    args.push(spec.image.clone());
    if spec.wayland {
        let bridge = if spec.wayland_vsock
            && spec
                .command
                .first()
                .is_some_and(|arg| arg == "/usr/local/bin/veykern-session")
        {
            r#"exec "$@""#
        } else if spec.services.playback || spec.services.microphone {
            crate::desktop::GUEST_AUDIO
        } else if spec.wayland_vsock {
            crate::desktop::GUEST_VSOCK
        } else {
            crate::desktop::GUEST_BRIDGE
        };
        args.extend(["-ec".into(), bridge.into(), "veykern-wayland".into()]);
    }
    if spec.host_exec && !spec.wayland {
        args.extend([
            "-ec".into(),
            r#"exec "$@""#.into(),
            "veykern-host-exec".into(),
        ]);
    }
    args.extend(spec.command.clone());
    let mut plan = Plan::local(args);
    plan.wayland = spec.wayland;
    plan.wayland_vsock = spec.wayland_vsock;
    plan.audio_playback = spec.services.playback;
    plan.microphone = spec.services.microphone;
    Ok(plan)
}

#[derive(Debug, Clone, Copy)]
pub enum Operation {
    Inspect,
    Logs,
    Stop,
    Remove,
}

pub fn list() -> Plan {
    Plan::local([
        "ps".into(),
        "--all".into(),
        format!("--filter=label={OWNER_LABEL}=true"),
    ])
}

pub fn owner_check(name: &WorkloadName) -> Plan {
    Plan::local([
        "container".into(),
        "inspect".into(),
        "--format".into(),
        format!("{{{{ index .Config.Labels \"{OWNER_LABEL}\" }}}}"),
        name.container_name(),
    ])
}

pub fn lifecycle(operation: Operation, name: &WorkloadName) -> Plan {
    let verb = match operation {
        Operation::Inspect => "inspect",
        Operation::Logs => "logs",
        Operation::Stop => "stop",
        Operation::Remove => "rm",
    };
    let mut args = if matches!(operation, Operation::Inspect) {
        vec!["container".into(), verb.into()]
    } else {
        vec![verb.into()]
    };
    args.push(name.container_name());
    Plan::local(args)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn spec(mode: Mode) -> WorkloadSpec {
        WorkloadSpec {
            name: WorkloadName::parse("test").unwrap(),
            image: "alpine:3.22".into(),
            mode,
            cpus: 2,
            cpu_quota: true,
            ram_mib: 2048,
            network: false,
            services: crate::services::Services::default(),
            mounts: vec![],
            gpu_flags: None,
            process_name: "test".into(),
            opengl: false,
            xwayland: false,
            file_portal: false,
            host_exec: false,
            runtime: None,
            wayland: false,
            wayland_vsock: false,
            detach: false,
            ephemeral: false,
            tty: false,
            command: vec!["echo".into(), "a; b".into()],
        }
    }

    #[test]
    fn isolated_plan_never_falls_back() {
        let plan = launch(&spec(Mode::Isolated)).unwrap();
        for arg in [
            "--runtime=krun",
            "--network=none",
            "--pull=never",
            "--read-only",
            "--annotation=krun.cpus=2",
            "--annotation=krun.ram_mib=2048",
        ] {
            assert!(plan.args.iter().any(|a| a == arg), "missing {arg}");
        }
        assert_eq!(plan.args.last().unwrap(), "a; b");
    }

    #[test]
    fn native_and_trusted_have_distinct_behavior() {
        let native = launch(&spec(Mode::Native)).unwrap();
        assert!(native.args.iter().any(|a| a == "--runtime=crun"));
        assert!(!native.args.iter().any(|a| a.contains("krun.")));
        assert!(launch(&spec(Mode::Trusted)).is_err());
    }

    #[test]
    fn invalid_resource_requests_fail() {
        let mut request = spec(Mode::Isolated);
        request.cpus = 0;
        assert!(launch(&request).is_err());
        request.cpus = 2;
        request.ram_mib = 127;
        assert!(launch(&request).is_err());
        request.ram_mib = 1024;
        request.mode = Mode::Native;
        request.gpu_flags = Some(64);
        assert!(launch(&request).is_err());
    }

    #[test]
    fn json_does_not_inject_arguments() {
        let plan = Plan::local(["a\"b\n\\c\t".into()]);
        assert_eq!(
            plan.json(),
            r#"{"program":"podman","args":["--remote=false","a\"b\n\\c\t"]}"#
        );
    }
}
