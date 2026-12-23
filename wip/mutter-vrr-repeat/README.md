# Work in progress: even VRR repeats for film (frame-rate matching H2)

These patches present each VRR content frame as n evenly spaced flips. The panel then never repeats a frame on its own schedule, which otherwise collides with 23.976 and 24 fps frames. The design, the hypothesis and the evidence are in [frame-rate matching](../../docs/FRAME_RATE_MATCHING.md), section 5 (H2) and section 12.

## Base

The patches apply on top of the `ubuntu-mutter` series: Ubuntu `51.0-1ubuntu3` plus `patches/ubuntu-mutter`, candidate tree `acc1f840cdd78696a8fd76aec2bf362948c713bd`. Apply them in name order with `git am`.

## Patches

1. **`kms/utils`, flip count.** A pure helper picks the smallest n that keeps each flip within the panel's maximum refresh interval less a margin.
2. **`kms/utils`, flip placement.** Helpers place each repeat at `anchor + k·T/n − evasion`. They also decide whether a pending content update with a later commit-timing target allows a repeat first.
3. **`kms/update`.** A plane assignment can be assigned again, which re-posts the same buffer as a real plane update.
4. **`kms/crtc`.** The repeat count uses the EDID maximum interval and the CRTC's measured flip evasion as the margin. A margin above 833 µs gives 25 fps n=3 and 50 fps n=2; the cadence is still even.
5. **`kms/impl-device`.** The KMS thread posts repeats from hardware presentation times, and only on the atomic path.
   - The content interval comes from commit-timing spacing, or otherwise from the measured content period. Repeats and cursor-only flips are excluded from it.
   - Repeats send no frame feedback.
   - New content without a target, a mode set, VRR off and CRTC teardown all cancel pending repeats.

6. **`clutter/frame`, `kms/update`, content time (revision 11).** Each frame keeps its frame-clock dispatch time. Under VRR, that dispatch time follows the client's commit pace before render time is added. The onscreen copies it to the KMS update as its content time, and merged updates keep the later one.

7. **`kms/impl-device`, cadence lock (revisions 9 and 11).** Under VRR, steady content updates without a client target get a target presentation time on a phase-locked grid once their render fence has signalled. The existing deadline timer then holds them to that slot. A pure controller in `meta-kms-utils` estimates the interval from content times. Once 8 consecutive intervals stay within a 1 ms window, it locks. It moves the phase later when a frame is late and pulls it back toward its slack margin. Stalls, rate changes, client targets, CRTC property updates and a non-atomic or non-monotonic device unlock it.

8. **`kms/impl-device`, synthesized targets (revision 11).** Only for targets assigned by the cadence lock: the deadline timer holds the update until its slot. This applies even when `meta_kms_crtc_determine_deadline()`'s estimate, one refresh after the last vertical blank, lies beyond the slot. Client targets keep the stock rule.

9. **`debian`.** This patch is for the packaged test build only. It adds the version `51.0-1ubuntu3+nativehdr17+vrrrepeat13`, which sorts above the installed `+nativehdr17`. It also declares the test exports in the symbols file, because `debian/rules` runs `dpkg-gensymbols` at check level 4. `PACKAGE=1 tools/build-ubuntu-mutter-loop.sh` builds the packages after the tests pass. Only the Mutter packages are for the laptop: the libdisplay-info the loop builds against is not installed.

## Revision 2 (2026-12-02): repeat only colliding content

**[measured]** The vrrrepeat1 build was installed in an owner-attended window on 2026-12-02 and then rolled back. Receipts are in `handoffs/E-9B301F9CFD-lab5/vrrrepeat1-window-20261202/`; the analysis is in `claude/frame-rate-matching/vrrrepeat1-20261202/RESULT.md`. Per-source-frame holds from presentation feedback, fullscreen mpv dmabuf:

- **23.976 and 24 fps:** frames held at the collision values 37.6/45.8 ms fell from about 75% to about 13%. Holds within 1 ms of the period rose from about 22% to 35–43%.
- **25 and 30 fps:** within 1 ms fell from 92% to 49% (25) and from 97% to 14% (30).

