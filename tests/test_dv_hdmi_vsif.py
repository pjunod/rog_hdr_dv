"""Dolby Vision vendor InfoFrame payloads (S1)."""
import contextlib
import io
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/dv_hdmi"))
import dv_vsif  # noqa: E402


def frame(payload):
    header = [0x81, 0x01, len(payload)]
    return bytes(header + [(-sum(header) - sum(payload)) % 256]) + payload


class VsifTests(unittest.TestCase):
    def test_low_latency_and_standard_payloads(self):
        # PB1..PB3 is the OUI 00-D0-46 least significant byte first, then the
        # published PB4 values: 0x03 low latency, 0x02 TV-led; 27 bytes in all.
        self.assertEqual(dv_vsif.payload(True).hex(), "46d00003" + "00" * 23)
        self.assertEqual(dv_vsif.payload(False).hex(), "46d00002" + "00" * 23)

    def test_a_captured_payload_or_whole_frame_is_accepted(self):
        pb = bytes([0x46, 0xD0, 0x00, 0x03, 0x00, 0x0A, 0x7C]) + bytes(20)
        self.assertEqual(dv_vsif.captured(pb.hex(" ")), pb)
        self.assertEqual(dv_vsif.captured(frame(pb).hex(":")), pb)

    def test_bad_captures_are_refused(self):
        good = dv_vsif.payload(True)
        bad_sum = bytearray(frame(good))
        bad_sum[3] ^= 1
        for text in ["zz", good.hex()[:-2], ("0c0300" + good.hex()[6:]),
                     ("46d00001" + "00" * 23), bad_sum.hex()]:
            with self.assertRaises(ValueError, msg=text):
                dv_vsif.captured(text)

    def test_cli(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(dv_vsif.main(["lldv"]), 0)
            self.assertEqual(dv_vsif.main(["capture", "46d000"]), 65)
            self.assertEqual(dv_vsif.main([]), 64)
        self.assertEqual(out.getvalue(), "46d00003" + "00" * 23 + "\n")


if __name__ == "__main__":
    unittest.main()
