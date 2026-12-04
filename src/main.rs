// Keep the low-level, dependency-free OCI CLI unchanged. Native launches use
// the embedded host frontend; no shell, user Python modules, or script install.
fn main() -> std::process::ExitCode {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let first = args.first().and_then(|v| v.to_str());
    let native = match first {
        None => false,
        Some(
            "help" | "--help" | "-h" | "version" | "--version" | "doctor" | "plan" | "run" | "list"
            | "data" | "inspect" | "logs" | "stop" | "remove",
        ) => false,
        Some("--" | "app" | "app-plan" | "permissions" | "desktop-install") => true,
        Some(value) => !value.starts_with('-'),
    };
    if !native {
        return std::process::ExitCode::from(veykern::cli::main_entry());
    }
    let executable = match std::env::current_exe() {
        Ok(path) => path,
        Err(error) => {
            eprintln!("veykern: cannot identify backend: {error}");
            return std::process::ExitCode::FAILURE;
        }
    };
    let mut command = std::process::Command::new("/usr/bin/python3");
    command
        .args(["-I", "-c", include_str!("native_launcher.py")])
        .arg(executable)
        .args(args);
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        let error = command.exec();
        eprintln!("veykern: native launcher requires Python 3.11+: {error}");
        std::process::ExitCode::FAILURE
    }
    #[cfg(not(unix))]
    {
        eprintln!("veykern: native launcher requires Linux");
        std::process::ExitCode::FAILURE
    }
}