**Cause of the regression.** The old rule repeated any content longer than the panel's maximum refresh interval less the margin. At 30 fps the flip trace shows a repeat at about 14.5 ms, then the panel's own repeat at 20.8 ms, then the content 4.2 ms late. The added repeat created the collision that the content alone avoided.

**Fix (patch 0001).** `meta_calculate_vrr_frame_repeat` now returns 1 unless the content becomes due in the collision band: less than `min_refresh_interval + margin` after one of the panel's own repeats begins, or less than `margin` before one. On a 48–240 Hz panel that is 23.976 and 24 Hz (three flips); 25, 29.97, 30 and above get one flip. Patches 0002–0005 are unchanged (same patch-ids). 0006 bumps the test version to `+vrrrepeat2`.

**Still open.** Even with three flips at 24 fps, the per-frame flip intervals run about 12.3, 14.0 and 15–17 ms. The content flip lands up to 3 ms late against the repeat grid, so holds are not yet within 1 ms. Partly attributed (FRAME_RATE_MATCHING.md, December 2): the larger share is in i915 between Mutter's ioctl and the arm. It is not a wait on the preceding repeat, and repeat commits are slow too. The smaller share is Mutter's commit-to-ioctl after a repeat. vrrrepeat2 is expected to keep the film improvement and restore 25/30. It needs an attended measurement before anything moves out of `wip/`.

**Built.** Revision 2 (`2cc0700`) was built on a fleet build host by the fleet controller on 2026-12-03: 4003/4003 steps, the kms-utils, frame-clock, frame-clock-passive and frame-clock-timeline suites passed, and nine `+vrrrepeat2` packages were produced and checksum-verified. It has not been installed or measured on the laptop.

## Revision 4 and 5 (2026-12-03): reuse framebuffers (0000)

**[measured]** vrrrepeat3 was rolled back: 24 fps collision holds were 17.8%, above the 15% cap. Same-boot stock was degraded as well (25 fps 34% within 1 ms, against 92% on Nov 30).

Scheduler stack traces of the KMS thread located the cause. Every atomic commit waits about 1.15 ms in `guc_send_invalidate_tlb ← gen8_ggtt_insert_entries ← i915_dpt_pin_to_ggtt ← intel_plane_pin_fb`. A second capture showed that Mutter calls ADDFB2 and CLOSEFB once per commit (1,222 of each for 1,222 commits): `meta_wayland_dma_buf_try_acquire_scanout()` imports a new gbm_bo and creates a new framebuffer for every scanout. On Meteor Lake each new framebuffer binds a new DPT into the GGTT, and that bind waits on a GuC TLB invalidation, which is slower while the GuC serves media work.

**Fix (0000):**
- The gbm_bo and the framebuffer stay with the `MetaWaylandDmaBufBuffer`.
- Each scanout gets a `MetaDrmBufferGbm` that shares them (`meta_drm_buffer_gbm_new_shared()`, `meta_drm_buffer_share_fb_id()`).
- Client-buffer release still follows each scanout buffer object.
- 0006 bumps the test version to `+vrrrepeat4`.

**Measured as vrrrepeat4 (2026-12-03, interrupted window):** no effect. ADDFB2 still ran once per frame (1,175 for 1,175 frames), on gnome-shell's main thread. The test video (P010) is composited, not scanned out directly. The per-frame framebuffer came from `lock_front_buffer()`: each swap wrapped the gbm_surface's front gbm_bo in a new `MetaDrmBufferGbm` with a new framebuffer. The player reused its 20 wl_buffers.

**Revision 5:** 0000 now also keeps one framebuffer per gbm_bo of the onscreen's gbm_surface.
- The table is per onscreen and keyed by gbm_bo.
- An entry is replaced on a device, flag or GEM-handle mismatch.
- The table is dropped before the surface is destroyed.
- The table does not use gbm_bo user data, which `meta-egl-gbm.c` already uses for EGLImages.
- The version is `+vrrrepeat5`.

