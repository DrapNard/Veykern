//! Offline plans and mocked volume lifecycle. Real krun validation is separate.
use std::process::Command;

fn cli() -> Command {
    Command::new(env!("CARGO_BIN_EXE_veykern"))
}

fn plan(extra: &[&str]) -> std::process::Output {
    cli()
        .args(["plan", "--name", "demo", "--image", "alpine"])
        .args(extra)
        .args(["--", "echo"])
        .env("PATH", "/nonexistent")
        .output()
        .unwrap()
}

#[test]
fn defaults_do_not_request_optional_services() {
    let result = plan(&[]);
    assert!(result.status.success());
    let text = String::from_utf8(result.stdout).unwrap();
    assert!(text.contains("--network=none"));
    assert!(!text.contains("PULSE_SERVER"));
    assert!(!text.contains("veykern-demo-data"));
}

#[test]
fn integrated_plan_is_explicit() {
    let result = plan(&[
        "--display",
        "wayland",
        "--gpu-flags",
        "962",
        "--persist",
        "--network",
        "--audio-server",
        "tcp:audio.example:4713",
        "--ephemeral",
    ]);
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let text = String::from_utf8(result.stdout).unwrap();
    for value in [
        "--network=private",
        "--read-only",
        "--annotation=krun.gpu_flags=962",
        "--volume=veykern-demo-data:/var/lib/veykern:rw,nocopy,nocreate",
        "--env=HOME=/var/lib/veykern",
        "--env=PULSE_SERVER=tcp:audio.example:4713",
        "--no-gpu",
    ] {
        assert!(text.contains(value), "missing {value}");
    }
}

#[test]
fn reject_implicit_or_unsafe_audio() {
    for options in [
        vec!["--audio-server", "tcp:audio.example:4713"],
        vec!["--network", "--audio-server", "unix:/run/pulse/native"],
        vec!["--audio-cookie", "/mnt/pulse-cookie"],
        vec![
            "--network",
            "--audio-server",
            "tcp:audio.example:4713",
            "--audio-cookie",
            "/mnt/not-exported",
        ],
    ] {
        assert_eq!(plan(&options).status.code(), Some(2));
    }
    assert_eq!(
        cli()
            .args(["data", "remove", "demo"])
            .output()
            .unwrap()
            .status
            .code(),
        Some(2)
    );
}

#[cfg(unix)]
#[test]
fn volume_owner_check_precedes_run_and_remove() {
    use std::fs;
    use std::os::unix::fs::PermissionsExt;
    let root = std::env::temp_dir().join(format!("veykern-data-test-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    struct Cleanup(std::path::PathBuf);
    impl Drop for Cleanup {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }
    let _cleanup = Cleanup(root.clone());
    let fake = root.join("podman");
    fs::write(
        &fake,
        r#"#!/bin/sh
case "$2:$3" in
  info:*) echo true ;;
  volume:create) echo veykern-demo-data ;;
  volume:inspect) echo "$TEST_VOLUME_OWNER" ;;
  volume:rm) echo removed ;;
  run:*) echo ran ;;
  *) exit 99 ;;
esac
"#,
    )
    .unwrap();
    fs::set_permissions(&fake, fs::Permissions::from_mode(0o700)).unwrap();
    for owner in [
        "local|true|veykern-demo|0",
        "local|true|veykern-other|0",
        "local|true|veykern-demo|1",
        "image|true|veykern-demo|0",
    ] {
        let good = owner == "local|true|veykern-demo|0";
        for args in [
            vec![
                "run",
                "--mode",
                "native",
                "--name",
                "demo",
                "--image",
                "alpine",
                "--persist",
            ],
            vec!["data", "remove", "demo", "--yes"],
        ] {
            let result = cli()
                .env("PATH", &root)
                .env("TEST_VOLUME_OWNER", owner)
                .args(args)
                .output()
                .unwrap();
            assert_eq!(
                result.status.success(),
                good,
                "owner {owner}: {}",
                String::from_utf8_lossy(&result.stderr)
            );
            if !good {
                assert!(result.stdout.is_empty());
            }
        }
    }
}

#[test]
fn playback_requires_vsock_and_stays_offline() {
    let result = plan(&[
        "--display",
        "wayland-vsock",
        "--runtime",
        "/tmp/krun",
        "--ephemeral",
        "--audio",
        "--cpus",
        "4",
        "--ram-mib",
        "4096",
    ]);
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let text = String::from_utf8(result.stdout).unwrap();
    for value in [
        "--annotation=krun.veykern_audio=1",
        "--annotation=krun.veykern_wayland=1",
        "--network=none",
        "--annotation=krun.cpus=4",
        "--annotation=krun.ram_mib=4096",
        "veykern-audio-session",
        "--read-only",
        "--cap-drop=ALL",
    ] {
        assert!(text.contains(value), "missing {value}");
    }
    assert!(!text.contains("--env=PULSE_SERVER="));
    assert!(!String::from_utf8(plan(&[]).stdout)
        .unwrap()
        .contains("krun.veykern_audio"));
    assert_eq!(plan(&["--audio"]).status.code(), Some(2));
    assert_eq!(
        plan(&[
            "--display",
            "wayland-vsock",
            "--runtime",
            "/tmp/krun",
            "--ephemeral",
            "--audio",
            "--network",
            "--audio-server",
            "tcp:audio.example:4713"
        ])
        .status
        .code(),
        Some(2)
    );
}
