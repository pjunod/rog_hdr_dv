#!/usr/bin/env python3
"""Per-frame presentation cadence from i915 tracepoints, for any player.

`capture` (root, on the laptop) records page-flip completion, plane updates
and, optionally, the per-refresh pipe CRC into a private tracefs instance.
`analyze` turns that trace into per-frame presentation durations and a
verdict. `model` predicts the cadence a source rate gets under fixed refresh
or variable refresh with the hardware's own repeat at the VRR floor, so a
measurement can be compared with what the timing alone allows. Stdlib only.
"""

import argparse
import bisect
from collections import Counter
from fractions import Fraction
import hashlib
import json
import math
import os
import random
from pathlib import Path
import re
import signal
import statistics
import sys
import threading
import time

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TRACEFS = Path("/sys/kernel/tracing")
DRI_DEBUGFS = Path("/sys/kernel/debug/dri")
EVENTS = (
    "i915/intel_crtc_flip_done",
    "i915/intel_plane_update_arm",
    "i915/intel_pipe_crc",
    "drm/drm_vblank_event",
    "drm/drm_vblank_event_queued",
    "drm/drm_vblank_event_delivered",
)
# Events that help separate compositor, client-GPU and evasion causes of arm
# jitter. They are recorded when the kernel has them and never required.
ATOMIC_IOCTL_CMD = "0xc03864bc"   # DRM_IOCTL_MODE_ATOMIC
OPTIONAL_EVENTS = (
    "i915/intel_pipe_update_start",
    "i915/intel_pipe_update_vblank_evaded",
    "i915/intel_pipe_update_end",
    "syscalls/sys_enter_ioctl",
    # When a client buffer's render or decode fence signals, so a content
    # commit's ioctl-to-arm wait can be split into fence wait and the rest
    "dma_fence/dma_fence_signaled",
    # When a fence is emitted (a GPU submission got its fence), optional
    "dma_fence/dma_fence_emit",
    # When i915 queues a nonblocking commit's work item and when a worker
    # starts it, so worker scheduling is told apart from waits inside it
    "workqueue/workqueue_queue_work",
    "workqueue/workqueue_execute_start",
    # When the KMS thread leaves the CPU and wakes again, with the kernel stack
    # of each switch-out (see OPTIONAL_TRIGGERS), to find what it sleeps in
    "sched/sched_switch",
    "sched/sched_wakeup",
    # sched_waking fires on the waker's CPU. sched_wakeup of a task on an idle
    # CPU is logged by <idle> on that CPU (a queued remote wakeup), which hides
    # the client that woke the compositor.
    "sched/sched_waking",
)
KMS_COMM = "KMS thread"
SHELL_COMM = "gnome-shell"
COMMIT_WORK = "intel_atomic_commit_work"
# The workqueue events stay unfiltered: xe and i915 both export
# intel_atomic_commit_work, and a symbol filter resolves to whichever kallsyms
# lists first (xe on lab5), which matched nothing. analyze matches the name.
# The scheduler events fire for every task, so both are limited to the KMS
# thread. sched_switch keeps both directions: the switch-in ends a sleep or a
# preemption, so time spent runnable but waiting for a CPU is measured too.
# Framebuffer create and remove ioctls, to tell a new framebuffer per commit
# (and so a new display page table to bind each time) from a reused one
FB_IOCTL_CMDS = {"c06864b8": "addfb2", "c00464af": "rmfb", "c00864d0": "closefb"}
# i915 execbuffer ioctls: GPU submissions, to see when the compositor renders
EXEC_IOCTL_CMDS = {"40406469": "execbuffer2", "c0406469": "execbuffer2_wr"}
OPTIONAL_FILTERS = {"syscalls/sys_enter_ioctl": " || ".join(
                        f"cmd == 0x{cmd}" for cmd in
                        [ATOMIC_IOCTL_CMD[2:]] + list(FB_IOCTL_CMDS)
                        + list(EXEC_IOCTL_CMDS)),
                    "sched/sched_switch":
                        f'prev_comm == "{KMS_COMM}" || next_comm == "{KMS_COMM}"'
                        f' || prev_comm == "{SHELL_COMM}" || next_comm == "{SHELL_COMM}"',
                    "sched/sched_wakeup":
                        f'comm == "{KMS_COMM}" || comm == "{SHELL_COMM}"',
                    "sched/sched_waking": f'comm == "{SHELL_COMM}"'}
# Event triggers written after the event is enabled. A stacktrace trigger
# makes the kernel print the call stack right after each matching event, which
# shows the function the thread slept in. Removed again when the capture ends.
OPTIONAL_TRIGGERS = {
    "sched/sched_switch": f'stacktrace if prev_comm == "{KMS_COMM}"'}
KMS_SCHED_FRAMES = ("trace_event_raw_event_sched_switch", "__traceiter_sched_switch",
                    "__schedule", "schedule", "schedule_timeout", "io_schedule",
                    "io_schedule_timeout", "schedule_preempt_disabled")
KMS_STACK_FRAMES = 6
KMS_STACK_TOP = 5
SWITCH = re.compile(r"prev_comm=(?P<prev_comm>.+?) prev_pid=(?P<prev_pid>\d+) .*?"
                    r"prev_state=(?P<state>\S+) ==> next_comm=(?P<next_comm>.+?) "
                    r"next_pid=(?P<next_pid>\d+)")
WAKEUP = re.compile(r"comm=(?P<comm>.+?) pid=(?P<pid>\d+) ")
STACK_HEAD = re.compile(r"^\s*.+?-(?P<pid>\d+)\s+\[\d+\]\s+(?:\S+\s+)?\d+\.\d+:\s+"
                        r"(?:<stack trace>|kernel_stack:)")
STACK_FRAME = re.compile(r"^\s*=>\s+(?P<func>[^\s+]+)")
IOCTL_EVENTS = ("sys_ioctl", "sys_enter_ioctl")
IOCTL_CMD = re.compile(r"\bcmd: (?:0x)?c03864bc\b", re.I)
IOCTL_MAX_GAP_MS = 50.0
# An arm this soon after a fence signal or a flip completion was released by it.
GATE_MS = 0.25
# Arms this long after their ioctl are counted again on their own as "late".
LATE_MS = 2.0
FENCE = re.compile(r"driver=(?P<driver>\S+) timeline=(?P<timeline>\S+) "
                   r"context=(?P<context>\d+) seqno=(?P<seqno>\d+)")
DEFAULT_TOLERANCE_MS = 0.75
# The event name is followed by ":" (tracepoints) or "(" (syscall events).
LINE = re.compile(
    r"^\s*(?P<task>.+?)-(?P<pid>\d+)\s+\[(?P<cpu>\d+)\]\s+(?:\S+\s+)?"
    r"(?P<ts>\d+\.\d+):\s+(?P<event>\w+)(?::\s+|\()(?P<body>.*)$")
PIPE = re.compile(r"\bpipe (?P<pipe>[A-Z])\b")
FRAME = re.compile(r"\bframe=(?P<frame>\d+)")
VBLANK = re.compile(r"crtc=(?P<crtc>\d+), seq=(?P<seq>\d+), time=(?P<time>-?\d+)")
EVENT_FILE = re.compile(r"file=(?P<file>\S+?), crtc=(?P<crtc>\d+), seq=(?P<seq>\d+)")
VRR_NOTE = ("flips inferred from vblank events and plane arms (old trace without "
            "delivered events); unreliable while VRR is active")
CRC = re.compile(r"\bcrc=(?P<crc>[0-9a-f]{8}(?: [0-9a-f]{8})*)")
PLANE = re.compile(r"pipe [A-Z], (?P<plane>[^,]+), frame=")


def parse_rate(text):
    """Exact source rate: an integer or N/D; decimals such as 23.976 are refused."""
    if not re.fullmatch(r"\d+(?:/\d+)?", text):
        raise argparse.ArgumentTypeError(
            f"rate {text!r} must be an integer or N/D (use 24000/1001, not 23.976)")
    rate = Fraction(text)
    if not 1 <= rate <= 1000:
        raise argparse.ArgumentTypeError(f"rate {text} outside 1..1000")
    return rate


def parse_trace(lines, pipe="A"):
    """Return flips, plane updates and CRC refreshes for one pipe, in time order."""
    return parse_trace_source(lines, pipe)[:3]


