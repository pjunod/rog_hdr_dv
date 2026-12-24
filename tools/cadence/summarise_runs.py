#!/usr/bin/env python3
"""One receipt per run directory: flip cadence, client feedback and VRR state.

usage: summarise_runs.py RUNS_DIR OUT.json [--skip S] [--window W] [--tail S]
                         [--fs-window W] [--win-window W]

Each run directory holds trace.txt and capture.json from
presentation_cadence.py capture, wayland-debug.log, run.json and
journal-flip.txt from run-one.sh, and, when present, validity.json,
lifecycle.json and host-load.jsonl (summarised into `host_load`). The run label's rate field (for example
`mpv-fs-24000-1001`) gives the source rate. Only derived numbers go into the
receipt; raw traces stay where they are.

The window starts --skip seconds (default 6) after the first presentation
and lasts at most --window seconds (default 48); --fs-window and
--win-window replace --window for -fs- and -win- labels (default: --window),
and each run records the window it was given. --tail S (default 0) also
ends it S seconds before the run's last presentation. For a player matrix
use start-anchored windows (--fs-window/--win-window, no --tail): players
that stop at --length and players that run on until run-one.sh's timeout
(Showtime, WebKit) are then measured over the same interval.

`vrr.fraction_on` covers every VRR sample of the capture, which starts
before the player and ends after it; `vrr.window_fraction_on` covers only
the samples between the first and last presentation of the analysed window
(`vrr.window_source` says whose: the client's wp_presentation times when
the compositor announced CLOCK_MONOTONIC, otherwise the trace's flips, both
on the capture's monotonic clock). `vrr.unknown` is true when the capture
cannot show the state: the panel's CRTC was not identified, or samples were
unreadable and none showed VRR on; gate V then fails. The `client` section
(per-source-frame wp_presentation feedback) keeps the period-referenced and
fixed-refresh fields in CLIENT_KEEP besides KEEP; gates read that section,
not `flips`, which a compositor may split into several flips per frame.
"""

import importlib.util
import json
from fractions import Fraction
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cadence = load("presentation_cadence")
wayland = load("parse_wayland_debug")
KEEP = ("verdict", "reason", "frames", "expected_frames", "frame_deficit", "median_ms",
        "min_ms", "max_ms", "stdev_ms", "off_median", "long_holds", "irregular_every_s",
        "refresh_histogram", "cursor_only_flips", "arm_interval_ms", "atomic_ioctl",
        "ioctl_to_arm_ms", "pipe_update_ms")
CLIENT_KEEP = ("nominal_ms", "span_s", "within_1ms_of_period", "held_over_period_12pct",
               "collision_fraction", "long_hold_times_s", "fixed_refresh_hz",
               "fixed_refresh_departures", "fixed_refresh_departure_fraction",
               "fixed_refresh_departures_ge1", "fixed_refresh_departure_fraction_ge1",
               "discarded", "commits", "flags", "refresh_ns", "buffer_commit_interval_ms",
               "surface", "discarded_in_window", "window_first_s", "window_last_s",
               "subsurface", "pictures")


def rate_of(label):
    match = re.search(r"-(\d+)(?:-(\d+))?$", label)
    return Fraction(int(match[1]), int(match[2] or 1))


CLOCK_MONOTONIC = 1


def vrr_summary(capture, window=None, window_source=None):
    """VRR_ENABLED on the panel's CRTC over the capture and over `window` (first, last)."""
    samples = capture.get("vrr_samples", [])
    crtc = cadence.active_crtc(capture)
    states = [dict((str(c), v) for c, v in sample[1:]).get(crtc) for sample in samples]
    changes = [s for i, s in enumerate(states) if i == 0 or s != states[i - 1]]
    out = {"crtc": None if crtc is None else int(crtc), "sequence": changes, "fraction_on": round(states.count(1) / len(states), 3)
           if states else None, "window_fraction_on": None, "window_samples": 0,
           "window_source": None}
    out["unknown"] = crtc is None
    if crtc is None:  # unknown is not "off"
        out["fraction_on"] = None
        return out
    if window and None not in window:
        inside = [state for sample, state in zip(samples, states)
                  if window[0] <= sample[0] <= window[1]]
        out.update(window_samples=len(inside), window_source=window_source,
                   window_fraction_on=round(inside.count(1) / len(inside), 3) if inside else None)
        if None in inside and 1 not in inside:  # an unreadable sample does not show "off"
            out.update(unknown=True, window_fraction_on=None)
    return out


def analysed_window(client, flips, clock):
    """(first, last) presentation of the analysed window on the monotonic clock."""
    client = client or {}
    if clock == CLOCK_MONOTONIC and client.get("window_first_s") is not None:
        return (client["window_first_s"], client["window_last_s"]), "client"
    if (flips or {}).get("window_first_s") is not None:
        return (flips["window_first_s"], flips["window_last_s"]), "flips"
    return None, None


def mode_of(label):
    found = re.search(r"-(fs|win)-", label)
    return found[1] if found else None


TITLE = re.compile(r'xdg_toplevel[#@]\d+\.set_title\("(?P<title>.*)"\)\s*$')
COUNTS = re.compile(r"dropped=(-?\d+) total=(-?\d+)")


def webkit_titles(lines):
    """(dropped, total) from each xdg_toplevel.set_title the page wrote."""
    counts = []
    for line in lines:
        title = TITLE.search(line)
        found = COUNTS.search(title["title"]) if title else None
        if found:
            counts.append((int(found[1]), int(found[2])))
    return counts


