#!/usr/bin/env python3
"""Per-cell gates for the player matrix: stock and candidate receipts in, verdicts out.

usage: matrix_gates.py RECEIPT_STOCK.json RECEIPT_CAND.json OUT.json

Both receipts come from summarise_runs.py. Every gate reads the run's
`client` section (per-source-frame wp_presentation feedback), never `flips`:
a compositor may split one source frame into several flips. A cell label is
PLAYER-MODE-RATE (plurxargs-fs-24, gtkvideo-win-60000-1001); MODE is fs or
win. h7-* and h3-* cells are `diagnostic`, every other cell is `project`.
P is the source period 1/rate. Each gate is pass, fail or unchecked.

V (validity)
  fs: vrr.fraction_on >= 0.95 (absent: fail). win: vrr.fraction_on == 0
  (absent: unchecked). The run's lifecycle verdict, when present, is "pass";
  the run's validity.valid, when present, is not false. client.frames >=
  0.9 * client.expected_frames.

R (rare events)
  events = client.long_holds (holds > 1.5 P) + client.discarded
           + max(0, round(client.frame_deficit)).
  allowed = ceil(client.expected_frames / 1000), one event per started
  thousand source frames. R passes when events <= allowed and the long holds
  are not periodic.
  Periodic: at least two long holds (client.long_hold_times_s) and some pair
  of consecutive holds whose spacing s satisfies |s - n * B| <= 0.10 * n * B
  for an n in {1, 2, 3} and a beat B in beats(rate):
    - NTSC beat, for rates with denominator 1001 (23.976, 29.97, 59.94):
      B = 1 / (rate * 1001/1000 - rate) = 1000 / rate seconds
      (41.7, 33.4, 16.7 s);
    - panel-repeat beat against the 240 Hz panel: m = round(240 / rate)
      refreshes per frame, B = 1 / |rate - 240 / m|, kept when that
      difference is nonzero and B < 60 s (25 fps: 1 s, 50 fps: 0.5 s;
      none at 24, 30, 48, 60).
  Beats are listed in the cell's output.

F (fullscreen cadence; fs cells only)
  client.within_1ms_of_period >= 0.65;
  G2 at 24000/1001, 24, 25 and 50 fps: client.collision_fraction <= 0.05;
  G3 at every fs rate: client.held_over_period_12pct <= 0.02.

W (windowed; win cells only)
  client.fixed_refresh_departure_fraction <= 0.01 (best-rounding 240 Hz
  fixed-refresh model, presentation_cadence.model_departures).
W-regress (win cells only, reported separately, counts toward the verdict)
  against the same label in the stock receipt: candidate client.long_holds
  <= stock + 1 and candidate off_median/frames <= stock + 0.02; unchecked
  when the stock receipt has no usable client section for the label.

A cell passes when no gate fails. Overall: "met" when every project cell
passes and every project cell of the stock receipt is present in the
candidate; otherwise "not met" with the failing and missing cells listed.
Unchecked gates never fail a cell and are listed.

Attribution of a failing cell, from client.buffer_commit_interval_ms (the
client's own buffer commit intervals from WAYLAND_DEBUG, trimmed 10% at each
end of the whole log, not windowed): "player-side" when the commits show the
irregularity (max > 1.5 P or stdev > 0.10 P); "compositor-side" when they are
even (max <= 1.25 P and stdev <= 0.05 P); otherwise, or when the receipt has
no commit timing, "unattributed".
"""

import json
import math
from fractions import Fraction
from pathlib import Path
import re
import sys

PANEL_HZ = 240
FS_VRR_MIN = 0.95
FRAMES_MIN = 0.9
F_WITHIN_MIN = 0.65
G2_RATES = (Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(50))
G2_MAX = 0.05
G3_MAX = 0.02
W_MAX = 0.01
PERIODIC_TOLERANCE = 0.10
PERIODIC_MULTIPLES = (1, 2, 3)
BEAT_MAX_S = 60.0
LABEL = re.compile(r"^(?P<player>.+?)-(?P<mode>fs|win)-(?P<rate>\d+(?:-\d+)?)$")


def parse_label(label):
    match = LABEL.match(label)
    if not match:
        return None
    return match["player"], match["mode"]


def rate_of(run):
    if run.get("rate"):
        return Fraction(run["rate"])
    num, _, den = LABEL.match(run["label"])["rate"].partition("-")
    return Fraction(int(num), int(den or 1))


