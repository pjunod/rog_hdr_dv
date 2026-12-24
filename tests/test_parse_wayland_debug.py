"""WAYLAND_DEBUG presentation-feedback parsing and surface selection."""

from fractions import Fraction
import importlib.util
from pathlib import Path
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "tools/cadence/parse_wayland_debug.py"
SPEC = importlib.util.spec_from_file_location("parse_wayland_debug", SCRIPT)
wl = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wl)


def log(times, surface=7, fb_base=40, refresh=0, flags=0x7, queue=True,
        discard_every=None):
    q = "{Default Queue} " if queue else ""
    lines = []
    for k, when in enumerate(times):
        fb = fb_base + k % 3        # ids are reused, as libwayland does
        lines.append(f"[1234567.{k:03d}] {q} -> wp_presentation#5.feedback("
                     f"wl_surface#{surface}, new id wp_presentation_feedback#{fb})")
        lines.append(f"[1234567.{k:03d}] {q} -> wl_surface#{surface}.attach(wl_buffer#{70 + k % 3}, 0, 0)")
        lines.append(f"[1234567.{k:03d}] {q} -> wl_surface#{surface}.commit()")
        # Mesa's empty FIFO-barrier commit, with feedback that repeats the picture
        lines.append(f"[1234567.{k:03d}] {q} -> wp_presentation#5.feedback("
                     f"wl_surface#{surface}, new id wp_presentation_feedback#{fb + 10})")
        lines.append(f"[1234567.{k:03d}] {q} -> wl_surface#{surface}.commit()")
        sec, nsec = int(when), round((when - int(when)) * 1e9)
        if discard_every and k % discard_every == 0:
            lines.append(f"[1234568.{k:03d}] {q}wp_presentation_feedback#{fb}.discarded()")
        else:
            lines.append(f"[1234568.{k:03d}] {q}wp_presentation_feedback#{fb}.sync_output(wl_output#12)")
            lines.append(f"[1234568.{k:03d}] {q}wp_presentation_feedback#{fb}.presented("
                         f"0, {sec}, {nsec}, {refresh}, 0, {1000 + k}, {flags})")
    return lines


