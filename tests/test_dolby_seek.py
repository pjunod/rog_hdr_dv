"""Exercise the pull-capture oracle against both observed failure shapes."""
import unittest

from tools.check_dolby_seek import check


class DolbySeekTests(unittest.TestCase):
    def test_seek_at_partial_and_complete_periods(self):
        for codec, tag, stride, frames, cut in [
            ("eac3", 21, 4, 6144, 2048),
            ("truehd", 22, 16, 3840, 3584),
            ("truehd", 22, 16, 3840, 1280),
        ]:
            with self.subTest(codec=codec, cut=cut):
                size = stride * frames
                header = bytes((0x72, 0xf8, 0x1f, 0x4e, tag, 0))
                old = (header + b"old").ljust(size, b"\0")
                new = (header + b"new").ljust(size, b"\0")
                idle = bytes((0x72, 0xf8, 0x1f, 0x4e, 3, 0, 32, 0)).ljust(16, b"\0") * (size // 16)
                for gate in (cut, frames):
                    for gap in (0, 2):
                        for fill in (bytes(size), idle):
                            data = old + fill * gap + new
                            self.assertEqual(check(codec, data, old, [(gate, new)]), [gap])
                for bad in [old[:cut * stride] + new, old + old + new,
                            old + bytes(stride) + new, old + bytes(size),
                            old + new[:-stride]]:
                    with self.assertRaises(ValueError):
                        check(codec, bad, old, [(cut, new)])
