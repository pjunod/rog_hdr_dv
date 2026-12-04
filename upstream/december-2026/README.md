# December 2026 refresh — new upstream candidates

**Updated:** 2026-12-04 · **Audits:** rog_hdr_dv through `d7cfd11`,
rog_audio through `6f4ce3e`, Plurx (Cinema) through its Linux media-runtime
patch series on main of December 4.

This pass adds 23 inventory entries for work that landed after the November
16 refresh. It covers the Dolby Vision, audio, subtitle and frame-rate
matching work on the ROG, plus three GStreamer patches from November 12 that
the November refresh missed. It also adds two upstream destinations: Firefox
(Mozilla) and mp4parse-rust.

No entry here is **Ready for human review**. Each one points at the
downstream patch that carries it. None has been extracted onto a current
upstream base, rebuilt there or run against that project's own test suite.
Nothing was submitted.

## Before any of these becomes a kit

- **Authorship.** Several source patches carry placeholder authors such as
  `Claude Agent <claude-agent@invalid>`, `Codex Agent`, `HDR Agent` and
  `ROG HDR contributors <rog-hdr@invalid>`. `scripts/check_upstream.py`
  rightly refuses these in `upstream/`. The contributor authors the
  extracted commit. Each project's AI-disclosure rule in the
  [ledger](../../docs/UPSTREAM_SUBMISSIONS.md) still applies.
- **Packaging.** Debian changelog, `debian/patches` quilt copies and version
  bumps (`+rogdvN`, `+nativehdrN`, `+vrrrepeatN`) are delivery-only. They are
  never part of an upstream change.
- **Private renderer.** The Dolby display-management mapping core, its
  witness and target-state properties and the Firefox mapper glue remain
  excluded, as LP-DM and MPV-3 already record.

## Mutter

| Unit | Source | What it is | Why it is held |
|---|---|---|---|
| MUT-P | `wip/mutter-vrr-repeat/0001`–`0008` | Under VRR, show each film frame as n evenly spaced flips so the panel never inserts its own repeat at a colliding time. Includes a cadence lock for content without a commit-timing target. | Revision 13 passed its pre-registered attended gates G1–G6 against same-boot stock: within 1 ms went from 13.9% to 80.9% at 24 fps and to 84–90% at 25, 30 and 60 fps (`docs/FRAME_RATE_MATCHING.md`). It is still a test build. It touches frame-clock and KMS-thread design, so it starts as a design issue. Check open upstream VRR/commit-timing MRs before writing it. |
| MUT-Q | `wip/mutter-vrr-repeat/0000` | Keep one DRM framebuffer per gbm_bo (onscreen surface and client dma-buf) instead of ADDFB2/CLOSEFB on every commit. On i915 each new framebuffer costs about 1.15 ms of GGTT/TLB work in `intel_plane_pin_fb`. | Measured as vrrrepeat5 (2026-12-03). ADDFB2 fell from once per commit to once per capture, and the median atomic-ioctl sleep fell from 1.1 ms to 0.04 ms. Within 1 ms at 24 fps went from 16.7% to 50.3%. Revisions 9–11 revised the patch again. It still needs a standalone port to current Mutter. |

## GTK

| Unit | Source | What it is | Why it is held |
|---|---|---|---|
| GTK-7 | `patches/ubuntu-gtk4-display-target/0023` | GSK GPU: compute rectangle coverage from the pixel centre so fully covered pixels keep coverage 1 across damage-cropped and full passes. | The Vulkan fast path relies on checks from this project's display-target series. Split out the generic coverage fix, port it to GTK main and add a render-node test. GTK's AI policy requires the submitter to reproduce it on main first. |

## FFmpeg

| Unit | Source | What it is | Why it is held |
|---|---|---|---|
| FF-6 | `patches/ubuntu-ffmpeg-system-dv/0018` | hevcdec accepts the Dolby RPU (NAL 62) only when it is the packet's last NAL unit. Profile 5 streams with in-band parameter sets put the next IRAP's VPS/SPS/PPS after the RPU, so once per GOP the picture silently keeps the previous picture's metadata. The fix accepts exactly one layer-0, temporal-id-0 RPU after the last VCL NAL unit, followed only by NAL types that may start the next access unit. | This appears to be an upstream default-mode bug, but nobody has confirmed it on current master yet. A default-mode split needs 0018 plus 0019's EOS/EOB hunk, kept separate from strict mode (FF-4). It also changes default behaviour when a packet has two type-62 NAL units: then neither is used. Add a FATE sample or synthetic test, and run it on current master. |
| FF-7 | Plurx `scripts/linux-video-ffmpeg-patches/0003` | hls demuxer: set `first_timestamp` from the first packet returned in demux order, not from the first playlist visited. | Our own work: Plurx `8e6d0639`, in Cinema's Jellyfin FFmpeg 8.1.3 runtime. The `.patch` has no commit message, so write the rationale first. Confirm that current FFmpeg master still has the behaviour, then add a two-rendition test. It would go to FFmpeg, with jellyfin-ffmpeg picking it up from there. |
| FF-MAT | `patches/ubuntu-ffmpeg-system-dv/0017`; Plurx `.../0002-preserve-pending-truehd-mat.patch` | spdifenc: keep pending TrueHD MAT data at finalization, so the last burst is not lost at EOF. | Third-party work: an adaptation of FFmpeg PR 24424 by piotrasd (`75679cb578d5`), which is still unmerged. Do not resubmit it. At most, add a review comment on PR 24424 with this project's EOF evidence (mpv MPV-10). |