def beats(rate):
    """Beat periods (s) whose multiples make long holds periodic."""
    out = []
    if rate.denominator == 1001:
        out.append(1000.0 / float(rate))
    m = max(1, round(PANEL_HZ / float(rate)))
    diff = abs(float(rate) - PANEL_HZ / m)
    if diff > 1e-9 and 1.0 / diff < BEAT_MAX_S:
        beat = 1.0 / diff
        if not any(abs(beat - b) < 1e-6 for b in out):
            out.append(beat)
    return [round(b, 4) for b in out]


def periodic(times, beat_list):
    """(is_periodic, matches): consecutive hold spacings near n * beat."""
    times = sorted(times)
    matches = []
    if len(times) < 2:
        return False, matches
    for a, b in zip(times, times[1:]):
        spacing = b - a
        for beat in beat_list:
            for n in PERIODIC_MULTIPLES:
                if abs(spacing - n * beat) <= PERIODIC_TOLERANCE * n * beat:
                    matches.append({"spacing_s": round(spacing, 3), "beat_s": beat, "n": n})
    return bool(matches), matches


def gate(verdict, **numbers):
    return {"verdict": verdict, **numbers}


def worst(*verdicts):
    if "fail" in verdicts:
        return "fail"
    if "unchecked" in verdicts:
        return "unchecked"
    return "pass"


def gate_v(run, mode):
    client = run.get("client") or {}
    vrr = (run.get("vrr") or {}).get("fraction_on")
    if mode == "fs":
        vrr_v = "fail" if vrr is None or vrr < FS_VRR_MIN else "pass"
    else:
        vrr_v = "unchecked" if vrr is None else ("pass" if vrr == 0 else "fail")
    lifecycle = (run.get("lifecycle") or {}).get("verdict")
    life_v = "pass" if lifecycle in (None, "pass") else "fail"
    validity = (run.get("validity") or {}).get("valid")
    valid_v = "fail" if validity is False else "pass"
    frames, expected = client.get("frames"), client.get("expected_frames")
    if frames is None or not expected:
        frames_v = "fail"
    else:
        frames_v = "pass" if frames >= FRAMES_MIN * expected else "fail"
    return gate(worst(vrr_v, life_v, valid_v, frames_v),
                vrr_fraction_on=vrr, vrr=vrr_v, lifecycle=lifecycle, lifecycle_gate=life_v,
                validity=validity, frames=frames, expected_frames=expected, frames_gate=frames_v)


def gate_r(run, rate):
    client = run.get("client") or {}
    if "long_holds" not in client or not client.get("expected_frames"):
        return gate("fail", reason="client section lacks long_holds or expected_frames")
    holds = client["long_holds"]
    discarded = client.get("discarded", 0) or 0
    deficit = max(0, round(client.get("frame_deficit", 0) or 0))
    events = holds + discarded + deficit
    allowed = math.ceil(client["expected_frames"] / 1000.0)
    beat_list = beats(rate)
    times = client.get("long_hold_times_s")
    if times is None and holds >= 2:
        return gate("fail", events=events, allowed=allowed, beats_s=beat_list,
                    reason="long_hold_times_s absent: periodicity cannot be checked")
    is_periodic, matches = periodic(times or [], beat_list)
    verdict = "pass" if events <= allowed and not is_periodic else "fail"
    return gate(verdict, events=events, long_holds=holds, discarded=discarded,
                frame_deficit_events=deficit, allowed=allowed, beats_s=beat_list,
                periodic=is_periodic, periodic_matches=matches[:10])


def at_most(value, limit):
    return "fail" if value is None or value > limit else "pass"


def gate_f(run, rate):
    client = run.get("client") or {}
    within = client.get("within_1ms_of_period")
    within_v = "fail" if within is None or within < F_WITHIN_MIN else "pass"
    held = client.get("held_over_period_12pct")
    g3 = at_most(held, G3_MAX)
    collision = client.get("collision_fraction")
    g2 = at_most(collision, G2_MAX) if rate in G2_RATES else "not applicable"
    return gate(worst(within_v, g3, g2 if g2 != "not applicable" else "pass"),
                within_1ms_of_period=within, within=within_v,
                collision_fraction=collision, G2=g2,
                held_over_period_12pct=held, G3=g3)


def gate_w(run):
    fraction = (run.get("client") or {}).get("fixed_refresh_departure_fraction")
    return gate(at_most(fraction, W_MAX), fixed_refresh_departure_fraction=fraction,
                fixed_refresh_departures=(run.get("client") or {}).get("fixed_refresh_departures"))


def off_share(client):
    frames = client.get("frames")
    if not frames or client.get("off_median") is None:
        return None
    return client["off_median"] / frames


