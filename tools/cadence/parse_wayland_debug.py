#!/usr/bin/env python3
"""Per-commit presented times from a client's WAYLAND_DEBUG=1 log.

The client protocol layer of the cadence measurement (design section 4.1).
It pairs each `wp_presentation.feedback` request with its surface, records
`presented` times, refresh and flags or `discarded`, picks the video surface
(the one with the most presented feedback, unless --surface is given), and
reports with the same metrics and verdict as presentation_cadence.analyze.
Stdlib only; the player is not modified.
"""

import argparse
import bisect
from collections import Counter
import importlib.util
import json
from pathlib import Path
import re
import statistics
import sys

_SPEC = importlib.util.spec_from_file_location(
    "presentation_cadence", Path(__file__).resolve().with_name("presentation_cadence.py"))
cadence = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cadence)

MESSAGE = re.compile(
    r"^\[\s*(?P<ts>[\d:.]+)\]\s+(?:\{[^}]*\}\s+)?(?P<request>-> )?"
    r"(?P<iface>[A-Za-z_0-9]+)[#@](?P<id>\d+)\.(?P<msg>\w+)\((?P<args>.*)\)\s*$")
OBJECT = re.compile(r"(?:new id )?(?P<iface>[A-Za-z_0-9]+)[#@](?P<id>\d+)")
FLAGS = {1: "vsync", 2: "hw_clock", 4: "hw_completion", 8: "zero_copy"}


def numbers(args):
    return [int(value) for value in re.findall(r"(?<![#@\w])-?\d+(?![#@\w])", args)]


def wall_seconds(stamp):
    """The log prefix: [HH:MM:SS.us] (wall clock) or [ms.us] (older libwayland)."""
    parts = stamp.split(":")
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    return float(stamp) / 1000.0


def parse(lines):
    """Return {surface: {"presented", "discarded", "commits", "buffer_commits", "subsurface"}}.

    One result per picture, that is per commit that attached a buffer. A later
    commit without a buffer keeps the same picture, and Mutter then discards
    the earlier commit's feedback if it had not been painted yet, although the
    picture is shown (GTK does this for every offloaded video frame). So a
    picture is presented at the first `presented` among the feedback of its own
    commit and of the bufferless commits that follow it, up to the surface's
    next buffer. It is discarded only when all of that feedback was. Feedback
    after a picture's first `presented` is ignored: Mesa's empty FIFO-barrier
    commits report the same picture again. Only the first feedback of a commit
    is read: mpv requests its own on the frame callback, and it can share a
    commit with Mesa's. `buffer_commits` holds the client-side time of each
    buffer commit (wall clock, for intervals only). `discarded_after` holds, for
    each discarded picture, the latest presented time the surface had received
    when its last feedback was discarded (None before the first), which places
    the discard in a presentation-clock window.
    """
    surfaces = {}
    feedback = {}       # feedback object id -> [surface id, picture or None]
    pending = {}        # surface -> {"attach": None or bool, "feedback": [ids]}
    current = {}        # surface -> the picture its latest buffer holds
    gone = 0            # destroyed surfaces, kept under "ID~N"

    def settle(surface, picture):
        """Count a picture as discarded once nothing can still present it."""
        if picture["closed"] and not picture["open"] and picture["lost"] and not picture["shown"]:
            surfaces[surface]["discarded"] += 1
            surfaces[surface]["discarded_after"].append(picture["after"])
            picture["lost"] = False

    def drop(fb):
        surface, picture = feedback.pop(fb, (None, None))
        if picture is not None:
            picture["open"] -= 1
            settle(surface, picture)

    for line in lines:
        match = MESSAGE.match(line)
        if not match:
            continue
        iface, obj, msg, args = match["iface"], int(match["id"]), match["msg"], match["args"]
        if match["request"]:
            if iface == "wl_surface" and msg == "attach":
                pending.setdefault(obj, {"attach": None, "feedback": []})["attach"] = "nil" not in args
            elif iface == "wl_surface" and msg == "commit":
                block = pending.pop(obj, {"attach": None, "feedback": []})
                data = surfaces.setdefault(obj, _empty())
                data["commits"] += 1
                if block["attach"] is not None and obj in current:
                    done = current.pop(obj)
                    done["closed"] = True
                    settle(obj, done)
                if block["attach"]:
                    data["buffer_commits"].append(wall_seconds(match["ts"]))
                    current[obj] = {"shown": False, "lost": False, "closed": False,
                                    "open": 0, "after": None}
                picture = current.get(obj)
                for index, fb in enumerate(block["feedback"]):
                    if index or picture is None:
                        feedback.pop(fb, None)
                    elif fb in feedback:
                        feedback[fb][1] = picture
                        picture["open"] += 1
            elif iface == "wl_surface" and msg == "destroy":
                pending.pop(obj, None)
                if obj in current:
                    done = current.pop(obj)
                    done["closed"] = True
                    settle(obj, done)
                if obj in surfaces:     # its id may name another surface later
                    gone += 1
                    surfaces[f"{obj}~{gone}"] = surfaces.pop(obj)
                    for entry in feedback.values():
                        if entry[0] == obj:
                            entry[0] = f"{obj}~{gone}"
            elif iface == "wl_subcompositor" and msg == "get_subsurface":
                child = [int(m["id"]) for m in OBJECT.finditer(args) if m["iface"] == "wl_surface"]
                if child:
                    surfaces.setdefault(child[0], _empty())["subsurface"] = True
            elif iface == "wp_presentation" and msg == "feedback":
                objects = {m["iface"]: int(m["id"]) for m in OBJECT.finditer(args)}
                surface = objects.get("wl_surface")
                fb = objects.get("wp_presentation_feedback")
                if surface is not None and fb is not None:
                    drop(fb)    # a reused id: the old request was never answered
                    feedback[fb] = [surface, None]
                    pending.setdefault(surface, {"attach": None, "feedback": []})["feedback"].append(fb)
                    surfaces.setdefault(surface, _empty())
            continue
        if iface != "wp_presentation_feedback" or obj not in feedback:
            continue
        if msg not in ("presented", "discarded"):
            continue
        surface, picture = feedback.pop(obj)
        if picture is None:
            continue
        data = surfaces[surface]
        picture["open"] -= 1
        if msg == "presented" and not picture["shown"]:
            sec_hi, sec_lo, nsec, refresh, _seq_hi, _seq_lo, flags = numbers(args)[:7]
            when = ((sec_hi << 32) | sec_lo) + nsec / 1e9
            data["presented"].append((when, refresh, flags))
            picture["shown"] = True
        elif msg == "discarded":
            picture["lost"] = True
            picture["after"] = max((row[0] for row in data["presented"]), default=None)
        settle(surface, picture)
    for picture in current.values():
        picture["closed"] = True
    for fb in list(feedback):   # requests the log leaves unanswered hide no discard
        drop(fb)
    for surface, picture in current.items():
        settle(surface, picture)
    return surfaces


