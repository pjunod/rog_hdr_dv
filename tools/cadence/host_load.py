#!/usr/bin/env python3
"""Record how loaded the host was during a presentation-timing run.

Runs may share the machine with light CI jobs, so every run keeps a load
trace beside the flip trace: PSI avg10 (some/full) for cpu, memory and io,
the 1-minute load average and MemAvailable. Analysis can then check whether
timing jitter correlates with load. This tool only reads /proc.
"""

import argparse
import json
import signal
import sys
import time
from pathlib import Path

RESOURCES = ("cpu", "memory", "io")
FIELDS = tuple(f"{r}_{k}" for r in RESOURCES for k in ("some", "full")) + (
    "loadavg1", "mem_available_kb")

_stop = False


def _on_signal(signum, frame):
    global _stop
    _stop = True


def parse_pressure(text):
    """{'some': avg10, 'full': avg10} from a PSI file; absent kinds are None."""
    out = {"some": None, "full": None}
    for line in text.splitlines():
        parts = line.split()
        if not parts or parts[0] not in out:
            continue
        for item in parts[1:]:
            if item.startswith("avg10="):
                try:
                    out[parts[0]] = float(item[6:])
                except ValueError:
                    pass
    return out


def read_text(path):
    try:
        return Path(path).read_text()
    except OSError:
        return None


def read_sample(proc):
    proc = Path(proc)
    row = {}
    for res in RESOURCES:
        text = read_text(proc / "pressure" / res)
        psi = parse_pressure(text) if text is not None else {"some": None, "full": None}
        row[f"{res}_some"] = psi["some"]
        row[f"{res}_full"] = psi["full"]
    row["loadavg1"] = None
    text = read_text(proc / "loadavg")
    if text:
        try:
            row["loadavg1"] = float(text.split()[0])
        except (ValueError, IndexError):
            pass
    row["mem_available_kb"] = None
    for line in (read_text(proc / "meminfo") or "").splitlines():
        if line.startswith("MemAvailable:"):
            try:
                row["mem_available_kb"] = int(line.split()[1])
            except (ValueError, IndexError):
                pass
    return row


def sample(out, seconds, interval, proc):
    global _stop
    _stop = False
    old = {s: signal.signal(s, _on_signal) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        end = time.monotonic() + seconds
        with open(out, "a") as handle:
            while not _stop:
                now = time.monotonic()
                row = {"t": round(now, 3)}
                row.update(read_sample(proc))
                handle.write(json.dumps(row) + "\n")
                handle.flush()
                if now + interval >= end:
                    break
                time.sleep(interval)
    finally:
        for s, handler in old.items():
            signal.signal(s, handler)
    return 0


def summarise(path):
    rows = []
    with open(path, errors="replace") as handle:
        for line in handle:
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    out = {"samples": len(rows)}
    for field in FIELDS:
        values = [r[field] for r in rows if isinstance(r.get(field), (int, float))]
        out[field] = {"mean": round(sum(values) / len(values), 3), "max": max(values)} \
            if values else None
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    smp = sub.add_parser("sample", help="append host load samples to a JSONL file")
    smp.add_argument("out")
    smp.add_argument("--seconds", type=float, required=True)
    smp.add_argument("--interval", type=float, default=1.0)
    smp.add_argument("--proc", default="/proc")
    summ = sub.add_parser("summarise", help="mean and max per field")
    summ.add_argument("input")
    args = parser.parse_args(argv)
    if args.cmd == "sample":
        return sample(args.out, args.seconds, args.interval, args.proc)
    print(json.dumps(summarise(args.input)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