Built on 2026-12-03 (all four suites passed).

**Measured as vrrrepeat5 (2026-12-03, unattended window; same-boot stock baseline):** all fixed gates passed, and stock was restored.

| Case (fullscreen DMA-BUF) | Stock within 1 ms | v5 within 1 ms | Stock collisions | v5 collisions |
|---|---|---|---|---|
| 23.976 | 12.8% | 47.2% | 53.8% | 6.9% |
| 24 | 16.7% | 50.3% | 55.0% | 6.8% |
| 25 | 36.1% | 45.7% | 35.7% | 25.4% |
| 30 | 42.4% | 54.1% | 4.4% | 1.4% |

- ADDFB2 fell from one per commit to one per capture.
- The atomic ioctl's median sleep fell from 1.1 ms to 0.04 ms.
- The GuC TLB-invalidation stack is gone.

Two causes remain:
- At 25 Hz, 13% of frames were held 46 ms. Content due 1.7 ms before the panel's second forced repeat still met it.
- Client commits were even (±0.3 ms at the 5th/95th percentiles), but presentation spread about ±2 ms and reached +3 ms at the 99th percentile. The KMS commit waits for the composition to render, so render-time variance becomes presentation-time variance under VRR.

**Revision 7:** `VRR_COLLISION_GUARD_US` goes from 800 to 3000 µs, sized from that measured 99th percentile. The value is empirical: one panel, one load. It compensates for the render-latency spread rather than removing it, and should shrink once updates are presented at a target latency.
- 23.976, 24 and 25 Hz get three flips; 50 Hz gets two.
- 29.97, 30, 59.94 and 60 Hz are unchanged.
- 0001 adds unit cases for 25 and 50 Hz at a 3.1 ms margin.
- Revision 2 gave 25 Hz three flips and failed. It ran on the degraded boot, where each commit waited about 1.1 ms for a GuC TLB invalidation. In v5, the three-flip 24 Hz path is as even as 30 Hz without repeats.
- The version is `+vrrrepeat7`. It supersedes v6, which was not measured, and includes v6's gbm_bo lifetime fix.
- The window adds 50, 59.94 and 60 Hz cases.
- **Measured (Dec 4):** it met the owner's four criteria and missed the coordinator-added 25 fps collision gate (16.4%); see [frame-rate matching](../../docs/FRAME_RATE_MATCHING.md).

**Revision 13 (2026-12-04): the slot grid no longer drifts. Only 0007 and 0009 change.**
- **Cause [measured in the sealed v12 archive, no new window].** v12's 30 fps p95 commit-to-arm of 27.4 ms comes from start-up.
  - From 0.7 s to 2.4 s after lock, the hold grows by about 0.5 ms per frame, from about 6 to about 31 ms (the slack cap). It stays there until pull-in, about 5.5 s in.
  - 60 fps shows the same ramp, capped at 14 ms.
  - Client commit intervals equal stock's throughout. v12's arm intervals ran 0.45 ms long during the ramp.
  - The grid adds the interval estimate to the previous slot, so it integrates any error in that estimate. [inferred] mpv's start-up intervals converge on the period inside the 1 ms jitter gate, which leaves the estimate biased.
  - Outside the first 6 s and the last 3 s, commit-to-arm p95 is 12.5 ms at every rate.
- **Fix (0007).** The lock keeps the slot's intended offset from the content time (`phase_us`). It sets it at lock and re-phase and moves it with pull-in and push-out. Each slot is steered a quarter of the way towards `content time + phase_us`.
  - A steady estimate error e now leaves a fixed offset of 3e, about 1.35 ms at the measured 0.45 ms, instead of a growing one.
  - Content jitter moves a slot by a quarter of itself, so settled slot spacing varies by at most about 0.15 ms.