## mpv

| Unit | Source | What it is | Why it is held |
|---|---|---|---|
| MPV-9 | `patches/mpv-fel-system-dv/0013`, `0014` | ao_pipewire: wait for an encoded stream to actually link, or fail, before reporting success, and fall back to PCM when it cannot link. Also reopen the output when an encoded link is removed, so a PCM-only route falls back. | Port to current mpv master and test against a PipeWire graph with and without an IEC 61937 sink. HDMI bitstream qualification is still open (E-AA7E9A5CE9 AC-5). |
| MPV-10 | `patches/mpv-fel-system-dv/0015` | ad_spdif: finalize the TrueHD muxer at decoder EOF and emit the buffered carrier samples before EOF, keeping discard-on-reset for seeks. | It needs the libavformat MAT trailer fix (FF-MAT), which upstream FFmpeg has not merged. Send it after PR 24424 lands, or say plainly that it depends on that PR. |
| MPV-11 | `patches/mpv-fel-system-dv/0016` | When `audio-spdif` changes but the codec policy still cannot select an encoded decoder for the track, keep the current PCM decoder and its queued samples instead of reinitializing. | Needs a current-master port and a focused test. It is small and independent of MPV-9. |
| MPV-12 | `patches/mpv-fel-system-dv/0010`–`0012` | Per-frame `enhancement-layer-composed` and `enhancement-layer-nlq-active` levels on `native-dovi-target-state`, plus a success record after each reset. | Not for upstream. This extends this project's private provider property, which is not in upstream mpv; see MPV-3. |

## GStreamer

| Unit | Source | What it is | Why it is held |
|---|---|---|---|
| GST-10 | `patches/ubuntu-gst-plugins-bad-rpu/0019` | GstPlay: when the subtitle track changes while paused, refresh at the current accurate position so the new subtitle shows without resuming. | Port to main, add a gst-play check test, and confirm that current main lacks it. |
| GST-11 | `patches/ubuntu-gst-plugins-bad-rpu/0021` | dvdspu, assrender and dvbsuboverlay: query downstream with the overlay caps as the filter and test the answer for emptiness, as basetextoverlay already does. | Small, but the motivating consumer is this project's private GTK Dolby mapper. Reproduce it with stock GStreamer and any filter-dependent downstream element, then port it to main with an element test. |
| GST-12 | `patches/ubuntu-gst-plugins-bad-rpu/0023` | dtsdec: publish the 3/2 surround pair as side positions (ETSI TS 102 114 table 5-4) rather than rear positions. | Check that current main still labels them as rear, and add a channel-position test. |
| GST-13 | `patches/ubuntu-gst-plugins-good-dovi/0010` | flacdec: honour a valid `WAVEFORMATEXTENSIBLE_CHANNEL_MASK` Vorbis comment when negotiating decoded PCM, and keep the default layout when the mask is absent or inconsistent. Includes a pipeline test. | The source sits inside a nested `debian/patches` quilt wrapper, so extract the code and test first, then port to main. The included test (side channels plus fallback) is a good basis for the upstream test. |
| GST-14 | `patches/ubuntu-gst-plugins-base-rpu/0005` | playsink convert bin: keep each structure's caps features when filtering by the converters' caps. | Added November 12 and missed by the November refresh. The private GTK Dolby mapper motivated it, and the patch lost its rationale on rebase. Write the generic case and a stock reproduction before any port. |
| GST-15 | `patches/ubuntu-gst-plugins-good-dovi/0006` | deinterlace: forward the producer's candidate caps to downstream caps queries, relaxed only by the fields deinterlace can change. | Discussion draft. Added November 12 and missed. The private GTK Dolby mapper motivated it, and the patch gives no generic case. Discuss the query semantics with maintainers before any port. |
| GST-16 | `patches/ubuntu-gst-plugins-bad-rpu/0014` | va: use vaCopy only when `VASurfaceAttribExecMode` reports `VA_EXEC_MODE_DEFAULT`. iHD on Meteor Lake answers the query with no modes and then crashes in vaCopy. | Added November 12 and missed. Small, generic, crash-fixing. Port it to main and give the iHD driver version in the MR. Likely also worth an intel/media-driver issue. |

