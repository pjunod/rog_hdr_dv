"""Lifecycle-step driver (fake IPC player) and judge (synthetic runs)."""

from fractions import Fraction
import importlib.util
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "tools/cadence/transitions.py"
SPEC = importlib.util.spec_from_file_location("transitions", SCRIPT)
tr = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tr)

RATE = Fraction(24000, 1001)
P = 1 / float(RATE)
INFO = ('[CRTC:152:pipe A]:\n\tuapi: enable=yes, active=yes, mode="2560x1600": 240 1 2\n')


class FakePlayer(threading.Thread):
    """Answers get_property and commands; closes on quit without an answer."""

    def __init__(self, path, pid, refuse=()):
        super().__init__(daemon=True)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(path)
        self.server.listen(1)
        self.pid, self.refuse, self.commands = pid, refuse, []

    def run(self):
        conn, _ = self.server.accept()
        with conn, conn.makefile("r") as lines:
            for line in lines:
                request = json.loads(line)
                command = request["command"]
                reply = {"error": "success", "request_id": request["request_id"]}
                if command[0] == "get_property":
                    reply["data"] = {"playback-time": 0.5, "pid": self.pid}[command[1]]
                else:
                    self.commands.append(command)
                    if command[0] == "quit":
                        return
                    if command[0] in self.refuse:
                        reply["error"] = "invalid parameter"
                conn.sendall(b'{"event":"tick"}\n' + json.dumps(reply).encode() + b"\n")


class DriveTest(unittest.TestCase):
    def drive(self, scenario, steps, **player):
        with tempfile.TemporaryDirectory() as tmp:
            path, out = os.path.join(tmp, "s"), os.path.join(tmp, "a")
            fake = FakePlayer(path, **player)
            fake.start()
            with mock.patch.dict(tr.SCENARIOS, {scenario: steps}):
                code = tr.drive(path, out, scenario)
            rows = [json.loads(line) for line in Path(out).read_text().splitlines()]
        fake.server.close()
        return code, rows, fake.commands

    def test_steps_are_sent_in_order_and_timed(self):
        steps = [(k / 20, name, command) for k, (_, name, command)
                 in enumerate(tr.SCENARIOS["steps"], 1)]
        code, rows, commands = self.drive("steps", steps, pid=1)
        self.assertEqual(code, 0)
        self.assertEqual(commands, [command for _, _, command in steps])
        self.assertEqual([r["error"] for r in rows], ["success"] * 8)
        for (at, _, _), row in zip(steps, rows[1:]):
            self.assertGreaterEqual(row["sent"] - rows[0]["sent"], at - 0.001)

    def test_a_refused_step_is_recorded_and_fails(self):
        code, rows, _ = self.drive("steps", [(0, "seek", ["seek", 1])], pid=1, refuse=("seek",))
        self.assertEqual((code, rows[1]["error"]), (1, "invalid parameter"))

    def test_kill_reaches_the_reported_process(self):
        victim = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            code, _, _ = self.drive("kill", [(0, "kill", None)], pid=victim.pid)
            self.assertEqual((code, victim.wait(10)), (0, -signal.SIGKILL))
        finally:
            victim.kill()
            victim.wait()

    def test_kill_without_a_pid_signals_nothing(self):
        for pid in (None, 0, 1, -1):
            with self.subTest(pid=pid), mock.patch.object(tr.os, "kill") as kill:
                code, _, _ = self.drive("kill", [(0, "kill", None)], pid=pid)
                self.assertEqual(code, 1)
                kill.assert_not_called()

    def test_kill_refuses_a_pid_that_changed(self):
        fake_get = mock.Mock(side_effect=[{"playback-time": 0.5, "pid": 4000}, {"pid": 4001}])
        with mock.patch.object(tr.counters.Client, "get_properties", fake_get), \
                mock.patch.object(tr.os, "kill") as kill:
            code, rows, _ = self.drive("kill", [(0, "kill", None)], pid=4000)
        self.assertEqual((code, rows[1]["error"]), (1, "no pid"))
        kill.assert_not_called()


def frames(start, count, period=P):
    return [start + k * period for k in range(count)]


def log(times, clock=1):
    lines = [f"[1.0] wp_presentation#9.clock_id({clock})"]
    for t in times:
        sec, nsec = int(t), round((t - int(t)) * 1e9)
        lines += ["[1.0]  -> wl_surface#3.attach(wl_buffer#4, 0, 0)",
                  "[1.0]  -> wp_presentation#9.feedback(wl_surface#3, new id wp_presentation_feedback#7)",
                  "[1.0]  -> wl_surface#3.commit()",
                  f"[1.0] wp_presentation_feedback#7.presented(0, {sec}, {nsec}, 4166666, 0, 0, 7)"]
    return lines


