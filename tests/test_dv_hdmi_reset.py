"""dv-hdmi-reset (tools/dv_hdmi/dv_hdmi_reset.c) against a fake libdrm. Needs a C compiler."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools/dv_hdmi/dv_hdmi_reset.c"
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dv_hdmi_fake_drm import build  # noqa: E402


@unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
class ResetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="dvreset")
        cls.tool = build(SOURCE, cls.dir, "dv-hdmi-reset")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def run_tool(self, *args, **env):
        return subprocess.run([self.tool, *args], capture_output=True, text=True,
                              env=dict(os.environ, **env), timeout=10)

    def test_clears_only_connectors_that_carry_a_vendor_infoframe(self):
        r = self.run_tool("3", FAKE_DRM="10=0,11=42,12,13=7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("FAKE commit flags=1024 11.77=0 13.77=0\n", r.stderr)
        self.assertIn("cleared on 2 connector(s)", r.stdout)

    def test_returns_the_output_format_and_depth_to_the_driver(self):
        # 77 is the InfoFrame, 78 the colour format, 79 the depth.
        r = self.run_tool("3", FAKE_DRM="11=42:2:4,12=0:2:4,13=0:0:3,14=0:0:0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("FAKE commit flags=1024 11.77=0 11.78=0 11.79=0 12.78=0 12.79=0 13.79=0\n", r.stderr)
        self.assertIn("cleared on 3 connector(s)", r.stdout)

    def test_nothing_to_clear_commits_nothing(self):
        r = self.run_tool("3", FAKE_DRM="10=0,12,14=0:0:0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("FAKE commit", r.stderr)
        self.assertIn("cleared on 0 connector(s)", r.stdout)

    def test_a_failed_commit_is_reported(self):
        r = self.run_tool("3", FAKE_DRM="11=42", FAKE_COMMIT_FAIL="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("commit failed", r.stderr)

    def test_refuses_a_descriptor_that_is_not_kms(self):
        r = self.run_tool("3", FAKE_DRM="11=42", FAKE_NOT_KMS="1")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("FAKE commit", r.stderr)

    def test_usage(self):
        for args in ((), ("x",), ("-1",), ("3", "4")):
            self.assertEqual(self.run_tool(*args).returncode, 64, args)


if __name__ == "__main__":
    unittest.main()
