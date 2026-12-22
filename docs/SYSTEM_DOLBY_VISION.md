# Shared Dolby Vision display management on Ubuntu

## Where the grade is applied

The decoder exposes Dolby reconstruction data and a raw reference processing unit (RPU) for each frame. The existing libplacebo adapter carries the reconstruction data, but its stock rendering API has no input for the full RPU and a target display mapper. The patched adapter keeps the bytes with the frame. The renderer reconstructs the BT.2020/PQ RGB image, calls the provider with the frame’s own metadata and destination display, and uses its output before final scaling and encoding. Successful mapping bypasses the generic highlight mapper. Unsupported inputs can take the ordinary rendering path. A provider error fails the render.

The new renderer has a distinct SONAME, `libplacebo.so.360rog1`, and distinct exported symbols. A process may load it alongside Ubuntu’s stock libplacebo. Installing the provider alone does not change existing binaries. Clients must use the matching frame and rendering interfaces.

## Clients

| Ubuntu client | Destination | Normal entry point |
|---|---|---|
| Installed mpv `0.42.0-0ubuntu0+rogdv5.5`, gpu-next | Physical display target; native 4K Profile 7 FEL path | `mpv --vo=gpu-next movie.mp4` |
| Installed GtkVideo widget, GTK `+rogdv6` | Display target of each realized view, including views sharing a media stream | Open a local Profile 5 video in an application using GtkVideo |
| Installed GNOME Showtime `+rogdv5.13`, sink `+rogdv5.7` | Per-surface GTK target for a GStreamer movie | Open the video in Showtime |
| FFmpeg 8.1.2, libplacebo video filter | Explicit export target, because a filter graph can run without a display | Example below |

The installed client versions above were checked read-only on November 20.
They do not establish fresh playback acceptance. The browser currently resolves
stock WebKit after the November 18 update; its current-source replacement and
the GStreamer consumer refresh are [in recovery](UBUNTU_UPDATE_RECOVERY.md).
This recovery does not change the installed mpv package.

### Enhancement-layer composition reporting

The private ABI 387 candidate reports enhancement-layer composition from the
renderer after successful output. It preserves each composition result with
its mixer cache entry and identifies the source frame that supplied the
reported picture. mpv patch 0021 uses that result for
`native-dovi-target-state` and the fresh and reused counters in
`native-dovi-import-state`. A base-only render, a failed render, and a layer
attached without being used do not attest composition. When frames are mixed,
the report names the current frame or, if its share was negligible and it was
skipped, the frame that contributed most.

A minimal enhancement layer (MEL) has an exactly zero residual, so there is
nothing to compose: its base layer is the full reconstruction. For such a
picture `enhancement-layer-composed` and `enhancement-layer-zero-residual` are
both true, whether or not the provider accepts the frame, and the fresh and
reused counters exclude it. The renderer classifies the residual only when it
calls the Dolby mapper. A render that bypasses the mapper, for example for an
ICC profile, debanding or a source shader, reads false for a minimal layer.

The mapping provider requires the current picture's Level 1 metadata to
prepare its display grade. It deliberately declines a frame without Level 1
and preserves the renderer's fallback. The CCM 001 renderer can reconstruct
the picture before that decision, including when the provider declines it.

The import state reports CCM 001 dispatch counts and completed GPU timer
samples. Use differences in GPU nanoseconds and sample count over a sequence.
A timer result can arrive after the render that submitted it, and the fused
shader fallback remains covered by the ordinary renderer passes. For VA-API
imports the state reports the DRM modifiers of each referenced DMA-BUF object
for each decoded layer. An explicit linear modifier is zero.

The source candidate requires the updated ABI 387 SDK header. Binaries built
with that header preserve the earlier mapping-dependent behavior on older
ABI 387 runtimes through the optional renderer symbol. The new counters are
unavailable with those runtimes. A [headless Intel VA-API run](../evidence/mpv-composition-report-vaapi-20261221.json)
attested every render and read both layers' modifiers. A [headless NVDEC run](../evidence/mpv-composition-report-nvdec-20261222.json)
on the RTX 4080 attested every render of the same clips. Acceptance on the ROG's
desktop and physical display is pending.

### One system mpv for native launchers

The system-player contract candidate is mpv `0.42.0-0ubuntu0+rogdv5.2`. It adds the read-only `native-dovi-api-1` token to the enabled-features line of `mpv --no-config --version`. A launcher can query the actual selected binary, including an explicit override, before advertising native Dolby formats. A failed or missing probe does not prevent launching that binary. `+rogdv5.2` was installed on November 11 and has since been replaced (below). [Source replay and focused IPC qualification](../evidence/mpv-system-player-contract.json).

The read-only IPC property `native-dovi-target-state` contains `active`, `generation` and, from `+rogdv5.7`, `enhancement-layer-composed`. Active means automatic physical-target eligibility, and a matching successful rendering record is still required before reporting a mapped Dolby picture. Target transitions and video-output teardown notify observers. A source change discards previous success facts. `video-target-params` continues to describe the encoded signal, whose maximum can differ from the physical panel peak.

**An idle window before the first title (`+rogdv5.4`).** plurx-player 0.5.0 opens mpv's window idle and loads the title afterwards. With colour hints enabled and no video yet, mpv set no hint, so the idle window presented on an sRGB Vulkan swapchain. The NVIDIA 615 Vulkan WSI then created its own colour-management surface for the window. The first video frame's `wp_color_manager_v1.get_surface` failed with "surface already requested", and Mutter closed the connection before any picture. [Patch 0008](../patches/mpv-fel-system-dv/0008-keep-describing-a-Wayland-Vulkan-window-colour-without-a-hint.patch) makes mpv describe a Wayland Vulkan window as sRGB itself whenever it has no hint or no video. The swapchain therefore stays pass-through, and the driver never takes the surface's colour management. That also covers `--target-colorspace-hint=auto` when the display target becomes known after the first frames. Other contexts keep their previous behaviour. The bundled mpv 0.41 in plurx-player 0.4.1 already behaved this way for idle windows. On the ROG desktop, the plurx sequence (idle window, then `loadfile`) failed with `+rogdv5.2` and played Profile 7 FEL, Profile 5, HDR10 and SDR clips with the fix. Plain `mpv FILE` was unaffected. `+rogdv5.3`, installed first, covered only an idle window with explicit hints.

**A dead Wayland connection no longer pins a CPU core (`+rogdv5.5`).** Once the Wayland display is in a fatal error state, `wl_display_prepare_read()` keeps failing and `wl_display_dispatch_pending()` returns -1 without dispatching anything. mpv's video-output thread looped on them at 100% CPU, never reached its POLLHUP handling and ignored SIGTERM; a plurx Player held a laptop GPU for 15.5 hours this way after Weston ended the connection. [Patch 0009](../patches/mpv-fel-system-dv/0009-stop-dispatching-Wayland-events-after-a-fatal-display-error.patch) checks the three display calls through one helper, logs the protocol error (code, interface, object id), asks the player to close, and keeps sleeping on the wakeup pipe meanwhile. On a headless Weston with a lavapipe Vulkan swapchain, a protocol error left the unpatched tree at 102% CPU with SIGTERM ignored, in both playing and paused states; the patched tree exited at once. Killing the compositor already ended unpatched mpv through the POLLHUP path, so that case did not reproduce the spin. Upstream mpv master has the same loop, so the patch is upstreamable.

**A fresh success record after every reset (`+rogdv5.6`).** The VO logged its physical-target success record once per render generation. A seek or a new file resets the frame queue and the provider without changing the generation, so a plurx Player session re-created mid-title never received the fresh record the `native-dovi-target-state` contract requires, and its EL pill stayed off. [Patch 0010](../patches/mpv-fel-system-dv/0010-log-a-fresh-Dolby-success-record-after-each-reset.patch) clears the logged flag at that reset; the record still prints only from a successful private map. The patched tree compiles and links warning-free on native x86_64 ([compile receipt](../evidence/dv-owner-recreation-el-pill-20261125.json)); its [changelog overlay](../packaging/system-dv/mpv-042-ubuntu-fresh-success-record.diff) produced `+rogdv5.6` from the `+rogdv5.5` source package. It was installed on the ROG on November 25 with the release tooling, and rollback is `+rogdv5.5` ([install receipt](../evidence/mpv-rogdv56-install-20261125.json)). In the owner's attended re-check, a session re-created by a seek kept the EL pill. [Observation and limits](DV_FALLBACK_REPRODUCTION.md#owner-attended-session-re-creation--the-el-pill-not-the-mapping).

