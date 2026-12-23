"""The Firefox source monitor reports every pending release and never hides one."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "firefox_check_upstream", ROOT / "packaging/firefox-dolby-vision/check-upstream.py")
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)

PIN = json.loads((ROOT / "packaging/firefox-dolby-vision/source-pin.json").read_text())

# Reduced recordings of the two endpoints taken 2026-11-28; only the fields the
# monitor reads are kept.
DEBIAN_RECORDED = {
    "package": "firefox", "path": "firefox", "suite": "", "type": "package",
    "versions": [
        {"area": "main", "suites": ["sid"], "version": "161.0-1"},
        {"area": "main", "suites": ["sid"], "version": "157.0.1-1"},
        {"area": "main", "suites": ["sid"], "version": "153.0.3-1"},
    ],
}
MOZILLA_RECORDED = {
    "LATEST_FIREFOX_VERSION": "161.0",
    "LATEST_FIREFOX_DEVEL_VERSION": "162.0b3",
    "FIREFOX_ESR": "153.8.0esr",
    "LAST_RELEASE_DATE": "2026-11-24",
    "NEXT_RELEASE_DATE": "2026-12-04",
}


def debian(*versions, suite="sid"):
    return {"versions": [{"area": "main", "suites": [suite], "version": v} for v in versions]}


def mozilla(version):
    return dict(MOZILLA_RECORDED, LATEST_FIREFOX_VERSION=version)


class VersionOrderTests(unittest.TestCase):
    def test_debian_ordering_follows_dpkg(self):
        cases = [("161.0-1", "161.0-2", -1), ("161.0.1-1", "161.0-1", 1),
                 ("162.0~b3-1", "162.0-1", -1), ("1:161.0-1+rogdv1", "161.0-1", 1),
                 ("1:161.0-1+rogdv1", "1:1snap1-0ubuntu11", 1), ("161.0-1", "161.0-1", 0)]
        for left, right, expected in cases:
            with self.subTest(left=left, right=right):
                self.assertEqual(module.compare_debian(left, right), expected)

    def test_mozilla_minor_release_sorts_above_major(self):
        self.assertGreater(module.mozilla_key("161.0.1"), module.mozilla_key("161.0"))
        self.assertEqual(module.mozilla_key("161.0"), module.mozilla_key("161"))


class VerdictTests(unittest.TestCase):
    def test_recorded_responses_are_up_to_date(self):
        result = module.evaluate(PIN, DEBIAN_RECORDED, MOZILLA_RECORDED)
        self.assertEqual(result["verdict"], "up-to-date")
        self.assertEqual(result["pending"], [])
        self.assertEqual(result["mozilla_next_release_date"], "2026-12-04")

    def test_newer_debian_source_is_reported(self):
        result = module.evaluate(PIN, debian("161.0-1", "161.0.1-1"), mozilla("161.0.1"))
        self.assertEqual(result["verdict"], "new-debian-source")
        self.assertEqual(result["pending"], [{"kind": "new-debian-source", "version": "161.0.1-1"}])

    def test_mozilla_release_before_debian_is_reported_without_guessing_security(self):
        result = module.evaluate(PIN, DEBIAN_RECORDED, mozilla("162.0"))
        self.assertEqual(result["verdict"], "new-mozilla-release")
        self.assertEqual(result["pending"][0]["version"], "162.0")
        self.assertIsNone(result["pending"][0]["security_release"])

    def test_both_pending_releases_stay_visible(self):
        result = module.evaluate(PIN, debian("161.0.1-1"), mozilla("162.0"))
        self.assertEqual(result["verdict"], "new-debian-source")
        self.assertEqual([p["kind"] for p in result["pending"]],
                         ["new-debian-source", "new-mozilla-release"])

    def test_other_suites_are_ignored(self):
        mixed = {"versions": debian("162.0-1", suite="experimental")["versions"]
                 + debian("161.0-1")["versions"]}
        result = module.evaluate(PIN, mixed, MOZILLA_RECORDED)
        self.assertEqual(result["debian_unstable_source"], "161.0-1")

    def test_malformed_responses_are_errors_not_up_to_date(self):
        for bad_debian, bad_mozilla in [({"error": 404}, MOZILLA_RECORDED),
                                        (debian("161.0-1", suite="trixie"), MOZILLA_RECORDED),
                                        (DEBIAN_RECORDED, {"LATEST_FIREFOX_VERSION": ""}),
                                        (DEBIAN_RECORDED, [])]:
            with self.subTest(debian=bad_debian, mozilla=bad_mozilla):
                with self.assertRaises(ValueError):
                    module.evaluate(PIN, bad_debian, bad_mozilla)


class CommandTests(unittest.TestCase):
    def setUp(self):
        owned = ROOT / "work" / "test-firefox-upstream-monitor"
        owned.mkdir(parents=True, exist_ok=True)
        self.scratch = tempfile.TemporaryDirectory(dir=owned)
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)

    def run_command(self, debian_document, mozilla_document):
        (self.root / "debian.json").write_text(json.dumps(debian_document))
        (self.root / "mozilla.json").write_text(json.dumps(mozilla_document))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = module.main(["--debian-json", str(self.root / "debian.json"),
                                  "--mozilla-json", str(self.root / "mozilla.json")])
        return status, json.loads(output.getvalue())

    def test_exit_status_matches_verdict(self):
        self.assertEqual(self.run_command(DEBIAN_RECORDED, MOZILLA_RECORDED)[0], 0)
        self.assertEqual(self.run_command(DEBIAN_RECORDED, mozilla("162.0"))[0], 1)
        status, result = self.run_command({"error": 404}, MOZILLA_RECORDED)
        self.assertEqual((status, result["verdict"]), (2, "error"))


if __name__ == "__main__":
    unittest.main()