def parse_trace_source(lines, pipe="A"):
    """As parse_trace, plus where the flips came from.

    Source order of preference:
    - "flip_done": `intel_crtc_flip_done` where the kernel emits it.
    - "delivered": `drm_vblank_event_delivered` (send_vblank_event), the
      page-flip completion. `drm_vblank_event` is traced once per vblank
      interrupt and is not a completion; under VRR it can precede its arm and
      some flips have none. A delivered event whose (file, crtc, seq) was
      earlier traced as `drm_vblank_event_queued` answers a vblank wait ioctl,
      not a flip (page-flip events are never traced as queued). Its time is
      the same-seq `drm_vblank_event` time (hardware vblank timestamp), else
      the delivered event's own trace timestamp; the frame field is the seq.
    - "vblank-latched": old traces with neither; see latched_flips (unreliable
      under VRR).
    """
    flips, vblanks, planes, crcs = [], [], [], []
    delivered, queued, saw = [], set(), False
    seq_time = {}
    crtc_index = ord(pipe) - ord("A")
    for line in lines:
        match = LINE.match(line)
        if not match:
            continue
        event, body = match["event"], match["body"]
        if event == "drm_vblank_event":
            found = VBLANK.search(body)
            if found and int(found["crtc"]) == crtc_index:
                vblanks.append((int(found["time"]) / 1e9, int(found["seq"])))
                seq_time[int(found["seq"])] = int(found["time"]) / 1e9
            continue
        if event in ("drm_vblank_event_queued", "drm_vblank_event_delivered"):
            found = EVENT_FILE.search(body)
            if found and int(found["crtc"]) == crtc_index:
                key = (found["file"], int(found["seq"]))
                if event == "drm_vblank_event_queued":
                    queued.add(key)
                elif key not in queued:
                    delivered.append((float(match["ts"]), int(found["seq"])))
                else:
                    queued.discard(key)  # a wait ioctl's reply, not a flip
                saw = saw or event == "drm_vblank_event_delivered"
            continue
        found = PIPE.search(body)
        if not found or found["pipe"] != pipe:
            continue
        when = float(match["ts"])
        frame = FRAME.search(body)
        frame = int(frame["frame"]) if frame else None
        if event == "intel_crtc_flip_done":
            flips.append((when, frame))
        elif event == "intel_plane_update_arm":
            plane = PLANE.search(body)
            planes.append((when, plane["plane"].strip() if plane else "?"))
        elif event == "intel_pipe_crc":
            value = CRC.search(body)
            if value:
                crcs.append((when, frame, value["crc"]))
    if flips:
        return flips, planes, crcs, "flip_done"
    if saw:
        flips = [(seq_time.get(seq, when), seq) for when, seq in delivered]
        return sorted(flips), planes, crcs, "delivered"
    if vblanks:
        flips = latched_flips(sorted(vblanks), planes)
        return flips, [], crcs, "vblank-latched"   # cursor-only arms already dropped
    return flips, planes, crcs, "none"


def latched_flips(vblanks, planes):
    """Presentations from plane arms: each arm is shown at the next vblank.

    Mutter also receives vblank events that carry no new picture (a refresh
    the panel repeated on its own, or a wait with no commit), so a vblank is
    a flip only when a non-cursor plane was armed since the previous one.
    """
    arms = [when for when, name in planes if "cursor" not in name]
    flips, index = [], 0
    for when, seq in vblanks:
        armed = False
        while index < len(arms) and arms[index] <= when:
            armed = True
            index += 1
        if armed:
            flips.append((when, seq))
    return flips


def parse_trace_arms(lines, pipe="A"):
    """(time, plane) of every plane arm on the pipe: when the compositor committed."""
    arms = []
    for line in lines:
        match = LINE.match(line)
        if match and match["event"] == "intel_plane_update_arm":
            found = PIPE.search(match["body"])
            plane = PLANE.search(match["body"])
            if found and found["pipe"] == pipe:
                arms.append((float(match["ts"]), plane["plane"].strip() if plane else "?"))
    return arms


def parse_trace_kms(lines, pipe="A"):
    """Atomic ioctls and pipe-update markers.

    Returns (ioctls, starts, evaded): ioctls are (time, comm) of every atomic
    ioctl entry on any task; starts and evaded are the times of
    intel_pipe_update_start and intel_pipe_update_vblank_evaded on the pipe.
    """
    ioctls, starts, evaded = [], [], []
    for line in lines:
        match = LINE.match(line)
        if not match:
            continue
        event, body = match["event"], match["body"]
        if event in IOCTL_EVENTS:
            if IOCTL_CMD.search(body):
                ioctls.append((float(match["ts"]), match["task"]))
        elif event in ("intel_pipe_update_start", "intel_pipe_update_vblank_evaded"):
            found = PIPE.search(body)
            if found and found["pipe"] == pipe:
                (starts if event == "intel_pipe_update_start" else evaded).append(
                    float(match["ts"]))
    return sorted(ioctls), sorted(starts), sorted(evaded)


def parse_trace_fences(lines):
    """(time, driver, timeline) of every dma_fence_signaled event, in time order."""
    fences = []
    for line in lines:
        match = LINE.match(line)
        if match and match["event"] == "dma_fence_signaled":
            found = FENCE.search(match["body"])
            if found:
                fences.append((float(match["ts"]), found["driver"], found["timeline"]))
    return sorted(fences)


def parse_trace_fences_full(lines):
    """(time, driver, timeline, context, seqno) of every dma_fence_signaled event."""
    fences = []
    for line in lines:
        match = LINE.match(line)
        if match and match["event"] == "dma_fence_signaled":
            found = FENCE.search(match["body"])
            if found:
                fences.append((float(match["ts"]), found["driver"], found["timeline"],
                               int(found["context"]), int(found["seqno"])))
    return sorted(fences)


def parse_trace_shell(lines):
    """The compositor main thread's wakeups, CPU slices and GPU submissions.

    Returns a dict of sorted time lists: wakeups are (time, waker task) of
    events that woke a task named exactly gnome-shell, from sched_waking when
    the trace has it (logged by the waker) and otherwise sched_wakeup; switch_in
    and switch_out are when that thread got and left a CPU; execbuffers are
    the times gnome-shell issued an i915 execbuffer ioctl.
    """
    wakeups, wakings, switch_in, switch_out, execbuffers = [], [], [], [], []
    for line in lines:
        match = LINE.match(line)
        if not match:
            continue
        event, body = match["event"], match["body"]
        when = float(match["ts"])
        if event in ("sched_wakeup", "sched_waking"):
            found = WAKEUP.search(body)
            if found and found["comm"] == SHELL_COMM:
                (wakings if event == "sched_waking" else wakeups).append(
                    (when, match["task"]))
        elif event == "sched_switch":
            found = SWITCH.search(body)
            if found:
                if found["next_comm"] == SHELL_COMM:
                    switch_in.append(when)
                if found["prev_comm"] == SHELL_COMM:
                    switch_out.append(when)
        elif event in IOCTL_EVENTS and match["task"] == SHELL_COMM:
            found = FB_IOCTL.search(body)
            if found and found["cmd"].lower() in EXEC_IOCTL_CMDS:
                execbuffers.append(when)
    return {"wakeups": sorted(wakings or wakeups), "switch_in": sorted(switch_in),
            "switch_out": sorted(switch_out), "execbuffers": sorted(execbuffers)}


def parse_trace_commit_work(lines):
    """Times i915's commit work item was queued and started, in time order."""
    queued, started = [], []
    for line in lines:
        match = LINE.match(line)
        if not match or COMMIT_WORK not in match["body"]:
            continue
        if match["event"] == "workqueue_queue_work":
            queued.append(float(match["ts"]))
        elif match["event"] == "workqueue_execute_start":
            started.append(float(match["ts"]))
    return sorted(queued), sorted(started)


FB_IOCTL = re.compile(r"\bcmd: (?:0x)?(?P<cmd>[0-9a-f]{8})\b", re.I)


def parse_trace_fb_ioctls(lines):
    """Counts of framebuffer create/remove ioctls per calling task."""
    counts = {}
    for line in lines:
        match = LINE.match(line)
        if not match or match["event"] not in IOCTL_EVENTS:
            continue
        found = FB_IOCTL.search(match["body"])
        name = FB_IOCTL_CMDS.get(found["cmd"].lower()) if found else None
        if name:
            per_task = counts.setdefault(match["task"], {})
            per_task[name] = per_task.get(name, 0) + 1
    return counts


def parse_trace_kms_sleeps(lines):
    """Sleeps of the KMS thread from sched_switch, sched_wakeup and stack lines.

    Returns dicts in time order with start (switch-out time), state (the
    prev_state, such as D, S or R+), stack (function names, innermost first,
    from the " => func" lines the stacktrace trigger prints after the switch),
    waker (comm of the task that emitted the wakeup), woken (wakeup time) and
    end: the switch-in time when the trace shows one, else the wakeup time,
    else None (a preemption, or a trace that ends first).
    """
    sleeps, open_by_pid = [], {}
    last = collecting = None   # the sleep whose stack lines may follow
    for line in lines:
        head = STACK_HEAD.match(line)
        if head:
            collecting = last if last and last["pid"] == int(head["pid"]) else None
            continue
        frame = STACK_FRAME.match(line)
        if frame:
            if collecting is not None:
                collecting["stack"].append(frame["func"])
            continue
        last = collecting = None
        match = LINE.match(line)
        if not match:
            continue
        when = float(match["ts"])
        if match["event"] == "sched_switch":
            found = SWITCH.search(match["body"])
            if not found:
                continue
            came = open_by_pid.pop(int(found["next_pid"]), None)
            if came is not None:
                came["end"] = when
            if found["prev_comm"] == KMS_COMM:
                pid = int(found["prev_pid"])
                sleep = {"pid": pid, "start": when, "state": found["state"],
                         "stack": [], "waker": None, "woken": None, "end": None}
                sleeps.append(sleep)
                open_by_pid[pid] = last = sleep
        elif match["event"] == "sched_wakeup":
            found = WAKEUP.search(match["body"])
            sleep = open_by_pid.get(int(found["pid"])) if found else None
            if sleep is not None and found["comm"] == KMS_COMM and sleep["woken"] is None:
                sleep["woken"], sleep["waker"] = when, match["task"]
                sleep["end"] = when
    for sleep in sleeps:
        del sleep["pid"]
    return sorted(sleeps, key=lambda sleep: sleep["start"])


