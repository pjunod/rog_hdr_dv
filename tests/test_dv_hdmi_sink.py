"""The HDMI Dolby Vision sink model (tools/dv_hdmi), built against libdisplay-info.

The EDIDs here are written by this test from the block layouts libdisplay-info
0.3.0 parses (cta.c parse_dolby_video_block); none comes from a device or from
another project's test data. Each expectation is computed independently in
Python, so the C conversion is checked, not echoed.

Needs a C compiler and libdisplay-info >= 0.3.0 visible to pkg-config (set
PKG_CONFIG_PATH for a private prefix). See docs/DV_HDMI.md.
"""

import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/dv_hdmi"


def pq12_nits(code):
    m1, m2 = 2610 / 16384, 2523 / 4096 * 128
    c1, c2, c3 = 3424 / 4096, 2413 / 4096 * 32, 2392 / 4096 * 32
    if code <= 0:
        return 0.0
    e = (code / 4095) ** (1 / m2)
    return 10000 * (max(e - c1, 0) / (c2 - c3 * e)) ** (1 / m1)


def checksum(block):
    block[127] = (-sum(block[:127])) & 0xFF
    return block


def base_block(extensions):
    b = bytearray(128)
    b[0:8] = bytes([0, 255, 255, 255, 255, 255, 255, 0])
    # Manufacturer "PLX" (compressed ASCII), product 1, EDID 1.4.
    letters = [ord(c) - 64 for c in "PLX"]
    code = letters[0] << 10 | letters[1] << 5 | letters[2]
    b[8], b[9] = code >> 8, code & 0xFF
    b[10] = 1
    b[16], b[17] = 1, 36          # week 1, year 2026
    b[18], b[19] = 1, 4
    b[20] = 0xA5                  # digital, 10 bpc, HDMI-a
    b[21], b[22] = 60, 34         # cm
    b[23] = 120                   # gamma 2.2
    b[24] = 0x06
    # Display range limits and a name descriptor keep the base block plain.
    b[54:72] = bytes([0, 0, 0, 0xFD, 0, 24, 75, 15, 135, 60, 0, 10, 32, 32, 32, 32, 32, 32])
    b[72:90] = bytes([0, 0, 0, 0xFC, 0]) + b"TEST TV\n" + b"     "
    b[90:108] = bytes([0, 0, 0, 0x10, 0] + [0] * 13)
    b[108:126] = bytes([0, 0, 0, 0x10, 0] + [0] * 13)
    b[126] = extensions
    return checksum(b)


def cta_block(data_blocks):
    payload = b"".join(data_blocks)
    if len(payload) > 123:
        raise ValueError("data blocks too long")
    b = bytearray(128)
    b[0], b[1], b[2], b[3] = 0x02, 3, 4 + len(payload), 0
    b[4:4 + len(payload)] = payload
    return checksum(b)


def dolby_block(data):
    body = bytes([0x01, 0x46, 0xD0, 0x00]) + bytes(data)
    return bytes([(7 << 5) | len(body)]) + body


def edid(*data_blocks):
    return bytes(base_block(1)) + bytes(cta_block(list(data_blocks)))


def v0(prim12, white12, pq_min, pq_max, yuv422=1, dimming=0):
    d = bytearray(17)
    d[0] = (0 << 5) | dimming << 2 | 1 << 1 | yuv422
    for i, (x, y) in enumerate(list(prim12) + [white12]):
        d[1 + 3 * i] = (x & 0xF) << 4 | (y & 0xF)
        d[2 + 3 * i] = x >> 4
        d[3 + 3 * i] = y >> 4
    d[13] = (pq_min & 0xF) << 4 | (pq_max & 0xF)
    d[14], d[15] = pq_min >> 4, pq_max >> 4
    d[16] = 2 << 4 | 1
    return d


def v1_long(max_code, min_code, low_latency, prim8, p3=1):
    d = bytearray(10)
    d[0] = (1 << 5) | (0 << 2) | 1 << 1 | 1
    d[1] = max_code << 1
    d[2] = min_code << 1 | p3
    d[3] = int(low_latency)
    d[4:10] = bytes(prim8)
    return d


