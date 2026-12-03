//! Small explicit CLI; no third-party parser or shell is required.

use std::path::PathBuf;

use crate::backend::{self, Operation};
use crate::host;
use crate::model::{Mode, ReadOnlyMount, WorkloadName, WorkloadSpec};

const HELP: &str = "Veykern — Isolated Application Runtime

Usage:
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
  --cpus N                        Default: 2; range 1–16
  --ram-mib N                     Default: 2048; minimum 128
  --network                       Opt in to a private runtime network
  --persist                       Dedicated persistent application home
  --audio                         Opt-in VSOCK PCM playback (Wayland VSOCK only)
  --audio-server tcp:HOST:PORT     Explicit PulseAudio-compatible endpoint (requires network)
  --audio-cookie GUEST_PATH        Optional cookie from an explicit read-only file export
  --mount-ro HOST:GUEST            Export a selected file/directory read-only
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
    let mut cpus = 2;
    let mut ram_mib = 2048;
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
        if argument != "--mount-ro" && !seen.insert(argument.as_str()) {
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
            "--cpus" => cpus = value()?.parse().map_err(|_| "invalid CPU count")?,
            "--ram-mib" => ram_mib = value()?.parse().map_err(|_| "invalid RAM size")?,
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
            "--mount-ro" => {
                let home = std::env::var_os("HOME")
                    .map(PathBuf::from)
                    .ok_or("HOME is not set")?;
                mounts.push(ReadOnlyMount::parse(value()?, &home)?);
            }
            _ => {
                return Err(format!(
                    "unknown option: {argument}; use -- before the guest command"
                ))
            }
        }
    }
    let spec = WorkloadSpec {
        name: name.ok_or("--name is required")?,
        image: image.ok_or("--image is required")?,
        mode,
        cpus,
        ram_mib,
        network,
        services,
        mounts,
        gpu_flags,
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
