"""The public part of the TV-led tunnel, and the capture analyser (S4).

Every packet, scrambler and picture here is synthetic. The CRC forms are
checked against zlib and a published check value, not against this code.
"""
import contextlib
import io
import json
from pathlib import Path
import random
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/dv_hdmi"))
import dv_tunnel  # noqa: E402

WIDTH, HEIGHT = 192, 64


def picture(seed):
    return bytearray(random.Random(seed).randbytes(WIDTH * HEIGHT * 3))


def packet(seed, scrambler, little=True):
    """zlib's CRC-32 stands in for the unknown one, then a fixed XOR."""
    body = random.Random(seed).randbytes(124)
    crc = zlib.crc32(body).to_bytes(4, "little" if little else "big")
    return bytes(a ^ b for a, b in zip(body + crc, scrambler))


class TunnelTests(unittest.TestCase):
    def test_pixel_layout_is_figure_7(self):
        # Y0=0xABC Cb0=0x123, Y1=0xDEF Cr0=0x456: R=C[11:4] G=Y[11:4],
        # B holds the chroma low nibble in bits 7-4, luma's in bits 3-0.
        rgb = dv_tunnel.pack([0xABC, 0xDEF], [0x123, 0x456])
        self.assertEqual(rgb.hex(), "12ab3c" "45de6f")
        self.assertEqual(dv_tunnel.unpack(rgb),
                         ([0xABC, 0xDEF], [0x123, 0x456]))

    def test_out_of_range_samples_are_refused(self):
        for bad in (-1, 4096):
            with self.assertRaises(ValueError):
                dv_tunnel.pack([bad], [0])

    def test_metadata_goes_only_into_the_chroma_low_bit(self):
        before = picture(1)
        # 0x01 first: seven zeros, then a one (US20180278963A1 [0157]).
        after = dv_tunnel.embed(before, [b"\x01" + bytes(127)])
        y0, c0 = dv_tunnel.unpack(before)
        y1, c1 = dv_tunnel.unpack(after)
        self.assertEqual(y0, y1)
        self.assertEqual([c >> 1 for c in c0], [c >> 1 for c in c1])
        self.assertEqual([c & 1 for c in c1[:16]], [0] * 7 + [1] + [0] * 8)
        self.assertEqual(c0[3 * 1024:], c1[3 * 1024:])
        self.assertEqual([i for i in range(3072) if c1[i] & 1],
                         [7, 1024 + 7, 2048 + 7])

    def test_packets_that_do_not_fit_are_refused(self):
        with self.assertRaises(ValueError):
            dv_tunnel.embed(bytearray(3 * 3071), [bytes(128)])
        with self.assertRaises(ValueError):
            dv_tunnel.embed(picture(1), [bytes(127)])

    def test_crc_matches_independent_values(self):
        # zlib is the reflected form with initial and final 0xFFFFFFFF; the
        # normal form's published check value (CRC-32/MPEG-2) is 0x0376E6E7.
        text = b"123456789"
        self.assertEqual(
            dv_tunnel.crc32(text, True, True, 0xFFFFFFFF) ^ 0xFFFFFFFF, zlib.crc32(text))
        self.assertEqual(dv_tunnel.crc32(text, False, False, 0xFFFFFFFF), 0x0376E6E7)

    def test_packets_are_found_under_picture_content(self):
        key = random.Random(9).randbytes(128)
        sent = [packet(n, key) for n in range(3)]
        self.assertEqual(
            dv_tunnel.packets(dv_tunnel.embed(picture(2), sent)), sent)
        self.assertEqual(dv_tunnel.packets(picture(2)), [])
        self.assertEqual(dv_tunnel.packets(bytes(WIDTH * HEIGHT * 3)), [])

    def test_a_fixed_xor_scrambler_leaves_the_crc_visible(self):
        key = random.Random(9).randbytes(128)
        for little, name in ((True, "little"), (False, "big")):
            sent = [packet(n, key, little) for n in range(4)]
            self.assertEqual(dv_tunnel.crc_of_differences(sent),
                             [f"input reflected, output reflected, {name}-endian"])

    def test_no_crc_is_claimed_without_proof(self):
        rng = random.Random(5)
        changing = [packet(n, rng.randbytes(128)) for n in range(4)]
        self.assertEqual(dv_tunnel.crc_of_differences(changing), [])
        self.assertIsNone(dv_tunnel.crc_of_differences(changing[:1] * 3))
        # One packet under another sequence is enough to refute a match.
        key = random.Random(9).randbytes(128)
        mixed = [packet(n, key) for n in range(4)] + changing[:1]
        self.assertEqual(dv_tunnel.crc_of_differences(mixed), [])

    def test_a_late_bad_packet_refutes_a_match(self):
        key = random.Random(9).randbytes(128)
        many = [packet(n, key) for n in range(80)]
        bad = packet(99, random.Random(10).randbytes(128))
        self.assertEqual(len(dv_tunnel.crc_of_differences(many)), 1)
        self.assertEqual(dv_tunnel.crc_of_differences(many + [bad]), [])

    def test_a_crc_over_scrambled_bytes_matches_any_scrambler(self):
        # Why a match does not prove a fixed scrambler.
        rng = random.Random(5)
        sent = []
        for _ in range(4):
            body = rng.randbytes(124)
            sent.append(body + zlib.crc32(body).to_bytes(4, "little"))
        self.assertEqual(dv_tunnel.crc_of_differences(sent),
                         ["input reflected, output reflected, little-endian"])

    def test_damage_does_not_hide_packets(self):
        key = random.Random(9).randbytes(128)
        sent = [packet(n, key) for n in range(4)]
        frame = dv_tunnel.embed(picture(2), sent)
        frame[2] ^= 0x10                      # one copy of the first group
        for copy in range(3):                 # every copy of the second
            at = (384 + 128 * copy) * 8 + copy
            frame[3 * at + 2] ^= 0x10
        report = dv_tunnel.analyse([frame])
        self.assertEqual(report["frames"][0], {
            "groups": [0, 2, 3], "damaged_groups": [0], "flat_groups": []})
        self.assertEqual(dv_tunnel.packets(frame), [sent[0], *sent[2:]])

    def test_flat_content_is_reported_but_not_used(self):
        report = dv_tunnel.analyse([bytes(WIDTH * HEIGHT * 3)])
        self.assertEqual(report["frames"][0]["groups"], [])
        self.assertEqual(report["frames"][0]["flat_groups"], [0, 1, 2, 3])
        self.assertEqual(report["distinct_packets"], 0)

    def test_command_reports_and_refuses(self):
        key = random.Random(9).randbytes(128)
        with tempfile.TemporaryDirectory() as folder:
            names = []
            for n in range(2):
                name = Path(folder, f"{n}.rgb")
                name.write_bytes(dv_tunnel.embed(picture(n), [packet(n, key)]))
                names.append(str(name))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    dv_tunnel.main([str(WIDTH), str(HEIGHT), *names]), 0)
            report = json.loads(out.getvalue())
            self.assertEqual([f["groups"] for f in report["frames"]], [[0], [0]])
            self.assertEqual(report["distinct_packets"], 2)
            self.assertEqual(report["crc_of_differences"],
                             ["input reflected, output reflected, little-endian"])
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(dv_tunnel.main(["1", "1", names[0]]), 65)
                self.assertEqual(dv_tunnel.main(["1", "1"]), 64)


if __name__ == "__main__":
    unittest.main()
