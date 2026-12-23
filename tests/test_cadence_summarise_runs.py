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


def display_info(crtc=152, active="yes"):
    return {"i915_display_info": f'[CRTC:{crtc}:pipe A]:\n\tuapi: enable=yes, active={active}, '
                                 'mode="2560x1600": 240 1125275 0x48 0x9\n'}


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
        (run / "capture.json").write_text(json.dumps(
            {"before": display_info(), "vrr_samples": [[1.0, [152, 1]]]}))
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
            self.assertEqual(out["time_source"], "page-compositor surface")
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

class AnalysedWindowVrr(unittest.TestCase):
    """VRR over the analysed window, not the whole capture."""

    @staticmethod
    def timeline():
        # capture from 100.0 s, player presents from 102.0 s for 90 s, capture
        # ends 3.5 s after the player; VRR engages 0.3 s after the first frame
        samples = []
        t = 100.0
        while t <= 195.5:
            samples.append([round(t, 3), [152, 1 if 102.3 <= t <= 192.0 else 0], [153, 0]])
            t += 0.5
        return {"before": display_info(), "vrr_samples": samples}

    def run_receipt(self, clock_line, label="plurxargs-fs-24", windows=("--fs-window", "81")):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs"
            run = runs / label
            run.mkdir(parents=True)
            (run / "trace.txt").write_text("")
            (run / "capture.json").write_text(json.dumps(self.timeline()))
            (run / "wayland-debug.log").write_text(clock_line)
            seen = {}
            saved = sr.cadence.analyze, sr.wayland.report

            def client(*a, **k):
                seen["client_window"] = k["window_s"]
                return {"verdict": "even", "window_first_s": 108.0, "window_last_s": 189.0}
            sr.cadence.analyze = lambda *a, **k: {"verdict": "even", "window_first_s": 108.01,
                                                  "window_last_s": 188.99}
            sr.wayland.report = client
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    sr.main(["x", str(runs), str(Path(tmp) / "out.json"), *windows])
            finally:
                sr.cadence.analyze, sr.wayland.report = saved
            doc = json.loads((Path(tmp) / "out.json").read_text())
        return doc, seen

    def test_whole_capture_under_threshold_window_on(self):
        doc, seen = self.run_receipt("[1.000] wp_presentation#5.clock_id(1)\n")
        vrr = doc["runs"][0]["vrr"]
        self.assertLess(vrr["fraction_on"], 0.95)            # the old gate would fail
        self.assertEqual(vrr["window_fraction_on"], 1.0)
        self.assertEqual(vrr["window_source"], "client")
        self.assertEqual(vrr["window_samples"], 163)
        self.assertEqual(doc["runs"][0]["client"]["clock_id"], 1)
        self.assertEqual(seen["client_window"], 81.0)
        self.assertEqual(doc["runs"][0]["window_s"], 81.0)

    def test_crtc_id_comes_from_the_capture(self):
        capture = {"before": display_info(201),
                   "vrr_samples": [[1.0, [152, 0], [201, 1]], [2.0, [152, 0], [201, 1]]]}
        vrr = sr.vrr_summary(capture, window=(0.0, 3.0), window_source="client")
        self.assertEqual((vrr["crtc"], vrr["window_fraction_on"]), (201, 1.0))

    def test_unknown_crtc_is_not_reported_as_off(self):
        vrr = sr.vrr_summary({"vrr_samples": [[1.0, [152, 0]]]}, window=(0.0, 2.0))
        self.assertIsNone(vrr["crtc"])
        self.assertIsNone(vrr["fraction_on"])
        self.assertIsNone(vrr["window_fraction_on"])
        self.assertTrue(vrr["unknown"])

    def test_unreadable_samples_are_not_reported_as_off(self):
        def summary(*samples):
            return sr.vrr_summary({"before": display_info(), "vrr_samples": list(samples)},
                                  window=(0.0, 3.0))
        lost = summary([1.0, [152, 0]], [2.0])
        self.assertEqual((lost["unknown"], lost["window_fraction_on"]), (True, None))
        off = summary([1.0, [152, 0]], [2.0, [152, 0]])
        self.assertEqual((off["unknown"], off["window_fraction_on"]), (False, 0.0))

    def test_flips_window_without_monotonic_presentation_clock(self):
        doc, _ = self.run_receipt("")
        vrr = doc["runs"][0]["vrr"]
        self.assertEqual(vrr["window_source"], "flips")
        self.assertEqual(vrr["window_fraction_on"], 1.0)

    def test_window_per_mode(self):
        doc, seen = self.run_receipt("", label="showtime-win-24",
                                     windows=("--fs-window", "81", "--win-window", "36"))
        self.assertEqual(seen["client_window"], 36.0)
        self.assertEqual((doc["fs_window_s"], doc["win_window_s"], doc["window_s"]),
                         (81.0, 36.0, 48.0))


class FlipErrorPattern(unittest.TestCase):
    """run-one.sh keeps only page-flip failure reports in journal-flip.txt."""

    def pattern(self):
        import re
        text = (Path(__file__).resolve().parents[1] / "tools/cadence/run-one.sh").read_text()
        found = re.search(r"^FLIP_ERRORS='([^']+)'$", text, re.M)
        return re.compile(found[1], re.I)

    def test_failures_match_and_benign_atomic_lines_do_not(self):
        pattern = self.pattern()
        for line in ("gnome-shell[2011]: Page flip failed: drmModeAtomicCommit: Invalid argument",
                     "gnome-shell[2011]: Failed to post KMS update: drmModeAtomicCommit failed",
                     "kernel: [drm] *ERROR* [CRTC:152:pipe A] flip_done timed out"):
            self.assertTrue(pattern.search(line), line)
        for line in ("gnome-shell[2011]: Using atomic mode setting",
                     "kernel: atomic64_test: passed",
                     "systemd[1]: Started Atomic Clock sync"):
            self.assertFalse(pattern.search(line), line)

if __name__ == "__main__":
    unittest.main()
