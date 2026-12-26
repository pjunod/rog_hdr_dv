# Late December 2026 pass — patches added since December 4

**Updated:** 2026-12-26 · **Audits:** rog_hdr_dv from `d7cfd11` through `41dace6`.
rog_audio and Cinema were not re-audited in this pass.

This pass adds 10 inventory entries and extends two. It follows the
[December refresh](README.md), whose rules on authorship, packaging and the
private renderer apply here too. No entry is **Ready for human review**, and
nothing was submitted.

"Read December 26" means the relevant file on the project's main branch was
read that day. No patch was ported, built or tested on a current upstream base.
For libplacebo that file came from its GitHub mirror.

## mpv

| Unit | Source | Disposition | What remains |
|---|---|---|---|
| MPV-13: ao_pipewire: keep an active Dolby carrier link through seeks, stalls and gaps, filling gaps with IEC 61937 pause bursts | `patches/mpv-fel-system-dv` `0018`, `0019`, `0020`, `0024` | Discussion draft | Changes shared audio-buffer and seek code, so agree the design first. 0024 has no commit message. Its TrueHD captures sometimes lost whole graph cycles, with and without the patch, so repeat them on a realtime graph. Builds on MPV-9. |
| MPV-14: ad_spdif: give each TrueHD MAT burst the time of its first access unit | `patches/mpv-fel-system-dv` `0022` | Held | mpv master still labels a burst with the packet that returned it (read December 26). Shares code with MPV-10; port without its EOF drain or send it after. |
| MPV-15: ad_spdif: carry 44.1 kHz-family TrueHD at 176.4 kHz | `patches/mpv-fel-system-dv` `0023` | Held | mpv master still opens every TrueHD stream at 192 kHz (read December 26). Small. A sink without 176.4 kHz needs the PCM fallback in MPV-9. |
| MPV-16: drm: accept an inherited DRM lease with --drm-lease-fd | `patches/mpv-fel-system-dv` `0025` | Discussion draft | New option, absent from mpv master (read December 26). Agree the interface first. Generic: no Dolby content. |
| MPV-17: drm: send a caller-supplied vendor InfoFrame and optionally no HDR metadata | `patches/mpv-fel-system-dv` `0026` | Discussion draft | Uses NVIDIA's NV_HDMI_VSIF_METADATA connector property; there is no generic KMS property. Signals Dolby Vision over HDMI, so check the licence and trademark position before proposing it. |
| MPV-18: f_enhancement_pair: wait for a late enhancement frame and pair layers by picture, not timestamp | `patches/mpv-fel-system-dv` `0027`, `0028` | Held | mpv master has the same filter, pairs by timestamp and releases a base frame alone when its queue fills (read December 26). Split the new properties from the fix. 0027 may go alone. |

- **MPV-9** gains `0017`. An encoded link had only the 50 ms allowed for PCM,
  which a loaded machine misses. mpv master still uses that limit.
- **MPV-12** gains `0021`: a second private property, `native-dovi-import-state`,
  and a zero-residual level on the first. Both stay out of upstream scope.

MPV-15 is the smallest. MPV-14 and MPV-10 touch the same code, so choose their
order before porting either.

## libplacebo

| Unit | Source | Disposition | What remains |
|---|---|---|---|
| LP-4: vulkan/swapchain: prefer 10-bit formats for pass-through surfaces | `patches/libplacebo-fel-system-dv` `0006` | Held | Small and generic. libplacebo master still scores 16-bit formats above 10-bit ones for pass-through (read December 26). Callers that describe linear light must then request 16 color bits; state that behaviour change in the MR. |
| LP-5: Compose admitted FEL masters with CCM 001 and report enhancement composition | `patches/libplacebo-fel-system-dv` `0004`, `0005` | Not for upstream | Adds an exact CCM 001 path for this project's admitted masters beside upstream's own enhancement-layer composition. It is imported from Cinema under Apache-2.0, so its licence would need settling first. The 0005 report exists for MPV-12's private properties. |

## GStreamer

| Unit | Source | Disposition | What remains |
|---|---|---|---|
| GST-17: h265parse: compare the profile without upstream's codec_data | `patches/ubuntu-gst-plugins-bad-rpu` `0024` | Held | GStreamer main still compares the full candidate caps (read December 26). Includes a unit test that fails without the change. A good first GStreamer submission; port to main and drop the Debian changelog hunk. |

## GNOME Shell

| Unit | Source | Disposition | What remains |
|---|---|---|---|
| GSH-1: boxpointer: release the unredirect lock of hidden and destroyed popups | `patches/ubuntu-gnome-shell-unredirect` `0001`, `0002` | Third-party work | Florian Müllner's upstream commits from GNOME Shell !4470, both present on main (read December 26). Nothing to submit; drop the patches once Ubuntu ships them. |

## Not new upstream work

- `ubuntu-ffmpeg-system-dv/0020`, `ubuntu-gst-plugins-base-rpu/0007` and
  `ubuntu-gst-plugins-good-dovi/0011-debian-target-Ubuntu-1.28.7-1ubuntu0.2`
  are Debian packaging.
- The GStreamer base and good series and the NetworkManager patch were rebased
  onto Ubuntu updates. Existing entries for those
  patches keep their dispositions.
