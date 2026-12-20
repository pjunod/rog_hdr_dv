"""Exercise the IEC 61937 capture scanner on synthetic bursts for both codecs."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.scan_iec61937 import scan

CODECS = {"eac3": (21, 6144), "truehd": (22, 15360)}
ROOT = Path(__file__).resolve().parent.parent


def pre(data_type, pd, *, sub=0, error=0, info=0, bitstream=0):
    pc = data_type | sub << 5 | error << 7 | info << 8 | bitstream << 13
    return bytes((0x72, 0xf8, 0x1f, 0x4e)) + pc.to_bytes(2, "little") + pd.to_bytes(2, "little")


def audio(codec, *, pd=16, spacing=None, **fields):
    tag, period = CODECS[codec]
    return (pre(tag, pd, **fields) + bytes(range(1, pd + 1))).ljust((spacing or period) * 4, b"\0")


def pause(frames=4, *, pd=32, words=(7, 0), **fields):
    body = b"".join(w.to_bytes(2, "little") for w in words)
    return (pre(3, pd, **fields) + body).ljust(frames * 4, b"\0")


class ScanTests(unittest.TestCase):
    def each(self):
        for codec, (tag, period) in CODECS.items():
            with self.subTest(codec=codec):
                yield codec, period

    def test_continuous_audio(self):
        for codec, _ in self.each():
            r = scan(codec, audio(codec) * 3)
            self.assertEqual((r["violations"], r["gaps"], r["counts"]["audio"]), ([], [], 3))

    def test_zero_gap(self):
        for codec, period in self.each():
            data = audio(codec) + bytes(2 * period * 4) + audio(codec)
            r = scan(codec, data)
            self.assertEqual(r["gaps"], [{"start": period, "frames": 2 * period, "pauses": 0,
                                          "unfilled": 2 * period}])
            self.assertEqual(r["violations"], [])
            self.assertTrue(scan(codec, data, require_pause=True)["violations"])

    def test_edge_gaps_never_fail(self):
        for codec, _ in self.each():
            data = bytes(64) + audio(codec) * 2 + bytes(64)
            r = scan(codec, data, require_pause=True)
            self.assertEqual([g["start"] for g in r["gaps"]], [0, 16 + 2 * CODECS[codec][1]])
            self.assertEqual(r["violations"], [])

    def test_pause_filled_gap(self):
        for codec, period in self.each():
            data = audio(codec) + pause(info=1) + pause() * (period // 4 - 1) + audio(codec)
            r = scan(codec, data, require_pause=True)
            self.assertEqual(r["gaps"], [{"start": period, "frames": period, "pauses": period // 4,
                                          "unfilled": 0}])
            self.assertEqual((r["violations"], r["warnings"]), ([], []))
            self.assertEqual(r["counts"]["stop"], 1)
            self.assertEqual(scan(codec, data)["bursts"][1]["kind"], "pause")

    def test_pause_pd_and_reserved_word(self):
        for codec, _ in self.each():
            data = audio(codec) + pause(pd=48)
            self.assertEqual(scan(codec, data)["violations"],
                             ["pause at frame %d: Pd 48 (expected 32 bits)" % CODECS[codec][1]])
            data = audio(codec) + pause(words=(7, 9))
            self.assertTrue(any("second payload word 9" in v for v in scan(codec, data)["violations"]))
            # The gap length is optional and never checked.
            self.assertEqual(scan(codec, audio(codec) + pause(words=(1234, 0)))["violations"], [])

    def test_pause_spacing_and_coverage(self):
        for codec, period in self.each():
            data = audio(codec) + pause(8) * 4 + audio(codec)
            r = scan(codec, data)
            self.assertEqual((r["violations"], len(r["warnings"])), ([], 3))
            self.assertEqual(r["gaps"][0]["unfilled"], 16)
            self.assertTrue(scan(codec, data, strict_period=True)["violations"])
            self.assertTrue(scan(codec, data, require_pause=True)["violations"])
            self.assertEqual(scan(codec, data, pause_period=8)["warnings"], [])
            self.assertEqual(scan(codec, data, pause_period=8)["gaps"][0]["unfilled"], 0)

    def test_pause_field_violations(self):
        for codec, _ in self.each():
            for fields, text in [({"bitstream": 1}, "bitstream"), ({"info": 5}, "dependent info"),
                                 ({"error": 1}, "error flag"), ({"sub": 1}, "sub-type")]:
                data = audio(codec, bitstream=2) + pause(**{"bitstream": 2, **fields})
                with self.subTest(text=text):
                    self.assertTrue(any(text in v for v in scan(codec, data)["violations"]))
            lead = pause() + audio(codec, bitstream=3)
            self.assertTrue(scan(codec, lead)["violations"])

    def test_stream_violations(self):
        for codec, period in self.each():
            garbage = bytearray(audio(codec) * 2)
            garbage[101] = 1
            overrun = pre(CODECS[codec][0], period * 4) + bytes(period * 4 + 8)
            short = audio(codec, spacing=period - 16) + audio(codec)
            other = pre(7, 8) + bytes(8) + bytes(16)
            for data, text in [(bytes(garbage), "non-zero"), (overrun, "exceeds its repetition period"),
                               (short, "cut short"), (other, "unexpected data-type 7")]:
                with self.subTest(text=text):
                    self.assertTrue(any(text in v for v in scan(codec, data)["violations"]))
            hidden = pre(CODECS[codec][0], 400) + bytes(8) + audio(codec)
            self.assertTrue(any("possible overrun" in w for w in scan(codec, hidden)["warnings"]))
            with self.assertRaises(ValueError):
                scan(codec, bytes(18))
        with self.assertRaises(ValueError):
            scan("truehd", bytes(20))
        with self.assertRaises(ValueError):
            scan("ac3", bytes(16))

    def test_captures_without_audio_fail(self):
        for codec, period in self.each():
            for data in (b"", bytes(10 * period * 4), pause() * 100):
                with self.subTest(size=len(data)):
                    self.assertIn("no audio burst in the capture",
                                  scan(codec, data, require_pause=True, strict_period=True)["violations"])
            self.assertEqual(scan(codec, audio(codec))["violations"], [])
            self.assertTrue(scan(codec, audio(codec), require_pause=True)["violations"])

    def test_burst_cut_short_by_the_other_kind(self):
        for codec, period in self.each():
            cut_audio = audio(codec, spacing=period // 2) + pause() * (period // 8) + audio(codec)
            cut_pause = audio(codec) + pause() * (period // 4 - 1) + pause(3) + audio(codec) + bytes(4)
            for data in (cut_audio, cut_pause):
                with self.subTest(size=len(data)):
                    v = scan(codec, data, require_pause=True, strict_period=True)["violations"]
                    self.assertTrue(any("cut short" in x for x in v), v)

    def test_patch_idle_pattern_fills_a_gap(self):
        # The exact 16-byte idle unit that patch 0024 repeats through a gap.
        idle = bytes((0x72, 0xf8, 0x1f, 0x4e, 3, 0, 32, 0)) + bytes(8)
        for codec, period in self.each():
            data = audio(codec) + idle * (2 * period // 4) + audio(codec)
            r = scan(codec, data, require_pause=True, strict_period=True, complete=True)
            self.assertEqual((r["violations"], r["warnings"]), ([], []))
            self.assertEqual(r["gaps"][0]["unfilled"], 0)

    def test_truncated_final_burst(self):
        for codec, _ in self.each():
            data = (audio(codec, pd=100))[:48]
            r = scan(codec, data)
            self.assertEqual(r["violations"], [])
            self.assertIn("truncated_at_end", r["warnings"][0])
            self.assertTrue(scan(codec, data, complete=True)["violations"])

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "capture.bin")
            for data, status in [(audio("eac3") * 2, 0), (audio("eac3") + bytes(4 * 6144) + audio("eac3"), 1)]:
                path.write_bytes(data)
                run = subprocess.run([sys.executable, "tools/scan_iec61937.py", "eac3", str(path),
                                      "--require-pause", "--json"], cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(run.returncode, status)
                self.assertEqual(json.loads(run.stdout)["counts"]["audio"], 2)


if __name__ == "__main__":
    unittest.main()
