use std::process::Command;

fn plan(extra: &[&str], command: &[&str]) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_veykern"))
        .args(["plan", "--name", "demo", "--image", "local/demo:dev"])
        .args(extra)
        .arg("--")
        .args(command)
        .output()
        .unwrap()
}

#[test]
fn automatic_resources_and_identity() {
    let output = plan(&[], &["env", "A=B", "/usr/bin/firefox"]);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let json = String::from_utf8(output.stdout).unwrap();
    assert!(json.contains("krun.veykern_process_name=firefox"));
    assert!(json.contains("krun.cpus="));
    assert!(json.contains("krun.ram_mib="));
    assert!(!json.contains("--cpus="));
    assert!(!json.contains("krun.veykern_microphone"));
    let fixed = plan(
        &[
            "--cpus",
            "4",
            "--ram-mib",
            "2048",
            "--process-name",
            "custom",
        ],
        &["echo"],
    );
    assert!(fixed.status.success());
    let json = String::from_utf8(fixed.stdout).unwrap();
    for value in [
        "--cpus=4",
        "krun.cpus=4",
        "krun.ram_mib=2048",
        "krun.veykern_process_name=custom",
    ] {
        assert!(json.contains(value));
    }
    assert_eq!(
        plan(&["--process-name", "../bad"], &["echo"]).status.code(),
        Some(2)
    );
}

#[test]
fn capabilities_are_explicit() {
    let base = [
        "--display",
        "wayland-vsock",
        "--runtime",
        "/tmp/krun",
        "--ephemeral",
    ];
    for flag in ["--microphone", "--xwayland", "--opengl"] {
        assert_eq!(plan(&[flag], &["echo"]).status.code(), Some(2));
    }
    let options = [
        &base[..],
        &[
            "--microphone",
            "--opengl",
            "--gpu-flags",
            "962",
            "--xwayland",
        ],
    ]
    .concat();
    let result = plan(&options, &["echo"]);
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let json = String::from_utf8(result.stdout).unwrap();
    for value in [
        "krun.veykern_microphone=1",
        "VEYKERN_PLAYBACK=0",
        "VEYKERN_MICROPHONE=1",
        "VEYKERN_XWAYLAND=1",
        "MESA_LOADER_DRIVER_OVERRIDE=zink",
        "--network=none",
        "veykern-audio-session",
    ] {
        assert!(json.contains(value), "missing {value}");
    }
    assert!(!json.contains("krun.veykern_audio=1"));
}

#[cfg(unix)]
#[test]
fn host_elf_and_writable_directory_exports() {
    use std::{fs, os::unix::fs::PermissionsExt};
    let root = std::env::temp_dir().join(format!("veykern-native-preview-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    struct Cleanup(std::path::PathBuf);
    impl Drop for Cleanup {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }
    let _cleanup = Cleanup(root.clone());
    let data = root.join("data");
    fs::create_dir(&data).unwrap();
    let exe = root.join("tool");
    fs::write(&exe, b"\x7fELFtest").unwrap();
    fs::set_permissions(&exe, fs::Permissions::from_mode(0o700)).unwrap();
    let export = format!("{}:/mnt/data", data.display());
    let output = Command::new(env!("CARGO_BIN_EXE_veykern"))
        .env("HOME", &root)
        .args([
            "plan",
            "--name",
            "demo",
            "--image",
            "local/demo:dev",
            "--host-exec",
        ])
        .arg(&exe)
        .args(["--mount-rw", &export, "--", "literal;arg"])
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let json = String::from_utf8(output.stdout).unwrap();
    assert!(json.contains(":/mnt/data:rw"));
    assert!(json.contains(":/opt/veykern/host-app/tool:ro"));
    assert!(json.contains("krun.veykern_process_name=tool"));
    assert!(json.contains("literal;arg"));
    let bundle = root.join("portable");
    fs::create_dir(&bundle).unwrap();
    let nested = bundle.join("app");
    fs::copy(&exe, &nested).unwrap();
    let output = Command::new(env!("CARGO_BIN_EXE_veykern"))
        .env("HOME", &root)
        .args([
            "plan",
            "--name",
            "demo",
            "--image",
            "local/demo:dev",
            "--host-exec",
        ])
        .arg(&nested)
        .arg("--host-bundle")
        .arg(&bundle)
        .args(["--", "arg"])
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let json = String::from_utf8(output.stdout).unwrap();
    assert!(json.contains(":/opt/veykern/host-app:ro"));
    assert!(json.contains("/opt/veykern/host-app/app"));
    assert!(json.contains("--entrypoint=/bin/sh"));
    let bad = Command::new(env!("CARGO_BIN_EXE_veykern"))
        .env("HOME", &root)
        .args([
            "plan",
            "--name",
            "demo",
            "--image",
            "local/demo:dev",
            "--mount-rw",
            &format!("{}:/mnt/data", root.display()),
        ])
        .output()
        .unwrap();
    assert_eq!(bad.status.code(), Some(2));
}