**Enhancement-layer composition as a level (`+rogdv5.7`).** The success record attests a successful private map, not that the enhancement layer was composed, and it is logged once after each reset. A client that showed an EL fact from it could not clear that fact when the layer was lost while mapping still succeeded. [Patch 0011](../patches/mpv-fel-system-dv/0011-report-enhancement-layer-composition-as-a-level.patch) adds `enhancement-layer-composed` to `native-dovi-target-state`. Each queued frame records, when the presenting renderer reads it, whether it was privately mapped on the physical path with libplacebo's `enhancement_layer_composed` flag set; the level is the record of the frame covering the presented instant (the latest at or before it), which every mixer reads. A redraw from the mixer cache, including a pause after interpolation, therefore keeps its own frame's value. A failed or blank render, a queue error, a frame-queue reset and a generation change make it false, and each change notifies observers. The renderer's reset callback does not name the frame it read without mapping, so that clears every frame of the render not yet attested; next to such a frame the level can under-report, never over-report. It implies `active` and does not distinguish a full layer from a minimal one. (With the [renderer report](#enhancement-layer-composition-reporting) of the revised patch 0021 it no longer implies `active`.) plurx Player's EL pill reads it for the native renderer. The patched tree compiles and links warning-free on native x86_64 ([compile receipt](../evidence/mpv-el-composition-level-compile-20261125.json)), and its [changelog overlay](../packaging/system-dv/mpv-042-ubuntu-el-composition-level.diff) produced `+rogdv5.7` from the `+rogdv5.5` source package with patches 0010 and 0011. It was installed on the ROG on November 25 with the release tooling, and rollback is `+rogdv5.6` ([install receipt](../evidence/mpv-rogdv57-install-20261125.json)). The attended check of the EL pill is pending.

**Full or minimal enhancement layer, per frame (`+rogdv5.8`).** Since libplacebo patch 0003 reports a provably zero residual as reconstructed, `enhancement-layer-composed` is true for a minimal layer too, so a client that wanted to say FEL or MEL had to wait for a whole-title scan. [Patch 0012](../patches/mpv-fel-system-dv/0012-report-whether-the-composed-enhancement-layer-nlq-is-active.patch) adds `enhancement-layer-nlq-active` to `native-dovi-target-state`. When the presenting renderer records a frame's composition, it also records that frame's `repr.dovi->nlq_active`, which libplacebo's `pl_map_avdovi_metadata` sets from the frame's RPU and which decides whether the renderer samples the layer's residual; nothing re-parses the RPU. The level is the covering frame's record, implies `enhancement-layer-composed`, and clears and notifies with it. True means a full layer (FEL), false with a composed layer a minimal one (MEL). The revised patch 0021 keeps this distinction and adds `enhancement-layer-zero-residual`, which identifies the minimal case directly. libplacebo's identity test also requires `vdr_in_max` = 2^`coef_log2_denom`, which the plurx server's scan does not, so the two can disagree on that edge. Private Weston runs recorded Gran Turismo (MEL) through EOF, Avatar (FEL) through 71%, and Can't Hardly Wait (MEL) through 84%. The observer notified no kind changes, and every recorded drop-counter sample was zero. That coverage was accepted for release validation on November 29. The two tails remain unmeasured. plurx Player 0.5.7's pill follows the live level and flags disagreements with the server's whole-title scan ([measurement receipt](../evidence/mpv-el-nlq-level-20261127.json)). `+rogdv5.8` was built on the ROG from the `+rogdv5.5` source package with patches 0010–0012 and the [changelog overlay](../packaging/system-dv/mpv-042-ubuntu-el-nlq-level.diff); its relations and files equal the installed `+rogdv5.7+depfix2`, and it pins the installed libplacebo `-4`. It was installed on the ROG on November 27 through the project's APT channel (the forge Debian registry, effort E-96C3E3B252) with `apt-get install --only-upgrade mpv`, not with dpkg; `dpkg --audit` and `dpkg -V mpv` are clean, and rollback is the retained `+rogdv5.7+depfix2` package. plurx Player 0.5.7-1, whose pill reads the level, was installed through the same channel the same day (rollback 0.5.6-1). The attended check is the owner's.

### PipeWire passthrough and PCM fallback

Patch 0013 waits for a PipeWire link from the encoded stream. A latency
notification can arrive before WirePlumber rejects an incompatible route,
which made stock mpv repeatedly reopen the same encoded format. An
initialization failure now reaches the existing PCM fallback. Reconnecting
the decoder output clears the outstanding encoded-format request so the
audio output can pull PCM from the replacement decoder.
[Patch 0013](../patches/mpv-fel-system-dv/0013-fall-back-to-pcm-when-an-encoded-stream-cannot-link.patch) · [Proposed 5.9 changelog overlay](../packaging/system-dv/mpv-042-ubuntu-pipewire-pcm-fallback.diff).

Patch 0014 keeps the registry listener for the life of an encoded output.
When PipeWire reports that its active link has been removed, mpv reopens
the output and negotiates against the selected route.
[Patch 0014](../patches/mpv-fel-system-dv/0014-reopen-PipeWire-output-after-loss-of-an-encoded-link.patch).

