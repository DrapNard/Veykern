//! Small explicit CLI; no third-party parser or shell is required.

use std::path::PathBuf;

use crate::backend::{self, Operation};
use crate::host;
use crate::model::{Mode, ReadOnlyMount, WorkloadName, WorkloadSpec};

const HELP: &str = "Veykern — Isolated Application Runtime

Usage:
  veykern PROGRAM [ARG...]
  veykern -- PROGRAM [ARG...]
  veykern app-plan PROGRAM [ARG...]
  veykern permissions list|reset ID
  veykern desktop-install PROGRAM
  veykern doctor
  veykern plan --name NAME --image IMAGE [OPTIONS] [-- COMMAND ARG...]
  veykern run  --name NAME --image IMAGE [OPTIONS] [-- COMMAND ARG...]
  veykern list
  veykern data list
  veykern data inspect NAME
  veykern data remove NAME --yes
  veykern inspect|logs|stop|remove NAME
  veykern version

Options:
  --mode isolated|native|trusted   Default: isolated; trusted is unavailable
  --cpus N|auto                   Default: auto in isolated mode; max 16
  --ram-mib N|auto                Default: auto in isolated mode; host capacity less reserve
  --process-name NAME             Override inferred host VM name (max 15 ASCII bytes)
  --host-exec PATH                Export and execute one host ELF; -- supplies its arguments
  --host-bundle DIR               Optional read-only portable app directory below HOME or /opt
  --mount-rw HOST:GUEST            Explicit writable data directory below HOME
  --opengl                        Experimental Zink over Venus (requires GPU flags)
  --xwayland                      Experimental guest Xwayland via Waypipe --xwls
  --file-portal                   On-demand, user-selected host file import
  --microphone                    Explicit default host input stream via VSOCK
  --network                       Opt in to a private runtime network
  --persist                       Dedicated persistent application home
  --audio                         Opt-in VSOCK PCM playback (Wayland VSOCK only)
  --audio-server tcp:HOST:PORT     Explicit PulseAudio-compatible endpoint (requires network)
  --audio-cookie GUEST_PATH        Optional cookie from an explicit read-only file export
  --mount-ro HOST:GUEST            Export a selected file/directory read-only
  --mount-app-ro PATH              Export a selected application file at its relocated path
  --mount-bundle-ro DIR            Export an explicit application installation directory read-only
  --gpu-flags N                   Experimental krun GPU flags (decimal)
  --runtime PATH                  Explicit absolute isolated runtime override
  --display none|wayland|wayland-vsock  Default: none; explicit VSOCK preview
  --detach                        Start in background
  --ephemeral                     Remove after exit
  --tty                           Attach an interactive terminal

Pull the image yourself before running. No implicit downloads or mode fallback.
";