def gate_w_regress(run, stock):
    cand = run.get("client") or {}
    base = (stock or {}).get("client") or {}
    if base.get("long_holds") is None or off_share(base) is None:
        return gate("unchecked", reason="no usable stock client section for this label")
    holds, base_holds = cand.get("long_holds"), base["long_holds"]
    share, base_share = off_share(cand), off_share(base)
    holds_v = "fail" if holds is None or holds > base_holds + 1 else "pass"
    share_v = "fail" if share is None or share > base_share + 0.02 else "pass"
    return gate(worst(holds_v, share_v), long_holds=holds, stock_long_holds=base_holds,
                off_median_share=None if share is None else round(share, 4),
                stock_off_median_share=round(base_share, 4))


def attribution(run, rate):
    commits = (run.get("client") or {}).get("buffer_commit_interval_ms")
    if not commits or commits.get("max") is None or commits.get("stdev") is None:
        return "unattributed"
    period = 1000.0 / float(rate)
    if commits["max"] > 1.5 * period or commits["stdev"] > 0.10 * period:
        return "player-side"
    if commits["max"] <= 1.25 * period and commits["stdev"] <= 0.05 * period:
        return "compositor-side"
    return "unattributed"


def evaluate_cell(run, stock):
    label = run["label"]
    parsed = parse_label(label)
    kind = "diagnostic" if label.startswith(("h7-", "h3-")) else "project"
    cell = {"label": label, "class": kind, "rate": run.get("rate")}
    if parsed is None:
        cell.update(verdict="fail", reason="label is not PLAYER-MODE-RATE", gates={})
        return cell
    _, mode = parsed
    rate = rate_of(run)
    cell["mode"] = mode
    gates = {"V": gate_v(run, mode), "R": gate_r(run, rate)}
    if mode == "fs":
        gates["F"] = gate_f(run, rate)
    else:
        gates["W"] = gate_w(run)
        gates["W-regress"] = gate_w_regress(run, stock)
    cell["gates"] = gates
    failed = sorted(name for name, g in gates.items() if g["verdict"] == "fail")
    cell["failed_gates"] = failed
    cell["unchecked_gates"] = sorted(name for name, g in gates.items()
                                     if g["verdict"] == "unchecked")
    cell["verdict"] = "fail" if failed or not run.get("client") else "pass"
    if cell["verdict"] == "fail":
        cell["attribution"] = attribution(run, rate)
    return cell


def evaluate(stock_receipt, candidate_receipt):
    stock = {run["label"]: run for run in stock_receipt.get("runs", [])}
    cells = [evaluate_cell(run, stock.get(run["label"]))
             for run in candidate_receipt.get("runs", [])]
    present = {cell["label"] for cell in cells}
    missing = sorted(label for label in stock
                     if label not in present
                     and not label.startswith(("h7-", "h3-")))
    failing = [cell["label"] for cell in cells
               if cell["class"] == "project" and cell["verdict"] != "pass"]
    project = [cell for cell in cells if cell["class"] == "project"]
    met = bool(project) and not failing and not missing
    return {
        "schema": "cadence-matrix-gates-v1",
        "overall": "met" if met else "not met",
        "failing_project_cells": failing,
        "missing_project_cells": missing,
        "failing_diagnostic_cells": [cell["label"] for cell in cells
                                     if cell["class"] == "diagnostic" and cell["verdict"] != "pass"],
        "unchecked": {cell["label"]: cell["unchecked_gates"] for cell in cells
                      if cell.get("unchecked_gates")},
        "receipt_windows": {
            "stock": {k: stock_receipt.get(k) for k in ("skip_s", "window_s", "tail_s")},
            "candidate": {k: candidate_receipt.get(k) for k in ("skip_s", "window_s", "tail_s")}},
        "cells": cells,
    }


def main(argv):
    if len(argv) != 4:
        print(__doc__.splitlines()[2], file=sys.stderr)
        return 2
    stock = json.loads(Path(argv[1]).read_text())
    candidate = json.loads(Path(argv[2]).read_text())
    result = evaluate(stock, candidate)
    Path(argv[3]).write_text(json.dumps(result, indent=1) + "\n")
    for cell in result["cells"]:
        extra = f" ({cell['attribution']})" if cell.get("attribution") else ""
        print(f"{cell['label']:28} {cell['class']:10} {cell['verdict']}"
              f" {','.join(cell.get('failed_gates', []))}{extra}")
    print(f"overall: {result['overall']}")
    return 0 if result["overall"] == "met" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
