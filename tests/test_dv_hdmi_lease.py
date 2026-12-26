"""dv-hdmi-lease: lend a connector to a player and always give the desktop back.

Each run uses a real Unix socket, a fake compositor that speaks
wp_drm_lease_device_v1 and a file standing in for Mutter's DisplayConfig, and
runs the helper in its own process so it can be killed like the real one.
"""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/dv_hdmi"), str(Path(__file__).resolve().parent)]

import dv_hdmi_lease as lease  # noqa: E402
from dv_hdmi_fakes import FakeCompositor, FileDisplayConfig  # noqa: E402

LAUNCH = textwrap.dedent("""
    import sys
    sys.path[:0] = [{tools!r}, {tests!r}]
    import os, dv_hdmi_lease, dv_hdmi_fakes
    dv_hdmi_lease.WATCH_INTERVAL = 0.1
    # The watch process would run resets behind most tests' backs.
    program = [sys.executable, __file__] if "DV_TEST_WATCH" in os.environ else ["true"]
    sys.exit(dv_hdmi_lease.main(sys.argv[1:], display=dv_hdmi_fakes.FileDisplayConfig({state!r}), program=program))
""")

# The player stand-in: proves it holds the lease descriptor, then follows MODE.
CHILD = textwrap.dedent("""
    import os, signal, sys, time
    fd = int(sys.argv[1])
    os.fstat(fd)
    assert os.environ["DV_HDMI_LEASE_FD"] == sys.argv[1]
    with open(sys.argv[2], "w") as out:
        out.write("started %d" % os.getpid())
    mode = sys.argv[3]
    if mode.startswith("exit"):
        sys.exit(int(mode[4:]))
    if mode == "ignore-term":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(60)
""")

# The reset stand-in: proves it holds a lease descriptor and records what the
# fake Mutter state was while it ran.
RESET = textwrap.dedent("""
    import json, os, sys
    os.fstat(int(sys.argv[1]))
    with open(sys.argv[3], "a") as out:
        state = json.load(open(sys.argv[2]))
        out.write(json.dumps({"for_lease": state["for_lease"], "applied": len(state["applied"])}) + "\\n")
    if os.path.exists(sys.argv[3] + ".hang"):
        __import__("time").sleep(1.5)
    sys.exit(os.path.exists(sys.argv[3] + ".fail"))
""")

ORIGINAL = [[0, 0, 1.0, 0, True, [["eDP-1", "2560x1600@240"]]],
            [2560, 0, 1.0, 0, False, [["HDMI-A-1", "3840x2160@60"]]]]


def strip(layout):
    """A saved layout without each monitor's settings."""
    return [lm[:5] + [[[e[0], e[1]] for e in lm[5]]] for lm in layout]


class LeaseRunTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dvl")
        if len(os.path.join(self.dir, "run", "wayland-t")) > 100:
            self.skipTest("TMPDIR is too long for a Unix socket path")
        self.runtime = os.path.join(self.dir, "run")
        os.mkdir(self.runtime, 0o700)
        self.state = os.path.join(self.dir, "mutter.json")
        self.display = FileDisplayConfig.create(
            self.state, {"eDP-1": ["2560x1600@240", "1920x1200@60"],
                         "HDMI-A-1": ["3840x2160@60", "1920x1080@60"]},
            [[0, 0, True, ["eDP-1"]], [2560, 0, False, ["HDMI-A-1"]]])
        self.compositor = FakeCompositor(os.path.join(self.runtime, "wayland-t"), self.display)
        self.marker = os.path.join(self.dir, "child")
        self.child = os.path.join(self.dir, "child.py")
        Path(self.child).write_text(CHILD)
        self.launch = os.path.join(self.dir, "launch.py")
        Path(self.launch).write_text(LAUNCH.format(tools=str(ROOT / "tools/dv_hdmi"),
                                                   tests=str(Path(__file__).resolve().parent),
                                                   state=self.state))
        self.env = dict(os.environ, XDG_RUNTIME_DIR=self.runtime,
                        XDG_STATE_HOME=os.path.join(self.dir, "state"), WAYLAND_DISPLAY="wayland-t")

    def tearDown(self):
        self.compositor.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def helper(self, *args):
        return subprocess.Popen([sys.executable, self.launch, *args], env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def start(self, mode, connector="HDMI-A-1"):
        return self.helper("run", "--connector", connector, "--", sys.executable, self.child,
                           "{lease_fd}", self.marker, mode)

    def wait_started(self, proc):
        deadline = time.monotonic() + 10
        while not os.path.exists(self.marker) or not Path(self.marker).read_text():
            if proc.poll() is not None or time.monotonic() > deadline:
                self.fail(f"the command did not start: {proc.communicate()}")
            time.sleep(0.05)
        return int(Path(self.marker).read_text().split()[1])

    def saved(self):
        return os.path.join(self.runtime, "dv-hdmi", "restore.json")

    def assert_restored(self, layout=ORIGINAL):
        state = self.display.read()
        self.assertEqual(state["layout"], layout)
        self.assertEqual(state["for_lease"], [])
        self.assertFalse(os.path.exists(self.saved()))
        self.assertEqual(self.owed(), {})

    def owed(self):
        path = Path(self.dir, "state", "dv-hdmi", "resets.json")
        return json.loads(path.read_text())["resets"] if path.exists() else {}

    def assert_leased_while_running(self):
        state = self.display.read()
        self.assertEqual(state["for_lease"], ["HDMI-A-1"])
        self.assertEqual(state["layout"], [ORIGINAL[0]])
        record = json.loads(Path(self.saved()).read_text())
        self.assertEqual(strip(record["layout"]), ORIGINAL)
        self.assertEqual(record["connector"], "HDMI-A-1")

    def test_normal_exit_restores_and_returns_the_status(self):
        proc = self.start("exit3")
        out, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 3, err)
        self.assertEqual(self.compositor.granted, ["HDMI-A-1"])
        self.assertEqual(self.display.read()["applied"][0]["for_lease"], ["HDMI-A-1"])
        self.assert_restored()
        self.assertIn("HDMI-A-1", self.compositor.ended)

    def test_the_player_killed_restores(self):
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        self.assert_leased_while_running()
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 128 + signal.SIGKILL)
        self.assert_restored()

    def test_the_helper_killed_leaves_a_saved_configuration_the_next_start_restores(self):
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        self.kill_helper(proc, pid)
        self.assertTrue(os.path.exists(self.saved()))
        self.assertEqual(self.display.read()["for_lease"], ["HDMI-A-1"])
        restore = self.helper("restore")
        restore.communicate(timeout=10)
        self.assertEqual(restore.returncode, 0)
        self.assert_restored()

    def test_a_run_after_a_killed_helper_restores_first(self):
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        self.kill_helper(proc, pid)
        os.unlink(self.marker)
        proc = self.start("exit0")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        # The second run saved the restored desktop, not the leased one.
        self.assert_restored()
        self.assertEqual(self.display.read()["applied"][-2]["layout"], [ORIGINAL[0]])

    def test_the_compositor_ending_the_lease_stops_the_player_and_restores(self):
        proc = self.start("sleep")
        self.wait_started(proc)
        self.compositor.finish("HDMI-A-1")   # a VT switch
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 128 + signal.SIGTERM, err)
        self.assertIn("ended the lease", err)
        self.assert_restored()

    def test_an_unplugged_television_keeps_the_compositors_configuration(self):
        proc = self.start("sleep")
        self.wait_started(proc)
        self.display.unplug("HDMI-A-1")  # Mutter applies its own configuration
        self.compositor.finish("HDMI-A-1")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 128 + signal.SIGTERM, err)
        self.assert_restored([ORIGINAL[0]])

    def test_a_player_that_ignores_sigterm_is_killed(self):
        proc = self.start("ignore-term")
        self.wait_started(proc)
        self.compositor.finish("HDMI-A-1")
        proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 128 + signal.SIGKILL)
        self.assert_restored()

    def test_sigterm_to_the_helper_stops_the_player_and_restores(self):
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        proc.send_signal(signal.SIGTERM)
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 128 + signal.SIGTERM, err)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assert_restored()

    def test_a_refused_lease_restores_without_starting_the_player(self):
        self.compositor.refuse = True
        proc = self.start("exit0")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, lease.EX_UNAVAILABLE)
        self.assertIn("refused", err)
        self.assertFalse(os.path.exists(self.marker))
        self.assert_restored()

    def test_an_unknown_connector_changes_nothing(self):
        proc = self.start("exit0", connector="DP-3")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, lease.EX_UNAVAILABLE)
        self.assertIn("DP-3 is not connected", err)
        self.assertEqual(self.display.read()["applied"], [])
        self.assertFalse(os.path.exists(self.saved()))

    def test_the_only_desktop_monitor_is_not_lent(self):
        self.display.unplug("eDP-1")
        proc = self.start("exit0")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, lease.EX_UNAVAILABLE)
        self.assertIn("only desktop monitor", err)
        self.assertEqual(self.display.read()["applied"], [])

    def test_a_failed_restore_keeps_the_saved_configuration(self):
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        state = self.display.read()
        state["fail_apply"] = True
        self.display.write(state)
        os.kill(pid, signal.SIGKILL)
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, lease.EX_TEMPFAIL)
        self.assertIn("restore failed", err)
        self.assertTrue(os.path.exists(self.saved()))
        state = self.display.read()
        state["fail_apply"] = False
        self.display.write(state)
        restore = self.helper("restore")
        restore.communicate(timeout=10)
        self.assertEqual(restore.returncode, 0)
        self.assert_restored()

    def test_a_second_run_waits_for_nobody(self):
        first = self.start("sleep")
        pid = self.wait_started(first)
        second = self.helper("run", "--connector", "HDMI-A-1", "--", "true")
        _, err = second.communicate(timeout=10)
        self.assertEqual(second.returncode, lease.EX_UNAVAILABLE)
        self.assertIn("another run", err)
        # restore leaves a live run's saved configuration alone
        restore = self.helper("restore")
        restore.communicate(timeout=10)
        self.assertTrue(os.path.exists(self.saved()))
        os.kill(pid, signal.SIGKILL)
        first.communicate(timeout=20)
        self.assert_restored()

    def reset(self, monitors, layout, settings=None):
        self.display = FileDisplayConfig.create(self.state, monitors, layout, settings)
        self.compositor.display = self.display

    def test_monitor_settings_survive_the_lease_and_the_restore(self):
        hdr = {"eDP-1": {"color-mode": 1, "rgb-range": 2, "underscanning": True},
               "HDMI-A-1": {"color-mode": 1}}
        self.reset({"eDP-1": ["2560x1600@240"], "HDMI-A-1": ["3840x2160@60"]},
                   [[0, 0, True, ["eDP-1"]], [2560, 0, False, ["HDMI-A-1"]]], hdr)
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        self.assertEqual(self.display.read()["monitors"]["eDP-1"]["settings"], hdr["eDP-1"])
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=20)
        monitors = self.display.read()["monitors"]
        self.assertEqual(monitors["eDP-1"]["settings"], hdr["eDP-1"])
        self.assertEqual(monitors["HDMI-A-1"]["settings"],
                         {"color-mode": 1, "rgb-range": 0, "underscanning": False})
        self.assert_restored()

    def test_a_television_left_of_the_laptop_shifts_the_desktop_to_the_origin(self):
        original = [[0, 0, 1.0, 0, False, [["HDMI-A-1", "3840x2160@60"]]],
                    [3840, 0, 1.0, 0, True, [["eDP-1", "2560x1600@240"]]]]
        self.reset({"eDP-1": ["2560x1600@240"], "HDMI-A-1": ["3840x2160@60"]},
                   [[0, 0, False, ["HDMI-A-1"]], [3840, 0, True, ["eDP-1"]]])
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        self.assertEqual(self.display.read()["layout"], [[0, 0, 1.0, 0, True, [["eDP-1", "2560x1600@240"]]]])
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=20)
        self.assert_restored(original)

    def test_a_television_between_monitors_is_refused_without_changes(self):
        self.reset({"DP-1": ["2560x1440@60"], "HDMI-A-1": ["3840x2160@60"], "eDP-1": ["2560x1600@240"]},
                   [[0, 0, False, ["DP-1"]], [2560, 0, False, ["HDMI-A-1"]], [6400, 0, True, ["eDP-1"]]])
        proc = self.start("exit0")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, lease.EX_UNAVAILABLE)
        self.assertIn("do not touch", err)
        self.assertEqual(self.display.read()["applied"], [])
        self.assertFalse(os.path.exists(self.saved()))

    def test_a_configuration_changed_during_the_lease_is_kept(self):
        proc = self.start("sleep")
        self.wait_started(proc)
        # The user mirrors the desktop onto the television in Settings; Mutter
        # applies it and revokes the lease.
        state = self.display.read()
        mirrored = [[0, 0, 1.0, 0, True, [["eDP-1", "1920x1200@60"]]]]
        state["layout"], state["for_lease"] = mirrored, []
        state["serial"] += 1
        self.display.write(state)
        self.compositor.finish("HDMI-A-1")
        _, err = proc.communicate(timeout=20)
        self.assertIn("keeping the new one", err)
        self.assert_restored(mirrored)

    def test_a_lease_revoked_with_its_grant_stops_the_player(self):
        self.compositor.revoke_at_once = True
        proc = self.start("sleep")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 128 + signal.SIGTERM, err)
        self.assertIn("ended the lease", err)
        self.assert_restored()

    @unittest.skipUnless(sys.platform.startswith("linux"), "PR_SET_PDEATHSIG is Linux-only")
    def test_the_player_stops_when_the_helper_dies(self):
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        proc.kill()
        proc.wait(timeout=10)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            os.kill(pid, signal.SIGKILL)
            self.fail("the player outlived the helper")
        proc.communicate(timeout=10)
        self.assertTrue(os.path.exists(self.saved()))

    def kill_helper(self, proc, pid):
        """SIGKILL the helper, then its orphaned player, which holds the
        helper's pipes; on Linux the player has already stopped with it."""
        proc.kill()
        proc.wait(timeout=10)
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate(timeout=10)

    def reset_args(self):
        script = os.path.join(self.dir, "reset.py")
        Path(script).write_text(RESET)
        self.reset_log = os.path.join(self.dir, "reset.log")
        return ["--reset-command", f"{sys.executable} {script} {{lease_fd}} {self.state} {self.reset_log}"]

    def resets(self):
        if not os.path.exists(self.reset_log):
            return []
        return [json.loads(line) for line in Path(self.reset_log).read_text().splitlines()]

    def test_the_reset_command_runs_on_a_second_lease_before_the_restore(self):
        proc = self.helper("run", "--connector", "HDMI-A-1", *self.reset_args(), "--",
                           sys.executable, self.child, "{lease_fd}", self.marker, "exit0")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        # Still the lease configuration (one apply) when the reset ran.
        self.assertEqual(self.resets(), [{"for_lease": ["HDMI-A-1"], "applied": 1}])
        self.assertEqual(self.compositor.granted, ["HDMI-A-1", "HDMI-A-1"])
        self.assert_restored()

    def test_a_stale_restore_runs_the_reset_command(self):
        proc = self.helper("run", "--connector", "HDMI-A-1", *self.reset_args(), "--",
                           sys.executable, self.child, "{lease_fd}", self.marker, "sleep")
        pid = self.wait_started(proc)
        self.kill_helper(proc, pid)
        self.assertEqual(self.resets(), [])
        restore = self.helper("restore")
        _, err = restore.communicate(timeout=20)
        self.assertEqual(restore.returncode, 0, err)
        self.assertEqual(self.resets(), [{"for_lease": ["HDMI-A-1"], "applied": 1}])
        self.assert_restored()

    def play_with_reset(self):
        proc = self.helper("run", "--connector", "HDMI-A-1", *self.reset_args(), "--",
                           sys.executable, self.child, "{lease_fd}", self.marker, "sleep")
        return proc, self.wait_started(proc)

    def restore(self):
        proc = self.helper("restore")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        return err

    def pending(self):
        """The reset still owed; the desktop itself is settled."""
        self.assertFalse(os.path.exists(self.saved()))
        self.assertEqual(self.display.read()["for_lease"], [])
        return self.owed()["HDMI-A-1"]

    def fail_resets(self, how=".fail"):
        self.reset_args()
        Path(self.reset_log + how).write_text("")

    def until(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out")
            time.sleep(0.05)

    def test_a_television_unplugged_while_playing_is_reset_when_it_returns(self):
        proc, _pid = self.play_with_reset()
        television = self.display.read()["monitors"]["HDMI-A-1"]
        self.display.unplug("HDMI-A-1")
        self.compositor.finish("HDMI-A-1")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(self.resets(), [])
        self.assertEqual(self.pending()["failed"], 0)
        status = self.helper("status")
        report = json.loads(status.communicate(timeout=10)[0])
        self.assertEqual((report["saved_configuration"], report["resets_pending"]), (False, ["HDMI-A-1"]))
        # Still away: nothing is applied, and the reset stays owed.
        applied = len(self.display.read()["applied"])
        self.assertIn("not connected", self.restore())
        self.assertEqual(len(self.display.read()["applied"]), applied)
        # Back, and placed left of the laptop by the user since.
        state = self.display.read()
        state["monitors"]["HDMI-A-1"] = television
        today = [[0, 0, 1.0, 0, False, [["HDMI-A-1", "3840x2160@60"]]],
                 [3840, 0, 1.0, 0, True, [["eDP-1", "2560x1600@240"]]]]
        state["layout"] = today
        state["serial"] += 1
        self.display.write(state)
        self.restore()
        self.assertEqual([r["for_lease"] for r in self.resets()], [["HDMI-A-1"]])
        self.assert_restored(today)

    def test_a_configuration_changed_while_playing_is_reset_and_kept(self):
        proc, _pid = self.play_with_reset()
        state = self.display.read()
        today = [[0, 0, 1.0, 0, False, [["HDMI-A-1", "3840x2160@60"]]],
                 [3840, 0, 1.0, 0, True, [["eDP-1", "2560x1600@240"]]]]
        state["layout"], state["for_lease"] = today, []
        state["serial"] += 1
        self.display.write(state)
        self.compositor.finish("HDMI-A-1")
        _, err = proc.communicate(timeout=20)
        self.assertIn("keeping the new one", err)
        self.assertEqual([r["for_lease"] for r in self.resets()], [["HDMI-A-1"]])
        self.assert_restored(today)

    def test_a_reset_that_fails_restores_the_desktop_and_is_tried_again(self):
        self.reset_args()
        Path(self.reset_log + ".fail").write_text("")
        proc, pid = self.play_with_reset()
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=20)
        self.assertEqual(self.display.read()["layout"], ORIGINAL)
        self.pending()
        os.unlink(self.reset_log + ".fail")
        self.restore()
        self.assertEqual(len(self.resets()), 2)
        self.assert_restored()

    def test_a_reset_that_keeps_failing_is_given_up_after_three_tries(self):
        self.reset_args()
        Path(self.reset_log + ".fail").write_text("")
        proc, pid = self.play_with_reset()
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=20)
        self.restore()
        self.pending()
        self.assertIn("giving up", self.restore())
        self.assertEqual(len(self.resets()), 3)
        self.assert_restored()
        self.restore()
        self.assertEqual(len(self.resets()), 3)

    def test_a_display_that_cannot_be_lent_keeps_the_reset_and_the_desktop(self):
        proc, _pid = self.play_with_reset()
        state = self.display.read()
        # The laptop's own screen was turned off: the television is all there is.
        only = [[0, 0, 1.0, 0, True, [["HDMI-A-1", "3840x2160@60"]]]]
        state["layout"], state["for_lease"] = only, []
        state["serial"] += 1
        self.display.write(state)
        self.compositor.finish("HDMI-A-1")
        _, err = proc.communicate(timeout=20)
        self.assertIn("the reset of HDMI-A-1 waits", err)
        self.assertEqual(self.display.read()["layout"], only)
        self.assertEqual(self.resets(), [])
        self.pending()

    def test_a_run_that_changes_nothing_keeps_a_reset_still_owed(self):
        self.reset_args()
        Path(self.reset_log + ".fail").write_text("")
        proc, pid = self.play_with_reset()
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=20)
        owed = self.pending()
        self.set_state(fail_apply=True)
        proc = self.start("exit0")
        proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, lease.EX_UNAVAILABLE)
        self.assertEqual(self.pending(), owed)

    def set_state(self, **values):
        state = self.display.read()
        state.update(values)
        self.display.write(state)

    def unplugged_with_a_reset_owed(self):
        """Play, pull the cable; the television's fake, to plug back in."""
        proc, _pid = self.play_with_reset()
        television = self.display.read()["monitors"]["HDMI-A-1"]
        self.display.unplug("HDMI-A-1")
        self.compositor.finish("HDMI-A-1")
        proc.communicate(timeout=20)
        self.pending()
        return television

    def plug_in(self, television):
        state = self.display.read()
        state["monitors"]["HDMI-A-1"] = television
        self.set_state(monitors=state["monitors"], layout=ORIGINAL, serial=state["serial"] + 1)

    def test_a_run_on_another_connector_keeps_the_reset_owed_to_the_first(self):
        self.reset({"eDP-1": ["2560x1600@240"], "HDMI-A-1": ["3840x2160@60"], "DP-1": ["1920x1080@60"]},
                   [[0, 0, True, ["eDP-1"]], [2560, 0, False, ["HDMI-A-1"]], [0, 1600, False, ["DP-1"]]])
        self.unplugged_with_a_reset_owed()
        proc = self.helper("run", "--connector", "DP-1", *self.reset_args(), "--", "true")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual([r["for_lease"] for r in self.resets()], [["DP-1"]])
        self.assertEqual(list(self.owed()), ["HDMI-A-1"])

    def test_a_signal_while_a_reset_has_the_television_waits_for_the_desktop(self):
        for action in (["restore"], ["run", "--connector", "HDMI-A-1", "--", "true"]):
            with self.subTest(action=action[0]):
                self.tearDown()
                self.setUp()
                self.plug_in(self.unplugged_with_a_reset_owed())
                self.fail_resets(".hang")
                proc = self.helper(*action)
                self.until(lambda: self.resets())
                self.assertEqual(self.display.read()["for_lease"], ["HDMI-A-1"])
                proc.terminate()
                proc.communicate(timeout=20)
                self.assert_restored()

    def test_a_signal_while_the_lease_configuration_is_applied_restores_it(self):
        self.set_state(slow_apply=1)
        proc = self.start("sleep")
        self.until(lambda: self.display.read()["for_lease"])
        proc.terminate()
        proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 128 + signal.SIGTERM)
        self.assertFalse(os.path.exists(self.marker))
        self.assert_restored()

    def test_a_configuration_applied_without_an_answer_is_still_put_back(self):
        self.set_state(answer_lost=True)
        proc = self.start("exit3")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 3, err)
        self.assert_restored()
        os.unlink(self.marker)

        self.plug_in(self.unplugged_with_a_reset_owed())
        self.set_state(answer_lost=True)
        self.restore()
        self.assertEqual(len(self.resets()), 1)
        self.assert_restored()

    def test_a_dropped_configuration_does_not_drop_the_reset(self):
        self.fail_resets()
        proc, pid = self.play_with_reset()
        self.set_state(fail_apply=True)
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=20)
        os.unlink(self.reset_log + ".fail")
        # The reset now succeeds on its own, whatever becomes of the layout.
        self.helper("restore").communicate(timeout=20)
        self.assertEqual(self.owed(), {})

        self.set_state(fail_apply=False)
        self.reset({"eDP-1": ["2560x1600@240"], "HDMI-A-1": ["3840x2160@60"]},
                   [[0, 0, True, ["eDP-1"]], [2560, 0, False, ["HDMI-A-1"]]])
        os.unlink(self.saved())
        os.unlink(self.marker)
        proc, pid = self.play_with_reset()
        self.compositor.refuse = True  # no lease, so no reset, and no restore either
        self.set_state(fail_apply=True)
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=20)
        record = json.loads(Path(self.saved()).read_text())
        record["failures"] = lease.RESTORE_ATTEMPTS - 1
        Path(self.saved()).write_text(json.dumps(record))
        self.helper("restore").communicate(timeout=20)
        self.assertFalse(os.path.exists(self.saved()))
        # The refused leases do not count: only the play's own failed command does.
        self.assertEqual(self.owed()["HDMI-A-1"]["failed"], 0)

    def test_a_compositor_that_denies_the_lease_state_is_tried_once(self):
        self.plug_in(self.unplugged_with_a_reset_owed())
        before = len(self.display.read()["applied"])
        self.set_state(hide_lease=True)
        self.restore()
        self.assertEqual(len(self.display.read()["applied"]), before + 1)

    def test_failed_resets_are_counted_across_runs(self):
        self.fail_resets()
        for _ in range(2):  # each run tries what is owed, then its own
            proc = self.helper("run", "--connector", "HDMI-A-1", *self.reset_args(), "--", "true")
            _, err = proc.communicate(timeout=20)
        self.assertIn("giving up", err)
        self.assertEqual(len(self.resets()), 3)
        self.assert_restored()

    def test_the_watch_resets_a_television_that_comes_back(self):
        self.env["DV_TEST_WATCH"] = "1"
        television = self.unplugged_with_a_reset_owed()
        time.sleep(0.5)
        self.assertEqual(self.resets(), [])
        self.plug_in(television)
        self.until(lambda: not self.owed() and not self.display.read()["for_lease"])
        self.until(lambda: not os.path.exists(self.saved()))
        self.assertEqual(len(self.resets()), 1)
        self.assert_restored()

    def test_the_watch_outlasts_a_compositor_that_refuses_everything(self):
        # As during a VT switch: neither the lease nor the configuration.
        self.env["DV_TEST_WATCH"] = "1"
        proc, pid = self.play_with_reset()
        self.compositor.refuse = True
        self.set_state(fail_apply=True)
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=20)
        time.sleep(3)  # well past three of its attempts
        self.assertTrue(os.path.exists(self.saved()))
        self.assertEqual(self.owed()["HDMI-A-1"]["failed"], 0)
        self.compositor.refuse = False
        self.set_state(fail_apply=False)
        self.until(lambda: not self.owed() and not os.path.exists(self.saved()))
        self.assertEqual(len(self.resets()), 1)
        self.assert_restored()

    def test_an_unwritable_reset_record_does_not_hold_up_the_desktop(self):
        proc, pid = self.play_with_reset()
        directory = os.path.join(self.dir, "state", "dv-hdmi")
        os.chmod(directory, 0o500)
        try:
            os.kill(pid, signal.SIGKILL)
            proc.communicate(timeout=20)
        finally:
            os.chmod(directory, 0o700)
        self.assertEqual(self.display.read()["layout"], ORIGINAL)
        self.assertEqual(len(self.resets()), 1)  # the reset ran all the same

    def test_a_watch_that_cannot_record_its_reset_stops(self):
        self.plug_in(self.unplugged_with_a_reset_owed())
        directory = os.path.join(self.dir, "state", "dv-hdmi")
        os.chmod(directory, 0o500)
        try:
            watch = self.helper("watch")
            watch.communicate(timeout=20)
        finally:
            os.chmod(directory, 0o700)
        self.assertEqual(watch.returncode, 0)
        self.assertEqual(len(self.resets()), 1)
        self.assertEqual(self.display.read()["layout"], ORIGINAL)

    def test_a_reset_record_of_the_wrong_shape_is_ignored(self):
        path = Path(self.dir, "state", "dv-hdmi", "resets.json")
        path.parent.mkdir(parents=True)
        for text in ("null", "{}", '{"boot": "", "resets": {"HDMI-A-1": 3}}', "{"):
            with self.subTest(text=text):
                path.write_text(text)
                self.assertEqual(self.restore(), "")

    def test_an_unparsable_reset_command_lends_nothing(self):
        proc = self.helper("run", "--connector", "HDMI-A-1", "--reset-command", "x 'y", "--", "true")
        proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, lease.EX_USAGE)
        self.assertEqual(self.display.read()["applied"], [])

    def test_a_television_already_lent_without_a_record_is_left_alone(self):
        self.set_state(for_lease=["HDMI-A-1"], layout=[ORIGINAL[0]])
        proc = self.start("exit0")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, lease.EX_UNAVAILABLE)
        self.assertIn("already lent", err)
        self.assertEqual(self.display.read()["applied"], [])

    def test_a_run_waits_for_the_watch_to_finish_its_reset(self):
        television = self.unplugged_with_a_reset_owed()
        self.fail_resets(".hang")
        watch = self.helper("watch")
        os.unlink(self.marker)
        self.plug_in(television)
        self.until(self.resets)
        proc = self.start("exit5")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 5, err)
        watch.communicate(timeout=20)
        self.assert_restored()

    def test_a_stopped_watch_keeps_the_reset(self):
        self.unplugged_with_a_reset_owed()
        proc = self.helper("watch")
        time.sleep(0.7)
        self.assertIsNone(proc.poll())
        second = self.helper("watch")  # one is enough
        second.communicate(timeout=10)
        self.assertEqual(second.returncode, 0)
        proc.terminate()
        proc.communicate(timeout=10)
        self.pending()

    def test_a_reset_from_before_a_restart_is_forgotten(self):
        self.unplugged_with_a_reset_owed()
        path = Path(self.dir, "state", "dv-hdmi", "resets.json")
        path.write_text(json.dumps(dict(json.loads(path.read_text()), boot="another")))
        self.assertEqual(self.restore(), "")

    def test_the_kernels_connector_name_finds_the_desktops(self):
        # GNOME calls the kernel's HDMI-A-1 HDMI-1.
        self.reset({"eDP-1": ["2560x1600@240"], "HDMI-1": ["3840x2160@60"]},
                   [[0, 0, True, ["eDP-1"]], [2560, 0, False, ["HDMI-1"]]])
        for name in ("HDMI-A-1", "HDMI-1"):
            proc = self.start("exit0", connector=name)
            _, err = proc.communicate(timeout=20)
            self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(self.compositor.granted, ["HDMI-1", "HDMI-1"])

    def test_lending_a_middle_monitor_that_splits_the_desktop_is_refused(self):
        row = ["DP-1", "DP-2", "HDMI-A-1", "DP-3", "eDP-1"]
        self.reset({c: ["1920x1080@60"] for c in row},
                   [[1920 * i, 0, c == "eDP-1", [c]] for i, c in enumerate(row)])
        proc = self.start("exit0")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, lease.EX_UNAVAILABLE)
        self.assertIn("do not touch", err)
        self.assertEqual(self.display.read()["applied"], [])

    def test_restore_uses_the_saved_mode_not_the_preferred_one(self):
        # The television ran 1920x1080 left of the laptop; its preferred mode is
        # 4K, and while leased it reports no current mode.
        self.reset({"HDMI-A-1": ["3840x2160@60", "1920x1080@60"], "eDP-1": ["2560x1600@240"]},
                   [[0, 0, False, ["HDMI-A-1"]], [3840, 0, True, ["eDP-1"]]])
        state = self.display.read()
        state["monitors"]["HDMI-A-1"]["current"] = "1920x1080@60"
        state["layout"] = [[0, 0, 1.0, 0, False, [["HDMI-A-1", "1920x1080@60"]]],
                           [1920, 0, 1.0, 0, True, [["eDP-1", "2560x1600@240"]]]]
        self.display.write(state)
        original = state["layout"]
        proc = self.start("exit0")
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assert_restored(original)

    def test_a_restore_mutter_keeps_refusing_is_dropped_after_three_tries(self):
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        state = self.display.read()
        state["fail_apply"] = True
        self.display.write(state)
        os.kill(pid, signal.SIGKILL)
        proc.communicate(timeout=20)
        for expected in (lease.EX_TEMPFAIL, 0):
            restore = self.helper("restore")
            restore.communicate(timeout=10)
        self.assertEqual(restore.returncode, lease.EX_TEMPFAIL)
        self.assertFalse(os.path.exists(self.saved()))

    def test_a_saved_file_from_the_first_format_still_restores(self):
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        self.kill_helper(proc, pid)
        Path(self.saved()).write_text(json.dumps({"version": 1, "connector": "HDMI-A-1", "pid": 1,
                                                  "layout": ORIGINAL, "properties": {}}))
        restore = self.helper("restore")
        _, err = restore.communicate(timeout=10)
        self.assertEqual(restore.returncode, 0, err)
        self.assert_restored()

    def test_status_reports_offered_connectors(self):
        state = self.display.read()
        state["for_lease"] = ["HDMI-A-1"]
        state["layout"] = [ORIGINAL[0]]
        self.display.write(state)
        proc = self.helper("status")
        out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0, err)
        report = json.loads(out)
        self.assertEqual(report["lease_devices"], [["HDMI-A-1"]])
        self.assertEqual(report["monitors"]["HDMI-A-1"], {"desktop": False, "for_lease": True})
        self.assertFalse(report["saved_configuration"])

    def test_no_command_is_a_usage_error(self):
        proc = self.helper("run", "--connector", "HDMI-A-1", "--")
        proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, lease.EX_USAGE)


