# Contributing to Veykern

Keep changes readable, small and focused. Use descriptive names, typed requests,
structured errors and standard Rust formatting. Prefer ordinary control flow
and upstream interfaces to clever abstractions. Avoid unsafe Rust, shell command
construction, implicit privilege elevation and hidden fallback behavior.

For each patch, explain the problem, design, upstream provenance, test coverage,
security implications and known limitations. Include actual hardware/runtime
versions for compatibility reports. Test failure paths and do not claim a
feature works until it has been run. Update the roadmap when a gate is passed.

Use `cargo fmt`, `cargo clippy --all-targets -- -D warnings` and `cargo test`.
No generated binary, personal credentials, game asset or proprietary component
belongs in the source tree. See docs/UPSTREAM.md before copying any upstream code.
