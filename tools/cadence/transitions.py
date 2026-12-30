#!/usr/bin/env python3
"""Drive and judge the lifecycle steps of design section 8 (AC-4) in one mpv run.

    transitions.py drive SOCKET OUT.jsonl SCENARIO   (beside run-one.sh, MPV_IPC=1)
    transitions.py judge RUN_DIR SCENARIO --rate R   (offline, after the run)

`drive` waits for playback, then performs the scenario's steps over mpv's JSON
IPC and records when each was sent and answered on CLOCK_MONOTONIC, the clock
of wp_presentation feedback and of capture.json's VRR samples. SIGKILL goes to
the pid that this socket's own player reports.

`judge` reads actions.jsonl, wayland-debug.log, capture.json, lifecycle.json,
run.json and mpv-counters.jsonl from the run directory. Its checks were fixed
before the first laptop run on December 27; those marked + were added on
December 30, after it, because a review found runs that passed wrongly. They
reuse SETTLE_S and SEEK_GAP_S; the pause, position and length limits are new.
Each can only turn a pass into a failure:

every scenario
  All steps were answered with success; the feedback clock is CLOCK_MONOTONIC;
  VRR was on in the last sample before the first step (steps) or in some sample
  (rate-change); the run's lifecycle comparison passed, which includes the
  journal's page-flip errors.
  + The player exited as the scenario expects (0, or 137 after SIGKILL).
  + While it should be playing, pictures keep coming: no gap over SETTLE_S from
  the start or a step to the next step, or over SEEK_GAP_S after a seek. For
  seek and fullscreen the gap is counted from the last picture before the step.
pause
  + At most PAUSED_PICTURES new pictures from 0.25 s after the answer on.
resume, seek
  The 100 intervals that start at the first new picture must pass the matrix's
  R and F gates (matrix_gates.py). For a resume that picture is the first one
  presented after the step was sent. For a seek it is the one that ends the
  first hold longer than 1.5 source periods within SEEK_GAP_S, or without such
  a hold the first one after the answer. That one hold is the seek itself and
  is reported, not judged; every later hold counts.
  + mpv's own playback time shows that the seek reached its target.
fullscreen off, fullscreen on, SIGKILL, quit
  VRR reaches the expected state within SETTLE_S and keeps it until the next
  step, or the end of the capture. VRR is sampled every 0.5 s, so the reported
  delay is an upper bound with that resolution. + No stretch over SETTLE_S may
  be without a sampled value.
rate-change
  Intervals follow the new rate within one second: everything from 1 s after
  the fixture's change to 0.5 s before the last picture must pass R and F at the
  new rate. The change is placed at the first presentation plus the fixture's
  exact first-segment length, never found from the intervals themselves.
  + No gap over SETTLE_S in the whole clip, and the last picture comes within
  LENGTH_TOLERANCE_S of the fixture's length.

Section 1's threshold (every interval within 1 ms) is stricter than the gates;
`strict` reports it for each judged stretch and does not decide the verdict.
"""

import argparse
from fractions import Fraction
import importlib.util
import json
import os
from pathlib import Path
import signal
import socket
import sys
import time


def _load(name):
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).resolve().with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wayland = _load("parse_wayland_debug")
gates = _load("matrix_gates")
counters = _load("mpv_counters")
cadence = wayland.cadence

INTERVALS = 100
SEEK_GAP_S = 3.0
SETTLE_S = 2.0
CHANGE_SETTLE_S = 1.0
END_TRIM_S = 0.5
PAUSED_PICTURES = 2
POSITION_TOLERANCE_S = 1.0
LENGTH_TOLERANCE_S = 1.0
CLOCK_MONOTONIC = 1

# Seconds after playback starts, step name, mpv command.
SCENARIOS = {
    "steps": [
        (10, "pause", ["set_property", "pause", True]),
        (14, "resume", ["set_property", "pause", False]),
        (24, "seek", ["seek", 300, "absolute+exact"]),
        (34, "seek", ["seek", 120, "absolute+exact"]),
        (44, "fullscreen-off", ["set_property", "fullscreen", False]),
        (50, "fullscreen-on", ["set_property", "fullscreen", True]),
        (60, "quit", ["quit"]),
    ],
    "kill": [(12, "kill", None)],
    "rate-change": [],
}
VRR_AFTER = {"fullscreen-off": 0, "fullscreen-on": 1, "kill": 0, "quit": 0}
EXIT_CODE = {"steps": 0, "kill": 137, "rate-change": 0}


