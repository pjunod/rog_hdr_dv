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
    import dv_hdmi_lease, dv_hdmi_fakes
    sys.exit(dv_hdmi_lease.main(sys.argv[1:], display=dv_hdmi_fakes.FileDisplayConfig({state!r})))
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

ORIGINAL = [[0, 0, 1.0, 0, True, [["eDP-1", "2560x1600@240"]]],
            [2560, 0, 1.0, 0, False, [["HDMI-A-1", "3840x2160@60"]]]]


class LeaseRunTests(unittest.TestCase):
    def setUp(self):
        # Short path: Unix socket paths are limited to about 100 bytes.
        self.dir = tempfile.mkdtemp(prefix="dvl", dir="/tmp" if os.path.isdir("/tmp") else None)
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
        self.env = dict(os.environ, XDG_RUNTIME_DIR=self.runtime, WAYLAND_DISPLAY="wayland-t")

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

    def assert_leased_while_running(self):
        state = self.display.read()
        self.assertEqual(state["for_lease"], ["HDMI-A-1"])
        self.assertEqual(state["layout"], [ORIGINAL[0]])
        record = json.loads(Path(self.saved()).read_text())
        self.assertEqual(record["layout"], ORIGINAL)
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
        proc.kill()
        proc.wait(timeout=10)
        os.kill(pid, signal.SIGKILL)  # the orphaned player holds the helper's pipes
        proc.communicate(timeout=10)
        self.assertTrue(os.path.exists(self.saved()))
        self.assertEqual(self.display.read()["for_lease"], ["HDMI-A-1"])
        restore = self.helper("restore")
        restore.communicate(timeout=10)
        self.assertEqual(restore.returncode, 0)
        self.assert_restored()

    def test_a_run_after_a_killed_helper_restores_first(self):
        proc = self.start("sleep")
        pid = self.wait_started(proc)
        proc.kill()
        proc.wait(timeout=10)
        os.kill(pid, signal.SIGKILL)  # the orphaned player holds the helper's pipes
        proc.communicate(timeout=10)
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

    def test_an_unplugged_television_restores_the_rest(self):
        proc = self.start("sleep")
        self.wait_started(proc)
        self.display.unplug("HDMI-A-1")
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


class LayoutTests(unittest.TestCase):
    def test_lending_the_primary_monitor_moves_primary(self):
        layout = [[0, 0, 1.0, 0, True, [["HDMI-A-1", "m"]]], [3840, 0, 1.0, 0, False, [["eDP-1", "n"]]]]
        self.assertEqual(lease.lease_layout(layout, "HDMI-A-1"), [[3840, 0, 1.0, 0, True, [["eDP-1", "n"]]]])

    def test_a_mirrored_group_keeps_its_other_monitor(self):
        layout = [[0, 0, 1.0, 0, True, [["eDP-1", "n"], ["HDMI-A-1", "m"]]]]
        self.assertEqual(lease.lease_layout(layout, "HDMI-A-1"), [[0, 0, 1.0, 0, True, [["eDP-1", "n"]]]])

    def test_describe_takes_current_modes_and_layout_mode(self):
        state = (7, [(("eDP-1", "a", "b", "c"),
                      [("p", 1, 1, 60.0, 1.0, [1.0], {"is-preferred": True}),
                       ("q", 1, 1, 60.0, 1.0, [1.0], {"is-current": True})], {})],
                 [(0, 0, 2.0, 0, True, [("eDP-1", "a", "b", "c")], {})],
                 {"supports-changing-layout-mode": True, "layout-mode": 2})
        serial, present, layout, props = lease.describe(state)
        self.assertEqual(serial, 7)
        self.assertEqual(present["eDP-1"]["mode"], "q")
        self.assertEqual(layout, [[0, 0, 2.0, 0, True, [["eDP-1", "q"]]]])
        self.assertEqual(props, {"layout-mode": 2})

    def test_wire_strings_are_nul_terminated_and_padded(self):
        self.assertEqual(lease.pack_string("abc"), b"\x04\x00\x00\x00abc\x00")
        self.assertEqual(lease.pack_string("abcd"), b"\x05\x00\x00\x00abcd\x00\x00\x00\x00")
        body, _ = lease.pack_args("s", ["wp_drm_lease_device_v1"])
        self.assertEqual(lease.unpack_args("s", body, []), ["wp_drm_lease_device_v1"])


if __name__ == "__main__":
    unittest.main()
