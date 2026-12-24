"""Player-matrix gates: V, R (with periodicity), F, W and the overall verdict."""

import contextlib
import importlib.util
import io
import json
import os
from fractions import Fraction
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/cadence/matrix_gates.py"
SPEC = importlib.util.spec_from_file_location("matrix_gates", SCRIPT)
mg = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mg)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def run(label, rate="24/1", vrr=None, **client):
    mode = "fs" if "-fs-" in label else "win"
    span = 81.0 if mode == "fs" else 36.0
    base = {"frames": 936, "expected_frames": 936.0, "frame_deficit": 0.0, "span_s": span,
            "long_holds": 0, "long_hold_times_s": [], "discarded": 0, "off_median": 0,
            "within_1ms_of_period": 0.95, "held_over_period_12pct": 0.0,
            "collision_fraction": 0.0, "fixed_refresh_departures": 0,
            "fixed_refresh_departure_fraction": 0.0, "fixed_refresh_departures_ge1": 0,
            "fixed_refresh_departure_fraction_ge1": 0.0, "discarded_in_window": 0,
            "buffer_commit_interval_ms": {"median": 41.7, "stdev": 0.5, "min": 40.0, "max": 43.0}}
    base.update(client)
    if vrr is None:
        vrr = 1.0 if mode == "fs" else 0.0
    return {"label": label, "rate": rate, "client": base,
            "vrr": {"sequence": [], "fraction_on": vrr, "window_fraction_on": vrr},
            "lifecycle": {"verdict": "pass", "differences": []}, "validity": None,
            "playback_confirmed": True}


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
                            discarded=1, discarded_in_window=1), Fraction(24))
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

    def test_negative_deficit_counts_as_repeats(self):
        found = mg.gate_r(run("webkit-fs-24", frame_deficit=-3.0), Fraction(24))
        self.assertEqual((found["events"], found["verdict"]), (3, "fail"))

    def test_discards_in_window_preferred(self):
        found = mg.gate_r(run("webkit-fs-24", discarded=5, discarded_in_window=1), Fraction(24))
        self.assertEqual((found["events"], found["verdict"]), (1, "pass"))
        older = run("webkit-fs-24", discarded=2)
        del older["client"]["discarded_in_window"]
        self.assertEqual(mg.gate_r(older, Fraction(24))["events"], 2)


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
        self.assertEqual(mg.gate_v(run("x-fs-24"), "fs", 81)["verdict"], "pass")
        self.assertEqual(mg.gate_v(run("x-win-24", vrr=0.2), "win", 36)["vrr"], "fail")
        unchecked = run("x-win-24")
        unchecked["vrr"] = {"fraction_on": 0.0, "window_fraction_on": None}
        self.assertEqual(mg.gate_v(unchecked, "win", 36)["verdict"], "unchecked")
        unchecked["vrr"]["unknown"] = True   # sampled, but the state could not be read
        self.assertEqual(mg.gate_v(unchecked, "win", 36)["verdict"], "fail")
        whole_only = run("x-fs-24")
        whole_only["vrr"] = {"fraction_on": 1.0}      # whole-capture value is not gated
        self.assertEqual(mg.gate_v(whole_only, "fs", 81)["verdict"], "fail")
        life = run("x-fs-24")
        life["lifecycle"] = {"verdict": "fail"}
        self.assertEqual(mg.gate_v(life, "fs", 81)["verdict"], "fail")
        life["lifecycle"] = None
        self.assertEqual(mg.gate_v(life, "fs", 81)["verdict"], "unchecked")
        self.assertEqual(mg.gate_v(run("x-fs-24", frames=800), "fs", 81)["frames_gate"], "fail")
        invalid = run("x-fs-24")
        invalid["validity"] = {"valid": False}
        self.assertEqual(mg.gate_v(invalid, "fs", 81)["verdict"], "fail")

    def test_v_catches_stall_and_unconfirmed_playback(self):
        stalled = run("showtime-fs-24", span_s=60.0)        # stopped 21 s early
        self.assertEqual(mg.gate_v(stalled, "fs", 81)["span"], "fail")
        self.assertEqual(mg.gate_v(run("showtime-fs-24", span_s=73.0), "fs", 81)["span"], "pass")
        self.assertEqual(mg.gate_v(run("showtime-win-24"), "win", 81)["span"], "fail")
        unplayed = run("webkit-fs-24")
        unplayed["playback_confirmed"] = False
        self.assertEqual(mg.gate_v(unplayed, "fs", 81)["verdict"], "fail")
        del unplayed["playback_confirmed"]
        found = mg.gate_v(unplayed, "fs", 81)
        self.assertEqual((found["playback"], found["verdict"]), ("unchecked", "unchecked"))
        result = mg.evaluate(receipt(), receipt(run("showtime-fs-24", span_s=60.0)),
                             {"fs": 81.0, "win": 36.0})
        self.assertEqual(result["overall"], "not met")
        relaxed = mg.evaluate(receipt(), receipt(run("showtime-fs-24", span_s=60.0)),
                              {"fs": 60.0, "win": 36.0})
        self.assertEqual(relaxed["overall"], "met")

    def test_webkit_cells_name_their_time_source(self):
        result = mg.evaluate(receipt(), receipt(run("webkit-win-24"), run("showtime-win-24")))
        self.assertEqual(cell(result, "webkit-win-24")["time_source"], "page-compositor surface")
        self.assertNotIn("time_source", cell(result, "showtime-win-24"))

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
        self.assertEqual(showtime["unchecked_gates"], ["W", "W-regress"])
        self.assertEqual(showtime["gates"]["W"]["ge1"], "unchecked")
        self.assertIn("showtime-win-24", result["unchecked"])

    def test_w_one_refresh_departures_against_stock(self):
        stock = receipt(run("gtkvideo-win-25", rate="25/1",
                            fixed_refresh_departure_fraction_ge1=0.02))
        within = mg.evaluate(stock, receipt(run("gtkvideo-win-25", rate="25/1",
                                                fixed_refresh_departure_fraction_ge1=0.03)))
        self.assertEqual(cell(within, "gtkvideo-win-25")["gates"]["W"]["verdict"], "pass")
        over = mg.evaluate(stock, receipt(run("gtkvideo-win-25", rate="25/1",
                                              fixed_refresh_departure_fraction_ge1=0.031)))
        w = cell(over, "gtkvideo-win-25")["gates"]["W"]
        self.assertEqual((w["ge1"], w["ge2"], w["verdict"]), ("fail", "pass", "fail"))
        two = mg.evaluate(stock, receipt(run("gtkvideo-win-25", rate="25/1",
                                             fixed_refresh_departure_fraction=0.011,
                                             fixed_refresh_departure_fraction_ge1=0.02)))
        w = cell(two, "gtkvideo-win-25")["gates"]["W"]
        self.assertEqual((w["ge1"], w["ge2"], w["verdict"]), ("pass", "fail", "fail"))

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

    def test_expected_rates_catch_cells_absent_from_both_passes(self):
        cells = [run(f"{player}-{mode}-24") for player in mg.PROJECT_PLAYERS
                 for mode in ("fs", "win")]
        full, short = receipt(*cells), receipt(*cells[:-1])
        self.assertEqual(mg.evaluate(full, full, rates=["24"])["overall"], "met")
        self.assertEqual(mg.evaluate(short, short)["overall"], "met")      # unseen without rates
        result = mg.evaluate(short, short, rates=["24"])
        self.assertEqual(result["overall"], "not met")
        self.assertEqual(result["missing_project_cells"], ["webkit-win-24"])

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
            cand.write_text(json.dumps(receipt(run("plurxargs-fs-24", span_s=50.0))))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(mg.main(["x", str(stock), str(cand), str(out)]), 1)
                self.assertEqual(mg.main(["x", "--fs-window", "54", str(stock), str(cand),
                                          str(out)]), 0)
            self.assertEqual(json.loads(out.read_text())["intended_windows_s"],
                             {"fs": 54.0, "win": 36.0})
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(mg.main(["x", str(stock), str(cand), str(out), "--fs-window"]), 2)
                self.assertEqual(mg.main(["x", str(stock), str(cand), str(out),
                                          "--rates", "24000/1001"]), 2)
            cand.write_text(stock.read_text())
            with contextlib.redirect_stdout(io.StringIO()) as text:
                self.assertEqual(mg.main(["x", str(stock), str(cand), str(out),
                                          "--rates", "24"]), 1)
            self.assertIn("missing: gtkvideo-fs-24", text.getvalue())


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