- **Tests.** New `startup` and `bias` cases fail against v12's controller and pass on v13: 23/23 under the stub build. Removing the correction, not setting the phase, not shifting it, or using K = 16 each fails a test.
- **Simulation (stub build, worst of 20 seeds).** Converging start-up with a 0.49 ms mean estimate error: maximum slack after lock 26.8 ms on v12, 7.6 ms on v13. With start-up intervals that fall outside the gate, neither version drifts.
- The version is `+vrrrepeat13`.
- **Measured (Dec 4) [same boot, installed FFmpeg +rogdv4.5 for both stock and candidate, tool 62b9981].** All gates passed, including G6, which was pre-registered for v13: candidate arrival-to-arm p95 at most stock + 5 ms at every rate.
  - Within 1 ms: 80.9 / 84.4 / 89.7 / 85.7% at 24 / 25 / 30 / 60 fps (stock 13.9 / 33.5 / 42.9 / 42.7%).
  - The 30 fps p95 is 13.0 ms (stock 9.3), against 27.4 ms on v12. The start-up ramp is gone: 30 fps commit-to-arm stays at about 11–12 ms after lock.
  - Steady 30 fps commit-to-arm is about 3 ms above v12's. The hold (fence to ioctl) is unchanged at a median of 4.5 ms. The extra time is in the GPU composite: 6.2 ms against 3.9 ms for both v12 and the same-boot stock. 0007 changes only when the KMS thread commits; the cause is not established.
  - The probe case did not run: the launcher looked for libmutter-clutter in the wrong directory. No probe was attached.
  - The decoder differs from the v12 run, so absolute numbers compare only within a same-boot pair.
  - **Quiet-host replication (Dec 5).** At 24 and 30 fps, with a pre-registered quiet-host condition (a 30 s window average), every gate evaluated per rate passed again. The GPU composite then equals stock. [inferred] The earlier slowdown therefore went with background load. A probe of the lock confirmed one lock for the whole run, with targets within ±0.24 ms of the content phase and slack peaking at 8 ms against the 31 ms cap. See [frame-rate matching](../../docs/FRAME_RATE_MATCHING.md).
- **Review of v13 (independent agent, code plus a v12/v13 replay harness).** No blocking defect.
  - The steering is a stable first-order loop that leaves a 3e offset for a steady estimate error e.
  - Slots that are steered out of range fall into the existing re-phase.
  - phase_us is never stale, and C truncation adds at most a few µs.
  - Trade-offs:
    - a quarter of the content-time jitter now reaches the slots, so maximum slack rises slightly (2.43 against 2.10 ms in simulation) and pull-in and push-out fire more often;
    - the `bias` test's upper bound is margin + 4e where margin + 3e would be exact;
    - the `startup` test ties the lead to content time, the loop's own reference, which is the most favourable case for the steering.

**Revision 12 (2026-12-04): fixes for the review of v11; 0007 and 0009 change, and 0000–0006 and 0008 are byte-identical.**
- Finding 1 (mitigated, not fixed): every content update on the lock path releases the pending update's synthesized hold before it gets its own target, so a merged update carries the new slot or none. Slots lie at most `interval − 1 ms − 1 ms margin` ahead (`get_max_slack()`), not one full interval. The merge still replaces the held frame's plane assignment. If the next update is ready before the held one posts, the held frame is still not shown. The cap leaves only about 0.5–1.5 ms against the render-time spread. Such drops are not counted.
- Finding 2: the lock step uses the second-largest lead of the measuring window and is capped at the same bound. The pull-in window is seeded with the actual slack at lock and re-phase.
- Finding 3: `reset_frame_repeats()` unlocks through `unlock_content_cadence()`, which releases a pending synthesized target.
- Finding 4: a non-content update merged into a pending update keeps the pending update's KMS ready time. This also applies to pending updates that are not held.
- Finding 5: new unit cases push-out, spike and latency. far-ahead checks the exact bound, and rate-change adds lead spikes while measuring. 21/21 pass under a stub build of `meta-kms-utils.c`. Reverting the far-ahead bound, the lock cap, the slack seed or the robust lead each fails at least one case. Findings 1, 3 and 4 live in `meta-kms-impl-device.c`, which the stub build does not compile, so they have only a syntax check and review. The full Mutter build runs on the build host.
- The version is `+vrrrepeat12`.
- **Review of v12 (independent agent, code only).** No blocking defect.
  - Finding 1 above is a mitigation.
  - Push-out can place a slot up to 0.5 ms past the slack bound.
  - 0008 arms at target − vblank, where stock uses target − (vblank + evasion), so flips land a constant 1.3–2 ms after the slot.
  - The ready-time change and the release-before-merge path were judged correct, and the slack arithmetic has no overflow or off-by-one.
  - Nothing in 0000–0009 acts before outputs exist, so the start-up "No modes available" is not plausibly caused by the series. A connector-probe race at session hand-off is suspected, not established.
