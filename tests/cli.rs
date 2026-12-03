//! Integration tests exercise the real CLI with a controlled stand-in for Podman.
//! They do not prove virtualization or runtime security.

use std::process::Command;

fn binary() -> Command {
    Command::new(env!("CARGO_BIN_EXE_veykern"))
}

#[test]
fn plan_is_offline_and_explicit() {
    let output = binary()
        .args([
            "plan", "--name", "demo", "--image", "alpine", "--", "echo", "a b",
        ])
        .env("PATH", "/nonexistent")
        .output()
        .unwrap();
    assert!(output.status.success());
    let plan = String::from_utf8(output.stdout).unwrap();
    assert!(plan.contains("\"--runtime=krun\""));
    assert!(plan.contains("\"a b\""));
}

#[test]
fn trusted_mode_fails_closed() {
    let output = binary()
        .args([
            "plan", "--name", "demo", "--image", "alpine", "--mode", "trusted",
        ])
        .output()
        .unwrap();
    assert_eq!(output.status.code(), Some(2));
    assert!(output.stdout.is_empty());
}

#[cfg(unix)]
mod unix {
    use super::*;
    use std::fs;
    use std::os::unix::fs::PermissionsExt;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicU64, Ordering};

    static NEXT_ID: AtomicU64 = AtomicU64::new(0);

    struct Fixture(PathBuf);

    impl Fixture {
        fn new() -> Self {
            let root = std::env::temp_dir().join(format!(
                "veykern-test-{}-{}",
                std::process::id(),
                NEXT_ID.fetch_add(1, Ordering::Relaxed)
            ));
            fs::create_dir(&root).unwrap();
            let fake = root.join("podman");
            fs::write(
                &fake,
                r#"#!/bin/sh
case "$2" in
    info) printf '%s\n' "${TEST_ROOTLESS:-true}" ;;
    container) printf '%s\n' "${TEST_OWNER:-false}" ;;
    run|rm|logs|stop|ps)
        printf '%s\n' "$@"
        exit "${TEST_EXIT:-0}" ;;
    *) exit 99 ;;
esac
"#,
            )
            .unwrap();
            fs::set_permissions(&fake, fs::Permissions::from_mode(0o700)).unwrap();
            Self(root)
        }

        fn command(&self) -> Command {
            let mut command = binary();
            command.env("PATH", &self.0);
            command.env_remove("TEST_ROOTLESS");
            command.env_remove("TEST_OWNER");
            command.env_remove("TEST_EXIT");
            command
        }
    }

    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn forwards_native_arguments_and_exit_status() {
        let fixture = Fixture::new();
        let output = fixture
            .command()
            .args([
                "run", "--mode", "native", "--name", "test", "--image", "alpine", "--", "echo",
                "a; b",
            ])
            .env("TEST_EXIT", "42")
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(42));
        let text = String::from_utf8(output.stdout).unwrap();
        assert!(text.lines().any(|line| line == "a; b"));
        assert!(text.lines().any(|line| line == "--runtime=crun"));
    }

    #[test]
    fn refuses_rootful_runtime_and_unowned_container() {
        let fixture = Fixture::new();
        let rootful = fixture
            .command()
            .args(["list"])
            .env("TEST_ROOTLESS", "false")
            .output()
            .unwrap();
        assert_eq!(rootful.status.code(), Some(1));
        let unowned = fixture
            .command()
            .args(["remove", "other"])
            .output()
            .unwrap();
        assert_eq!(unowned.status.code(), Some(1));
        let owned = fixture
            .command()
            .args(["remove", "other"])
            .env("TEST_OWNER", "true")
            .output()
            .unwrap();
        assert!(owned.status.success());
        assert!(String::from_utf8(owned.stdout)
            .unwrap()
            .contains("veykern-other"));
    }

    #[test]
    fn read_only_mount_plan_and_duplicate_target_rejection() {
        let fixture = Fixture::new();
        let data = fixture.0.join("demo.txt");
        fs::write(&data, "test").unwrap();
        let mount = format!("{}:/mnt/demo.txt", data.display());
        let output = fixture
            .command()
            .env("HOME", &fixture.0)
            .args([
                "plan",
                "--name",
                "test",
                "--image",
                "alpine",
                "--mount-ro",
                &mount,
            ])
            .output()
            .unwrap();
        assert!(output.status.success());
        assert!(String::from_utf8(output.stdout)
            .unwrap()
            .contains(":/mnt/demo.txt:ro"));
        let output = fixture
            .command()
            .env("HOME", &fixture.0)
            .args([
                "plan",
                "--name",
                "test",
                "--image",
                "alpine",
                "--mount-ro",
                &mount,
                "--mount-ro",
                &mount,
            ])
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(2));
    }
}

