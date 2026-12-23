"""Digital receiver controls for the 500 Hz test fixture."""
import math
import unittest

from tools.check_dolby_tone import measure, unpack


class ReceiverTests(unittest.TestCase):
    def test_detect_two_missing_periods_even_if_payloads_decode(self):
        for codec, size in (("truehd", 61440), ("eac3", 24576)):
            burst = bytearray(size)
            if codec == "truehd":
                burst[:12] = bytes.fromhex("72f81f4e1600f0ef9e070300")
                for i in range(24):
                    burst[28 if not i else 8 + 2560*i] = 4
            else:
                burst[:10] = bytes.fromhex("72f81f4e15000004770b")
            payload, holes, count = unpack(burst + bytes(2*size) + burst, codec)
            self.assertEqual((holes, count), ([1, 2], 4))
            self.assertEqual(len(payload), 384 if codec == "truehd" else 2048)
            with self.assertRaises(ValueError):
                unpack(burst + b"XX" + burst, codec)

    def test_detect_decoded_silence_and_wrong_frequency(self):
        tone = [round(960 * math.sin(i * math.pi / 48)) for i in range(480)]
        other = [round(960 * math.sin(i * math.pi / 24)) for i in range(480)]
        samples = tone * 1000
        self.assertEqual(measure(samples, "truehd", [], 500)["low_bins"], 0)
        samples[48000:49920] = [0] * 1920
        samples[96000:96480] = other
        self.assertEqual(measure(samples, "truehd", [], 500)["low_bins"], 5)
