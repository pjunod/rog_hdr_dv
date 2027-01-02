# Frame-rate matching on the ROG — implementation design (E-9B301F9CFD)

**Status:** design of record, written 2026-11-27 by the coordinating session.
**Applies to:** Ubuntu 26.10, Mutter 51 on Wayland, the ROG's internal panel (Samsung ATNA60DL01-0, 2560×1600, 240 Hz, VRR, driven by i915 on Meteor Lake).

Every statement is marked by where it comes from:

- **[repo]** recorded in `rog_hdr_dv` (file named).
- **[source]** read in upstream source on the main branch (Mutter 51.1, GTK 4.25.2, mpv master, Linux master). The shipped Ubuntu packages may differ, so each one a decision depends on is listed in section 3 to confirm.
- **[hypothesis]** a predicted cause. It is to be tested by measurement, not assumed, and not fixed until measured.
- **[decision]** a design choice made here. Deviate only after telling the coordinating session why.

## 1. What "matched" means here

A source frame is matched when it is on the panel for its own duration, `1/fps`, every time. Two things can break that:

- **Quantisation:** the display only changes at fixed instants, so frame durations round to a multiple of the refresh period.
- **Scheduling:** the player or compositor delivers a frame late, early, or twice.

This panel's fixed mode is already forgiving. At 240 Hz the refresh period is 4.17 ms:

| Source rate | Refreshes per frame at 240 Hz | Result at a fixed 240 Hz |
|---|---|---|
| 24, 30, 60 | 10, 8, 4 exactly | Even |
| 23.976, 29.97, 59.94 | 10.01, 8.008, 4.004 | Even, with one frame held 4.17 ms longer every 1001/240 s = 4.17 s (one extra refresh per 100, 125 and 250 frames); *corrected 2026-11-27* |
| 25 | 9.6 | Uneven: durations alternate between 9 and 10 refreshes (37.5 and 41.7 ms) |
| 50 | 4.8 | Uneven: 4 and 5 refreshes (16.7 and 20.8 ms) |

So the work is not "make 24p watchable". It is: remove the periodic long frame for the NTSC rates, make 25 and 50 fps even, prove the players are not adding scheduling errors on top, and then solve the case where quantisation is severe, which is an external 60 Hz display (3:2 pulldown for 24 fps).

**[decision]** Acceptance thresholds, used throughout:

| Mode | Pass for a ten-minute run |
|---|---|
| Variable refresh active | Every presented interval within 1.0 ms of `1/fps`; no repeated or dropped source frame |
| Fixed refresh | Every presented interval within one refresh period of `1/fps`; the sequence of durations is the best rounding of the ideal timeline (no error accumulates, no extra long or short frame beyond what the table above predicts); no repeated or dropped source frame |

## 2. What is already known

- **[repo]** `docs/I915_VRR_FASTSET.md`: without `patches/linux/0005`, Mutter's fullscreen `VRR_ENABLED=1` commit fails with `drmModeAtomicCommit: Invalid argument`, because i915 turns PSR off when VRR turns on, which changed the set-context latency and forced a modeset. With the patch the toggle is a fastset.
- **[repo]** The November 2 pass: stock mpv, silent HDR 24 fps fixture, `VRR_ENABLED` went 0 → 1 → 0 around fullscreen with no flip errors. It did not measure cadence. `docs/STATUS.md` says capture timestamps followed the source rate and that this "is not panel-cadence acceptance".
- **[repo]** `patches/ubuntu-mesa-wayland-hdr/0002` keeps Vulkan Wayland FIFO deadlines in the compositor's clock. Before it, a request could be about 4 s late; after it the median was 16.17 ms on a 60 Hz compositor. mpv's Vulkan path depends on this.
- **[repo]** No project patch to Mutter, GTK, gtk4paintablesink, mpv or WebKitGTK changes frame clocks, commit timing or sync defaults. plurx Player's launcher (`clients/linux-player/plurx_player/mpv.py`) sets no `video-sync`, `interpolation` or `display-fps` option, so mpv runs with `video-sync=audio`.
- **[repo]** The internal panel is on i915 only. The NVIDIA GPU does not drive it (`docs/HARDWARE.md`).

## 3. Facts to confirm first (read-only)

Record each in the status page before designing a fix around it.

**Read on the ROG, November 27 (read-only):**

| Item | Result | How |
|---|---|---|
| 1. VRR range | **48–240 Hz**. The maximum frame time is 20.83 ms. The EDID's only native timings are 2560×1600 at 240.000 Hz and 60.000 Hz (same 1125.28 MHz clock, vtotal 1776 / 7104) | i915 debugfs `eDP-2/vrr_range`; EDID range descriptor; DisplayID type VII decode |
| 2. Variable mode selected | Yes: `2560x1600@240.000+vrr` is current, refresh-rate-mode `variable` | `DisplayConfig.GetCurrentState`; `monitors.xml` `<ratemode>variable</ratemode>` |
| 3. Mutter 51.0-1ubuntu3+nativehdr17 globals | `wp_presentation` 2, `wp_fifo_manager_v1` 1, `wp_commit_timing_manager_v1` 1, `wp_color_manager_v1` 2 | Raw Wayland registry query on the session socket |
| 4. mpv 0.42.0 | Binds `wp_fifo_manager_v1` and `wp_presentation`, not `wp_commit_timing`. Display fps comes from `wl_output` (240 Hz), and a zero feedback interval falls back to 1/240 s. There is **no** presentation-v3 refresh-kind or "display follows" handling in 0.42; the `vo.c` behaviour in section 5 is mpv master | Binary interface strings; 0.42.0 `video/out/wayland_common.c`, `video/out/vo.c` |
| GTK 4, WebKitGTK, waylandsink | GTK 4 binds `wp_presentation` only; the other two name none of the three protocols | Binary interface strings |
| 5. Surface and feedback per player | Not yet checked; needs running players | — |

1. The panel's VRR range: the EDID range-limits descriptor, and i915's view of it in debugfs for the connector. In particular whether the minimum is at or below 24 Hz, between 24 and 48 Hz, or 48 Hz.
2. Whether the owner's session has the variable-refresh mode selected for the panel (`monitors.xml` and `DisplayConfig`), since **[source]** Mutter exposes VRR as a twin "variable" mode of each KMS mode and only enables VRR when that mode is current.
3. The installed Mutter's protocol versions: `wp_presentation` (main advertises 2), `wp_fifo_v1` and `wp_commit_timing_v1` (both present on main). Read them with `wayland-info`.
4. The installed mpv 0.42 package: whether it binds `wp_fifo` and `wp_presentation`, which Vulkan present mode it selects, and whether it has the variable-refresh handling in `vo.c` described in section 5.
5. Which Wayland surface each player commits video on (toplevel, or a subsurface) and whether it asks for presentation feedback on that surface.

## 4. The measurement

Nothing is fixed before this exists. It must work for every player without modifying the player.

### 4.1 Per-frame presentation times

**[decision]** Three sources, used together:

| Layer | What it gives | How |
|---|---|---|
| Client protocol trace | For each video commit, the time the compositor says it reached the screen, and the feedback flags | Run the player with `WAYLAND_DEBUG=1`, parse `wl_surface.commit`, `wp_presentation.feedback` and `wp_presentation_feedback.presented`/`discarded` for the video surface. Works for mpv, GTK and WebKit's UI process. If a player does not request feedback on its video surface (section 3, item 5), say so and use the next two layers for it. |
| Kernel flip trace | When the CRTC actually flipped | Tracepoints `i915:intel_crtc_flip_done`, `i915:intel_plane_update_arm` and `drm:drm_vblank_event`, filtered to the panel's pipe, recorded by a Python tracefs instance (`tools/cadence/presentation_cadence.py capture`) that never leaves a tracer enabled. Needs root, so it runs only in an owner-attended window. It validates that the compositor's reported times are real flips and shows compositor-initiated repeats. *Changed from bpftrace 2026-11-27.* |
| Content identity | Which source frame each refresh showed | The i915 pipe CRC of every refresh, read by holding debugfs `crtc-N/crc/data` open with the default `auto` source. The file is read-only, so Secure Boot lockdown permits it. Fixtures cycle through 16 distinct full-frame patterns, and a calibration pass frame-steps once through the cycle recording each pattern's CRC. The per-refresh stream then decodes to a frame index modulo 16, which exposes skipped as well as repeated source frames. It is not a timing source. *Replaces the screencast strip, 2026-11-27.* |

Conditions on the CRC, set by the coordinating session:

- Before trusting it, show that a paused frame gives a constant CRC with the pointer hidden, and that HDR output does not make it vary (dithering or a compositor overlay would).
- Enabling it while PSR is active forces one full modeset (`intel_crtc_crc_setup_workarounds`), and PSR stays off while it is open. It is opened once per attended window, and the CRC source is switched off again before the window ends.

Player-internal counters are recorded alongside, never instead: mpv's `frame-drop-count`, `mistimed-frame-count`, `vo-delayed-frame-count`, `vsync-jitter` and `avsync` over IPC; GStreamer QoS messages for Showtime and GtkVideo.

### 4.2 Fixtures

Generated with FFmpeg into an owned directory on the external drive, never committed:

- 23.976, 24, 25, 29.97, 30, 50, 59.94 and 60 fps, 1080p, at least eleven minutes. Source frame n shows pattern n mod 16 (a distinct flat level) with a vertical bar that moves with the same period, so the owner can also see judder. The pictures repeat exactly every 16 frames for CRC decoding.
- MP4 with a track timescale that divides the frame period exactly, so source timestamps carry no rounding.
- One Matroska fixture at 23.976 fps as a separate case. Real titles are often Matroska, whose 1 ms timestamps give ±0.5 ms rounding that players must cope with. It is judged against the threshold separately, and the result says so.
- A silent variant and one with a 1 kHz tick each second for the sync check.
- One HDR10 and one Dolby Vision Profile 8.1 variant at 23.976 fps, built from the project's existing chart, for the picture-unchanged check.
- One file that changes from 23.976 to 59.94 fps mid-stream.
- *Changed 2026-11-27:* no screencast frame-index strip.

### 4.3 Tooling and output

`tools/cadence/` in `rog_hdr_dv`:

- `make_fixtures.py`: the FFmpeg recipes (Python, unit-tested).
- `parse_wayland_debug.py`: surface selection and per-commit presented times.
- `presentation_cadence.py`:
  - `capture`: tracefs flip trace and optional CRC hold, never leaving a tracer enabled.
  - `analyze`: interval histogram, maximum deviation, repeats and drops, periodicity, CRC calibration decoding, and the pass/fail of section 1. Output is one JSON receipt per run under `evidence/`, with no raw captures.
  - `model`: the timing predictions of section 12.
- `host_load.py`: samples CPU, memory and IO pressure (PSI avg10), the load average and available memory once a second during each run (`host-load.jsonl`). Runs may share the laptop with light CI jobs, so analysis checks whether timing error tracks host load instead of assuming an idle machine. *Added 2026-11-29.*

Unit tests for the parser and the analyser use synthetic traces, including the exact patterns in the section 1 table, and run in the Python fast lane.

### 4.4 Where runs happen

- A private nested or headless Mutter cannot show VRR, so it is used only to develop the tooling.
- Real runs are on the ROG's own session. They play fullscreen video on the owner's display and change no setting.
  - The flip-trace runs may run unattended at a quiet time the fleet coordinator picks, with the session unlocked (owner, 2026-11-28). Quiet means no heavy-build or GPU-using CI job, not a fully idle machine, and each run records host load.
  - The CRC pass forces a modeset blink, so it stays owner-attended.

## 5. Predicted causes, to be tested in this order

Each is a hypothesis with the measurement that confirms or kills it and the place a fix would go. Do not write the fix first.

### H1. mpv times frames to a 240 Hz grid even when VRR is active

- **[source]** mpv learns that a display is variable-rate from `wp_presentation` version 3 feedback flags. Mutter advertises version 2, so mpv's refresh kind stays unknown. **[source]** Mutter reports a refresh interval of 0 on a variable mode, and mpv then falls back to the output mode's nominal rate, 240 Hz. With `video-sync=audio` and presentation feedback, mpv aims each frame half a refresh before the nearest refresh of that nominal grid. A fallback in `vo.c` infers "the display follows" only when more than half of frames are shown at once.
- **Prediction:** fullscreen with VRR on, intervals still show the fixed-240 pattern from section 1.
- **Test:** 23.976 and 25 fps fixtures, VRR mode selected, mpv fullscreen; compare the interval histogram with the fixed-mode table.
- **Fix location if confirmed** (*updated 2026-11-27*): both halves are needed.
  - Mutter advertises `wp_presentation` version 3 and sets the variable-rate flag on feedback while the view's frame clock is in variable mode. This is a small, upstreamable change in `src/wayland/meta-wayland-presentation-time.c`, and it tells every client.
  - The project's mpv 0.42 series backports mpv master's variable-refresh handling. 0.42 has none, so without it the Mutter half changes nothing for mpv.
  - Do not fix it with an mpv option in plurx Player's launcher.