def kms_stack_signature(stack):
    """First KMS_STACK_FRAMES frames of STACK without the scheduler's own."""
    frames = [name for name in stack
              if name not in KMS_SCHED_FRAMES and not name.startswith("preempt_schedule")]
    return tuple(frames[:KMS_STACK_FRAMES])


def kms_ioctl_sleeps(ioctls, queued, sleeps):
    """Where the KMS thread sleeps between an atomic ioctl and its commit queue.

    IOCTLS are the atomic-ioctl times of the KMS thread, QUEUED the times the
    commit work item was queued, SLEEPS from parse_trace_kms_sleeps. Each ioctl
    owns the window up to the first queue after it, bounded by the next ioctl
    and IOCTL_MAX_GAP_MS; an ioctl without a queue in its window is skipped. A
    sleep counts when it starts in the window, clipped at the queue. Returns
    None without a window. sleep_ms and queue_share_p50 cover the ioctls that
    slept; top_stacks ranks stack signatures by total sleep time.
    """
    if not ioctls or not queued:
        return None
    sleeps = [sleep for sleep in sleeps if sleep["end"] is not None]
    starts = [sleep["start"] for sleep in sleeps]
    windows, totals, shares, runnable, preempted = 0, [], [], [], 0
    by_stack = {}
    for index, ioctl in enumerate(ioctls):
        found = bisect.bisect_left(queued, ioctl)
        limit = ioctl + IOCTL_MAX_GAP_MS / 1000
        if index + 1 < len(ioctls):
            limit = min(limit, ioctls[index + 1])
        if found == len(queued) or queued[found] >= limit:
            continue
        queue = queued[found]
        windows += 1
        total = 0.0
        inside = sleeps[bisect.bisect_left(starts, ioctl):bisect.bisect_right(starts, queue)]
        for sleep in inside:
            spent = 1000 * (min(sleep["end"], queue) - sleep["start"])
            total += spent
            if sleep["state"].startswith("R"):
                preempted += 1
            elif sleep["woken"] is not None and sleep["end"] > sleep["woken"]:
                runnable.append(1000 * (sleep["end"] - sleep["woken"]))
            entry = by_stack.setdefault(kms_stack_signature(sleep["stack"]),
                                        {"ms": [], "wakers": Counter()})
            entry["ms"].append(spent)
            entry["wakers"][sleep["waker"] or "?"] += 1
        if inside:
            totals.append(total)
            shares.append(total / (1000 * (queue - ioctl)) if queue > ioctl else 0.0)
    if not windows:
        return None
    ranked = sorted(by_stack.items(), key=lambda item: -sum(item[1]["ms"]))
    return {"ioctls": windows, "with_sleep": len(totals),
            "sleep_ms": stat_block(totals, percentiles=True),
            "queue_share_p50": round(statistics.median(shares), 4) if shares else None,
            "preempted": preempted,
            "wake_to_run_ms": stat_block(runnable, percentiles=True),
            "top_stacks": [{"stack": list(stack), "count": len(entry["ms"]),
                            "total_ms": round(sum(entry["ms"]), 4),
                            "median_ms": round(statistics.median(entry["ms"]), 4),
                            "waker": entry["wakers"].most_common(1)[0][0]}
                           for stack, entry in ranked[:KMS_STACK_TOP]]}


def commit_work_statistics(main_times, arms, queued, started, starts, fences):
    """Split each arm's ioctl-to-arm time at the commit work item.

    ioctl -> queued (the ioctl's own work), queued -> started (worker
    scheduling), started -> pipe update start (waits inside the commit: buffer
    fences, the previous commit, display power) and the share of those waits
    in which a fence signalled after the work started, with the gap from that
    fence to the pipe update.
    """
    if not main_times or not queued or not started:
        return None
    to_queue, scheduling, in_work, fence_gap = [], [], [], []
    fence_times = [when for when, _, _ in fences]
    for arm in arms:
        ioctl = last_before(main_times, arm)
        if ioctl is None or 1000 * (arm - ioctl) > IOCTL_MAX_GAP_MS:
            continue
        index = bisect.bisect_left(queued, ioctl)
        if index == len(queued) or queued[index] > arm:
            continue
        queue = queued[index]
        index = bisect.bisect_left(started, queue)
        if index == len(started) or started[index] > arm:
            continue
        start = started[index]
        to_queue.append(1000 * (queue - ioctl))
        scheduling.append(1000 * (start - queue))
        update = last_before(starts, arm) if starts else None
        if update is None or update < start:
            continue
        in_work.append(1000 * (update - start))
        last = last_before(fence_times, update)
        if last is not None and last > start:
            fence_gap.append(1000 * (update - last))
    if not scheduling:
        return None
    return {"arms": len(scheduling),
            "ioctl_to_queue_ms": stat_block(to_queue, percentiles=True),
            "queue_to_start_ms": stat_block(scheduling, percentiles=True),
            "start_to_pipe_update_ms": stat_block(in_work, percentiles=True),
            "fence_after_start": len(fence_gap),
            "pipe_update_after_fence_ms": stat_block(fence_gap, percentiles=True)}


def commit_gates(main_times, arms, fences, flips):
    """What released each plane arm after its atomic ioctl.

    The arm waits in the commit for the new buffers' fences and for the
    previous commit on the CRTC to complete. For each arm whose ioctl is known,
    take the latest fence signal and the latest flip completion between the
    ioctl and the arm; the later of the two is the gate when the arm follows it
    within GATE_MS, else the gate is "none" (the commit ran without waiting).
    A busy GPU signals fences often, so a fence gate can be coincidence: the
    gap distributions show whether arms cluster just after the event.
    """
    if not main_times or not fences and not flips:
        return None
    fence_times = [when for when, _, _ in fences]
    flip_times = sorted(when for when, _ in flips)
    rows, fence_gaps, flip_gaps = [], [], []
    for arm in arms:
        ioctl = last_before(main_times, arm)
        if ioctl is None or 1000 * (arm - ioctl) > IOCTL_MAX_GAP_MS:
            continue
        index = bisect.bisect_right(fence_times, arm)
        fence = fences[index - 1] if index and fence_times[index - 1] > ioctl else None
        flip = last_before(flip_times, arm)
        flip = flip if flip is not None and flip > ioctl else None
        if fence:
            fence_gaps.append(1000 * (arm - fence[0]))
        if flip is not None:
            flip_gaps.append(1000 * (arm - flip))
        candidates = [(fence[0], "fence", fence[2]) if fence else None,
                      (flip, "flip", None) if flip is not None else None]
        latest = max((c for c in candidates if c), default=None)
        if latest and 1000 * (arm - latest[0]) <= GATE_MS:
            rows.append((1000 * (arm - ioctl), latest[1], latest[2]))
        else:
            rows.append((1000 * (arm - ioctl), "none", None))

    def block(selected):
        report = {}
        for gate in ("fence", "flip", "none"):
            waits = [wait for wait, kind, _ in selected if kind == gate]
            report[gate] = stat_block(waits, percentiles=True)
        timelines = Counter(name for _, kind, name in selected if kind == "fence")
        report["fence_timelines"] = dict(timelines.most_common(8))
        return report

    report = {"gate_ms": GATE_MS, "arms": len(rows), **block(rows),
              "arm_after_fence_ms": stat_block(fence_gaps, percentiles=True),
              "arm_after_flip_ms": stat_block(flip_gaps, percentiles=True)}
    late = [row for row in rows if row[0] > LATE_MS]
    report["late"] = {"over_ms": LATE_MS, "arms": len(late), **block(late)}
    return report


def stat_block(values, percentiles=False):
    """count, mean, stdev, max (and p50, p95) of a list of ms values; None if empty."""
    if not values:
        return None
    block = {"count": len(values), "mean": round(statistics.fmean(values), 4),
             "stdev": round(statistics.pstdev(values), 4)}
    if percentiles:
        ordered = sorted(values)
        block["p50"] = round(statistics.median(ordered), 4)
        block["p95"] = round(ordered[max(math.ceil(0.95 * len(ordered)) - 1, 0)], 4)
    block["max"] = round(max(values), 4)
    return block


def last_before(times, when):
    """Latest element of sorted TIMES at or before WHEN, else None."""
    index = bisect.bisect_right(times, when)
    return times[index - 1] if index else None


COMPOSITOR_IGNORED_WAKERS = (SHELL_COMM, KMS_COMM, "<idle>")
# The GPU is named by PCI address in the driver or timeline field, or driver=i915.
GPU_DRIVER = "0000:00:02.0"


