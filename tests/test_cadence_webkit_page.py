"""WebKitGTK cadence page generator."""

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools/cadence/make_webkit_page.py"
SPEC = importlib.util.spec_from_file_location("make_webkit_page", SCRIPT)
page = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(page)


class PageHtml(unittest.TestCase):
    def setUp(self):
        self.html = page.page_html("hdr10-standard/cadence-hdr10-24-1920x1080-660s.mp4")

    def test_video_is_muted_autoplaying_looping_and_relative(self):
        self.assertIn('src="hdr10-standard/cadence-hdr10-24-1920x1080-660s.mp4"', self.html)
        for attribute in ("muted", "autoplay", "loop"):
            self.assertRegex(self.html, rf"<video[^>]*\s{attribute}[\s>]")

    def test_video_fills_the_viewport(self):
        self.assertIn("width: 100vw", self.html)
        self.assertIn("height: 100vh", self.html)

    def test_playback_quality_goes_to_the_title_every_second(self):
        self.assertIn("getVideoPlaybackQuality", self.html)
        self.assertIn("document.title", self.html)
        self.assertIn("droppedVideoFrames", self.html)
        self.assertIn("totalVideoFrames", self.html)
        self.assertIn("setInterval(report, 1000)", self.html)
        self.assertIn('" total="', self.html)

    def test_braces_survive_formatting(self):
        self.assertNotIn("{src}", self.html)
        self.assertNotIn("{{", self.html)


class WritePages(unittest.TestCase):
    def test_one_page_per_rate_beside_the_video_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            written = page.write_pages(tmp)
            self.assertEqual([p.name for p in written],
                             [f"page-{r}.html" for r in ("24000-1001", "24", "25", "30")])
            text = (Path(tmp) / "page-24000-1001.html").read_text()
            self.assertIn("hdr10-standard/cadence-hdr10-24000-1001-1920x1080-660s.mp4", text)

    def test_main_prints_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(page.main([tmp, "--rates", "30"]), 0)
            self.assertTrue((Path(tmp) / "page-30.html").exists())
            self.assertFalse((Path(tmp) / "page-24.html").exists())


if __name__ == "__main__":
    unittest.main()