### H2. The panel's own repeat collides with film frames in variable mode (*replaced 2026-11-27*)

- **[repo, read]** With a 48–240 Hz range the panel's maximum frame time is 20.83 ms. When no flip arrives by then, the hardware scans the same picture out again. **[source]** Neither Mutter nor i915 adds repeats of its own. Mutter's 30 Hz constant only bounds flush updates the KMS thread raises, such as a cursor move. It does not re-present video.
- **Prediction:** a 23.976 fps frame (41.71 ms) arrives just after the second forced refresh has started (2 × 20.83 = 41.67 ms) and must wait out that refresh's minimum frame time. Durations alternate near 37.6 and 45.8 ms. 24.000 fps sits on the edge and may race either way. 25 fps and faster are unaffected. Variable mode can therefore be *worse* than fixed 240 Hz for film until the compositor compensates.
- **Test:** flip trace and CRC stream at 23.976, 24 and 25 fps, in both fixed and variable mode, compared directly.
- **Fix location if confirmed:** Mutter's frame clock presents each content frame as n even flips. n is the smallest integer with `content_interval / n` at or below the panel's maximum frame time less a safety margin. The margin is derived from the measured spread of flip latency (commit to flip-done) in the baselines and stated with its derivation.
  - That gives n = 3 for 23.976 and 24 (13.9 ms), n = 2 for 25, 29.97 and 30, and n = 1 for 50 and above, for any margin up to 0.8 ms.
  - The content interval comes from `wp_commit_timing_v1` targets when a client supplies them. Otherwise it comes from the measured update period of the fullscreen surface, because mpv 0.42 and GTK do not use commit-timing.
  - The maximum frame time comes from the EDID minimum Mutter already holds (`meta_output_info_get_min_refresh_rate`). The hard-coded constant is not used for this.
- **Implementation design** (*added 2026-11-29*). It was read from the deployed source, `51.0-1ubuntu3` plus this repository's series (candidate tree `acc1f840`). Neither the Ubuntu patches nor this repository's series touch the frame clock or the KMS deadline code, so upstream 51.0 has the same logic.
  - **[source]** The VRR deadline logic lives in the KMS thread, not the main-thread frame clock:
    - `meta_kms_crtc_determine_deadline` (`meta-kms-crtc.c`) computes the deadline.
    - The deadline timer in `meta-kms-impl-device.c` calls it.
    - `meta_kms_crtc_set_vrr_presentation_time` keeps `last_presentation_us` and a four-sample ring of presentation intervals.
  - **[source]** The maximum frame time already comes from the EDID minimum. `meta_output_kms` passes `meta_output_info_get_min_refresh_rate` to `meta_kms_crtc_set_min_refresh_rate`, and `MAXIMUM_REFRESH_INTERVAL_US` (1/30 s) caps it.
  - **[source]** The only update the KMS thread raises by itself is a cursor-only update, the `kms_update == NULL` branch. That branch aims at `last vblank + maximum refresh interval`, the same 20.83 ms at which the panel repeats, so it cannot fix the collision.
  - **Design.**
    - Keep the content interval T separately from the presentation ring. That ring would otherwise include the repeats.
    - After each content flip in variable mode with T above the maximum frame time less the margin, re-post the current primary-plane buffer as repeat flips at `last content presentation + k·T/n`, for k = 1 … n−1.
    - A new content update cancels any pending repeat.
    - T is the `wp_commit_timing_v1` target spacing when a client supplies one, and otherwise the measured content update period.
    - The repeats are anchored to hardware presentation times, not to main-thread dispatch.
    - The KMS thread posts them itself, so main-loop timing (one candidate for H7) cannot move them.
  - **Preconditions before any code:**
    - The window-1b discriminator runs, so that H7's source is known: compositor commit, client GPU fence or i915 evasion.
    - A Linux compiler loop for Mutter (section 10 step 5 and `docs/DEVELOPMENT.md` section 3). Neither exists yet.

### H3. Extra flips from the cursor or on-screen display

- **Prediction:** pointer motion or mpv's on-screen controller causes additional flips in variable mode, changing refresh intervals while visible. Source-frame cadence stays right.
- **Test:** flip trace with the pointer still, moving, and with the OSD shown.
- **Fix location:** Mutter (how cursor updates are folded into a variable-mode frame). Record only, unless the owner sees it; the report did not verify Mutter's cursor behaviour.

### H4. The GTK players add main-loop jitter

- **[source]** `gtk4paintablesink` hands each frame to the GTK main context through a bounded channel and invalidates the paintable; the picture is committed on GTK's next frame-clock paint. GTK is driven by `wl_surface` frame callbacks, binds `wp_presentation` at version 1, and uses neither `wp_fifo` nor `wp_commit_timing`. The offload subsurface commits itself.
- **Prediction:** in fixed mode, quantisation as in section 1 plus occasional one-refresh errors when the main loop is busy. In variable mode, jitter equal to main-loop latency.
- **Test:** Showtime and the GtkVideo widget with each fixture; compare with mpv on the same fixture.
- **Fix location if it fails the threshold:** the sink and GTK, by giving each video commit its target time through `wp_commit_timing_v1` so the compositor, not the main loop, decides the instant. That is a larger change; measure before proposing it.

### H5. WebKitGTK video rides the page compositor

- Not verified in any source. **Test first**, same fixtures in the patched WebKitGTK, both for the independent HDR video plane and for the in-page SDR composition (`docs/WEBKIT_NATIVE_HDR.md` describes when each is used).

### H6. Decode or mapping cannot keep up

- A Dolby Vision or 4K title that drops frames is not a cadence problem. Separate it: the frame-index strip shows skipped source frames, and the player counters show drops. Record it and hand it to the owning effort; do not tune sync around it.

## 6. Design rules for any fix

1. **Fix in the owning component.** Compositor facts (variable-rate flag, even repeats) go in Mutter. A player that ignores a correct signal is fixed in that player. No per-player launch options to paper over a compositor gap.
2. **No colour-path changes.** Nothing here may alter targets, descriptions or mapping. Verify with the held-frame comparison (section 8).
3. **Upstreamable shape.** New Mutter patches go in `patches/ubuntu-mutter` and the upstream-facing series, written so they can be submitted; the existing series is current on upstream main and must stay so.
4. **No timers that guess.** A fix uses presentation feedback, commit-timing targets or measured update periods. It does not add a watchdog or a retry.
5. **A Mutter install is a compositor replacement.** It happens only in a coordinated owner-attended window with the rollback packages staged, as the project's operations document requires.

## 7. Windowed playback

**[decision]** Windowed video keeps a fixed refresh. **[source]** Mutter enables VRR only when a fullscreen candidate covers the view exactly, with no effects and unobscured. Driving the whole desktop at one window's rate would make everything else on screen judder.

- Behaviour to document: at 240 Hz the error is bounded by 4.17 ms and follows the table in section 1.
- Requirement: the fixed-mode threshold of section 1 holds windowed for every player. A player that does worse than the best rounding has a scheduling fault to attribute.

## 8. Lifecycle and regression checks

| Case | Check |
|---|---|
| Enter and leave fullscreen | `VRR_ENABLED` 0 → 1 → 0, no page-flip errors in the journal, `monitors.xml` and `DisplayConfig` unchanged afterwards |
| Pause, resume, seek | No stuck repeat cadence after resume; first frame after a seek is not counted against the threshold, the next 100 are |
| Mid-stream rate change | Intervals follow the new rate within one second |
| Player exit and `SIGKILL` | Display returns to its prior state; no VRR left enabled with no fullscreen window |
| Picture unchanged | Paused Dolby Vision and HDR10 frame captured with the pixel sampler, VRR mode on and off: identical |
| Audio sync | mpv `avsync` over a full-length title stays within ±20 ms; for GStreamer players, the tick fixture's audio and flash align within the same bound by the owner's observation. State the measured value. |
| Suspend and resume during playback | Record the result; a failure here belongs with the open suspend/resume acceptance in `docs/STATUS.md` |

## 9. External displays and the NVIDIA route

This is where quantisation is severe: a 60 Hz television shows 24 fps as 3:2 pulldown.

- **[repo, read 2026-11-27]** The internal panel offers only 240 Hz and 60 Hz timings, so it has no 120 Hz or 100 Hz mode. Mode switching is relevant only to external displays.
- **First establish the hardware facts** (read-only): which connector each external port is wired to, which GPU drives it, and what modes and VRR capability a connected display reports. If no external display is available, record criterion 7 as waiting on named hardware and stop here.
- **[decision]** Preference order for an external display:
  1. Variable refresh, if the display and the driving GPU support it. Sections 5 and 6 then apply unchanged.
  2. Otherwise a mode whose refresh is an integer multiple of the content rate (120 Hz for 24, 30 and 60 fps; 100 Hz for 25 and 50 fps; 23.976 or 24 Hz as a last resort).
