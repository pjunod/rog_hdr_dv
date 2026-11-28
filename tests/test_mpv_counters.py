"""mpv counter sampler (fake IPC server) and A/V sync summary."""

import contextlib
import importlib.util
import io
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools/cadence/mpv_counters.py"
SPEC = importlib.util.spec_from_file_location("mpv_counters", SCRIPT)
mc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mc)


class FakeMpv(threading.Thread):
    """Serves get_property; interleaves events; errors on one property."""

    def __init__(self, path, close_after=None):
        super().__init__(daemon=True)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(path)
        self.server.listen(1)
        self.close_after = close_after
        self.served = 0

    def run(self):
        conn, _ = self.server.accept()
        buf = b""
        try:
            while True:
                data = conn.recv(65536)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    req = json.loads(line)
                    name = req["command"][1]
                    conn.sendall(b'{"event":"tick"}\n')
                    if name == "video-sync":
                        reply = {"error": "property unavailable", "request_id": req["request_id"]}
                    elif name == "pause":
                        reply = {"error": "success", "data": False, "request_id": req["request_id"]}
                    else:
                        reply = {"error": "success", "data": 0.001, "request_id": req["request_id"]}
                    conn.sendall(json.dumps(reply).encode() + b"\n")
                    if name == mc.PROPERTIES[-1]:
                        self.served += 1
                        if self.close_after and self.served >= self.close_after:
                            conn.close()
                            return
        except OSError:
            pass
        finally:
            conn.close()
            self.server.close()


class SampleTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.sock = os.path.join(self.dir.name, "s")
        self.out = os.path.join(self.dir.name, "o.jsonl")

    def test_samples_match_by_request_id_with_events_and_errors(self):
        FakeMpv(self.sock, close_after=3).start()
        n = mc.sample(self.sock, self.out, interval=0.05)
        self.assertEqual(n, 3)
        rows = mc.load(self.out)
        self.assertEqual(len(rows), 3)
        self.assertIn("t_mono", rows[0])
        self.assertIsNone(rows[0]["video-sync"])
        self.assertEqual(rows[0]["avsync"], 0.001)
        self.assertIs(rows[0]["pause"], False)
        for name in mc.PROPERTIES:
            self.assertIn(name, rows[0])

    def test_seconds_limit(self):
        srv = FakeMpv(self.sock)
        srv.start()
        n = mc.sample(self.sock, self.out, interval=0.05, seconds=0.2)
        self.assertGreaterEqual(n, 2)

    def test_missing_socket_is_not_a_traceback(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(mc.sample(self.sock + "x", self.out), 0)


def row(t, pt, avsync, pause=False, drops=0):
    return {"t_mono": t, "playback-time": pt, "avsync": avsync, "pause": pause,
            "frame-drop-count": drops, "decoder-frame-drop-count": 0,
            "mistimed-frame-count": 0, "vo-delayed-frame-count": 0}


class SummariseTests(unittest.TestCase):
    def test_pass(self):
        rows = [row(i, i, 0.005 * (-1) ** i) for i in range(10)]
        r = mc.summarise(rows)
        self.assertEqual(r["verdict"], "pass")
        self.assertAlmostEqual(r["max_abs_avsync_ms"], 5.0)
        self.assertIn("20 ms", r["bound_note"])

    def test_fail_over_bound(self):
        rows = [row(i, i, 0.001) for i in range(9)] + [row(9, 9, -0.025)]
        r = mc.summarise(rows)
        self.assertEqual(r["verdict"], "fail")
        self.assertAlmostEqual(r["max_abs_avsync_ms"], 25.0)

    def test_skip_excludes_startup(self):
        rows = [row(0, 0, 0.5), row(1, 1, 0.5)] + [row(i, i, 0.002) for i in range(2, 8)]
        self.assertEqual(mc.summarise(rows)["verdict"], "fail")
        r = mc.summarise(rows, skip_s=2)
        self.assertEqual(r["verdict"], "pass")
        self.assertEqual(r["kept"], 6)

    def test_pause_excluded(self):
        rows = [row(0, 1, 0.001), row(1, 1, 0.9, pause=True), row(2, 2, 0.001)]
        r = mc.summarise(rows)
        self.assertEqual(r["verdict"], "pass")
        self.assertEqual(r["kept"], 2)

    def test_counter_deltas_and_null_avsync(self):
        rows = [row(0, 0, 0.001, drops=2), row(1, 1, None, drops=5), row(2, 2, 0.001, drops=9)]
        r = mc.summarise(rows)
        self.assertEqual(r["counter_deltas"]["frame-drop-count"], 7)
        self.assertEqual(r["avsync_samples"], 2)
        self.assertEqual(r["duration_s"], 2.0)

    def test_empty_fails(self):
        self.assertEqual(mc.summarise([])["verdict"], "fail")


if __name__ == "__main__":
    unittest.main()
