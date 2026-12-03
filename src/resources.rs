//! Host-derived boot ceilings; the kernel schedules vCPU threads normally.
use std::path::Path;

pub fn cpu_ceiling() -> u8 {
    std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(1)
        .clamp(1, 16) as u8
}

fn total_mib(text: &str) -> Option<u64> {
    text.lines().find_map(|line| {
        let mut words = line.split_whitespace();
        if words.next()? != "MemTotal:" {
            return None;
        }
        let kib = words.next()?.parse::<u64>().ok()?;
        if words.next()? != "kB" {
            return None;
        }
        Some(kib / 1024)
    })
}

// Honor cgroup v2 memory limits visible in our namespace, including ancestors.
// This is an upper bound, not a reservation or live pressure controller.
fn cgroup_ceiling() -> Option<u64> {
    let text = std::fs::read_to_string("/proc/self/cgroup").ok()?;
    let relative = text.lines().find_map(|line| line.strip_prefix("0::/"))?;
    let path = Path::new(relative);
    if path
        .components()
        .any(|c| !matches!(c, std::path::Component::Normal(_)))
    {
        return None;
    }
    let root = Path::new("/sys/fs/cgroup");
    root.join(path)
        .ancestors()
        .take_while(|p| p.starts_with(root))
        .filter_map(|p| std::fs::read_to_string(p.join("memory.max")).ok())
        .filter_map(|s| s.trim().parse::<u64>().ok())
        .map(|b| b / 1_048_576)
        .min()
}

fn budget(total: u64) -> Result<u32, String> {
    // Leave at least 512 MiB or 5% for host overhead. An explicit limit is still allowed.
    let usable = total.saturating_sub((total / 20).max(512)).min(1_048_576);
    if usable < 128 {
        return Err(
            "insufficient memory for automatic VM sizing; specify --ram-mib if appropriate".into(),
        );
    }
    Ok(usable as u32)
}

pub fn ram_ceiling() -> Result<u32, String> {
    let text = std::fs::read_to_string("/proc/meminfo")
        .map_err(|e| format!("cannot read host memory: {e}"))?;
    let total = total_mib(&text).ok_or("cannot determine host memory")?;
    budget(cgroup_ceiling().map_or(total, |limit| limit.min(total)))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn parse_and_reserve() {
        assert_eq!(
            total_mib("MemTotal: 50331648 kB\nMemFree: 1 kB\n"),
            Some(49152)
        );
        assert_eq!(budget(49152).unwrap(), 46695);
        assert_eq!(budget(2048).unwrap(), 1536);
        assert!(budget(512).is_err());
        assert_eq!(total_mib("MemAvailable: 100 kB"), None);
    }
}