- **Mode switching design, if case 2 is needed.** No Wayland protocol lets a client change the mode, so this needs a small session service using Mutter's `org.gnome.Mutter.DisplayConfig`:
  - It applies a **temporary** configuration (never persisted to `monitors.xml`) when a client that has asked for it goes fullscreen on that output, and restores the previous configuration when the request ends.
  - A request is tied to the requesting client's D-Bus connection. When the name vanishes, including on a crash, the service restores. That is ownership of a resource, not a playback watchdog.
  - The request carries the content rate; the service chooses the mode. Players ask through one small API (mpv through a script hook in the package, GStreamer players through the sink's negotiated frame rate).
  - HDR and the colour target must be re-read after the switch, since a mode change can change both.
  - Write this as its own section of the design and send it to the coordinating session before building it. It is only worth building if an external display is actually in use.

## 10. Order of work

1. Section 3 facts, read-only.
2. Tooling and fixtures (section 4), with unit tests, developed against a private compositor.
3. Attended window 1: baseline every player, fixed mode and variable mode, fullscreen and windowed, with the flip trace. Produce the receipts.
4. Attribute: confirm or kill H1–H6 from the receipts. Report the attribution to the coordinating session before writing fixes.
5. Fixes in the owning components, each with a regression test where the component has a test suite.
6. Attended window 2: install, repeat the failed measurements and the lifecycle table.
7. External display facts and, if hardware exists, section 9.
8. `docs/FRAME_RATE_MATCHING.md` (this design, updated with results), `README.md` and `docs/STATUS.md`.
9. Review by the coordinating session, fast lane once, merge.

## 11. Report back

- The section 3 facts.
- The baseline receipts and the attribution for each hypothesis, before any fix.
- Anything that contradicts a **[source]** statement in the shipped packages.

## 12. Results (dated)

Sections 1–11 above are the design of record, written by the coordinating
session. Corrections it agreed are marked with their date. Results are added here.

### Corrections adopted 2026-11-27

The frame-rate session sent five points back to the coordinating session, which agreed to all of them. They are now part of sections 1–9:

- **A.** The section 1 beat period.
- **B.** The new H2 mechanism.
- **C.** The even-repeat count rule.
- **D.** The VRR minimum comes from the EDID.
- **E.** The two-part H1 fix and the absence of a 120 Hz mode.

The measurement changes (pipe CRC, Python tracefs, Python tooling, MP4 plus one Matroska case) are also adopted. The section 3 facts moved into section 3.

### Timing model (prediction, not measurement)

`tools/cadence/presentation_cadence.py model` simulates presentation under fixed
refresh, or under VRR where the hardware repeats at the maximum frame time
and a late flip waits out that repeat's minimum frame time. Its predictions,
pending the baselines:

| Source rate | Fixed 240 Hz | VRR 48–240, no repeats | VRR with 3 even repeats |
|---|---|---|---|
| 23.976 | 4.17 ms long hold every 4.17 s | alternating 37.6 / 45.8 ms | even |
| 24 | even | even only with zero commit jitter; 0.2 ms breaks it | even |
| 25 | 9/10-refresh alternation | even | even |
| 29.97, 59.94 | long hold every 4.17 s | even | — |
| 30, 60 | even | even | — |
| 50 | 4/5-refresh alternation | even | — |

With ±1 ms of uniform commit jitter, every rate fails the 1.0 ms
variable-refresh threshold. Even cadence under VRR therefore also needs
clients to target presentation times.

### Measurement tooling (November 27; unit-tested, no player run yet)

- **`tools/cadence/presentation_cadence.py`**
  - `capture` (root, attended) records `intel_crtc_flip_done`, `intel_plane_update_arm`, `drm_vblank_event`, `drm_vblank_event_queued`, `drm_vblank_event_delivered` and `intel_pipe_crc` into a private tracefs instance with the mono clock. It removes the instance on exit or `SIGTERM`. `--crc-crtc N` holds the pipe CRC open for the run.
  - Flip detection: a flip is a `flip_done` where emitted, else each `drm_vblank_event_delivered` with no earlier `drm_vblank_event_queued` of the same (file, crtc, seq), timed by the same-seq `drm_vblank_event` or the delivery timestamp (report `flip_source` "delivered"). `drm_vblank_event` alone is traced on every vblank interrupt and is not a completion. Old traces without delivered events fall back to arm-latched vblanks (`flip_source` "vblank-latched", unreliable under VRR).
  - `calibrate` turns a frame-stepped CRC capture into the 16 pattern CRCs (plus the sync flash). It refuses a cycle that does not repeat, or two patterns with one CRC.
  - `analyze --calibration` decodes every refresh to a pattern index and reports skipped source frames, earlier frames shown again and pictures outside the fixture (for example an OSD), alongside the timing verdict. Without a calibration it reports change-only identity.
  - `model` gives the predictions above.
  - A 3 s run on the ROG with the display off created and removed its instance. That shows only the capture lifecycle.
- **`tools/cadence/parse_wayland_debug.py`** pairs `wp_presentation.feedback` requests with their surface, even when object ids are reused. It records `presented` time, refresh and flags or `discarded`, picks the video surface, and reports the same metrics.
- **`tools/cadence/make_fixtures.py`** builds fixtures:
  - Variants: `standard` (MP4, click and sync flash), `silent`, `matroska` (23.976 only, default 1 ms timestamps) and `rate-change` (23.976 then 59.94, timescale 120000).
  - Source frame n is pattern n mod 16: a flat level and a bar moving with the same period.
  - Encoding is intra-only at constant QP with adaptive quantisation off, because inter prediction made frame n and n+16 decode differently.
  - The 16 pictures are rendered once and looped, because `geq` per pixel is slow.
  - The rate-change file is two segment encodes joined by the concat demuxer, because joining in a filter graph rounded the 59.94 segment onto the 23.976 grid.
  - On the ROG on November 27, `framemd5` of 4 s encodes of each variant read 16 distinct pictures plus the flash, all repeating exactly. Durations read back as 1001/24000 and 3600/90000. The 20 s rate-change file read 240 frames at 5005 then 599 at 2002 (per 120000). Matroska read back 41 ms, as expected.
- **`tools/cadence/mpv_counters.py`** samples mpv's `avsync`, drop, mistimed and delayed-frame counters, `vsync-*`, fps and `playback-time`/`pause` over `--input-ipc-server` once per interval, matching replies by request id and ignoring events. `summarise` skips the first S seconds and paused samples, reports max and p99 of |avsync| and counter deltas, and passes or fails against design section 8's ±20 ms (AC-6). Unit-tested against a fake server only; not yet run on the laptop.
- **`presentation_cadence.py lifecycle`** (AC-4): `snapshot` records `display_snapshot` plus the sha256 and size of `monitors.xml` (missing is recorded). `compare` fails on any change to `VRR_ENABLED` (from the CRTC properties), to a CRTC's `uapi` enable, active, mode name or timing in `i915_display_info` (the panel's 240 Hz and 60 Hz timings share the name) (`ACTIVE` and `MODE_ID` are atomic-only and not returned by the property query; an unreadable `i915_display_info` fails), to `monitors.xml`, or to a connector `vrr_range`, or on any non-empty journal line; it reports whether the free-text display blobs changed without failing on them. Unit-tested only; not yet run on the laptop.
- **`tools/cadence/run-one.sh`** (extended, not yet run on the laptop) takes a `lifecycle snapshot` before the player and after it, compares them with the run's `journal-flip.txt` and saves `lifecycle.json`, printing the verdict on the summary line. With `MPV_IPC=1` it appends `--input-ipc-server` to the player argv and samples `mpv_counters.py` into `mpv-counters.jsonl`. `CAPTURE_ARGS` is passed to `capture` (for example `--crc-crtc 152`). With `EXPECT_VRR=1` it writes `validity.json`, invalid when `vrr_samples` never show `VRR_ENABLED=1` on CRTC 152.
- **`tools/cadence/window-1b.sh`** (not yet run) is the flip-trace phase of the owner-attended window: two H3 runs at 24 fps (on-screen display; pointer moved by the owner), then plurx Player arguments, GtkVideo, Showtime and WebKitGTK at 23.976, 24, 25 and 30 fps, fullscreen and windowed, 45 s each. It refuses to start if any run label already exists, keeps batch 2's Showtime `toggle-fullscreen` call (retried until the window is on the bus), and snapshots the display at its start and end so the whole window is compared.
- **`tools/cadence/window-crc.sh`** (not yet run) is the CRC phase, run last with the owner present because opening the CRC blinks the screen once. It frame-steps a paused fullscreen 24 fps fixture 20 times for `calibrate` (frame 0 carries the sync flash), records a 15 s paused sanity run (one distinct CRC expected), then 60 s CRC runs of plurx Player arguments fullscreen at all four rates and windowed at 23.976.
- **`tools/cadence/make_webkit_page.py`** writes `fixtures/page-RATE.html`: a muted, autoplaying, looping video filling the viewport, whose playback-quality counts are written to `document.title` every second so the `WAYLAND_DEBUG` log shows them in `xdg_toplevel.set_title`.
- **`tools/cadence/summarise_runs.py`** (extended) reports `playback_confirmed` (WebKit: total frames in the page titles increasing; other players: client commit rate within 10% of the source rate), and includes each run's `validity.json` and `lifecycle.json` verdicts.
- **Tests:** `tests/test_presentation_cadence.py`, `tests/test_parse_wayland_debug.py`, `tests/test_generate_cadence_fixtures.py` (43 checks).

### Baselines 2026-11-27, analysed 2026-11-28

- **What ran.** Batch 1: mpv, fullscreen, 60 s. Batch 2: mpv diagnostics, plurx Player arguments, GtkVideo, Showtime and WebKitGTK at 23.976, 25 and 30 fps, fullscreen and windowed.
  - HDR10 fixtures, with the panel in its variable mode, so fullscreen meant VRR on and windowed meant fixed 240 Hz.
  - No CRC was captured. The sanitized receipt is [frame-rate-baseline-20261128.json](../evidence/frame-rate-baseline-20261128.json).
- **Instrument fault.** [source, `drm_vblank.c`] `drm_vblank_event` is traced once per vblank interrupt, not per page-flip completion.
  - Under VRR it can precede its arm, and some flips have none. Flip-level verdicts from these traces are therefore unreliable under VRR.
  - `capture` now records `drm_vblank_event_delivered` and `drm_vblank_event_queued`. `analyze` labels each report's `flip_source`.
  - Plane arms and client commits are unaffected.
- **H1: not observed.** mpv 0.42 commits evenly at the source rate in every mode (interval sd 0.10–0.18 ms). There are no 240 Hz grid steps.
- **H2: confirmed at the hardware level.** At 23.976 fps under VRR, a frame arriving 44 µs after a forced repeat began was held until that refresh's 4.17 ms minimum ended, giving a 45.84 ms interval. How often this happens is not yet measured.
- **H7 (new): 1.7–2.7 ms (sd) of jitter between the client's commit and the primary-plane arm under VRR.**
  - Every mpv frame is armed exactly once.
  - At 30 fps, flips follow arms within 0.3 ms, so this jitter is the presented cadence: only 35% of intervals are within 1.0 ms.
  - *Corrected 2026-11-29:* the arms are emitted from the i915 commit worker (kworker), after it waits for the client buffer's fence. The jitter is therefore not yet attributable to Mutter. It could equally be:
    - the client's GPU render;
    - i915 vblank evasion.
  - The capture now records Mutter's atomic ioctls and `intel_pipe_update_*`, and window-1b adds mpv `wlshm` and `dmabuf-wayland` runs, which have no client GPU render. These separate the three. The fix location follows from that result.
- **H4: confirmed.** GtkVideo and Showtime commit with 6–10 ms sd.
- **H5: indicated, but the WebKit runs did not confirm playback.**
- **H3: one run toggled VRR three times.**
- **Fixed refresh, windowed mpv at 23.976.** About 20% of intervals are one refresh off, against one in 100 for the best rounding. It is not yet attributed between mpv and Mutter.

### Discriminating flip pass 2026-11-30 (partial)

- **What ran.** window-1b from commit `b777fbf8`, flip source `delivered`, unattended with the session unlocked and a pass-scoped idle inhibitor. The heavy and Android CI runners were stopped; general CI ran, and each run recorded its host load (CPU pressure `some` avg10 at most 12).
  - It stopped after 11 runs, at 01:31 UTC, on its own 2 GiB memory limit, during `gtkvideo-fs-24000-1001`. That run is invalid.
  - The ten completed runs are valid: VRR engaged, no page-flip errors, lifecycle unchanged. They are `h3-osd-fs-24`, the eight mpv `wlshm` and `dmabuf-wayland` discriminators at 23.976, 24, 25 and 30 fps, and `plurxargs-fs-24000-1001`.
  - The pointer case was skipped (unattended). GtkVideo, Showtime, WebKit and all windowed cases are still to run, with a larger memory limit.
- **[measured] H2 confirmed and dominant at 23.976 and 24 fps.** Presented holds, middle 80% of each run (about 900 frames):
  - **23.976 and 24 fps, in every path** (mpv with Plurx Player's arguments, `dmabuf-wayland`, and `wlshm`, which has no client GPU render):
    - about 38% of holds are 35.5–39.5 ms (≈37.6);
    - about 38% are 43.5–47 ms (≈45.8);
    - only 21–25% are within 2 ms of 41.7.
  - **25 fps:** 82% within 39.5–43.5 ms and 18% at 35.5–39.5 ms (dmabuf).
  - **30 fps:** 96% within 32.5–35.5 ms.
- **[measured] H7 attributed to Mutter, at 0.5–1.1 ms sd (smaller than the batch-2 estimate).**
  - Client `wl_surface.commit` intervals: sd 0.03–0.09 ms.
  - Mutter's atomic-ioctl intervals (all from its `KMS thread`): sd 0.46–1.09 ms.
  - Primary-plane arm intervals: sd 0.57–1.20 ms.
  - Ioctl-to-arm latency: p95 1.5–1.85 ms, steady.
  - i915 vblank-evasion wait: at most 16 µs. *Withdrawn 2026-12-02:* those `intel_pipe_update_*` events came only from the fixed-refresh seconds before and after playback. While VRR is on, PSR is off and i915 programs the planes through the DSB, which traces no pipe update, so the analyzer had matched every arm to a stale event. Evasion during playback is unmeasured.
  - The jitter is therefore added between the client's commit and Mutter's KMS commit, where the ioctl intervals jitter. It is not the client GPU, because `wlshm`, with no client render, shows the same.
  - The composited `wlshm` path jitters more (arm sd 0.8–1.2 ms) than `dmabuf-wayland` (0.57–0.69 ms).
  - Batch 2's 1.7–2.7 ms arm sd was recorded with unknown CI load. It is superseded for magnitude, not for direction.
- **Consequence.** H2 is the main error at film rates. The H2 series anchors its repeats to hardware presentation times, so H7 does not change it. H7 is a separate, smaller fix in Mutter's commit dispatch.
- **Instrument note.** `flip_done` is never emitted on this kernel. `delivered` is the flip source.

### December 2 — attended vrrrepeat1 window

**Install.** The H2 series was installed as `+vrrrepeat1` with the owner present, then rolled back to nativehdr17. The owner reported the desktop normal both times. The lifecycle compares passed (mode, refresh, VRR, monitors.xml), and no compositor crash was found.

**Measured.** Per-source-frame holds, fullscreen mpv dmabuf, before → after:

| Rate | Held at 37.6/45.8 ms | Within 1 ms of the period |
|---|---|---|
| 24 fps | 73% → 12% | 23% → 43% |
| 23.976 fps | 76% → 14% | 21% → 35% |
| 25 fps | — | 92% → 49% |
| 30 fps | — | 97% → 14% |

**Corrected rule.** The repeat rule in section 5 (H2, correction C) was wrong for 25–30 fps. Repeats there create the collision that the content alone avoids. Repeats are needed only when content becomes due within one minimum refresh plus a margin after one of the panel's own repeats begins, or within the margin before one. On this panel that is 23.976 and 24 fps; every other rate gets one flip. Revision 2 of the series implements this. It was built and unit-tested on a fleet build host on 2026-12-03 (below) and is not yet installed.

**CRC.** Per-refresh CRC is unavailable on this laptop. The tool's path used the CRTC object ID instead of the index, and, independently, Secure Boot lockdown denies the CRC node to root ("debugfs access is restricted"). Content identity needs another method.

**Revision 2 built (2026-12-03 00:01 UTC).** The fleet controller built `2cc0700` on a fleet build host in the pinned Ubuntu image: 4003/4003 build steps, and the four Meson suites (kms-utils, frame-clock, frame-clock-passive, frame-clock-timeline) passed. It produced nine packages at `51.0-1ubuntu3+nativehdr17+vrrrepeat2`. The archive and every package checksum were verified independently. Nothing has been installed.

**Where the 24 fps content-after-repeat delay is (analysis of the same traces).**

- [measured] The kernel never waited for the preceding repeat. In 2,605 arms at 24 fps and 2,600 at 23.976 fps, no flip completed between Mutter's atomic ioctl and the arm. The dependency on the previous commit is not the delay.
- [measured] Repeat commits are slow too. Repeats reuse a buffer whose fence signalled long before, yet their ioctl-to-arm time is also about 2.3 ms. Arms after a gap of 16 ms or more take 3.05 ms median, against 1.64 ms after shorter gaps. The baseline's single content arm per frame took 1.19 ms. A wait on the new frame's decode fence cannot explain this alone. The delay is in the start of i915's commit worker or in work inside the commit that grows with idle time.
- [measured, source] Under VRR, i915 commits through the DSB. No `intel_pipe_update_*` events appear during playback, only in the fixed-refresh seconds around it, because PSR is off while VRR is on. The arm tracepoint then marks the DSB being written, not the hardware arm. The earlier evasion figure is withdrawn (section above).
- Next capture: `capture` also records `dma_fence_signaled` and i915's commit work item being queued and started (`workqueue_*`, unfiltered and matched by the name `intel_atomic_commit_work`; a symbol filter resolved to xe's copy of that function on lab5 and recorded nothing). `analyze` reports `commit_work` (ioctl → queued → started → pipe update) and `arm_gate` (whether a fence signal or a flip completion released each arm). Together these separate worker scheduling, fence waits and in-commit work at the next attended window.

