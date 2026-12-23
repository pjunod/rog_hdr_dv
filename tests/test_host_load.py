"""Host load sampler: /proc parsing, missing files, summary and a short run."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools/cadence/host_load.py"
SPEC = importlib.util.spec_from_file_location("host_load", SCRIPT)
hl = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hl)


def fake_proc(root, cpu=True, memory=True, io_=True, loadavg=True, meminfo=True):
    root = Path(root)
    (root / "pressure").mkdir()
    if cpu:  # older kernels have no cpu `full` line
        (root / "pressure/cpu").write_text(
            "some avg10=1.50 avg60=0.80 avg300=0.20 total=12345\n")
    if memory:
        (root / "pressure/memory").write_text(
            "some avg10=0.10 avg60=0.00 avg300=0.00 total=1\n"
            "full avg10=0.05 avg60=0.00 avg300=0.00 total=1\n")
    if io_:
        (root / "pressure/io").write_text(
            "some avg10=2.25 avg60=1.00 avg300=0.50 total=9\n"
            "full avg10=1.75 avg60=0.90 avg300=0.40 total=8\n")
    if loadavg:
        (root / "loadavg").write_text("0.42 0.30 0.20 1/234 5678\n")
    if meminfo:
        (root / "meminfo").write_text(
            "MemTotal:       16000000 kB\nMemFree:         1000000 kB\n"
            "MemAvailable:    8123456 kB\n")
    return root


class Parse(unittest.TestCase):
    def test_pressure_some_and_full(self):
        psi = hl.parse_pressure("some avg10=1.50 avg60=0.8\nfull avg10=0.25 avg60=0.1\n")
        self.assertEqual(psi, {"some": 1.5, "full": 0.25})

    def test_pressure_without_full(self):
        self.assertEqual(hl.parse_pressure("some avg10=3.00 avg60=1\n"),
                         {"some": 3.0, "full": None})

    def test_read_sample_from_fake_proc(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = hl.read_sample(fake_proc(tmp))
        self.assertEqual(row["cpu_some"], 1.5)
        self.assertIsNone(row["cpu_full"])
        self.assertEqual(row["memory_full"], 0.05)
        self.assertEqual(row["io_some"], 2.25)
        self.assertEqual(row["loadavg1"], 0.42)
        self.assertEqual(row["mem_available_kb"], 8123456)

    def test_missing_files_give_null(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = hl.read_sample(fake_proc(tmp, cpu=False, io_=False, loadavg=False,
                                           meminfo=False))
        self.assertIsNone(row["cpu_some"])
        self.assertIsNone(row["io_full"])
        self.assertIsNone(row["loadavg1"])
        self.assertIsNone(row["mem_available_kb"])
        self.assertEqual(row["memory_some"], 0.1)

    def test_missing_proc_root_does_not_crash(self):
        row = hl.read_sample("/nonexistent-proc-root")
        self.assertTrue(all(row[f] is None for f in hl.FIELDS))


class Summarise(unittest.TestCase):
    def test_mean_max_and_nulls(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "load.jsonl"
            rows = [{"t": 1, "cpu_some": 1.0, "loadavg1": None},
                    {"t": 2, "cpu_some": 3.0, "loadavg1": None},
                    {"t": 3, "cpu_some": None, "loadavg1": None}]
            path.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
            out = hl.summarise(path)
        self.assertEqual(out["samples"], 3)
        self.assertEqual(out["cpu_some"], {"mean": 2.0, "max": 3.0})
        self.assertIsNone(out["loadavg1"])
        self.assertIsNone(out["io_full"])


class Sample(unittest.TestCase):
    def test_short_run_writes_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = fake_proc(Path(tmp) / "p") if (Path(tmp) / "p").mkdir() is None else None
            out = Path(tmp) / "load.jsonl"
            rc = hl.main(["sample", str(out), "--seconds", "0.25", "--interval", "0.1",
                          "--proc", str(proc)])
            rows = [json.loads(line) for line in out.read_text().splitlines()]
        self.assertEqual(rc, 0)
        self.assertGreaterEqual(len(rows), 2)
        self.assertLessEqual(len(rows), 4)
        self.assertEqual(rows[0]["cpu_some"], 1.5)
        self.assertLess(rows[0]["t"], rows[1]["t"])

    def test_summarise_command_prints_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "l.jsonl"
            path.write_text(json.dumps({"t": 1, "cpu_some": 2.0}) + "\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                hl.main(["summarise", str(path)])
        self.assertEqual(json.loads(buf.getvalue())["cpu_some"]["max"], 2.0)


if __name__ == "__main__":
    unittest.main()