def webkit_playback(counts):
    """Playback is confirmed when the page's total frame count rose."""
    totals = [total for _, total in counts]
    detail = {"titles": len(counts), "first_total": totals[0] if totals else None,
              "last_total": totals[-1] if totals else None,
              "last_dropped": counts[-1][0] if counts else None}
    return len(totals) >= 2 and totals[0] >= 0 and totals[-1] > totals[0], detail


def commit_playback(client, rate, tolerance=0.10):
    """Confirmed when the client's buffer commit rate is within 10% of the source rate."""
    interval = (client or {}).get("buffer_commit_interval_ms", {}).get("median")
    if not interval:
        return False, {"commit_hz": None}
    hz = 1000.0 / interval
    return abs(hz - float(rate)) <= tolerance * float(rate), {"commit_hz": round(hz, 3)}


def load_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def host_load_summary(path):
    if not path.exists():
        return None
    try:
        return load("host_load").summarise(path)
    except (OSError, ValueError):
        return None


def receipt(run, skip, window, tail=0.0):
    label = run.name
    rate = rate_of(label)
    out = {"label": label, "rate": f"{rate.numerator}/{rate.denominator}",
           "skip_s": skip, "window_s": window, "tail_s": tail}
    with open(run / "trace.txt", errors="replace") as handle:
        flips = cadence.analyze(handle, rate, skip_s=skip, window_s=window, tail_s=tail)
    out["flips"] = {k: flips[k] for k in KEEP + ("window_first_s", "window_last_s")
                    if k in flips}
    log = run / "wayland-debug.log"
    clock = None
    if log.exists():
        with open(log, errors="replace") as handle:
            client = wayland.report(wayland.parse(handle), rate, skip_s=skip, window_s=window,
                                    tail_s=tail)
        with open(log, errors="replace") as handle:
            clock = wayland.clock_id(handle)
        out["client"] = {k: client[k] for k in KEEP + CLIENT_KEEP if k in client}
        out["client"]["clock_id"] = clock
    if re.search(r"(^|-)webkit(-|$)", label):
        # the presented times are of the browser's page-compositor surface,
        # not of the video element's own frames
        out["time_source"] = "page-compositor surface"
        counts = []
        if log.exists():
            with open(log, errors="replace") as handle:
                counts = webkit_titles(handle)
        confirmed, detail = webkit_playback(counts)
        out["playback_source"] = "page title"
    else:
        if label.startswith("showtime-"):
            out["time_source"] = "feedback added by feedback_shim.c"
        confirmed, detail = commit_playback(out.get("client"), rate)
        out["playback_source"] = "client commit rate"
    out["playback_confirmed"] = confirmed
    out["playback"] = detail
    capture = json.loads((run / "capture.json").read_text())
    span, source = analysed_window(out.get("client"), out["flips"], clock)
    out["vrr"] = vrr_summary(capture, window=span, window_source=source)
    out["page_flip_errors"] = sum(1 for _ in open(run / "journal-flip.txt")) \
        if (run / "journal-flip.txt").exists() else None
    validity = load_json(run / "validity.json")
    out["validity"] = validity
    lifecycle = load_json(run / "lifecycle.json")
    out["lifecycle"] = None if lifecycle is None else {
        "verdict": lifecycle.get("verdict"),
        "differences": sorted({d.get("kind") for d in lifecycle.get("differences", [])})}
    out["host_load"] = host_load_summary(run / "host-load.jsonl")
    out["run"] = json.loads((run / "run.json").read_text()) if (run / "run.json").exists() else {}
    return out


def option(argv, name, default):
    return float(argv[argv.index(name) + 1]) if name in argv else default


def main(argv):
    runs, target = Path(argv[1]), Path(argv[2])
    skip = option(argv, "--skip", 6.0)
    window = option(argv, "--window", 48.0)
    tail = option(argv, "--tail", 0.0)
    windows = {"fs": option(argv, "--fs-window", window),
               "win": option(argv, "--win-window", window)}
    receipts = [receipt(run, skip, windows.get(mode_of(run.name), window), tail)
                for run in sorted(runs.iterdir()) if (run / "trace.txt").exists()]
    target.write_text(json.dumps({"schema": "cadence-baseline-v1", "skip_s": skip,
                                  "window_s": window, "tail_s": tail,
                                  "fs_window_s": windows["fs"], "win_window_s": windows["win"],
                                  "runs": receipts}, indent=1) + "\n")
    for r in receipts:
        f, c = r["flips"], r.get("client", {})
        commit = c.get("buffer_commit_interval_ms", {}).get("stdev")
        arm = f.get("arm_interval_ms", {}).get("stdev")
        ioctl_sd = ((f.get("atomic_ioctl") or {}).get("interval_ms") or {}).get("stdev")
        ioctl_arm_p95 = (f.get("ioctl_to_arm_ms") or {}).get("p95")
        evasion_max = ((f.get("pipe_update_ms") or {}).get("evasion") or {}).get("max")
        print(f"{r['label']:26} vrr={r['vrr']['sequence']} n={f.get('frames')}/{f.get('expected_frames')} "
              f"flip med={f.get('median_ms')} sd={f.get('stdev_ms')} [{f.get('min_ms')}..{f.get('max_ms')}] "
              f"| commit sd={commit} arm sd={arm} ioctl sd={ioctl_sd} ioctl→arm p95={ioctl_arm_p95} "
              f"evasion max={evasion_max} present sd={c.get('stdev_ms')} | pf_err={r['page_flip_errors']} "
              f"played={r['playback_confirmed']} "
              f"valid={None if r['validity'] is None else r['validity'].get('valid')} "
              f"life={None if r['lifecycle'] is None else r['lifecycle']['verdict']} "
              f"load_cpu_some_max={((r.get('host_load') or {}).get('cpu_some') or {}).get('max')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