### December 3 — stock captures before the vrrrepeat2 install

- **What ran.** The owner approved the install, keeping it if it passed. Three stock captures (nativehdr17) ran with the `2dfd653` tools. The window then closed at the fleet controller's own logout cutoff before the owner saw the request. Nothing was installed.
- **[measured] Stock commits are slow on this boot.** Median ioctl-to-arm at 24 fps is 2.90 ms (p95 4.92), against 1.19 ms on Nov 30 with the same packages. 23.976 fps: 2.60 ms. Windowed 24 fps: 3.49 ms. The display state is identical; the laptop was rebooted between the two (kernel `7.3.0-nativehdr3` now). The Dec 2 comparison of vrrrepeat1 against Nov 30 therefore crossed a boot, so its "slower after repeats" result is not attributable to the series.
- **[measured] Not a fence wait.** The decoder's i915 fences signal before Mutter's ioctl; a fence signalled between ioctl and arm in 5 of about 915 commits.
- **Instrument.** The workqueue filter resolved to xe's `intel_atomic_commit_work` and recorded nothing. The events are now unfiltered.


### December 3 — vrrrepeat2 window, unattended

**[measured]** At the owner's direction, the fleet controller ran this window without him at the laptop:

1. A normal logout reached the verified greeter.
2. vrrrepeat2 was installed.
3. A one-shot GDM autologin signed him back in. The autologin was removed straight after, and the persistent configuration stayed byte-identical.
4. An automated desktop lifecycle check passed.

Three same-boot stock runs and nine vrrrepeat2 runs were captured. Holds are per source frame, from presentation feedback, with the first 6 s and the last 3 s skipped:

| dmabuf, fullscreen | stock (same boot) | vrrrepeat2 |
|---|---|---|
| 24, within 1 ms / collision | 14.7% / 53.9% | 35.3% / 12.6% |
| 23.976 | 12.2% / 54.1% | 34.5% / 12.3% |
| 25 | (Nov 30: 91.9% / 1.1%) | 34.8% / 20.1% |
| 30 | (Nov 30: 97.0% / 0.1%) | 37.5% / 5.4% |
| windowed 24 | 0.1% / 19.3% | 0.3% / 22.8% |

The criterion for 25 and 30 fps failed, so the build was rolled back. Stock was restored, the session locked, and the pin and autologin removed.

**Cause for 25 fps:**
- 25 fps still got three flips per content frame.
- Patch 0004 used the CRTC's measured flip evasion as the collision margin.
- With commits of about 3 ms on this boot, that margin of about 4 ms narrows the repeat-free band to about 8.2–16.8 ms after a panel repeat.
- 25 Hz content arrives 19.2 ms after one, outside that band, so it gets repeats.
- The flips are already committed that far ahead, so the evasion was counted twice.

**Revision 3:** the margin is the vblank period plus a fixed 800 µs guard. Only 23.976 and 24 Hz collide on this panel.

**30 fps:** there were no repeats, yet only 37.5% of holds were within 1 ms. There is no same-boot stock 30 fps run, and stock 24 on this boot is itself below its Nov 30 figure. The next window therefore records stock 25 and 30 before installing.

### Coordinated windows for the vrrrepeat series (owner decision, 2026-12-03)

The owner approved standing unattended installs of each vrrrepeat revision on this branch, in chat and recorded as effort ask A-27FE47F4. For this series, this approval defines a coordinated window. Its bounds:

- Agents do the logout and sign-in: a normal logout at the verified greeter, and a one-shot autologin that is removed straight after.
- Stock is measured on the same boot first, including 25 and 30 fps.
- The keep criteria are fixed before each window.
- Any failure triggers an automatic rollback, and the stock packages stay recoverable.
- No logout happens while the owner is actively using the session.
- The approval ends when the series merges or is dropped.

### December 3–4 — framebuffer reuse and the 3 ms guard (vrrrepeat5 and 7, unattended)

**A measured contributor on the degraded boots.** Scheduler stack traces of the KMS thread, captured with the 075cf91 tools, show where each atomic commit waits:

- **[measured]** Each commit sleeps about 1.1 ms (median) in `guc_send_invalidate_tlb ← gen8_ggtt_insert_entries ← i915_dpt_pin_to_ggtt ← intel_plane_pin_fb`.
- **[measured]** Mutter created a framebuffer once per commit: ADDFB2 and CLOSEFB counts equal the commit count.
- On Meteor Lake each new framebuffer binds a new display page table into the GGTT, and that bind waits for a GuC TLB invalidation. The wait is longer while the GuC also serves media work.
- Wake-to-run latency was about 3 µs, which rules out CPU contention.
- **Not shown:** that this wait explains the gap between November 30 (92–97% within 1 ms at 25 and 30 fps) and the later boots. Stock Mutter creates a framebuffer per commit on every boot, November 30 included. With the wait removed, no rate rises above about 54%. That difference remains unexplained.

**Fix (patch 0000):** keep one framebuffer per gbm_bo.
- This covers both the onscreen's swap chain and DMA-BUF scanout.
- A swap-chain framebuffer is dropped as soon as its gbm_bo is destroyed.

**vrrrepeat5 (ddfb859), same-boot stock baseline.** All fixed criteria passed:
- ADDFB2 ran once per capture.
- The commit ioctl's median sleep fell from 1.1 ms to 0.04 ms.
- The GuC stack is gone.

**Two causes remained in v5:**
- 25 fps met the panel's second forced repeat: 13.6% of holds were longer than 44.8 ms.
- Presentation spread about ±2 ms (p99 +3 ms), while the client's commits were even to ±0.3 ms. The KMS commit waits for the composition to render, so render-time variance becomes presentation-time variance under VRR.

**Revision 7 (e1f4ce4).** The collision guard is 3 ms, sized from that p99:
- 25 Hz gets three flips and 50 Hz two.
- Revision 6 (the gbm_bo lifetime fix alone) was built but not measured.

Measured holds for dmabuf fullscreen (Dec 4; stock from the same boot):

| Rate | Stock ≤1 ms / ≤2 ms | v7 ≤1 ms / ≤2 ms | Stock / v7 collision band | Stock / v7 held > period + 12% |
|---|---|---|---|---|
| 23.976 | 12.8 / 26.4 | 49.7 / 83.1 | 53.8 / 3.4 | 1.2 / 0.8 |
| 24 | 16.7 / 26.6 | 47.2 / 78.4 | 55.0 / 5.7 | 0.3 / 0.2 |
| 25 | 36.1 / 57.2 | 49.7 / 82.9 | 35.7 / 16.4 | 18.3 / 0.4 |
| 30 | 42.4 / 74.0 | 54.4 / 85.8 | 4.4 / 1.5 | 2.1 / 0.6 |
| 50 | 30.2 / 41.1 | 51.4 / 81.7 | – | 28.4 / 5.5 |
| 59.94 | 44.9 / 73.2 | 43.0 / 72.2 | – | 13.0 / 13.5 |
| 60 | 45.4 / 74.7 | 47.6 / 75.9 | – | 12.5 / 11.5 |
| windowed 24 | 0.1 / 0.1 | 0.0 / 0.0 | 22.2 / 2.9 | 50.4 / 50.8 |

- **Plurx (`plurxargs`), fullscreen:** within 1 ms was 27–33% at every rate. The collision band read 4.0–6.2% at film rates and 12.6% at 25 fps, against v5's 17.2%.
- **Errors:** none. All 12 cases ran with no page-flip error and no lifecycle failure.
- **Restore:** stock was restored and relocked afterwards.

**Against the owner's four criteria, v7 passes:**
- Film collision is at most 15%.
- 25 and 30 fps are at least stock minus 5 points.
- Windowed is no worse.
- There were no errors.

**The extra gate the coordinator added for this window was missed.** That gate was 25 fps collision ≤ 15%, and the result was 16.4%.

- At a 40 ms period, the collision band (36.6–38.6 ms) holds ordinary early jitter from the ±2 ms compositor spread.
- The panel-repeat signature at 25 fps is a hold of about 46 ms. Holds longer than period + 12% fell from 13.6% (v5) and 18.3% (stock) to 0.4%.
- The miss is recorded as a miss, not redefined as a pass.
- **[measured, post hoc]** In v7 the band is symmetric around the period: 16.1% at 36.6–38.6 ms against 15.8% in the mirror band at 41.4–43.4 ms. Stock (17.4% against 2.9%) and v5 (12.7% against 3.9%) were lopsided. Their holds stopped at 42 ms and jumped to 46 ms, where the panel's repeat cuts in. In v7, holds fill 42–44 ms.
- This supports the jitter reading, but it is exploratory, not an acceptance result.
- **Metric for later windows (pre-registered).** For non-film rates the repeat metric is "held > period + 12%", with a limit of ≤ 2%. Only a future window can grant the claim that 25 fps no longer collides; until then it remains an open evidence limit.

**vrrrepeat8 smoke (Dec 4, unattended; held-out acceptance).** Revision 8 (`1cd6d16`) holds the review fixes; its cadence logic is unchanged. FFmpeg on the laptop had moved to `+rogdv4.3`, so stock was captured fresh on the same stack first. The four gates were fixed before the window. Holds were scored with the same 6 s / 3 s trim.

| dmabuf, fullscreen | Stock ≤1 ms | v8 ≤1 ms | Stock / v8 collision band | Stock / v8 held > period + 12% |
|---|---|---|---|---|
| 24 | 12.6% | 49.1% | 52.2 / 4.0% | 0.9 / 0.8% |
| 25 | 35.6% | 52.2% | 33.9 / 16.1% | 19.3 / 0.11% |

- All four gates passed: within 1 ms at least stock minus 5 points at 24 and 25; collision at most 15% at 24; at most 2% held over period + 12% at 25; and no errors.
- The 25 fps result is the pre-registered metric's first held-out test. It grants the claim that **25 fps content no longer collides with the panel's forced repeats** on this laptop. The v7 collision-band miss stays recorded as a miss.
- The controller's own analysis of the same archive gives 49.84/52.30% within 1 ms and 0.20% held long at 25 fps. The small differences come from the trim.
- Stock was restored and the seat relocked afterwards.

**Evidence limits.**
- Each rate was measured once per build, on one boot.
- Nothing has exercised a monitor reconfiguration while a repeat buffer is held. The revision 8 fix (flush on discard) rests on a source trace of every onscreen dispose path. No ASan or valgrind run covers it: vkms is believed not to expose `vrr_capable`, which is unverified. A display blank and unblank during 24 fps playback is a candidate for a later window, if the owner approves it.

**Not yet achieved.**
- No rate reaches the November 30 single-run level of about 92–97% within 1 ms.
- At 59.94 and 60 fps, 11.5–13.5% of frames are still held longer than period + 12%. The series leaves that unchanged from stock.
- Plurx fullscreen is only 27–33% within 1 ms at every rate. The residual is the ±2 ms compositor render-latency spread. The next hypothesis: present at a fixed target latency after the client's commit, so that render variance does not reach the panel. Mutter 51 has wp_commit_timing and a target presentation time in its frame clock. Windowed playback is unchanged and is out of this series' scope.


### December 4 — render jitter: stage decomposition and vrrrepeat9

**Stock decomposition [measured, Lab5, FFmpeg +rogdv4.4, tool 576c4c8].** The client commit times come from mpv's Wayland log, aligned with the trace clock through the recorded clock offset. The tool's own matcher found few frames, because gnome-shell's wakeups are logged by `<idle>` on the target CPU; fixed in 62b9981 with `sched_waking`. Per frame, p5 / p50 / p95 in ms, at 30 fps (25 and 60 alike):