GEOMETRY = {"layout-mode": 2, "sizes": {"HDMI-A-1": [3840, 2160], "eDP-1": [2560, 1600]}}


class LayoutTests(unittest.TestCase):
    def test_lending_the_primary_monitor_moves_primary_and_the_origin(self):
        layout = [[0, 0, 1.0, 0, True, [["HDMI-A-1", "m", {}]]], [3840, 0, 1.0, 0, False, [["eDP-1", "n", {}]]]]
        self.assertEqual(lease.lease_layout(layout, "HDMI-A-1", GEOMETRY),
                         [[0, 0, 1.0, 0, True, [["eDP-1", "n", {}]]]])

    def test_a_mirrored_group_keeps_its_other_monitor(self):
        layout = [[0, 0, 1.0, 0, True, [["eDP-1", "n", {}], ["HDMI-A-1", "m", {}]]]]
        self.assertEqual(lease.lease_layout(layout, "HDMI-A-1", GEOMETRY),
                         [[0, 0, 1.0, 0, True, [["eDP-1", "n", {}]]]])

    def test_rotation_and_logical_scale_shape_adjacency(self):
        # A portrait (90 degree) 2560x1600 panel is 1600 wide; at scale 2 in
        # logical layout it is 800 wide.
        portrait = [0, 0, 1.0, 1, True, [["eDP-1", "n", {}]]]
        self.assertEqual(lease.rect(portrait, GEOMETRY), (0, 0, 1600, 2560))
        logical = dict(GEOMETRY, **{"layout-mode": 1})
        self.assertEqual(lease.rect([0, 0, 2.0, 1, True, [["eDP-1", "n", {}]]], logical), (0, 0, 800, 1280))
        self.assertTrue(lease.adjacent((0, 0, 1600, 2560), (1600, 100, 3000, 900)))
        self.assertFalse(lease.adjacent((0, 0, 1600, 2560), (1600, 2560, 3000, 3000)))  # corner only

    def test_describe_keeps_current_modes_settings_and_layout_mode(self):
        state = (7, [(("eDP-1", "a", "b", "c"),
                      [("p", 2560, 1600, 60.0, 1.0, [1.0], {"is-preferred": True}),
                       ("q", 1920, 1200, 60.0, 1.0, [1.0], {"is-current": True})],
                      {"color-mode": 1, "rgb-range": 2, "is-underscanning": False, "is-builtin": True})],
                 [(0, 0, 2.0, 0, True, [("eDP-1", "a", "b", "c")], {})],
                 {"supports-changing-layout-mode": True, "layout-mode": 2})
        serial, present, layout, props, geometry = lease.describe(state)
        self.assertEqual(serial, 7)
        self.assertEqual(present["eDP-1"]["mode"], "q")
        self.assertEqual(layout, [[0, 0, 2.0, 0, True, [["eDP-1", "q",
                                   {"color-mode": 1, "rgb-range": 2, "underscanning": False}]]]])
        self.assertEqual(props, {"layout-mode": 2})
        self.assertEqual(geometry["sizes"]["eDP-1"], [1920, 1200])

    def test_wire_strings_are_nul_terminated_and_padded(self):
        self.assertEqual(lease.pack_string("abc"), b"\x04\x00\x00\x00abc\x00")
        self.assertEqual(lease.pack_string("abcd"), b"\x05\x00\x00\x00abcd\x00\x00\x00\x00")
        body, _ = lease.pack_args("s", ["wp_drm_lease_device_v1"])
        self.assertEqual(lease.unpack_args("s", body, []), ["wp_drm_lease_device_v1"])


if __name__ == "__main__":
    unittest.main()
