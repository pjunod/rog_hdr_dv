"""Decode a virtual receiver's IEC 61937 output for the 48 kHz steady-tone test."""
import argparse
import array
import json
import math
from pathlib import Path
import subprocess
import sys


def unpack(data, codec):
    if codec not in ("truehd", "eac3"):
        raise ValueError("Expected truehd or eac3")
    truehd = codec == "truehd"
    size = 61440 if truehd else 24576
    sync = bytes.fromhex("72f81f4e1600" if truehd else "72f81f4e1500")
    first = data.find(sync)
    if first < 0:
        raise ValueError("No carrier sync")
    payload = bytearray()
    silent = []
    count = 0
    for offset in range(first, len(data) - size + 1, size):
        frame = data[offset:offset + size]
        if not any(frame):
            silent.append(count)
        elif not frame.startswith(sync):
            raise ValueError(f"Broken burst at {offset}")
        else:
            words = array.array("H", frame)
            words.byteswap()
            raw = words.tobytes()
            length = int.from_bytes(raw[6:8], "big")
            if truehd:
                if length != 61424 or raw[8:12] != bytes.fromhex("079e0003"):
                    raise ValueError("Unexpected MAT header")
                # This fixture uses one small 40-sample unit per slot.
                # The first unit follows the MAT start code.
                for i in range(24):
                    start = 28 if i == 0 else 8 + i * 2560
                    n = 2 * (int.from_bytes(raw[start:start + 2], "big") & 4095)
                    if not n and offset + 2 * size > len(data):
                        break
                    if not 8 <= n <= 2500:
                        raise ValueError(f"Unexpected unit size {n} at {count}/{i}")
                    payload.extend(raw[start:start + n])
            else:
                if not 0 < length <= size - 8 or raw[8:10] != bytes.fromhex("0b77"):
                    raise ValueError("Unexpected E-AC-3 burst")
                payload.extend(raw[8:8 + length])
        count += 1
    return payload, silent, count


def analyze(data, codec):
    payload, silent, count = unpack(data, codec)
    decode = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror",
                             "-f", codec, "-i", "pipe:0", "-ac", "1", "-ar", "48000",
                             "-f", "s16le", "pipe:1"], input=payload, capture_output=True, check=True)
    samples = array.array("h", decode.stdout)
    if sys.byteorder != "little":
        samples.byteswap()
    return measure(samples, codec, silent, count)


def measure(samples, codec, silent, count):
    if len(samples) < 9 * 48000:
        raise ValueError("Expected two seeks in at least nine seconds")
    levels = []
    # Five cycles per 10 ms window. Skip the fixture ramps.
    basis = [complex(math.cos(j*math.pi/48), math.sin(j*math.pi/48)) for j in range(480)]
    for i in range(24000, len(samples) - 24000, 480):
        tone = sum(x * y for x, y in zip(samples[i:i + 480], basis))
        energy = 2 * (abs(tone) / 480)**2
        levels.append(10 * math.log10(max(1e-12, energy / 32768**2)))
    return dict(codec=codec, periods=count, silent=silent, seconds=len(samples)/48000,
                min_db=round(min(levels), 2), low_bins=sum(x < -45 for x in levels))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("codec", choices=["eac3", "truehd"])
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    if args.capture.stat().st_size > 64 * 1024**2:
        parser.error("Expected a short test fixture")
    result = analyze(args.capture.read_bytes(), args.codec)
    print(json.dumps(result))
    raise SystemExit(int(bool(result["silent"] or result["low_bins"])))
