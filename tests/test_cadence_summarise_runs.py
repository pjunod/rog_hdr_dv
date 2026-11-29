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


if __name__ == "__main__":
    unittest.main()
