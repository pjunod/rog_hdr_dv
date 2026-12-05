"""Run receipts: playback confirmation, validity and lifecycle verdicts."""

import importlib.util
import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools/cadence/summarise_runs.py"
SPEC = importlib.util.spec_from_file_location("summarise_runs", SCRIPT)
sr = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sr)


def title_line(dropped, total):
    return (f'[1000.000]  -> xdg_toplevel@12.set_title("cadence dropped={dropped} '
            f'total={total} t=1.00")')


class WebkitTitles(unittest.TestCase):
    def test_counts_from_set_title_requests(self):
        lines = [title_line(0, 0), "noise", title_line(1, 24),
                 '[1.0] xdg_toplevel@12.set_title("other title")', title_line(1, 48)]
        self.assertEqual(sr.webkit_titles(lines), [(0, 0), (1, 24), (1, 48)])

    def test_increasing_total_confirms(self):
        ok, detail = sr.webkit_playback([(0, 0), (0, 24), (1, 48)])
        self.assertTrue(ok)
        self.assertEqual(detail["last_total"], 48)

    def test_flat_or_missing_total_does_not_confirm(self):
        self.assertFalse(sr.webkit_playback([(0, 0), (0, 0), (0, 0)])[0])
        self.assertFalse(sr.webkit_playback([])[0])
        self.assertFalse(sr.webkit_playback([(0, 5)])[0])


class CommitPlayback(unittest.TestCase):
    def client(self, ms):
        return {"buffer_commit_interval_ms": {"median": ms}}

    def test_within_ten_percent(self):
        self.assertTrue(sr.commit_playback(self.client(41.7), Fraction(24000, 1001))[0])
        self.assertTrue(sr.commit_playback(self.client(1000 / 26), Fraction(24))[0])

    def test_outside_ten_percent_or_absent(self):
        self.assertFalse(sr.commit_playback(self.client(1000 / 27), Fraction(24))[0])
        self.assertFalse(sr.commit_playback(self.client(4.17), Fraction(24))[0])
        self.assertFalse(sr.commit_playback({}, Fraction(24))[0])
        self.assertFalse(sr.commit_playback(None, Fraction(24))[0])


