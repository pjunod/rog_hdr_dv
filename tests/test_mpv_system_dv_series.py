"""The mpv-fel-system-dv series that builds the system mpv 0.42 package."""

import hashlib
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
SERIES = ROOT / "patches/mpv-fel-system-dv"
WAYLAND_PATCH = "0009-stop-dispatching-Wayland-events-after-a-fatal-display-error.patch"
RECORD_PATCH = "0010-log-a-fresh-Dolby-success-record-after-each-reset.patch"
LEVEL_PATCH = "0011-report-enhancement-layer-composition-as-a-level.patch"
NLQ_PATCH = "0012-report-whether-the-composed-enhancement-layer-nlq-is-active.patch"
PIPEWIRE_PATCH = "0013-fall-back-to-pcm-when-an-encoded-stream-cannot-link.patch"
PIPEWIRE_LINK_LOSS_PATCH = "0014-reopen-PipeWire-output-after-loss-of-an-encoded-link.patch"
TRUEHD_EOF_PATCH = "0015-ad_spdif-drain-the-final-TrueHD-MAT-burst-before-EOF.patch"
PCM_FALLBACK_POLICY_PATCH = "0016-keep-pcm-when-passthrough-is-unavailable.patch"
ENCODED_LINK_DEADLINE_PATCH = "0017-wait-for-an-encoded-link-as-long-as-the-session-manager-needs.patch"

DOLBY_ALIGN_PATCH = "0020-align-Dolby-seeks-to-pull-boundaries.patch"
DOLBY_RT_PATCH = "0019-keep-Dolby-pulls-on-the-realtime-thread.patch"
DOLBY_SEEK_PATCH = "0018-finish-active-Dolby-carrier-periods-on-seek.patch"
IMPORT_PATCH = "0021-report-how-each-Dolby-layer-reaches-the-renderer.patch"
MAT_PTS_PATCH = "0022-give-each-TrueHD-MAT-burst-the-time-of-its-first-access-unit.patch"
MAT_RATE_PATCH = "0023-carry-44.1-kHz-family-TrueHD-at-176.4-kHz.patch"
LEASE_PATCH = "0025-accept-an-inherited-DRM-lease.patch"
VSIF_PATCH = "0026-send-a-vendor-InfoFrame-and-optionally-no-HDR-metadata.patch"
LATE_ENHANCEMENT_PATCH = "0027-wait-for-a-late-enhancement-frame.patch"
PICTURE_IDENTITY_PATCH = "0028-pair-enhancement-layers-by-picture.patch"
PAUSE_FILL_PATCH = "0024-fill-Dolby-carrier-gaps-with-IEC-61937-pause-bursts.patch"


def entry():
    sources = json.loads((ROOT / "sources.json").read_text())
    return next(item for item in sources["series"] if item["component"] == "mpv-fel-system-dv")


