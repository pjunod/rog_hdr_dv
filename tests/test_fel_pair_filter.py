"""mpv's Profile 7 FEL pairing filter, as the mpv-fel-system-dv series builds it.

Set MPV_ENHANCEMENT_PAIR_UPSTREAM to a directory holding upstream mpv's
filters/f_enhancement_pair.c and f_enhancement_pair.h at the series' base
commit (the fast lane fetches them). The test checks both against pinned
digests, applies the series' own hunk for the filter, requires the result to
equal the candidate tree's file, compiles it unmodified against the minimal
mpv declarations in tests/fel_pair_filter, and runs it over dual-layer frame
sequences whose picture identity is known. See docs/FEL_LAYER_PAIRING.md.

The expected table records what the filter does today, wrong pairs included
(effort E-9B11A1F45D). A fix that pairs by picture identity changes those rows
to zero wrong pairs; any other change to a row is a behaviour change to review.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tests/fel_pair_filter"
SERIES = ROOT / "patches/mpv-fel-system-dv"
FILTER = "filters/f_enhancement_pair.c"
HEADER = "filters/f_enhancement_pair.h"

BASE_COMMIT = "b0841e8c4d156b8403dc1876c4cbd9011eb583f3"
UPSTREAM_SHA256 = {
    "f_enhancement_pair.c": "57bad7aeb9805a386f1dca2bb050d965b279fbab7877a423c872af29d5061959",
    "f_enhancement_pair.h": "a8babd423c326498a6942347dd92897705f88928084cc9afd43ccd0a020e6447",
}
CANDIDATE_SHA256 = "1a6f2214132119d1c6f0a506588a5722ea556c7d327372c0b4acdf7e79cda780"
FILTER_PATCH = "0001-match-enhancement-pictures-and-validate-Wayland-signals.patch"

# exact, wrong, base-only, enhancement frames dropped as older than the base;
# then why each base picture went out alone: enhancement EOF, a newer
# enhancement picture, a full queue. The untimed rows depend on the frame rate
# mpv guesses timestamps from (25 fps fallback, or the stream's rate).
EXPECTED = {
    "aligned": (6, 0, 0, 0, (0, 0, 0)),
    "enhancement_late_within_queue": (8, 0, 0, 0, (0, 0, 0)),
    "enhancement_late_beyond_queue": (8, 0, 3, 3, (0, 0, 3)),
    "equal_timestamps_on_different_pictures": (3, 2, 0, 0, (0, 0, 0)),
    "enhancement_without_timestamps": (4, 0, 2, 1, (0, 2, 0)),
    "enhancement_without_timestamps_one_lost": (1, 3, 2, 1, (1, 1, 0)),
    "enhancement_without_timestamps_23976": (1, 0, 5, 4, (0, 5, 0)),
    "enhancement_without_timestamps_one_lost_23976": (1, 0, 5, 4, (1, 4, 0)),
    "enhancement_picture_lost": (4, 0, 1, 0, (0, 1, 0)),
    "enhancement_starts_later": (3, 0, 2, 0, (0, 2, 0)),
    "seek": (5, 0, 0, 0, (0, 0, 0)),
    "base_ends_first": (3, 0, 1, 0, (1, 0, 0)),
    "base_and_enhancement_interleave_in_bursts": (8, 0, 0, 0, (0, 0, 0)),
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_hunks(patch_text, path):
    """The part of a git patch that changes `path`, or None."""
    parts = re.split(r"(?m)^(?=diff --git )", patch_text)
    found = [p for p in parts if p.startswith(f"diff --git a/{path} b/{path}\n")]
    return found[0] if found else None


def series_names():
    return (SERIES / "series").read_text().split()


class SeriesSourceTests(unittest.TestCase):
    def test_only_the_pinned_patch_changes_the_filter(self):
        sources = json.loads((ROOT / "sources.json").read_text())
        entry = next(i for i in sources["series"] if i["component"] == "mpv-fel-system-dv")
        self.assertEqual(entry["base_commit"], BASE_COMMIT,
                         "the series moved base: refetch upstream and update the digests")
        touching = [n for n in series_names() if file_hunks((SERIES / n).read_text(), FILTER)]
        self.assertEqual(touching, [FILTER_PATCH])
        for name in series_names():
            self.assertIsNone(file_hunks((SERIES / name).read_text(), HEADER), name)


class PairFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        upstream = os.environ.get("MPV_ENHANCEMENT_PAIR_UPSTREAM")
        if not upstream:
            raise AssertionError("MPV_ENHANCEMENT_PAIR_UPSTREAM must name a directory with "
                                 f"upstream mpv {BASE_COMMIT[:12]} f_enhancement_pair.c and .h")
        compiler = shutil.which("cc") or shutil.which("gcc")
        if not compiler:
            raise AssertionError("a C11 compiler (cc or gcc) is required")
        cls.work = Path(tempfile.mkdtemp(prefix="fel-pair-filter."))
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        tree = cls.work / "tree"
        (tree / "filters").mkdir(parents=True)
        for name, digest in UPSTREAM_SHA256.items():
            data = (Path(upstream) / name).read_bytes()
            if sha256(data) != digest:
                raise AssertionError(f"{name} in MPV_ENHANCEMENT_PAIR_UPSTREAM is not upstream "
                                     f"mpv {BASE_COMMIT[:12]}")
            (tree / "filters" / name).write_bytes(data)
        diff = cls.work / "filter.diff"
        diff.write_text(file_hunks((SERIES / FILTER_PATCH).read_text(), FILTER))
        subprocess.run(["git", "apply", "-p1", str(diff)], cwd=tree, check=True)
        cls.source = (tree / FILTER).read_bytes()
        build = cls.work / "build"
        build.mkdir()
        shutil.copy(tree / FILTER, build)
        shutil.copy(tree / HEADER, build)
        for stub in (HERE / "filters").glob("*.h"):
            shutil.copy(stub, build)
        runner = cls.work / "run_pair_filter"
        built = subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                                "-Wno-unused-function", "-g", "-fsanitize=address,undefined",
                                "-fno-sanitize-recover=all", f"-I{build}",
                                f"-I{HERE / 'include'}", str(HERE / "run_pair_filter.c"),
                                "-o", str(runner)], text=True, capture_output=True)
        if built.returncode:
            raise AssertionError(f"{compiler} could not build the filter runner with "
                                 f"AddressSanitizer and UBSan:\n{built.stderr}")
        # The runner counts its own images; LeakSanitizer needs ptrace, which
        # some runners deny.
        env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0")
        out = subprocess.run([str(runner)], check=True, text=True, env=env,
                             stdout=subprocess.PIPE).stdout
        lines = [json.loads(line) for line in out.splitlines()]
        cls.leaked = lines.pop()["leaked_images"]
        cls.results = {r["scenario"]: r for r in lines}

    def test_source_is_the_series_candidate(self):
        self.assertEqual(sha256(self.source), CANDIDATE_SHA256)

    def test_every_scenario_ends_cleanly(self):
        self.assertEqual(sorted(self.results), sorted(EXPECTED))
        self.assertEqual(self.leaked, 0)
        for name, r in self.results.items():
            with self.subTest(name):
                self.assertTrue(r["eof"])
                self.assertFalse(r["failed"])
                # Paired metadata always comes from the enhancement picture used.
                self.assertEqual(r["rpu_errors"], 0)
                # Each base picture leaves once, in order, unless a seek drops it.
                self.assertEqual(r["out_of_order"], 0)
                self.assertEqual(r["exact_pairs"] + r["wrong_pairs"] + r["base_only"],
                                 r["base_in"] - r["base_reset"])
                self.assertLessEqual(r["peak_base_queue"], 8)
                self.assertLessEqual(r["peak_enhancement_queue"], 8)

    def test_pairing_outcomes_match_the_record(self):
        for name, (exact, wrong, base_only, dropped, alone) in EXPECTED.items():
            r = self.results[name]
            with self.subTest(name):
                self.assertEqual((r["exact_pairs"], r["wrong_pairs"], r["base_only"],
                                  r["dropped_enhancement"]), (exact, wrong, base_only, dropped))
                self.assertEqual((r["alone_after_enhancement_eof"],
                                  r["alone_before_newer_enhancement"],
                                  r["alone_on_full_queue"]), alone)


if __name__ == "__main__":
    unittest.main()
