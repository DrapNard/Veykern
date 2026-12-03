#!/usr/bin/env python3
"""Deterministic tests for the latency result parser (no GPU required)."""
import contextlib
import csv
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("summary", Path(__file__).with_name("summarize-gpu-latency.py"))
summary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summary)


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.rows = [[mode, i, 100, 0, i * 100, 100 + i * 100]
                     for mode in ("queue_idle", "fence") for i in range(20)]

    def write(self):
        with (self.path / "native-1.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(summary.FIELDS)
            writer.writerows(self.rows)

    def test_percentiles(self):
        self.assertEqual(summary.percentile(list(range(1, 101)), .95), 95)
        self.assertEqual(summary.percentile([3, 1, 2], .5), 2)

    def test_complete(self):
        self.write()
        self.assertEqual(set(summary.read_samples(self.path / "native-1.csv", 20)), {"fence", "queue_idle"})

    def test_missing(self):
        self.rows.pop()
        self.write()
        with self.assertRaises(ValueError):
            summary.read_samples(self.path / "native-1.csv", 20)

    def test_duplicate(self):
        self.rows.append(self.rows[0])
        self.write()
        with self.assertRaises(ValueError):
            summary.read_samples(self.path / "native-1.csv", 20)

    def test_inconsistent(self):
        self.rows[0][-1] += 1
        self.write()
        with self.assertRaises(ValueError):
            summary.read_samples(self.path / "native-1.csv", 20)

    def test_failed_excluded(self):
        self.write()
        (self.path / "status.csv").write_text("run,exit_code\nnative-1,137\n")
        result = io.StringIO()
        with contextlib.redirect_stdout(result):
            self.assertEqual(summary.main(self.path, 20), 1)
        self.assertIn("FAILED (137); excluded", result.getvalue())
        self.assertNotIn("native-1/fence", result.getvalue())

    def test_invalid_fails(self):
        self.rows.pop()
        self.write()
        (self.path / "status.csv").write_text("run,exit_code\nnative-1,0\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(summary.main(self.path, 20), 1)


if __name__ == "__main__":
    unittest.main()