class Window1bPreflight(unittest.TestCase):
    """One short run must engage VRR before the first measured cell starts."""

    # Stands in for run-one.sh: records the label, writes a capture.
    STUB = """#!/bin/sh
mkdir -p "runs/$1"
echo "$1" >> logs/labels.txt
printf '%s' "$STUB_CAPTURE" > "runs/$1/capture.json"
printf '{"player_rc": %s}' "$STUB_RC" > "runs/$1/run.json"
printf '{"verdict": "%s"}' "$STUB_LIFE" > "runs/$1/lifecycle.json"
[ "$1" = preflight-showtime-fs-24 ] && python3 tools/showtime_logs.py "runs/$1" "$STUB_OFFSET" "$STUB_SURFACE"
case "$*" in *showtime*) echo "$*" >> logs/showtime.txt ;; esac
exit 0
"""

    # 150 pictures, each with a page flip `offset` seconds from its presented time.
    SHOWTIME = """import sys
out, offset = sys.argv[1], float(sys.argv[2])
log = ["[0.1] wp_presentation#5.clock_id(1)"]
if sys.argv[3] == "sub":
    log.append("[0.1]  -> wl_subcompositor#3.get_subsurface(new id wl_subsurface#8, wl_surface#7, wl_surface#6)")
trace = []
for k in range(150):
    when = 100 + k / 24
    log += [f"[1.{k:03d}]  -> wl_surface#7.attach(wl_buffer#9, 0, 0)",
            f"[1.{k:03d}]  -> wp_presentation#5.feedback(wl_surface#7, new id wp_presentation_feedback#40)",
            f"[1.{k:03d}]  -> wl_surface#7.commit()",
            f"[1.{k:03d}] wp_presentation_feedback#40.presented(0, {int(when)}, {round((when % 1) * 1e9)}, 0, 0, {k}, 7)"]
    trace.append(f"  <idle>-0 [000] d.h.. {when + offset:.6f}: intel_crtc_flip_done: dev 0000:00:02.0, pipe A, frame={k}, scanline=0")
open(out + "/wayland-debug.log", "w").write("\\n".join(log))
open(out + "/trace.txt", "w").write("\\n".join(trace))
"""

    def run_script(self, on_s, rc=0, life="pass", offset=0.0001, shim=True,
                   surface="sub", started=True, **extra):
        info = ('[CRTC:201:pipe A]:\n\tuapi: enable=yes, active=yes, mode="2560x1600": 240\n')
        capture = json.dumps({"before": {"i915_display_info": info},
                              "vrr_samples": [[t / 2, [201, int(2 < t / 2 <= 2.5 + on_s)]]
                                              for t in range(32)]})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("tools", "bin", "fixtures/hdr10-standard"):
                (root / name).mkdir(parents=True)
            for name in ("window-1b.sh", "presentation_cadence.py", "serve_fixtures.py",
                         "parse_wayland_debug.py"):
                shutil.copy(ROOT / "tools/cadence" / name, root / "tools" / name)
            (root / "tools/stub.sh").write_text(self.STUB)
            (root / "tools/showtime_logs.py").write_text(self.SHOWTIME)
            if shim:
                (root / "tools/feedback_shim.so").touch()
            for command in ("sudo", "gdbus"):  # never touch the host from a test
                (root / "bin" / command).write_text("#!/bin/sh\necho '(true,)'\n")
                (root / "bin" / command).chmod(0o755)
            (root / "fixtures/hdr10-standard/cadence-hdr10-24-1920x1080-660s.mp4").touch()
            (root / "fixtures/page-24.html").touch()
            env = {"PATH": f"{root / 'bin'}:{os.environ.get('PATH', '')}", "HOME": tmp,
                   "RATES": "24", "GAP": "0", "RUN_ONE": "tools/stub.sh",
                   "STUB_CAPTURE": capture, "STUB_RC": str(rc), "STUB_LIFE": life,
                   "STUB_OFFSET": str(offset), "STUB_SURFACE": surface,
                   "PORT": str(free_port()), **extra}
            result = subprocess.run(["sh", str(root / "tools/window-1b.sh")], cwd=tmp, env=env,
                                    capture_output=True, text=True, timeout=60)
            if not shim or not started:
                return result, sorted(p.name for p in root.iterdir())
            labels = (root / "logs/labels.txt").read_text().split()
            seen = root / "logs/showtime.txt"
            self.showtime = seen.read_text().splitlines() if seen.exists() else []
            cells = sorted(p.name for p in (root / "runs").iterdir())
            kept = (root / "logs/window-1b-preflight/capture.json").exists()
        return result, labels, cells, kept

    def test_refuses_the_matrix(self):
        cases = {"did not keep VRR on": [dict(on_s=-1), dict(on_s=0), dict(on_s=3)],
                 "changed the display state": [dict(on_s=9, life="fail")],
                 "player or its capture failed": [dict(on_s=9, rc=1)]}
        for message, runs in cases.items():
            for arguments in runs:
                with self.subTest(arguments):
                    result, labels, cells, kept = self.run_script(**arguments)
                    self.assertEqual(result.returncode, 3, result.stderr)
                    self.assertIn(message, result.stdout)
                    self.assertEqual((labels, cells, kept), (["preflight-fs-24"], [], True))

    def test_runs_the_matrix_when_vrr_engages(self):
        result, labels, cells, kept = self.run_script(on_s=9)
        self.assertIn("WINDOW-1B-DONE", result.stdout)
        self.assertEqual(labels[0], "preflight-fs-24")
        self.assertNotIn("preflight-fs-24", cells)   # not a matrix cell
        self.assertEqual(len(cells), 11)             # h3, two h7, four players x two modes
        self.assertTrue(kept)

    def test_every_showtime_run_adds_feedback(self):
        self.run_script(on_s=9)
        self.assertEqual(len(self.showtime), 3)      # preflight, fullscreen, windowed
        for command in self.showtime:
            self.assertRegex(command, r" env LD_PRELOAD=\S+/tools/feedback_shim\.so showtime ")

    def test_refuses_when_added_feedback_does_not_match_the_flips(self):
        for case in (dict(offset=0.002), dict(surface="main")):
            with self.subTest(case):
                result, labels, cells, _ = self.run_script(on_s=9, **case)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertIn("does not match the page flips", result.stdout)
                self.assertEqual((labels, cells), (["preflight-fs-24", "preflight-showtime-fs-24"], []))

    def test_refuses_when_another_server_holds_the_port(self):
        with socket.socket() as holder:
            holder.bind(("127.0.0.1", 0))
            holder.listen()
            result, _ = self.run_script(on_s=9, started=False, PORT=str(holder.getsockname()[1]))
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("the fixture server exited", result.stdout)

    def test_refuses_without_the_shim_before_touching_anything(self):
        result, left = self.run_script(on_s=9, shim=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("feedback_shim.so", result.stdout)
        self.assertNotIn("logs", left)

    def test_webkit_cells_can_be_limited_and_software_runs_added(self):
        result, _, cells, _ = self.run_script(on_s=9, WEBKIT_CELLS="fs-24", WEBKIT_SW_RATES="24")
        self.assertIn("WINDOW-1B-DONE", result.stdout)
        self.assertIn("webkit-fs-24", cells)
        self.assertNotIn("webkit-win-24", cells)
        self.assertIn("h7-webkitsw-fs-24", cells)


class ServeFixtures(unittest.TestCase):
    def test_whole_file_and_byte_ranges(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "clip.mp4").write_bytes(bytes(range(100)))
            port = free_port()
            server = subprocess.Popen([sys.executable, str(ROOT / "tools/cadence/serve_fixtures.py"),
                                       tmp, str(port)], stderr=subprocess.DEVNULL)
            try:
                def get(value=None):
                    request = urllib.request.Request(f"http://127.0.0.1:{port}/clip.mp4",
                                                     headers={"Range": value} if value else {})
                    with urllib.request.urlopen(request, timeout=5) as reply:
                        return reply.status, reply.headers.get("Content-Range"), reply.read()
                for _ in range(50):
                    try:
                        whole = get()
                        break
                    except urllib.error.URLError:
                        time.sleep(0.1)
                self.assertEqual(whole, (200, None, bytes(range(100))))
                self.assertEqual(get("bytes=10-19"), (206, "bytes 10-19/100", bytes(range(10, 20))))
                self.assertEqual(get("bytes=90-"), (206, "bytes 90-99/100", bytes(range(90, 100))))
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    get("bytes=100-")
                self.assertEqual(caught.exception.code, 416)
                caught.exception.close()
            finally:
                server.terminate()
                server.wait()


if __name__ == "__main__":
    unittest.main()
