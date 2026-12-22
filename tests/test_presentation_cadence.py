"""Presentation-cadence trace parsing, verdicts and timing models."""

import argparse
import json
from fractions import Fraction
import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "tools/cadence/presentation_cadence.py"
SPEC = importlib.util.spec_from_file_location("presentation_cadence", SCRIPT)
cadence = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cadence)

FLIP = ("  gnome-shell-2011    [003] d.h1. {t:.6f}: intel_crtc_flip_done: "
        "dev 0000:00:02.0, pipe {p}, frame={f}, scanline=1601")
ARM = ("  gnome-shell-2011    [003] ..... {t:.6f}: intel_plane_update_arm: "
       "dev 0000:00:02.0, pipe {p}, {plane}, frame={f}, scanline=1500, "
       "format=XR30 little-endian (0x30335258), 2560.000000x1600.000000+0.000000+0.000000 -> 2560x1600+0+0")
ZEROS = " 00000000" * 4
CRC = ("  <idle>-0    [000] d.h1. {t:.6f}: intel_pipe_crc: dev 0000:00:02.0, "
       "pipe A, frame={f}, scanline=1601 crc={c:08x} 00000000 00000000 00000000 00000000")


def flips(times, pipe="A", plane="plane 1A", start_frame=100, refresh=1 / 240):
    lines = []
    for t in times:
        frame = start_frame + round(t / refresh)
        lines.append(ARM.format(t=t - 0.001, p=pipe, plane=plane, f=frame))
        lines.append(FLIP.format(t=t, p=pipe, f=frame))
    return lines


VBL = ("  <idle>-0       [019] d.h2. {t:.6f}: drm_vblank_event: crtc={c}, seq={s}, "
       "time={ns}, high-prec=true")


class VblankFlips(unittest.TestCase):
    """Display version 14: flips are vblank events that follow a plane arm."""

    def lines(self, arms, vblank_times, plane="plane 1A"):
        out = [ARM.format(t=a, p="A", plane=plane, f=0) for a in arms]
        out += [VBL.format(t=v + 0.0001, c=0, s=1000 + k, ns=round(v * 1e9))
                for k, v in enumerate(vblank_times)]
        out += [VBL.format(t=v, c=1, s=5, ns=round(v * 1e9)) for v in vblank_times]
        return sorted(out, key=lambda line: float(line.split(": ")[0].split()[-1]))

    def test_vblank_without_arm_is_not_a_flip(self):
        frames = [1000 + k / 24 for k in range(24 * 10)]
        repeats = [t + 0.0208 for t in frames]          # panel repeats, no commit
        arms = [t - 0.002 for t in frames]
        flips, _, _ = cadence.parse_trace(self.lines(arms, frames + repeats))
        self.assertEqual(len(flips), len(frames))
        report = cadence.analyze(self.lines(arms, frames + repeats), Fraction(24), skip_s=0)
        self.assertEqual(report["verdict"], "even")

    def test_cursor_arm_does_not_make_a_flip(self):
        frames = [1000 + k / 24 for k in range(48)]
        cursor = self.lines([1000.03], [1000.031], plane="cursor A")
        lines = self.lines([t - 0.002 for t in frames], frames) + cursor
        lines.sort(key=lambda line: float(line.split(": ")[0].split()[-1]))
        flips, _, _ = cadence.parse_trace(lines)
        self.assertEqual(len(flips), len(frames))


class ParseRate(unittest.TestCase):
    def test_exact_fraction(self):
        self.assertEqual(cadence.parse_rate("24000/1001"), Fraction(24000, 1001))

    def test_decimal_refused(self):
        with self.assertRaises(argparse.ArgumentTypeError) as caught:
            cadence.parse_rate("23.976")
        self.assertIn("24000/1001", str(caught.exception))


class AnalyzeFlips(unittest.TestCase):
    def test_even_24(self):
        times = [1000 + k / 24 for k in range(24 * 30)]
        report = cadence.analyze(flips(times), Fraction(24), skip_s=1)
        self.assertEqual(report["verdict"], "even")
        self.assertEqual(report["refresh_histogram"], {"10": report["frames"]})

    def test_periodic_long_hold_found(self):
        tick = 1 / 240
        times = cadence.model(Fraction(24000, 1001), 30, refresh_hz=240)
        report = cadence.analyze(flips([1000 + t for t in times]),
                                 Fraction(24000, 1001), skip_s=0)
        self.assertEqual(report["verdict"], "uneven")
        self.assertAlmostEqual(report["irregular_every_s"], 4.171, places=2)
        self.assertEqual(set(report["refresh_histogram"]), {"10", "11"})
        self.assertAlmostEqual(report["max_ms"], 11 * tick * 1000, places=2)

    def test_other_pipe_and_cursor_flips_ignored(self):
        times = [1000 + k / 60 for k in range(600)]
        lines = flips(times)
        lines += flips([1000.004 + k / 60 for k in range(600)], pipe="B")
        lines += flips([1000.009 + k / 60 for k in range(0, 600, 7)], plane="cursor A")
        lines.sort(key=lambda line: float(line.split(": ")[0].split()[-1]))
        report = cadence.analyze(lines, Fraction(60), skip_s=0.5)
        self.assertEqual(report["verdict"], "even")
        self.assertGreater(report["cursor_only_flips"], 0)

    def test_dropped_frame_is_a_long_hold(self):
        times = [1000 + k / 50 for k in range(500) if k != 250]
        report = cadence.analyze(flips(times), Fraction(50), skip_s=0)
        self.assertEqual(report["verdict"], "uneven")
        self.assertEqual(report["long_holds"], 1)

    def test_too_short_is_incomplete(self):
        report = cadence.analyze(flips([1000, 1000.04]), Fraction(25), skip_s=0)
        self.assertEqual(report["verdict"], "incomplete")