The `0007`/`0008` security-retention patches and the RTP channel-layout bound
test in `ubuntu-gst-plugins-good-dovi/0009` keep Ubuntu's own security fixes.
They are not new upstream work. The existing GST-1 to GST-5 patches were
rebased onto those Ubuntu security uploads with no change to the code under
review. `ubuntu-gst-plugins-good-dovi/0011`, which makes libgcrypt the HLS
crypto backend, is packaging only.

## WebKitGTK

| Unit | Source | What it is | Why it is held |
|---|---|---|---|
| WK-3 | `patches/ubuntu-webkitgtk-native-hdr/0018`, `0019` | TextureMapper/GStreamer: carry YUV range and the matrix, primaries and transfer independently for DMA-BUF and YUV video layers and normalize each texture to its declared range. Adds a TestWebKitAPI conversion test. | Separate the generic colorimetry plumbing from the native-HDR series. Check where the new `GStreamerVideoColorDescription.h` came from (it carries an Igalia copyright) and keep its attribution. Port it to WebKit main and run the layout or API tests WebKit asks for. |
| WK-4 | `patches/ubuntu-webkitgtk-native-hdr/0020` | TextureMapper YUV shaders: declare the Y/U/V samplers and the YUV-to-RGB conversion at the texture-space precision where the GPU supports it, instead of the default fragment precision. Includes a SkiaWorkingTexture check. | Port to main. It may be independent of WK-3 and is likely the smaller first change. |

## Firefox (Mozilla)

Venue: phabricator.services.mozilla.com through moz-phab, with a Bugzilla bug
per change. Read Mozilla's current AI-assistance guidance before sending.

| Unit | Source | What it is | Why it is held |
|---|---|---|---|
| FX-1 | `wip/firefox-dv-spike/firefox-patches/0002` | Carry the Dolby Vision configuration in `VideoInfo` and keep declining tracks with no displayable base layer. Stock Firefox already skips dvh1/dvhe tracks; the decline matters only once MP4P-1 maps them to HEVC. | Discussion draft. Only 0002 is plausibly generic. 0009 (codec strings) and 0010 (Profile 5) depend on the private mapping core, so they belong with FX-DM. File a Bugzilla discussion first. |
| FX-2 | `wip/firefox-dv-spike/firefox-patches/0011` | libav53 vendored `dict.h`: name the `AVDictionaryEntry` struct tag like the other vendored headers so include order does not matter. | Tiny, generic build fix. Confirm that mozilla-central still has the anonymous typedef. |
| FX-DM | `wip/firefox-dv-spike/firefox-patches/0003`–`0010`, `0012`–`0014` | Dolby frame record, mapping in the decoder process, display-PQ presentation, witness and readback. | Not for upstream: private mapping core and project-specific presentation. |

## mp4parse-rust

Venue: github.com/mozilla/mp4parse-rust · PR. Firefox vendors it into
`third_party/rust/mp4parse`.

| Unit | Source | What it is | Why it is held |
|---|---|---|---|
| MP4P-1 | `wip/firefox-dv-spike/firefox-patches/0001` | Map `dvh1`/`dvhe` sample entries to HEVC and parse `dvcC`/`dvvC` inside HEVC and `encv` entries into a `DolbyVisionConfigBox`, with a C API. Malformed boxes are ignored unless parsing is Strict. Has tests. | Check current mp4parse-rust for existing Dolby support, then port the parser and its tests onto upstream `master` without the vendored checksum churn. It has to land here before FX-1. |

## Updates to existing entries

- **FF-BACKPORT:** Cinema's Linux Jellyfin runtime now carries the same
  upstream dovi_split, split-NAL length and HEVC configuration backports
  (Plurx `scripts/linux-video-ffmpeg-patches/0004`–`0006`, December 2). They
  keep their original authors and are not new submissions.

- **FF-4:** `ubuntu-ffmpeg-system-dv/0019` extends strict mode so that a
  picture without its own RPU gets no inherited metadata. It now depends on
  FF-6's locator.
- **LP-1:** `libplacebo-fel-system-dv/0003` widens the hook contract so an
  exactly-zero residual (minimal enhancement layer) counts as reconstructed.
  The discussion should cover this definition.
- **EE-1:** rog_audio `patches/easyeffects/0004` treats WirePlumber's `-1`
  target as unset in this project's local speaker routing. It remains local
  with EE-1.