def drive(path, out_path, scenario, connect_s=20.0, start_s=20.0):
    """Perform SCENARIO; return 0 when every step was answered with success."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    deadline = time.monotonic() + connect_s
    while True:
        try:
            sock.connect(path)
            break
        except OSError as exc:
            if time.monotonic() >= deadline:
                print(f"cannot connect to {path}: {exc}", file=sys.stderr)
                return 1
            time.sleep(0.05)
    client = counters.Client(sock)
    ok = True
    try:
        with open(out_path, "w") as out:
            def record(**row):
                out.write(json.dumps(row) + "\n")
                out.flush()

            deadline = time.monotonic() + start_s
            while True:
                values = client.get_properties(("playback-time", "pid"))
                if (values["playback-time"] or 0) > 0:
                    break
                if time.monotonic() >= deadline:
                    record(step="start", error="playback did not start")
                    return 1
                time.sleep(0.05)
            start = time.monotonic()
            record(step="start", sent=start, error="success", pid=values["pid"])
            for at, step, command in SCENARIOS[scenario]:
                time.sleep(max(0.0, start + at - time.monotonic()))
                sent = time.monotonic()
                if step == "kill":
                    # Ask again: an answer proves the player is still that process.
                    pid = client.get_properties(("pid",))["pid"]
                    error = "no pid"
                    if isinstance(pid, int) and pid > 1 and pid == values["pid"]:
                        os.kill(pid, signal.SIGKILL)
                        error = "success"
                else:
                    error = command_error(client, command, step == "quit")
                record(step=step, sent=sent, answered=time.monotonic(), error=error)
                ok = ok and error == "success"
    except counters.Closed:
        print("the player closed the socket early", file=sys.stderr)
        return 1
    finally:
        sock.close()
    return 0 if ok else 1


def command_error(client, command, closing=False, timeout=2.0):
    """mpv's own answer to COMMAND; a player that quits may close without one."""
    rid = client.next_id
    client.next_id += 1
    try:
        client.sock.settimeout(timeout)
        client.sock.sendall(json.dumps({"command": command, "request_id": rid}).encode() + b"\n")
        for message in client._lines(time.monotonic() + timeout):
            if "event" not in message and message.get("request_id") == rid:
                return message.get("error", "no error field")
    except (counters.Closed, OSError):
        if closing:
            return "success"
        raise counters.Closed() from None
    return "no answer"


def judge_stretch(times, discarded_after, rate):
    """The matrix R and F gates over consecutive presentation times."""
    client = cadence.summarise(times, [], rate, cadence.DEFAULT_TOLERANCE_MS,
                               source="wayland-feedback")
    if client["verdict"] == "incomplete":
        return {"verdict": "fail", "reason": client["reason"], "intervals": client["frames"]}
    client["discarded_in_window"] = sum(
        1 for t in discarded_after if t is not None and times[0] <= t <= times[-1])
    run = {"client": client}
    r, f = gates.gate_r(run, rate), gates.gate_f(run, rate)
    period = 1000.0 / float(rate)
    worst = max(abs(client["max_ms"] - period), abs(client["min_ms"] - period))
    return {"verdict": gates.worst(r["verdict"], f["verdict"]), "R": r, "F": f,
            "intervals": client["frames"], "median_ms": client["median_ms"],
            "max_ms": client["max_ms"], "strict": worst <= 1.0}


def following(times, first, discarded_after, rate, until):
    """Judge INTERVALS intervals from the picture at index FIRST, all before UNTIL."""
    stretch = [t for t in times[first:first + INTERVALS + 1] if t < until]
    if len(stretch) < INTERVALS + 1:
        return {"verdict": "fail", "reason": f"only {max(0, len(stretch) - 1)} of {INTERVALS} "
                                             "intervals before the next step"}
    return judge_stretch(stretch, discarded_after, rate)


def failed_for(result, reasons):
    """Fail RESULT for each given reason that is not None, keeping its own."""
    reasons = [reason for reason in reasons if reason]
    if reasons:
        result.update(verdict="fail", reason="; ".join(
            ([result["reason"]] if "reason" in result else []) + reasons))
    return result


def longest_gap(times, begin, end):
    """Longest stretch of BEGIN..END without one of TIMES, in seconds."""
    points = [begin] + [t for t in times if begin < t < end] + [end]
    return max(b - a for a, b in zip(points, points[1:]))


def stall(times, begin, end, limit):
    gap = longest_gap(times, begin, end)
    return f"no picture for {gap:.1f} s (limit {limit} s)" if gap > limit else None


