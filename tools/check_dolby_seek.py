"""Check an uninterrupted little-endian IEC 61937 file-sink capture.

Use a separate capture per codec. Supply carrier frame offsets at which the
test driver accepted each seek. For each seek, compare the bytes through the
end of its in-flight burst with a continuous reference. After optional whole
idle periods, zeros or IEC 61937 pause bursts (patch 0024), compare against a
fresh start at the requested media time.
"""
import argparse
from pathlib import Path


def check(codec, data, reference, seeks):
    stride, frames, tag = {"eac3": (4, 6144, 21), "truehd": (16, 3840, 22)}[codec]
    period = stride * frames
    header = bytes((0x72, 0xf8, 0x1f, 0x4e, tag, 0))
    silence = bytes(period)
    # Pa, Pb, Pc = pause, Pd = 32 bits, two payload words and one zero frame.
    idle = bytes((0x72, 0xf8, 0x1f, 0x4e, 3, 0, 32, 0)).ljust(16, b"\0") * (period // 16)
    if len(data) % stride or not seeks:
        raise ValueError("expected aligned carrier data and at least one seek")
    cursor = 0
    padding = []
    for frame, restart in seeks:
        stop = ((frame + frames - 1) // frames) * period
        if frame * stride <= cursor or stop >= len(data):
            raise ValueError("seek outside the active capture")
        if not reference.startswith(header) or data[cursor:stop] != reference[:stop-cursor]:
            raise ValueError(f"truncated or changed burst before frame {frame}")
        cursor = stop
        while data.startswith(silence, cursor) or data.startswith(idle, cursor):
            cursor += period
        padding.append((cursor - stop) // period)
        if not data.startswith(header, cursor):
            raise ValueError(f"missing {codec} restart at byte {cursor}")
        reference = restart
    if len(data) - cursor < period or data[cursor:] != reference[:len(data)-cursor]:
        raise ValueError("final restart does not match a complete reference burst")
    return padding


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("codec", choices=("eac3", "truehd"))
    p.add_argument("capture", type=Path)
    p.add_argument("continuous", type=Path)
    p.add_argument("--seek", nargs=2, action="append", required=True,
                   metavar=("CARRIER_FRAME", "RESTART_REFERENCE"))
    args = p.parse_args()
    gaps = check(args.codec, args.capture.read_bytes(), args.continuous.read_bytes(),
                 [(int(n), Path(f).read_bytes()) for n, f in args.seek])
    print("Whole idle periods per seek", gaps)


if __name__ == "__main__":
    main()
