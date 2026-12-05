#[cfg(target_os = "linux")]
#[test]
fn file_portal_requires_vsock_and_is_opt_in() {
    use std::process::Command;
    let binary = env!("CARGO_BIN_EXE_veykern");
    let base = ["plan", "--name", "demo", "--image", "local/demo:dev"];
    let rejected = Command::new(binary)
        .args(base)
        .arg("--file-portal")
        .output()
        .unwrap();
    assert_eq!(rejected.status.code(), Some(2));
    let valid = Command::new(binary)
        .args(base)
        .args([
            "--runtime",
            "/tmp/krun",
            "--display",
            "wayland-vsock",
            "--ephemeral",
            "--file-portal",
            "--",
            "echo",
        ])
        .output()
        .unwrap();
    assert!(
        valid.status.success(),
        "{}",
        String::from_utf8_lossy(&valid.stderr)
    );
    let plan = String::from_utf8(valid.stdout).unwrap();
    assert!(plan.contains("krun.veykern_file_portal=1"));
    assert!(plan.contains("--network=none"));
    let disabled = Command::new(binary).args(base).output().unwrap();
    assert!(disabled.status.success());
    assert!(!String::from_utf8_lossy(&disabled.stdout).contains("krun.veykern_file_portal"));
}

#[cfg(target_os = "linux")]
#[test]
fn native_app_plan_uses_embedded_frontend_without_podman() {
    use std::process::Command;
    let result = Command::new(env!("CARGO_BIN_EXE_veykern"))
        .env_clear()
        .env("HOME", std::env::temp_dir())
        .env("XDG_CONFIG_HOME", "/nonexistent/veykern-test")
        .env("VEYKERN_SOURCE", "guest")
        .env("VEYKERN_DISPLAY", "0")
        .args(["app-plan", "--", "demo", "a; b"])
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let text = String::from_utf8(result.stdout).unwrap();
    assert!(text.contains("\"app_id\": \"demo\""));
    assert!(text.contains("\"network\": \"ask\""));
}

#[cfg(target_os = "linux")]
#[test]
fn application_exports_are_scoped_read_only_and_non_overlapping() {
    use std::{fs, process::Command};
    let binary = env!("CARGO_BIN_EXE_veykern");
    let root = std::env::temp_dir().join(format!("veykern-mount-test-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    struct Cleanup(std::path::PathBuf);
    impl Drop for Cleanup {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }
    let _cleanup = Cleanup(root.clone());
    let app = root.join("game");
    fs::create_dir(&app).unwrap();
    let file = app.join("assets.pak");
    fs::File::create(&file)
        .unwrap()
        .set_len(16 * 1024 * 1024 * 1024)
        .unwrap();
    let plan = |args: &[&str]| {
        Command::new(binary)
            .env("HOME", &root)
            .args(["plan", "--name", "demo", "--image", "local/demo:dev"])
            .args(args)
            .output()
            .unwrap()
    };
    let valid = plan(&[
        "--mount-bundle-ro",
        app.to_str().unwrap(),
        "--mount-app-ro",
        "/usr/bin/printf",
    ]);
    assert!(
        valid.status.success(),
        "{}",
        String::from_utf8_lossy(&valid.stderr)
    );
    let json = String::from_utf8(valid.stdout).unwrap();
    assert!(json.contains(&format!(
        "{}:/opt/veykern/launch/root{}:ro",
        app.display(),
        app.display()
    )));
    assert!(json.contains("/opt/veykern/launch/root/usr/bin/printf:ro"));
    for invalid in [
        vec!["--mount-bundle-ro", root.to_str().unwrap()],
        vec!["--mount-bundle-ro", "/usr"],
        vec!["--mount-app-ro", "/etc/passwd"],
        vec![
            "--mount-bundle-ro",
            app.to_str().unwrap(),
            "--mount-app-ro",
            file.to_str().unwrap(),
        ],
    ] {
        assert_eq!(
            plan(&invalid).status.code(),
            Some(2),
            "accepted {invalid:?}"
        );
    }
}