def position_error(counters_rows, sent, until, target):
    """Why mpv's playback time does not show a seek to TARGET, or None."""
    rows = [(row["t_mono"], row["playback-time"]) for row in counters_rows
            if row.get("playback-time") is not None and sent < row["t_mono"] < until]
    if target is None:
        return "the seek target is unknown"
    if not rows:
        return "no playback time was sampled after the seek"
    t, position = rows[-1]
    low, high = target - POSITION_TOLERANCE_S, target + (t - sent) + POSITION_TOLERANCE_S
    if low <= position <= high:
        return None
    return f"playback time {position:.1f} s, {t - sent:.1f} s after a seek to {target} s"


def judge_step(step, until, times, discarded_after, rate, vrr, end, target=None, positions=()):
    """One step's cadence and VRR checks, then whether it took effect.

    VRR is [(time, value)] for the panel's CRTC and END the end of the capture.
    """
    result = step_result(step, until, times, discarded_after, rate, vrr, end)
    name, sent = step["step"], step["sent"]
    reasons = []
    if name in ("resume", "seek", "fullscreen-off", "fullscreen-on"):
        # Pictures stop for a pause; elsewhere a freeze may begin before the step.
        begin = sent if name == "resume" else max((t for t in times if t <= sent), default=sent)
        reasons.append(stall(times, begin, until, SEEK_GAP_S if name == "seek" else SETTLE_S))
    if name == "seek":
        reasons.append(position_error(positions, sent, until, target))
    return failed_for(result, reasons)


def first_picture_ms(times, first, sent):
    return None if first >= len(times) else round(1000 * (times[first] - sent), 1)


def step_result(step, until, times, discarded_after, rate, vrr, end):
    name, sent = step["step"], step["sent"]
    if name == "pause":
        shown = [t for t in times if step["answered"] + 0.25 <= t < until]
        if len(shown) > PAUSED_PICTURES:
            return {"verdict": "fail", "reason": "playback went on while paused",
                    "presented_while_paused": len(shown)}
        return {"verdict": "pass", "presented_while_paused": len(shown)}
    if name == "resume":
        first = next((i for i, t in enumerate(times) if t >= sent), len(times))
        return {**following(times, first, discarded_after, rate, until),
                "first_picture_ms": first_picture_ms(times, first, sent)}
    if name == "seek":
        period = 1.0 / float(rate)
        gap = next((i for i in range(1, len(times))
                    if sent <= times[i] <= sent + SEEK_GAP_S
                    and times[i] - times[i - 1] > 1.5 * period), None)
        first = gap if gap is not None else next(
            (i for i, t in enumerate(times) if t >= step["answered"]), len(times))
        result = following(times, first, discarded_after, rate, until)
        result["first_picture_ms"] = first_picture_ms(times, first, sent)
        result["seek_hold_ms"] = None if gap is None else round(1000 * (times[gap] - times[gap - 1]), 1)
        return result
    want = VRR_AFTER[name]
    seen = [(t, value) for t, value in vrr if sent <= t < until]
    reached = next((t for t, value in seen if value == want), None)
    result = {"expected_vrr": want, "samples": len(seen),
              "reached_within_s": None if reached is None else round(reached - sent, 3)}
    if reached is None or reached - sent > SETTLE_S:
        return {"verdict": "fail", "reason": f"VRR_ENABLED was not {want} within {SETTLE_S} s", **result}
    if any(value != want for t, value in seen if t > reached):
        return {"verdict": "fail", "reason": f"VRR_ENABLED left {want} again", **result}
    unsampled = longest_gap([t for t, value in seen if value is not None], sent, min(until, end))
    if unsampled > SETTLE_S:
        return {"verdict": "fail", "reason": f"VRR_ENABLED was not sampled for {unsampled:.1f} s", **result}
    return {"verdict": "pass", **result}


