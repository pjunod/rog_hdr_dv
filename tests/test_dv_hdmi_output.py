"""dv-hdmi-output (tools/dv_hdmi/dv_hdmi_output.c) against a fake libdrm. Needs a C compiler."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools/dv_hdmi/dv_hdmi_output.c"
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dv_hdmi_fake_drm import build  # noqa: E402


@unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
class OutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="dvoutput")
        cls.tool = build(SOURCE, cls.dir, "dv-hdmi-output")
        (Path(cls.dir) / "card1").write_text("")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def run_tool(self, *args, **env):
        return subprocess.run([self.tool, *args], capture_output=True, text=True,
                              env=dict(os.environ, DV_HDMI_DRI_DIR=self.dir, **env), timeout=10)

    def play(self, fmt="YCbCr422", bpc="10", **env):
        return self.run_tool("3", fmt, bpc, "sh", "-c", 'echo "played $*"; exit 7', "sh", "a b", "c", **env)

    def test_sets_format_and_depth_together_then_becomes_the_command(self):
        r = self.play(FAKE_DRM="11=0:0:0")
        self.assertEqual(r.stderr, "FAKE commit flags=1024 11.78=2 11.79=3\n")
        self.assertEqual(r.stdout, "played a b c\n")
        self.assertEqual(r.returncode, 7)

    def test_a_driver_without_the_properties_or_the_value_does_not_play(self):
        for spec, fmt, bpc, named in (("11=0", "YCbCr422", "10", "NV_CONNECTOR_COLOR_FORMAT=YCbCr422"),
                                      ("11", "YCbCr422", "10", "NV_CONNECTOR_COLOR_FORMAT=YCbCr422"),
                                      ("11=0:0:0", "YCbCr420", "10", "NV_CONNECTOR_COLOR_FORMAT=YCbCr420"),
                                      ("11=0:0:0", "YCbCr422", "16", "NV_CONNECTOR_OUTPUT_BPC=16")):
            with self.subTest(spec=spec, fmt=fmt, bpc=bpc):
                r = self.play(fmt, bpc, FAKE_DRM=spec)
                self.assertEqual(r.returncode, 69)
                self.assertIn(f"the driver has no {named}", r.stderr)
                self.assertNotIn("FAKE commit", r.stderr)
                self.assertEqual(r.stdout, "")

    def test_a_refused_commit_does_not_play(self):
        r = self.play(FAKE_DRM="11=0:0:0", FAKE_COMMIT_FAIL="1")
        self.assertEqual((r.returncode, r.stdout), (69, ""))
        self.assertIn("not accepted", r.stderr)

    def test_only_a_lease_of_one_connector_is_touched(self):
        for spec in ("11=0:0:0,12=0:0:0", ""):
            r = self.play(FAKE_DRM=spec)
            self.assertEqual((r.returncode, r.stdout), (69, ""))
            self.assertNotIn("FAKE commit", r.stderr)

    def test_refuses_a_descriptor_that_is_not_kms(self):
        r = self.play(FAKE_DRM="11=0:0:0", FAKE_NOT_KMS="1")
        self.assertEqual((r.returncode, r.stdout), (69, ""))

    def test_a_command_that_cannot_start_is_unavailable(self):
        r = self.run_tool("3", "YCbCr422", "10", "/nonexistent/player", FAKE_DRM="11=0:0:0")
        self.assertEqual(r.returncode, 69)
        self.assertIn("cannot start", r.stderr)

    def test_check_reads_the_named_connector_and_changes_nothing(self):
        for name, spec, expected in (("HDMI-A-2", "11=0,12=0:0:0", 0), ("HDMI-A-1", "11=0,12=0:0:0", 69),
                                     ("HDMI-A-3", "11=0,12=0:0:0", 69)):
            with self.subTest(name=name):
                r = self.run_tool("--check", name, "YCbCr422", "10", FAKE_DRM=spec)
                self.assertEqual(r.returncode, expected, r.stderr)
                self.assertNotIn("FAKE commit", r.stderr)

    def test_usage(self):
        for args in ((), ("3", "YCbCr422", "10"), ("x", "YCbCr422", "10", "true"), ("-1", "YCbCr422", "10", "true"),
                     ("--check", "HDMI-A-1", "YCbCr422")):
            self.assertEqual(self.run_tool(*args).returncode, 64, args)


if __name__ == "__main__":
    unittest.main()