| Stage | Stock | vrrrepeat9 (same boot) |
|---|---|---|
| client commit → shell execbuffer | 0.65 / 0.99 / 1.65 | 0.51 / 0.68 / 1.12 |
| execbuffer → render fence (GPU composite) | 3.53 / 5.42 / 7.36 | 2.89 / 3.88 / 5.60 |
| render fence → atomic ioctl | 0.07 / 0.14 / 0.51 | 0.07 / 0.12 / 0.48 |
| ioctl → commit_work (synchronous, framebuffer bind) | 0.88 / 1.99 / 3.10 | 0.08 / 0.10 / 0.45 |
| commit_work → arm | 0.35 / 1.51 / 2.61 | 0.71 / 1.45 / 2.25 |
| client commit → arm | 6.78 / 10.24 / 13.54 | 5.06 / 6.49 / 8.38 |

**vrrrepeat9 [measured, same boot, 24/25/30/60 fps; pre-registered gates in the window request].** It adds patch 0006, which holds steady VRR content to a phase-locked target slot after its render fence.
- **G1 missed.** Within 1 ms at 25 fps was 50.9% (stock 27.3%) and at 30 fps 53.4% (stock 28.5%). Both gained more than 20 points but missed the absolute 65%.
- **G3 missed at 60 fps.** Holds over period + 12% were 7.8% (limit 2%, stock 14.7%); 25 and 30 fps passed at 0.08% and 0.46%.
- **G2, G4 and G5 passed.** At 24 fps the collision band was 5.0% and 47.9% of holds were within 1 ms. At 60 fps, 56.1% were within 1 ms (stock 41.8%). There were no compositor errors. Stock was restored.
- **The lock never engaged.** The commit still follows the render fence by 0.12 ms, so no frame was held. The gains over stock come from 0000 and 0005.
- **The controller itself works.** Replayed offline on the recorded ready times, it locks within 8 frames, with targets 33.33 ms ±0.12 ms apart. The fault is in how the KMS thread reaches it. A uprobe-only diagnostic window on the same packages was requested to find it.
- **Evidence limit.** The rate-dependent GPU composite time dropped on v9 (p50 5.4 → 3.9 ms) for a reason not yet established.

**Why vrrrepeat9's lock never held a frame [measured, two probe-only 30 fps runs on v9].** User-space probes on the exported lock function and on libdrm `drmWaitVBlank`, plus KMS-thread syscalls, showed the sequence on every frame:
- the lock assigned a target (1,188 of 1,196 calls), 2.1 / 3.9 / 16.5 ms (p5 / p50 / p95) after the update became ready;
- `drmWaitVBlank` returned 0 (all 1,288 calls);
- `timerfd_settime` armed the deadline timer;
- the atomic commit followed about 30 µs later in the same wake.

`meta_kms_crtc_determine_deadline()`'s VRR path applies a target only beyond its estimate of one refresh after the last vertical blank. Otherwise an update with no cursor motion is posted as soon as possible. That estimate lay at or beyond every target. Revision 10 adds 0007, which honours a target whose deadline is still ahead; the kernel already keeps a flip from cutting short the refresh in progress.

**vrrrepeat10 [measured, same boot, FFmpeg +rogdv4.4, tool 62b9981; the G1–G5 gates were pre-registered for v9 and reused unchanged]. All gates passed:**

| Rate | Within 1 ms, stock → v10 | Other gate |
|---|---|---|
| 24 fps | 12.8% → 79.2% | collision band 0.08% |
| 25 fps | 28.7% → 85.1% | held > period + 12%: 0.55% |
| 30 fps | 39.1% → 89.6% | held > period + 12%: 0.07% |
| 60 fps | 42.5% → 88.3% | held > period + 12%: 0.56% |

- **Errors:** the scoped journal and lifecycle checks were clean. Stock packages and GDM were restored.
- **The hold engages.** At 30 fps the commit now follows the render fence by 0.91 / 3.27 / 7.67 ms (stock 0.07 / 0.10 / 0.46), and 100% of v10 frames lead by at least 0.5 ms (stock 1.3%). The previous-vblank-to-arm interval narrowed from 29.8–36.6 to 31.8–34.2 ms (p5–p95).
- **Cost:** the median client-commit-to-arm latency rose by 0.6 / 0.5 / 2.4 / 2.7 ms (24 / 25 / 30 / 60 fps). At 30 fps the p95 is 15.9 ms against 10.6 ms on stock.
- **Evidence limits:**
  - one run per rate on one boot;
  - CPU pressure peaked at 25% during the v10 30 fps case (stock 2%), with no cause established;
  - the tool's own compositor-path matcher still pairs few execbuffers, so the stage numbers above come from mpv's Wayland log;
  - Plurx and windowed playback were not re-measured.

**Revision 11: adversarial-review fixes [measured, same boot, FFmpeg +rogdv4.4, tool 62b9981; G1–G5 unchanged].** An independent review of v10 found five defects:
- an update off the cadence that merged into a held update inherited its slot. That dropped a frame or delayed it by one interval, and a 25 to 60 Hz change could freeze for about 80 ms;
- any steady fullscreen VRR client could lock, games included;
- 0007 changed the deadline rule for client commit-timing targets too;
- an unlock left a pending synthesized target;
- there was no atomic or monotonic-clock gate.

Revision 11 fixes them:
- the lock reads frame-clock dispatch times and locks only when 8 consecutive intervals stay within 1 ms. [inferred] Dispatch follows the client's commits, which were even to about ±0.3 ms. Dispatch can wait for the previous presentation, though, and a hold delays that presentation;
- outliers are posted at once and release any held slot;
- the deadline override applies only to the lock's own slots, and `meta_kms_crtc_determine_deadline()` is stock again;
- unlocks clear synthesized targets;
- the lock requires the atomic path, a monotonic clock and an update without CRTC property changes.

All gates passed:

| Rate | Within 1 ms, stock → v11 | Other gate |
|---|---|---|
| 24 fps | 12.1% → 83.1% | collision band 0.66% |
| 25 fps | 35.6% → 84.7% | held > period + 12%: 0.31% |
| 30 fps | 45.1% → 92.6% | held > period + 12%: 0% |
| 60 fps | 43.9% → 88.4% | held > period + 12%: 0.62% |

- **Errors:** the per-rate and candidate-window journals were clean. Stock packages and GDM were restored, and the seat was relocked.
- **The hold engages.** At 30 fps the previous i915 fence led the atomic ioctl by at least 0.5 ms for 1530 of 1534 frames (stock 18 of 1530), with a median lead of 4.65 ms (stock 0.09).
- **Cost:** the median client-commit-to-arm latency rose by 2.6 / 3.7 / 4.3 / 4.5 ms at 24 / 25 / 30 / 60 fps, against 0.6–2.7 ms for v10. [inferred, not separately measured] Slots are now phased from the client's commit times, so the grid likely sits behind the slowest composite in the window. That would be the latency the lock trades for an even cadence. The review of v11 found that the first locked slot can add up to one interval more (revision 12).
- **CPU pressure:** the peak "some" values were 2.2–2.7% on both stock and v11. The 25% seen during v10 did not recur.
- **Evidence limits:**
  - one run per rate on one boot;
  - MUTTER_DEBUG was off, so the outlier and push-out counts were not collected;
  - cursor-only updates merged into a held update still wait up to that slot's slack;
  - pull-in can move a slot closer to a pending repeat;
  - steady non-video content could still lock;
  - the review of v11 left two medium defects for revision 12: a held frame dropped when the next one is ready before its slot, and up to one interval of extra latency after locking. See the [series README](../wip/mutter-vrr-repeat/README.md);
  - Plurx and windowed playback were not re-measured.

**Revision 13: the slot grid follows the content phase [measured, same boot, installed FFmpeg +rogdv4.5 for both stock and candidate, tool 62b9981].**
- **Cause.** The v12 30 fps tail came from the grid integrating a biased interval estimate at start-up; see the resolution above.
- **Fix.** v13 keeps the slot's intended offset from the content time and steers each slot a quarter of the way to it. A steady estimate error now leaves a fixed offset of 3× the error instead of growing.
- **Gates.** G1–G5 passed, and so did G6, pre-registered for v13: candidate arrival-to-arm p95 at most same-boot stock + 5 ms at every rate.

| Rate | Within 1 ms, stock → v13 | Commit-to-arm p95, stock → v13 (ms) |
|---|---|---|
| 24 fps | 13.9% → 80.9% | 9.8 → 12.9 |
| 25 fps | 33.5% → 84.4% | 9.8 → 11.9 |
| 30 fps | 42.9% → 89.7% | 9.3 → 13.0 (v12: 27.4) |
| 60 fps | 42.7% → 85.7% | 8.8 → 11.6 |

- **The start-up ramp is gone.** At 30 fps commit-to-arm stays near 11–12 ms from lock onwards; on v12 it rose to about 31 ms.
- **Steady-state cost at 30 fps.** Commit-to-arm runs about 3 ms above v12, but the hold is unchanged (fence to ioctl median 4.5 ms on both). The difference lies in the GPU composite, 6.2 against 3.9 ms on v12 and on the same-boot stock. That stage is outside the changed code, and the cause is not established.
- **CPU pressure.** The "some" peaks were irregular: stock 1.9 / 41.8 / 54.8 / 27.1% and v13 22.0 / 1.9 / 2.1 / 2.2% at 24 / 25 / 30 / 60 fps, with "full" at zero throughout. They do not track the build under test, and no cause was established.
- **Evidence limits:**
  - the decoder changed between the v12 and v13 runs, so absolute numbers compare only within a same-boot pair;
  - the planned 30 fps probe case did not run (launcher path error), so the phase was verified only from timing;
  - one run per rate.

**v13 quiet-host replication [measured, same boot, installed +rogdv4.5, tool 62b9981].** This run checked whether the slower 24 and 30 fps composite came from v13 or from load.
- **Pre-registered quiet condition:** each case started below load average 4 (2.7–3.1 at admission). No localsearch, rustc, cargo or git process exceeded 10% CPU, averaged over the preceding 30 s. The condition was a window average: in both 24 fps cases, localsearch ran at about 100% CPU for the first 3 s of that window (window averages 8.1% and 6.8%).
- **Gates:** every gate evaluated per rate passed again. At 24 fps that is G2, G5 and G6; at 30 fps, G1, G3, G5 and G6. G4 (60 fps) was not evaluated.
- **Composite [measured]:** with all frames matched by commit, the GPU composite equals the same-boot stock. Medians are 3.68 against 3.56 ms at 24 fps, and 3.83 against 3.69 ms at 30 fps. It did not recur. [inferred] The earlier difference coincided with background work: the indexer, a compiler and git, at load average 7–17, from the first v13 archive's host-load samples and scheduler trace. CPU pressure peaks in that run did not track the build either, so this is a correlation, not a demonstrated cause.
- **Cost of the hold:** v13 commit-to-arm medians are 10.9 ms at 24 fps (stock 7.5) and 10.9 ms at 30 fps (stock 7.0), with p95 of 11.9 and 12.8 ms. The difference is the hold itself (fence to ioctl median 5.0 and 4.5 ms).
- **Private probe of `meta_vrr_cadence_lock_assign()` [measured, one 30 fps run]:**
  - 1,795 calls: 10 while measuring, one lock at 0.33 s, then 1,776 slotted updates and 8 outliers, with no re-lock.
  - Each target lies within −0.21 / +0.24 ms (p5 / p95) of content time + phase.
  - Slack (target minus earliest target) is 1.7 / 3.3 / 6.4 ms (p5 / p50 / p95), with a maximum of 8.0 ms. The cap at 30 fps is about 31 ms, from the lock's design.
  - The 5 s median slack peaked at 6.2 ms around 10–15 s, then pulled back to about 3 ms. There is no start-up ramp.

**Revision 12: fixes for the review of v11 [measured, same boot, FFmpeg +rogdv4.4, tool 62b9981; G1–G5 unchanged].** Revision 12 fixes the two medium defects of v11:
- a new content update releases the previous update's hold before it gets its own slot, and slots lie less than one interval ahead. The independent review of v12 found that this only mitigates the dropped frame. The merge still replaces a held frame whose successor is ready before it posts, and the cap leaves about 0.5–1.5 ms against the render-time spread;
- the lock step uses a robust, capped lead, and pull-in starts from the actual slack.

It also releases targets on reset, keeps the ready time when cursor-only updates merge, and adds unit cases (see the [series README](../wip/mutter-vrr-repeat/README.md)).

All gates passed:

| Rate | Within 1 ms, stock → v12 | Other gate |
|---|---|---|
| 24 fps | 13.3% → 80.3% | collision band 0.74% |
| 25 fps | 33.7% → 87.1% | held > period + 12%: 0.08% |
| 30 fps | 43.4% → 92.8% | held > period + 12%: 0.26% |
| 60 fps | 45.1% → 88.2% | held > period + 12%: 0.29% |

