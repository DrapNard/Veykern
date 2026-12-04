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