class AnalyzeCrc(unittest.TestCase):
    """Pipe CRC per refresh at 240 Hz of a 24 fps, 16-pattern fixture."""

    CAL = {"patterns": [f"{0x1000 + p:08x}" + ZEROS for p in range(16)],
           "flash": f"{0xF1A5:08x}" + ZEROS}

    def crc_lines(self, pictures, start=500):
        return [CRC.format(t=1000 + i / 240, f=start + i, c=pic)
                for i, pic in enumerate(pictures)]

    def frames(self, count=480):
        return [0x1000 + (n % 16) for n in range(count)]

    def refreshes(self, frames, hold=10):
        return [pic for pic in frames for _ in range(hold)]

    def analyze(self, pictures, **kwargs):
        return cadence.analyze(self.crc_lines(pictures), Fraction(24), skip_s=0,
                               calibration=self.CAL, **kwargs)

    def test_even_and_decoded(self):
        report = self.analyze(self.refreshes(self.frames()))
        self.assertEqual(report["verdict"], "even")
        self.assertEqual(report["content_identity"], "decoded")
        self.assertEqual((report["skipped_frames"], report["shown_again"]), (0, 0))

    def test_skipped_frame_found_even_when_timing_hides_it(self):
        frames = self.frames()
        del frames[200]          # one source frame never shown
        pictures = self.refreshes(frames)
        report = self.analyze(pictures)
        self.assertEqual(report["skipped_frames"], 1)
        self.assertEqual(report["verdict"], "uneven")

    def test_earlier_frame_shown_again(self):
        frames = self.frames()
        frames.insert(201, frames[199])
        report = self.analyze(self.refreshes(frames))
        self.assertEqual(report["shown_again"], 1)
        self.assertEqual(report["verdict"], "uneven")

    def test_sync_flash_consumes_one_frame(self):
        frames = self.frames()
        for n in range(0, len(frames), 24):
            frames[n] = 0xF1A5
        report = self.analyze(self.refreshes(frames))
        self.assertEqual(report["sync_flashes"], 20)
        self.assertEqual((report["skipped_frames"], report["shown_again"]), (0, 0))

    def test_foreign_picture_counted(self):
        pictures = self.refreshes(self.frames())
        pictures[1000:1010] = [0xBEEF] * 10   # e.g. an OSD over one frame
        report = self.analyze(pictures)
        self.assertEqual(report["foreign_pictures"], 1)

    def test_change_only_without_calibration(self):
        report = cadence.analyze(self.crc_lines(self.refreshes(self.frames())),
                                 Fraction(24), skip_s=0)
        self.assertEqual(report["content_identity"], "change-only")
        self.assertEqual(report["verdict"], "even")

    def test_lost_refreshes_are_incomplete(self):
        lines = self.crc_lines(self.refreshes(self.frames()))
        del lines[3000:3005]
        report = cadence.analyze(lines, Fraction(24), skip_s=0)
        self.assertEqual(report["verdict"], "incomplete")
        self.assertEqual(report["lost_refreshes"], 5)

    def test_paused_frame_is_one_picture(self):
        report = cadence.analyze(self.crc_lines([0x1003] * 2400), Fraction(24), skip_s=0)
        self.assertEqual(report["distinct_crcs"], 1)


class Calibrate(unittest.TestCase):
    def stepped(self, first, count, flash_at=None):
        pictures = []
        for k in range(count):
            pic = 0xF1A5 if k == flash_at else 0x2000 + (first + k) % 16
            pictures += [pic] * 60   # each step held a quarter second
        return [CRC.format(t=1000 + i / 240, f=i, c=p) for i, p in enumerate(pictures)]

    def test_patterns_in_cycle_order(self):
        result = cadence.calibrate(self.stepped(5, 18), first_pattern=5)
        self.assertEqual(result["patterns"][5], f"{0x2005:08x}" + ZEROS)
        self.assertEqual(result["patterns"][4], f"{0x2004:08x}" + ZEROS)

    def test_flash_position(self):
        result = cadence.calibrate(self.stepped(0, 20, flash_at=3), first_pattern=0,
                                   flash_position=3)
        self.assertEqual(result["flash"], f"{0xF1A5:08x}" + ZEROS)

    def test_too_few_steps_refused(self):
        with self.assertRaises(SystemExit):
            cadence.calibrate(self.stepped(0, 10))


class Models(unittest.TestCase):
    def verdict(self, rate, **kwargs):
        starts = cadence.model(rate, 60, **kwargs)
        return cadence.summarise(starts, [], rate, 0.75)["verdict"]

    def test_fixed_240(self):
        self.assertEqual(self.verdict(Fraction(24), refresh_hz=240), "even")
        self.assertEqual(self.verdict(Fraction(25), refresh_hz=240), "uneven")

    def test_vrr_floor_breaks_film_and_lfc_restores_it(self):
        film = Fraction(24000, 1001)
        self.assertEqual(self.verdict(film, vrr_min_hz=48, vrr_max_hz=240), "uneven")
        k = cadence.lfc_multiplier(film, 48, 240)
        self.assertEqual(k, 3)
        self.assertEqual(self.verdict(film, vrr_min_hz=48, vrr_max_hz=240,
                                      multiplier=k), "even")

    def test_in_range_rates_need_no_multiplier(self):
        self.assertEqual(cadence.lfc_multiplier(Fraction(60), 48, 240), 1)


class PeriodMetrics(unittest.TestCase):
    """Fields measured against the source period, not the run median."""

    def test_even_frames_all_within_period(self):
        starts = [k / 24 for k in range(241)]
        report = cadence.summarise(starts, [], Fraction(24), 0.75)
        self.assertEqual(report["within_1ms_of_period"], 1.0)
        self.assertEqual(report["held_over_period_12pct"], 0.0)
        self.assertEqual(report["collision_fraction"], 0.0)
        self.assertEqual(report["long_hold_times_s"], [])

    def test_collision_long_hold_and_short_frame(self):
        p = 1 / 24
        durations = [p] * 100
        durations[10] = p + 0.006       # 14% long: collision and held over 12%
        durations[20] = p + 0.0015      # collision, not held over 12%
        durations[30] = 2 * p           # long hold
        durations[31] = p - 0.0042
        starts = [0.0]
        for d in durations:
            starts.append(starts[-1] + d)
        report = cadence.summarise(starts, [], Fraction(24), 0.75)
        self.assertEqual(report["within_1ms_of_period"], 0.96)
        self.assertEqual(report["collision_fraction"], 0.02)
        self.assertEqual(report["held_over_period_12pct"], 0.02)
        self.assertEqual(report["long_hold_times_s"], [round(starts[30], 3)])
        self.assertEqual(report["long_holds"], 1)

    def test_long_hold_times_are_capped(self):
        starts = [0.0]
        for k in range(600):
            starts.append(starts[-1] + (0.1 if k % 2 else 1 / 24))
        report = cadence.summarise(starts, [], Fraction(24), 0.75)
        self.assertEqual(report["long_holds"], 300)
        self.assertEqual(len(report["long_hold_times_s"]), cadence.LONG_HOLD_TIMES_CAP)


class ModelDepartures(unittest.TestCase):
    def test_fixed_refresh_model_has_no_departures(self):
        for rate in (Fraction(24000, 1001), Fraction(25), Fraction(30), Fraction(50)):
            starts = cadence.model(rate, 30, refresh_hz=240, phase=0.6)
            found = cadence.model_departures([100 + t for t in starts], rate)
            self.assertEqual(found["departures"], 0, rate)
            self.assertEqual(found["fraction"], 0.0)

    def test_one_refresh_offset_is_not_a_departure(self):
        rate = Fraction(25)
        starts = cadence.model(rate, 20, refresh_hz=240)
        starts = starts[:100] + [t + 1 / 240 for t in starts[100:]]   # beat moved one refresh
        self.assertEqual(cadence.model_departures(starts, rate)["departures"], 0)

    def test_two_refresh_stall_and_dropped_frame_depart(self):
        rate = Fraction(25)
        starts = cadence.model(rate, 20, refresh_hz=240)
        stalled = starts[:200] + [t + 2 / 240 for t in starts[200:]]
        found = cadence.model_departures(stalled, rate)
        self.assertEqual(found["departures"], 1)
        self.assertAlmostEqual(found["fraction"], 1 / (len(starts) - 1), places=4)
        dropped = starts[:300] + starts[301:]
        self.assertEqual(cadence.model_departures(dropped, rate)["departures"], 1)

    def test_fitted_phase_recovers_model_phase(self):
        for phase in (0.05, 0.37, 0.81):
            rate = Fraction(24000, 1001)
            starts = cadence.model(rate, 40, refresh_hz=240, phase=phase)
            self.assertEqual(cadence.model_departures(starts, rate)["departures_ge1"], 0, phase)

    def test_one_refresh_departures_counted_separately(self):
        rate = Fraction(25)
        starts = cadence.model(rate, 20, refresh_hz=240)
        ideal = cadence.model_departures(starts, rate)
        self.assertEqual(ideal["departures_ge1"], 0)
        repeat = starts[:200] + [t + 1 / 240 for t in starts[200:]]   # one panel repeat
        found = cadence.model_departures(repeat, rate)
        self.assertEqual(found["departures"], 0)
        self.assertGreaterEqual(found["departures_ge1"], 1)
        self.assertAlmostEqual(found["fraction_ge1"], found["departures_ge1"] / (len(starts) - 1),
                               places=4)

    def test_summarise_exposes_fixed_refresh_fields(self):
        rate = Fraction(24000, 1001)
        starts = cadence.model(rate, 10, refresh_hz=240)       # default phase 0.37
        report = cadence.summarise(starts, [], rate, 0.75)
        self.assertEqual(report["fixed_refresh_hz"], 240)
        self.assertEqual(report["fixed_refresh_departures"], 0)
        self.assertEqual(report["fixed_refresh_departure_fraction"], 0.0)
        self.assertEqual(report["fixed_refresh_departures_ge1"], 0)
        self.assertEqual(report["window_first_s"], round(starts[0], 6))
        self.assertEqual(report["window_last_s"], round(starts[-1], 6))