def compositor_path(ioctls, shell, fences, arms):
    """Split each atomic ioctl's lead time into compositor stages.

    IOCTLS are the atomic ioctl times, SHELL the parse_trace_shell dict,
    FENCES the parse_trace_fences_full rows and ARMS the arm times. For every
    ioctl, within the window since the previous one: the last wakeup of
    gnome-shell by a client (commit arrival), the first gnome-shell
    execbuffer after it (composite submission), the nearest i915 fence signal
    after that (render done) and the first arm at or after the ioctl. A frame
    missing a piece is left out of the stats that need it.
    """
    report = {"ioctls": len(ioctls), "matched": 0}
    wakeups = [(when, waker) for when, waker in shell.get("wakeups", [])
               if waker not in COMPOSITOR_IGNORED_WAKERS]
    wake_times = [when for when, _ in wakeups]
    execs = shell.get("execbuffers", [])
    signals = sorted(row[0] for row in fences
                     if GPU_DRIVER in (row[1], row[2]) or row[1] == "i915")
    arms = sorted(arms)
    series = {"arrival_to_exec_ms": [], "exec_to_fence_ms": [], "fence_to_ioctl_ms": [],
              "ioctl_to_arm_ms": [], "arrival_to_arm_ms": []}
    wakers = Counter()
    previous = None
    for when in sorted(ioctls):
        low, previous = previous, when
        index = bisect.bisect_right(wake_times, when) - 1
        arrival = None
        if index >= 0 and (low is None or wake_times[index] > low):
            arrival = wake_times[index]
            wakers[wakeups[index][1]] += 1
        arm = None
        position = bisect.bisect_left(arms, when)
        if position < len(arms):
            arm = arms[position]
        submit = done = None
        if arrival is not None:
            position = bisect.bisect_left(execs, arrival)
            if position < len(execs) and execs[position] <= when:
                submit = execs[position]
        if submit is not None:
            position = bisect.bisect_left(signals, submit)
            if position < len(signals) and signals[position] <= when:
                done = signals[position]
        if arrival is not None and submit is not None:
            series["arrival_to_exec_ms"].append(1000 * (submit - arrival))
        if submit is not None and done is not None:
            series["exec_to_fence_ms"].append(1000 * (done - submit))
        if done is not None:
            series["fence_to_ioctl_ms"].append(1000 * (when - done))
        if arm is not None:
            series["ioctl_to_arm_ms"].append(1000 * (arm - when))
            if arrival is not None:
                series["arrival_to_arm_ms"].append(1000 * (arm - arrival))
        if None not in (arrival, submit, done, arm):
            report["matched"] += 1
    for name, values in series.items():
        report[name] = stat_block(values, percentiles=True)
    report["arrival_wakers"] = wakers.most_common(5)
    return report


def kms_statistics(ioctls, starts, evaded, arms, span=None, fences=(), flips=(),
                   work=((), ())):
    """Atomic-ioctl cadence, ioctl-to-arm latency, evasion wait and arm gates.

    ARMS are the non-cursor arm times to attribute; SPAN is an optional
    (begin, end) restricting the ioctls whose interval is counted. FENCES and
    FLIPS feed commit_gates. Absent events give None fields.
    """
    report = {"atomic_ioctl": None, "ioctl_to_arm_ms": None, "pipe_update_ms": None,
              "arm_gate": None, "commit_work": None}
    main_times = []
    counted = [i for i in ioctls if not span or span[0] <= i[0] <= span[1]]
    if counted:
        calls = Counter(comm for _, comm in counted)
        main = max(sorted(calls), key=calls.get)
        # Latency lookups use every ioctl of that task, also just before SPAN.
        main_times = [when for when, comm in ioctls if comm == main]
        in_span = [when for when, comm in counted if comm == main]
        gaps = [1000 * (b - a) for a, b in zip(in_span, in_span[1:])]
        report["atomic_ioctl"] = {"main": main, "calls": dict(sorted(calls.items())),
                                  "interval_ms": stat_block(gaps)}
    latency, to_start, waits, unmatched = [], [], [], 0
    for arm in arms:
        ioctl = last_before(main_times, arm)
        if ioctl is not None and 1000 * (arm - ioctl) <= IOCTL_MAX_GAP_MS:
            latency.append(1000 * (arm - ioctl))
        else:
            ioctl = None
        # The update start must belong to this arm's commit: after its ioctl,
        # or within the ioctl gap when no ioctl is known. Commits programmed
        # through the DSB (i915 does so while PSR is off, as under VRR) trace
        # no pipe update, and an older start must not stand in for one.
        begun = last_before(starts, arm)
        floor = ioctl if ioctl is not None else arm - IOCTL_MAX_GAP_MS / 1000
        if begun is None or begun < floor:
            unmatched += 1
            continue
        # Evasion wait: the update's start to the vblank_evaded that follows
        # it, before this arm. Matched in order on the pipe; the frame field
        # can differ between the two events when evasion crosses a vblank.
        done = last_before(evaded, arm)
        if done is not None and done >= begun:
            waits.append(1000 * (done - begun))
        ioctl = last_before(main_times, begun)
        if ioctl is not None and 1000 * (begun - ioctl) <= IOCTL_MAX_GAP_MS:
            to_start.append(1000 * (begun - ioctl))
    report["ioctl_to_arm_ms"] = stat_block(latency, percentiles=True)
    report["arm_gate"] = commit_gates(main_times, arms, fences, flips)
    report["commit_work"] = commit_work_statistics(main_times, arms, *work, starts, fences)
    if waits or to_start:
        report["pipe_update_ms"] = {"evasion": stat_block(waits),
                                    "ioctl_to_start": stat_block(to_start),
                                    "arms_without_update": unmatched}
    return report


def content_flips(flips, planes):
    """Drop flips whose commit touched only cursor planes (no new picture)."""
    kept, cursor_only, index = [], 0, 0
    for when, frame in flips:
        touched = set()
        while index < len(planes) and planes[index][0] <= when:
            touched.add(planes[index][1])
            index += 1
        if touched and all("cursor" in name for name in touched):
            cursor_only += 1
            continue
        kept.append((when, frame))
    return kept, cursor_only


def crc_presentations(crcs):
    """Collapse per-refresh CRCs into (start, refreshes, crc) content segments."""
    segments, lost = [], 0
    for when, frame, crc in crcs:
        if segments and frame is not None and segments[-1][3] is not None:
            gap = (frame - segments[-1][3]) & 0xFFFFFFFF
            if gap != 1:
                lost += max(gap - 1, 0)
        if segments and segments[-1][2] == crc:
            start, count, value, _ = segments[-1]
            segments[-1] = (start, count + 1, value, frame)
        else:
            segments.append((when, 1, crc, frame))
    return [(start, count, crc) for start, count, crc, _ in segments], lost


LONG_HOLD_TIMES_CAP = 200