def judge(actions, log_lines, capture, lifecycle, scenario, rate,
          change_at=None, new_rate=None, length=None, player_rc=None, positions=()):
    problems = []
    steps = [row for row in actions if row["step"] != "start"]
    expected = [name for _, name, _ in SCENARIOS[scenario]]
    if not any(row["step"] == "start" and row["error"] == "success" for row in actions):
        problems.append("playback did not start")
    if [row["step"] for row in steps] != expected:
        problems.append(f"steps performed: {[row['step'] for row in steps]}, expected {expected}")
    problems += [f"{row['step']}: {row['error']}" for row in steps if row["error"] != "success"]
    if wayland.clock_id(log_lines) != CLOCK_MONOTONIC:
        problems.append("presentation feedback is not on CLOCK_MONOTONIC")
    if (lifecycle or {}).get("verdict") != "pass":
        problems.append("the lifecycle comparison did not pass")
    elif not lifecycle.get("journal_checked"):
        problems.append("the journal was not checked for page-flip errors")
    if player_rc != EXIT_CODE[scenario]:
        problems.append(f"player exit code {player_rc}, expected {EXIT_CODE[scenario]}")
    crtc = cadence.active_crtc(capture)
    samples = [sample for sample in capture.get("vrr_samples") or [] if sample]
    end = samples[0][0] + (capture.get("seconds") or float("inf")) if samples else float("inf")
    vrr = [(sample[0], value) for sample in samples
           for c, value in sample[1:] if crtc is not None and str(c) == crtc]
    before = [value for t, value in vrr if not steps or t < steps[0]["sent"]]
    engaged = before[-1:] == [1] if steps else 1 in before
    if not engaged:
        problems.append("VRR was not on before the first step")

    surfaces = wayland.parse(log_lines)
    data = max(surfaces.values(), key=lambda s: len(s["presented"]), default=wayland._empty())
    times = sorted(row[0] for row in data["presented"])
    lost = data["discarded_after"]
    results = []
    started = [row["sent"] for row in actions if row["step"] == "start" and "sent" in row]
    if started and steps:
        reason = stall(times, started[0], steps[0]["sent"], SETTLE_S)
        if reason:
            problems.append(f"before the first step: {reason}")
    commands = [command for _, _, command in SCENARIOS[scenario]]
    for index, step in enumerate(steps):
        if step["error"] != "success":
            continue
        until = steps[index + 1]["sent"] if index + 1 < len(steps) else float("inf")
        results.append({"step": step["step"],
                        **judge_step(step, until, times, lost, rate, vrr, end,
                                     commands[index][1] if step["step"] == "seek"
                                     and [r["step"] for r in steps] == expected else None,
                                     positions)})
    if scenario == "rate-change":
        begin = times[0] + float(change_at) + CHANGE_SETTLE_S if times else 0
        stretch = [t for t in times if begin <= t <= times[-1] - END_TRIM_S]
        if len(stretch) < INTERVALS + 1:
            result = {"verdict": "fail", "reason": "too few pictures after the rate change"}
        else:
            result = judge_stretch(stretch, lost, new_rate)
        if times and length:
            short = times[0] + float(length) - times[-1]
            failed_for(result, [
                stall(times, times[0], times[-1], SETTLE_S),
                f"the last picture came {short:.1f} s early" if short > LENGTH_TOLERANCE_S else None])
        else:
            failed_for(result, ["the fixture's length or the pictures are missing"])
        results.append({"step": "rate-change", **result})
    failed = [r["step"] for r in results if r["verdict"] == "fail"]
    return {"schema": "cadence-transitions-v1", "scenario": scenario,
            "verdict": "fail" if problems or failed else "pass",
            "problems": problems, "failed_steps": failed, "steps": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    d = sub.add_parser("drive", help="perform a scenario on a running mpv")
    d.add_argument("socket")
    d.add_argument("output")
    d.add_argument("scenario", choices=SCENARIOS)
    j = sub.add_parser("judge", help="verdict for a finished run directory")
    j.add_argument("run", type=Path)
    j.add_argument("scenario", choices=SCENARIOS)
    j.add_argument("--rate", type=cadence.parse_rate, required=True)
    j.add_argument("--change-at", type=Fraction, help="rate-change: first-segment length, seconds")
    j.add_argument("--new-rate", type=cadence.parse_rate)
    j.add_argument("--length", type=Fraction, help="rate-change: whole fixture length, seconds")
    args = parser.parse_args(argv)
    if args.command == "drive":
        return drive(args.socket, args.output, args.scenario)
    if args.scenario == "rate-change" and not (args.change_at and args.new_rate and args.length):
        parser.error("rate-change needs --change-at, --new-rate and --length")

    def read(name):
        try:
            return json.loads((args.run / name).read_text())
        except (OSError, ValueError):
            return None
    try:
        actions = [json.loads(line) for line in
                   (args.run / "actions.jsonl").read_text().splitlines()]
        log = (args.run / "wayland-debug.log").read_text(errors="replace").splitlines()
    except (OSError, ValueError) as exc:
        actions, log = [], []
        print(f"unreadable run: {exc}", file=sys.stderr)
    try:
        positions = [json.loads(line) for line in
                     (args.run / "mpv-counters.jsonl").read_text().splitlines()]
    except (OSError, ValueError):
        positions = []
    result = judge(actions, log, read("capture.json") or {}, read("lifecycle.json"),
                   args.scenario, args.rate, args.change_at, args.new_rate, args.length,
                   (read("run.json") or {}).get("player_rc"), positions)
    print(json.dumps(result, indent=1))
    return 0 if result["verdict"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