def v1_compact(max_code, min_code, low_latency, rx, ry, gx, gy, bx, by):
    d = bytearray(7)
    d[0] = (1 << 5) | 1 << 1 | 1
    d[1] = max_code << 1
    d[2] = min_code << 1 | 1
    d[3] = bx << 5 | by << 2 | int(low_latency)
    d[4] = gx << 1 | (ry & 1)
    d[5] = gy << 1 | (ry >> 1 & 1)
    d[6] = rx << 3 | (ry >> 2)
    return d


def v2(min_idx, max_idx, interface, yuv444, rx, ry, gx, gy, bx, by):
    d = bytearray(7)
    d[0] = (2 << 5) | (0 << 2) | 0 << 1 | 1
    d[1] = min_idx << 3 | 1 << 2 | 0
    d[2] = max_idx << 3 | interface
    d[3] = gx << 1 | (yuv444 >> 1)
    d[4] = gy << 1 | (yuv444 & 1)
    d[5] = rx << 3 | bx
    d[6] = ry << 3 | by
    return d


def build(out):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    pkg = shutil.which("pkg-config")
    if not cc or not pkg:
        raise unittest.SkipTest("needs a C compiler and pkg-config")
    flags = subprocess.run([pkg, "--cflags", "--libs", "--static", "libdisplay-info >= 0.3.0"],
                           capture_output=True, text=True)
    if flags.returncode:
        raise unittest.SkipTest("libdisplay-info >= 0.3.0 is not visible to pkg-config")
    subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                    str(TOOL / "dv_sink.c"), str(TOOL / "dv_sink_json.c"), "-o", str(out),
                    *flags.stdout.split()], check=True)


