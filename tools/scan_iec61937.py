"""Scan a raw little-endian IEC 61937 capture for burst conformance and gap fill.

Segments the capture into data-bursts, reports what fills each gap between
audio bursts (zeros or pause bursts) and fails on violated rules. The pause
layout (Pd 32 bits; payload of an optional gap length and a zero word) comes
from SMPTE ST 339 and the patents that quote the original IEC definition;
the IEC 61937-1 clause itself was not available.
"""
import argparse
import bisect
import json
import re
import sys
from pathlib import Path

# codec -> (carrier bytes per sample, audio data-type, audio period in IEC frames)
CODECS = {"eac3": (4, 21, 6144), "truehd": (16, 22, 15360)}
SYNC = bytes((0x72, 0xf8, 0x1f, 0x4e))
PAUSE = 3
NONZERO = re.compile(rb"[^\0]")


def scan(codec, data, *, pause_period=4, require_pause=False, strict_period=False,
         complete=False):
    if codec not in CODECS:
        raise ValueError(f"unknown codec {codec!r}")
    stride, audio_type, period = CODECS[codec]
    if len(data) % stride:
        raise ValueError(f"capture length {len(data)} is not a multiple of {stride}")
    total = len(data) // 4
    bursts, violations, warnings, truncated = [], [], [], []
    stray = False
    pos = 0
    while True:
        hit = NONZERO.search(data, pos)
        if not hit:
            break
        pos = hit.start() & ~3
        if data[pos:pos + 4] != SYNC:
            if not stray:
                violations.append(f"non-zero byte outside a burst at frame {pos // 4}")
            stray, pos = True, pos + 4
            continue
        stray = False
        if len(data) - pos < 8:
            truncated.append(f"preamble at frame {pos // 4}")
            break
        pc = int.from_bytes(data[pos + 4:pos + 6], "little")
        pd = int.from_bytes(data[pos + 6:pos + 8], "little")
        b = {"frame": pos // 4, "data_type": pc & 31, "sub_type": pc >> 5 & 3,
             "error": pc >> 7 & 1, "info": pc >> 8 & 31, "bitstream": pc >> 13, "pd": pd,
             "kind": "audio" if pc & 31 == audio_type else "pause" if pc & 31 == PAUSE else "other"}
        # A pause payload is 4 bytes; a wrong Pd is reported, not followed.
        end = pos + 8 + (4 if b["kind"] == "pause" else pd + (pd & 1))
        if b["kind"] == "audio" and end - pos > period * 4:
            violations.append(f"audio burst at frame {b['frame']} Pd {pd} exceeds its repetition period")
        # A payload may contain the sync pattern by chance, so it is only a warning.
        q = data.find(SYNC, pos + 8, min(end, len(data)))
        while q >= 0 and q & 3:
            q = data.find(SYNC, q + 1, min(end, len(data)))
        if q >= 0:
            warnings.append(f"Pa pattern at frame {q // 4} inside the payload of the burst at frame {b['frame']} (possible overrun)")
        if end > len(data):
            truncated.append(f"burst at frame {b['frame']}")
            end = len(data)
        elif b["kind"] == "pause":
            word = int.from_bytes(data[end - 2:end], "little")
            if word:
                violations.append(f"pause at frame {b['frame']}: second payload word {word} (expected 0)")
        bursts.append(b)
        pos = end
    for t in truncated:
        (violations if complete else warnings).append(f"truncated_at_end: {t}")

    audio_bursts = [b for b in bursts if b["kind"] == "audio"]
    audio_frames = [a["frame"] for a in audio_bursts]
    if not audio_bursts:
        violations.append("no audio burst in the capture")
    elif require_pause and len(audio_bursts) < 2:
        violations.append("fewer than two audio bursts, so no gap between them can be judged")
    for b in bursts:
        where = f"at frame {b['frame']}"
        if b["kind"] == "other":
            violations.append(f"unexpected data-type {b['data_type']} {where}")
        elif b["sub_type"]:
            violations.append(f"{b['kind']} burst {where} has sub-type {b['sub_type']}")
        if b["kind"] != "pause":
            continue
        if b["error"]:
            violations.append(f"pause burst {where} has the error flag set")
        if b["info"] > 1:
            violations.append(f"pause burst {where} has reserved dependent info {b['info']}")
        i = bisect.bisect_left(audio_frames, b["frame"])
        ref = audio_bursts[i - 1:i] if i else audio_bursts[:1]
        if ref and ref[0]["bitstream"] != b["bitstream"]:
            violations.append(f"pause burst {where} bitstream {b['bitstream']} != audio bitstream {ref[0]['bitstream']}")
        if b["pd"] != 32:
            violations.append(f"pause at frame {b['frame']}: Pd {b['pd']} (expected 32 bits)")
    pauses = [b for b in bursts if b["kind"] == "pause"]

    for a, b in zip(bursts, bursts[1:]):
        gap = b["frame"] - a["frame"]
        # Any burst that starts inside the previous burst's repetition period
        # cuts it short, whether audio or pause follows.
        need = {"audio": period, "pause": pause_period}.get(a["kind"])
        if need and gap < need:
            violations.append(f"{a['kind']} burst at frame {a['frame']} cut short: {b['kind']} burst "
                              f"{gap} frames later, under its period {need}")
        if a["kind"] == b["kind"] == "pause" and gap != pause_period:
            (violations if strict_period else warnings).append(
                f"pause bursts at frames {a['frame']} and {b['frame']} are {gap} frames apart, not {pause_period}")

    frames = audio_frames
    between = [(x + period, y) for x, y in zip(frames, frames[1:])]
    edges = [(0, frames[0]), (frames[-1] + period, total)] if frames else [(0, total)]
    gaps = []
    for start, stop in sorted(between + edges):
        if stop <= start:
            continue
        mine = [b["frame"] for b in pauses if start <= b["frame"] < stop]
        covered = {f for p in mine for f in range(p, min(p + pause_period, stop))}
        gaps.append({"start": start, "frames": stop - start, "pauses": len(mine),
                     "unfilled": stop - start - len(covered)})
        if require_pause and gaps[-1]["unfilled"] and (start, stop) in between:
            violations.append(f"{gaps[-1]['unfilled']} unfilled frames in gap at frame {start}")
    kinds = [b["kind"] for b in bursts]
    counts = {"audio": kinds.count("audio"), "pause": kinds.count("pause"), "other": kinds.count("other"),
              "stop": sum(b["info"] == 1 for b in pauses), "gaps": len(gaps)}
    return {"bursts": bursts, "gaps": gaps, "violations": violations, "warnings": warnings,
            "counts": counts}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("codec", choices=tuple(CODECS))
    p.add_argument("capture", type=Path)
    p.add_argument("--require-pause", action="store_true", help="unfilled frames between audio bursts fail")
    p.add_argument("--pause-period", type=int, default=4, help="IEC frames between pause Pa words")
    p.add_argument("--strict-period", action="store_true", help="pause spacing deviations fail")
    p.add_argument("--complete", action="store_true", help="a burst cut off by end of capture fails")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    r = scan(a.codec, a.capture.read_bytes(), pause_period=a.pause_period,
             require_pause=a.require_pause, strict_period=a.strict_period,
             complete=a.complete)
    if a.json:
        print(json.dumps(r, indent=2))
    else:
        print("Counts", r["counts"])
        for g in r["gaps"]:
            print("Gap at frame {start}: {frames} frames, {pauses} pauses, {unfilled} unfilled".format(**g))
        for key, label in (("violations", "violation"), ("warnings", "warning")):
            for line in r[key]:
                print(f"{label}: {line}")
        print("FAIL" if r["violations"] else "OK")
    sys.exit(1 if r["violations"] else 0)


if __name__ == "__main__":
    main()