class AnalyzeTail(unittest.TestCase):
    def test_tail_trims_the_end_of_the_window(self):
        times = [1000 + k / 24 for k in range(24 * 30)]
        times += [times[-1] + 0.2 + k / 24 for k in range(24 * 3)]   # stall near the end
        whole = cadence.analyze(flips(times), Fraction(24), skip_s=1)
        trimmed = cadence.analyze(flips(times), Fraction(24), skip_s=1, tail_s=4)
        self.assertEqual(whole["long_holds"], 1)
        self.assertEqual(trimmed["long_holds"], 0)
        self.assertEqual(trimmed["verdict"], "even")


class CaptureGuard(unittest.TestCase):
    def test_output_inside_repository_refused(self):
        with self.assertRaises(SystemExit):
            cadence.capture(cadence.PROJECT_ROOT / "capture-here", 1)


def _info(mode="2560x1600", enable="yes", active="yes", extra=""):
    return ("Connector info\n[CRTC:152:pipe A]:\n"
            f'\tuapi: enable={enable}, active={active}, mode="{mode}": 240 1125275 2560 2608 '
            "2640 2720 1600 1603 1609 1650 0x48 0x9\n"
            "\thw: active=yes, adjusted_mode=...\n" + extra +
            "[CRTC:160:pipe B]:\n\tuapi: enable=no, active=no, mode=\"\": 0 0 0 0 0 0 0 0 0 0 0x0 0x0\n")


def _snap(**over):
    base = {"time_mono": 1.0,
            "crtc_properties": {"80": {"VRR_ENABLED": 0, "ACTIVE": 1, "GAMMA_LUT": 3}},
            "i915_display_info": _info(), "i915_edp_psr_status": "psr",
            "eDP-1/vrr_range": "48-240",
            "monitors_xml": {"path": "m", "state": "present", "sha256": "ab", "size": 10}}
    base.update(over)
    return base


class VrrValidity(unittest.TestCase):
    def capture(self, info, samples):
        return {"before": {"i915_display_info": info}, "vrr_samples": samples}

    def test_uses_the_active_crtc_whatever_its_id(self):
        info = _info().replace("CRTC:152", "CRTC:201")
        on = cadence.vrr_validity(self.capture(info, [[1.0, [152, 0], [201, 1]]]))
        self.assertEqual((on["valid"], on["crtc"]), (True, 201))
        off = cadence.vrr_validity(self.capture(info, [[1.0, [152, 1], [201, 0]]]))
        self.assertFalse(off["valid"])
        self.assertIn("CRTC 201", off["reason"])

    def test_unknown_or_ambiguous_crtc_is_invalid(self):
        two = _info().replace("enable=no, active=no", "enable=yes, active=yes")
        for info in ("unreadable: denied", _info(active="no"), two):
            result = cadence.vrr_validity(self.capture(info, [[1.0, [152, 1], [160, 1]]]))
            self.assertFalse(result["valid"])
            self.assertIsNone(result["crtc"])
        self.assertFalse(cadence.vrr_validity({})["valid"])

    def test_sustained_engagement(self):
        def check(states):
            samples = [[i * 0.5, [152, state]] for i, state in enumerate(states)]
            return cadence.vrr_validity(self.capture(_info(), samples), 7)
        self.assertTrue(check([0] * 4 + [1] * 16 + [0] * 4)["valid"])
        self.assertIn("stayed on for 3.5 s", check([0] + [1] * 8 + [0] + [1] * 8)["reason"])
        self.assertIn("already on", check([1] * 20)["reason"])

    def test_after_snapshot_is_used_when_the_panel_was_asleep_before(self):
        capture = self.capture(_info(active="no"), [[1.0, [152, 1]]])
        capture["after"] = {"i915_display_info": _info()}
        self.assertTrue(cadence.vrr_validity(capture)["valid"])