- **Client commit to arm, stock → v12, median / p95 (ms):**

  | Rate | Median | p95 |
  |---|---|---|
  | 24 fps | 7.5 → 10.0 | 10.2 → 12.3 |
  | 25 fps | 6.2 → 9.7 | 8.5 → 11.6 |
  | 30 fps | 5.9 → 9.7 | 8.4 → 27.4 |
  | 60 fps | 5.4 → 9.8 | 8.3 → 11.6 |

  - Every median increase (+2.5 / +3.5 / +3.7 / +4.4 ms) is below v11's.
  - The 30 fps p95 means more than 5% of frames are armed about one interval later than the rest, while their presentation stays even. The cause is not yet established. [hypotheses, from the review, ranked]
    1. At 30 fps there are no software repeats, and the slack cap is about 31 ms. An update that is ready early may be held for most of an interval, with no repeat ioctl to shorten the analyzer's matching window. At 24/25 fps, repeats shorten that window; at 60 fps the cap is 14.7 ms.
    2. The frame clock waits for the held frame to present.
    3. Re-phase or push-out cycles: unlikely, since only 0.26% of holds exceed period + 12%.

    A 30 fps run with `MUTTER_DEBUG=kms-deadline`, with commits matched to arms by buffer, would discriminate between them.

  **Resolved [measured in the sealed v12 archive]; none of the hypotheses above.** The tail is a start-up ramp: the slot grid integrates a biased interval estimate. See revision 13 in the [series README](../wip/mutter-vrr-repeat/README.md).
  - Commit-to-arm rises from about 6 to about 31 ms between 0.7 and 2.4 s, and pulls back in at about 5.5 s.
  - 60 fps ramps the same way, capped at 14 ms.
  - Client commit intervals match stock throughout.
  - Steady-state commit-to-arm p95 is 12.5 ms at every rate.
- **Start-up.** The first install attempt stopped before playback. About 2.2 s after the session started, DisplayConfig returned no connectors, and the journal recorded "Failed to create KMS output: No modes available" twice. Stock and GDM were restored. The single retry, with the same package bytes and a bounded wait, found eDP at 3.2 s. The same-boot stock session had eDP by 3.8 s, an upper bound. One occurrence; the cause is not established. [review, code only] Nothing in the series runs before outputs exist. The error comes from a connector the kernel probed with no modes, which suggests a probe race at session hand-off.
- **Errors and pressure:** the per-case and candidate-window journals were clean. CPU pressure ("some") peaked at 1.7–2.3% for both stock and v12.
- **Evidence limits:** one run per rate; MUTTER_DEBUG off; the impl-device fixes are compiled and measured only as part of the package, without unit tests; Plurx and windowed playback were not re-measured.

### December 5 — pre-registered player matrix for v13 (decision, before any run)

**[decision]** Mutter is frozen at revision 13 (vrrrepeat13). No revision 14 is built unless this matrix shows a compositor-side failure (attribution below). Every earlier window measured fullscreen mpv only. This one window measures every player the tooling can drive and either meets the effort's outcome for them or names exactly what is left. An adversarial review of the first draft found gates the tooling could not compute and gates looser than G1–G6; this version replaces it.

**Matrix.** `tools/cadence/window-1b.sh`, run in two separate deployment directories, one for stock Mutter and one for vrrrepeat13. Both run in the same boot, with the same installed decoder packages, fixtures and tool. The script refuses to reuse a directory, so each pass has its own runs and logs.
- **Settings:** `RATES="24000-1001 24 25 30000-1001 30 50 60000-1001 60" FS_SECS=90 SECS=45 H7_VOS=dmabuf`.
- **Cells:**

| Class | Cells | Modes, length |
|---|---|---|
| Project | the Plurx launcher's mpv arguments and script (a proxy, not the Plurx application), GTK video, Showtime, WebKit MiniBrowser | fullscreen 90 s, windowed 45 s |
| Diagnostic | mpv `dmabuf-wayland`; the on-screen-display run | fullscreen 45 s |

- That gives 73 runs per pass, about 1.6 h, so about 3.3 h for both passes plus installs.
- **Fixtures:** HDR10 1920×1080 only. Before the window, regenerate them with `make_fixtures.py fixtures/hdr10-standard --kind hdr10 --rates 24000/1001 24 25 30000/1001 30 50 60000/1001 60`, then the pages with `make_webkit_page.py fixtures --rates 24000-1001 24 25 30000-1001 30 50 60000-1001 60`. Record a SHA256 manifest of both. The script refuses to start if any fixture or page is missing.
- **Not covered:** Dolby Vision, 4K and Firefox. The tooling cannot drive Firefox, so it belongs to the Firefox Dolby Vision effort.

**Analysis.** Receipts come from `summarise_runs.py --skip 6 --fs-window 81 --win-window 36`. Every player is measured over the same interval from its first presentation, whether it stops on its own or at the timeout. `matrix_gates.py STOCK CANDIDATE OUT` evaluates the gates; its docstring is the exact rule. Every gate reads the per-source-frame `client` section, which is wp_presentation feedback. None reads the trace's flips, because v13 splits colliding frames into several flips. P is the source period.

| Gate | Cells | Pass on vrrrepeat13 |
|---|---|---|
| V | all | VRR on for at least 95% of the analysed window (fullscreen) or off throughout (windowed). The run is valid, its lifecycle passes, and playback is confirmed where recorded. Presentations span at least 90% of the intended window. |
| R (outcome) | all | Events are holds over 1.5·P, discarded commits, and the rounded frame deficit. A run passes with at most 1 event per 1000 source frames, and fails if two holds are spaced at 1–3 × a known beat (±10%). The beats are 1000/rate s at the NTSC rates and the 240 Hz panel beat at 25 and 50 fps. At 25 and 50 fps the short beats cover about a fifth of possible spacings, so this test errs toward failing. A repeated frame shows only as a negative frame deficit, so repeats are bounded from below, not counted exactly: the fixtures' content identity is not checked in this window. |
| F | fullscreen | At least 65% of durations within 1 ms of P. G2: at most 5% collision (P + 1 ms to 1.5·P) at 23.976/24/25/50. G3: at most 2% over 1.12·P at every rate. |
| W | windowed | Mutter enables VRR only for fullscreen surfaces, so windowed cells are compared with a best-rounding 240 Hz model fitted to the run's phase. At most 1% of durations depart from it by two or more refreshes. One-refresh departures may exceed stock's by at most 1 point: this is a regression bound, not §1's zero-departure threshold, which stays an open target for windowed playback. In addition, compared with stock, at most 1 more long hold and at most 2 points more off-median frames. |

**Attribution** is decided only from where the irregularity sits, never from whether stock fails too. Stock's own collisions are compositor faults. `matrix_gates.py` labels a failing cell player-side when the client's own commit intervals are irregular, compositor-side when they are even, and unattributed otherwise.
- **[evidence limit]** The commit statistic covers the whole log, not the analysed window. GTK clients commit on the compositor's frame callbacks, so irregular GTK commits can be compositor-caused. WebKit's feedback comes from the page-compositor surface, not from the video frames themselves. Any label used to close a cell is checked against the raw logs first.
- Player-side failures become follow-ups in that player's repository.
- Compositor-side failures, periodic or not, stay with this effort. They are the one condition for a revision 14.

**Done.** The outcome is met for the measured scope only when `matrix_gates.py` reports "met": every project cell passes V, R and F (fullscreen) or V, R and W (windowed). Any failing or missing project cell means "not met", with follow-ups named; attribution never turns a failure into a pass. Diagnostic cells inform attribution and do not gate. Even when met, the claim covers HDR10 1080p fixtures, the Plurx proxy and these players only.

**[evidence limit]** §1's threshold for variable refresh, every interval within 1.0 ms for ten minutes, is stricter than the effort's outcome. vrrrepeat13 does not meet it: 10–19% of holds fall outside 1 ms. It stays an open target and is not relaxed here.

**Bounds and rollback.** The window runs under the owner's December 4 approval of unattended render-jitter test installs (A-8D029CE6), with the same bounds: stock first in the same boot, gates fixed beforehand, stock restored and the session relocked. These events roll back to stock at once: the session fails to start, the lifecycle fails, or flip errors appear. Gate failures are only recorded. Whether vrrrepeat13 stays installed afterwards is a separate owner decision (A-7819B563). Until it is answered, the window ends with stock restored.

### December 21 — matrix preflight, before any run

The December 5 matrix has still not run, and no gate, rate, player or window length changes here. The laptop did change after pre-registration. It now runs kernel 7.3.5-15-nativehdr4 instead of 7.3.0-nativehdr3, and a television is attached. The 24 fps timing effort (E-0D720C2FE5) reports that fullscreen playback did not engage variable refresh in two clips on December 21, although the panel's mode was set to variable. The cause is unknown and that effort owns it. The matrix waits for it, because gate V cannot pass without variable refresh.

- **Preflight.** `window-1b.sh` now plays one 10 s fullscreen `dmabuf-wayland` clip before the first cell. The pass stops with exit code 3 before any cell is measured unless `VRR_ENABLED` on the panel is 0 before the player starts and then stays 1 for at least 7 s, the player exits cleanly, and its lifecycle check passes. The capture is kept in `logs/window-1b-preflight`, outside `runs/`, so it is not a cell and does not enter a receipt. After a refusal, use a new deployment directory. This is a precondition for starting; a gate failure during the matrix is still only recorded.
- **Panel CRTC.** The tools looked for variable refresh on CRTC 152, a number the driver assigns at load. They now read the panel's CRTC from each capture's `i915_display_info`. If it cannot be identified, a fullscreen run is invalid. When that happens, or when samples are unreadable and none shows variable refresh on, the receipt gives the state as unknown, and gate V fails windowed cells too. V already required "off throughout" for them; an unknown state previously counted as off. On the 8 archived captures of the vrrrepeat13 window (stock and candidate) the new check returns CRTC 152 and valid in every case. `window-crc.sh` still names 152; pipe CRC is unavailable under this kernel's lockdown.
- **[evidence limit]** The matrix was designed for the panel alone. With a television attached, a player that chooses its own output may open there, and its fullscreen cells would then be invalid. Record the display layout with the window.
- **Host load.** On December 21 every CI slice on the laptop had the same CPU weight (100) as the desktop, so a build can still take CPU time from the compositor, as on December 8. A lower weight has been requested from the fleet owner. Until it is confirmed, read `load_cpu_some_max` before interpreting any run.

### December 23 — first matrix attempt, stopped during the stock pass

No verdict. The stock pass started at 00:01 and was stopped after 14 of 73 cells, because the laptop was needed for CI. vrrrepeat13 was never installed, and the laptop was left on stock Mutter. No gate or threshold changes here. The recordings show that this matrix could not have reported "met", for the reasons below. All figures are 23.976 fps, HDR10 1080p, stock Mutter, one run each unless stated.

**Tool faults, fixed.**
- **Pictures counted twice.** mpv `gpu-next` requests presentation feedback on its frame callback and Mesa requests its own. When both shared one commit, `parse_wayland_debug.py` counted the picture twice: 2,914 presentations for 1,941.9 source frames in `plurxargs-fs`, so gate R failed whatever the cadence was. It now counts one per picture commit. The same log then gives 1,942. The mpv `gpu-next` `client` sections of `evidence/frame-rate-baseline-20261128.json` carry the same double count (frame deficits of about minus half the source frames, 0.0 ms minimum). That file is unchanged; do not use those sections. Its `flips` sections do not come from this parser. Other `plurxargs` client figures recorded before this date have not been recomputed.
- **Cells missing from both passes.** `matrix_gates.py` found a missing cell only if the other pass had it. With `--rates` it requires every project player's cells at every named rate, as December 5 already demands. Use it for any verdict.
- **WebKit could not open the fixture.** WebKitGTK's media sandbox cannot read `file://` videos under the home directory. `window-1b.sh` now serves the fixtures on loopback with `serve_fixtures.py`.
- **Showtime exited.** The fullscreen call reached D-Bus before Showtime owned its name. That started a second, windowless instance, and the measured one quit. The call now waits for the name. Showtime then played in a short rehearsal, with VRR on.
- **Shorter runs.** `WEBKIT_CELLS` limits the default WebKit cells and `WEBKIT_SW_RATES` adds software-decoded diagnostics. A pass limited this way is incomplete and can only report "not met".

