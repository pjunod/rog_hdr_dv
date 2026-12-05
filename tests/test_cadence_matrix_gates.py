"""Player-matrix gates: V, R (with periodicity), F, W and the overall verdict."""

import contextlib
import importlib.util
import io
import json
import os
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/cadence/matrix_gates.py"
SPEC = importlib.util.spec_from_file_location("matrix_gates", SCRIPT)
mg = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mg)


def run(label, rate="24/1", vrr=None, **client):
    mode = "fs" if "-fs-" in label else "win"
    base = {"frames": 936, "expected_frames": 936.0, "frame_deficit": 0.0,
            "long_holds": 0, "long_hold_times_s": [], "discarded": 0, "off_median": 0,
            "within_1ms_of_period": 0.95, "held_over_period_12pct": 0.0,
            "collision_fraction": 0.0, "fixed_refresh_departures": 0,
            "fixed_refresh_departure_fraction": 0.0,
            "buffer_commit_interval_ms": {"median": 41.7, "stdev": 0.5, "min": 40.0, "max": 43.0}}
    base.update(client)
    if vrr is None:
        vrr = 1.0 if mode == "fs" else 0.0
    return {"label": label, "rate": rate, "client": base,
            "vrr": {"sequence": [], "fraction_on": vrr},
            "lifecycle": {"verdict": "pass", "differences": []}, "validity": None}


def receipt(*runs):
    return {"schema": "cadence-baseline-v1", "skip_s": 6.0, "window_s": 48.0, "runs": list(runs)}


def cell(result, label):
    return next(c for c in result["cells"] if c["label"] == label)


class Beats(unittest.TestCase):
    def test_ntsc_and_panel_beats(self):
        self.assertEqual(mg.beats(Fraction(24000, 1001)), [41.7083])
        self.assertEqual(mg.beats(Fraction(30000, 1001)), [33.3667])
        self.assertEqual(mg.beats(Fraction(60000, 1001)), [16.6833])
        self.assertEqual(mg.beats(Fraction(25)), [1.0])
        self.assertEqual(mg.beats(Fraction(50)), [0.5])
        self.assertEqual(mg.beats(Fraction(24)), [])
        self.assertEqual(mg.beats(Fraction(30)), [])
        self.assertEqual(mg.beats(Fraction(60)), [])

    def test_periodic_spacings(self):
        self.assertTrue(mg.periodic([2.0, 43.0], [41.7083])[0])            # n = 1, within 10%
        self.assertTrue(mg.periodic([1.0, 80.0], [41.7083])[0])            # n = 2
        self.assertFalse(mg.periodic([1.0, 20.0], [41.7083])[0])
        self.assertFalse(mg.periodic([3.0], [1.0])[0])
        self.assertFalse(mg.periodic([1.0, 5.0], [])[0])


class RareEvents(unittest.TestCase):
    def test_one_event_per_started_thousand(self):
        ok = mg.gate_r(run("showtime-fs-24", long_holds=1, long_hold_times_s=[5.0]), Fraction(24))
        self.assertEqual((ok["verdict"], ok["events"], ok["allowed"]), ("pass", 1, 1))
        two = mg.gate_r(run("showtime-fs-24", long_holds=1, long_hold_times_s=[5.0],
                            discarded=1), Fraction(24))
        self.assertEqual((two["verdict"], two["events"]), ("fail", 2))
        big = mg.gate_r(run("showtime-fs-24", expected_frames=2400.0, frames=2400,
                            long_holds=2, long_hold_times_s=[5.0, 20.0], frame_deficit=0.6),
                        Fraction(24))
        self.assertEqual((big["allowed"], big["events"], big["verdict"]), (3, 3, "pass"))

    def test_periodic_holds_fail_within_budget(self):
        r = run("showtime-win-25", rate="25/1", expected_frames=3000.0, frames=3000,
                long_holds=2, long_hold_times_s=[10.0, 12.05])
        found = mg.gate_r(r, Fraction(25))
        self.assertLessEqual(found["events"], found["allowed"])
        self.assertTrue(found["periodic"])
        self.assertEqual(found["verdict"], "fail")

    def test_negative_deficit_does_not_count(self):
        found = mg.gate_r(run("webkit-fs-24", frame_deficit=-3.0), Fraction(24))
        self.assertEqual(found["events"], 0)