class LifecycleTests(unittest.TestCase):
    def test_identical_passes_and_ignores_time_and_unlisted_props(self):
        after = _snap(time_mono=99.0)
        after["crtc_properties"]["80"]["GAMMA_LUT"] = 4
        result = cadence.lifecycle_compare(_snap(), after)
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["differences"], [])

    def test_vrr_enabled_difference_fails(self):
        after = _snap()
        after["crtc_properties"]["80"]["VRR_ENABLED"] = 1
        result = cadence.lifecycle_compare(_snap(), after)
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["differences"][0]["key"], "80/VRR_ENABLED")
        self.assertEqual(result["differences"][0]["before"], 0)
        self.assertEqual(result["differences"][0]["after"], 1)

    def test_mode_enable_active_changes_fail(self):
        for kw, field, old, new in (({"mode": "1920x1200"}, "mode", "2560x1600", "1920x1200"),
                                    ({"active": "no"}, "active", "yes", "no"),
                                    ({"enable": "no"}, "enable", "yes", "no")):
            result = cadence.lifecycle_compare(_snap(), _snap(i915_display_info=_info(**kw)))
            self.assertEqual(result["verdict"], "fail")
            d = result["differences"][0]
            self.assertEqual((d["kind"], d["key"], d["before"], d["after"]),
                             ("mode", f"crtc 152/{field}", old, new))

    def test_refresh_change_with_the_same_mode_name_fails(self):
        # The panel's 60 Hz timing has the same name and clock, vtotal 7104.
        sixty = _info().replace(": 240 1125275", ": 60 1125275").replace("1650 0x48", "7104 0x48")
        result = cadence.lifecycle_compare(_snap(), _snap(i915_display_info=sixty))
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["differences"][0]["key"], "crtc 152/timing")

    def test_hardware_line_changes_alone_do_not_fail(self):
        other = _info(extra="\tpipe__mode=changed\n")
        self.assertEqual(cadence.lifecycle_compare(_snap(), _snap(i915_display_info=other))["verdict"],
                         "pass")

    def test_unreadable_display_info_fails_with_reason(self):
        bad = _snap(i915_display_info="unreadable: denied")
        for pair in ((bad, _snap()), (_snap(), bad)):
            result = cadence.lifecycle_compare(*pair)
            self.assertEqual(result["verdict"], "fail")
            self.assertEqual(result["differences"][0]["key"], "i915_display_info")
            self.assertIn("unreadable", json.dumps(result["differences"][0]))

    def test_monitors_xml_hash_and_missing(self):
        changed = _snap(monitors_xml={"path": "m", "state": "present", "sha256": "cd", "size": 10})
        self.assertEqual(cadence.lifecycle_compare(_snap(), changed)["verdict"], "fail")
        gone = _snap(monitors_xml={"path": "m", "state": "missing"})
        self.assertEqual(cadence.lifecycle_compare(_snap(), gone)["differences"][0]["kind"],
                         "monitors_xml")
        self.assertEqual(cadence.lifecycle_compare(gone, gone)["verdict"], "pass")

    def test_vrr_range_difference_fails(self):
        result = cadence.lifecycle_compare(_snap(), _snap(**{"eDP-1/vrr_range": "60-120"}))
        self.assertEqual(result["differences"][0]["kind"], "vrr_range")

    def test_journal_lines_fail_blank_lines_do_not(self):
        self.assertEqual(cadence.lifecycle_compare(_snap(), _snap(), "\n  \n")["verdict"], "pass")
        result = cadence.lifecycle_compare(_snap(), _snap(), "[1.0] page flip failed\n")
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["differences"][0]["kind"], "journal")

    def test_blob_change_is_informational(self):
        result = cadence.lifecycle_compare(_snap(), _snap(i915_display_info=_info(extra="extra\n")))
        self.assertEqual(result["verdict"], "pass")
        self.assertTrue(result["informational"]["blobs_changed"]["i915_display_info"])
        self.assertFalse(result["informational"]["blobs_changed"]["i915_edp_psr_status"])

    def test_unreadable_crtc_properties_fail(self):
        bad = _snap(crtc_properties="unreadable: denied")
        self.assertEqual(cadence.lifecycle_compare(bad, bad)["verdict"], "fail")

    def test_file_identity(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.xml"
            self.assertEqual(cadence.file_identity(p)["state"], "missing")
            p.write_bytes(b"abc")
            ident = cadence.file_identity(p)
            self.assertEqual(ident["size"], 3)
            self.assertEqual(ident["sha256"][:6], "ba7816")


DELIV = ("  <idle>-0    [019] d.h2. {t:.6f}: drm_vblank_event_delivered: "
         "file={f}, crtc={c}, seq={s}")
QUEUED = ("  <idle>-0    [019] d.h2. {t:.6f}: drm_vblank_event_queued: "
          "file={f}, crtc={c}, seq={s}")


def _vbl(t, s, c=0, ns=None):
    return VBL.format(t=t, c=c, s=s, ns=round((t if ns is None else ns) * 1e9))


class DeliveredFlipTests(unittest.TestCase):
    def parse(self, lines):
        return cadence.parse_trace_source(lines, "A")

    def test_queued_wait_and_delivery_is_not_a_flip(self):
        lines = [QUEUED.format(t=1.0, f="0xa", c=0, s=10), _vbl(1.001, 10),
                 DELIV.format(t=1.001, f="0xa", c=0, s=10),
                 _vbl(1.010, 11), DELIV.format(t=1.0101, f="0xb", c=0, s=11)]
        flips, _, _, source = self.parse(lines)
        self.assertEqual(source, "delivered")
        self.assertEqual(flips, [(1.010, 11)])

    def test_delivery_without_same_seq_vblank_uses_trace_time(self):
        flips, _, _, source = self.parse([DELIV.format(t=2.5, f="0xb", c=0, s=7)])
        self.assertEqual((flips, source), ([(2.5, 7)], "delivered"))

    def test_other_crtc_ignored(self):
        flips, _, _, source = self.parse([DELIV.format(t=2.5, f="0xb", c=1, s=7)])
        self.assertEqual(flips, [])

    def test_vrr_vblank_before_arm_gives_one_flip_per_arm(self):
        lines = []
        for k in range(5):
            t = 1.0 + k * 0.0417
            lines += [_vbl(t - 0.00005, 100 + k, ns=(t - 0.00005)),
                      ARM.format(t=t, p="A", plane="plane 1A", f=100 + k),
                      DELIV.format(t=t + 0.0001, f="0xb", c=0, s=100 + k)]
        flips, planes, _, source = self.parse(lines)
        content, cursor_only = cadence.content_flips(flips, planes)
        self.assertEqual(source, "delivered")
        self.assertEqual(len(content), 5)
        self.assertEqual(cursor_only, 0)
        self.assertAlmostEqual(content[0][0], 1.0 - 0.00005, places=6)

    def test_cursor_only_flip_excluded(self):
        lines = [ARM.format(t=1.0, p="A", plane="plane 1A", f=1),
                 DELIV.format(t=1.001, f="0xb", c=0, s=1),
                 ARM.format(t=1.05, p="A", plane="cursor A", f=2),
                 DELIV.format(t=1.051, f="0xb", c=0, s=2)]
        flips, planes, _, _ = self.parse(lines)
        content, cursor_only = cadence.content_flips(flips, planes)
        self.assertEqual(len(content), 1)
        self.assertEqual(cursor_only, 1)

    def test_report_names_flip_source(self):
        lines = [DELIV.format(t=1.0 + k / 24, f="0xb", c=0, s=k) for k in range(60)]
        report = cadence.analyze(lines, Fraction(24), skip_s=0)
        self.assertEqual(report["flip_source"], "delivered")
        old = flips([1.0 + k / 24 for k in range(60)])
        report = cadence.analyze(old, Fraction(24), skip_s=0)
        self.assertEqual(report["flip_source"], "flip_done")
        vb = [VBL.format(t=1 + k / 24, c=0, s=k, ns=round((1 + k / 24) * 1e9)) for k in range(60)]
        arms = [ARM.format(t=1 + k / 24 - 0.001, p="A", plane="plane 1A", f=k) for k in range(60)]
        report = cadence.analyze(vb + arms, Fraction(24), skip_s=0)
        self.assertEqual(report["flip_source"], "vblank-latched")
        self.assertIn("VRR", report["flip_source_note"])


IOCTL = ("      {comm}-{pid}  [003] ..... {t:.6f}: sys_ioctl(fd: 0000000e, cmd: {cmd}, "
         "arg: 7ffd12345678)")
ENTER_IOCTL = ("      {comm}-{pid}  [003] ..... {t:.6f}: sys_enter_ioctl: fd: 0x0000000e, "
               "cmd: 0xc03864bc, arg: 0x7ffd12345678")
UPDATE = ("kworker/u94:1-881 [018] d.... {t:.6f}: {name}: dev 0000:00:02.0, pipe {p}, "
          "frame={f}, scanline=1700, min=1580, max=1600")


class KmsEvents(unittest.TestCase):
    """Atomic ioctls and pipe-update markers around the plane arms."""

    def trace(self, ioctl_gaps=None, with_updates=True, with_ioctls=True):
        out = []
        for k in range(60):
            t = 1000 + k * 0.02 + (ioctl_gaps[k % len(ioctl_gaps)] if ioctl_gaps else 0)
            if with_ioctls:
                out.append(IOCTL.format(comm="KMS thread", pid=1234, t=t, cmd="c03864bc"))
                out.append(IOCTL.format(comm="other", pid=77, t=t + 0.001, cmd="c03864bc"))
                out.append(IOCTL.format(comm="KMS thread", pid=1234, t=t + 0.002, cmd="c0286405"))
            if with_updates:
                out.append(UPDATE.format(t=t + 0.003, name="intel_pipe_update_start", p="A", f=k))
                out.append(UPDATE.format(t=t + 0.005, name="intel_pipe_update_vblank_evaded",
                                         p="A", f=k + 1))
                out.append(UPDATE.format(t=t + 0.003, name="intel_pipe_update_start", p="B", f=k))
            out.append(ARM.format(t=t + 0.006, p="A", plane="plane 1A", f=k))
        return sorted(out, key=lambda line: float(line.split(": ")[0].split()[-1]))

    def test_ioctl_lines_parse_in_both_forms(self):
        lines = [IOCTL.format(comm="KMS thread", pid=1234, t=33101.098, cmd="c03864bc"),
                 ENTER_IOCTL.format(comm="KMS thread", pid=1234, t=33101.118),
                 IOCTL.format(comm="KMS thread", pid=1234, t=33101.2, cmd="c0286405")]
        ioctls, _, _ = cadence.parse_trace_kms(lines)
        self.assertEqual(ioctls, [(33101.098, "KMS thread"), (33101.118, "KMS thread")])

    def test_update_markers_filtered_by_pipe(self):
        lines = [UPDATE.format(t=5.0, name="intel_pipe_update_start", p="A", f=1),
                 UPDATE.format(t=5.1, name="intel_pipe_update_start", p="B", f=1),
                 UPDATE.format(t=5.2, name="intel_pipe_update_vblank_evaded", p="A", f=2)]
        _, starts, evaded = cadence.parse_trace_kms(lines)
        self.assertEqual((starts, evaded), ([5.0], [5.2]))

    def test_ioctl_interval_stats_group_by_comm(self):
        report = cadence.analyze(self.trace(), Fraction(50), skip_s=0)
        ioctl = report["atomic_ioctl"]
        self.assertEqual(ioctl["calls"], {"KMS thread": 47, "other": 47})
        self.assertEqual(ioctl["main"], "KMS thread")   # ties break by name
        self.assertAlmostEqual(ioctl["interval_ms"]["mean"], 20.0, places=2)
        self.assertAlmostEqual(ioctl["interval_ms"]["stdev"], 0.0, places=2)
        self.assertGreater(ioctl["interval_ms"]["count"], 20)

    def test_main_comm_is_the_one_with_most_calls(self):
        lines = self.trace() + [IOCTL.format(comm="other", pid=77, t=1000.5 + k / 1000, cmd="c03864bc")
                                for k in range(5)]
        self.assertEqual(cadence.analyze(lines, Fraction(50), skip_s=0)["atomic_ioctl"]["main"], "other")

    def test_ioctl_to_arm_latency(self):
        report = cadence.analyze(self.trace(), Fraction(50), skip_s=0)
        latency = report["ioctl_to_arm_ms"]
        self.assertAlmostEqual(latency["mean"], 6.0, places=2)
        self.assertAlmostEqual(latency["p50"], 6.0, places=2)
        self.assertAlmostEqual(latency["p95"], 6.0, places=2)
        self.assertAlmostEqual(latency["max"], 6.0, places=2)

    def test_ioctl_older_than_fifty_ms_is_skipped(self):
        lines = [IOCTL.format(comm="KMS thread", pid=1, t=1000.0, cmd="c03864bc")]
        lines += [ARM.format(t=1000.0 + 0.1 + k * 0.02, p="A", plane="plane 1A", f=k) for k in range(30)]
        self.assertIsNone(cadence.analyze(lines, Fraction(50), skip_s=0)["ioctl_to_arm_ms"])

    def test_evasion_wait_and_ioctl_to_start(self):
        update = cadence.analyze(self.trace(), Fraction(50), skip_s=0)["pipe_update_ms"]
        self.assertEqual(update["evasion"]["count"], update["ioctl_to_start"]["count"])
        self.assertAlmostEqual(update["evasion"]["mean"], 2.0, places=2)
        self.assertAlmostEqual(update["evasion"]["max"], 2.0, places=2)
        self.assertAlmostEqual(update["ioctl_to_start"]["mean"], 3.0, places=2)

    def test_evasion_ignores_other_pipe_and_unmatched_start(self):
        lines = self.trace(with_ioctls=False)
        lines.append(UPDATE.format(t=1000.0, name="intel_pipe_update_vblank_evaded", p="B", f=0))
        update = cadence.analyze(lines, Fraction(50), skip_s=0)["pipe_update_ms"]
        self.assertAlmostEqual(update["evasion"]["max"], 2.0, places=2)
        self.assertIsNone(update["ioctl_to_start"])

    def test_stale_update_start_is_not_matched(self):
        lines = self.trace()[:12] + [
            ARM.format(t=1001.0 + k * 0.02, p="A", plane="plane 1A", f=100 + k) for k in range(30)]
        lines += [IOCTL.format(comm="KMS thread", pid=1234, t=1001.0 + k * 0.02 - 0.002,
                               cmd="c03864bc") for k in range(30)]
        lines.sort(key=lambda line: float(line.split(": ")[0].split()[-1]))
        update = cadence.analyze(lines, Fraction(50), skip_s=0)["pipe_update_ms"]
        evasion = update["evasion"]["count"] if update else 0
        self.assertLess(evasion, 5)
        if update:
            self.assertGreater(update["arms_without_update"], 20)

    def test_absent_events_give_null_fields(self):
        report = cadence.analyze(self.trace(with_updates=False, with_ioctls=False),
                                 Fraction(50), skip_s=0)
        for key in ("atomic_ioctl", "ioctl_to_arm_ms", "pipe_update_ms"):
            self.assertIn(key, report)
            self.assertIsNone(report[key])
        self.assertIn("arm_interval_ms", report)

    def test_arm_only_trace_keeps_its_fields(self):
        report = cadence.analyze(flips([1000 + k / 24 for k in range(48)]), Fraction(24), skip_s=0)
        self.assertEqual(report["verdict"], "even")
        self.assertIsNone(report["atomic_ioctl"])


FENCE_LINE = ("  vcs0-120  [002] d.h2. {t:.6f}: dma_fence_signaled: driver=i915 "
              "timeline={tl} context=91 seqno={n}")


class ArmGates(unittest.TestCase):
    """Which event released each arm after its ioctl."""

    def trace(self, gate):
        out = []
        for k in range(40):
            t = 1000 + k * 0.02
            out.append(IOCTL.format(comm="KMS thread", pid=1234, t=t, cmd="c03864bc"))
            arm = t + (0.003 if k % 2 else 0.0005)   # odd arms are late
            if gate == "fence":
                out.append(FENCE_LINE.format(t=arm - 0.0001, tl="vcs0", n=k))
            elif gate == "flip":
                out.append(DELIV.format(t=arm - 0.0001, f="0xb", c=0, s=k))
            out.append(FENCE_LINE.format(t=t - 0.004, tl="rcs0", n=k))   # before the ioctl
            out.append(ARM.format(t=arm, p="A", plane="plane 1A", f=k))
        return sorted(out, key=lambda line: float(line.split(": ")[0].split()[-1]))

    def test_fence_gate_and_timeline(self):
        gate = cadence.analyze(self.trace("fence"), Fraction(50), skip_s=0)["arm_gate"]
        self.assertEqual(gate["fence"]["count"], gate["arms"])
        self.assertIsNone(gate["none"])
        self.assertEqual(gate["fence_timelines"], {"vcs0": gate["arms"]})
        self.assertAlmostEqual(gate["arm_after_fence_ms"]["max"], 0.1, places=3)
        self.assertEqual(gate["late"]["fence"]["count"], gate["late"]["arms"])
        self.assertAlmostEqual(gate["late"]["fence"]["p50"], 3.0, places=3)

    def test_flip_gate(self):
        gate = cadence.analyze(self.trace("flip"), Fraction(50), skip_s=0)["arm_gate"]
        self.assertEqual(gate["flip"]["count"], gate["arms"])
        self.assertIsNone(gate["fence"])

    def test_events_before_the_ioctl_are_not_gates(self):
        gate = cadence.analyze(self.trace(None), Fraction(50), skip_s=0)["arm_gate"]
        self.assertEqual(gate["none"]["count"], gate["arms"])
        self.assertIsNone(gate["arm_after_fence_ms"])

    def test_no_fence_or_flip_events_give_null(self):
        report = cadence.analyze(KmsEvents().trace(), Fraction(50), skip_s=0)
        self.assertIsNone(report["arm_gate"])

    def test_fence_line_parses(self):
        line = FENCE_LINE.format(t=5.5, tl="0000:00:02.0", n=7)
        self.assertEqual(cadence.parse_trace_fences([line]), [(5.5, "i915", "0000:00:02.0")])


QUEUE_WORK = ("    KMS thread-1234  [003] d..1. {t:.6f}: workqueue_queue_work: work struct=000000004a2b "
              "function={fn} workqueue=i915_flip req_cpu=20 cpu=3")
EXEC_WORK = ("  kworker/u94:1-881 [018] ..... {t:.6f}: workqueue_execute_start: work struct "
             "000000004a2b: function {fn}")


class CommitWork(unittest.TestCase):
    """ioctl -> queued -> started -> pipe update for each arm."""

    def trace(self, fence=True, fn="intel_atomic_commit_work"):
        out = []
        for k in range(40):
            t = 1000 + k * 0.02
            out += [IOCTL.format(comm="KMS thread", pid=1234, t=t, cmd="c03864bc"),
                    QUEUE_WORK.format(t=t + 0.0002, fn=fn),
                    QUEUE_WORK.format(t=t + 0.0003, fn="vmstat_update"),
                    EXEC_WORK.format(t=t + 0.0012, fn=fn),
                    UPDATE.format(t=t + 0.0032, name="intel_pipe_update_start", p="A", f=k),
                    ARM.format(t=t + 0.0033, p="A", plane="plane 1A", f=k)]
            if fence:
                out.append(FENCE_LINE.format(t=t + 0.0030, tl="vcs0", n=k))
        return sorted(out, key=lambda line: float(line.split(": ")[0].split()[-1]))

    def test_split(self):
        work = cadence.analyze(self.trace(), Fraction(50), skip_s=0)["commit_work"]
        self.assertAlmostEqual(work["ioctl_to_queue_ms"]["p50"], 0.2, places=3)
        self.assertAlmostEqual(work["queue_to_start_ms"]["p50"], 1.0, places=3)
        self.assertAlmostEqual(work["start_to_pipe_update_ms"]["p50"], 2.0, places=3)
        self.assertEqual(work["fence_after_start"], work["arms"])
        self.assertAlmostEqual(work["pipe_update_after_fence_ms"]["max"], 0.2, places=3)

    def test_without_fences(self):
        work = cadence.analyze(self.trace(fence=False), Fraction(50), skip_s=0)["commit_work"]
        self.assertEqual(work["fence_after_start"], 0)
        self.assertIsNone(work["pipe_update_after_fence_ms"])

    def test_other_work_items_ignored(self):
        report = cadence.analyze(self.trace(fn="other_work"), Fraction(50), skip_s=0)
        self.assertIsNone(report["commit_work"])

    def test_workqueue_events_are_unfiltered(self):
        # A symbol filter is ambiguous when xe and i915 both export the function.
        for event in ("workqueue/workqueue_queue_work", "workqueue/workqueue_execute_start"):
            self.assertIn(event, cadence.OPTIONAL_EVENTS)
            self.assertNotIn(event, cadence.OPTIONAL_FILTERS)


SWITCH = ("    KMS thread-1234  [005] d..2. {t:.6f}: sched_switch: prev_comm=KMS thread "
          "prev_pid=1234 prev_prio=120 prev_state={state} ==> next_comm=swapper/5 "
          "next_pid=0 next_prio=120")
STACK = ["    KMS thread-1234  [005] d..2. {t:.6f}: <stack trace>"] + [
    f" => {name}" for name in ("__schedule+0x3a/0x80", "schedule+0x2c/0xa0",
                              "schedule_timeout+0x11/0x120", "wait_for_completion+0x8e/0x100",
                              "intel_atomic_commit+0x5f/0x300")]
WAKEUP = ("  kworker/u94:1-881 [018] d..3. {t:.6f}: sched_wakeup: comm=KMS thread "
          "pid=1234 prio=120 target_cpu=005")


class KmsSleeps(unittest.TestCase):
    """Sleeps of the KMS thread inside the ioctl-to-queue window."""

    def trace(self, outside=False):
        out = []
        for k in range(40):
            t = 1000 + k * 0.02
            out += [IOCTL.format(comm="KMS thread", pid=1234, t=t, cmd="c03864bc"),
                    SWITCH.format(t=t + (0.010 if outside else 0.0002), state="D")]
            out += [STACK[0].format(t=t + (0.010 if outside else 0.0002))] + STACK[1:]
            out += [WAKEUP.format(t=t + (0.0107 if outside else 0.0012)),
                    QUEUE_WORK.format(t=t + 0.0017, fn="intel_atomic_commit_work")]
        return out

    def test_parse_sleep(self):
        sleeps = cadence.parse_trace_kms_sleeps(self.trace())
        self.assertEqual(len(sleeps), 40)
        first = sleeps[0]
        self.assertEqual(first["state"], "D")
        self.assertEqual(first["waker"], "kworker/u94:1")
        self.assertAlmostEqual(first["end"] - first["start"], 0.001, places=6)
        self.assertEqual(first["stack"][:2], ["__schedule", "schedule"])
        self.assertNotIn("+", "".join(first["stack"]))

    def test_switch_in_ends_the_sleep(self):
        lines = [SWITCH.format(t=1.0, state="S"), WAKEUP.format(t=1.001),
                 "  <idle>-0 [005] d..2. 1.002000: sched_switch: prev_comm=swapper/5 "
                 "prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=KMS thread "
                 "next_pid=1234 next_prio=120"]
        sleep = cadence.parse_trace_kms_sleeps(lines)[0]
        self.assertAlmostEqual(sleep["woken"], 1.001)
        self.assertAlmostEqual(sleep["end"], 1.002)

    def test_sleep_in_ioctl_window(self):
        report = cadence.analyze(self.trace(), Fraction(50), skip_s=0)["kms_ioctl_sleeps"]
        self.assertEqual((report["ioctls"], report["with_sleep"]), (40, 40))
        self.assertAlmostEqual(report["sleep_ms"]["p50"], 1.0, places=3)
        self.assertAlmostEqual(report["queue_share_p50"], 1.0 / 1.7, places=3)
        top = report["top_stacks"][0]
        self.assertEqual(top["stack"], ["wait_for_completion", "intel_atomic_commit"])
        self.assertEqual((top["count"], top["waker"]), (40, "kworker/u94:1"))
        self.assertAlmostEqual(top["total_ms"], 40.0, places=2)

    def test_wake_to_run_and_preemption(self):
        lines = []
        for k in range(10):
            t = 1000 + k * 0.02
            lines += [IOCTL.format(comm="KMS thread", pid=1234, t=t, cmd="c03864bc"),
                      SWITCH.format(t=t + 0.0001, state="D"), WAKEUP.format(t=t + 0.0004),
                      "  <idle>-0 [005] d..2. %.6f: sched_switch: prev_comm=swapper/5 "
                      "prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=KMS thread "
                      "next_pid=1234 next_prio=120" % (t + 0.0009),
                      SWITCH.format(t=t + 0.0010, state="R+"),
                      "  ffmpeg-77 [005] d..2. %.6f: sched_switch: prev_comm=ffmpeg "
                      "prev_pid=77 prev_prio=120 prev_state=R ==> next_comm=KMS thread "
                      "next_pid=1234 next_prio=120" % (t + 0.0013),
                      QUEUE_WORK.format(t=t + 0.0017, fn="intel_atomic_commit_work")]
        report = cadence.analyze(lines, Fraction(50), skip_s=0)["kms_ioctl_sleeps"]
        self.assertEqual(report["preempted"], 10)
        self.assertAlmostEqual(report["wake_to_run_ms"]["p50"], 0.5, places=3)
        self.assertAlmostEqual(report["sleep_ms"]["p50"], 1.1, places=3)

    def test_fb_ioctls_counted(self):
        lines = self.trace()[:8] + [
            IOCTL.format(comm="KMS thread", pid=1234, t=1000.5, cmd="c06864b8"),
            IOCTL.format(comm="KMS thread", pid=1234, t=1000.6, cmd="c06864b8"),
            IOCTL.format(comm="gnome-shell", pid=99, t=1000.7, cmd="c00464af")]
        self.assertEqual(cadence.parse_trace_fb_ioctls(lines),
                         {"KMS thread": {"addfb2": 2}, "gnome-shell": {"rmfb": 1}})
        atomic = cadence.parse_trace_kms(lines)[0]
        self.assertTrue(all(when < 1000.5 for when, _ in atomic))

    def test_ioctl_filter_covers_fb_calls(self):
        text = cadence.OPTIONAL_FILTERS["syscalls/sys_enter_ioctl"]
        for cmd in ("0xc03864bc", "0xc06864b8", "0xc00464af", "0xc00864d0",
                    "0x40406469", "0xc0406469"):
            self.assertIn(f"cmd == {cmd}", text)

    def test_sleep_outside_window_ignored(self):
        report = cadence.analyze(self.trace(outside=True), Fraction(50), skip_s=0)
        self.assertEqual(report["kms_ioctl_sleeps"]["with_sleep"], 0)
        self.assertEqual(report["kms_ioctl_sleeps"]["top_stacks"], [])

    def test_absent_without_sleep_events(self):
        lines = [line for line in self.trace() if "sched_" not in line
                 and "stack trace" not in line and not line.startswith(" =>")]
        self.assertNotIn("kms_ioctl_sleeps", cadence.analyze(lines, Fraction(50), skip_s=0))

    def test_signature_drops_scheduler_frames(self):
        stack = ["__schedule", "preempt_schedule_common", "schedule", "a", "b", "c", "d", "e", "f", "g"]
        self.assertEqual(cadence.kms_stack_signature(stack), ("a", "b", "c", "d", "e", "f"))

    def test_events_filters_and_trigger_configured(self):
        self.assertIn("sched/sched_switch", cadence.OPTIONAL_EVENTS)
        self.assertIn("sched/sched_wakeup", cadence.OPTIONAL_EVENTS)
        self.assertEqual(cadence.OPTIONAL_FILTERS["sched/sched_switch"],
                         'prev_comm == "KMS thread" || next_comm == "KMS thread"'
                         ' || prev_comm == "gnome-shell" || next_comm == "gnome-shell"')
        self.assertEqual(cadence.OPTIONAL_FILTERS["sched/sched_wakeup"],
                         'comm == "KMS thread" || comm == "gnome-shell"')
        self.assertEqual(cadence.OPTIONAL_TRIGGERS["sched/sched_switch"],
                         'stacktrace if prev_comm == "KMS thread"')

    def test_trigger_written_and_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = OptionalEvents().instance(tmp, cadence.OPTIONAL_EVENTS)
            cadence.enable_optional_events(root)
            trigger = root / "events/sched/sched_switch/trigger"
            self.assertEqual(trigger.read_text(), cadence.OPTIONAL_TRIGGERS["sched/sched_switch"])
            cadence.remove_event_triggers(root, ["sched/sched_switch"])
            self.assertEqual(trigger.read_text(),
                             "!" + cadence.OPTIONAL_TRIGGERS["sched/sched_switch"])

    def test_failed_trigger_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = OptionalEvents().instance(tmp, cadence.OPTIONAL_EVENTS)
            real = cadence.tracefs_write

            def flaky(path, value):
                if Path(path).name == "trigger":
                    raise OSError("no stacktrace trigger")
                real(path, value)
            cadence.tracefs_write = flaky
            try:
                enabled, unavailable = cadence.enable_optional_events(root)
            finally:
                cadence.tracefs_write = real
            self.assertEqual(unavailable, ["sched/sched_switch"])
            self.assertEqual((root / "events/sched/sched_switch/filter").read_text(), "0")
            self.assertEqual((root / "events/sched/sched_switch/enable").read_text(), "0")


class OptionalEvents(unittest.TestCase):
    """capture enables optional events only where the kernel has them."""

    def instance(self, root, present):
        for event in present:
            directory = Path(root) / "events" / event
            directory.mkdir(parents=True)
            (directory / "enable").write_text("")
            (directory / "filter").write_text("")
            (directory / "trigger").write_text("")
        return Path(root)

    def test_all_present_enables_and_filters_the_ioctl(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.instance(tmp, cadence.OPTIONAL_EVENTS)
            enabled, unavailable = cadence.enable_optional_events(root)
            self.assertEqual((enabled, unavailable), (list(cadence.OPTIONAL_EVENTS), []))
            ioctl = root / "events/syscalls/sys_enter_ioctl"
            self.assertEqual((ioctl / "filter").read_text(),
                             cadence.OPTIONAL_FILTERS["syscalls/sys_enter_ioctl"])
            self.assertTrue((ioctl / "filter").read_text().startswith("cmd == 0xc03864bc"))
            self.assertEqual((ioctl / "enable").read_text(), "1")

    def test_missing_directory_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            present = [e for e in cadence.OPTIONAL_EVENTS if e != "syscalls/sys_enter_ioctl"]
            enabled, unavailable = cadence.enable_optional_events(self.instance(tmp, present))
            self.assertEqual(enabled, present)
            self.assertEqual(unavailable, ["syscalls/sys_enter_ioctl"])

    def test_failed_enable_write_is_unavailable_and_clears_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.instance(tmp, cadence.OPTIONAL_EVENTS)
            real = cadence.tracefs_write

            def flaky(path, value):
                if Path(path).name == "enable" and "sys_enter_ioctl" in str(path):
                    raise OSError("denied")
                real(path, value)
            cadence.tracefs_write = flaky
            try:
                enabled, unavailable = cadence.enable_optional_events(root)
            finally:
                cadence.tracefs_write = real
            self.assertEqual(unavailable, ["syscalls/sys_enter_ioctl"])
            self.assertEqual((root / "events/syscalls/sys_enter_ioctl/filter").read_text(), "0")
            self.assertNotIn("syscalls/sys_enter_ioctl", enabled)

    def test_clear_event_filter_writes_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.instance(tmp, cadence.OPTIONAL_EVENTS)
            cadence.enable_optional_events(root)
            cadence.clear_event_filter(root, "syscalls/sys_enter_ioctl")
            self.assertEqual((root / "events/syscalls/sys_enter_ioctl/filter").read_text(), "0")


SHELL_WAKE = ("  {task}-{pid} [002] d..3. {t:.6f}: sched_wakeup: comm={comm} "
              "pid=99 prio=120 target_cpu=002")
SHELL_SWITCH = ("  {prev}-{ppid} [002] d..2. {t:.6f}: sched_switch: prev_comm={prev} "
                "prev_pid={ppid} prev_prio=120 prev_state=S ==> next_comm={next} "
                "next_pid={npid} next_prio=120")
I915_FENCE = ("  <idle>-0  [002] d.h2. {t:.6f}: dma_fence_signaled: driver=i915 "
              "timeline=0000:00:02.0 context=7 seqno={n}")


class CompositorPath(unittest.TestCase):
    """Where a client commit waits inside gnome-shell before the atomic ioctl."""

    def trace(self):
        lines = [
            SHELL_WAKE.format(task="<idle>", pid=0, t=1.0000, comm="gnome-shell"),
            SHELL_WAKE.format(task="mpv/vo", pid=500, t=1.0100, comm="gnome-shell"),
            SHELL_WAKE.format(task="mpv/vo", pid=500, t=1.0100, comm="other"),
            SHELL_SWITCH.format(prev="swapper/2", ppid=0, next="gnome-shell", npid=99, t=1.0102),
            IOCTL.format(comm="gnome-shell", pid=99, t=1.0120, cmd="40406469"),
            IOCTL.format(comm="mpv", pid=500, t=1.0121, cmd="40406469"),
            SHELL_SWITCH.format(prev="gnome-shell", ppid=99, next="swapper/2", npid=0, t=1.0130),
            I915_FENCE.format(t=1.0150, n=1),
            IOCTL.format(comm="KMS thread", pid=1234, t=1.0160, cmd="c03864bc"),
            ARM.format(t=1.0170, p="A", plane="plane 1A", f=1),
            # second frame: waker KWin-like client, with a gnome-shell self wakeup after
            SHELL_WAKE.format(task="mpv/vo", pid=500, t=1.0300, comm="gnome-shell"),
            SHELL_WAKE.format(task="gnome-shell", pid=99, t=1.0305, comm="gnome-shell"),
            IOCTL.format(comm="gnome-shell", pid=99, t=1.0310, cmd="c0406469"),
            I915_FENCE.format(t=1.0340, n=2),
            IOCTL.format(comm="KMS thread", pid=1234, t=1.0350, cmd="c03864bc"),
            ARM.format(t=1.0360, p="A", plane="plane 1A", f=2),
        ]
        return lines

    def test_clock_offset(self):
        offset = cadence.clock_offset()
        self.assertGreater(offset["realtime_minus_monotonic"], 0)
        self.assertGreaterEqual(offset["bracket_us"], 0)

    def test_parse_shell(self):
        shell = cadence.parse_trace_shell(self.trace())
        self.assertEqual([w for w, _ in shell["wakeups"]][:2], [1.0, 1.01])
        self.assertEqual([task for _, task in shell["wakeups"]],
                         ["<idle>", "mpv/vo", "mpv/vo", "gnome-shell"])
        self.assertEqual(shell["switch_in"], [1.0102])
        self.assertEqual(shell["switch_out"], [1.013])
        self.assertEqual(shell["execbuffers"], [1.012, 1.031])

    def test_waking_names_the_waker(self):
        # A remote wakeup is logged by <idle> on the target CPU; sched_waking
        # is logged by the waker and wins when the trace has it.
        lines = [SHELL_WAKE.format(task="<idle>", pid=0, t=2.0, comm="gnome-shell"),
                 SHELL_WAKE.format(task="mpv/vo", pid=500, t=1.9999,
                                   comm="gnome-shell").replace("sched_wakeup",
                                                               "sched_waking")]
        shell = cadence.parse_trace_shell(lines)
        self.assertEqual(shell["wakeups"], [(1.9999, "mpv/vo")])

    def test_waking_filter(self):
        self.assertIn("sched/sched_waking", cadence.OPTIONAL_EVENTS)
        self.assertEqual(cadence.OPTIONAL_FILTERS["sched/sched_waking"],
                         'comm == "gnome-shell"')

    def test_full_fences(self):
        rows = cadence.parse_trace_fences_full([I915_FENCE.format(t=2.0, n=5)])
        self.assertEqual(rows, [(2.0, "i915", "0000:00:02.0", 7, 5)])

    def test_compositor_path_values(self):
        lines = self.trace()
        lines += ["  <idle>-0  [002] d.h2. 1.0200: dma_fence_signaled: driver=amdgpu "
                  "timeline=other context=3 seqno=1"]   # not the i915 GPU: ignored
        shell = cadence.parse_trace_shell(lines)
        ioctls = [when for when, comm in cadence.parse_trace_kms(lines)[0]
                  if comm == cadence.KMS_COMM]
        arms = [when for when, _ in cadence.parse_trace_arms(lines)]
        report = cadence.compositor_path(
            ioctls, shell, cadence.parse_trace_fences_full(lines), arms)
        self.assertEqual(report["ioctls"], 2)
        self.assertEqual(report["matched"], 2)
        self.assertEqual(report["arrival_to_exec_ms"]["mean"], 1.5)   # 2 ms and 1 ms
        self.assertEqual(report["exec_to_fence_ms"]["mean"], 3.0)    # 3 ms and 3 ms
        self.assertEqual(report["fence_to_ioctl_ms"]["mean"], 1.0)   # 1 ms and 1 ms
        self.assertEqual(report["arrival_to_arm_ms"]["mean"], 6.5)   # 7 ms and 6 ms
        self.assertEqual(report["ioctl_to_arm_ms"]["mean"], 1.0)
        self.assertEqual(report["arrival_wakers"], [("mpv/vo", 2)])

    def test_missing_events_do_not_raise(self):
        report = cadence.compositor_path([1.0, 2.0], {}, [], [])
        self.assertEqual(report["ioctls"], 2)
        self.assertEqual(report["matched"], 0)
        self.assertIsNone(report["arrival_to_arm_ms"])

    def test_analyze_reports_compositor_path(self):
        report = cadence.analyze(self.trace(), Fraction(50), skip_s=0)
        self.assertIn("compositor_path", report)
        self.assertEqual(report["compositor_path"]["ioctls"], 2)
        report = cadence.analyze([], Fraction(50), skip_s=0)
        self.assertEqual(report["compositor_path"]["matched"], 0)


if __name__ == "__main__":
    unittest.main()
