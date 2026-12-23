"""mpv's Profile 7 FEL pairing filter, as the mpv-fel-system-dv series builds it.

Set MPV_ENHANCEMENT_PAIR_UPSTREAM to a directory holding upstream mpv's
filters/f_enhancement_pair.c and f_enhancement_pair.h at the series' base
commit (the fast lane fetches them). The test checks both against pinned
digests, applies the series' own hunk for the filter, requires the result to
equal the candidate tree's file, compiles them unmodified against the minimal
mpv declarations in tests/fel_pair_filter, and runs it over dual-layer frame
sequences whose picture identity is known. See docs/FEL_LAYER_PAIRING.md.

The filter must never compose two different pictures (effort E-9B11A1F45D). The
expected table records what else it does; a change to a row is a behaviour
change to review.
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
AU_ID = "demux/au_id.h"  # New in the series: how mpv builds picture identities.

BASE_COMMIT = "b0841e8c4d156b8403dc1876c4cbd9011eb583f3"
UPSTREAM_SHA256 = {
    "f_enhancement_pair.c": "57bad7aeb9805a386f1dca2bb050d965b279fbab7877a423c872af29d5061959",
    "f_enhancement_pair.h": "a8babd423c326498a6942347dd92897705f88928084cc9afd43ccd0a020e6447",
}
CANDIDATE_SHA256 = {
    "f_enhancement_pair.c": "f7515eb3d7309bd835131f6a9467484663973191fe6c75924ac733a5d9a2ee82",
    "f_enhancement_pair.h": "4b3f33bd7b5c3a469a069c8aeddfa2d86392094a1748b4c12221c2b9ee2097aa",
    "au_id.h": "45eb843cf4e39e5ddf6313fdb90dccfcd157ea30575a5882dc967cbb397c9751",
}
FILTER_PATCHES = ["0001-match-enhancement-pictures-and-validate-Wayland-signals.patch",
                  "0027-wait-for-a-late-enhancement-frame.patch",
                  "0028-pair-enhancement-layers-by-picture.patch"]

# exact, wrong, base-only, enhancement frames dropped as older than the base;
# then why each base picture went out alone: enhancement EOF, an enhancement
# decoder that went past it, a picture that cannot be identified.
EXPECTED = {
    "aligned": (6, 0, 0, 0, (0, 0, 0)),
    "enhancement_late_within_queue": (8, 0, 0, 0, (0, 0, 0)),
    "enhancement_late_beyond_queue": (11, 0, 0, 0, (0, 0, 0)),
    "enhancement_restarts_far_behind_base": (8, 0, 0, 9, (0, 0, 0)),
    "base_skips_to_seek_target": (10, 0, 0, 4, (0, 0, 0)),
    "equal_timestamps_on_different_pictures": (4, 0, 1, 1, (0, 1, 0)),
    "enhancement_without_timestamps": (6, 0, 0, 0, (0, 0, 0)),
    "enhancement_without_timestamps_one_lost": (5, 0, 1, 0, (0, 1, 0)),
    "enhancement_without_timestamps_23976": (6, 0, 0, 0, (0, 0, 0)),
    "enhancement_without_timestamps_one_lost_23976": (5, 0, 1, 0, (0, 1, 0)),
    "enhancement_picture_lost": (4, 0, 1, 0, (0, 1, 0)),
    "enhancement_starts_later": (3, 0, 2, 0, (0, 2, 0)),
    "seek": (5, 0, 0, 0, (0, 0, 0)),
    "base_ends_first": (3, 0, 1, 0, (1, 0, 0)),
    "base_and_enhancement_interleave_in_bursts": (8, 0, 0, 0, (0, 0, 0)),
    "repeated_timestamp_and_enhancement_lost": (4, 0, 1, 0, (0, 1, 0)),
    "base_picture_lost": (4, 0, 0, 1, (0, 0, 0)),
    "enhancement_disjoint_from_base": (2, 0, 8, 0, (0, 8, 0)),
    "two_tracks": (4, 0, 1, 0, (0, 1, 0)),
    "two_tracks_enhancement_without_timestamps": (0, 0, 3, 3, (0, 0, 3)),
    "two_tracks_base_without_timestamps": (0, 0, 3, 0, (0, 0, 3)),
    "two_tracks_one_enhancement_timestamp_missing": (3, 0, 1, 1, (0, 1, 0)),
    "disc_clip_reuses_timestamps": (6, 0, 6, 0, (0, 6, 0)),
    "decoders_return_no_identity": (0, 0, 4, 0, (0, 0, 4)),
    "two_tracks_long_enhancement_without_timestamps": (0, 0, 11, 11, (0, 0, 11)),
    "two_tracks_unidentified_pictures_in_both_layers": (2, 0, 1, 2, (0, 0, 1)),
    "two_tracks_queue_full_behind_unidentified_enhancement": (2, 0, 0, 8, (0, 0, 0)),
    "enhancement_ends_on_orphan": (1, 0, 2, 0, (2, 0, 0)),
    "orphan_enhancement_with_late_timestamp": (8, 0, 0, 1, (0, 0, 0)),
    "both_heads_without_partner": (4, 0, 1, 1, (0, 1, 0)),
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
    def test_only_the_pinned_patches_change_the_filter(self):
        sources = json.loads((ROOT / "sources.json").read_text())
        entry = next(i for i in sources["series"] if i["component"] == "mpv-fel-system-dv")
        self.assertEqual(entry["base_commit"], BASE_COMMIT,
                         "the series moved base: refetch upstream and update the digests")
        for path, expected in ((FILTER, FILTER_PATCHES), (HEADER, FILTER_PATCHES[1:]),
                               (AU_ID, FILTER_PATCHES[2:])):
            touching = [n for n in series_names() if file_hunks((SERIES / n).read_text(), path)]
            self.assertEqual(touching, expected)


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
        for name in FILTER_PATCHES:
            text = (SERIES / name).read_text()
            diff = cls.work / "filter.diff"
            diff.write_text("".join(file_hunks(text, p) or "" for p in (FILTER, HEADER, AU_ID)))
            subprocess.run(["git", "apply", "-p1", str(diff)], cwd=tree, check=True)
        cls.source = {Path(p).name: sha256((tree / p).read_bytes()) for p in (FILTER, HEADER, AU_ID)}
        build = cls.work / "build"
        build.mkdir()
        shutil.copy(tree / FILTER, build)
        shutil.copy(tree / HEADER, build)
        (build / "demux").mkdir()
        shutil.copy(tree / AU_ID, build / "demux")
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
        self.assertEqual(self.source, CANDIDATE_SHA256)

    def test_every_scenario_ends_cleanly(self):
        self.assertEqual(sorted(self.results), sorted(EXPECTED))
        self.assertEqual(self.leaked, 0)
        for name, r in self.results.items():
            with self.subTest(name):
                self.assertEqual(r["wrong_pairs"], 0)
                self.assertTrue(r["eof"])
                self.assertFalse(r["failed"])
                self.assertEqual(r["unreported"], 0)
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
                                  r["alone_without_identity"]), alone)

    def test_a_later_pair_settles_the_pictures_before_it(self):
        # Without waiting for the queues to fill.
        self.assertLessEqual(self.results["both_heads_without_partner"]["peak_base_queue"], 2)


if __name__ == "__main__":
    unittest.main()