def summarise(starts, refreshes, rate, tolerance_ms, repeats_returning=0,
              lost_refreshes=0, source="flips", refresh_hz=240):
    """Metrics and verdict for presentation start times of successive frames.

    Besides the run-median metrics, a few fields are measured against the
    source period P = 1000/rate ms rather than the run median:
    `within_1ms_of_period` (|d - P| <= 1.0 ms), `held_over_period_12pct`
    (d > 1.12 P), `collision_fraction` (P + 1.0 < d <= 1.5 P: a panel repeat
    stretched the frame but no whole extra frame was shown), and
    `long_hold_times_s`, the offsets from the first start of each hold
    longer than 1.5 P (at most LONG_HOLD_TIMES_CAP entries). The
    `fixed_refresh_*` fields compare the durations with the best-rounding
    fixed-refresh model at `refresh_hz` (model_departures): departures of two
    or more refreshes (`fixed_refresh_departures`, `..._fraction`) and of one
    or more (`fixed_refresh_departures_ge1`, `..._fraction_ge1`); they are
    computed whatever the run's refresh mode, and a gate decides whether they
    apply. `window_first_s` and `window_last_s` are the first and last start
    on the clock of `starts`, so callers can bound other samples to the window.
    """
    period_ms = 1000.0 / float(rate)
    durations = [1000.0 * (b - a) for a, b in zip(starts, starts[1:])]
    report = {
        "source": source,
        "rate": f"{rate.numerator}/{rate.denominator}",
        "nominal_ms": round(period_ms, 4),
        "tolerance_ms": tolerance_ms,
        "frames": len(durations),
    }
    if len(durations) < 2:
        report["verdict"] = "incomplete"
        report["reason"] = "fewer than three presentations in the window"
        return report
    span_s = starts[-1] - starts[0]
    median = statistics.median(durations)
    off = [i for i, d in enumerate(durations) if abs(d - median) > tolerance_ms]
    long_holds = [i for i, d in enumerate(durations) if d > 1.5 * period_ms]
    expected = span_s * float(rate)
    histogram = Counter(round(d, 1) for d in durations)
    report.update({
        "span_s": round(span_s, 3),
        "expected_frames": round(expected, 1),
        "frame_deficit": round(expected - len(durations), 1),
        "median_ms": round(median, 4),
        "min_ms": round(min(durations), 4),
        "max_ms": round(max(durations), 4),
        "stdev_ms": round(statistics.pstdev(durations), 4),
        "off_median": len(off),
        "long_holds": len(long_holds),
        "returning_content": repeats_returning,
        "lost_refreshes": lost_refreshes,
        "duration_histogram_ms": {str(k): v for k, v in sorted(histogram.items())[:24]},
    })
    n = len(durations)
    report.update({
        "within_1ms_of_period": round(sum(abs(d - period_ms) <= 1.0 for d in durations) / n, 4),
        "held_over_period_12pct": round(sum(d > 1.12 * period_ms for d in durations) / n, 4),
        "collision_fraction": round(
            sum(period_ms + 1.0 < d <= 1.5 * period_ms for d in durations) / n, 4),
        "long_hold_times_s": [round(starts[i] - starts[0], 3)
                              for i in long_holds[:LONG_HOLD_TIMES_CAP]],
    })
    departures = model_departures(starts, rate, refresh_hz)
    report.update({
        "fixed_refresh_hz": refresh_hz,
        "fixed_refresh_departures": departures["departures"],
        "fixed_refresh_departure_fraction": departures["fraction"],
        "fixed_refresh_departures_ge1": departures["departures_ge1"],
        "fixed_refresh_departure_fraction_ge1": departures["fraction_ge1"],
        "window_first_s": round(starts[0], 6),
        "window_last_s": round(starts[-1], 6),
    })
    if refreshes:
        report["refresh_histogram"] = {
            str(k): v for k, v in sorted(Counter(refreshes).items())}
    if off:
        gaps = [starts[b] - starts[a] for a, b in zip(off, off[1:])]
        report["irregular_every_s"] = round(statistics.median(gaps), 3) if gaps else None
        report["first_irregular_s"] = round(starts[off[0]] - starts[0], 3)
    rate_ok = abs(median - period_ms) <= tolerance_ms
    if lost_refreshes:
        report["verdict"] = "incomplete"
        report["reason"] = f"{lost_refreshes} refreshes missing from the CRC stream"
    elif not off and rate_ok and not long_holds and not repeats_returning:
        report["verdict"] = "even"
    else:
        report["verdict"] = "uneven"
        reasons = []
        if not rate_ok:
            reasons.append(f"median {median:.3f} ms differs from the {period_ms:.3f} ms source period")
        if off:
            reasons.append(f"{len(off)} frames off the median by more than {tolerance_ms} ms")
        if long_holds:
            reasons.append(f"{len(long_holds)} holds longer than 1.5 source periods")
        if repeats_returning:
            reasons.append(f"{repeats_returning} earlier pictures shown again")
        report["reason"] = "; ".join(reasons)
    return report


PATTERNS = 16


def decode_patterns(segments, calibration):
    """Map CRC segments to fixture pattern indices and count sequence faults.

    The fixtures show pattern n mod PATTERNS for source frame n, with an
    optional all-white sync flash replacing one frame per second. Successive
    segments must advance by exactly one pattern; a larger step is skipped
    source frames, a backward step is an earlier frame shown again, and a CRC
    outside the calibration is a picture the fixture does not contain.
    """
    lookup = {crc: index for index, crc in enumerate(calibration["patterns"])}
    flash = calibration.get("flash")
    skipped = backward = foreign = flashes = 0
    previous = None   # pattern index of the last known segment
    pending = 0       # segments since then that were flashes
    for _, _, crc in segments:
        if crc == flash:
            flashes += 1
            pending += 1
            continue
        index = lookup.get(crc)
        if index is None:
            foreign += 1
            continue
        if previous is not None:
            # A flash stands in for one source frame, so it consumes one step.
            step = (index - previous - pending) % PATTERNS
            if 0 < step < PATTERNS // 2:
                skipped += step - 1
            else:
                backward += 1   # same or earlier pattern after an interruption
        previous, pending = index, 0
    return {"skipped_frames": skipped, "shown_again": backward,
            "foreign_pictures": foreign, "sync_flashes": flashes}