class Receipt(unittest.TestCase):
    def make_run(self, root, label, validity=None, lifecycle=None, titles=()):
        run = Path(root) / label
        run.mkdir()
        (run / "trace.txt").write_text("")
        (run / "capture.json").write_text(json.dumps({"vrr_samples": [[1.0, [152, 1]]]}))
        (run / "wayland-debug.log").write_text("\n".join(title_line(*t) for t in titles))
        if validity is not None:
            (run / "validity.json").write_text(json.dumps(validity))
        if lifecycle is not None:
            (run / "lifecycle.json").write_text(json.dumps(lifecycle))
        return run

    def receipt(self, run):
        # analysis of an empty trace is covered by its own tests; stub it here
        saved = sr.cadence.analyze, sr.wayland.report
        sr.cadence.analyze = lambda *a, **k: {"verdict": "incomplete"}
        sr.wayland.report = lambda *a, **k: {"verdict": "incomplete"}
        try:
            return sr.receipt(run, 6.0, 48.0)
        finally:
            sr.cadence.analyze, sr.wayland.report = saved

    def test_webkit_run_uses_page_titles(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.make_run(tmp, "webkit-fs-24", titles=[(0, 0), (0, 24), (0, 48)])
            out = self.receipt(run)
            self.assertTrue(out["playback_confirmed"])
            self.assertEqual(out["playback_source"], "page title")
            self.assertEqual(out["playback"]["last_total"], 48)
            self.assertIsNone(out["validity"])
            self.assertIsNone(out["lifecycle"])

    def test_webkit_run_without_titles_is_unconfirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = self.receipt(self.make_run(tmp, "webkit-win-25"))
            self.assertFalse(out["playback_confirmed"])

    def test_other_run_uses_client_commit_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.make_run(tmp, "plurxargs-fs-25")
            saved = sr.cadence.analyze, sr.wayland.report
            try:
                sr.cadence.analyze = lambda *a, **k: {"verdict": "even"}
                sr.wayland.report = lambda *a, **k: {"verdict": "even",
                                                     "buffer_commit_interval_ms": {"median": 40.0}}
                out = sr.receipt(run, 6.0, 48.0)
            finally:
                sr.cadence.analyze, sr.wayland.report = saved
            self.assertTrue(out["playback_confirmed"])
            self.assertEqual(out["playback_source"], "client commit rate")
            self.assertEqual(out["playback"]["commit_hz"], 25.0)

    def test_validity_and_lifecycle_verdicts_are_included(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.make_run(
                tmp, "showtime-fs-30",
                validity={"valid": False, "reason": "never VRR"},
                lifecycle={"verdict": "fail", "differences": [{"kind": "journal"}, {"kind": "journal"},
                                                              {"kind": "mode"}]})
            out = self.receipt(run)
            self.assertFalse(out["validity"]["valid"])
            self.assertEqual(out["lifecycle"], {"verdict": "fail", "differences": ["journal", "mode"]})

    def test_host_load_summary_is_included_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.make_run(tmp, "showtime-fs-30")
            self.assertIsNone(self.receipt(run)["host_load"])
            rows = [{"t": 1, "cpu_some": 1.0}, {"t": 2, "cpu_some": 4.0}]
            (run / "host-load.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
            out = self.receipt(run)
            self.assertEqual(out["host_load"]["samples"], 2)
            self.assertEqual(out["host_load"]["cpu_some"], {"mean": 2.5, "max": 4.0})

    def test_kms_fields_are_kept_and_printed(self):
        import contextlib
        import io
        kms = {"verdict": "even", "frames": 10, "expected_frames": 10.0,
               "atomic_ioctl": {"main": "KMS thread", "calls": {"KMS thread": 9},
                                "interval_ms": {"count": 8, "mean": 20.0, "stdev": 1.25, "max": 30.0}},
               "ioctl_to_arm_ms": {"count": 9, "mean": 3.0, "stdev": 0.5, "p50": 3.0, "p95": 4.5, "max": 5.0},
               "pipe_update_ms": {"evasion": {"count": 9, "mean": 1.0, "stdev": 0.1, "max": 2.5},
                                  "ioctl_to_start": None}}
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs"
            runs.mkdir()
            self.make_run(runs, "h7-wlshm-fs-24")
            saved = sr.cadence.analyze, sr.wayland.report
            sr.cadence.analyze = lambda *a, **k: dict(kms)
            sr.wayland.report = lambda *a, **k: {"verdict": "even"}
            out = io.StringIO()
            try:
                with contextlib.redirect_stdout(out):
                    sr.main(["x", str(runs), str(Path(tmp) / "out.json")])
            finally:
                sr.cadence.analyze, sr.wayland.report = saved
            flips = json.loads((Path(tmp) / "out.json").read_text())["runs"][0]["flips"]
            self.assertEqual(flips["ioctl_to_arm_ms"]["p95"], 4.5)
            self.assertEqual(flips["pipe_update_ms"]["evasion"]["max"], 2.5)
            self.assertIn("ioctl sd=1.25 ioctl\u2192arm p95=4.5 evasion max=2.5", out.getvalue())

    def test_line_shows_none_without_kms_events(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs"
            runs.mkdir()
            self.make_run(runs, "showtime-fs-30")
            saved = sr.cadence.analyze, sr.wayland.report
            sr.cadence.analyze = lambda *a, **k: {"verdict": "even", "atomic_ioctl": None}
            sr.wayland.report = lambda *a, **k: {"verdict": "even"}
            out = io.StringIO()
            try:
                with contextlib.redirect_stdout(out):
                    sr.main(["x", str(runs), str(Path(tmp) / "out.json")])
            finally:
                sr.cadence.analyze, sr.wayland.report = saved
            self.assertIn("ioctl sd=None ioctl\u2192arm p95=None evasion max=None", out.getvalue())


    def test_client_keeps_gate_fields_and_tail_reaches_both_reports(self):
        import contextlib
        import io
        client = {"verdict": "even", "frames": 900, "expected_frames": 900.0,
                  "within_1ms_of_period": 0.9, "held_over_period_12pct": 0.01,
                  "collision_fraction": 0.02, "long_hold_times_s": [3.0],
                  "fixed_refresh_departures": 2, "fixed_refresh_departure_fraction": 0.0022,
                  "discarded": 1, "other_surfaces": {"9": 3}}
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs"
            runs.mkdir()
            self.make_run(runs, "gtkvideo-win-60000-1001")
            saved = sr.cadence.analyze, sr.wayland.report
            sr.cadence.analyze = lambda *a, **k: seen.append(("flips", k["tail_s"])) or {"verdict": "even"}
            sr.wayland.report = lambda *a, **k: seen.append(("client", k["tail_s"])) or dict(client)
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    sr.main(["x", str(runs), str(Path(tmp) / "out.json"), "--tail", "2.5"])
            finally:
                sr.cadence.analyze, sr.wayland.report = saved
            doc = json.loads((Path(tmp) / "out.json").read_text())
        self.assertEqual(seen, [("flips", 2.5), ("client", 2.5)])
        self.assertEqual(doc["tail_s"], 2.5)
        run = doc["runs"][0]
        self.assertEqual(run["rate"], "60000/1001")
        kept = run["client"]
        for key in ("within_1ms_of_period", "held_over_period_12pct", "collision_fraction",
                    "long_hold_times_s", "fixed_refresh_departures",
                    "fixed_refresh_departure_fraction", "discarded"):
            self.assertEqual(kept[key], client[key], key)
        self.assertNotIn("other_surfaces", kept)
        self.assertEqual(run["vrr"]["fraction_on"], 1.0)

    def test_tail_defaults_to_zero(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs"
            runs.mkdir()
            self.make_run(runs, "showtime-fs-24")
            saved = sr.cadence.analyze, sr.wayland.report
            sr.cadence.analyze = lambda *a, **k: {"verdict": "even"}
            sr.wayland.report = lambda *a, **k: {"verdict": "even"}
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    sr.main(["x", str(runs), str(Path(tmp) / "out.json")])
            finally:
                sr.cadence.analyze, sr.wayland.report = saved
            doc = json.loads((Path(tmp) / "out.json").read_text())
        self.assertEqual((doc["skip_s"], doc["window_s"], doc["tail_s"]), (6.0, 48.0, 0.0))

if __name__ == "__main__":
    unittest.main()