class Parse(unittest.TestCase):
    def test_even_25_with_zero_refresh(self):
        times = [5000 + k / 25 for k in range(25 * 40)]
        result = wl.report(wl.parse(log(times)), Fraction(25), skip_s=1)
        self.assertEqual(result["verdict"], "even")
        self.assertEqual(result["surface"], 7)
        self.assertEqual(result["refresh_ns"], {"0": result["frames"] + 1})
        self.assertEqual(result["flags"]["vsync"], result["frames"] + 1)

    def test_video_surface_chosen_over_ui_surface(self):
        video = log([5000 + k / 24 for k in range(24 * 20)], surface=7)
        ui = log([5000.001 + k for k in range(20)], surface=3, fb_base=90, queue=False)
        result = wl.report(wl.parse(video + ui), Fraction(24), skip_s=1)
        self.assertEqual(result["surface"], 7)
        self.assertEqual(result["other_surfaces"], {"3": 20})

    def test_fixed_240_quantisation_is_uneven(self):
        tick = 1 / 240
        times = [5000 + round((k * 1 / 25) / tick + 0.5) * tick for k in range(25 * 20)]
        result = wl.report(wl.parse(log(times)), Fraction(25), skip_s=0)
        self.assertEqual(result["verdict"], "uneven")

    def test_discarded_counted(self):
        times = [5000 + k / 30 for k in range(300)]
        result = wl.report(wl.parse(log(times, discard_every=50)), Fraction(30), skip_s=0)
        self.assertEqual(result["discarded"], 6)

    def test_clock_time_prefix(self):
        lines = [l.replace("[1234567.", "[23:53:13.") for l in log([5000 + k / 24 for k in range(100)])]
        self.assertEqual(len(wl.parse(lines)[7]["presented"]), 100)

    def test_empty_barrier_commits_not_counted(self):
        times = [5000 + k / 24 for k in range(240)]
        data = wl.parse(log(times))[7]
        self.assertEqual(len(data["presented"]), 240)
        self.assertEqual(data["commits"], 480)
        self.assertEqual(len(data["buffer_commits"]), 240)

    def test_two_feedbacks_in_one_picture_commit_count_once(self):
        # mpv's frame-callback feedback lands in the same commit as Mesa's own
        lines = []
        for k in range(48):
            stamp = f"[1234567.{k:03d}]"
            ids = (40, 41) if k % 2 else (40,)
            for fb in ids:
                lines.append(f"{stamp}  -> wp_presentation#5.feedback(wl_surface#7, "
                             f"new id wp_presentation_feedback#{fb})")
            lines.append(f"{stamp}  -> wl_surface#7.attach(wl_buffer#70, 0, 0)")
            lines.append(f"{stamp}  -> wl_surface#7.commit()")
            for fb in ids:
                lines.append(f"{stamp} wp_presentation_feedback#{fb}.presented("
                             f"0, {5000 + k}, 0, 0, 0, {k}, 7)")
        data = wl.parse(lines)[7]
        self.assertEqual([row[0] for row in data["presented"]], [5000 + k for k in range(48)])

    @staticmethod
    def pictures(*pictures):
        """Each picture: a buffer commit, then a bufferless one, each with feedback and its outcome."""
        lines, fb = [], 40
        for number, outcomes in enumerate(pictures):
            for step, outcome in enumerate(outcomes):
                if not step:
                    lines.append(f"[1.{number}]  -> wl_surface#7.attach(wl_buffer#9, 0, 0)")
                lines.append(f"[1.{number}]  -> wp_presentation#5.feedback(wl_surface#7, new id wp_presentation_feedback#{fb + step})")
                lines.append(f"[1.{number}]  -> wl_surface#7.commit()")
            for step, outcome in enumerate(outcomes):
                lines.append(f"[1.{number}] wp_presentation_feedback#{fb + step}." + (
                    "discarded()" if outcome is None else f"presented(0, {outcome}, 0, 0, 0, 0, 7)"))
        return wl.parse(lines)[7]

    def test_picture_carried_by_a_bufferless_commit_is_presented(self):
        data = self.pictures((None, 10), (None, 11))
        self.assertEqual([row[0] for row in data["presented"]], [10, 11])
        self.assertEqual(data["discarded"], 0)

    def test_picture_discarded_only_when_every_commit_was(self):
        data = self.pictures((None, 10), (None, None), (None, 12))
        self.assertEqual([row[0] for row in data["presented"]], [10, 12])
        self.assertEqual((data["discarded"], data["discarded_after"]), (1, [10]))

    def test_later_feedback_of_a_shown_picture_is_ignored(self):
        data = self.pictures((10, 11), (12, None))
        self.assertEqual([row[0] for row in data["presented"]], [10, 12])
        self.assertEqual(data["discarded"], 0)

    def test_reused_surface_id_starts_afresh(self):
        lines = ["[1.0]  -> wl_surface#7.attach(wl_buffer#9, 0, 0)", "[1.0]  -> wl_surface#7.commit()",
                 "[1.1]  -> wl_surface#7.destroy()",
                 "[1.2]  -> wp_presentation#5.feedback(wl_surface#7, new id wp_presentation_feedback#40)",
                 "[1.2]  -> wl_surface#7.commit()",
                 "[1.3] wp_presentation_feedback#40.presented(0, 10, 0, 0, 0, 0, 7)"]
        found = wl.parse(lines)
        self.assertEqual((found[7]["presented"], found[7]["buffer_commits"]), ([], []))
        self.assertEqual(len(found["7~1"]["buffer_commits"]), 1)

    def test_no_feedback_is_incomplete(self):
        lines = ["[1.000] {Default Queue}  -> wl_surface#7.commit()"]
        result = wl.report(wl.parse(lines), Fraction(24))
        self.assertEqual(result["verdict"], "incomplete")


class Tail(unittest.TestCase):
    def test_tail_ends_the_window_before_the_last_presentation(self):
        times = [5000 + k / 25 for k in range(25 * 20)]
        times += [times[-1] + 0.5 + k / 25 for k in range(25 * 2)]
        whole = wl.report(wl.parse(log(times)), Fraction(25), skip_s=0)
        trimmed = wl.report(wl.parse(log(times)), Fraction(25), skip_s=0, tail_s=3)
        self.assertEqual(whole["long_holds"], 1)
        self.assertEqual(trimmed["long_holds"], 0)
        self.assertLess(trimmed["frames"], whole["frames"])

    def test_discards_counted_in_their_window(self):
        times = [5000 + k / 30 for k in range(30 * 20)]
        lines = log(times, discard_every=50)          # discards at k = 0, 50, ..., 550
        result = wl.report(wl.parse(lines), Fraction(30), skip_s=5, window_s=10)
        self.assertEqual(result["discarded"], 12)
        # windows [5 s, 15 s]: discards after the presentations at k = 150 .. 450
        self.assertEqual(result["discarded_in_window"], 6)


class FlipMatch(unittest.TestCase):
    def test_two_pictures_on_one_flip_count_once(self):
        result = wl.flip_match([1.0, 2.0, 2.0001, 9.0], [0.5, 1.0002, 2.0, 3.0])
        self.assertEqual((result["inside_trace"], result["matched"]), (3, 2))

    def test_far_flip_does_not_match(self):
        self.assertEqual(wl.flip_match([1.0], [0.9, 1.001])["matched"], 0)

    def test_empty_trace_matches_nothing(self):
        self.assertEqual(wl.flip_match([1.0], [])["fraction"], 0.0)


class ClockId(unittest.TestCase):
    def test_clock_id_event(self):
        lines = ["[1234567.000] {Default Queue} wp_presentation#5.clock_id(1)"] + log([1.0, 1.04])
        self.assertEqual(wl.clock_id(lines), 1)
        self.assertIsNone(wl.clock_id(log([1.0, 1.04])))


if __name__ == "__main__":
    unittest.main()