def analyze(lines, rate, pipe="A", skip_s=5.0, window_s=None,
            tolerance_ms=DEFAULT_TOLERANCE_MS, calibration=None, tail_s=0.0):
    """Cadence report for one trace; `tail_s` also ends the window that many
    seconds before the last presentation."""
    lines_cache = list(lines)
    flips, planes, crcs, flip_source = parse_trace_source(lines_cache, pipe)
    all_flips = flips   # a cursor-only commit still completes before the next one
    flips, cursor_only = content_flips(flips, planes)
    decoded = None
    if crcs:
        segments, lost = crc_presentations(crcs)
        if segments:
            begin = segments[0][0] + skip_s
            end = begin + window_s if window_s else math.inf
            if tail_s:
                end = min(end, segments[-1][0] - tail_s)
            segments = [seg for seg in segments if begin <= seg[0] <= end]
        returning = 0
        if calibration:
            decoded = decode_patterns(segments, calibration)
            returning = decoded["shown_again"]
        rows = [(start, count) for start, count, _ in segments]
        source = "crc"
    else:
        lost, returning = 0, 0
        frames = [frame for _, frame in flips]
        rows = [(when, ((b - a) & 0xFFFFFFFF) if a is not None and b is not None else None)
                for (when, a), b in zip(flips, frames[1:] + [None])]
        if rows:
            begin = rows[0][0] + skip_s
            end = begin + window_s if window_s else math.inf
            if tail_s:
                end = min(end, rows[-1][0] - tail_s)
            rows = [row for row in rows if begin <= row[0] <= end]
        source = "flips"
    starts = [row[0] for row in rows]
    refreshes = [row[1] for row in rows[:-1] if row[1] is not None]
    report = summarise(starts, refreshes, rate, tolerance_ms, returning, lost, source)
    report["pipe"] = pipe
    report["cursor_only_flips"] = cursor_only
    report["flip_source"] = flip_source
    if flip_source == "vblank-latched":
        report["flip_source_note"] = VRR_NOTE
    arms = [when for when, name in parse_trace_arms(lines_cache, pipe) if "cursor" not in name] \
        if lines_cache else []
    span = None
    if len(arms) > 20:
        trim = arms[len(arms) // 10: -(len(arms) // 10)]
        gaps = [1000 * (b - a) for a, b in zip(trim, trim[1:])]
        report["arm_interval_ms"] = {"median": round(statistics.median(gaps), 4),
                                     "stdev": round(statistics.pstdev(gaps), 4),
                                     "min": round(min(gaps), 3), "max": round(max(gaps), 3)}
        arms, span = trim, (trim[0], trim[-1])   # same window for the KMS statistics
    report.update(kms_statistics(*parse_trace_kms(lines_cache, pipe), arms, span,
                                 parse_trace_fences(lines_cache), all_flips,
                                 parse_trace_commit_work(lines_cache)))
    try:
        report["compositor_path"] = compositor_path(
            [when for when, comm in parse_trace_kms(lines_cache, pipe)[0]
             if comm == KMS_COMM],
            parse_trace_shell(lines_cache), parse_trace_fences_full(lines_cache),
            [when for when, name in parse_trace_arms(lines_cache, pipe)
             if "cursor" not in name])
    except (ValueError, TypeError, KeyError):
        report["compositor_path"] = {"ioctls": 0, "matched": 0}
    fb_calls = parse_trace_fb_ioctls(lines_cache)
    if fb_calls:
        report["fb_ioctls"] = fb_calls
    sleeps = parse_trace_kms_sleeps(lines_cache)
    if sleeps:
        ioctls = parse_trace_kms(lines_cache, pipe)[0]
        if ioctls:
            main = Counter(comm for _, comm in ioctls).most_common(1)[0][0]
            found = kms_ioctl_sleeps([when for when, comm in ioctls if comm == main],
                                     parse_trace_commit_work(lines_cache)[0], sleeps)
            if found:
                report["kms_ioctl_sleeps"] = found
    report["crc_refreshes"] = len(crcs)
    if crcs:
        report["distinct_crcs"] = len({crc for _, _, crc in crcs})
        report["content_identity"] = "decoded" if calibration else "change-only"
    if decoded:
        report.update(decoded)
        if report["verdict"] == "even" and (decoded["skipped_frames"] or decoded["foreign_pictures"]):
            report["verdict"] = "uneven"
            report["reason"] = (f"{decoded['skipped_frames']} skipped source frames, "
                                f"{decoded['foreign_pictures']} pictures outside the fixture")
    return report


def calibrate(lines, first_pattern=0, pipe="A", flash_position=None):
    """Calibration from a frame-stepped capture: distinct CRCs in step order."""
    _, _, crcs = parse_trace(lines, pipe)
    segments, _ = crc_presentations(crcs)
    order = []
    for _, _, crc in segments:
        if not order or order[-1] != crc:
            order.append(crc)
    flash = None
    if flash_position is not None:
        flash = order[flash_position]   # the flash stands in for that step's frame
    patterns = [None] * PATTERNS
    for k, crc in enumerate(order):
        if k == flash_position:
            continue
        index = (first_pattern + k) % PATTERNS
        if patterns[index] is None:
            patterns[index] = crc
        elif patterns[index] != crc:
            raise SystemExit(f"step {k} does not repeat the cycle; was a frame skipped while stepping?")
    if None in patterns:
        raise SystemExit(f"only {PATTERNS - patterns.count(None)} patterns seen; step through all {PATTERNS}")
    if len(set(patterns)) != PATTERNS or flash in patterns:
        raise SystemExit("two pictures share a CRC; the pipe CRC cannot tell them apart")
    return {"schema": "cadence-crc-calibration-v1", "pipe": pipe,
            "patterns": patterns, "flash": flash}


def model(rate, seconds, refresh_hz=None, vrr_min_hz=None, vrr_max_hz=None,
          multiplier=1, phase=0.37, jitter_ms=0.0, seed=1):
    """Presentation starts of each source frame under a timing model.

    Fixed refresh: a frame first appears at the first refresh at or after its
    due time. VRR: a flip latches once the minimum frame time has passed since
    the last refresh began; with no flip by the maximum frame time the
    hardware repeats the current picture, and a flip then waits for that
    repeat's minimum frame time. `multiplier` > 1 models a compositor that
    re-presents each frame at an even 1/multiplier of the source period.
    `jitter_ms` adds a uniform, seeded error to each commit time.
    """
    noise = random.Random(seed)
    period = 1.0 / float(rate)
    count = int(seconds * float(rate))
    starts = []
    if refresh_hz:
        tick = 1.0 / refresh_hz
        for k in range(count):
            due = k * period + phase * tick
            starts.append(math.ceil(due / tick - 1e-9) * tick)
        return starts
    shortest, longest = 1.0 / vrr_max_hz, 1.0 / vrr_min_hz
    begun = -longest
    for k in range(count):
        for step in range(multiplier):
            due = k * period + step * period / multiplier
            due += noise.uniform(-jitter_ms, jitter_ms) / 1000.0
            while due - begun > longest + 1e-12:
                begun += longest          # hardware repeat at the VRR floor
            start = max(due, begun + shortest)
            begun = start
            if step == 0:
                starts.append(start)
    return starts


def fitted_phase(starts, rate, refresh_hz=240):
    """Phase (in refreshes, 0..1) of the fixed-refresh model that fits `starts`.

    Under the model, frame k starts at the first refresh at or after its due
    time kP + phi on the grid through the first start, so x_k = s_k - s_0 - kP
    lies in [phi, phi + refresh). phi is the lower end of the refresh-wide
    interval holding the most x_k: exact for a run that follows the model,
    and a majority fit when drops, stalls or clock drift move some starts.
    """
    tick = 1.0 / refresh_hz
    period = 1.0 / float(rate)
    xs = sorted(s - starts[0] - k * period for k, s in enumerate(starts))
    best, lower, j = -1, 0.0, 0
    for i, x in enumerate(xs):
        j = max(j, i)
        while j < len(xs) and xs[j] < x + tick - 1e-7:
            j += 1
        if j - i > best:
            best, lower = j - i, x
    return ((lower - 1e-7) / tick) % 1.0


def model_departures(starts, rate, refresh_hz=240):
    """Presentations whose duration departs from the fixed-refresh model.

    The model (`model` with `refresh_hz`) shows source frame k at the first
    refresh at or after its due time, so each modelled duration is a whole
    number of refreshes and, for one source rate, takes at most two adjacent
    values. The phase of the due times against the refresh grid is fitted to
    the starts (fitted_phase: the best rounding). A presentation
    departs when its duration differs from the modelled duration at the same
    position by more than one refresh period, the difference counted in whole
    refreshes (round(|d - m| / refresh) > 1): presentations on a fixed-refresh
    grid are quantised, so this is two or more refreshes and is not moved by
    timestamp noise. `departures_ge1` counts differences of one or more whole
    refreshes (round(|d - m| / refresh) >= 1), which also catches single
    panel repeats and beats moved by one refresh; clock drift between source
    and panel moves beats too, so that count is for comparison against a
    stock run rather than an absolute bound.
    Returns {"departures", "fraction", "departures_ge1", "fraction_ge1",
    "phase", "frames"}.
    """
    durations = [b - a for a, b in zip(starts, starts[1:])]
    if not durations:
        return {"departures": 0, "fraction": None, "departures_ge1": 0,
                "fraction_ge1": None, "phase": None, "frames": 0}
    tick = 1.0 / refresh_hz
    phase = fitted_phase(starts, rate, refresh_hz)
    ideal = model(rate, (len(durations) + 2) / float(rate), refresh_hz=refresh_hz, phase=phase)
    modelled = [b - a for a, b in zip(ideal, ideal[1:])][:len(durations)]
    steps = [round(abs(d - m) / tick) for d, m in zip(durations, modelled)]
    count = sum(1 for k in steps if k > 1)
    ge1 = sum(1 for k in steps if k >= 1)
    return {"departures": count, "fraction": round(count / len(durations), 4),
            "departures_ge1": ge1, "fraction_ge1": round(ge1 / len(durations), 4),
            "phase": round(phase, 4), "frames": len(durations)}


def lfc_multiplier(rate, vrr_min_hz, vrr_max_hz, margin=0.1):
    """Smallest even repeat count keeping the refresh clear of both VRR limits."""
    for k in range(1, 64):
        hz = float(rate) * k
        if vrr_min_hz * (1 + margin) <= hz <= vrr_max_hz * (1 - margin / 10):
            return k
    return None


def crtc_properties(card=0, crtc_id=None):
    """Read-only libdrm query of CRTC properties: {crtc_id: {name: value}}.

    Uses the unprivileged property ioctls on /dev/dri/cardN; it does not take
    DRM master and changes nothing. Returns {} when libdrm is unavailable.
    """
    import ctypes
    import ctypes.util

    class Res(ctypes.Structure):
        _fields_ = [("count_fbs", ctypes.c_int), ("fbs", ctypes.POINTER(ctypes.c_uint32)),
                    ("count_crtcs", ctypes.c_int), ("crtcs", ctypes.POINTER(ctypes.c_uint32)),
                    ("count_connectors", ctypes.c_int), ("connectors", ctypes.POINTER(ctypes.c_uint32)),
                    ("count_encoders", ctypes.c_int), ("encoders", ctypes.POINTER(ctypes.c_uint32)),
                    ("min_width", ctypes.c_uint32), ("max_width", ctypes.c_uint32),
                    ("min_height", ctypes.c_uint32), ("max_height", ctypes.c_uint32)]

    class Props(ctypes.Structure):
        _fields_ = [("count_props", ctypes.c_uint32), ("props", ctypes.POINTER(ctypes.c_uint32)),
                    ("prop_values", ctypes.POINTER(ctypes.c_uint64))]

    class Prop(ctypes.Structure):
        _fields_ = [("prop_id", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                    ("name", ctypes.c_char * 32)]

    name = ctypes.util.find_library("drm")
    if not name:
        return {}
    drm = ctypes.CDLL(name)
    drm.drmModeGetResources.restype = ctypes.POINTER(Res)
    drm.drmModeObjectGetProperties.restype = ctypes.POINTER(Props)
    drm.drmModeGetProperty.restype = ctypes.POINTER(Prop)
    fd = os.open(f"/dev/dri/card{card}", os.O_RDONLY | os.O_CLOEXEC)
    result = {}
    try:
        res = drm.drmModeGetResources(fd)
        if not res:
            return {}
        ids = [res.contents.crtcs[i] for i in range(res.contents.count_crtcs)]
        drm.drmModeFreeResources(res)
        for cid in ids:
            if crtc_id is not None and cid != crtc_id:
                continue
            props = drm.drmModeObjectGetProperties(fd, cid, 0xcccccccc)
            if not props:
                continue
            values = {}
            for i in range(props.contents.count_props):
                prop = drm.drmModeGetProperty(fd, props.contents.props[i])
                if prop:
                    values[prop.contents.name.decode()] = props.contents.prop_values[i]
                    drm.drmModeFreeProperty(prop)
            drm.drmModeFreeObjectProperties(props)
            result[cid] = values
    finally:
        os.close(fd)
    return result


def tracefs_write(path, value):
    with open(path, "w") as handle:
        handle.write(value)


def display_snapshot(card):
    root = DRI_DEBUGFS / str(card)
    snapshot = {"time_mono": time.monotonic()}
    try:
        snapshot["crtc_properties"] = {str(k): v for k, v in crtc_properties(card).items()}
    except OSError as exc:
        snapshot["crtc_properties"] = f"unreadable: {exc}"
    for name in ("i915_display_info", "i915_edp_psr_status"):
        try:
            snapshot[name] = (root / name).read_text(errors="replace")
        except OSError as exc:
            snapshot[name] = f"unreadable: {exc}"
    for connector in sorted(root.glob("*/vrr_range")):
        try:
            snapshot[f"{connector.parent.name}/vrr_range"] = connector.read_text().strip()
        except OSError:
            continue  # disconnected connectors report no range
    return snapshot


# ACTIVE and MODE_ID are atomic-only properties: the legacy property ioctls
# behind crtc_properties() do not return them, so a mode change is decided
# from the "uapi:" line of each CRTC in i915_display_info instead.
LIFECYCLE_CRTC_PROPS = ("VRR_ENABLED",)
CRTC_BLOCK = re.compile(r"^\[CRTC:(?P<id>\d+):[^\]]*\]:", re.M)
UAPI_LINE = re.compile(r"^\s*uapi:\s*enable=(?P<enable>\w+),\s*active=(?P<active>\w+),\s*"
                       r"mode=\"(?P<mode>[^\"]*)\":(?P<timing>.*)$", re.M)
LIFECYCLE_BLOBS = ("i915_display_info", "i915_edp_psr_status")
DEFAULT_MONITORS_XML = Path.home() / ".config" / "monitors.xml"


def parse_uapi_modes(text):
    """{crtc_id: {enable, active, mode}} from i915_display_info; None if unreadable."""
    if not isinstance(text, str) or text.startswith("unreadable"):
        return None
    modes = {}
    blocks = list(CRTC_BLOCK.finditer(text))
    for i, block in enumerate(blocks):
        end = blocks[i + 1].start() if i + 1 < len(blocks) else len(text)
        uapi = UAPI_LINE.search(text, block.end(), end)
        if uapi:
            # The name alone cannot tell this panel's 240 Hz and 60 Hz timings
            # apart (both are "2560x1600"), so the userspace timing line is
            # compared too. VRR does not change the uapi mode.
            modes[block["id"]] = {"enable": uapi["enable"], "active": uapi["active"],
                                  "mode": uapi["mode"],
                                  "timing": " ".join(uapi["timing"].split())}
    return modes


def active_crtc(capture):
    """The CRTC id (string) driving the panel in a capture, or None.

    CRTC object ids are assigned at driver load and may differ between
    kernels, so the id is read from the capture's own i915_display_info.
    The panel is the only output on the traced card (the external connector
    is on another GPU). None when no CRTC, or more than one, is active: the
    caller must then treat the VRR state as unknown.
    """
    for key in ("before", "after"):
        modes = parse_uapi_modes((capture.get(key) or {}).get("i915_display_info")) or {}
        active = [crtc for crtc, mode in modes.items() if mode["active"] == "yes"]
        if active:
            return active[0] if len(active) == 1 else None
    return None


def longest_on(samples, crtc):
    """Seconds spanned by the longest unbroken row of VRR_ENABLED=1 samples."""
    longest, start = 0.0, None
    for sample in samples:
        if any(str(c) == crtc and value == 1 for c, value in sample[1:]):
            start = sample[0] if start is None else start
            longest = max(longest, sample[0] - start)
        else:
            start = None
    return round(longest, 3)


def vrr_validity(capture, min_on_s=None):
    """Whether a fullscreen run ever showed VRR_ENABLED=1 on the panel's CRTC.

    With MIN_ON_S (the matrix preflight) VRR must also be off in the first
    sample, taken before the player starts, and then stay on for that long.
    """
    samples = capture.get("vrr_samples", [])
    crtc = active_crtc(capture)
    on = crtc is not None and any(str(c) == crtc and value == 1
                                  for sample in samples for c, value in sample[1:])
    doc = {"expect_vrr": True, "crtc": None if crtc is None else int(crtc),
           "samples": len(samples), "valid": on}
    if crtc is None:
        doc["reason"] = "the panel's CRTC could not be identified from i915_display_info"
    elif not on:
        doc["reason"] = f"fullscreen run never showed VRR_ENABLED=1 on CRTC {crtc}"
    elif min_on_s is not None:
        doc["longest_on_s"] = longest_on(samples, crtc)
        if any(str(c) == crtc and value == 1 for c, value in samples[0][1:]):
            doc.update(valid=False, reason="VRR was already on before the player started")
        elif doc["longest_on_s"] < min_on_s:
            doc.update(valid=False, reason=f"VRR stayed on for {doc['longest_on_s']} s, "
                                           f"less than {min_on_s} s")
    return doc


def file_identity(path):
    """sha256 and size of PATH; a missing or unreadable file is recorded as such."""
    path = Path(path)
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return {"path": str(path), "state": "missing"}
    except OSError as exc:
        return {"path": str(path), "state": f"unreadable: {exc}"}
    return {"path": str(path), "state": "present",
            "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def lifecycle_snapshot(card=0, monitors_xml=None):
    """display_snapshot plus the identity of monitors.xml (read-only)."""
    snapshot = display_snapshot(card)
    snapshot["monitors_xml"] = file_identity(monitors_xml or DEFAULT_MONITORS_XML)
    return snapshot


def lifecycle_compare(before, after, journal_text=None):
    """Compare two lifecycle snapshots (AC-4, design section 8).

    Fails on a change to VRR_ENABLED on any CRTC, on a change to a CRTC's
    uapi enable, active, mode name or timing in i915_display_info (or when that file
    is unreadable in either snapshot), on a
    monitors.xml change, on a change to any connector vrr_range, or on any
    non-empty journal line. time_mono and the free-text blobs are reported
    but never decide the verdict.
    """
    differences = []

    def diff(kind, key, b, a):
        differences.append({"kind": kind, "key": key, "before": b, "after": a})

    cb, ca = before.get("crtc_properties"), after.get("crtc_properties")
    if not isinstance(cb, dict) or not isinstance(ca, dict):
        if cb != ca:
            diff("crtc_properties", "snapshot", cb, ca)
        elif not isinstance(cb, dict):
            diff("crtc_properties", "snapshot", cb, ca)  # unreadable: nothing was compared
    else:
        for crtc in sorted(set(cb) | set(ca)):
            pb, pa = cb.get(crtc), ca.get(crtc)
            if pb is None or pa is None:
                diff("crtc", crtc, pb is not None, pa is not None)
                continue
            for prop in LIFECYCLE_CRTC_PROPS:
                if pb.get(prop) != pa.get(prop):
                    diff("crtc_property", f"{crtc}/{prop}", pb.get(prop), pa.get(prop))
    modes_b = parse_uapi_modes(before.get("i915_display_info"))
    modes_a = parse_uapi_modes(after.get("i915_display_info"))
    if not modes_b or not modes_a:
        diff("mode", "i915_display_info", "readable" if modes_b else "unreadable or no CRTC uapi line",
             "readable" if modes_a else "unreadable or no CRTC uapi line")
    else:
        for crtc in sorted(set(modes_b) | set(modes_a), key=int):
            ub, ua = modes_b.get(crtc), modes_a.get(crtc)
            if ub is None or ua is None:
                diff("mode", f"crtc {crtc}", ub, ua)
                continue
            for field in ("enable", "active", "mode", "timing"):
                if ub[field] != ua[field]:
                    diff("mode", f"crtc {crtc}/{field}", ub[field], ua[field])
    mb, ma = before.get("monitors_xml"), after.get("monitors_xml")
    if mb != ma:
        diff("monitors_xml", "monitors.xml", mb, ma)
    for key in sorted(k for k in set(before) | set(after) if k.endswith("/vrr_range")):
        if before.get(key) != after.get(key):
            diff("vrr_range", key, before.get(key), after.get(key))
    journal_lines = [ln for ln in (journal_text or "").splitlines() if ln.strip()]
    if journal_lines:
        diff("journal", "non-empty lines", None, journal_lines)
    return {
        "verdict": "fail" if differences else "pass",
        "differences": differences,
        "informational": {
            "blobs_changed": {k: before.get(k) != after.get(k) for k in LIFECYCLE_BLOBS},
            "time_mono": [before.get("time_mono"), after.get("time_mono")],
        },
        "journal_checked": journal_text is not None,
    }


def enable_optional_events(instance, optional=OPTIONAL_EVENTS):
    """Enable each optional event that exists; return (enabled, unavailable).

    A filter is written before its event is enabled. An event whose directory
    is missing, or whose filter or enable write fails, is unavailable (a
    filter already written for it is cleared again).
    """
    enabled, unavailable = [], []
    for event in optional:
        directory = Path(instance) / "events" / event
        try:
            if not directory.is_dir():
                raise FileNotFoundError(directory)
            if event in OPTIONAL_FILTERS:
                tracefs_write(directory / "filter", OPTIONAL_FILTERS[event])
            tracefs_write(directory / "enable", "1")
            if event in OPTIONAL_TRIGGERS:
                tracefs_write(directory / "trigger", OPTIONAL_TRIGGERS[event])
        except OSError:
            unavailable.append(event)
            try:
                tracefs_write(directory / "enable", "0")
            except OSError:
                pass
            clear_event_filter(instance, event)
            continue
        enabled.append(event)
    return enabled, unavailable


def clear_event_filter(instance, event):
    if event not in OPTIONAL_FILTERS:
        return
    try:
        tracefs_write(Path(instance) / "events" / event / "filter", "0")
    except OSError:
        pass


def remove_event_triggers(instance, events):
    """Remove the OPTIONAL_TRIGGERS of EVENTS, which must go before the instance."""
    for event in events:
        if event in OPTIONAL_TRIGGERS:
            try:
                tracefs_write(Path(instance) / "events" / event / "trigger",
                              "!" + OPTIONAL_TRIGGERS[event])
            except OSError:
                pass


def clock_offset():
    """CLOCK_REALTIME minus CLOCK_MONOTONIC in seconds, read back to back.

    The trace uses the mono clock; WAYLAND_DEBUG timestamps use wall time.
    The bracket width bounds the error of the offset.
    """
    first = time.monotonic()
    real = time.time()
    second = time.monotonic()
    return {"realtime_minus_monotonic": round(real - (first + second) / 2, 6),
            "bracket_us": round((second - first) * 1e6, 1)}


def capture(output, seconds, card=0, crc_crtc=None, buffer_kb=16384):
    """Record the events into OUTPUT/trace.txt; always remove the instance."""
    output = Path(output).resolve()
    in_checkout = (PROJECT_ROOT / ".git").exists()
    if in_checkout and (PROJECT_ROOT in output.parents or output == PROJECT_ROOT):
        raise SystemExit("capture output belongs outside the repository")
    output.mkdir(parents=True, exist_ok=False)
    instance = TRACEFS / "instances" / f"presentation-cadence-{os.getpid()}"
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    header = {"schema": "presentation-cadence-capture-v1", "seconds": seconds,
              "card": card, "crc_crtc": crc_crtc, "events": list(EVENTS),
              "before": display_snapshot(card),
              "clock_offset_start": clock_offset()}
    crc_lines = []
    optional_enabled = []
    instance.mkdir()
    try:
        tracefs_write(instance / "trace_clock", "mono")
        tracefs_write(instance / "buffer_size_kb", str(buffer_kb))
        for event in EVENTS:
            tracefs_write(instance / "events" / event / "enable", "1")
        optional_enabled, unavailable = enable_optional_events(instance)
        header["events"] = list(EVENTS) + optional_enabled
        header["unavailable_events"] = unavailable
        crc_thread = None
        if crc_crtc is not None:
            data = DRI_DEBUGFS / str(card) / f"crtc-{crc_crtc}" / "crc" / "data"

            def drain():
                with open(data, "rb", buffering=0) as handle:
                    while not stop.is_set():
                        chunk = handle.read(4096)
                        if chunk:
                            crc_lines.append(chunk)
            crc_thread = threading.Thread(target=drain, daemon=True)
            crc_thread.start()
        vrr_samples = header.setdefault("vrr_samples", [])

        def sample_vrr():
            while not stop.is_set():
                try:
                    props = crtc_properties(card)
                except OSError:
                    props = {}
                vrr_samples.append([round(time.monotonic(), 3)] + [
                    [cid, values.get("VRR_ENABLED")] for cid, values in props.items()])
                stop.wait(0.5)
        threading.Thread(target=sample_vrr, daemon=True).start()
        deadline = time.monotonic() + seconds
        with open(instance / "trace_pipe", "rb", buffering=0) as pipe, \
                open(output / "trace.txt", "wb") as out:
            os.set_blocking(pipe.fileno(), False)
            while not stop.is_set() and time.monotonic() < deadline:
                try:
                    chunk = pipe.read(65536)
                except BlockingIOError:
                    chunk = None
                if chunk:
                    out.write(chunk)
                else:
                    time.sleep(0.05)
            stop.set()
            tracefs_write(instance / "tracing_on", "0")
            os.set_blocking(pipe.fileno(), False)
            try:
                while chunk := pipe.read(65536):
                    out.write(chunk)
            except BlockingIOError:
                pass
        if crc_thread:
            crc_thread.join(timeout=2)
    except KeyboardInterrupt:
        stop.set()
    finally:
        stop.set()
        remove_event_triggers(instance, optional_enabled)
        for event in list(EVENTS) + optional_enabled:
            try:
                tracefs_write(instance / "events" / event / "enable", "0")
            except OSError:
                pass
            clear_event_filter(instance, event)
        instance.rmdir()
        header["after"] = display_snapshot(card)
        header["clock_offset_end"] = clock_offset()
        header["dropped_crc_reader_chunks"] = 0
        if crc_lines:
            (output / "crc-data.txt").write_bytes(b"".join(crc_lines))
        (output / "capture.json").write_text(json.dumps(header, indent=1) + "\n")
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capture", help="record a trace (root, on the laptop)")
    cap.add_argument("output", help="new directory outside the repository")
    cap.add_argument("--seconds", type=float, default=630)
    cap.add_argument("--card", type=int, default=0)
    cap.add_argument("--crc-crtc", type=int, help="also hold crtc-N/crc/data open")
    ana = sub.add_parser("analyze", help="per-frame cadence report from a trace")
    ana.add_argument("trace")
    ana.add_argument("--rate", type=parse_rate, required=True)
    ana.add_argument("--pipe", default="A")
    ana.add_argument("--skip", type=float, default=5.0)
    ana.add_argument("--window", type=float)
    ana.add_argument("--tolerance-ms", type=float, default=DEFAULT_TOLERANCE_MS)
    ana.add_argument("--calibration", help="JSON from the calibrate command")
    cal = sub.add_parser("calibrate", help="pattern CRCs from a frame-stepped capture")
    cal.add_argument("trace")
    cal.add_argument("--first-pattern", type=int, default=0,
                     help="pattern index (frame number mod 16) of the first stepped frame")
    cal.add_argument("--flash-position", type=int,
                     help="step position of the sync flash, if one was stepped over")
    cal.add_argument("--pipe", default="A")
    mod = sub.add_parser("model", help="predicted cadence under a timing model")
    mod.add_argument("--rate", type=parse_rate, action="append", required=True)
    mod.add_argument("--seconds", type=float, default=600)
    mod.add_argument("--refresh-hz", type=float)
    mod.add_argument("--vrr", nargs=2, type=float, metavar=("MIN_HZ", "MAX_HZ"))
    mod.add_argument("--lfc", action="store_true",
                     help="with --vrr, re-present at the lfc_multiplier choice")
    mod.add_argument("--jitter-ms", type=float, default=0.0,
                     help="uniform error added to each VRR commit time")
    life = sub.add_parser("lifecycle", help="display state before/after a lifecycle step (AC-4)")
    lsub = life.add_subparsers(dest="lifecycle_command", required=True)
    lsnap = lsub.add_parser("snapshot", help="record display state (read-only)")
    lsnap.add_argument("output")
    lsnap.add_argument("--card", type=int, default=0)
    lsnap.add_argument("--monitors-xml", default=str(DEFAULT_MONITORS_XML))
    lcmp = lsub.add_parser("compare", help="verdict on two snapshots")
    lcmp.add_argument("before")
    lcmp.add_argument("after")
    lcmp.add_argument("--journal", help="text file; any non-empty line fails")
    val = sub.add_parser("validity", help="did a fullscreen run engage VRR on the panel")
    val.add_argument("capture", help="capture.json from the capture command")
    val.add_argument("--min-on-seconds", type=float,
                     help="also require VRR off at first, then on without a break for this long")
    args = parser.parse_args(argv)
    if args.command == "validity":
        try:
            with open(args.capture) as handle:
                document = json.load(handle)
        except (OSError, ValueError):
            document = {}
        result = vrr_validity(document, args.min_on_seconds)
        print(json.dumps(result))
        return 0 if result["valid"] else 1
    if args.command == "lifecycle":
        if args.lifecycle_command == "snapshot":
            with open(args.output, "w") as handle:
                json.dump(lifecycle_snapshot(args.card, args.monitors_xml), handle, indent=1)
                handle.write("\n")
            print(args.output)
            return 0
        with open(args.before) as handle:
            before = json.load(handle)
        with open(args.after) as handle:
            after = json.load(handle)
        journal = None
        if args.journal:
            with open(args.journal, errors="replace") as handle:
                journal = handle.read()
        result = lifecycle_compare(before, after, journal)
        print(json.dumps(result, indent=1))
        return 0 if result["verdict"] == "pass" else 1
    if args.command == "capture":
        print(capture(args.output, args.seconds, args.card, args.crc_crtc))
        return 0
    if args.command == "analyze":
        calibration = None
        if args.calibration:
            with open(args.calibration) as handle:
                calibration = json.load(handle)
        with open(args.trace, errors="replace") as handle:
            report = analyze(handle, args.rate, args.pipe, args.skip, args.window,
                             args.tolerance_ms, calibration)
        print(json.dumps(report, indent=1))
        return 0 if report["verdict"] == "even" else 1
    if args.command == "calibrate":
        with open(args.trace, errors="replace") as handle:
            print(json.dumps(calibrate(handle, args.first_pattern, args.pipe,
                                       args.flash_position), indent=1))
        return 0
    if bool(args.refresh_hz) == bool(args.vrr):
        parser.error("model needs exactly one of --refresh-hz or --vrr")
    reports = []
    for rate in args.rate:
        multiplier = 1
        if args.vrr and args.lfc:
            multiplier = lfc_multiplier(rate, *args.vrr) or 1
        starts = model(rate, args.seconds, args.refresh_hz,
                       *(args.vrr or (None, None)), multiplier=multiplier,
                       jitter_ms=args.jitter_ms)
        report = summarise(starts, [], rate, DEFAULT_TOLERANCE_MS, source="model")
        report["multiplier"] = multiplier
        reports.append(report)
    print(json.dumps(reports, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