class CellGates(unittest.TestCase):
    def test_fs_gates(self):
        result = mg.evaluate(receipt(), receipt(
            run("plurxargs-fs-24"),
            run("gtkvideo-fs-25", rate="25/1", collision_fraction=0.06),
            run("showtime-fs-30", rate="30/1", collision_fraction=0.3),
            run("webkit-fs-24", within_1ms_of_period=0.6),
            run("h7-dmabuf-fs-24", held_over_period_12pct=0.03),
            run("h3-osd-fs-24", vrr=0.9)))
        self.assertEqual(cell(result, "plurxargs-fs-24")["verdict"], "pass")
        self.assertEqual(cell(result, "gtkvideo-fs-25")["failed_gates"], ["F"])
        self.assertEqual(cell(result, "gtkvideo-fs-25")["gates"]["F"]["G2"], "fail")
        showtime = cell(result, "showtime-fs-30")
        self.assertEqual(showtime["verdict"], "pass")       # G2 does not apply at 30
        self.assertEqual(showtime["gates"]["F"]["G2"], "not applicable")
        self.assertEqual(cell(result, "webkit-fs-24")["failed_gates"], ["F"])
        h7 = cell(result, "h7-dmabuf-fs-24")
        self.assertEqual((h7["class"], h7["verdict"]), ("diagnostic", "fail"))
        self.assertEqual(cell(result, "h3-osd-fs-24")["failed_gates"], ["V"])
        self.assertEqual(result["failing_project_cells"], ["gtkvideo-fs-25", "webkit-fs-24"])
        self.assertEqual(result["failing_diagnostic_cells"], ["h7-dmabuf-fs-24", "h3-osd-fs-24"])
        self.assertEqual(result["overall"], "not met")

    def test_v_gate_parts(self):
        self.assertEqual(mg.gate_v(run("x-win-24", vrr=0.2), "win")["vrr"], "fail")
        unchecked = run("x-win-24")
        unchecked["vrr"] = {"fraction_on": None}
        self.assertEqual(mg.gate_v(unchecked, "win")["verdict"], "unchecked")
        missing = run("x-fs-24")
        missing["vrr"] = {}
        self.assertEqual(mg.gate_v(missing, "fs")["verdict"], "fail")
        life = run("x-fs-24")
        life["lifecycle"] = {"verdict": "fail"}
        self.assertEqual(mg.gate_v(life, "fs")["verdict"], "fail")
        self.assertEqual(mg.gate_v(run("x-fs-24", frames=800), "fs")["frames_gate"], "fail")
        invalid = run("x-fs-24")
        invalid["validity"] = {"valid": False}
        self.assertEqual(mg.gate_v(invalid, "fs")["verdict"], "fail")

    def test_win_absolute_and_regression(self):
        stock = receipt(run("gtkvideo-win-60000-1001", rate="60000/1001", long_holds=0,
                            off_median=10, frames=2340, expected_frames=2340.0),
                        run("plurxargs-win-24", long_holds=0, off_median=0))
        cand = receipt(
            run("gtkvideo-win-60000-1001", rate="60000/1001", frames=2340, expected_frames=2340.0,
                long_holds=1, long_hold_times_s=[4.0], off_median=70,
                fixed_refresh_departures=3, fixed_refresh_departure_fraction=0.0013),
            run("plurxargs-win-24", fixed_refresh_departure_fraction=0.02),
            run("showtime-win-24"))
        result = mg.evaluate(stock, cand)
        gtk = cell(result, "gtkvideo-win-60000-1001")
        self.assertEqual(gtk["gates"]["W"]["verdict"], "pass")
        self.assertEqual(gtk["gates"]["W-regress"]["verdict"], "fail")   # off share up 0.026
        self.assertEqual(cell(result, "plurxargs-win-24")["failed_gates"], ["W"])
        showtime = cell(result, "showtime-win-24")
        self.assertEqual(showtime["verdict"], "pass")
        self.assertEqual(showtime["unchecked_gates"], ["W-regress"])
        self.assertIn("showtime-win-24", result["unchecked"])

    def test_met_only_without_failures_or_missing_cells(self):
        stock = receipt(run("plurxargs-fs-24"), run("plurxargs-win-24"), run("h7-wlshm-fs-24"))
        cand = receipt(run("plurxargs-fs-24"), run("plurxargs-win-24"),
                       run("h7-wlshm-fs-24", within_1ms_of_period=0.1))
        result = mg.evaluate(stock, cand)
        self.assertEqual(result["overall"], "met")          # diagnostic failures do not block
        self.assertEqual(result["failing_diagnostic_cells"], ["h7-wlshm-fs-24"])
        short = mg.evaluate(stock, receipt(run("plurxargs-fs-24")))
        self.assertEqual(short["overall"], "not met")
        self.assertEqual(short["missing_project_cells"], ["plurxargs-win-24"])
        self.assertEqual(mg.evaluate(receipt(), receipt())["overall"], "not met")

    def test_missing_client_fails(self):
        bare = run("webkit-fs-24")
        del bare["client"]
        result = mg.evaluate(receipt(), receipt(bare))
        self.assertEqual(cell(result, "webkit-fs-24")["verdict"], "fail")
        self.assertEqual(result["overall"], "not met")