- **Measured (Dec 4):** all pre-registered gates passed on the single corrected attempt. Within 1 ms: 80–93% at 24/25/30/60 fps (stock 13–45%). The median latency is +2.5–4.4 ms, below v11 at every rate. The 30 fps p95 latency is 27.4 ms (stock 8.4 ms) and is not explained yet; see [frame-rate matching](../../docs/FRAME_RATE_MATCHING.md).

**Revision 11 (2026-12-04): adversarial-review fixes to revision 10; 0006 is new, 0007 replaces 0006, 0008 replaces 0007, and the changelog moves to 0009.**
- **Review of v10 (independent agent, against the code).**
  1. HIGH: an off-grid update merged into a held one inherited its slot, so it was dropped or delayed by one interval. A 25 to 60 Hz change could freeze for about 80 ms.
  2. HIGH: the lock took any steady fullscreen VRR client, including games.
  3. MEDIUM: cursor-only updates merged into a held update wait for its slot.
  4. MEDIUM: v10's 0007 changed the deadline rule for client (commit-timing) targets too.
  5. LOW: an unlock left a pending synthesized target in place.
  6. LOW: there was no atomic or monotonic-clock gate, and the frame that toggles VRR could be held.
  7. LOW: pull-in can move a slot closer to a pending frame repeat.
  8. Unit tests did not cover these paths.
- **Fixes.**
  - Finding 1: an update off the cadence returns no slot and releases any held slot of the pending update, so both are posted as soon as possible. The deadline is measured from the last slotted update, and a far-ahead slot is limited to one interval.
  - Finding 2: the lock now reads frame-clock dispatch times (0006), not ready times. The lock needs 8 consecutive dispatch intervals within 1 ms of one another; content whose pace varies by more, typically games, does not lock. A frame-capped game that is that steady would lock.
  - Finding 4: the deadline override moved from `meta-kms-crtc.c` (stock again) to `ensure_deadline_timer_armed()` (0008), and it applies only to the cadence lock's own slot.
  - Findings 5 and 6: an unlock clears the pending synthesized target. The lock needs the atomic path, a monotonic clock and a valid mode. An update carrying CRTC property changes unlocks and is not held.
  - Finding 8: kms-utils unit cases cover the pure controller only (far-ahead, fast, game, late, phase, rate-change, stall, steady and stray). They do not cover push-out or the impl-device glue. The implementation agent reported mutation checks, but no receipt is kept.
- **Left as documented limits.** Finding 3: cursor-only updates still merge and wait at most one slot's slack. Finding 7. Content steadier than 1 ms that is not video could still lock.
- The version is `+vrrrepeat11`. No new exported symbols.
- **Review of v11 (independent agent, against the code; open, for revision 12).** No blocking defect.
  1. MEDIUM: a new content update may become ready while the previous one is still held, because a slot may lie up to one interval ahead. The new update then re-phases, and the merge keeps the old slot, which no longer equals `slot_us`. The update falls back to the stock deadline and is posted at once, so the held frame is never shown. Fix: release the pending synthesized hold for every new content update, and bound the lead below one interval.
  2. MEDIUM: the lock step targets the largest lead seen while measuring, with no far-ahead cap. The pull-in window is seeded with the margin, so one slow composite during measurement can add up to one interval of latency for about 144 updates.
  3. LOW: `reset_frame_repeats()` resets the lock without releasing a pending synthesized target.
  4. LOW: a cursor-only update merged during a hold clears the held frame's KMS ready time.
  5. LOW: the unit tests miss push-out, a lead spike during measurement, and the impl-device glue.
