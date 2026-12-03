//! Host-visible VM process label (Linux comm is limited to 15 bytes).
use std::path::Path;

pub fn infer(command: &[String], fallback: &str) -> String {
    let mut args = command.iter();
    let mut executable = args.next().map(String::as_str).unwrap_or(fallback);
    if Path::new(executable).file_name().and_then(|v| v.to_str()) == Some("env") {
        executable = args
            .find(|arg| !arg.contains('=') && !arg.starts_with('-'))
            .map(String::as_str)
            .unwrap_or(fallback);
    }
    let basename = Path::new(executable)
        .file_name()
        .and_then(|v| v.to_str())
        .unwrap_or(fallback);
    let name: String = basename
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || "-_.".contains(c) {
                c
            } else {
                '_'
            }
        })
        .take(15)
        .collect();
    if name.is_empty() {
        "veykern".into()
    } else {
        name
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn identifies_program() {
        assert_eq!(
            infer(
                &[
                    "env".into(),
                    "GDK_BACKEND=wayland".into(),
                    "/usr/bin/firefox".into()
                ],
                "demo"
            ),
            "firefox"
        );
        assert_eq!(
            infer(&["long-executable-name".into()], "demo"),
            "long-executable"
        );
    }
}