def vrr_samples(changes, end):
    """0.5 s samples; CHANGES is [(time, value)]."""
    rows, t = [], 99.0
    while t < end:
        rows.append([t, [152, [v for at, v in changes if at <= t][-1]]])
        t += 0.5
    return rows


class JudgeTest(unittest.TestCase):
    """Playback starts at 100 s; steps follow at the scenario's own times."""

    def steps_run(self):
        actions = [{"step": "start", "sent": 100.0, "error": "success"}]
        actions += [{"step": name, "sent": 100.0 + at, "answered": 100.001 + at, "error": "success"}
                    for at, name, _ in tr.SCENARIOS["steps"]]
        times = (frames(100, 239) + frames(114.02, 239)       # paused from 110 to 114
                 + frames(124.3, 230) + frames(134.3, 610))   # two seeks, 0.3 s each
        vrr = [(0, 0), (100.2, 1), (144.6, 0), (150.6, 1), (160.4, 0)]
        return actions, times, vrr

    # mpv's playback time once a second: from 24 s at 300, from 34 s at 120
    POSITIONS = [{"t_mono": 100.5 + k, "playback-time": p + 0.4} for k, p in enumerate(
        [*range(24), *range(300, 310), *range(120, 146)])]

    def judge(self, actions, times, vrr, scenario="steps", clock=1, life="pass", samples=None, **extra):
        capture = {"before": {"i915_display_info": INFO}, "seconds": 77.0,
                   "vrr_samples": vrr_samples(vrr, 176) if samples is None else samples}
        extra = {"player_rc": tr.EXIT_CODE[scenario], "positions": self.POSITIONS, **extra}
        lifecycle = {"verdict": life, "journal_checked": True}
        return tr.judge(actions, log(times, clock), capture, lifecycle, scenario, RATE, **extra)

    def test_a_clean_run_passes(self):
        result = self.judge(*self.steps_run())
        self.assertEqual(result["verdict"], "pass", result)
        by = [r for r in result["steps"] if r["step"] == "seek"]
        self.assertTrue(all(r["seek_hold_ms"] > 200 and r["intervals"] == 100 and r["strict"]
                            for r in by))
        self.assertEqual(result["steps"][0]["presented_while_paused"], 0)

    def test_a_stuck_repeat_after_resume_fails(self):
        actions, times, vrr = self.steps_run()
        stuck = [t for t in times if t < 112] + frames(114.02, 110, 2 * P) + [t for t in times if t > 124]
        self.assertEqual(self.judge(actions, stuck, vrr)["failed_steps"], ["resume"])

    def test_holds_after_the_seek_itself_count(self):
        actions, times, vrr = self.steps_run()
        late = [t for t in times if t not in times[478 + 20:478 + 22] and t not in times[478 + 50:478 + 52]]
        self.assertEqual(self.judge(actions, late, vrr)["failed_steps"], ["seek"])

    def test_playback_that_stops_after_a_seek_fails(self):
        actions, times, vrr = self.steps_run()
        result = self.judge(actions, [t for t in times if t < 126], vrr)
        self.assertEqual(result["failed_steps"], ["seek", "seek", "fullscreen-off", "fullscreen-on"])

    def test_a_long_freeze_after_resume_or_seek_fails(self):
        actions, times, vrr = self.steps_run()
        for name, begin, end in (("resume", 114, 119.4), ("seek", 124.05, 129.2)):
            with self.subTest(name=name):
                frozen = [t for t in times if not begin <= t < end]
                self.assertEqual(self.judge(actions, frozen, vrr)["failed_steps"], [name])

    def test_a_freeze_across_a_step_is_counted_whole(self):
        actions, times, vrr = self.steps_run()
        for name, begin, end in (("seek", 122.1, 126.8), ("fullscreen-off", 142.1, 145.9),
                                 ("fullscreen-on", 148.1, 151.9)):
            with self.subTest(name=name):
                frozen = [t for t in times if not begin <= t < end]
                self.assertEqual(self.judge(actions, frozen, vrr)["failed_steps"], [name])

    def test_an_unreadable_capture_fails_without_a_crash(self):
        actions, times, _ = self.steps_run()
        for capture in ({}, {"vrr_samples": None}, {"vrr_samples": [[]], "seconds": None}):
            result = tr.judge(actions, log(times), capture, None, "steps", RATE)
            self.assertEqual(result["verdict"], "fail")

    def test_playback_that_stops_outside_the_judged_intervals_fails(self):
        actions, times, vrr = self.steps_run()
        result = self.judge(actions, [t for t in times if t < 139.5], vrr)
        self.assertEqual(result["failed_steps"], ["seek", "fullscreen-off", "fullscreen-on"])
        result = self.judge(actions, [t for t in times if not 102 < t < 108], vrr)
        self.assertEqual((result["verdict"], result["failed_steps"]), ("fail", []))

    def test_steps_without_effect_fail(self):
        actions, _, vrr = self.steps_run()
        steady = [{"t_mono": 100.5 + k, "playback-time": k + 0.4} for k in range(60)]
        result = self.judge(actions, frames(100, 1438), vrr, positions=steady)
        self.assertEqual(result["failed_steps"], ["pause", "seek", "seek"])
        actions, times, vrr = self.steps_run()
        self.assertEqual(self.judge(actions, times, vrr, positions=[])["failed_steps"], ["seek", "seek"])

    def test_vrr_must_be_sampled_to_the_end(self):
        actions, times, vrr = self.steps_run()
        every = vrr_samples(vrr, 176)
        unread = [[t, [152, None]] if t > 162 else [t, pair] for t, pair in every]
        for samples in ([row for row in every if row[0] <= 162], unread):
            self.assertEqual(self.judge(actions, times, vrr, samples=samples)["failed_steps"], ["quit"])
        one = [[t, [152, None]] if t == 147 else [t, pair] for t, pair in every]
        self.assertEqual(self.judge(actions, times, vrr, samples=one)["failed_steps"], ["fullscreen-off"])

    def test_the_exit_code_counts(self):
        for rc in (None, 1, 137):
            self.assertEqual(self.judge(*self.steps_run(), player_rc=rc)["verdict"], "fail")

    def test_vrr_must_follow_fullscreen_and_quit(self):
        actions, times, _ = self.steps_run()
        for name, vrr in (("fullscreen-off", [(0, 0), (100.2, 1), (160.4, 0)]),
                          ("fullscreen-on", [(0, 0), (100.2, 1), (144.6, 0)]),
                          ("quit", [(0, 0), (100.2, 1), (144.6, 0), (150.6, 1)]),
                          ("fullscreen-off", [(0, 0), (100.2, 1), (144.6, 0), (147, 1), (148, 0),
                                              (150.6, 1), (160.4, 0)])):
            with self.subTest(name=name, vrr=vrr):
                self.assertEqual(self.judge(actions, times, vrr)["failed_steps"], [name])

    def test_problems_fail_whatever_the_steps_say(self):
        actions, times, vrr = self.steps_run()
        self.assertEqual(self.judge(actions, times, vrr, life="fail")["verdict"], "fail")
        self.assertEqual(self.judge(actions, times, vrr, clock=0)["verdict"], "fail")
        self.assertEqual(self.judge(actions[:-1], times, vrr)["verdict"], "fail")
        self.assertEqual(self.judge(actions, times, [(0, 0), (144.6, 0), (150.6, 1), (160.4, 0)])
                         ["verdict"], "fail")
        self.assertEqual(tr.judge([], [], {}, None, "steps", RATE)["verdict"], "fail")

    def test_kill_needs_vrr_off_afterwards(self):
        actions = [{"step": "start", "sent": 100.0, "error": "success"},
                   {"step": "kill", "sent": 112.0, "answered": 112.0, "error": "success"}]
        times = frames(100, 288)
        self.assertEqual(self.judge(actions, times, [(0, 0), (100.2, 1), (112.4, 0)], "kill")["verdict"], "pass")
        self.assertEqual(self.judge(actions, times, [(0, 0), (100.2, 1)], "kill")["failed_steps"], ["kill"])

    def test_rate_change_is_judged_at_the_new_rate_from_one_second_on(self):
        actions = [{"step": "start", "sent": 100.0, "error": "success"}]
        new = Fraction(60000, 1001)
        change = {"change_at": Fraction("30.03"), "new_rate": new, "length": Fraction(60)}
        vrr = [(0, 0), (100.2, 1), (161, 0)]
        first = frames(100, 720)
        good = first + frames(130.03, 1798, 1 / float(new))
        self.assertEqual(self.judge(actions, good, vrr, "rate-change", **change)["verdict"], "pass")
        short = first + frames(130.03, 240, 1 / float(new))
        self.assertEqual(self.judge(actions, short, vrr, "rate-change", **change)["failed_steps"], ["rate-change"])
        slow = first + frames(130.03, 48) + frames(132.04, 1600, 1 / float(new))
        self.assertEqual(self.judge(actions, slow, vrr, "rate-change", **change)["failed_steps"], ["rate-change"])
        self.assertEqual(self.judge(actions, first, vrr, "rate-change", **change)["failed_steps"], ["rate-change"])


if __name__ == "__main__":
    unittest.main()