- **Measured (Dec 4):** all pre-registered gates passed. Within 1 ms: 83–93% at 24/25/30/60 fps (stock 12–45%), for +2.6–4.5 ms median latency; see [frame-rate matching](../../docs/FRAME_RATE_MATCHING.md).

**Revision 10 (2026-12-04): 0007 makes the deadline honour 0006's targets; the changelog moves to 0008.**
- **Cause [measured, two probe-only 30 fps runs on v9].**
  - 0006 assigned a target to 1,188 of 1,196 frames, 2.1 / 3.9 / 16.5 ms (p5 / p50 / p95) after each became ready.
  - The atomic commit nevertheless followed 0.08 ms after ready, in the same KMS-thread wake. On each frame drmWaitVBlank succeeded (all 1,288 calls) and timerfd_settime armed the deadline timer for a time already due.
  - In `meta_kms_crtc_determine_deadline()` the VRR path applies a target only beyond one refresh after the last vertical blank, so that estimate lay at or beyond each target. With no cursor motion the update was then posted as soon as possible.
- **Fix:** 0007 honours a target whose deadline is still ahead. The kernel already keeps a flip from cutting short the refresh in progress.
- The version is `+vrrrepeat10`.
- **Measured (Dec 4):** all pre-registered gates passed. Within 1 ms: 79–90% at 24/25/30/60 fps (stock 13–42%). See [frame-rate matching](../../docs/FRAME_RATE_MATCHING.md).

**Revision 9 (2026-12-04): phase-locked presentation (new 0006; the changelog moves to 0007).**
- **Cause [measured, stock trace, FFmpeg +rogdv4.4].** At 30 fps, client commits are even, but the shell's GPU composite takes 3.81 / 5.13 / 6.70 ms (p5 / p50 / p95). The KMS thread commits 0.1 ms after the render fence, so that spread reaches the flip. The kernel's synchronous framebuffer bind (0.86 / 1.85 / 2.82 ms on stock) is already gone with 0000 (0.04 / 0.06 / 0.12 ms on v8). commit_work to arm remains at 0.59 / 1.26 / 1.98 ms on v8.
- **Fix:** 0006 holds steady VRR content to its slot, so the GPU composite time no longer moves the flip. It adds up to about 1 ms plus the render-time spread of latency, for steady VRR content only.
- **Not yet measured:** the controller's unit tests pass under a stubbed macOS build only. Neither the Mutter build nor the Lab5 window has run yet.
- The version is `+vrrrepeat9`.

**Revision 8 (review fixes; no change to cadence logic):**
- 0005: `meta_kms_discard_pending_page_flips()` now flushes the KMS thread's callbacks before it returns. The repeat assignment's buffer reference is released on the main thread. When onscreens were rebuilt, that release could run after `gbm_surface_destroy()` and release a gbm_bo to a freed surface.
- 0000: `meta_drm_buffer_share_fb_id()` fails with an error instead of leaving a buffer with no framebuffer. The commit message notes that a scanned-out DMA-BUF keeps its framebuffer for the client buffer's life.
- 0004: the guard is described as empirical.
- The version is `+vrrrepeat8`.

**Revision 6:** an entry also goes as soon as its gbm_bo is destroyed.
- `meta_gbm_bo_set_destroy_notify()` in `meta-egl-gbm.c` shares the gbm_bo user data that keeps its EGLImages.
- The onscreen registers it for each cached gbm_bo and clears it before it drops the table and destroys the surface.
- This closes a review finding: a gbm_bo destroyed while the surface lives could be followed by a new one at the same address and with the same GEM handle, which would present the old framebuffer. The GEM-handle check is gone.
- The version is `+vrrrepeat6`.

Superseded by revision 7 before its window.

## Revision 3 (2026-12-03): fixed collision margin