#[test]
fn desktop_plan_is_offline_and_keeps_guest_arguments_literal() {
    let output = binary()
        .args([
            "plan",
            "--name",
            "demo",
            "--image",
            "local/demo:dev",
            "--display",
            "wayland",
            "--runtime",
            "/home/user/krun",
            "--ephemeral",
            "--",
            "echo",
            "a; $(id)",
        ])
        .env("PATH", "/nonexistent")
        .output()
        .unwrap();
    assert!(output.status.success());
    let plan = String::from_utf8(output.stdout).unwrap();
    for value in [
        "\"display\":\"wayland\"",
        "--runtime=/home/user/krun",
        "--network=none",
        "--read-only",
        "--interactive",
        "--log-driver=none",
        "--entrypoint=/bin/sh",
        "a; $(id)",
        "--no-gpu",
    ] {
        assert!(plan.contains(value), "missing {value}");
    }
    assert!(!plan.contains("--volume="));
    assert!(!plan.contains("--tty"));
}

#[test]
fn desktop_rejects_unsupported_combinations() {
    for extra in [
        vec!["--mode", "native"],
        vec!["--detach"],
        vec!["--tty"],
        vec!["--runtime", "relative/krun"],
    ] {
        let output = binary()
            .args([
                "plan",
                "--name",
                "demo",
                "--image",
                "alpine",
                "--display",
                "wayland",
            ])
            .args(extra)
            .args(["--", "echo"])
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(2));
    }
    let output = binary()
        .args([
            "plan",
            "--name",
            "demo",
            "--image",
            "alpine",
            "--display",
            "wayland",
        ])
        .output()
        .unwrap();
    assert_eq!(output.status.code(), Some(2));
}

#[test]
fn desktop_accepts_explicit_gpu_flags() {
    let output = binary()
        .args([
            "plan",
            "--name",
            "demo",
            "--mode",
            "isolated",
            "--image",
            "alpine",
            "--display",
            "wayland",
            "--gpu-flags",
            "962",
            "--",
            "echo",
        ])
        .output()
        .unwrap();

    assert!(output.status.success());

    let plan = String::from_utf8(output.stdout).unwrap();
    assert!(plan.contains("--annotation=krun.gpu_flags=962"));
    assert!(plan.contains("--no-gpu"));
}

#[test]
fn vsock_plan_is_explicit_and_offline() {
    let output = binary()
        .args([
            "plan",
            "--name",
            "demo",
            "--image",
            "local/demo:dev",
            "--display",
            "wayland-vsock",
            "--runtime",
            "/home/user/krun",
            "--ephemeral",
            "--persist",
            "--gpu-flags",
            "962",
            "--",
            "echo",
            "a; $(id)",
        ])
        .env("PATH", "/nonexistent")
        .output()
        .unwrap();
    assert!(output.status.success());
    let plan = String::from_utf8(output.stdout).unwrap();
    for value in [
        "\"transport\":\"vsock-shm\"",
        "--annotation=krun.veykern_wayland=1",
        "2:41000",
        "wayland-veykern",
        "--network=none",
        "--annotation=krun.gpu_flags=962",
        "a; $(id)",
    ] {
        assert!(plan.contains(value), "missing {value}");
    }
    assert!(!plan.contains("--oneshot"));
    assert!(!plan.contains("--interactive"));
    assert!(!plan.contains("--log-driver=none"));
}

#[test]
fn vsock_requires_patched_runtime_and_ephemeral() {
    for extra in [vec!["--ephemeral"], vec!["--runtime", "/home/user/krun"]] {
        let output = binary()
            .args([
                "plan",
                "--name",
                "demo",
                "--image",
                "alpine",
                "--display",
                "wayland-vsock",
            ])
            .args(extra)
            .args(["--", "echo"])
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(2));
    }
}
