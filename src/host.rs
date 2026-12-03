//! Host execution and diagnostics. All Podman calls use literal argument vectors.

use std::fs::OpenOptions;
use std::io;
use std::path::Path;
use std::process::{Command, Output};

use crate::backend::{self, Plan};
use crate::model::{Mode, WorkloadName};

fn command(plan: &Plan) -> Command {
    let mut cmd = Command::new("podman");
    cmd.args(&plan.args);
    cmd
}

fn capture(plan: &Plan) -> Result<Output, String> {
    command(plan)
        .output()
        .map_err(|e| format!("cannot execute local Podman: {e}"))
}

fn successful_text(plan: &Plan) -> Result<String, String> {
    let output = capture(plan)?;
    if !output.status.success() {
        return Err(format!(
            "Podman returned {}: {}",
            output.status,
            String::from_utf8_lossy(&output.stderr).trim()
        ));
    }
    String::from_utf8(output.stdout).map_err(|_| "Podman returned invalid UTF-8".into())
}

pub fn require_rootless() -> Result<(), String> {
    let result = successful_text(&Plan::local([
        "info".into(),
        "--format".into(),
        "{{.Host.Security.Rootless}}".into(),
    ]))?;
    if result.trim() != "true" {
        return Err("Veykern requires local rootless Podman; do not use sudo".into());
    }
    Ok(())
}

pub fn require_owned(name: &WorkloadName) -> Result<(), String> {
    if successful_text(&backend::owner_check(name))?.trim() != "true" {
        return Err("container is not labelled as a Veykern workload".into());
    }
    Ok(())
}

pub fn require_data(name: &WorkloadName) -> Result<(), String> {
    let actual = successful_text(&crate::services::data_owner_check(name))?;
    if actual.trim() != crate::services::expected_data_owner(name) {
        return Err("existing data volume is not a plain, matching Veykern volume".into());
    }
    Ok(())
}

pub fn ensure_data(name: &WorkloadName) -> Result<(), String> {
    // --ignore preserves an existing volume; the subsequent inspect checks it.
    successful_text(&crate::services::data_create(name))?;
    require_data(name)
}

fn kvm_access() -> io::Result<()> {
    OpenOptions::new()
        .read(true)
        .write(true)
        .open("/dev/kvm")
        .map(|_| ())
}

pub fn require_mode(mode: Mode) -> Result<(), String> {
    match mode {
        Mode::Native => Ok(()),
        Mode::Isolated => kvm_access().map_err(|e| format!("cannot open /dev/kvm: {e}")),
        Mode::Trusted => Err("trusted backend unavailable".into()),
    }
}

pub fn execute(plan: &Plan) -> Result<u8, String> {
    let status = command(plan)
        .status()
        .map_err(|e| format!("cannot execute local Podman: {e}"))?;
    #[cfg(unix)]
    {
        use std::os::unix::process::ExitStatusExt;
        if let Some(signal) = status.signal() {
            return Ok((128 + signal).clamp(1, 255) as u8);
        }
    }
    Ok(status.code().unwrap_or(1).clamp(0, 255) as u8)
}

pub fn doctor() -> u8 {
    println!("Veykern host diagnostics (availability, not attestation)");
    println!(
        "Platform: {} / {}",
        std::env::consts::OS,
        std::env::consts::ARCH
    );
    let mut healthy = std::env::consts::OS == "linux";
    match successful_text(&Plan::local(["--version".into()])) {
        Ok(version) => println!("Podman: {}", version.trim()),
        Err(error) => {
            eprintln!("Podman: {error}");
            healthy = false;
        }
    }
    match require_rootless() {
        Ok(()) => println!("Rootless: yes"),
        Err(error) => {
            eprintln!("Rootless: {error}");
            healthy = false;
        }
    }
    for runtime in ["crun", "krun"] {
        match Command::new(runtime).arg("--version").output() {
            Ok(output) if output.status.success() => {
                let version = String::from_utf8_lossy(&output.stdout);
                println!(
                    "{runtime}: {}",
                    version.lines().next().unwrap_or("available")
                );
            }
            _ => println!("{runtime}: not found or unavailable"),
        }
    }
    match kvm_access() {
        Ok(()) => println!("KVM device: openable (not a VM boot test)"),
        Err(error) => println!("KVM device: unavailable ({error})"),
    }
    println!(
        "DRI directory: {} (not a GPU capability test)",
        Path::new("/dev/dri").is_dir()
    );
    match Command::new("waypipe").arg("--version").output() {
        Ok(output) if output.status.success() => {
            println!(
                "Waypipe: {}",
                String::from_utf8_lossy(&output.stdout).trim()
            );
        }
        _ => println!("Waypipe: not found or unavailable (optional desktop dependency)"),
    }
    println!(
        "Wayland session environment: {} (not a connection test)",
        std::env::var_os("WAYLAND_DISPLAY").is_some()
            && std::env::var_os("XDG_RUNTIME_DIR").is_some()
    );
    println!("Trusted backend: unavailable");
    if healthy {
        0
    } else {
        1
    }
}