fn parse_spec(args: &[String]) -> Result<WorkloadSpec, String> {
    let mut name = None;
    let mut image = None;
    let mut mode = Mode::Isolated;
    let mut cpus: Option<u8> = None;
    let mut ram_mib: Option<u32> = None;
    let mut process_name = None;
    let mut host_exec = None;
    let mut host_bundle = None;
    let mut opengl = false;
    let mut xwayland = false;
    let mut file_portal = false;
    let mut network = false;
    let mut services = crate::services::Services::default();
    let mut mounts = Vec::new();
    let mut gpu_flags = None;
    let mut runtime_path = None;
    let mut wayland = false;
    let mut wayland_vsock = false;
    let mut detach = false;
    let mut ephemeral = false;
    let mut tty = false;
    let mut command = Vec::new();
    let mut seen = std::collections::BTreeSet::new();
    let mut it = args.iter();
    while let Some(argument) = it.next() {
        if argument == "--" {
            command.extend(it.cloned());
            break;
        }
        if !matches!(
            argument.as_str(),
            "--mount-ro" | "--mount-rw" | "--mount-app-ro" | "--mount-bundle-ro"
        ) && !seen.insert(argument.as_str())
        {
            return Err(format!("duplicate option: {argument}"));
        }
        let mut value = || {
            it.next()
                .map(String::as_str)
                .ok_or_else(|| format!("missing value for {argument}"))
        };
        match argument.as_str() {
            "--name" => name = Some(WorkloadName::parse(value()?)?),
            "--image" => image = Some(value()?.to_owned()),
            "--mode" => mode = Mode::parse(value()?)?,
            "--cpus" => {
                let v = value()?;
                cpus = if v == "auto" {
                    None
                } else {
                    Some(v.parse().map_err(|_| "invalid CPU count")?)
                };
            }
            "--ram-mib" => {
                let v = value()?;
                ram_mib = if v == "auto" {
                    None
                } else {
                    Some(v.parse().map_err(|_| "invalid RAM size")?)
                };
            }
            "--process-name" => {
                let v = value()?;
                if v.is_empty() {
                    return Err("empty process name".into());
                }
                process_name = Some(v.to_owned());
            }
            "--host-exec" => host_exec = Some(PathBuf::from(value()?)),
            "--host-bundle" => host_bundle = Some(PathBuf::from(value()?)),
            "--opengl" => opengl = true,
            "--xwayland" => xwayland = true,
            "--file-portal" => file_portal = true,
            "--microphone" => services.microphone = true,
            "--network" => network = true,
            "--persist" => services.persist = true,
            "--audio" => services.playback = true,
            "--audio-server" => {
                services.audio = Some(crate::services::PulseEndpoint::parse(value()?)?)
            }
            "--audio-cookie" => services.audio_cookie = Some(value()?.to_owned()),
            "--detach" => detach = true,
            "--ephemeral" => ephemeral = true,
            "--tty" => tty = true,
            "--runtime" => runtime_path = Some(PathBuf::from(value()?)),
            "--display" => match value()? {
                "none" => {}
                "wayland" => wayland = true,
                "wayland-vsock" => {
                    wayland = true;
                    wayland_vsock = true;
                }
                _ => return Err("display must be none, wayland or wayland-vsock".into()),
            },
            "--gpu-flags" => {
                gpu_flags = Some(
                    value()?
                        .parse()
                        .map_err(|_| "GPU flags must be a decimal u32")?,
                )
            }
            "--mount-app-ro" | "--mount-bundle-ro" => {
                let home = std::env::var_os("HOME")
                    .map(PathBuf::from)
                    .ok_or("HOME is not set")?;
                mounts.push(ReadOnlyMount::parse_application(
                    value()?,
                    &home,
                    argument == "--mount-bundle-ro",
                )?);
            }
            "--mount-ro" | "--mount-rw" => {
                let home = std::env::var_os("HOME")
                    .map(PathBuf::from)
                    .ok_or("HOME is not set")?;
                let raw = value()?;
                mounts.push(if argument == "--mount-rw" {
                    ReadOnlyMount::parse_rw(raw, &home)?
                } else {
                    ReadOnlyMount::parse(raw, &home)?
                });
            }
            _ => {
                return Err(format!(
                    "unknown option: {argument}; use -- before the guest command"
                ))
            }
        }
    }
    let host_exec_requested = host_exec.is_some();
    if host_bundle.is_some() && !host_exec_requested {
        return Err("--host-bundle requires --host-exec".into());
    }
    if let Some(path) = host_exec {
        if mode != Mode::Isolated {
            return Err("--host-exec requires isolated mode".into());
        }
        let home = std::env::var_os("HOME")
            .map(PathBuf::from)
            .ok_or("HOME is not set")?;
        let mount = ReadOnlyMount::host_executable(&path, &home)?;
        let (mount, guest) = if let Some(bundle) = host_bundle {
            mount.host_bundle(&bundle, &home)?
        } else {
            let guest = mount.target().to_owned();
            (mount, guest)
        };
        command.insert(0, guest);
        mounts.push(mount);
    }
    let cpu_quota = cpus.is_some() || mode == Mode::Native;
    let cpus = cpus.unwrap_or_else(|| {
        if mode == Mode::Native {
            2
        } else {
            crate::resources::cpu_ceiling()
        }
    });
    let ram_mib = match ram_mib {
        Some(n) => n,
        None if mode == Mode::Native => 2048,
        None => crate::resources::ram_ceiling()?,
    };
    let process_name = process_name.unwrap_or_else(|| crate::identity::infer(&command, "veykern"));
    let spec = WorkloadSpec {
        name: name.ok_or("--name is required")?,
        image: image.ok_or("--image is required")?,
        mode,
        cpus,
        cpu_quota,
        ram_mib,
        network,
        services,
        mounts,
        gpu_flags,
        process_name,
        opengl,
        xwayland,
        file_portal,
        host_exec: host_exec_requested,
        runtime: runtime_path,
        wayland,
        wayland_vsock,
        detach,
        ephemeral,
        tty,
        command,
    };
    spec.validate()?;
    Ok(spec)
}

#[derive(Debug)]
enum Error {
    Usage(String),
    Runtime(String),
}

