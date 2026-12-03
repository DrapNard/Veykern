#!/usr/bin/env python3
"""Summarize complete, successful fence runs; never treat failed runs as zero."""
import csv
import math
import sys
from pathlib import Path


MODES = {"queue_idle", "fence", "exportable_wait", "export_poll"}
FIELDS = ["mode", "sample", "submit_ns", "export_ns", "wait_ns", "total_ns"]


def percentile(values, p):
    """Nearest-rank percentile in nanoseconds."""
    return sorted(values)[math.ceil(p * len(values)) - 1]


def read_samples(path, samples):
    groups = {}
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != FIELDS:
            raise ValueError("unexpected CSV header")
        for row in reader:
            mode = row["mode"]
            if mode not in MODES or None in row:
                raise ValueError("invalid mode or row")
            index, submit, export, wait, total = (int(row[k]) for k in FIELDS[1:])
            group = groups.setdefault(mode, {})
            if index in group or min(submit, export, wait, total) < 0 or submit + export + wait != total:
                raise ValueError("duplicate or inconsistent sample")
            group[index] = (submit, export, wait, total)
    if not {"queue_idle", "fence"} <= groups.keys():
        raise ValueError("missing required mode")
    if bool("exportable_wait" in groups) != bool("export_poll" in groups):
        raise ValueError("incomplete export tests")
    if any(set(group) != set(range(samples)) for group in groups.values()):
        raise ValueError("incomplete samples")
    return groups


def main(folder, samples):
    with (folder / "status.csv").open(newline="") as stream:
        status = list(csv.DictReader(stream))
    failed = False
    print("run / mode                 n   submit p50  export p50    wait p50   total p50   total p95   total p99  (ms)")
    for row in status:
        name = row["run"]
        if name.startswith("wsi-"):
            print(f"{name}: vkmark exit {row['exit_code']} (see .txt)")
            failed |= row["exit_code"] != "0"
            continue
        if row["exit_code"] != "0":
            failed = True
            print(f"{name}: FAILED ({row['exit_code']}); excluded")
            continue
        try:
            groups = read_samples(folder / f"{name}.csv", samples)
        except (OSError, ValueError, TypeError) as error:
            failed = True
            print(f"{name}: INVALID ({error}); excluded")
            continue
        for mode, group in groups.items():
            cols = list(zip(*group.values()))
            ns = [percentile(col, .5) for col in cols] + [percentile(cols[3], p) for p in (.95, .99)]
            print(f"{name}/{mode:16s} {samples:4d} " + " ".join(f"{v / 1e6:11.4f}" for v in ns))

    return int(failed)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: summarize-gpu-latency.py REPORT_DIR SAMPLES")
    sys.exit(main(Path(sys.argv[1]), int(sys.argv[2])))