Patch 0017 gives that encoded wait its own deadline. Patch 0013 kept
mpv's 50 ms initialization deadline, which suits PCM's first latency
notification but not a session-manager link. On the ROG speaker route
under a CI build (load average about 17), a TrueHD stream's link arrived
after 50 ms. mpv destroyed the stream mid-link, WirePlumber logged
"some node was destroyed before the link was created", and mpv opened
the same `spdif-truehd` stream on PulseAudio instead of reaching the PCM
fallback. An idle laptop linked in about 7 ms. Encoded initialization
now waits up to three seconds. A rejected route still ends the wait at
once with a stream error (WirePlumber 0.5.17 reports "no target" and an
incompatible passthrough target this way). A link that appears and then
fails ends the wait as a success; the later stream error reloads the
output. PCM keeps 50 ms. The wait runs on mpv's core thread, so a session manager
that neither links nor errors, such as one that is restarting, now
holds playback and IPC for up to three seconds instead of 50 ms. The cause is inferred
from code and journal timing; mpv's log for the failing start was not
captured. plurx Player separately requests PipeWire when PipeWire
reports its route. With that pin (Player 0.5.16), a loaded TrueHD start
on the ROG on 2026-12-18 (load average about 5) logged the same
WirePlumber message and fell back to PCM on PipeWire instead, losing
passthrough the same way (again inferred from code and journal timing;
mpv's log was not captured). The patch compiles warning-free. An
unpublished package of the 5.10+apt1 source plus 0017 changes code only
in the PipeWire output's init deadline: a rebuild of the unchanged
source in the same environment matched the shipped 5.10 function for
function ([receipt](../evidence/mpv-encoded-link-deadline-20261218.json)).
The full series 0001–0021 built warning-free as `+rogdv5.11` with the
same inputs; its Depends and linked libraries equal the shipped 5.10's.
On the ROG it kept TrueHD passthrough on PipeWire for a 1 h 41 min
prepared-HLS run that started at load average 10, and reopened
correctly after an encoded-link loss. It was published to the project
APT channel on 2026-12-19; `+rogdv5.10+apt1` is the rollback
([receipt](../evidence/mpv-rogdv511-publish-20261219.json)). That start
linked within 50 ms, so a loaded-start A/B showing that the longer
deadline is needed has not run yet.
[Patch 0017](../patches/mpv-fel-system-dv/0017-wait-for-an-encoded-link-as-long-as-the-session-manager-needs.patch).

In the private Linux bench, forced AC-3 and TrueHD each reopened once as
PCM and delivered their 5.1 layout. With the selected-sink policy loaded,
a PCM-only default still received decoded AC-3 when a capable alternate
sink was present. The alternate received zero bytes. A capable default
received 481,280 bit-exact AC-3 source bytes. A conventional 7.1 PCM
control matched its channel layout with no fallback. The replay of the
project patch series pins the candidate source. In a separate switch from
an encoded-capable default to a PCM-only default, patch 0014 recovered one
contiguous AC-3 prefix before the switch. The same mpv process reopened
once as PCM, matched the expected channel matrix and reached EOF. The old
sink received zero bytes after PCM resumed. The startup-only control
failed to open PCM. The 5.9 Debian source package built and freshly extracted
with all 902 tracked source files and their modes matching the project
replay. Real-title Cinema and receiver acceptance remain open. [Startup receipt](../evidence/mpv-pipewire-pcm-fallback-20261128.json)
· [Route-switch receipt](../evidence/mpv-pipewire-midplayback-pcm-20261128.json).

The 5.9 project binaries built with the retained 5.8 dependency set. All
three package file lists and dependency fields matched 5.8 after accounting
for the version bump. The packaged mpv passed bit-exact AC-3 on a capable
default and reopened decoded PCM on a route switch. It also resumed a
TrueHD stream after pause and after seeking to three seconds. The captured
post-action IEC 61937 payloads are contiguous source spans. The same 6,192
TrueHD tail bytes were absent from the ALSA capture and a control that sent
raw TrueHD through FFmpeg's MAT muxer alone. The same packaged mpv
delivered 5,904,384 E-AC-3 JOC bytes and 6,598,176 DTS-HD MA bytes
bit-exact through IEC 61937. These tests used named codec vectors in the
private graph.
[Dolby test vector](https://ott.dolby.com/DISC/assets/54bfa462-f806-4b77-a303-5f8255be9847/channel_ID_voices_514_768.mp4) ·
[FFmpeg DTS regression fixture](https://fate-suite.ffmpeg.org/dts/).
[Binary and transport receipt](../evidence/mpv-pipewire-debian-binary-20261128.json).

Cinema's former route update reselected the current audio track, which
triggered a refresh seek during DTS-HD MA playback over muxed HLS. Removing
that reselect stopped the seek. Clearing `audio-spdif` still restarted the
already active PCM decoder and produced a 3,282-frame mismatch. Patch 0016
keeps the decoder and its queued PCM after fallback while the new policy
lacks an encoded format for the playing track. A policy allowing that
track’s encoded format still reopens the decoder.

With the private mpv `0.42.0-0ubuntu0+rogdv5.9+matbench2` package and the
corrected Cinema launcher, all eight channels matched the 48 kHz reference
over 156,672 and 157,696 consecutive frames in controlled runs. A third
run through Cinema's PipeWire monitor matched 132,096 frames. All three
kept one PCM decoder, performed zero refresh seeks during the PCM
interval and restored exact DTS-HD MA passthrough spans in the same
process. These checks cover the software policy update after PCM began.
Attended HDMI receiver testing is deferred.
[Patch 0016](../patches/mpv-fel-system-dv/0016-keep-pcm-when-passthrough-is-unavailable.patch).

### Dolby carrier boundaries on seek

[Patch 0018](../patches/mpv-fel-system-dv/0018-finish-active-Dolby-carrier-periods-on-seek.patch)
covers a flushing seek on a running PipeWire E-AC-3 or TrueHD stream.
A pull request for samples can end partway through an IEC 61937 burst.
Reset previously discarded its remainder and deactivated the stream.
The new path finishes that one period, drops queued old audio and keeps
the link active. A slow refill adds zero-filled whole periods. Paused
seeks, device changes and teardown retain the hard reset. Patch 0018 moved Dolby reads to
the control loop to avoid submitting empty buffers on lock contention.
That also made delivery wait for a busy loop.

[Patch 0019](../patches/mpv-fel-system-dv/0019-keep-Dolby-pulls-on-the-realtime-thread.patch)
returns delivery to the real-time callback. It reserves one pull rounded
to whole bursts, capped at 8192 frames rounded up. A seek revokes unstarted
bursts. The callback completes the exposed tail and fills a slow seek in
whole silent periods. The delay reader retries if a concurrent pull moved
reserved data into playback. Only the reader retries.

The [timing comparison](../evidence/mpv-dolby-realtime-20261218.json)
used the same two absolute seeks with and without a test-only timer that
blocked the control loop for 85 ms every three seconds. Record the time
between successive PipeWire queue trace messages and inspect receiver
preamble spacing separately. A prompt callback can still carry padding.
The standalone audio builds used a virtual receiver and a separate HDMI
check. Neither establishes uninterrupted decoded sound at a TV.

The [bench record](../evidence/mpv-dolby-seek-20261218.json) separates
the simulated pull output from an ALSA file receiver. For a gated pull
test, capture the returned interleaved carrier from its first preamble.
Record the frame count at each seek, and save independent file-output
references for continuous playback and each restart. Check the bytes with
[the capture verifier](../tools/check_dolby_seek.py).

```sh
python3 tools/check_dolby_seek.py eac3 capture.bin continuous.bin \
    --seek 1347584 from-4s.bin --seek 1736704 from-9s.bin
```

The verifier accepts complete idle periods (zeros, or pause bursts after
patch 0024) between matching payloads.
It cannot establish receiver lock. A physical ALSA capture includes startup
padding and has a different origin from the gated test. Do not substitute
its wall clock for a pull frame count. These source tests used local files
and do not establish HLS segment continuity.

### Verify Dolby seeks offline

[Patch 0020](../patches/mpv-fel-system-dv/0020-align-Dolby-seeks-to-pull-boundaries.patch)
aligns queued flushing seeks during active Dolby playback with the end of
an audio pull. One 4096-frame request can start two 3840-frame TrueHD
periods. If the queue was just reset, even a 2 ms refill can therefore
produce 40 ms of silence. The player waits up to the last pull duration
(21.33 ms at 4096 frames and 192 kHz) before starting the seek. Later
queued requests keep the deadline. The audio callback never waits for
the player. Pause, automatic stepping and non-flushing seeks bypass this
wait. A refill slower than the available interval can still require padding.

Use a virtual PipeWire receiver with an ALSA file sink at 192 kHz and
16-bit little-endian samples. Capture eight channels for TrueHD or two
for DD+. Use a 12.5-second stereo 48 kHz fixture with identical 500 Hz
sines, peak 960 in signed 16-bit samples. Fade in from 0.25 to 0.40 s
and out from 12.10 to 12.25 s. Encode with FFmpeg TrueHD or E-AC-3
at 256 kbit/s for DD+. Confirm passthrough. Send absolute exact seeks
from 7 to 4 seconds and then from 6 to 9 seconds. Save the player events
separately to confirm both jumps. For stress, the bench build blocks its
control loop for 85 ms every three seconds. No delay is in the patch.

Run [the fixture verifier](../tools/check_dolby_tone.py) with FFmpeg
on the path. No TV, microphone, login session or physical sound output
is needed.

```sh
python3 tools/check_dolby_tone.py truehd truehd.raw
python3 tools/check_dolby_tone.py eac3 eac3.raw
```

The verifier checks whole periods starting at the first sync word.
It extracts the small 40-sample units of this TrueHD fixture or DD+
bursts and decodes them. It fails on a silent carrier period or any
10 ms window below −45 dBFS at 500 Hz outside the first and last half
second. Use only these short test signals. It cannot detect every
repeat of an identical tone, establish seek accuracy on its own, or
measure a receiver's lock and speaker output. The separate byte comparison
above checks destination identity. See [digital results](../evidence/mpv-dolby-alignment-20261218.json).

### Pause bursts in Dolby carrier gaps

[Patch 0024](../patches/mpv-fel-system-dv/0024-fill-Dolby-carrier-gaps-with-IEC-61937-pause-bursts.patch)
fills carrier gaps with IEC 61937 pause data-bursts instead of zeros. IEC
61937 defines the pause burst for exactly this: keeping a receiver's link
through a gap in an encoded stream. Before the patch, a slow seek refill or a
lock miss sent whole periods of zeros, and an underrun deactivated the
carrier, so PipeWire received no data at all until playback restarted.

At carrier setup the patch builds one idle period from the stream format:
pause bursts repeated every 4 IEC 60958 frames, the period IEC 61937-3 and -9
recommend for E-AC-3 and MAT. Each burst is Pa, Pb, Pc (data-type 3, general
gap fill, bitstream 0), Pd = 32 payload bits, a gap length left at 0 (it is
optional), a reserved zero word and one zero frame. Both carriers store
16-bit words in IEC 60958 frame order, so one 8-word pattern serves stereo
E-AC-3 and the 8-channel TrueHD layout. Periods of 6,144 and 15,360 frames
are multiples of 4, so the next audio burst starts on a pause boundary.

A seek, a lock miss or an underrun now sends whole idle periods. After an
underrun the carrier keeps the link but does not pull again until
`ao_start()`. An idle period that has started is always finished, so audio
can resume up to one carrier period later than before: 32 ms for E-AC-3,
20 ms for TrueHD. `ao_get_delay()` includes that wait. End of stream,
a torn period, pause and reset keep their earlier behaviour; sending the
pause burst's stop form there is a separate change.

The layout comes from free sources, because the IEC 61937-1 clause was not
available: the free IEC 61937-1/-2/-3/-9 previews, SMPTE ST 339 and the
patents RE44955 and RE44466, which quote the original definition. They agree
on every field the patch sets. They disagree only on whether the gap length
counts samples or frames, and the patch leaves that field at 0.

On Linux, audio-only builds with and without the patch played to
[a virtual PipeWire receiver](../tools/pw_iec61937_receiver.c) that writes
each passthrough buffer verbatim. A pipe stall of about 2.75 seconds was
filled entirely with pause bursts, 86 E-AC-3 periods or about 136 TrueHD
periods. Without the patch, the player sent nothing during the stall and
filled TrueHD seek gaps with zero periods. All ten patched E-AC-3 captures
passed `--require-pause --strict-period`. Some TrueHD captures from both
builds had a period cut short by whole 256-sample steps. The player had
queued the missing samples, and they were lost before reaching the file on
this non-realtime bench. A rerun on December 21 used a receiver that copies to
a memory ring and writes from its main loop. The ring dropped nothing, yet
whole graph cycles were still lost in both codecs. The losses hit three of
eight captures without the patch and one of four from an older build, and none
of eight with it. So the loss needs neither disk writes on the realtime
thread nor this patch. Missed cycles without realtime scheduling is the likely
cause, not proven.
[Runs, controls and limits](../evidence/mpv-pause-burst-linux-20261219.json).

[On a Hisense television](../evidence/mpv-pause-burst-hisense-20261221.json),
test builds with and without the patch each played one seek clip and one stall
clip per codec from the laptop, judged by its microphone. Apart from the first
second and the deliberate pause or stall, no clip showed the tone drop by more
than 10 dB for 100 ms or longer. After a stall, the tone returned 0.25 seconds
after the input resumed with the patch and 0.19 without it for E-AC-3, and 0.20
and 0.21 for TrueHD, inside the 0.2-second margin set beforehand. The patched
build sent 86 E-AC-3 and 136 TrueHD idle periods in those stalls. The seek
clips never needed one, so they show only that nothing else changed.

No click stood out, and the stall silence was no more than 1.2 dB louder with
the patch at 5-20 kHz. Steady noise there would have shown from about 20 dB
below the tone. The microphone was overdriven, though: during the silence and at
the tone's return it could not reliably detect even a planted click as loud as
the tone. Each combination was played once, and the build without the patch
happened to play first in every pair.

[The capture scanner](../tools/scan_iec61937.py) checks a file-sink capture
byte by byte. `--require-pause` fails any gap between two audio bursts that
is not covered by pause bursts, so a zero-filled capture fails it. A capture
with no audio burst always fails, and with `--require-pause` so does one with
fewer than two. Any burst that starts inside the previous burst's repetition
period fails, whether audio or pause follows:

```sh
python3 tools/scan_iec61937.py eac3 capture.raw --require-pause --strict-period
```

The patch compiles warning-free on the pinned base plus the audio patches.
A unit test feeds the scanner the exact 16-byte idle unit the patch repeats,
between synthetic audio bursts for both formats, and it passes. A check on
an AV receiver is still pending; the television check above is by microphone
only.

### TrueHD MAT timestamps

The IEC 61937 muxer packs TrueHD access units into MAT frames, 24 units to
a frame, and returns a frame while writing the unit that starts the next
one. mpv's `ad_spdif` gave each returned burst that packet's timestamp, so
every MAT burst was labelled about one frame late. mpv starts and
synchronises audio from these labels, so with TrueHD passthrough it
started audio one frame (20 ms) after its start for decoded audio of the
same file. E-AC-3 in six-block frames, AC-3 and DTS write one packet per
burst and keep the packet's timestamp.

Patch 0022 labels each TrueHD burst with its own first unit, the unit that
returned the previous burst. Unit times come from the TrueHD
`input_timing` sample clock that the muxer itself lays frames out by,
counted from the previous unit. A container timestamp more than 2 ms off
that clock re-anchors it; 2 ms covers two 1 ms-rounded Matroska stamps and
a parser giving a unit its neighbour's stamp. Passthrough therefore follows
timestamp steps and jumps over 2 ms. mpv's decoder wrapper follows steps
over 1 ms, so a step or first-stamp error between 1 and 2 ms is followed
by decoding but stays on the clock with passthrough. This covers multi-unit
Matroska blocks, where most units carry no timestamp. Units written
before the first timestamp after a reset are timed back from it. Review
rejected three earlier versions:
- one summed burst durations and hid jumps;
- one used packet timestamps alone and was a frame late with multi-unit
  blocks;
- one re-anchored only beyond 0.1 s and ignored smaller steps (a 3 ms
  slack that followed was narrowed to 2 ms by a fourth review).

Patch 0023 carries 44.1 kHz-family TrueHD at 176.4 kHz, where the 192 kHz
carrier had played each 21.77 ms frame in 20 ms.

`probes/truehd-mat-pts/burst_labels.c` shows which packet returns each
burst. `probes/truehd-mat-pts/measure.sh MPV DIR` compares mpv's audio
start for passthrough and decoding at several offsets and rates. It also
checks a backward timestamp jump. With `GROUP_UNITS` and `SHIFT_AUDIO` set
to builds of `group_units.c` and `shift_audio.c`, it also checks
multi-unit blocks and a +60 ms timestamp step. With 0022 and
0023 the passthrough start equals the decoded start in every comparable
case ([receipt](../evidence/mpv-truehd-mat-pts-20261219.json)). The
receipt covers mpv only, offline, with synthetic streams.

The built `+rogdv5.12` package gives the same result on the FFmpeg the ROG
uses, in a container with null outputs. TrueHD passthrough starts with
decoded audio. From the beginning of a file, the installed `+rogdv5.11`,
run as the control, starts it 20 ms late, or 38 ms at 44.1 kHz
([package check](../evidence/mpv-rogdv512-truehd-timing-20261221.json)).
There is no HDMI output or receiver measurement yet, and the steady-state
offset is inferred.

### TrueHD MAT at end of stream

The FFmpeg 8.1.2 IEC 61937 muxer accumulates TrueHD access units in a
MAT burst. At EOF, the existing muxer left the final partial burst
unwritten. mpv also forwarded decoder EOF before emitting trailer
output as audio. Two source changes address those boundaries. FFmpeg
pads and writes a final burst when the active MAT buffer contains
payload. mpv emits the trailer output before forwarding decoder EOF.
A decoder reset still discards the previous framing state.

Replay `ubuntu-ffmpeg-system-dv` and `mpv-fel-system-dv` with
`tools/reconstruct.py COMPONENT WORKDIR` in separate task-owned source
directories. FFmpeg 0017 and mpv 0015 carry the MAT change. The full mpv
series also includes the subsequent PCM continuity fix in patch 0016.
The FFmpeg patch adapts the [upstream proposal](https://code.ffmpeg.org/FFmpeg/FFmpeg/pulls/24424)
to the two-buffer implementation in Ubuntu's 8.1.2 source. The
existing mpv 5.9 package and its changelog overlay cover patches
0013–0014. The new source pins have no assigned release versions.

In the private Cinema prototype, the existing 5.9 player with the
patched library recovered 120 of 128 access units from the Atmos
vector. The combined prototype recovered all 58,738 Atmos bytes and
all 1,869,792 bytes of the longer TrueHD vector through the virtual
ALSA receiver. TrueHD seek and pause/resume yielded contiguous
payloads. An active AC-3 route switch reopened PCM once in the same
process and matched the expected channel matrix. These runs used a
temporary library mount, a rebuilt mpv executable and prebuilt
loopback playlists. [Prototype receipt](../evidence/media-cinema-truehd-eof-20261128.json).

#### Package source replay

Reproduce the installed 5.8 build by applying the first twelve registered `mpv-fel-system-dv` patches to the pinned upstream source. Apply the existing Ubuntu packaging, live-configuration and raw-xy overlays, followed by [the system-player changelog overlay](../packaging/system-dv/mpv-042-ubuntu-system-player-contract.diff) [the idle-window changelog overlay](../packaging/system-dv/mpv-042-ubuntu-idle-window-colour.diff) [the Wayland display-error changelog overlay](../packaging/system-dv/mpv-042-ubuntu-wayland-display-error.diff) [the success-record changelog overlay](../packaging/system-dv/mpv-042-ubuntu-fresh-success-record.diff) [the composition-level changelog overlay](../packaging/system-dv/mpv-042-ubuntu-el-composition-level.diff) and [the NLQ-level changelog overlay](../packaging/system-dv/mpv-042-ubuntu-el-nlq-level.diff). The application delta belongs in the normal Debian quilt series before `dpkg-source -b`. Preserve the source archive, fresh extraction and focused IPC qualification together. Public source recipes do not carry private SDK binaries or a separately bundled launcher player. For 5.9, apply the first fourteen patches and the PCM fallback changelog overlay after the NLQ-level overlay.

Unsigned amd64 Debian builds used private version suffixes. The test
image installed the standard FFmpeg variant with its stock libavutil,
libswresample and libswscale siblings. Normal library resolution recovered
both TrueHD streams and DTS-HD MA byte for byte. Eight-channel DTS-HD PCM
matched the reference, and the active AC-3 route change reopened PCM once
in the same process. Publication and receiver checks remain open.
[Paired package receipt](../evidence/media-cinema-truehd-debian-20261128.json).

### Paused GNOME playback

On the ROG, the packaged Showtime client retained one decoded Profile 5 picture while a private GNOME monitor changed from 616 to 308 cd/m² and back. The mapper received both peaks with an unchanged 203 cd/m² reference white. GNOME’s 1280×800 PipeWire capture changed over 375,877 pixels inside the movie rectangle. The last capture matched the first byte for byte. The monitor advertised synthetic HDR capabilities, with the normal Mutter configuration, renderer and capture code. An independent late-HDR window also updated correctly on installed GNOME Shell. [Methods and measured differences](../evidence/gnome-showtime-paused-retarget.json).

The normal GtkVideo widget and Showtime both showed a subtitle while grading the
underlying Profile 5 picture. To reproduce the carrier check, prepare two
excerpts of the same length from the start of the same video, with one cue
visible at the selected frame and one outside it. This command checks the first
819 source packets against every video packet in each excerpt. It compares the
Dolby configuration, codec initialization and probed video description,
including transfer, range, primaries, matrix, pixel format and chroma location.
It then compares packet sizes and payloads in decode order, with exact rational
presentation and decode timestamps and durations. A match establishes encoded
video continuity for the checked packets. Use the capture procedure to check
rendered pixels and optical measurements to qualify the physical display. For
complete movies omit the prefix option. The test clips stay on the machine
where they were obtained.

```sh
python3 packaging/quality/verify-subtitle-carrier.py --reference-prefix-packets 819 ORIGINAL ACTIVE INACTIVE
```

Capture both players on the same paused frame at the initial target, the second target and the restored target. Wait for the completed mapped redraw each time. Compare the subtitle region between the two controls and the video region across target changes. [Observed subtitle and video results](../evidence/gnome-embedded-dolby-subtitles.json).

### Inspect a native GNOME screen pixel

On the ROG, capture format matters when checking a wide-gamut image or an HDR movie. The same green patch measured (339, 582, 302) in 10-bit BT.2020/PQ and (0, 255, 0) in an 8-bit BT.709 capture. The corrected Mutter package writes the pixel format advertised to the recorder. [Native format controls](../evidence/mutter-shared-memory-color-formats.json).

The [PipeWire pixel sampler](../tools/sample-screen-pixel.c) reads a single coordinate from an already authorized monitor stream. Build it against the PipeWire development headers. Pass the monitor node ID from the recording session and run it on that session’s PipeWire connection.

```sh
cc -std=gnu11 -O2 tools/sample-screen-pixel.c -o sample-screen-pixel \
  $(pkg-config --cflags --libs libpipewire-0.3) -lm
./sample-screen-pixel "$node" xr30 520 399
```

Coordinates use the captured frame’s pixel grid. The three printed numbers are red, green and blue. `xr30` and `xb30` return 10-bit PQ code values, `rgba-f16` returns floating-point PQ signals, and `bgrx` returns 8-bit SDR codes. The sampler requests the chosen encoding and a shared-memory buffer and times out after ten seconds. These measurements describe digital compositor output. Physical luminance and white point require panel measurements.

### Browser playback on the ROG

Stock Chrome 156.0.8078.47 and Firefox 159.0 both presented a local AVC control frame. Both rejected the same local unencrypted Profile 8.1 MP4 with media error 4 (`MEDIA_ERR_SRC_NOT_SUPPORTED`). The chart has matched Dolby configuration and RPU data and plays through the native consumer pipeline. Each browser used a fresh profile. Chrome ran on its own NVIDIA-backed Wayland display and Firefox ran headless.

For ordinary MP4 files and Media Source Extensions, both browsers declined `dvh1.05.06`, `dvhe.05.06`, `dvhe.07.06`, `dvh1.08.06` and `dvhe.08.06`. Firefox accepted the Main and Main 10 HEVC capability queries. Chrome declined those queries in this configuration. This result covers clear content on these builds. A streaming service's protected playback requires separate evidence.

WebKitGTK 2.52.6 played the clear Profile 8.1 chart through an HTML video element. Removing all Dolby metadata and playing the same HEVC base reproduced every one of the 3,276,800 canvas pixels. Its Dolby codec capability queries returned an empty string. This distinguishes base-layer playback from applying the grade on this fixture. [WebKit pixel comparison](../evidence/webkit-clear-dolby-base-comparison.json).

The stock GTK4 engine (WebKit API 6.0) also displayed the chart on a private Wayland monitor. All 480,000 pixels in the accelerated 10-bit compositor capture matched the HEVC base. The green AVC control was visible in that capture. The accelerated canvas returned transparent black for the control, so it could not be used for the comparison. The software video sink produced the expected green canvas and identical chart/base pixels at full resolution. [GTK4 compositor and software controls](../evidence/webkit-clear-dolby-base-comparison.json).

The matching Ubuntu WebKit source identifies two integration points. In the GTK port, `ScreenManager::collectScreenProperties` sends monitor geometry, depth and DPI, and `screenColorSpace` returns sRGB for every widget. The browser needs the active monitor's luminance and primaries in the process that presents each video. In the GStreamer player, the GL sink links upload and colour conversion directly to its appsink. The little-endian software sink accepts only 8-bit BGRx or BGRA. Both paths need to apply the picture's grade before conversion, and the compositor must preserve the resulting precision and colour state. A browser implementation can use the paired compositor and canvas controls to demonstrate where the authored grade first becomes visible. [Ubuntu WebKit source package](https://launchpad.net/ubuntu/+source/webkit2gtk/2.52.6-1ubuntu1).

Chromium's public media configuration controls Dolby demuxing and leaves decoding to the platform. Its demuxer switches to the Dolby codec only when the requested type is supported. A Linux integration needs a decoder and renderer that retain the frame's metadata through composition, followed by a capability declaration for the supported profiles. [Chromium media build configuration](https://chromium.googlesource.com/chromium/src/+/cb3d3d1c5e989cc6792773dc6b1e46cefe68efb7/media/media_options.gni) · [Demuxer codec selection](https://chromium.googlesource.com/chromium/src/media/+/b677a686cfbe98c4b504845a15c2dfc046d2836a/ffmpeg/ffmpeg_common.cc).

#### Chromium renderer — to do, not started

Scoped on 2026-11-27 from the WebKit series and from reading public Chromium and Firefox sources and release reports. Nothing was built, tested or measured: every statement below about Chromium or Firefox internals is from that reading, and the sizes are estimates. The statements about Plurx come from reading its separate repository. The Firefox renderer is separate work (effort E-8084F0D3B5).

- **It is a Chromium derivative.** Google's Chrome build cannot be patched. A Chromium build has no Widevine or Google account sync unless they are added separately.
- **Accept the track.** Enable Dolby demuxing in the media build configuration and add a platform decoder that claims only the profiles it renders. The capability answers then follow from the decoder, and Plurx needs no change for Profiles 5 and 8 because its web client already probes those codec strings.
- **Keep the RPU.** Chromium decodes HEVC with its own VA-API decoder, which discards the RPU units. Each frame's RPU must travel with the decoded picture to the renderer. Firefox uses the system FFmpeg decoder, which already exposes it as frame side data.
- **Decode on NVIDIA.** Chromium does not support VA-API decoding on NVIDIA GPUs by default, and Chrome 156 declined the Main and Main 10 HEVC queries in the NVIDIA-backed configuration above. HEVC decode there needs the third-party NVIDIA VA-API driver with an experimental feature flag, or a new decode path.
- **Map in the GPU process.** Load the shared renderer and provider inside the GPU process sandbox and give them the display target of the presenting surface.
- **One owner for the transform.** Present the mapped picture as a described HDR Wayland surface so that Chromium's own HDR tone mapping does not run a second time. Chromium merged Wayland colour management, enabled by default, in 2025 ([report](https://linuxiac.com/hdr-video-playback-lands-in-chromium-on-wayland/)).
- **Build.** A Chromium build is far beyond the WebKit builder limits (two CPUs and 6 GiB) and needs a larger builder.
- **Maintenance.** Chromium releases every four weeks with security updates in between. Each one needs a rebase, a rebuild and requalification, or the installed browser falls behind on security fixes.
- **Size.** Expected to be larger than the Firefox work for Profiles 5 and 8, because of the decoder, the sandbox and the build; there is no measured basis yet. Profile 7 composition needs a second decoder for the enhancement layer and is a separate project; the Plurx server converts Profile 7 to 8.1 for browsers meanwhile.

Check first whether an in-page renderer serves instead: WebCodecs decoding and a WebGPU mapping shader drawing to an HDR canvas, in stock browsers. It cannot use the private provider, so it depends on [the open display-management work](OPEN_DV_DISPLAY_MANAGEMENT.md), and it still needs the browser to decode HEVC. This is untested. On Linux the Plurx web client already offers its native player for Dolby Vision titles, which covers Chromium users today. [Chromium VA-API notes](https://chromium.googlesource.com/chromium/src/+/HEAD/docs/gpu/vaapi.md)

### FFmpeg export

For a 600 cd/m² P3-D65 mastering display, the filter accepts the following invocation. This example stores the resulting 10-bit PQ video losslessly. Select the peak, black level and primaries for the **destination** you intend to reproduce.

```sh
ffmpeg -i input.mp4 -map 0:v:0 \
  -vf 'libplacebo=target_peak=600:target_black=0.001:target_gamut=p3:format=yuv420p10le' \
  -c:v ffv1 -an graded.mkv
```

The export contains already display-mapped pixels in BT.2020/PQ encoding. It is a rendered deliverable. The source retains the original Dolby Vision bitstream and its reusable grade. A transcoder or container may need its own settings to persist frame-level mastering data in a file.

## Packages and recovery

The source series start from Ubuntu libplacebo `7.360.1-1`, mpv `0.41.0-2ubuntu5` and FFmpeg `7:8.1.2-2ubuntu2`. The three `ubuntu-*-system-dv` entries and `ubuntu-mesa-wayland-hdr` (Mesa `26.2.4-1ubuntu1`) in [sources.json](../sources.json) pin the distro source archives, patches and resulting trees. [The provider interface](../packaging/system-dv/include/dv_provider.h) defines the data exchanged with the mapper. Building the consumers requires the matching private SDK, including its namespaced renderer headers. The private provider, SDK and signed or device-specific material are distributed separately from this repository.

For Vulkan Wayland output both ROG architectures of Ubuntu’s `mesa-vulkan-drivers` were rebuilt at `26.2.4-1ubuntu1+rogwsi1`. The amd64 and i386 driver payload inventories each matched their stock package. Six executable, constant, data and relocation sections of the packaged 64-bit Intel and software Vulkan drivers matched their respective linked binaries after Debian stripped debug information.

The offline APT install simulation on the ROG used seven local files with empty repository lists. It upgraded mpv, libavfilter11 and both architectures of mesa-vulkan-drivers. It added the namespaced renderer, the provider and Ubuntu’s libshaderc1. The FFmpeg filter depends on the exact stock libavcodec62 and libavutil60 versions for the private symbols it calls. The existing amd64 and i386 copies of those libraries satisfy the transaction.

Keep the seven files, the four original Ubuntu packages and their hashes together. Before installation, record APT holds and auto/manual marks, verify every hash, and simulate the complete transaction against the current host. The offline recovery simulation started from the projected installed state, restored both stock Mesa architectures, mpv and libavfilter11, and removed the three new libraries. Recheck reverse dependencies and restore the original marks during actual recovery. No session or compositor restart is required to install these packages. A newly launched player loads the new libraries.

The earlier seven-package installation produced the following observations, before the November 9 combined release. The normal system FFmpeg binary mapped a genuine, nonblack Profile 5 frame at 30 seconds on the integrated Intel GPU, with a target of 0.0004–616 cd/m² and P3-D65 primaries. Normal mpv loaded the system libraries and mapped the same title on Intel through a private Wayland compositor reproducing the panel declaration. The trace shows BT.2020/PQ and a rounded maximum of 881 cd/m². This confirmed the automatic target discrepancy on that earlier player. The GNOME session stayed open throughout.

### Rehearse a local package bundle

On the destination Ubuntu system, place the candidate archives and the exact previously installed versions in separate directories. Include each changed architecture. Omit rollback archives for newly introduced packages. Choose a fresh private receipt directory outside this checkout.

```sh
python3 tools/qualify-ubuntu-bundle.py /path/to/candidate /path/to/rollback /path/to/private/receipt
```

The tool runs APT in simulation mode against a copy of the installed package database and empty repository lists. It rejects extra installations and removals. It then builds a package-state snapshot representing the upgrade and checks the inverse transaction against the supplied rollback archives. It records both solver logs and archive SHA-256 hashes. Preserve the receipt privately because its starting snapshot lists all installed packages. The simulations cover dependency resolution. Maintainer scripts, live-session changes and optical behavior require their own checks.

### November 9 installation and offline execution

The coordinated November 9 install completed all 45 planned package changes with zero removals and a clean `dpkg --audit`. Installed versions include mpv 0.42 `+rogdv5.1`, FFmpeg libavfilter `+rogdv4.2` and Mutter `nativehdr15`. The running GNOME Shell PID remained unchanged during installation. A later normal login loaded the installed Mutter library. Its display state reports the internal panel at 2560×1600 and 240 Hz with colour mode 1. Post-login visual acceptance remains pending. Historical private-compositor playback receipts retain their original scope. Exact rollback is retained, not executed.

After installation, the system FFmpeg chart output matched the qualified output byte for byte across 19,660,800 bytes. The installed Display P3 loader preserved 16 colors with mean absolute error 0.00012436 and maximum error 0.0004883 in normalized linear channels. These checks cover installed software output; post-login visual acceptance and optical measurement remain pending.

A fresh installed `/usr/bin/mpv` played the genuine 3840×2160 Profile 7 FEL clip on a private native GPU-backed Weston compositor. The run requested 24 frames, reported `EL composed=1`, selected the 616 cd/m² target and logged zero Vulkan errors. A separate software-rendered Weston harness could not create a Vulkan swapchain and was inconclusive. These are private-compositor software checks; post-login visual and optical acceptance remain pending.

The qualification helper above only simulates transactions. For an actual transaction using explicit local `.deb` files, do not copy its `--no-download` flag: APT can fail before unpacking with `Pathname to install is not absolute`. Keep repository sources disabled and use an isolated empty lists directory. First run `apt-get --print-uris` with the exact proposed install arguments and require every acquisition URI to be a `file:` URI resolving to an archive in the hash-verified candidate allowlist; reject every other URI or path. Require the simulated actions to match the complete intended package set, then execute the same local-file transaction with the same isolated APT configuration and without `--no-download`. Repeat these checks against the retained rollback set before recovery. Preserve holds and auto/manual marks, and verify installed versions and `dpkg --audit` afterward. This is operator guidance, not behavior implemented by the simulation helper.

For the combined media, display and photo release, APT accepted 45 forward package changes and the inverse 36 restorations plus nine removals. The recovery set includes both native and 32-bit Vulkan drivers. [Exact release versions and rehearsal](../evidence/gnome-desktop-release-bundle.json).

On the ROG, the configured archive has priority 1001. After projecting the local Mutter upgrade, normal APT policy selected the older archive version for all five Mutter packages. A version-specific preference at the same priority selected the new version for all five while allowing later, higher-version archive updates at priority 1001. The coordinated local install uses the following preference until its reviewed version is available in the configured archive. Include this file in the rollback inventory and remove it when reverting. The rehearsal used a private preference file.

```text
Package: gir1.2-mutter-51 libmutter-51-0 mutter mutter-common mutter-common-bin
Pin: version 51.0-1ubuntu3+nativehdr15
Pin-Priority: 1001
```

### Vulkan presentation timing on Intel

With a compositor using a raw monotonic clock, the installed Intel driver used presentation feedback converted to the Vulkan clock when scheduling its next Wayland FIFO commit. On the ROG the two clocks differed by about 4.1 seconds. The driver queued deadlines seconds in the future, and mpv blocked acquiring a reusable swapchain image. Keeping the Wayland scheduler in the compositor clock reduced the median deadline from 4,124 ms to 16.17 ms at 60 Hz. The first corrected Intel build played the 4K FEL sample to EOF with eight output drops. With the normal amd64 Ubuntu driver package, 2.25 seconds of media took 2.26 seconds, with 17 output drops over the clip during concurrent builds. Both runs had zero decoder drops. NVIDIA played the same sample with zero drops. These were private hardware-backed compositor runs. [Wire and playback measurements](../evidence/mesa-wsi-presentation-clock.json).

### Physical trim selection and the staged dual-layer player

The reviewed mpv 0.41 `+rogdv4` passes the compositor's physical peak and black level to the creative mapper. For the laptop declaration, it chooses the trim at 616 cd/m², then scales linear light by 203/142 for the compositor encoding. A change of physical target invalidates cached mappings even when the desktop reports the same normalized headroom. Explicit targets and native exports retain their own target rules. The private rollback restores the installed `+rogdv2`. [Runtime qualification](../packaging/system-dv/physical-target-runtime-receipt.json) · [Package hashes](../packaging/system-dv/physical-target-package-receipt.json).

The separate mpv 0.42 candidate decodes both layers of Profile 7. Its libplacebo 7.387 integration calls the mapper after successful native-size enhancement-layer composition. A 4K picture at 0.5 s passed on Intel Vulkan using an explicit 616 cd/m² target. The corresponding base-only control declined the grade. Stock upstream mpv also produced different full-layer and base-only pictures at that timestamp, independently exercising the residual. These tests establish a digital reconstruction path on the ROG. A later staged 0.42 build retained the composed enhancement layer with automated 616 and 308 cd/m² target changes. A paused cached redraw preserved the presented PQ signal and changing to ordinary HDR cleared the Dolby capture state. The normal 0.42 Debian package subsequently passed on Intel with the real profile and a PQ window-capture framebuffer. Ubuntu package deployment and independent Dolby reference agreement remain open. [Measurements and controls](../evidence/profile7-intel-dual-layer.json).

#### Reconstruct the staged 0.42 package source

The source registry contains `mpv-fel-system-dv` (upstream 0.42.0), `libplacebo-fel-system-dv` (upstream 7.387.0) and the extended Ubuntu FFmpeg series. Use `tools/reconstruct.py COMPONENT WORKDIR` with each component and a task-owned work directory. For Debian packaging, copy the `debian/` directory from the exact Ubuntu `mpv 0.41.0-2ubuntu5` source archive listed in [the source registry](../sources.json) into the reconstructed mpv tree. Apply [the distro packaging overlay](../packaging/system-dv/mpv-042-ubuntu-packaging.diff) with `patch -p1`. Run `dpkg-buildpackage -b -us -uc` in an Ubuntu build environment containing the matching codec headers and the private ABI 387 development package. The package rules verify that the enhancement-layer codec API was detected. The corrected mpv and libmpv packages require the exact decoder build that provides the splitter and enhancement-layer configuration. Both ABI 387 libraries and the compatible ABI 360 provider require the parser revision that safely rejects unsupported interpolation. The package manager rejected a modeled downgrade to the stock parser with the player stack retained.

The following GNOME development batch adds a [small packaging delta](../packaging/system-dv/mpv-042-ubuntu-live-configuration.diff) after the original overlay. It accepts a decoder that provides the versioned live-configuration capability. The merged ten-package release retains its exact original decoder requirement.

The mpv 0.42 `+rogdv4` development package fixes window screenshots with normal colour tagging. On the ROG, the PNG itself contained BT.2020 primaries, PQ transfer and full-range RGB. Changing only a Profile 8.1 Level 8 trim changed 851,446 of 6,220,800 decoded RGB channels in the edited frame. The unedited frame matched exactly. The native source export and ordinary HDR10 controls each matched the previous package across 12,441,600 decoded bytes. To check a tagged file during paused-cache qualification, add `--check-tagged-png` to `packaging/system-dv/qualify-physical-cache.py`. [Paired-frame and file evidence](../evidence/mpv-window-grade-capture.json).

The final package test loaded the staged shared objects on the laptop's Intel GPU. The ordinary HDR10 comparison used the same input, same upstream player version and same screenshot export on both arms. All 12,441,600 decoded RGB bytes matched. The separate Dolby window capture selected the presentation signal and confirmed PQ in the framebuffer. Its untagged PNG carried no PQ declaration. With this package, enabling default PNG tagging also bypassed the display grade during window capture. The [packaged playback and recovery receipt](../evidence/profile7-ubuntu-packages.json) identifies the ten candidate artifacts and the eight previous packages. An automatic PNG export follows its own color-space policy. These digital results do not establish optical accuracy.

The 32-bit codec package retains Ubuntu's normal shared-codec feature set, the original SONAME and all previous exports. It adds five parser APIs. The higher WebP dependency floor matches both installed architectures. The separate libdovi fix changes the public C parser’s handling of an unsupported interpolation encoding. Stock aborted on a CRC-valid synthetic record. The patched library returned an error and parsed a valid record afterward. [Parser regression](../evidence/libdovi-unsupported-interpolation.json).

## Scope of the evidence

A decoded frame, a PQ screenshot, and a successful process exit each leave open whether the authored trims reached the output. Check the provider mapping result, the selected target and captured pixels together. [Status](STATUS.md) records what has actually passed. Earlier four-title comparisons against a reference renderer apply to the earlier engine and test conditions.

This path requires a reconstructed master. Profile 7 FEL requires a decoded enhancement-layer residual. Compressed metadata needs its effective frame state. Unsupported cases remain outside the shared path’s qualification. Other video engines, browsers and protected streaming require their own integration. Panel black, peak, chromaticities and optical agreement require measurement; the firmware’s declared values are available for target selection.

## Comparison with Dolby CM Offline

The current player and filter both processed a Profile 8.1 carrier derived from the same original RGB chart and XML as a retained Dolby CM Offline render. The virtual display described the reference target of BT.2020/PQ, 0.005–1,000 cd/m². The staged mpv selected that target automatically on NVIDIA. FFmpeg used the same target explicitly on Intel. Each candidate logged CM4 display mapping.

| Full-raster comparison at frame 0 | Mean ΔE ITP | p95 | Maximum |
|---|---:|---:|---:|
| Dolby reference vs. mpv window | 0.619 | 1.122 | 56.491 |
| Dolby reference vs. FFmpeg export | 0.923 | 1.636 | 56.494 |
| Original chart vs. decoded 10-bit base | 0.634 | 0.982 | 63.297 |
| Dolby reference vs. decoded base without grading | 34.598 | 91.617 | 112.641 |

All four comparisons cover all 3,276,800 pixels. The largest errors for both candidates and the codec control were near a source color transition. The mpv window’s maximum in patch interiors was 4.107. The reference target carries neutral Level 8 controls, so agreement here leaves creative-trim fidelity on other content open. The separate frame-local trim tests below verify that authored changes affect the intended frames. [Inputs, output encoding, metric and edge populations](../evidence/dolby-official-chart-consumer.json).

At the chart’s second target, Dolby CM Offline 5.6.4 rendered the unchanged frame and original XML for target 28 (BT.2020/PQ, 0–600 cd/m²). At the same physical target the mpv window’s mean ΔE ITP was 0.578 and p95 was 1.057. FFmpeg measured 0.834 and 1.431. Leaving the decoded base ungraded measured 47.13 and 124.57. The chart contains nonneutral Level 2 fields for this target; a matched render by itself cannot attribute the result to a particular trim field. Both targets use the same source scene. [Complete second-target results](../evidence/dolby-official-chart-consumer.json).

For the ROG panel comparison, the official renderer accepted the actual firmware-derived red, green, blue and white chromaticities, with a 616 cd/m² peak and 0.0004 cd/m² black. The private compositor advertised the laptop’s 142 cd/m² reference white. The mpv window encoded a linear gain of 203/142 for the compositor. Removing this known gain before comparing absolute light gave mean ΔE ITP 0.651 and p95 1.274. Leaving the desktop encoding in place gave 15.186 and 27.201. These are digital measurements of the window.

The provider currently chooses canonical P3-D65 for this panel. To measure the effect of that choice, the official renderer processed the same frame twice at 616 cd/m², changing only the target chromaticities. Across the full chart, 25,923 pixels differed by more than 3 ΔE ITP and the largest difference was 5.169. Using the panel’s exact coordinates in the runtime mapper remains an engineering task. [Target definitions, controls and full-raster results](../evidence/dolby-official-chart-consumer.json).

### Movie-frame comparison at 600 cd/m²

At frame 714 of *Sol Levante*, the official renderer processed the original 4K P3-D65 master and unchanged CM v2.9 XML. The staged Intel filter processed a carrier built from that same master at native resolution. Across all 8,294,400 pixels, mean ΔE ITP was 2.61 and p95 was 7.20. Giving the reference tool the reconstructed 10-bit base reduced those figures to 2.02 and 6.49. The ordinary 1080p Profile 5 release scored 9.21 and 26.31 against the 4K official render downsampled in linear light. The normal NVIDIA mpv window measured 9.19 and 26.31 on the same frame. Sequential playback and an interactive seek produced identical screenshots. Starting directly at 29.750 s skipped the in-band parameter sets on this asset and landed at 30 s. Both installed and staged FFmpeg reproduced that cold-start result. The Profile 5 figures include differences between two releases. [Source attribution and all full-raster controls](../evidence/dolby-sol-levante-frame714.json).

The original XML and both consumer RPUs describe the same shot. The XML minimum corresponds to roughly 583 on the 12-bit PQ scale. Both RPUs contain 12. The middle and maximum agree to rounding. On identical uncompressed master pixels, the same CPU mapper measured mean 0.114 and p95 0.497 with the authoring anchors, and 1.607 and 6.291 with the delivered anchors. The consumer stream alone cannot distinguish original minima collapsed to the same encoded value. Consumer accuracy needs a reference that processes that stream’s delivered state. [Measured controls](../evidence/dolby-sol-levante-frame714.json) · [Generator’s range handling](https://github.com/quietvoid/dovi_tool/blob/2.3.4/dolby_vision/src/rpu/extension_metadata/blocks/level1.rs).

With only the shot’s three brightness anchors replaced by their delivered RPU values in a copy of the XML, the reference comparison on the same 4K decoded pixels gave mean ΔE ITP 0.650 and p95 1.596 for the Linux filter. Over 8,294,400 pixels, 93,700 exceeded 3. The CPU mapper on original master pixels scored 0.127 and 0.543 against the corresponding reference. This isolates the available metadata and source pixels on one shot. The official processor used its XML input for both comparisons. [Matched-input measurements](../evidence/dolby-sol-levante-frame714.json).


## Digital qualification

| Check | Result |
|---|---|
| Explicit FFmpeg export | A real Profile 5 frame and a synthetic Profile 8.1 frame mapped. An SDR control and a second control with unspecified transfer/primaries bypassed the provider. The latter FFV1 fixture lost its intended HDR10 tags before decoding. A replacement HEVC Main 10 clip carried verified PQ/BT.2020 tags, MDCV and CLL on its decoded frames. Normal mpv output matched stock mpv pixel for pixel on that HDR10 control; FFmpeg and mpv differed under their respective render settings. All four exports carried the selected 1,000 cd/m² target metadata. |
| Ordinary mpv on Wayland Vulkan | A genuine nonblack Profile 5 frame at 30 s rendered to a signalled 100 cd/m² BT.2020/PQ destination. The earlier player confirmed an exact authored Level 2 target at this timestamp. On a 32,400-pixel grid, mpv versus FFmpeg had mean ΔE_ITP 0.067 and p95 0.295. Against the previous private player, mean was 0.396, p95 0.667 and the largest sampled difference was 7.97. |
| Per-frame creative trims | Two six-frame Profile 8.1 streams used identical decoded base pixels. Changing only the 600 cd/m² trim power on frames 2 and 3 changed exactly those two output frames. Separate CM v2.9 Level 2 and CM v4.0 Level 8 runs both passed. |
| Intel Vulkan | The ordinary FFmpeg binary rendered a real 1920×1080 Profile 5 frame through the shared provider on the ROG’s integrated Arc GPU, with a 616 cd/m² P3-D65 target and BT.2020/PQ encoding. This was an offscreen digital check. |
| Source crop and interpolation | Native-size mapping and cropped output pixel checks passed for equal-size and bilinear-scaled output. A deliberately failing non-reference mixer frame propagated a render error. |
| Export side data | An already-PQ synthetic frame carrying HDR10+ and Dolby side data produced the new 600 cd/m² mastering metadata and removed both obsolete source metadata blocks. |

Clean replay of all four series reproduced the base and candidate source trees pinned in the registry. The second mpv patch omits undefined MaxCLL and MaxFALL requests from Wayland image descriptions. A separate Wayland trace showed that Ubuntu Mesa 26.2.4’s Vulkan WSI submits its own image description and sends an unknown MaxFALL as zero. Weston rejected that description. The Ubuntu Mesa patch omits unknown optional values at that second producer and validates the encoded v1 luminance bounds. The corrected driver submitted a PQ/BT.2020 image description accepted by Weston.

The [digital receipt](../evidence/shared-display-management-20261107.json) records the source trees and test scope. The trim fixtures used dovi_tool’s public [metadata generator](https://github.com/quietvoid/dovi_tool/blob/main/docs/generator.md). They test the effect and lifetime of a known input change. Optical panel accuracy and numerical agreement with an independent Dolby reference are separate measurements.

To run the native regressions in a build environment with the candidate libraries and a Vulkan device:

```sh
cc -std=c11 packaging/system-dv/renderer-regression.c -o renderer-regression \
  $(pkg-config --cflags --libs libplacebo-rog1)
./renderer-regression crop
./renderer-regression crop-bilinear
./renderer-regression mix-failure
cc -std=c11 packaging/system-dv/export-metadata-regression.c -o export-metadata-regression \
  $(pkg-config --cflags --libs libavfilter libavutil)
./export-metadata-regression
```

## ROG panel target

A read-only query returned a firmware-derived target of 0.0004–616 cd/m², with a reference white of 142 cd/m². Replaying that exact description on an isolated compositor selected the P3-D65 gamut automatically. mpv normalized the working peak to 880.644 using its 203 cd/m² reference white. Mesa described a rounded 881 cd/m² mastering maximum on the surface. That result applies to the installed mpv 0.41 build. The later staged player selects the creative trim at the physical 616 cd/m² peak and applies the reference-white scaling separately. The light emitted by this panel still needs measurement.

## Other GStreamer desktop players

The normal GNOME Showtime package uses the GTK GStreamer sink. The staged software, Intel VA and NVIDIA decoders keep reconstruction data and the raw RPU with each reordered picture. The sink grades that picture for its GTK surface before ordinary color conversion. Other GStreamer applications choose their own decoders, sinks and presentation paths. [Native metadata transport](GSTREAMER_DOLBY_TRANSPORT.md) · [Qualified app and plugin revisions](../evidence/gstreamer-gtk-final-packages-20261108.json).

## Physical xy target candidate

At the firmware-declared 616 cd/m² target, the normal Ubuntu FFmpeg filter produced all 19,660,800 chart bytes from the qualified development render on Intel Vulkan. Both codec architectures preserve their common package files exactly. The 32-bit decoder maintained all 544 decoders, 218 encoders and 67 hardware configurations and parsed a genuine Profile 7 metadata packet. [Release packages, source replay and digital checks](../evidence/ffmpeg-panel-xy-release.json).

The separate raw-xy candidate adds an optional target-v2 API to the shared
provider. The existing target structure, ABI number, named options and entry
points stay unchanged. The public headers and adapters are reconstructible
from this repository and the pinned upstream sources; the private mapping
implementation and SDK payload remain outside the repository.

Normal mpv passes the preferred Wayland surface target through its physical
auto-target branch. The GTK mapper passes the surface target already retained
in its frame/cache context. FFmpeg accepts an explicit
`target_xy=rx/ry/gx/gy/bx/by/wx/wy` with `target_peak`; `target_gamut` supplies
the complete named fallback. The adapters discover the additive symbols at
runtime, so an older provider remains usable and reports named fallback.

Debian builds request a versioned, public SDK capability. The development package that provides the interface declares the capability for its renderer ABI. The build verifies the version-2 target structure and declarations against the installed headers. An older runtime still uses the existing named-target path when the optional mapping symbol is unavailable. Private binary revisions and inventories stay on the build host.

Raw xy currently applies to neutral creative-colour fields in CM4. Creative
colour trims, unsupported models and invalid raw coordinates retain the full
named mapping. Diagnostics distinguish these choices. This does not establish
arbitrary-xy creative-gamut weighting or optical accuracy.

The coordinated release contains mpv `+rogdv5.1`, FFmpeg `+rogdv4.2` on amd64 and i386, the GTK mapping core `+rogdv3.1`, GTK `+rogdv4`, and the GTK sink and Showtime `+rogdv4.1`. The build resolves its SDK through public interface version 2. FFmpeg derives exact sibling-library dependencies from its source version. A normal mpv process also played the chart using the older runtime's named-target fallback. [Normal source replay and SDK compatibility](../evidence/sdk-api-v2-normal-products.json).

Offline APT on the ROG accepted all 45 changes with zero removals. The inverse transaction restores all 36 previously installed versions and removes the nine additions. All 81 archives passed hash verification on the laptop. The original rollback also exists on a separate private drive. A preference covering five Mutter packages selects the staged compositor under normal APT policy. The running desktop still uses the earlier release. [Package rehearsal](../evidence/panel-desktop-release-bundle.json) · [GTK sink and Showtime source replay](../evidence/panel-showtime-release-packages.json).