fn usage(message: impl Into<String>) -> Error {
    Error::Usage(message.into())
}
fn runtime(message: impl Into<String>) -> Error {
    Error::Runtime(message.into())
}

fn dispatch(args: &[String]) -> Result<u8, Error> {
    let Some((verb, rest)) = args.split_first() else {
        print!("{HELP}");
        return Ok(0);
    };
    match verb.as_str() {
        "help" | "--help" | "-h" if rest.is_empty() => {
            print!("{HELP}");
            Ok(0)
        }
        "version" | "--version" if rest.is_empty() => {
            println!("veykern {}", env!("CARGO_PKG_VERSION"));
            Ok(0)
        }
        "doctor" if rest.is_empty() => Ok(host::doctor()),
        "plan" | "run" => {
            let spec = parse_spec(rest).map_err(usage)?;
            let plan = backend::launch(&spec).map_err(usage)?;
            if verb == "plan" {
                println!("{}", plan.json());
                return Ok(0);
            }
            host::require_rootless().map_err(runtime)?;
            host::require_mode(spec.mode).map_err(runtime)?;
            if spec.services.persist {
                host::ensure_data(&spec.name).map_err(runtime)?;
            }
            if spec.wayland {
                crate::desktop::run(&plan).map_err(runtime)
            } else {
                host::execute(&plan).map_err(runtime)
            }
        }
        "data" => match rest {
            [verb] if verb == "list" => {
                host::require_rootless().map_err(runtime)?;
                host::execute(&crate::services::data_list()).map_err(runtime)
            }
            [verb, name] if verb == "inspect" => {
                let name = WorkloadName::parse(name).map_err(usage)?;
                host::require_rootless().map_err(runtime)?;
                host::require_data(&name).map_err(runtime)?;
                host::execute(&crate::services::data_inspect(&name)).map_err(runtime)
            }
            [verb, name, yes] if verb == "remove" && yes == "--yes" => {
                let name = WorkloadName::parse(name).map_err(usage)?;
                host::require_rootless().map_err(runtime)?;
                host::require_data(&name).map_err(runtime)?;
                host::execute(&crate::services::data_remove(&name)).map_err(runtime)
            }
            _ => Err(usage(
                "use data list, data inspect NAME or data remove NAME --yes",
            )),
        },
        "list" if rest.is_empty() => {
            host::require_rootless().map_err(runtime)?;
            host::execute(&backend::list()).map_err(runtime)
        }
        "inspect" | "logs" | "stop" | "remove" if rest.len() == 1 => {
            let name = WorkloadName::parse(&rest[0]).map_err(usage)?;
            let operation = match verb.as_str() {
                "inspect" => Operation::Inspect,
                "logs" => Operation::Logs,
                "stop" => Operation::Stop,
                _ => Operation::Remove,
            };
            host::require_rootless().map_err(runtime)?;
            host::require_owned(&name).map_err(runtime)?;
            host::execute(&backend::lifecycle(operation, &name)).map_err(runtime)
        }
        _ => Err(usage("invalid command or arguments; see veykern help")),
    }
}

pub fn main_entry() -> u8 {
    let args = std::env::args_os()
        .skip(1)
        .map(|arg| arg.into_string())
        .collect::<Result<Vec<_>, _>>();
    let args = match args {
        Ok(args) => args,
        Err(_) => {
            eprintln!("veykern: arguments must be UTF-8");
            return 2;
        }
    };
    match dispatch(&args) {
        Ok(code) => code,
        Err(Error::Usage(message)) => {
            eprintln!("veykern: {message}");
            2
        }
        Err(Error::Runtime(message)) => {
            eprintln!("veykern: {message}");
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn strings(args: &[&str]) -> Vec<String> {
        args.iter().map(|s| (*s).into()).collect()
    }

    #[test]
    fn defaults_and_delimiter() {
        let spec = parse_spec(&strings(&[
            "--name",
            "demo",
            "--image",
            "alpine",
            "--",
            "echo",
            "--network",
        ]))
        .unwrap();
        assert_eq!(spec.mode, Mode::Isolated);
        assert!(!spec.network);
        assert_eq!(spec.command, strings(&["echo", "--network"]));
    }

    #[test]
    fn duplicate_or_missing_options_are_errors() {
        for args in [
            vec!["--name"],
            vec!["--name", "demo", "--name", "other"],
            vec!["--unknown"],
            vec!["--image", "alpine"],
        ] {
            assert!(parse_spec(&strings(&args)).is_err());
        }
    }
}