**Still open.**
- **Showtime cannot be measured by the `client` section.** GTK puts the video on its own subsurface and requests feedback only for the main window, in commits without a picture. In fullscreen nearly all of that feedback was discarded (1,336 of 1,413 requests). Software-decoded WebKit uses a subsurface too, but its feedback was presented. Every gate reads `client`, so Showtime fails them all regardless of cadence. The measurement is now chosen: see December 24 below.
- **GStreamer players leaked about one picture per frame. Fixed in `+rogdv12`.** During `gtkvideo-fs`, available memory fell from 25.9 to 18.2 GB in about 40 s. The frame rate sagged after about 25 s, then GTK reported `VK_ERROR_OUT_OF_DEVICE_MEMORY` and the picture stopped. The loss per source frame was 6.8 and 7.7 MB in two GTK runs, 7.5 MB in Showtime and 6.5 MB in WebKit with software decoding; mpv stayed flat.
  - **[measured]** The fault was in this project's `gtkdovimap` element. For a picture it does not map, it returned the input buffer with an extra reference. `GstBaseTransform` releases the input only when the output is a different buffer, so each picture stayed allocated. GStreamer's leak tracer showed one unmatched reference per played picture, taken at that call.
  - **[measured, December 24]** `gst-gtk-dovi-map 0.1.0+rogdv12` removes the reference. Its negotiation probe now pushes 48 unmapped pictures and requires all 48 to be freed: the previous source frees none, the new one all, and the other 173 checks pass on both. Two builds gave identical packages. Installed plugin against the new build, unpacked privately, about 12 s on a private headless Mutter, dmabuf handles held at the end: GtkVideo 138 and rising against 16; Showtime 257 and rising against 17. In WebKit with software decoding the installed plugin reached 325 and was rising; with the new build no process held more than 13. WebKit showed 303 of 303 frames both ways.
  - **[hypothesis]** The leak also explains the November 30 pass, which hit its 2 GiB limit in this same cell.
