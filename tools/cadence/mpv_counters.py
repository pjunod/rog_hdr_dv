#!/usr/bin/env python3
"""Sample mpv player counters over its JSON IPC socket and summarise A/V sync.

Player-internal counters are recorded alongside the flip trace, never instead
of it (docs/FRAME_RATE_MATCHING.md section 4.1). The audio-sync bound checked
by `summarise` is design section 8's +/-20 ms. Run mpv with
--input-ipc-server=SOCKET; this tool only reads properties.
"""

import argparse
import json
import math
import signal
import socket
import sys
import time

PROPERTIES = (
    "avsync", "frame-drop-count", "decoder-frame-drop-count",
    "mistimed-frame-count", "vo-delayed-frame-count", "vsync-jitter",
    "vsync-ratio", "display-fps", "estimated-vf-fps", "container-fps",
    "playback-time", "pause", "video-sync",
)
COUNTERS = ("frame-drop-count", "decoder-frame-drop-count",
            "mistimed-frame-count", "vo-delayed-frame-count")
BOUND_NOTE = "bound is design section 8: mpv avsync within +/-20 ms"

_stop = False


def _on_signal(signum, frame):
    global _stop
    _stop = True


class Closed(Exception):
    """The player closed the socket."""


class Client:
    def __init__(self, sock):
        self.sock = sock
        self.buf = b""
        self.next_id = 1

    def _lines(self, deadline):
        """Yield decoded JSON objects until deadline; raise Closed at EOF."""
        while True:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                if not line.strip():
                    continue
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            self.sock.settimeout(remaining)
            try:
                data = self.sock.recv(65536)
            except socket.timeout:
                return
            except OSError:
                raise Closed()
            if not data:
                raise Closed()
            self.buf += data

    def get_properties(self, names, timeout=1.0):
        ids = {}
        payload = b""
        for name in names:
            rid = self.next_id
            self.next_id += 1
            ids[rid] = name
            payload += json.dumps({"command": ["get_property", name],
                                   "request_id": rid}).encode() + b"\n"
        try:
            self.sock.settimeout(timeout)
            self.sock.sendall(payload)
        except OSError:
            raise Closed()
        values = {name: None for name in names}
        pending = set(ids)
        for message in self._lines(time.monotonic() + timeout):
            if "event" in message:
                continue
            rid = message.get("request_id")
            if rid in pending:
                pending.discard(rid)
                if message.get("error") == "success":
                    values[ids[rid]] = message.get("data")
                if not pending:
                    break
        return values


def sample(path, out_path, interval=1.0, seconds=None):
    """Write one JSON line per interval; return the number of samples."""
    global _stop
    _stop = False
    old = {s: signal.signal(s, _on_signal) for s in (signal.SIGINT, signal.SIGTERM)}
    count = 0
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        try:
            sock.connect(path)
        except OSError as exc:
            print(f"cannot connect to {path}: {exc}", file=sys.stderr)
            return 0
        client = Client(sock)
        start = time.monotonic()
        with open(out_path, "w") as out:
            while not _stop:
                now = time.monotonic()
                if seconds is not None and now - start >= seconds:
                    break
                try:
                    values = client.get_properties(PROPERTIES, timeout=max(interval, 0.2))
                except Closed:
                    break
                row = {"t_mono": time.monotonic()}
                row.update(values)
                out.write(json.dumps(row) + "\n")
                out.flush()
                count += 1
                deadline = now + interval
                while not _stop and time.monotonic() < deadline:
                    time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
    finally:
        sock.close()
        for s, handler in old.items():
            signal.signal(s, handler)
    return count


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value) else None


def summarise(rows, skip_s=0.0, bound_ms=20.0):
    """Report |avsync| statistics over the kept window and counter deltas."""
    kept = []
    for row in rows:
        if row.get("pause") is True:
            continue
        pt = _num(row.get("playback-time"))
        if pt is None or pt < skip_s:
            continue
        kept.append(row)
    errors = sorted(abs(v) * 1000.0 for v in (_num(r.get("avsync")) for r in kept)
                    if v is not None)
    report = {"samples": len(rows), "kept": len(kept), "skip_s": skip_s,
              "bound_ms": bound_ms, "bound_note": BOUND_NOTE}
    times = [r["t_mono"] for r in kept if _num(r.get("t_mono")) is not None]
    report["duration_s"] = round(times[-1] - times[0], 3) if len(times) > 1 else 0.0
    deltas = {}
    for name in COUNTERS:
        series = [_num(r.get(name)) for r in kept]
        series = [v for v in series if v is not None]
        deltas[name] = series[-1] - series[0] if len(series) > 1 else None
    report["counter_deltas"] = deltas
    if errors:
        index = min(len(errors) - 1, math.ceil(0.99 * len(errors)) - 1)
        report["avsync_samples"] = len(errors)
        report["max_abs_avsync_ms"] = round(errors[-1], 3)
        report["p99_abs_avsync_ms"] = round(errors[index], 3)
        report["verdict"] = "pass" if errors[-1] <= bound_ms else "fail"
    else:
        report["avsync_samples"] = 0
        report["max_abs_avsync_ms"] = None
        report["p99_abs_avsync_ms"] = None
        report["verdict"] = "fail"
        report["reason"] = "no avsync samples in the kept window"
    return report


def load(path):
    rows = []
    with open(path) as handle:
        for line in handle:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    smp = sub.add_parser("sample", help="sample counters from an mpv IPC socket")
    smp.add_argument("socket")
    smp.add_argument("out")
    smp.add_argument("--interval", type=float, default=1.0)
    smp.add_argument("--seconds", type=float)
    summ = sub.add_parser("summarise", help="A/V sync verdict from a sample file")
    summ.add_argument("input")
    summ.add_argument("--skip", type=float, default=0.0,
                      help="seconds of playback-time to ignore at the start")
    summ.add_argument("--bound-ms", type=float, default=20.0)
    args = parser.parse_args(argv)
    if args.command == "sample":
        n = sample(args.socket, args.out, args.interval, args.seconds)
        print(json.dumps({"samples": n, "out": args.out}))
        return 0 if n else 1
    report = summarise(load(args.input), args.skip, args.bound_ms)
    print(json.dumps(report, indent=1))
    return 0 if report["verdict"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