class DvHdmiSink(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.binary = Path(cls.tmp.name) / "dv-sink-json"
        build(cls.binary)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_edid(self, data):
        path = Path(self.tmp.name) / "edid.bin"
        path.write_bytes(data)
        result = subprocess.run([str(self.binary), str(path)], capture_output=True, text=True)
        return result.returncode, json.loads(result.stdout)

    def assertXY(self, got, expected):
        self.assertEqual(len(got), 8)
        for g, e in zip(got, expected):
            self.assertAlmostEqual(g, e, places=6)

    def test_an_edid_without_a_dolby_block_is_no_sink(self):
        code, out = self.run_edid(edid())
        self.assertEqual((code, out["status"]), (1, 0))
        self.assertIn("no Dolby Vision block", out["why"])

    def test_v0_is_tv_led_only_with_12bit_pq_target_and_stated_white(self):
        prim = [(2785, 1174), (696, 3243), (537, 189)]     # near BT.2020
        white = (1281, 1348)
        code, out = self.run_edid(edid(dolby_block(v0(prim, white, 62, 3079))))
        self.assertEqual((code, out["status"], out["block_version"]), (0, 1, 0))
        self.assertEqual((out["standard"], out["low_latency"], out["low_latency_444"]),
                         (True, False, False))
        self.assertAlmostEqual(out["min_nits"], pq12_nits(62), places=5)
        self.assertAlmostEqual(out["max_nits"], pq12_nits(3079), places=4)
        self.assertXY(out["xy"], [v / 4096 for p in prim + [white] for v in p])
        self.assertEqual((out["luminance_source"], out["xy_source"]), ("pq-12bit", "v0-12bit"))

    def test_v1_long_form_with_low_latency(self):
        prim8 = [176, 82, 66, 184, 38, 12]
        code, out = self.run_edid(edid(dolby_block(v1_long(14, 6, True, prim8))))
        self.assertEqual((code, out["block_version"]), (0, 1))
        self.assertEqual((out["standard"], out["low_latency"]), (True, True))
        self.assertAlmostEqual(out["max_nits"], 100 + 50 * 14, places=6)
        self.assertAlmostEqual(out["min_nits"], (6 / 127) ** 2, places=6)
        self.assertXY(out["xy"], [v / 256 for v in prim8] + [0.3127, 0.3290])
        self.assertEqual((out["luminance_source"], out["xy_source"]), ("nits", "v1-8bit"))

    def test_v1_compact_form_without_low_latency(self):
        code, out = self.run_edid(edid(dolby_block(v1_compact(16, 4, False, 10, 13, 70, 80, 3, 5))))
        self.assertEqual(code, 0)
        self.assertEqual((out["standard"], out["low_latency"]), (True, False))
        expected = [0.625 + 10 * (0.74609375 - 0.625) / 31, 0.25 + 13 * (0.37109375 - 0.25) / 31,
                    70 * 0.49609375 / 127, 0.5 + 80 * (0.99609375 - 0.5) / 127,
                    0.125 + 3 * (0.15234375 - 0.125) / 7, 0.03125 + 5 * (0.05859375 - 0.03125) / 7,
                    0.3127, 0.3290]
        self.assertXY(out["xy"], expected)
        self.assertEqual(out["xy_source"], "v1-compact")

    def test_v2_every_interface(self):
        # interface: (standard, low-latency RGB/4:4:4); low latency 4:2:2 is always offered.
        for interface, standard, ll444 in ((0, False, False), (1, False, True),
                                           (2, True, False), (3, True, True)):
            with self.subTest(interface=interface):
                code, out = self.run_edid(edid(dolby_block(v2(3, 20, interface, 2, 12, 20, 40, 90, 4, 5))))
                self.assertEqual((code, out["block_version"]), (0, 2))
                self.assertEqual((out["standard"], out["low_latency"], out["low_latency_444"]),
                                 (standard, True, ll444))
                self.assertEqual(out["low_latency_444_bits"], 12 if ll444 else 0)
                self.assertAlmostEqual(out["min_nits"], pq12_nits(20 * 3), places=6)
                self.assertAlmostEqual(out["max_nits"], pq12_nits(2055 + 65 * 20), places=4)
                self.assertXY(out["xy"], [0.625 + 12 / 256, 0.25 + 20 / 256, 40 / 256, 0.5 + 90 / 256,
                                          0.125 + 4 / 256, 0.03125 + 5 / 256, 0.3127, 0.3290])

    def test_v2_444_depths(self):
        for yuv444, bits in ((0, 0), (1, 10), (2, 12)):
            with self.subTest(yuv444=yuv444):
                code, out = self.run_edid(edid(dolby_block(v2(0, 10, 1, yuv444, 12, 20, 40, 90, 4, 5))))
                self.assertEqual(code, 0)
                self.assertTrue(out["low_latency_444"])
                self.assertEqual(out["low_latency_444_bits"], bits)

    def test_unusable_primaries_and_ranges_are_refused(self):
        prim = [(2785, 1174), (696, 3243), (537, 189)]
        cases = {
            "white outside the triangle": v0(prim, (3800, 100), 62, 3079),
            "collinear primaries": v0([(1000, 1000), (2000, 2000), (3000, 3000)], (1281, 1348), 62, 3079),
            "min above max": v0(prim, (1281, 1348), 3000, 62),
        }
        for name, block in cases.items():
            with self.subTest(name):
                code, out = self.run_edid(edid(dolby_block(block)))
                self.assertEqual((code, out["status"]), (2, -1))
                self.assertIn("unusable", out["why"])

    def test_versions_3_to_7_are_refused_not_crashed(self):
        # libdisplay-info 0.3.0 accepts these versions with no block parsed.
        prim = [(2785, 1174), (696, 3243), (537, 189)]
        for version in range(3, 8):
            with self.subTest(version=version):
                block = v0(prim, (1281, 1348), 62, 3079)
                block[0] = (version << 5) | (block[0] & 0x1F)
                code, out = self.run_edid(edid(dolby_block(block)))
                self.assertEqual((code, out["status"]), (2, -1))
                self.assertIn("unknown version", out["why"])

    def test_a_short_or_ragged_edid_is_refused(self):
        for data in (b"", bytes(100), edid()[:200]):
            with self.subTest(size=len(data)):
                code, out = self.run_edid(data)
                self.assertEqual((code, out["status"]), (2, -1))

    def test_pq_conversion_matches_st2084_anchors(self):
        # ST 2084: code 4095 is 10000 cd/m²; about 2081 is 100 cd/m².
        self.assertAlmostEqual(pq12_nits(4095), 10000, places=6)
        self.assertTrue(95 < pq12_nits(2081) < 105)


if __name__ == "__main__":
    unittest.main()