- **Default WebKit froze on these fixtures. Fixed in `+rogdv13`.** MiniBrowser showed two frames and then used a full CPU core.
  - **[measured]** `h265parse` asks downstream for its caps when the source pad's current caps cannot serve the stream's profile. It compared whole caps, including `codec_data`: upstream's, against the one the parser rebuilds from the parameter sets. x265 writes an SEI into the container's copy, so the two never matched, and every access unit with parameter sets sent a query down WebKit's converter chain. Each took 0.15–0.4 s, and `vah265dec` dropped the late frames.
  - These fixtures carry parameter sets in every picture, so they froze. **Ordinary files are affected too:** a clip with headers repeated at each one-second keyframe stalled 150–187 ms at every one. Buffering hid that at 24 fps. A clip with headers only in the container had no dropped frames.
  - **[measured, December 24]** Patch 0024 of `ubuntu-gst-plugins-bad-rpu` leaves `codec_data` out of that comparison. Its unit test shows 8 repeated queries in 8 pictures without the change and none with it (first reported as 16, because the probe counted each query twice); the other h265parse and h264parse tests pass on both. In WebKit on the headless Mutter, both arms using the new mapper, the unpatched parser showed one frame at 24000/1001 and at 60 fps. The patched one showed 158 frames in 6.6 s and 638 in 10.7 s, none dropped, with at most 0.1 ms per repeated header after start-up. The final package was then run on its own on four pages, again with no dropped frame; the evidence file holds both sets.
  - **[measured, December 28]** Patch 0024 has a side effect: if downstream starts to accept only another compatible profile mid-stream, `h265parse` no longer notices at the next parameter sets. A harness on GStreamer `main` showed it; no player has. The [upstream version](../upstream/gstreamer/README.md) fixes it. So does patch 0026, in the `+rogdv14` candidate; the released `+rogdv13` package does not ([receipt](../evidence/gstreamer-h265parse-review-20261228.json)).
  - **[measured, December 26]** `h264parse` had the same fault, but only for files whose avcC omits the four High profile bytes at its end: 123 queries in 120 frames instead of 4, with parameter sets in every frame. Files with a complete avcC are unaffected. Patch 0025 fixes it, and 0026 keeps it noticing downstream changes. How many real files are affected is unknown ([receipt](../evidence/gstreamer-h264parse-query-20261226.json)).
  - **[measured, December 28]** `1.28.6-1ubuntu1+rogdv14` holds both patches and is built, but **not published or installed**. In Linux unit tests stock and the previous patches fail, and `+rogdv14` passes ([receipt](../evidence/gstreamer-rogdv14-candidate-20261228.json)). Each reconfigure event that reaches a parser now costs one query. Before release, count those queries in WebKitGTK and GstPlay on the ROG: steady playback should show none.
  - **Fullscreen WebKit never gets variable refresh. The probable cause is that its page surface does not count as opaque.** *Confirmed December 30, see [below](#december-30--webkit-fullscreen-and-variable-refresh).*
    - **[source, Mutter 51.0]** VRR is allowed only while the fullscreen window has a suitable surface (`meta_window_actor_wayland_get_scanout_candidate`): the only visible one, one above an opaque black single-pixel buffer, or an opaque one that covers the window. A surface with alpha is opaque only if its opaque region covers all of it. No patch in `patches/ubuntu-mutter` or `wip/mutter-vrr-repeat` changes this rule.
    - **[measured, December 27 recordings]** In all 16 fullscreen WebKit runs, stock and vrrrepeat13, the page is a subsurface in an alpha format above a window that still has an ordinary buffer, and its opaque region was cleared and not set again. No route applies. Showtime uses the second route and gets VRR.
    - **[evidence limit]** Mutter's own reason was not logged; `MUTTER_DEBUG=render` on the laptop would confirm it. The fix belongs in WebKitGTK or GTK, by declaring a page opaque when it is. Mutter should not allow VRR for surfaces with alpha to work around it. VRR alone would not prove an even cadence.
  - **[evidence limit]** The headless runs show decoding, delivery and memory use. They say nothing about cadence on the panel.
- **Windowed Plurx is uneven on stock.** Holds alternate between 8 and 12 refreshes where 10 is ideal (520 and 516 of 1,082 intervals); gate W's model puts 97% of all intervals two or more refreshes off. The November 28 recording has a similar spread, so the television attached since then is not the cause.
  - **[measured, December 24, from the same recording]** The fault is on the compositor side. mpv commits every picture 10 refreshes apart, and its rendering finishes 0.83 ms (median) after the commit for short and long holds alike. Its commit-timer targets are already 25–33 ms in the past, so they hold nothing back. Commit to display then takes 4.7 ms before an 8-refresh hold and 13.1 ms before a 12-refresh one (455 and 453 frames).
  - Mutter's own GPU work ends before its last atomic ioctl in both cases. The kernel's plane update follows that ioctl by 0.59 ms for the short holds and 5.80 ms for the long ones. **[inference]** On every second picture Mutter aims two refreshes later and holds a finished frame until then. Which rule in the frame clock alternates is not established, and neither is whether vrrrepeat13 changes it. Gate W measures that in the matrix.
  - **Correction, December 27: that inference is wrong. The delay is in the kernel, very probably Panel Self Refresh (PSR1), and both Mutter builds show it.**
    - **[measured]** On vrrrepeat13 at 24 fps, `intel_atomic_commit_work` waited about 4.8 ms before the plane update for all 455 commits that followed the last flip by more than about 34 ms, and for none of the 459 that followed it sooner. PSR1 was enabled in every windowed run, with an idle count of 6 frames (25 ms at 240 Hz).
    - **[source]** `intel_pipe_update_start` waits for PSR to go idle before it touches the plane. A late flip shortens the next gap, so the following frame is prompt, and the pattern repeats.
    - **[evidence limit]** PSR status was not sampled during a wait. Before the live test below, in simulation, removing the delays brings vrrrepeat13 under gate W's 1% limit for departures of two or more refreshes at 24, 24000/1001 and 30000/1001 fps. At 25 fps the result depends on the assumptions (0.5–8.0%). Windowed 60 fps has no such waits and fails for another reason.
    - **[fix, December 27]** `patches/linux/0006` raises the idle time to at least 60 ms (15 frames at 240 Hz). [Scope](KERNEL_REBASE.md#december-27-2026-candidate-longer-self-refresh-idle-time).
    - **[measured, December 28]** On the laptop with stock Mutter, the patched kernel removed every delayed update. Holds two or more refreshes off fell from 96.5% to 0% at 24 fps, 96.9% to 0.5% at 24000/1001 and 59.5% to 0% at 25. One run per rate. [Table and limits](KERNEL_REBASE.md#december-28-2026-laptop-test).

**[evidence limit]** The pass ran with a television attached; the measured windows opened on the panel. The rehearsals used 10 s cells and are not matrix evidence.

### December 24 — measuring Showtime's pictures (decision, before any further run)

**[decision]** Showtime's cells use presentation feedback added by `tools/cadence/feedback_shim.c`, a library preloaded into Showtime for the measurement only. It is never installed or shipped. The gates, thresholds, rates and players of December 5 do not change, and Showtime's shipped behaviour is what is measured: graphics offload stays on.

- **Why the feedback was missing.** GTK sends each offloaded picture in one commit on the video subsurface, then a second commit on the same surface with only a frame callback, then commits the main window. It asks for no feedback on the subsurface. Mutter merges the two subsurface commits and discards the first one's feedback, although the picture is shown. Feedback on the picture commit alone reported all 385 pictures of a headless run as discarded.
- **The library** adds one `wp_presentation.feedback` request to every commit that has none of the client's own, from the surface's first buffer on, on the presentation object GTK already uses.
- **The parser** now gives one result per picture for every player: presented at the first `presented` among its own commit and the bufferless commits that follow it, discarded only when all of those were. Old and new parser give the same frames, expected frames, discards, deficit and long holds in all 24 archived recordings of December 23, 17 of which hold frames to judge.
- **[measured, private headless Mutter]** Showtime fullscreen at 24000/1001: 267 pictures presented for 267.1 expected, none discarded. The spacing of its picture commits is the same with and without the library (median 38.95 and 39.01 ms, sd 9.79 and 9.42 ms, one run each). Where both kinds of feedback were requested for one commit (mpv and Showtime), every pair that was presented had identical times: 607 of 607.
- **Check before a pass.** `window-1b.sh` plays one 15 s fullscreen Showtime clip after the existing preflight, in both passes. The pass stops with exit code 3 unless at least 99% of its presented times, and at least 100 of them, each match their own kernel page flip within 0.5 ms. It is kept in `logs/`, outside `runs/`. Calibration on the players' own feedback: every presentation in 14 archived recordings lies within 0.48 ms of a page flip, 10 on stock and 4 on vrrrepeat13.
- **Reading the cells.** Receipts name the source (`time_source`) and whether the measured surface is a subsurface. GTK commits the subsurface before the main window, so its commit times are not the times Mutter applies the picture. Check any attribution label for a Showtime cell against the raw log.
- **[evidence limit]** The library has not yet run on the panel; the check above is its first use there. The matrix also needs both playback fixes above installed for both passes, because gate V fails a player that runs out of memory or freezes.

### December 26 — lifecycle steps (AC-4)

**[decision]** `tools/cadence/window-transitions.sh` runs section 8's pause, resume, seek, fullscreen, quit, `SIGKILL` and rate-change cases, fullscreen, with the Plurx launcher's mpv arguments. It takes about 9 minutes and needs nobody present. It is separate from the matrix and changes none of its cells, gates or thresholds.

| Run | Steps |
|---|---|
| `steps-fs-R` at 24000/1001, 25 and 60 | pause at 10 s, resume at 14 s, seek at 24 s and 34 s, leave fullscreen at 44 s, return at 50 s, quit at 60 s |
| `kill-fs-24000-1001` | `SIGKILL` at 12 s; the capture goes on for about 15 s |
| `change-fs-24000-1001` | a 60 s fixture that changes from 24000/1001 to 60000/1001 at 30.03 s |

- **Resume and seek:** the next 100 intervals pass the matrix's R and F gates. The one hold that is the seek itself is reported and not judged.
- **Fullscreen, quit and `SIGKILL`:** `VRR_ENABLED` reaches the expected value within 2 s and stays there. It is sampled every 0.5 s.
- **Rate change:** from 1 s after the change, all intervals pass R and F at the new rate. The change is placed from the fixture's timestamps, not found in the measured intervals.
- **Every run:** the display-state comparison passes, with no page-flip error in the journal.
- **Added on December 30, after the first run:** a review found that some broken runs would pass. The judge now also fails a run when pictures stop for more than 2 s (3 s after a seek), a pause or seek had no effect, VRR was not sampled to the end of a fullscreen, quit or `SIGKILL` step, the player's exit code is wrong, or the rate-change clip ends early. The 2 s and 3 s limits were already in use. Three are new: two pictures while paused, 1 s for the seek position and 1 s for the clip's end. Each check can only turn a pass into a failure.

`tools/cadence/transitions.py` performs the steps and judges them; its docstring is the exact rule. Section 1's stricter 1 ms threshold is reported as `strict` and does not decide.

- **Rate-change fixture:** `make_fixtures.py fixtures/hdr10-rate-change --kind hdr10 --variant rate-change --seconds 60`. A small SDR encode with the same options had 720 frames before the change, which began at 30.030 s.
- **Checked so far:** unit tests; a real mpv without a display accepted every step and died on the kill; the judge read an archived stock recording from December 23 and failed its cadence, as the matrix gates do.
- **[measured, December 27, vrrrepeat13]** One run each on the panel: four of five pass. In `steps-fs-25`, the 100 intervals after the first seek fail gate F, with 12% in the collision band against a limit of 5%; the second seek passes. VRR followed every fullscreen change, quit and `SIGKILL` within 2 s, and no page flip failed. Re-judging the same recordings with the December 30 checks changes no verdict.
- **[evidence limit]** Each resume and seek is judged on 100 intervals, so one interval is one percentage point. GTK Video, Showtime and WebKit are not driven, and suspend during playback is not covered.

### December 30 — WebKit fullscreen and variable refresh

**[measured]** The cause is confirmed, and WebKitGTK patch 0021 fixes it. Our WebKit prefers half-float page buffers. GDK has no opaque half-float dmabuf format, so GTK cannot mark the page opaque and Mutter finds no window it may use variable refresh for. The patch appends a black node of the same size under an opaque page. GTK then puts an opaque black surface below the page, and Mutter accepts the pair.

Method: the locked, idle desktop was signed out and in for each window. MiniBrowser played the matrix's silent looping fixture pages fullscreen, about 30 s each, on the installed Mutter unless a table says vrrrepeat13. The fixed runs loaded the `+rogdv10` library from a private folder, so that WebKit was never installed. vrrrepeat13 was installed for its clips and then rolled back.

| Run | Rate | VRR on the panel | Frames within 1 ms of ideal | p5–p95 (ms) |
|---|---|---|---|---|
| Installed, first window | 24 | never | 68.5% | 37.5–45.8 |
| Installed, second window | 24 | never | 77.2% | 37.5–45.8 |
| Diagnostic: opaque 8-bit buffers | 24 | on | 27.4% | 37.0–45.8 |
| Diagnostic: black GTK background | 24 | on | 20.9% | 37.0–45.8 |
| Patch 0021 | 24 | on | 18.8% | 36.1–45.8 |
| Patch 0021 | 23.976 | on | 21.8% | 37.0–45.8 |
| Patch 0021 | 60 | on | 76.4% | 15.3–18.1 |

In each fixed run, variable refresh came on 2.5–3 s into the capture and stayed on to the end. Page playback dropped no frames, there were no page-flip errors, and the display-state check passed.

**[measured]** Variable refresh alone makes 24 fps less even here. A fixed 240 Hz already shows each 24 fps frame for exactly ten refreshes, so there was nothing to gain at that rate. In the first window WebKit's own commits were even (p5–p95 about 40.5–43 ms), so the unevenness arises after WebKit.

**[measured, later that evening, presentation feedback]** The clips were repeated on the installed Mutter with 20 s windows. Times come from `feedback_shim.c`, because page-flip gaps would misjudge vrrrepeat13. No picture was discarded.

| Run | Rate | VRR in the window | Within 1 ms of ideal | Collision fraction | Held over 12% too long |
|---|---|---|---|---|---|
| Installed | 23.976 | never | 74.5% | 0.13 | 1.3% |
| Installed | 24 | never | 78.9% | 0.10 | 1.7% |
| Installed | 25 | never | 0% (median 41.67 ms) | 0.58 | 3.2% |
| Installed | 30 | never | 85.6% | 0.07 | 7.2% |
| Installed | 60 | never | 83.3% | 0.08 | 8.3% |
| Patch 0021 | 24 | 100% | 19.4% | 0.38 | 1.3% |

**[measured, vrrrepeat13, same boot, about 80 minutes later]** A CI job stopped the first attempt, so the vrrrepeat13 clips are not from the same window as the table above. The unpatched 24 fps clip is the drift check. Pass rules, fixed before this comparison's clips and applied per rate: variable refresh on for at least 95% of the window, at least 65% of frames within 1 ms, collision fraction at most 0.05 (23.976, 24 and 25 only), at most 2% held over 12% too long, no flip error, a passing display-state check, and no lower share within 1 ms than the installed pair (installed WebKit on the installed Mutter). Both runs at 23.976 and at 24 must pass.

| Run on vrrrepeat13 | Rate | VRR in the window | Within 1 ms of ideal | Collision fraction | Held over 12% too long | Rules failed |
|---|---|---|---|---|---|---|
| Patch 0021 | 23.976 | 100% | 79.5% | 0.10 | 1.7% | collision |
| Patch 0021, repeat | 23.976 | 100% | 77.2% | 0.10 | 2.5% | collision, held |
| Patch 0021 | 24 | 100% | 78.7% | 0.10 | 1.5% | collision, share (78.7 against 78.9) |
| Patch 0021, repeat | 24 | 100% | 80.0% | 0.10 | 2.3% | collision, held |
| Patch 0021 | 25 | 100% | 56.1% | 0.22 | 3.6% | within 1 ms, collision, held |
| Patch 0021 | 30 | 100% | 84.5% | 0.08 | 1.7% | share (84.5 against 85.6) |
| Patch 0021 | 60 | 100% | 87.7% | 0.04 | 4.8% | held |
| Installed WebKit | 24 | never | 82.1% | 0.09 | 0.6% | drift check, not judged |

**The pair does not pass at any rate.** There were no flip errors and no discarded pictures, and the display-state check passed in every run. The installed Mutter was put back and verified.

- vrrrepeat13 removes most of the harm: patched 24 fps rises from 19.4% to 79–80%.
- That only roughly matches what the installed pair already does at 23.976, 24 and 30. The clear gain is 25 fps, which a fixed 240 Hz cannot show evenly (0% to 56%). At 60 fps the share rises by 4 points and frames held over 12% too long fall from 8.3% to 4.8%, but holds over 1.5 periods rise from 3 to 19.
- The drift clip moved by 3 points and the mean load average was higher (7.4–9.8 against 4.9–6.1). The 0.2-point miss at 24 fps, the 1-point miss at 30 and the 4-point gain at 60 are therefore not clear differences. The verdicts stand.
- **[measured]** In the first patched 24 fps run, 102 frame gaps were more than 1 ms off. In 34 of them the gap between the browser's own surface commits was also more than 1 ms off; in the other 68 it was not. In the other patched runs the first group was a third to a half. So the remainder does not come from the browser's commit timing alone. It was not traced further; commit times do not show when the GPU finished the frame.

**[measured, private headless Mutter]** The patch adds its black surface under an opaque page and none under a transparent one (`--bg-color=rgba(0,0,0,0)`). The installed version adds none.

**[inference]** Most of the loss on the installed Mutter is H2, the panel's own repeat colliding with film frames: the collision fraction rose from 0.11–0.14 to 0.35–0.38 with variable refresh on, and vrrrepeat13 brought it back to 0.10. The unpatched browser, with variable refresh off, shows about the same 0.10. mpv with the Plurx launcher's arguments reached 99.7% within 1 ms at 24 fps on vrrrepeat13 on December 27.

**[decision]** The patch stays in source and `+rogdv10` stays held: do not install or publish it. It failed the fixed rules with vrrrepeat13 and is clearly worse with the installed Mutter. The next step is to trace the remaining uneven frames, not to change the rules.

**[evidence limit]** One run per row, 20 s windows in the last two tables, with CI jobs possibly active on the machine. The patched 23.976 and 60 fps runs and their installed counterparts come from different sessions. Epiphany, a video's own fullscreen button, windowed page edges at 1.333 scale and the picture by eye were not checked. The build reused older objects across header point releases, so a release needs a clean build. The patch does nothing for WebKit's native HDR video path.

### December 31 — WebKit's uneven commits come from the sound clock

**[measured, from the December 30 recordings]** WebKit's picture commits jump by 4–15 ms every 1.50 s, in the installed browser too and at every rate. 76 of the 93 commit gaps that were off by more than 4 ms lie on those jumps. They come neither from patch 0021 nor from Mutter.

**[measured, private headless Mutter, rules fixed first]** The same 24 fps video was played with and without its silent sound track, in the order S N N S.

| Run | Gaps off by more than 4 ms | On the 1.5 s beat | Swing |
|---|---|---|---|
| Sound | 8 | 8 | 23.4 ms |
| No sound | 0 | 0 | 1.7 ms |
| No sound | 0 | 0 | 1.5 ms |
| Sound | 11 | 10 | 25.8 ms |

**[source]** WebKit chose `pulsesink`. libpulse re-reads the sound position every 1.5 s, and PipeWire answered with a delay stored once per audio cycle (1024 frames at 48 kHz, 21.3 ms) without adding the time since that cycle. The answer could be wrong by up to one cycle.

**[fix]** The correction is in PipeWire, which pjunod/rog_audio owns. `+rogaudio3` is installed on the laptop since December 31. On the real output the middle 90% of the clock's swing fell from 38.0 to 0.13 ms.

**[measured, off screen, fix loaded privately]** At 24 fps the jumps fell from 12 and 9 to none in both runs, and commits within 1 ms rose from 93.4 and 97.2% to 99.8 and 100%. At 25 fps, one run each, 8 jumps became none.

**[simulated]** Replaying vrrrepeat13's cadence lock on the December 30 commits shows that its 1 ms limit is too tight for commits that carry these jumps. Starting at 1 ms and continuing at 2 ms would hold more frames, but no limit passed every fixed rule. With the jumps also removed, a 1.5 ms limit passes every clip except 25 fps. The replay is up to 4 points optimistic, and nothing was built.

**[evidence limit]** No panel run has used the corrected clock yet, and nobody has listened to the new PipeWire on the laptop.

### January 2 — how GTK Video and Showtime deliver pictures

**[measured, from the December 27 recordings]** Gaps between picture commits in all 128 runs: fullscreen and windowed, both Mutter versions, one run each. The first 5 s and the last second are left out. Percentages are gaps within 1 ms of the ideal. Runs that stand apart are listed separately; other work on the machine may have disturbed them, but nothing recorded proves it.

| Player | 23.976, 24 and 25 fps | 50 fps | 29.97, 30, 59.94 and 60 fps |
|---|---|---|---|
| Plurx (mpv) | 100%; one run 93% | 100%; one run 90% | 100%; two runs 89 and 70% |
| Showtime | 0–2%: alternates 33 and 50 ms | 0–3%: mostly 17 and 33 ms | 65–97%; one run 22% |
| GTK Video | 62–81%; one run 10% | 51–67% | 65–82%; three runs 38, 1 and 0% |
| WebKit, fullscreen | 50–58 jumps over 4 ms per run | 58 and 61 jumps | 54–66 jumps; one run 136 |

GTK Video's runs at 1 and 0% are 59.94 fps with stock Mutter, fullscreen and windowed. They delivered 52 and 37% of their pictures. Nearly all WebKit jumps lie on the 1.5 s beat, except in the run with 136. Windowed WebKit has 95–120 per run, 20–38% of them on the beat, so something else moves its commits too.

Showtime puts every picture on a 16.67 ms grid, fullscreen and windowed, on both Mutter versions. The rates that fit a 60 Hz grid look even; the others cannot be. Two causes together are enough to explain it:

- **GTK assumes 60 Hz.** **[measured]** Every `presented` event carries a refresh of 0 in all 96 runs of Showtime, GTK Video and WebKit, and 4.17 ms in all 32 runs of Plurx, on the same panel in the same mode. **[source]** Mutter must send 0 to a client that bound version 1 of `wp_presentation` while the monitor is in a variable-refresh mode; a version 2 client gets the real interval. GTK 4.24.1 and GTK `main` bind version 1 and read 0 as "keep the predicted interval", which starts at 60 Hz. GTK's frame clock therefore never learns that the panel runs at 240 Hz. Plurx binds version 2.
- **Showtime's clock never rests.** **[source]** Showtime 50.0 hides its buffering spinner by setting its opacity to 0. The spinner stays mapped, and its endless animation keeps requesting frames. **[inference]** A new picture then waits for the next 16.67 ms tick instead of starting a frame itself.

GTK Video has no such animation and is not on the grid. **[measured]** At 24 fps, 145–155 of about 2015 fullscreen commits and 79–81 of 935 windowed ones are off by more than 4 ms. About 30% of those lie on the 1.5 s beat, so the sound clock explains only part of them. The rest is not traced.

**[fix, in source only]** Two patches are written. Neither is in an installed or published package.

- GTK patch 0024 (`4.24.1+ds-1+rogdv8`) binds version 2 of `wp_presentation`. It affects every GTK 4 app on Wayland. **[source]** With variable refresh on, continuous animations such as spinners were paced at 60 Hz and can then run at up to 240 Hz, as they already do at a fixed refresh rate. That can cost power; it has not been measured.
- Showtime patch 0011 (`50.0-2+rogdv5.19`) hides the spinner widget once it has faded out and shows it again before it fades in.

**[evidence limit]** The Showtime cause comes from recordings and source. A run that changes one thing at a time has not confirmed it yet.