**[measured]** vrrrepeat2 was measured in an unattended window on 2026-12-03 and rolled back.
- Film-rate collision holds fell from 54% (same-boot stock) to about 12%.
- 25 fps still got three flips per frame: within 1 ms was 34.8%, against 92% on Nov 30.

**Cause.** Patch 0004 passed the measured flip evasion as the collision margin. Flips are already committed that far ahead, so slow commits counted twice and pulled 25 Hz (phase 19.2 ms) into the repeat band.

**Fix (0004).**
- The margin is now `get_vrr_collision_margin()`: the vblank duration plus a fixed 800 µs guard.
- `meta_kms_crtc_get_flip_evasion()` is still used for the repeat deadlines in 0005.
- 0006 bumps the test version to `+vrrrepeat3`.
- 0001–0003 and 0005 are unchanged.

Not yet built or measured.

## Target and rollback (read-only inventory, 2026-11-29)

- **Installed on the laptop** (fleet operator, read-only):
  - `mutter`, `libmutter-51-0`, `gir1.2-mutter-51`, `mutter-common` and `mutter-common-bin` at `51.0-1ubuntu3+nativehdr17`. That is the same base as this series.
  - `libdisplay-info3` `0.3.0-1+nativehdr17`, amd64 and i386.
  - GNOME Shell `51.0-2ubuntu3`.
  - No holds and no cached `.deb`s.
- **Stale pin:** a `rog-panel-mutter-version` APT preference still pins `nativehdr15`. The test install needs its own version pin, and rollback restores that preference file exactly.
- **Rollback set:** those seven nativehdr17 registry files, retained privately before any new publish.

## Review (2026-11-29)

An independent adversarial review found these, and the patches here contain the fixes:

- **Blocking.** A failed repeat could orphan a deferred content update and stall the output.
- **Repeat spacing.** A repeat landing within one refresh of the next content could delay that content.
- **Use-after-free.** The device-enumeration error path could read a freed CRTC.
- **Brittle interval estimate.** One dropped frame disabled repeats for four frames. There was no upper bound on T, so a slow caret got 32 flips. The estimate is now a median with single-outlier rejection, and repeats are off below 16 Hz.
- **Minor.**
  - A missing deadline timer is now logged.
  - A repeat now carries a 1×1 damage clip.

The atomic-subclass check in the generic impl-device remains a layering note for upstream review. The review found the buffer references, the feedback attribution, the cancellation paths and the arithmetic sound, and found fixed-refresh and windowed paths unchanged. **[measured, compiler]** The revised series (Mutter commits ending `0d30b12` in that run) built in the same loop with `-Dwerror=true` and no warnings. It passed `kms-utils` and the three frame-clock tests 4/4, including the new `vrr-content-interval` case (private logs sha256 `e8b21146…`, 2026-11-29). The status below is for the pre-review series.

## Status (2026-11-29, before review fixes)

- **[measured, compiler]** The series built in the container loop `tools/build-ubuntu-mutter-loop.sh`, run by the fleet operator on a non-Raft build host.
  - Repository commit `55b31f44`; image `ubuntu:stonking`, digest `ed2128ea…`.
  - Both trees reconstructed and matched their pins.
  - The build used `-Dwerror=true` and emitted no warnings.
  - `kms-utils`, `frame-clock`, `frame-clock-passive` and `frame-clock-timeline` passed 4/4, including the five new `vrr-frame-repeat` and `vrr-repeat-deadline` cases.
  - The unmodified tree passed the same 4/4 in a separate run.
  - The logs are private (sha256 `b4facbb4…` for the H2 run, `bd4f3b5e…` for the baseline).
- **Not established:**
  - The KMS-thread state machine has not run: the vkms tests are not built in this configuration.
  - No hardware run yet. In particular, it is unmeasured whether i915 treats a same-buffer atomic flip as a VRR frame push.
  - Not reviewed adversarially, not packaged, not installed.
  - It moves to `patches/ubuntu-mutter`, with `SHA256SUMS` and `sources.json` updated, only after the attended measurement shows even holds.