class MpvSystemSeriesTests(unittest.TestCase):
    def test_series_file_registry_and_checksums_agree(self):
        names = (SERIES / "series").read_text().split()
        self.assertEqual(names, entry()["patch_order"])
        self.assertEqual(len(names), entry()["patch_count"])
        self.assertEqual(names[-20:], [WAYLAND_PATCH, RECORD_PATCH, LEVEL_PATCH, NLQ_PATCH,
                                     PIPEWIRE_PATCH, PIPEWIRE_LINK_LOSS_PATCH, TRUEHD_EOF_PATCH,
                                     PCM_FALLBACK_POLICY_PATCH, ENCODED_LINK_DEADLINE_PATCH,
                                     DOLBY_SEEK_PATCH, DOLBY_RT_PATCH,
                                     DOLBY_ALIGN_PATCH, IMPORT_PATCH, MAT_PTS_PATCH,
                                     MAT_RATE_PATCH, PAUSE_FILL_PATCH, LEASE_PATCH, VSIF_PATCH,
                                     LATE_ENHANCEMENT_PATCH, PICTURE_IDENTITY_PATCH])
        self.assertEqual(sorted(names), sorted(p.name for p in SERIES.glob("*.patch")))
        sums = dict(line.split("  ", 1)[::-1] for line in (ROOT / "SHA256SUMS").read_text().splitlines() if line)
        for name in names:
            digest = hashlib.sha256((SERIES / name).read_bytes()).hexdigest()
            self.assertEqual(sums[f"patches/mpv-fel-system-dv/{name}"], digest, name)

    def test_an_inherited_drm_lease_replaces_opening_a_card(self):
        text = (SERIES / LEASE_PATCH).read_text()
        self.assertIn("+++ b/video/out/drm_common.c", text)
        added = "\n".join(line[1:] for line in text.splitlines() if line.startswith("+"))
        self.assertIn('{"drm-lease-fd", OPT_INT(lease_fd), M_RANGE(-1, INT_MAX)},', added)
        self.assertIn(".lease_fd = -1,", added)
        # A private close-on-exec copy, and the inherited descriptor marked
        # close-on-exec too, so no process mpv starts inherits the lease.
        self.assertIn("drm->fd = fcntl(drm->opts->lease_fd, F_DUPFD_CLOEXEC, 3);", added)
        self.assertIn("fcntl(drm->opts->lease_fd, F_SETFD, flags | FD_CLOEXEC)", added)
        self.assertIn("if (!drmIsKMS(drm->fd)) {", added)
        # The lessor owns the terminal: no VT switcher for a lease...
        self.assertRegex(added, r"if \(!drm->leased\) \{\n\s+drm->vt_switcher_active = vt_switcher_init")
        # ...and a lessee neither sets nor drops master.
        self.assertIn("if (!drm->leased && drmSetMaster(drm->fd)) {", added)
        self.assertIn("if (!drm->leased && drmDropMaster(drm->fd)) {", added)
        # The card is opened only without a lease.
        self.assertRegex(added, r"\} else \{\n\s+get_primary_device_path\(drm\);")
        self.assertIn("``--drm-lease-fd=<fd>``", added)

    def test_a_vendor_infoframe_rides_with_hdr_output_only(self):
        text = (SERIES / VSIF_PATCH).read_text()
        added = "\n".join(line[1:] for line in text.splitlines() if line.startswith("+"))
        self.assertIn('{"drm-vsif-metadata", OPT_STRING_VALIDATE(vsif_metadata, drm_validate_vsif_opt)},', added)
        self.assertIn('{"drm-hdr-metadata", OPT_BOOL(hdr_metadata)},', added)
        self.assertIn(".hdr_metadata = true,", added)
        # PB1..PB27 at most: the driver writes the header and checksum.
        self.assertIn("#define VSIF_MAX_BYTES 27", added)
        self.assertIn('"NV_HDMI_VSIF_METADATA", blob_id)', added)
        # Attached with HDR, cleared (0) otherwise; restore_sdr goes through here.
        self.assertIn("set_vsif_property(drm, pl_color_space_is_hdr(color) ? drm->vsif_blob_id : 0);", added)
        self.assertRegex(added, r"if \(!drm->opts->hdr_metadata\) \{\n\s+drm_object_set_property\(atomic_ctx->request, "
                                r"atomic_ctx->connector, \"HDR_OUTPUT_METADATA\", 0\);\n\s+return;")
        self.assertIn("destroy_vsif_blob(drm);", added)

    def test_a_truehd_mat_burst_takes_the_time_of_its_first_unit(self):
        text = (SERIES / MAT_PTS_PATCH).read_text()
        self.assertIn("+++ b/audio/decode/ad_spdif.c", text)
        added = "\n".join(line[1:] for line in text.splitlines() if line.startswith("+"))
        removed = "\n".join(line[1:] for line in text.splitlines() if line.startswith("-"))
        # The returned burst no longer takes the time of the packet that returned it...
        self.assertIn("    out = make_spdif_frame(spdif_ctx, pts);", removed)
        self.assertIn("    double burst_pts = truehd ? spdif_ctx->next_burst_pts : pts;", added)
        self.assertIn("    out = make_spdif_frame(spdif_ctx, burst_pts);", added)
        # ...but that of its own first unit, the unit that returned the previous
        # burst. Not a running sum of burst durations, which hid timestamp jumps.
        self.assertIn("spdif_ctx->next_burst_pts = truehd ? pts : mp_aframe_end_pts(out);", added)
        self.assertIn("spdif_ctx->next_burst_pts = mp_aframe_end_pts(out);", removed)
        # Unit times follow the TrueHD input_timing clock from the previous unit,
        # so units a demuxer left without (or with a wrong) timestamp are timed...
        self.assertIn("unsigned timing = AV_RB16(pkt->data + 2);", added)
        self.assertRegex(added, r"clock = ctx->unit_clock_pts \+\n\s+\(\(timing - ctx->unit_clock_timing\) & 0xffff\) /\n"
                                r"\s+\(double\)ctx->codec_rate;")
        # ...while a container timestamp more than 2 ms off the clock (beyond two
        # 1 ms-rounded stamps plus a neighbour unit's stamp) re-anchors it, so
        # steps and jumps still reach the player.
        self.assertIn("#define TRUEHD_PTS_SLACK 0.002", added)
        self.assertIn("(clock == MP_NOPTS_VALUE || fabs(pts - clock) > TRUEHD_PTS_SLACK))", added)
        # Units written before the first timestamp are timed back from it.
        self.assertRegex(added, r"ctx->next_burst_pts = pts -\n\s+\(\(timing - ctx->unanchored_burst_timing\) & 0xffff\) /")
        self.assertIn("            spdif_ctx->unanchored_burst_timing = spdif_ctx->unit_timing;", added)
        self.assertIn("        pts = truehd_unit_pts(spdif_ctx, spdif_ctx->avpkt, pts);", added)
        # A reset (seek) clears the clock with the burst chain.
        self.assertEqual(added.count("spdif_ctx->unit_clock_pts = MP_NOPTS_VALUE;"), 2)
        self.assertEqual(added.count("spdif_ctx->unanchored_burst_timing = -1;"), 2)
        # The EOF drain keeps 0015's next_burst_pts label.
        eof = (SERIES / TRUEHD_EOF_PATCH).read_text()
        self.assertIn("+        out = make_spdif_frame(ctx, ctx->next_burst_pts);", eof)

    def test_carrier_gaps_are_whole_iec61937_pause_periods(self):
        text = (SERIES / PAUSE_FILL_PATCH).read_text()
        self.assertIn("+++ b/audio/out/buffer.c", text)
        added = "\n".join(line[1:] for line in text.splitlines() if line.startswith("+"))
        removed = "\n".join(line[1:] for line in text.splitlines() if line.startswith("-"))
        # Pa, Pb, Pc = pause (data-type 3), Pd = 32 payload bits, then zeros
        # to the 4-frame period: eight 16-bit words in IEC 60958 frame order.
        self.assertIn("static const uint16_t burst[8] = {0xF872, 0x4E1F, 3, 32};", added)
        self.assertIn("af_fill_silence(c->data + c->slot * bytes, bytes, ao->format);", removed)
        self.assertEqual(added.count("memcpy(c->data + c->slot * bytes, c->idle, bytes);"), 2)
        # After an underrun the carrier pulls again only once ao_start() runs.
        self.assertIn("} else if (locked && !p->seeking && p->playing) {", added)
        self.assertIn("if (got != period && (got || *eof)) {", added)
        self.assertIn("size_t bytes = (slots + 1) * period * ao->sstride;", added)

    def test_44100_family_truehd_uses_the_176400_carrier(self):
        text = (SERIES / MAT_RATE_PATCH).read_text()
        self.assertIn("+++ b/audio/decode/ad_spdif.c", text)
        self.assertRegex(text, r"\n-        samplerate +=\s*192000;\n")
        self.assertRegex(text, r"\+        samplerate +=\s*c_rate > 0 && c_rate % 44100 == 0\n"
                               r"\+\s+\? 176400 : 192000;")

    def test_seek_alignment_is_bounded_and_excludes_automatic_steps(self):
        patch = (SERIES / DOLBY_ALIGN_PATCH).read_text()
        added = "\n".join(line[1:] for line in patch.splitlines() if line.startswith("+"))
        for fragment in ("mpctx->opts->step_sec <= 0", "!(mpctx->seek.flags & MPSEEK_FLAG_NOFLUSH)",
                         "!get_internal_paused(mpctx)", "now >= *deadline_ns",
                         "atomic_exchange(&c->wake_seek, false)", "mp_set_timeout(mpctx, wait)",
                         ".carrier_deadline_ns = seek->carrier_deadline_ns"):
            self.assertIn(fragment, added)

    def test_realtime_dolby_pull_reserves_and_revokes_whole_periods(self):
        patch = (SERIES / DOLBY_RT_PATCH).read_text()
        added = "\n".join(line[1:] for line in patch.splitlines() if line.startswith("+"))
        self.assertIn("PW_STREAM_FLAG_RT_PROCESS", added)
        self.assertIn("ao_read_data(ao, data, nframes, end_time, NULL, false, false)", added)
        self.assertIn("atomic_compare_exchange_strong(&c->ready", added)
        self.assertIn("atomic_store(&p->carrier->ready, 0)", added)
        self.assertIn("atomic_store(&p->carrier->discard, true)", added)
        self.assertIn("if (available < period)", added)
        self.assertIn("if (seq == atomic_load(&c->sequence))", added)

    def test_active_dolby_seek_preserves_the_current_period_only(self):
        patch = (SERIES / DOLBY_SEEK_PATCH).read_text()
        added = "\n".join(line[1:] for line in patch.splitlines() if line.startswith("+"))
        self.assertIn("!(seek.flags & MPSEEK_FLAG_NOFLUSH) && mpctx->ao", added)
        self.assertIn("ao_reset_on_seek(mpctx->ao)", added)
        self.assertIn("reset_buffer(ao, false)", added)
        self.assertIn("seeking && ao->keep_dolby_carrier", added)
        self.assertIn("!p->paused && p->streaming", added)
        self.assertIn("mp_aframe_get_size(p->pending) % p->seek_period", added)
        self.assertIn("mp_aframe_set_size(p->pending, tail)", added)
        self.assertIn("p->seek_padding -= pad", added)
        self.assertIn("if (!keep && !ao->stream_silence && ao->driver->reset)", added)
        self.assertRegex(added, r"keep_dolby_carrier = ao->format == AF_FORMAT_S_EAC3 \|\|"
                                r"\s+ao->format == AF_FORMAT_S_TRUEHD;")
        self.assertRegex(added, r"if \(!ao->keep_dolby_carrier\)\s+flags \|= PW_STREAM_FLAG_RT_PROCESS;")
        self.assertIn("MP_TIME_S_TO_NS(time.queued) / ao->samplerate", added)

    def test_built_package_version_is_the_changelog_overlay(self):
        overlay = (ROOT / "packaging/system-dv/mpv-042-ubuntu-pipewire-pcm-fallback.diff").read_text()
        version = re.search(r"^\+mpv \(([^)]+)\)", overlay, re.M).group(1)
        self.assertEqual(entry()["built_package_version"], version)
        self.assertEqual(entry()["patch_order"][entry()["built_patch_count"] - 1],
                         PIPEWIRE_LINK_LOSS_PATCH)
        self.assertTrue(version.endswith("+rogdv5.9"))

    def test_an_encoded_stream_waits_for_its_link_beyond_the_pcm_deadline(self):
        text = (SERIES / ENCODED_LINK_DEADLINE_PATCH).read_text()
        self.assertIn("+++ b/audio/out/ao_pipewire.c", text)
        # PCM keeps upstream's 50 ms; only an encoded stream waits for its link.
        self.assertIn("+#define PCM_INIT_TIMEOUT_MS 50", text)
        self.assertIn("+#define ENCODED_LINK_TIMEOUT_MS 3000", text)
        self.assertIn("+    int64_t timeout_ms = af_fmt_is_spdif(ao->format) ? ENCODED_LINK_TIMEOUT_MS", text)
        self.assertIn("-    r = pw_thread_loop_get_time(p->loop, &abstime, 50 * SPA_NSEC_PER_MSEC);", text)

    def test_a_dead_wayland_display_stops_dispatching_and_keeps_sleeping(self):
        text = (SERIES / WAYLAND_PATCH).read_text()
        self.assertIn("+++ b/video/out/wayland_common.c", text)
        # One helper handles the three display calls that can fail for good.
        self.assertIn("+static bool wayland_display_failed(struct vo_wayland_state *wl, int ret)", text)
        self.assertIn("+        if (wayland_display_failed(wl, wl_display_dispatch_pending(wl->display)))", text)
        self.assertIn("+        if (wayland_display_failed(wl, wl_display_read_events(wl->display)))", text)
        self.assertIn("+    wayland_display_failed(wl, wl_display_dispatch_pending(wl->display));", text)
        # It stops using the display, asks the player to close, and logs a protocol error in full.
        self.assertIn("+    wl->display_fd = -1;", text)
        self.assertIn("+    mp_input_put_key(wl->vo->input_ctx, MP_KEY_CLOSE_WIN);", text)
        self.assertIn("wl_display_get_protocol_error", text)
        # Without a display the VO thread still sleeps on its wakeup pipe.
        self.assertIn("+        mp_poll(&wakeup, nfds > 1, timeout_ns);", text)
        # The loop that spun forever no longer ignores the dispatch result.
        self.assertNotIn("\n+        wl_display_dispatch_pending(wl->display);", text)


    def test_a_frame_queue_reset_requires_a_fresh_success_record(self):
        text = (SERIES / RECORD_PATCH).read_text()
        self.assertIn("+++ b/video/out/vo_gpu_next.c", text)
        # The flag clears where the queue and the provider are reset...
        self.assertRegex(text, r" +dv_provider387_reset\(p->dovi_provider\);\n(?:\+ +//.*\n)*\+ +p->dovi_physical_logged = false;\n")
        # ...and nowhere else, so only a later successful map logs the record.
        self.assertEqual(text.count("+            p->dovi_physical_logged = false;"), 1)
        self.assertNotIn("+    p->dovi_physical_logged = true;", text)
        self.assertIn("+++ b/DOCS/man/input.rst", text)

    def test_import_state_is_a_separate_record_with_monotonic_counters(self):
        text = (SERIES / IMPORT_PATCH).read_text()
        added = "\n".join(line[1:] for line in text.splitlines() if line.startswith("+"))
        after = "\n".join(line[1:] for line in text.splitlines() if line[:1] in (" ", "+"))
        # A sibling property: target-state generation semantics stay untouched.
        self.assertIn('{"native-dovi-import-state", mp_property_native_dovi_import_state}', added)
        self.assertNotIn("struct voctrl_native_dovi_target_state", added)
        # Each frame carries the records map_frame set, including a failed EL setup
        # that keeps its source format.
        self.assertIn("struct voctrl_native_dovi_layer_import import_base, import_el;", added)
        self.assertIn('.path = hwdec ? "hwdec" : "upload"', added)
        self.assertIn(".source_subformat = mpi->params.hw_subfmt,", added)
        self.assertIn("fp->import_base = layer_import(fp->hwdec, mpi, &par);", added)
        self.assertIn("fp->import_el = layer_import(fp->el_hwdec, el, &el_par);", added)
        self.assertRegex(added, r'\.path = "failed",\s+\.source_format = el->imgfmt,')
        # Only a successful render with a covering frame publishes that frame's
        # records and counts; generations are process-wide; nothing notifies.
        self.assertRegex(after, r'goto done;\s+}\s+(?://[^\n]*\n\s+)+if \(!covering_fp\) \{(?s:.*?)\} else \{\s+'
                                r'set_import_record\(p, &covering_fp->import_base, &covering_fp->import_el\);'
                                r'\s+p->import.renders\+\+;')
        # A render that presented no frame reports no layers; a reconfiguration
        # clears the record; both pass zeroed records.
        zero = (r"set_import_record\(p, &\(struct voctrl_native_dovi_layer_import\)\{0\},\s+"
                r"&\(struct voctrl_native_dovi_layer_import\)\{0\}\);")
        self.assertRegex(after, r"if \(!covering_fp\) \{\s+" + zero)
        self.assertRegex(after, r"resize\(vo\);\n(?:\s+//[^\n]*\n)*\s+" + zero)
        # The generation changes only when a record changes, and starts unique.
        self.assertRegex(added, r"if \(layer_import_equal\(&p->import.base, base\) &&\s+"
                                r"layer_import_equal\(&p->import.enhancement, el\)\)\s+return;")
        self.assertIn("a->acquired == b->acquired", added)
        self.assertEqual(added.count("atomic_fetch_add(&dovi_import_generations, 1) + 1"), 2)
        # A hwdec layer is acquired only when the interop maps it at render time.
        # Its modifiers are recorded by that same successful map, never otherwise.
        for layer, slot in (("base", "hwdec"), ("el", "el_hwdec")):
            self.assertRegex(added, r"if \(ok\) \{\s+"
                                    rf"fp->import_{layer}\.acquired = true;\s+"
                                    rf"fp->import_{layer}\.drm_modifiers = p->{slot}\.mapper->drm_modifiers;\s+\}}")
            self.assertEqual(added.count(f"fp->import_{layer}.acquired"), 1)
            self.assertEqual(added.count(f"fp->import_{layer}.drm_modifiers"), 1)
        self.assertIn("mapper->drm_modifiers = (struct mp_hwdec_drm_modifiers){0};", added)
        self.assertIn("a->drm_modifiers.count == b->drm_modifiers.count", added)
        self.assertIn('{"enhancement-acquired", SUB_PROP_BOOL(e->acquired), .unavailable = !e->hwdec},', added)
        # A failed setup is never mapped.
        failed = added[added.index('.path = "failed",'):]
        self.assertNotIn(".mapped", failed[:failed.index("};")])
        self.assertIn("covering_fp->dovi_el_serial == p->dovi_render_serial", added)
        self.assertIn("p->import.composed_fresh++;", added)
        self.assertIn("p->import.composed_reused++;", added)
        self.assertIn("atomic_fetch_add(&dovi_import_generations, 1) + 1", added)
        self.assertNotIn("vo_event", added)
        # A video reconfiguration clears the record, and only it notifies observers.
        self.assertRegex(after, r"resize\(vo\);\n(?:\s+//[^\n]*\n)*\s+set_import_record\(p, ")
        self.assertIn('"native-dovi-import-state"),', added)
        self.assertEqual(text.count('"native-dovi-import-state"'), 2)  # property table and one notify list
        # Fields that do not apply are unavailable, not zero, and the docs disclaim
        # zero-copy proof and an "uncomposed" reading of the counters.
        for layer in ("b", "e"):
            self.assertIn(f".unavailable = !{layer}->path", added)
            self.assertEqual(added.count(f".unavailable = !{layer}->mapped"), 3)
            self.assertIn(f".unavailable = !{layer}->source_subformat", added)
        self.assertIn(".unavailable = !e->path", added)
        self.assertIn(".unavailable = !e->mapped", added)
        self.assertIn(".unavailable = !e->source_subformat", added)
        self.assertIn("does not prove", added)
        self.assertIn("``...-drm-modifiers`` lists the modifiers", added)
        self.assertIn("renderer, both counters follow the original private mapping attestation", added)

    def test_enhancement_layer_composition_is_a_level(self):
        text = (SERIES / LEVEL_PATCH).read_text()
        added = "\n".join(l[1:] for l in text.splitlines() if l.startswith("+") and not l.startswith("+++"))
        # The property reports the level next to active and generation.
        self.assertIn('{"enhancement-layer-composed", SUB_PROP_BOOL(state.enhancement_layer_composed)},', added)
        self.assertIn(".enhancement_layer_composed = p->dovi_el_composed,", added)
        # Each frame carries its own record, found by its RPU among the render's frames;
        # captures render without a mix and record nothing.
        self.assertIn("if (image->dovi_rpu == rpu) {", added)
        self.assertIn("if (!p->dovi_mix)\n        return;", added)
        # A map starts unattested; only the successful private physical map carries the flag.
        self.assertRegex(text, r"\+    set_dovi_frame_el\(p, rpu, false\);\n     if \(!p->dovi_physical_active")
        self.assertRegex(text, r"\+    set_dovi_frame_el\(p, rpu, enhancement_layer_composed\);\n     return 1;\n")
        # An unmapped read clears every frame of that render not attested in it.
        self.assertIn("if (fp->dovi_el_serial != p->dovi_render_serial)\n            fp->dovi_el_composed = false;", added)
        # The presented level is that frame's record, false on a failed or blank render.
        self.assertIn("p->dovi_mix = &mix;\n    p->dovi_render_serial++;", added)
        # The presented frame is the latest at or before the instant, which every mixer reads.
        self.assertIn("if (mix->timestamps[i] <= 0)\n            frame = mix->frames[i];", added)
        self.assertIn("render_ok ? dovi_covering_frame(&mix) : NULL;", added)
        self.assertIn("set_dovi_el_composed(p, vo, covering_fp && covering_fp->dovi_el_composed);", added)
        self.assertNotIn("pl_frame_mix_nearest", added)
        # A queue error, the frame-queue reset and a generation change clear it...
        self.assertRegex(text, r'Failed updating frames!\\n"\);\n\+ +set_dovi_el_composed\(p, vo, false\);\n')
        self.assertRegex(text, r" +p->dovi_physical_logged = false;\n(?:\+ +//.*\n)*\+ +set_dovi_el_composed\(p, vo, false\);\n")
        self.assertIn("        p->dovi_el_composed = false;", added)
        # ...and every change notifies the property.
        self.assertIn("if (composed == p->dovi_el_composed)\n        return;\n    p->dovi_el_composed = composed;\n    vo_event(vo, VO_EVENT_WIN_STATE);", added)
        self.assertIn("+++ b/DOCS/man/input.rst", text)

    def test_the_nlq_level_is_libplacebos_per_frame_decision(self):
        text = (SERIES / NLQ_PATCH).read_text()
        added = "\n".join(l[1:] for l in text.splitlines() if l.startswith("+") and not l.startswith("+++"))
        removed = "\n".join(l[1:] for l in text.splitlines() if l.startswith("-") and not l.startswith("---"))
        # The property reports the level next to the composition level.
        self.assertIn('{"enhancement-layer-nlq-active", SUB_PROP_BOOL(state.enhancement_layer_nlq_active)},', added)
        self.assertIn(".enhancement_layer_nlq_active = p->dovi_el_nlq_active,", added)
        # Each frame records libplacebo's own mapping of its RPU, only with a composition.
        # It is libplacebo's sampling condition: an attached layer and an active NLQ.
        self.assertIn("fp->dovi_el_nlq_active = composed && image->enhancement_layer &&\n"
                      "                                     image->repr.dovi &&\n"
                      "                                     image->repr.dovi->nlq_active;", added)
        # Nothing re-parses the RPU.
        self.assertNotIn("dovi_parse", added)
        self.assertNotIn("rpu_parser", added)
        # The published level is the covering frame's, implies composed and notifies on change.
        self.assertIn("covering_fp && covering_fp->dovi_el_nlq_active);", added)
        self.assertIn("nlq_active = composed && nlq_active;", added)
        self.assertRegex(text, r"\+    if \(composed == p->dovi_el_composed && nlq_active == p->dovi_el_nlq_active\)\n"
                               r"         return;\n     p->dovi_el_composed = composed;\n"
                               r"\+    p->dovi_el_nlq_active = nlq_active;\n     vo_event\(vo, VO_EVENT_WIN_STATE\);")
        # It clears wherever the composition level clears.
        self.assertIn("fp->dovi_el_composed = fp->dovi_el_nlq_active = false;", added)
        self.assertIn("p->dovi_el_composed = p->dovi_el_nlq_active = false;", added)
        self.assertEqual(added.count("set_dovi_el_composed(p, vo, false, false);"), 2)
        self.assertNotIn("set_dovi_el_composed(p, vo, false);", added)
        self.assertEqual(removed.count("set_dovi_el_composed(p, vo, false);"), 2)
        self.assertIn("+++ b/DOCS/man/input.rst", text)

if __name__ == "__main__":
    unittest.main()
