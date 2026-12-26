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

    def judge(self, actions, times, vrr, scenario="steps", clock=1, life="pass", **extra):
        capture = {"before": {"i915_display_info": INFO}, "vrr_samples": vrr_samples(vrr, 176)}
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
        self.assertEqual(result["failed_steps"], ["seek", "seek"])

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
        change = {"change_at": Fraction("30.03"), "new_rate": new}
        vrr = [(0, 0), (100.2, 1), (161, 0)]
        first = frames(100, 720)
        good = first + frames(130.03, 1798, 1 / float(new))
        self.assertEqual(self.judge(actions, good, vrr, "rate-change", **change)["verdict"], "pass")
        slow = first + frames(130.03, 48) + frames(132.04, 1600, 1 / float(new))
        self.assertEqual(self.judge(actions, slow, vrr, "rate-change", **change)["failed_steps"], ["rate-change"])
        self.assertEqual(self.judge(actions, first, vrr, "rate-change", **change)["failed_steps"], ["rate-change"])


if __name__ == "__main__":
    unittest.main()