class Attribution(unittest.TestCase):
    def test_commit_timing_decides(self):
        rate = Fraction(24)
        uneven = run("x-fs-24", buffer_commit_interval_ms={"median": 41.7, "stdev": 6.0,
                                                          "min": 20.0, "max": 90.0})
        self.assertEqual(mg.attribution(uneven, rate), "player-side")
        self.assertEqual(mg.attribution(run("x-fs-24"), rate), "compositor-side")
        middling = run("x-fs-24", buffer_commit_interval_ms={"median": 41.7, "stdev": 3.0,
                                                            "min": 35.0, "max": 55.0})
        self.assertEqual(mg.attribution(middling, rate), "unattributed")
        absent = run("x-fs-24")
        del absent["client"]["buffer_commit_interval_ms"]
        self.assertEqual(mg.attribution(absent, rate), "unattributed")

    def test_failing_cell_carries_attribution(self):
        result = mg.evaluate(receipt(), receipt(run("webkit-fs-24", within_1ms_of_period=0.1)))
        self.assertEqual(cell(result, "webkit-fs-24")["attribution"], "compositor-side")
        self.assertNotIn("attribution", cell(mg.evaluate(receipt(), receipt(run("webkit-fs-24"))),
                                             "webkit-fs-24"))


class Main(unittest.TestCase):
    def test_writes_output_and_exit_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            stock, cand, out = (Path(tmp) / n for n in ("s.json", "c.json", "o.json"))
            stock.write_text(json.dumps(receipt(run("plurxargs-fs-24"))))
            cand.write_text(json.dumps(receipt(run("plurxargs-fs-24"))))
            with contextlib.redirect_stdout(io.StringIO()) as text:
                self.assertEqual(mg.main(["x", str(stock), str(cand), str(out)]), 0)
            self.assertIn("overall: met", text.getvalue())
            self.assertEqual(json.loads(out.read_text())["overall"], "met")
            cand.write_text(json.dumps(receipt(run("plurxargs-fs-24", vrr=0.5))))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(mg.main(["x", str(stock), str(cand), str(out)]), 1)
            self.assertEqual(json.loads(out.read_text())["overall"], "not met")


class Window1bRates(unittest.TestCase):
    """window-1b.sh refuses N/D rates before touching anything."""

    def run_script(self, env):
        with tempfile.TemporaryDirectory() as tmp:
            tools = Path(tmp) / "tools"
            tools.mkdir()
            shutil.copy(ROOT / "tools/cadence/window-1b.sh", tools / "window-1b.sh")
            result = subprocess.run(["sh", str(tools / "window-1b.sh")], cwd=tmp,
                                    env={"PATH": os.environ.get("PATH", ""), **env},
                                    capture_output=True, text=True, timeout=30)
            return result, sorted(p.name for p in Path(tmp).iterdir())

    def test_slash_rate_refused(self):
        result, left = self.run_script({"RATES": "24 24000/1001"})
        self.assertEqual(result.returncode, 2)
        self.assertIn("N-D, not N/D", result.stdout)
        self.assertEqual(left, ["tools"])

    def test_unknown_h7_output_refused(self):
        result, _ = self.run_script({"H7_VOS": "wlshm gpu"})
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown H7_VOS entry: gpu", result.stdout)


if __name__ == "__main__":
    unittest.main()