def _empty():
    return {"presented": [], "discarded": 0, "discarded_after": [], "commits": 0,
            "buffer_commits": [], "subsurface": False}


CLOCK = re.compile(r"wp_presentation[#@]\d+\.clock_id\((?P<id>\d+)\)")


def clock_id(lines):
    """The wp_presentation clock id the compositor announced (1 is CLOCK_MONOTONIC)."""
    for line in lines:
        found = CLOCK.search(line)
        if found:
            return int(found["id"])
    return None


def report(surfaces, rate, surface=None, skip_s=5.0, window_s=None,
           tolerance_ms=cadence.DEFAULT_TOLERANCE_MS, tail_s=0.0):
    """Cadence of one surface's presented feedback; `tail_s` also ends the
    window that many seconds before the last presentation."""
    if surface is None:
        candidates = [s for s in surfaces if surfaces[s]["presented"]]
        if not candidates:
            return {"verdict": "incomplete", "reason": "no presented feedback in the log",
                    "surfaces": {str(s): v["commits"] for s, v in surfaces.items()}}
        surface = max(candidates, key=lambda s: len(surfaces[s]["presented"]))
    data = surfaces.get(surface, _empty())
    rows = sorted(data["presented"])
    begin = end = None
    if rows:
        begin = rows[0][0] + skip_s
        end = begin + window_s if window_s else float("inf")
        if tail_s:
            end = min(end, rows[-1][0] - tail_s)
        rows = [row for row in rows if begin <= row[0] <= end]
    discarded_in_window = None
    if begin is not None:
        # a discard belongs to the window when the last presentation before it does
        discarded_in_window = sum(1 for t in data.get("discarded_after", [])
                                  if t is not None and begin <= t <= end)
    result = cadence.summarise([row[0] for row in rows], [], rate, tolerance_ms,
                               source="wayland-feedback")
    flags = Counter()
    for _, _, value in rows:
        for bit, name in FLAGS.items():
            if value & bit:
                flags[name] += 1
    commits = data["buffer_commits"]
    if len(commits) > 20:
        trim = commits[len(commits) // 10: -(len(commits) // 10)]
        gaps = [1000 * (b - a) for a, b in zip(trim, trim[1:]) if 0 < b - a < 3600]
        if gaps:
            result["buffer_commit_interval_ms"] = {
                "median": round(statistics.median(gaps), 4),
                "stdev": round(statistics.pstdev(gaps), 4),
                "min": round(min(gaps), 3), "max": round(max(gaps), 3)}
    result.update({
        "surface": surface,
        "subsurface": data["subsurface"],
        "pictures": len(data["buffer_commits"]),
        "commits": data["commits"],
        "discarded": data["discarded"],
        "discarded_in_window": discarded_in_window,
        "flags": dict(flags),
        "refresh_ns": dict(Counter(str(row[1]) for row in rows).most_common(4)),
        "other_surfaces": {str(s): len(v["presented"]) for s, v in surfaces.items()
                           if s != surface and v["presented"]},
    })
    return result


def flip_match(times, flips, tolerance_ms=0.5):
    """How presented times agree with the kernel's page flips on the same clock.

    Each presentation inside the trace is compared with its nearest flip;
    `matched` counts distinct flips within the tolerance, so two pictures
    reported on one flip count once.
    """
    flips = sorted(flips)
    inside = [t for t in sorted(times) if flips and flips[0] <= t <= flips[-1]]
    used, worst = set(), 0.0
    for when in inside:
        index = bisect.bisect(flips, when)
        nearest = min(range(max(0, index - 1), min(len(flips), index + 1)),
                      key=lambda k: abs(flips[k] - when))
        error = 1000 * abs(flips[nearest] - when)
        worst = max(worst, error)
        if error <= tolerance_ms:
            used.add(nearest)
    return {"presented": len(times), "inside_trace": len(inside), "matched": len(used),
            "fraction": round(len(used) / len(inside), 5) if inside else 0.0,
            "tolerance_ms": tolerance_ms, "worst_ms": round(worst, 4)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("log", help="stderr of the player run with WAYLAND_DEBUG=1")
    parser.add_argument("--rate", type=cadence.parse_rate, required=True)
    parser.add_argument("--surface", type=int, help="wl_surface id (default: most presented)")
    parser.add_argument("--skip", type=float, default=5.0)
    parser.add_argument("--window", type=float)
    parser.add_argument("--tolerance-ms", type=float, default=cadence.DEFAULT_TOLERANCE_MS)
    parser.add_argument("--match-flips", metavar="TRACE",
                        help="only compare presented times with this trace's page flips; "
                             "exit 0 when at least 99%% of 100 or more match within 0.5 ms "
                             "and at most 2%% of pictures were discarded")
    parser.add_argument("--subsurface", action="store_true",
                        help="with --match-flips: the measured surface must be a subsurface")
    args = parser.parse_args(argv)
    with open(args.log, errors="replace") as handle:
        lines = handle.readlines()
    surfaces = parse(lines)
    if args.match_flips:
        surface = args.surface
        if surface is None:
            surface = max(surfaces, key=lambda s: len(surfaces[s]["presented"]), default=None)
        data = surfaces.get(surface, _empty())
        with open(args.match_flips, errors="replace") as handle:
            flips = [when for when, _ in cadence.parse_trace(handle)[0]]
        result = flip_match([row[0] for row in data["presented"]], flips)
        result.update(surface=surface, subsurface=data["subsurface"], clock_id=clock_id(lines),
                      pictures=len(data["buffer_commits"]), discarded=data["discarded"])
        good = (result["clock_id"] == 1 and result["inside_trace"] >= 100
                and result["fraction"] >= 0.99
                and result["discarded"] <= 0.02 * result["pictures"]
                and (result["subsurface"] or not args.subsurface))
        result["verdict"] = "match" if good else "no match"
        print(json.dumps(result, indent=1))
        return 0 if good else 1
    result = report(surfaces, args.rate, args.surface, args.skip, args.window,
                    args.tolerance_ms)
    print(json.dumps(result, indent=1))
    return 0 if result["verdict"] == "even" else 1


if __name__ == "__main__":
    sys.exit(main())
