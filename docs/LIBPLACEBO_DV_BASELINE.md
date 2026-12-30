# Stock libplacebo and jellyfin-ffmpeg against Dolby's reference grade

How far does stock upstream libplacebo's Dolby Vision display mapping land
from Dolby's reference grade? How far do jellyfin-ffmpeg's tone-mapping
filters land? This page answers both on the same reconstructed frames, next
to the Plurx closed-form CM v4.0/CM v2.9 mapping. It is measurement only:
nothing in libplacebo, jellyfin-ffmpeg, mpv, Plurx or the installed laptop
stack was changed, and nothing was published upstream.

Effort E-4CA434043B, run on December 4, 2026. The scripts are in
[`tools/libplacebo_baseline/`](../tools/libplacebo_baseline/).

## Headline

Average over frames of the per-frame ΔE ITP (BT.2124); lower is better.
Each cell gives the full-frame mean / p95, then the L5 active-area mean / p95
in brackets. Full frame is the primary measure under
[method §6](MEASUREMENT_DRIVEN_DEVELOPMENT.md). The active area leaves out
letterbox bars, whose share of the frame varies with aspect ratio.

| Target | Closed form (in-sample, not held out) | libplacebo default | libplacebo BT.2390 | Frames |
|---|---|---|---|---|
| 100-nit SDR | 1.87 / 7.08 (0.21 / 0.75) | 17.02 / 28.98 (17.11 / 28.91) | 10.45 / 18.37 (10.57 / 17.89) | 14 |
| 600-nit PQ P3 | 1.76 / 7.27 (0.00 / 0.00) | 8.83 / 15.96 (7.88 / 12.85) | 6.48 / 13.58 (5.76 / 10.61) | 14 |
| 1000-nit PQ P3 | 1.56 / 6.06 (0.00 / 0.00) | 7.39 / 13.86 (6.46 / 10.86) | 4.13 / 10.46 (3.06 / 6.85) | 12 |

At 100-nit SDR on the 12 frames jellyfin-ffmpeg covers, full-frame mean / p95
(active area in brackets). The closed form is again in-sample, not held out:

| Mapper | 100-nit SDR |
|---|---|
| Closed form (in-sample) | 1.75 / 6.39 (0.16 / 0.57) |
| libplacebo default | 18.43 / 30.78 (18.62 / 30.82) |
| libplacebo BT.2390 | 9.85 / 18.33 (9.86 / 17.90) |
| jellyfin tonemapx, default (Plurx: 17.81 / 31.38) | 17.77 / 31.31 (18.25 / 31.66) |
| jellyfin tonemap_cuda / tonemap_opencl, default | 18.36 / 31.41 (18.94 / 31.76) · 18.19 / 31.22 (18.73 / 31.58) |
| jellyfin tonemap_cuda / tonemap_opencl, Plurx HDR10 terms | 37.98 / 66.77 (40.68 / 67.42) · 35.49 / 64.52 (37.78 / 65.23) |
| jellyfin tonemap_videotoolbox, default | 17.83 / 30.01 (18.39 / 30.37) |
| jellyfin tonemap_vaapi (Intel VPP), default or Plurx | 52.39 / 80.85 (57.79 / 81.34) |

**"Closed form" is the mapper's name, not a claim about every part of it.** At
the 600 and 1000-nit P3 targets the four CM v2.9 titles also use a stored table
of measured gamut values. The rest is equations, some with measured terms or
constants. The 100-nit SDR scores and the CM v4.0 titles do not use the table. A separate
six-frame comparison without it still had active-area means of about 0.005 or less.

Read these with the [limits](#limits). The closed-form numbers are
in-sample. These frames are its development and qualification frames, so
its numbers are context, not held-out acceptance. Its 0.00 entries are cells
whose mean is below 0.01 (the smallest is 0.00006), not bit-exact matches. That is what a mapping fitted on these frames reaches; it says
nothing about other frames. The libplacebo and jellyfin-ffmpeg numbers
involve no fitting.

## What was compared

**Frames.** The 14 retained post-reshape masters of corpus8, 3840×2160, from
8 titles. CM v4.0: The Beekeeper, Companion, Last Breath and Little Brother,
two frames each. CM v2.9: The Godfather Part II and The Sound of Music, two
frames each, plus one frame each from Smile and Dumb Money. Each master is the
full Dolby Vision reconstruction (base layer, enhancement layer where present,
and the RPU's reshaping), as 16-bit PQ BT.2020 RGB. The master hashes were
verified against the corpus records before use. Profile 7 FEL frames come from
The Beekeeper, The Godfather Part II and Smile. The rest are profile 8.

**Reference.** Dolby's reference grade of each master, rendered from the
frame's original-RPU metadata, unchanged. The tools ran only by their normal
command-line use, offline, in a no-network sandbox on lab5. The committed
script reaches them through a private adapter kept outside Git
([§2](MEASUREMENT_DRIVEN_DEVELOPMENT.md)). A dry run showed the adapter
reproduces all 40 recorded reference commands exactly. No reference render
beyond the 40 cells below was made.

**Targets.**

| Target | Definition |
|---|---|
| 100-nit SDR | BT.709 primaries, BT.1886, 100 nits white, 0.005 nits black |
| 600-nit PQ | PQ, P3 D65, 600 nits, 0.005 nits black |
| 1000-nit PQ | PQ, P3 D65, 1000 nits, 0.005 nits black |

CM v4.0 titles mastered at 1000 nits use a 999-nit target for every mapper,
because the reference refuses a same-peak target. CM v2.9 offers fixed
targets only, so its two same-peak cells (Dumb Money and Smile at 1000) are
unavailable. That leaves 40 scored cells.

**Mappers.**

| Mapper | Version and settings |
|---|---|
| Closed form | Plurx main `5330359`, method `dolby-closed-form-cm4-cm29-v6`. For CM v2.9 at the P3 targets it includes a measured gamut table ([above](#headline)). `dv_dm_cpu_render` is the double-precision CPU reference of `dv_dm.h`, which Plurx qualifies its shader against. [`prepare_closed_form_control.py`](../tools/libplacebo_baseline/prepare_closed_form_control.py) builds it CPU-only: it mechanically removes the GLSL section and the GPU half of the control and leaves the CPU equations untouched. The scored mapper is this CPU reference, not the shipping shader. It receives all RPU levels (L1, L2, L3, L5, L6, L8, L9, L10, L254) and the target. |
| libplacebo default | Upstream v7.387.0 (tag commit `275f7dea`), unmodified. It runs with `pl_render_default_params`, which uses the spline tone curve, perceptual gamut mapping, contrast recovery 0.30 and peak detection (enabled, but it never overrides L1 metadata, so it does not change these frames). See [`stock_render.c`](../tools/libplacebo_baseline/stock_render.c). |
| libplacebo BT.2390 | As default, with only `tone_mapping_function = &pl_tone_map_bt2390`. |
| libplacebo spline | As default, with `tone_mapping_function = &pl_tone_map_spline` set explicitly. |
| jellyfin-ffmpeg | Release 8.1.3-1, unmodified, as [below](#jellyfin-ffmpeg). |

libplacebo receives the metadata it normally takes from a Dolby Vision RPU,
as `pl_map_avdovi_metadata` sets it. That is the source minimum and maximum
from the RPU header (`hdr.min_luma`, `hdr.max_luma`) and the L1 maximum and
average (`hdr.max_pq_y`, `hdr.avg_pq_y`). Its input is the same reconstructed
master. It renders headless on Mesa lavapipe (Mesa 26.2.4, LLVM 22.1.8), in an
Ubuntu 26.10 container built from [`Dockerfile`](../tools/libplacebo_baseline/Dockerfile),
image `sha256:145e4f5c874b…`. Each render reported no renderer errors.

The default output was byte-identical to the explicit spline output in all 40
cells. libplacebo's default curve is spline, so the tables show it once.

**Scoring.** [`run_baseline.py`](../tools/libplacebo_baseline/run_baseline.py)
computes ΔE ITP over all 8,294,400 pixels with the arithmetic of the harness
[`metric.py`](../tools/dolby_harness/metric.py), vectorised. Every cell is
cross-checked against `metric.py` on 64 sampled pixels. p95 is nearest-rank.
Both sides are clamped to the metric's [0, 1] PQ domain; no PQ value needed
clamping. SDR signals are clipped to [0, 1] before decoding, and
out-of-range SDR codes (sub-black or super-white) were not counted. SDR outputs are decoded with the BT.1886 Annex 1 EOTF (100 nits
white, 0.005 nits black), converted BT.709 → BT.2020, and encoded as PQ. HDR
outputs are compared as PQ BT.2020 RGB. The reference emits display light
for every target, SDR included, already PQ-encoded, so it is compared without
further decoding. The L5 active-area scores use the
pixels inside the frame's L5 offsets.

## Findings — libplacebo

1. **The default is the farthest of libplacebo's curves.** Spline lands
   1.4× (600 nits) to 1.8× (1000 nits) the BT.2390 full-frame mean. At 600
   nits, BT.2390 is still about 3.7× the closed form's full-frame mean.
2. **The error is mostly brightness.** Where the source peak is above the
   target, the default mapping renders the picture darker than the
   reference. On The Godfather Part II w28 at 600 nits, the active-area
   intensity difference is about 18 ΔE units across the tonal range.
   BT.2390 is closer but has the same sign. This comes from a private
   diagnostic on the retained outputs, not from the committed scripts.
3. **Below-target frames make the curves identical.** Where the frame's L1
   peak is below the target, libplacebo leaves the picture nearly untouched,
   and its three curves give the same output. An example is The Sound of
   Music w32 at 1000 nits, a mean of 4.72 for all three. The remaining
   distance there is mostly the black floor (finding 4).
4. **Letterbox bars cost ΔE 10.854 for every mapper.** Outside the L5
   active area, the reference leaves the bars at exactly 0 nits (checked at
   100-nit SDR and 600 nits). libplacebo and the closed form render the bars as picture black
   at the target's 0.005-nit floor (bar median 0.0050 nits on the 2.39:1
   frames checked). 0 against 0.005 nits is ΔE 10.854 per bar pixel. On a
   letterboxed frame this alone puts p95 at 10.85–10.87, whatever the curve
   does. On a 2.39:1 frame (25.6% bars) it puts the full-frame mean at
   2.78, even for a mapper that matches the picture exactly. This was
   checked on the retained outputs, not by a committed script.
5. **Only L1 drives libplacebo.** It ignores the trims (L2, L8), the L3
   offsets, the active area (L5) and the target-display levels (L10). The
   reference and the closed form use them. The largest SDR distances are
   The Godfather Part II (default means 31.6 and 39.3), Last Breath (21.2,
   27.1) and Little Brother (14.2, 25.4).

Full frame and active area differ much more for the closed form than for
libplacebo, for two reasons. First, the bar floor (finding 4) gives The
Beekeeper, Companion and The Sound of Music full-frame means of 2.78–3.39
and p95 of 10.85 or more. Second, on titles with thin bars (The Godfather
Part II, Little Brother), the reference spreads picture detail one to four
rows into the bars. The closed form models the picture only inside the L5
area, so those rows also count against it. Its per-frame active-area means
are 0.00–0.75.

## jellyfin-ffmpeg

**Release.** jellyfin-ffmpeg 8.1.3-1 (tag `v8.1.3-1`, commit `253db2a`), the
version Plurx Cinema pins, unmodified. The assets used, each matching the
release's published SHA-256:

| Asset | SHA-256 | Used for |
|---|---|---|
| `jellyfin-ffmpeg_8.1.3-1_portable_linux64-gpl.tar.xz` | `b86dc023…` | tonemapx, CUDA, OpenCL |
| `jellyfin-ffmpeg8_8.1.3-1-resolute_amd64.deb` | `2f4cf159…` | VAAPI, with the Intel media driver it ships |
| `jellyfin-ffmpeg_8.1.3-1_portable_macarm64-gpl.tar.xz` | `22445d72…` | VideoToolbox |

The `.deb` was unpacked into the work directory and run from there; nothing
was installed. With the portable build, the host's own Intel driver
(iHD 26.2.4) fails every `tonemap_vaapi` frame in VPP picture processing.
The release's packaged iHD 26.3.5 succeeds, and that is how jellyfin deploys
VAAPI.

**Hardware.** Linux filters ran on lab5: an Intel Core Ultra 9 185H iGPU for
VAAPI, and an RTX 4080 Laptop GPU (driver 615.71.09) for CUDA and OpenCL.
VideoToolbox ran on an Apple M5 Max under macOS 27.2.1.

**Input.** Each frame's 12-second source clip was cut again from the library
with the corpus selection's own cut (stream copy). Its decoded frame at the
recorded capture time was used. Frames are counted from the clip's first
decoded timestamp. Two clips (Companion 91133, Smile w33) start on an open
GOP whose two leading frames the decoder drops. A first pass that counted
from zero landed two frames late on those clips. The base-layer alignment
check caught it, and both frames were rendered again.
The clips' container bytes differ from the
recorded hashes, because the muxer image has changed since; `MANIFEST.json`
records both. `run_jellyfin.py verify` compares each clip's Dolby Vision
RPU summary with the recorded one: frame count, profile, CM version, L1,
L5, L6 and trims. All 12 match. On all 12 frames the decoded capture frame is
closer to the master than either neighbour (`aligned` in the base-layer table).
The Sound of Music's source is no longer in the library, so jellyfin covers
12 frames and 7 titles. Each output was converted by the release's own
swscale to planar float RGB, decoded as BT.709 limited range, then scored like
libplacebo's SDR output. Every SDR output was checked to carry BT.709
limited-range frame tags. tonemap_vaapi's stream reports a BT.2020 matrix,
but its frames carry BT.709: swscale's automatic matrix gives the same bytes
as BT.709, not BT.2020.

**Settings.** For each filter, "default" means the filter with no options.
"Plurx" means the options Plurx passes in
`crates/plurx-core/src/transcode` at `5330359`:

| Filter | Plurx options |
|---|---|
| tonemapx | `tonemap=bt2390:transfer=bt709:matrix=bt709:primaries=bt709:range=tv:format=yuv420p:apply_dovi=1` (its Dolby Vision SDR graph) |
| tonemap_cuda, tonemap_opencl | `tonemap=hable:tonemap_mode=max:desat=0:transfer=bt709:matrix=bt709:primaries=bt709:range=tv:format=nv12` (its HDR10 graph terms) |
| tonemap_vaapi | `format=nv12:matrix=bt709:transfer=bt709:primaries=bt709` |
| tonemap_videotoolbox | Its Metal Dolby Vision graph minus the guard: `format=yuv420p10le,setparams=colorspace=unknown,format=p010le,hwupload,tonemap_videotoolbox=tonemap=bt2390:transfer=bt709:matrix=bt709:primaries=bt709:range=tv:format=nv12:apply_dovi=1` |

Plurx appends `require_dovi=1` to the VideoToolbox graph. The unmodified
release does not declare that option, and Plurx's own capability check would
block its Metal route on this release. The option only refuses non-DV input
and has no rendering term, so it was left out. This is therefore not a graph
Plurx would run on this release, and it stays out of the headline.

**How jellyfin applies Dolby Vision.** All line numbers below are in the
release's `debian/patches` at the tag.

- Every DV-capable filter maps the RPU's reshaping only when
  `disable_residual_flag` is set, that is, only when no enhancement layer is
  needed. See `0004-add-cuda-tonemap-impl.patch:3082`,
  `0007-add-bt2390-eetf-and-code-refactor-to-opencl-tonemap.patch:3089` and
  `0046-add-vf-tonemap-videotoolbox-filter.patch:1890`. For profile 7 FEL
  frames, every filter therefore tone-maps the HDR10 base layer. It still
  takes the source peak from the RPU.
- tonemapx also requires `vdr_rpu_profile == 0`
  (`0053-add-simd-optimized-tonemapx-filter.patch:4183`). Its source comment
  says that, for performance, it reshapes only when such content needs it,
  for example profile 5. For profile 8 it also tone-maps the base layer.
- tonemap_vaapi has no Dolby Vision path. Its result is the Intel driver's
  VPP HDR-to-SDR tone mapping at iHD 26.3.5, not jellyfin filter code.
- On profile 7 FEL frames, the VideoToolbox graph minus the guard aborts on a
  filter assertion. It clears the colourspace, and the filter attaches no
  Dolby Vision mapping for an RPU that needs an enhancement layer. Those five
  cells are reported as aborted, not scored.

libplacebo, the closed form and the reference all start from the full
reconstruction. The base-layer table below measures what jellyfin leaves out
when it does not reshape. It compares the decoded base layer with the
reconstructed master: an input divergence, not a distance from the reference
grade. The base layer was decoded with its neighbouring frames on each side.
The capture frame was the closest of the three to the master on every frame
(`aligned`).

### 100-nit SDR on the 12 jellyfin frames

Closed form and libplacebo rows are restricted to the frames jellyfin was scored on.

| Mapper | n | mean | p95 | active mean | active p95 |
|---|---|---|---|---|---|
| closed form (in-sample) | 12 | 1.75 | 6.39 | 0.16 | 0.57 |
| libplacebo default | 12 | 18.43 | 30.78 | 18.62 | 30.82 |
| libplacebo BT.2390 | 12 | 9.85 | 18.33 | 9.86 | 17.90 |
| jellyfin tonemapx default | 12 | 17.77 | 31.31 | 18.25 | 31.66 |
| jellyfin tonemapx Plurx | 12 | 17.81 | 31.38 | 18.30 | 31.74 |
| jellyfin CUDA default | 12 | 18.36 | 31.41 | 18.94 | 31.76 |
| jellyfin CUDA Plurx | 12 | 37.98 | 66.77 | 40.68 | 67.42 |
| jellyfin OpenCL default | 12 | 18.19 | 31.22 | 18.73 | 31.58 |
| jellyfin OpenCL Plurx | 12 | 35.49 | 64.52 | 37.78 | 65.23 |
| jellyfin VAAPI default | 12 | 52.39 | 80.85 | 57.79 | 81.34 |
| jellyfin VAAPI Plurx | 12 | 52.39 | 80.85 | 57.79 | 81.34 |
| jellyfin VT default | 12 | 17.83 | 30.01 | 18.39 | 30.37 |
| jellyfin VT Plurx minus guard | 7 | 16.64 | 30.14 | 16.88 | 30.65 |


**Findings.**

1. **jellyfin's defaults land where libplacebo's default does.** tonemapx,
   CUDA, OpenCL and VideoToolbox at their defaults (BT.2390 curve, BT.709 output)
   all sit at a mean of 17.8–18.4. That is about twice libplacebo's own
   BT.2390 distance, and about ten times the closed form's.
2. **The Plurx tonemapx options barely move the result** (17.81 against
   17.77). They restate the default curve, transfer, matrix and primaries,
   and set only the range and output format.
3. **Plurx's HDR10 GPU terms double the distance.** `hable` with
   `tonemap_mode=max` puts CUDA and OpenCL at a mean of 35–38. Plurx uses
   these terms for every source it routes as HDR10, which includes Profile 7
   and 8.1 Dolby Vision titles on the ordinary path
   ([below](#what-the-targets-mean-and-where-plurx-uses-each-mapper)).
4. **tonemap_vaapi is farthest.** Intel's VPP tone mapping ignores the
   Dolby Vision metadata and lands at a mean of 52. Its default and Plurx
   options give identical output.
5. **VideoToolbox minus guard** scores 16.64 / 30.14 on the 7 frames where it
   runs; the 5 profile 7 FEL cells aborted. It is not a Plurx-runnable graph
   on this release.
6. **The missing reshaping is small for most frames, not all.** The
   unreshaped base layer is within a mean of 0.4–0.9 of the master on five
   of seven profile 8 frames, and 1.6–1.7 on Smile and The Beekeeper (P7 FEL).
   On Little Brother (P8, means 17.8 and 19.3) and The Godfather Part II
   (P7 FEL, 7.3 and 8.8), the base layer alone is already far from the
   picture every other mapper starts from. That gap comes before any tone
   mapping.

### jellyfin-ffmpeg unreshaped base layer against the reconstructed master

| Title | Frame | Profile | mean | p95 | active mean | aligned |
|---|---|---|---|---|---|---|
| Companion | 19377 | 8 | 0.56 | 1.64 | 0.75 | True |
| Companion | 91133 | 8 | 0.90 | 2.00 | 1.21 | True |
| Dumb Money | 31386 | 8 | 0.42 | 1.47 | 0.56 | True |
| Last Breath | 122865 | 8 | 0.88 | 1.68 | 0.88 | True |
| Last Breath | 98208 | 8 | 0.74 | 1.72 | 0.74 | True |
| Little Brother | 10762 | 8 | 17.83 | 33.46 | 18.33 | True |
| Little Brother | 94639 | 8 | 19.32 | 45.19 | 19.93 | True |
| Smile | w33 | 7 (FEL) | 1.74 | 4.60 | 1.95 | True |
| The Beekeeper | 116893 | 7 (FEL) | 1.56 | 3.63 | 2.08 | True |
| The Beekeeper | 119620 | 7 (FEL) | 1.56 | 4.37 | 2.10 | True |
| The Godfather Part II | w28 | 7 (FEL) | 8.76 | 24.10 | 9.05 | True |
| The Godfather Part II | w43 | 7 (FEL) | 7.30 | 16.45 | 7.56 | True |

## Reconciliation with plurx #1289

Every figure on this page and in plurx #1289 is standard ΔE ITP (BT.2124,
including the ×720 scale). #1289's mean of 0.0036–0.0055 for its four CM v2.9
titles at 600 nits is the **L5 active-area** mean: Plurx's CM v2.9
qualification counts only the active picture. This page's full-frame means
(0.67–3.68 for those titles) also include the letterbox bar rows. The
reference leaves those rows at 0 nits where the mappers put black at
0.005 nits, and spreads picture detail into the rows next to the picture
(finding 4).
The two figures differ by region, not by unit. On the same four titles at 600
nits, the closed form's active-area means here are 0.0022–0.0047. This page measures a
later closed-form revision (`5330359`, method v6) on its own frame set. The
small difference from #1289 was not traced further. Frame averages per title:

| Title | Frames | closed form (in-sample) full mean / p95 | closed form (in-sample) active mean / p95 | libplacebo default full mean / p95 | libplacebo default active mean / p95 | libplacebo BT.2390 full mean / p95 | libplacebo BT.2390 active mean / p95 |
|---|---|---|---|---|---|---|---|
| The Godfather Part II | 2 | 0.67 / 0.0080 | 0.0037 / 0.0078 | 20.32 / 31.37 | 20.70 / 31.40 | 4.80 / 12.71 | 4.55 / 10.65 |
| The Sound of Music | 2 | 3.09 / 16.07 | 0.0047 / 0.0081 | 7.28 / 10.87 | 6.43 / 9.24 | 7.16 / 10.87 | 6.28 / 8.99 |
| Smile | 1 | 1.33 / 11.91 | 0.0039 / 0.0080 | 3.23 / 10.87 | 2.28 / 7.02 | 3.38 / 10.87 | 2.44 / 6.80 |
| Dumb Money | 1 | 3.68 / 14.35 | 0.0022 / 0.0049 | 4.87 / 10.87 | 2.80 / 4.43 | 4.60 / 10.87 | 2.43 / 4.34 |

## What the targets mean, and where Plurx uses each mapper

**Every target here is Dolby Vision display mapping, not native Dolby Vision
output.** A Dolby Vision title is a master grade plus per-shot metadata that
says how to map it to dimmer displays. The 100-nit SDR, 600-nit and 1000-nit
cells score that mapping: what each mapper draws for a display that cannot
show the master. The reference is Dolby's own render for the same target.
Nothing here measures a Dolby Vision display doing its own mapping, because
neither libplacebo nor jellyfin-ffmpeg does that.

**Where Plurx runs each mapper** (Plurx main 6dcaafb, 2026-12-05). What an
ordinary transcode does depends on the profile. Profile 7 and 8.1 titles have
an HDR10-compatible base layer, and Plurx routes them as HDR10: the ordinary
graph reads no RPU. Only Profile 5 takes the RPU-applying `tonemapx` graph.

| Client display | Source | What Plurx sends | Mapper | Nearest row above |
|---|---|---|---|---|
| Dolby Vision (Apple TV, iPhone, Android clients) | Profile it accepts | The Dolby Vision stream, copied (Profile 7 rewritten to 8.1 where the client does not list 7) | The device's Dolby decoder | Not measured |
| SDR, ordinary path | Profile 7, 8.1 | 100-nit SDR transcode of the base layer | The node's HDR10 graph: `tonemap_cuda`/`tonemap_opencl` or Metal with `hable`, `tonemap_mode=max`; libplacebo BT.2390; VAAPI or QSV; or the CPU `zscale` + `tonemap=hable` chain | CUDA/OpenCL Plurx HDR10 terms, 35–38; VAAPI, 52; the CPU and Metal chains were not scored |
| SDR, ordinary path | Profile 5 | 100-nit SDR transcode | jellyfin `tonemapx` BT.2390 with `apply_dovi=1` (`tonemap_videotoolbox` on macOS) | tonemapx Plurx, 17.81 (scored on Profile 7 and 8 frames) |
| SDR, processed | 5, 7, 8.1, eligible | 100-nit SDR | Closed form | Closed form, 1.75 (0.16 active) |
| HDR10, ordinary path | Profile 7, 8.1 | The base layer, scaled, no RPU applied | The TV's HDR10 tone mapping | Not measured; see the base-layer table for how far Profile 7 FEL bases sit from the master |
| HDR10, ordinary path | Profile 5 | The master grade, reshaped (`tonemapx` passthrough) | The TV's HDR10 tone mapping | Not measured |
| HDR10, processing on, display target off or declined | 5, 7, 8.1 | HDR10-E at the master grade | The TV's HDR10 tone mapping | Not measured |
| HDR10 reporting 400–4999 nits, processed | 5, 7, 8.1, eligible, title brighter than the display's bucket | HDR10-E for the bucket (400, 600, 1000, 1600, 2000 or 4000 nits) | Closed form | Closed form at 600/1000 nits |

The processed rows need all of these; anything else takes the ordinary path:

- Two Playback settings, both default off: "Process Dolby Vision for HDR and
  targeted SDR" (`playback.dolby_vision_hdr_processing`) and
  "Display-targeted HDR10-E / SDR" (`playback.dolby_vision_display_target`).
  The first alone gives the HDR10-E master-grade row.
- A Linux server. Other server builds never attempt the processed upgrade.
- An eligible title: Profile 5 (base compatibility 0), 8.1, or 7 (base
  compatibility 1 or 6), with a complete Dolby Vision L1 scan.
- A client that reports its capabilities and HLS fMP4 HEVC (`hvc1`), no
  burned-in subtitles, and not the continuous adaptive route.

The processed render is an upgrade after the viewer's first frame, so every
session starts on the ordinary path. Most ordinary SDR transcodes of the
corpus's own profiles (7 and 8.1) therefore land nearer the 35–38 rows than
the 17.81 one, on the nodes those rows cover. Those rows are a stand-in,
not Plurx's exact graph ([above](#jellyfin-ffmpeg)):

- On Profile 7 FEL frames, jellyfin's CUDA and OpenCL filters skip the
  reshaping and tone-map the base layer, as Plurx's graph does.
- On Profile 8 frames they apply the RPU's reshaping, which Plurx's graph
  does not. The [unreshaped base-layer table](#jellyfin-ffmpeg-unreshaped-base-layer-against-the-reconstructed-master)
  shows what that leaves out: a mean of 0.4–0.9 on most frames, 17.8 on
  Little Brother.
- The scored rows take the source peak from the RPU. Plurx passes `peak=`
  from MaxCLL, else the mastering maximum, else 1000 nits, so its curve
  differs where those disagree with the RPU.

The Linux player's closed form ran in the private mpv/libplacebo build of
its 0.4.x releases. The 0.5.0 candidate drops that build for system mpv and
a shared native renderer, and is not yet physically accepted (Plurx
`docs/clients/LINUX-PLAYER-PLAN.md`).

**Reach.** Inside Plurx the closed form runs only on the processed rows. The
upstream case rests on playback with no Dolby decoder: mpv and other
libplacebo-based players on PCs, and Jellyfin servers transcoding for
clients that cannot play Dolby Vision. Those map Dolby Vision through
libplacebo or jellyfin-ffmpeg today.

## Limits

- **Selected frames.** 14 frames (12 for jellyfin) from 8 titles (7), chosen
  for the closed form's development, not at random. They are not a sample of
  any catalogue.
- **In-sample closed form.** The closed form was developed and qualified on
  these frames. Several active-area means round to 0.00. Its numbers here show what a
  fitted mapping reaches on its own frames. They are not held-out acceptance
  under [§6](MEASUREMENT_DRIVEN_DEVELOPMENT.md).
- **Virtual display.** All scores compare signals for a declared target. No
  panel was involved and no optical measurement was made, so nothing here is
  a calibrated-accuracy claim.
- **One frame per cell.** Each score is one still frame. Temporal behaviour
  is not measured: libplacebo's peak detection, jellyfin's scene detection
  and the reference's shot-level metadata. libplacebo's peak detection never
  overrides L1 metadata, so a still frame shows its steady state.
- **Player defaults differ.** These are libplacebo's library defaults. mpv
  sets some options differently (for example its HDR contrast recovery
  default is 0), so an mpv user may see different numbers.
- **CPU reference, not shader.** The closed form scored is Plurx's
  double-precision CPU reference. Plurx qualifies its GPU shader against
  that reference separately.
- **Software Vulkan.** libplacebo ran on lavapipe. GPU drivers may differ
  in floating-point detail, not in the mapping.
- **jellyfin at SDR only.** jellyfin-ffmpeg's filters have no option to map
  to a stated HDR target peak, so they are scored at 100-nit SDR only.
- **No native Dolby Vision display.** Every cell is mapping for a display
  that cannot show the master grade. A Dolby Vision device's own mapping is
  not measured.

## Reproduce

Private inputs and reference outputs never enter Git. The reference step
cannot be reproduced from this repository alone: it needs the licensed tools
and a private adapter. With the retained
corpus8 evidence, a host with the licensed tools, and a reference adapter
implementing the contract in `run_baseline.py`:

```bash
python3 tools/libplacebo_baseline/stage_inputs.py CORPUS8_FRAMES_DIR WORK
python3 tools/libplacebo_baseline/prepare_closed_form_control.py PLURX LIBDOVI_RPU_PARSER_H CF
docker build -t lpbase:v7.387.0 CONTEXT   # CONTEXT holds libplacebo/ (v7.387.0) and stock_render.c
python3 tools/libplacebo_baseline/run_baseline.py WORK ADAPTER CF/dm_cpu_control lpbase:v7.387.0 tools/dolby_harness/metric.py
python3 tools/libplacebo_baseline/run_jellyfin.py clips WORK MOVIES PLURX_SERVER_IMAGE
python3 tools/libplacebo_baseline/run_jellyfin.py verify WORK PLURX_SERVER_IMAGE RECORDED_SUMMARIES
python3 tools/libplacebo_baseline/run_jellyfin.py render WORK PORTABLE/ffmpeg linux
LD_LIBRARY_PATH=DEB/lib LIBVA_DRIVERS_PATH=DEB/lib/dri python3 tools/libplacebo_baseline/run_jellyfin.py render WORK DEB/ffmpeg linux   # fills tonemap_vaapi
python3 tools/libplacebo_baseline/run_jellyfin.py render WORK MACARM64/ffmpeg mac   # on a Mac, outputs copied into WORK
python3 tools/libplacebo_baseline/run_jellyfin.py score WORK tools/dolby_harness/metric.py
python3 tools/libplacebo_baseline/summarize.py WORK/results.jsonl WORK/jellyfin.jsonl
python3 tools/libplacebo_baseline/summarize.py --manifest WORK > tools/libplacebo_baseline/MANIFEST.json
```

The private result rows, reference records and logs are retained outside
Git. [`MANIFEST.json`](../tools/libplacebo_baseline/MANIFEST.json) lists
every input, tool and output hash.

## Full tables

### libplacebo and closed form: frame averages by target

| Target | Statistic | closed form (in-sample) | libplacebo default | libplacebo BT.2390 |
|---|---|---|---|---|
| 100-nit SDR (BT.709, BT.1886) | mean | 1.87 (n=14) | 17.02 (n=14) | 10.45 (n=14) |
| 100-nit SDR (BT.709, BT.1886) | p95 | 7.08 (n=14) | 28.98 (n=14) | 18.37 (n=14) |
| 100-nit SDR (BT.709, BT.1886) | active mean | 0.21 (n=14) | 17.11 (n=14) | 10.57 (n=14) |
| 100-nit SDR (BT.709, BT.1886) | active p95 | 0.75 (n=14) | 28.91 (n=14) | 17.89 (n=14) |
| 600-nit PQ, P3 D65 | mean | 1.76 (n=14) | 8.83 (n=14) | 6.48 (n=14) |
| 600-nit PQ, P3 D65 | p95 | 7.27 (n=14) | 15.96 (n=14) | 13.58 (n=14) |
| 600-nit PQ, P3 D65 | active mean | 0.00 (n=14) | 7.88 (n=14) | 5.76 (n=14) |
| 600-nit PQ, P3 D65 | active p95 | 0.00 (n=14) | 12.85 (n=14) | 10.61 (n=14) |
| 1000-nit PQ, P3 D65 | mean | 1.56 (n=12) | 7.39 (n=12) | 4.13 (n=12) |
| 1000-nit PQ, P3 D65 | p95 | 6.06 (n=12) | 13.86 (n=12) | 10.46 (n=12) |
| 1000-nit PQ, P3 D65 | active mean | 0.00 (n=12) | 6.46 (n=12) | 3.06 (n=12) |
| 1000-nit PQ, P3 D65 | active p95 | 0.00 (n=12) | 10.86 (n=12) | 6.85 (n=12) |

### 100-nit SDR (BT.709, BT.1886): full frame

| Title | Frame | closed form (in-sample) mean | closed form (in-sample) p95 | libplacebo default mean | libplacebo default p95 | libplacebo BT.2390 mean | libplacebo BT.2390 p95 |
|---|---|---|---|---|---|---|---|
| Companion | 19377 | 3.29 | 12.82 | 7.15 | 10.87 | 5.94 | 13.75 |
| Companion | 91133 | 3.33 | 12.98 | 11.40 | 15.31 | 8.99 | 22.35 |
| **Companion** | *average* | **3.31** | **12.90** | **9.28** | **13.09** | **7.46** | **18.05** |
| Dumb Money | 31386 | 2.90 | 10.85 | 7.32 | 19.01 | 5.91 | 10.87 |
| Last Breath | 122865 | 0.00 | 0.00 | 21.15 | 33.68 | 7.33 | 18.15 |
| Last Breath | 98208 | 0.00 | 0.00 | 27.14 | 62.95 | 10.43 | 25.45 |
| **Last Breath** | *average* | **0.00** | **0.00** | **24.14** | **48.31** | **8.88** | **21.80** |
| Little Brother | 10762 | 0.53 | 0.00 | 25.43 | 39.35 | 4.57 | 13.47 |
| Little Brother | 94639 | 0.46 | 0.00 | 14.21 | 22.68 | 4.81 | 7.57 |
| **Little Brother** | *average* | **0.49** | **0.00** | **19.82** | **31.01** | **4.69** | **10.52** |
| Smile | w33 | 1.91 | 11.86 | 7.24 | 10.87 | 12.34 | 20.43 |
| The Beekeeper | 116893 | 2.78 | 10.85 | 15.09 | 24.20 | 31.11 | 47.00 |
| The Beekeeper | 119620 | 2.78 | 10.85 | 14.10 | 26.91 | 4.40 | 10.87 |
| **The Beekeeper** | *average* | **2.78** | **10.85** | **14.59** | **25.55** | **17.75** | **28.93** |
| The Godfather Part II | w28 | 1.50 | 4.07 | 31.61 | 51.99 | 9.12 | 12.85 |
| The Godfather Part II | w43 | 1.55 | 2.43 | 39.32 | 51.53 | 13.21 | 17.24 |
| **The Godfather Part II** | *average* | **1.53** | **3.25** | **35.47** | **51.76** | **11.16** | **15.04** |
| The Sound of Music | w32 | 2.51 | 11.51 | 12.40 | 25.55 | 7.42 | 10.87 |
| The Sound of Music | w7 | 2.64 | 10.85 | 4.74 | 10.87 | 20.69 | 26.28 |
| **The Sound of Music** | *average* | **2.58** | **11.18** | **8.57** | **18.21** | **14.06** | **18.57** |

### 100-nit SDR (BT.709, BT.1886): L5 active area

| Title | Frame | closed form (in-sample) active_mean | closed form (in-sample) active_p95 | libplacebo default active_mean | libplacebo default active_p95 | libplacebo BT.2390 active_mean | libplacebo BT.2390 active_p95 |
|---|---|---|---|---|---|---|---|
| Companion | 19377 | 0.00 | 0.00 | 5.87 | 10.00 | 4.23 | 16.06 |
| Companion | 91133 | 0.00 | 0.00 | 11.58 | 15.35 | 8.34 | 23.02 |
| **Companion** | *average* | **0.00** | **0.00** | **8.73** | **12.68** | **6.29** | **19.54** |
| Dumb Money | 31386 | 0.16 | 0.31 | 6.10 | 20.42 | 4.20 | 7.37 |
| Last Breath | 122865 | 0.00 | 0.00 | 21.15 | 33.68 | 7.33 | 18.15 |
| Last Breath | 98208 | 0.00 | 0.00 | 27.14 | 62.95 | 10.43 | 25.45 |
| **Last Breath** | *average* | **0.00** | **0.00** | **24.14** | **48.31** | **8.88** | **21.80** |
| Little Brother | 10762 | 0.00 | 0.00 | 25.92 | 39.38 | 4.24 | 12.94 |
| Little Brother | 94639 | 0.00 | 0.00 | 14.28 | 22.69 | 4.50 | 7.32 |
| **Little Brother** | *average* | **0.00** | **0.00** | **20.10** | **31.04** | **4.37** | **10.13** |
| Smile | w33 | 0.67 | 2.69 | 6.79 | 9.99 | 12.52 | 20.63 |
| The Beekeeper | 116893 | 0.00 | 0.00 | 16.53 | 24.38 | 38.05 | 47.18 |
| The Beekeeper | 119620 | 0.00 | 0.00 | 15.20 | 27.34 | 2.18 | 6.49 |
| **The Beekeeper** | *average* | **0.00** | **0.00** | **15.87** | **25.86** | **20.11** | **26.84** |
| The Godfather Part II | w28 | 0.75 | 2.54 | 32.45 | 52.04 | 9.05 | 12.89 |
| The Godfather Part II | w43 | 0.32 | 1.28 | 40.47 | 51.56 | 13.30 | 17.25 |
| **The Godfather Part II** | *average* | **0.54** | **1.91** | **36.46** | **51.80** | **11.17** | **15.07** |
| The Sound of Music | w32 | 0.38 | 1.53 | 12.76 | 26.17 | 6.60 | 9.44 |
| The Sound of Music | w7 | 0.69 | 2.15 | 3.29 | 8.77 | 23.03 | 26.33 |
| **The Sound of Music** | *average* | **0.54** | **1.84** | **8.03** | **17.47** | **14.81** | **17.88** |

### 600-nit PQ, P3 D65: full frame

| Title | Frame | closed form (in-sample) mean | closed form (in-sample) p95 | libplacebo default mean | libplacebo default p95 | libplacebo BT.2390 mean | libplacebo BT.2390 p95 |
|---|---|---|---|---|---|---|---|
| Companion | 19377 | 2.78 | 10.85 | 5.46 | 10.87 | 4.57 | 10.87 |
| Companion | 91133 | 2.78 | 10.85 | 3.86 | 10.87 | 4.37 | 10.87 |
| **Companion** | *average* | **2.78** | **10.85** | **4.66** | **10.87** | **4.47** | **10.87** |
| Dumb Money | 31386 | 3.68 | 14.35 | 4.87 | 10.87 | 4.60 | 10.87 |
| Last Breath | 122865 | 0.00 | 0.00 | 13.91 | 21.52 | 5.88 | 21.35 |
| Last Breath | 98208 | 0.00 | 0.00 | 16.98 | 36.28 | 5.37 | 19.70 |
| **Last Breath** | *average* | **0.00** | **0.00** | **15.44** | **28.90** | **5.62** | **20.52** |
| Little Brother | 10762 | 0.48 | 0.00 | 8.37 | 10.81 | 13.78 | 16.95 |
| Little Brother | 94639 | 0.45 | 0.00 | 2.76 | 5.18 | 2.86 | 4.90 |
| **Little Brother** | *average* | **0.46** | **0.00** | **5.57** | **7.99** | **8.32** | **10.92** |
| Smile | w33 | 1.33 | 11.91 | 3.23 | 10.87 | 3.38 | 10.87 |
| The Beekeeper | 116893 | 2.78 | 10.85 | 4.88 | 10.87 | 17.94 | 25.68 |
| The Beekeeper | 119620 | 2.78 | 10.85 | 4.05 | 10.87 | 4.00 | 10.87 |
| **The Beekeeper** | *average* | **2.78** | **10.85** | **4.47** | **10.87** | **10.97** | **18.27** |
| The Godfather Part II | w28 | 0.61 | 0.01 | 19.79 | 32.61 | 5.08 | 14.56 |
| The Godfather Part II | w43 | 0.73 | 0.01 | 20.84 | 30.13 | 4.51 | 10.87 |
| **The Godfather Part II** | *average* | **0.67** | **0.01** | **20.32** | **31.37** | **4.80** | **12.71** |
| The Sound of Music | w32 | 2.78 | 14.46 | 5.35 | 10.87 | 5.35 | 10.87 |
| The Sound of Music | w7 | 3.39 | 17.68 | 9.21 | 10.87 | 8.97 | 10.87 |
| **The Sound of Music** | *average* | **3.09** | **16.07** | **7.28** | **10.87** | **7.16** | **10.87** |

### 600-nit PQ, P3 D65: L5 active area

| Title | Frame | closed form (in-sample) active_mean | closed form (in-sample) active_p95 | libplacebo default active_mean | libplacebo default active_p95 | libplacebo BT.2390 active_mean | libplacebo BT.2390 active_p95 |
|---|---|---|---|---|---|---|---|
| Companion | 19377 | 0.00 | 0.00 | 3.59 | 4.48 | 2.40 | 3.38 |
| Companion | 91133 | 0.00 | 0.00 | 1.44 | 2.98 | 2.13 | 3.12 |
| **Companion** | *average* | **0.00** | **0.00** | **2.52** | **3.73** | **2.27** | **3.25** |
| Dumb Money | 31386 | 0.00 | 0.00 | 2.80 | 4.43 | 2.43 | 4.34 |
| Last Breath | 122865 | 0.00 | 0.00 | 13.91 | 21.52 | 5.88 | 21.35 |
| Last Breath | 98208 | 0.00 | 0.00 | 16.98 | 36.28 | 5.37 | 19.70 |
| **Last Breath** | *average* | **0.00** | **0.00** | **15.44** | **28.90** | **5.62** | **20.52** |
| Little Brother | 10762 | 0.00 | 0.00 | 8.18 | 10.53 | 13.80 | 16.93 |
| Little Brother | 94639 | 0.01 | 0.00 | 2.38 | 4.89 | 2.49 | 4.44 |
| **Little Brother** | *average* | **0.01** | **0.00** | **5.28** | **7.71** | **8.15** | **10.68** |
| Smile | w33 | 0.00 | 0.01 | 2.28 | 7.02 | 2.44 | 6.80 |
| The Beekeeper | 116893 | 0.00 | 0.00 | 2.82 | 3.67 | 20.36 | 26.42 |
| The Beekeeper | 119620 | 0.00 | 0.00 | 1.71 | 2.87 | 1.64 | 2.72 |
| **The Beekeeper** | *average* | **0.00** | **0.00** | **2.27** | **3.27** | **11.00** | **14.57** |
| The Godfather Part II | w28 | 0.00 | 0.01 | 20.15 | 32.65 | 4.84 | 15.02 |
| The Godfather Part II | w43 | 0.00 | 0.01 | 21.25 | 30.14 | 4.26 | 6.28 |
| **The Godfather Part II** | *average* | **0.00** | **0.01** | **20.70** | **31.40** | **4.55** | **10.65** |
| The Sound of Music | w32 | 0.00 | 0.01 | 4.04 | 7.76 | 4.04 | 7.76 |
| The Sound of Music | w7 | 0.00 | 0.01 | 8.82 | 10.71 | 8.52 | 10.22 |
| **The Sound of Music** | *average* | **0.00** | **0.01** | **6.43** | **9.24** | **6.28** | **8.99** |

### 1000-nit PQ, P3 D65: full frame

| Title | Frame | closed form (in-sample) mean | closed form (in-sample) p95 | libplacebo default mean | libplacebo default p95 | libplacebo BT.2390 mean | libplacebo BT.2390 p95 |
|---|---|---|---|---|---|---|---|
| Companion | 19377 | 2.78 | 10.85 | 6.27 | 10.87 | 5.50 | 10.87 |
| Companion | 91133 | 2.78 | 10.85 | 5.07 | 10.87 | 4.36 | 10.87 |
| **Companion** | *average* | **2.78** | **10.85** | **5.67** | **10.87** | **4.93** | **10.87** |
| Last Breath | 122865 | 0.00 | 0.00 | 9.22 | 14.10 | 3.29 | 11.90 |
| Last Breath | 98208 | 0.00 | 0.00 | 12.83 | 26.75 | 4.13 | 13.94 |
| **Last Breath** | *average* | **0.00** | **0.00** | **11.02** | **20.42** | **3.71** | **12.92** |
| Little Brother | 10762 | 0.48 | 0.00 | 3.03 | 7.67 | 4.16 | 6.07 |
| Little Brother | 94639 | 0.45 | 0.00 | 4.94 | 7.85 | 3.45 | 6.90 |
| **Little Brother** | *average* | **0.47** | **0.00** | **3.98** | **7.76** | **3.80** | **6.49** |
| The Beekeeper | 116893 | 2.78 | 10.85 | 3.73 | 10.87 | 3.58 | 10.87 |
| The Beekeeper | 119620 | 2.78 | 10.85 | 4.94 | 10.87 | 4.20 | 10.87 |
| **The Beekeeper** | *average* | **2.78** | **10.85** | **4.34** | **10.87** | **3.89** | **10.87** |
| The Godfather Part II | w28 | 0.54 | 0.00 | 14.84 | 24.63 | 3.79 | 10.87 |
| The Godfather Part II | w43 | 0.52 | 0.00 | 12.79 | 20.17 | 2.09 | 10.69 |
| **The Godfather Part II** | *average* | **0.53** | **0.00** | **13.82** | **22.40** | **2.94** | **10.78** |
| The Sound of Music | w32 | 2.59 | 13.50 | 4.72 | 10.87 | 4.72 | 10.87 |
| The Sound of Music | w7 | 3.03 | 15.77 | 6.25 | 10.88 | 6.25 | 10.88 |
| **The Sound of Music** | *average* | **2.81** | **14.64** | **5.49** | **10.87** | **5.49** | **10.87** |

### 1000-nit PQ, P3 D65: L5 active area

| Title | Frame | closed form (in-sample) active_mean | closed form (in-sample) active_p95 | libplacebo default active_mean | libplacebo default active_p95 | libplacebo BT.2390 active_mean | libplacebo BT.2390 active_p95 |
|---|---|---|---|---|---|---|---|
| Companion | 19377 | 0.00 | 0.00 | 4.68 | 5.92 | 3.65 | 5.29 |
| Companion | 91133 | 0.00 | 0.00 | 3.07 | 6.68 | 2.12 | 6.37 |
| **Companion** | *average* | **0.00** | **0.00** | **3.88** | **6.30** | **2.88** | **5.83** |
| Last Breath | 122865 | 0.00 | 0.00 | 9.22 | 14.10 | 3.29 | 11.90 |
| Last Breath | 98208 | 0.00 | 0.00 | 12.83 | 26.75 | 4.13 | 13.94 |
| **Last Breath** | *average* | **0.00** | **0.00** | **11.02** | **20.42** | **3.71** | **12.92** |
| Little Brother | 10762 | 0.01 | 0.00 | 2.63 | 6.39 | 3.82 | 4.78 |
| Little Brother | 94639 | 0.01 | 0.00 | 4.64 | 7.50 | 3.09 | 6.43 |
| **Little Brother** | *average* | **0.01** | **0.00** | **3.64** | **6.94** | **3.46** | **5.60** |
| The Beekeeper | 116893 | 0.00 | 0.00 | 1.27 | 1.87 | 1.07 | 1.53 |
| The Beekeeper | 119620 | 0.00 | 0.00 | 2.90 | 4.21 | 1.90 | 3.12 |
| **The Beekeeper** | *average* | **0.00** | **0.00** | **2.09** | **3.04** | **1.49** | **2.32** |
| The Godfather Part II | w28 | 0.00 | 0.00 | 15.00 | 24.66 | 3.50 | 10.78 |
| The Godfather Part II | w43 | 0.00 | 0.00 | 12.87 | 20.19 | 1.74 | 6.03 |
| **The Godfather Part II** | *average* | **0.00** | **0.00** | **13.93** | **22.42** | **2.62** | **8.41** |
| The Sound of Music | w32 | 0.00 | 0.00 | 3.26 | 5.99 | 3.26 | 5.99 |
| The Sound of Music | w7 | 0.00 | 0.00 | 5.16 | 6.06 | 5.16 | 6.06 |
| **The Sound of Music** | *average* | **0.00** | **0.00** | **4.21** | **6.03** | **4.21** | **6.03** |


### jellyfin-ffmpeg at 100-nit SDR: full frame

| Title | Frame | tonemapx default mean | tonemapx default p95 | tonemapx Plurx mean | tonemapx Plurx p95 | CUDA default mean | CUDA default p95 | CUDA Plurx mean | CUDA Plurx p95 | OpenCL default mean | OpenCL default p95 | OpenCL Plurx mean | OpenCL Plurx p95 | VAAPI default mean | VAAPI default p95 | VAAPI Plurx mean | VAAPI Plurx p95 | VT default mean | VT default p95 | VT Plurx minus guard mean | VT Plurx minus guard p95 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Companion | 19377 | 8.92 | 16.85 | 9.02 | 16.80 | 10.24 | 18.38 | 21.58 | 50.26 | 9.86 | 18.09 | 18.48 | 47.31 | 36.33 | 72.97 | 36.33 | 72.97 | 9.92 | 18.13 | 9.05 | 16.99 |
| Companion | 91133 | 14.34 | 22.74 | 14.37 | 22.84 | 15.11 | 23.69 | 34.69 | 58.20 | 15.03 | 23.54 | 32.94 | 56.17 | 51.15 | 80.98 | 51.15 | 80.98 | 15.61 | 23.54 | 15.09 | 22.92 |
| **Companion** | *average* | **11.63** | **19.79** | **11.70** | **19.82** | **12.68** | **21.04** | **28.13** | **54.23** | **12.44** | **20.82** | **25.71** | **51.74** | **43.74** | **76.97** | **43.74** | **76.97** | **12.77** | **20.83** | **12.07** | **19.95** |
| Dumb Money | 31386 | 8.84 | 24.00 | 9.02 | 24.05 | 9.36 | 25.90 | 18.32 | 49.56 | 9.11 | 25.50 | 15.52 | 45.57 | 34.47 | 77.58 | 34.47 | 77.58 | 9.08 | 25.49 | 8.98 | 24.21 |
| Last Breath | 122865 | 13.57 | 31.39 | 13.60 | 31.43 | 12.93 | 26.93 | 45.89 | 75.04 | 12.77 | 26.74 | 44.24 | 73.30 | 43.96 | 68.57 | 43.96 | 68.57 | 9.15 | 18.48 | 8.68 | 18.07 |
| Last Breath | 98208 | 12.90 | 37.68 | 13.00 | 37.68 | 12.90 | 36.38 | 39.38 | 85.93 | 12.72 | 36.23 | 37.86 | 84.37 | 47.30 | 85.82 | 47.30 | 85.82 | 12.63 | 35.89 | 12.46 | 35.43 |
| **Last Breath** | *average* | **13.23** | **34.54** | **13.30** | **34.56** | **12.91** | **31.65** | **42.64** | **80.48** | **12.75** | **31.49** | **41.05** | **78.83** | **45.63** | **77.20** | **45.63** | **77.20** | **10.89** | **27.18** | **10.57** | **26.75** |
| Little Brother | 10762 | 39.74 | 57.00 | 39.73 | 57.00 | 40.77 | 57.17 | 74.16 | 100.73 | 40.50 | 56.97 | 71.73 | 99.08 | 89.25 | 106.16 | 89.25 | 106.16 | 39.38 | 51.43 | 38.45 | 50.79 |
| Little Brother | 94639 | 23.91 | 43.45 | 23.95 | 43.48 | 25.01 | 42.91 | 40.19 | 67.92 | 24.80 | 42.91 | 36.69 | 65.57 | 61.86 | 89.89 | 61.86 | 89.89 | 24.78 | 42.91 | 23.76 | 42.54 |
| **Little Brother** | *average* | **31.82** | **50.22** | **31.84** | **50.24** | **32.89** | **50.04** | **57.17** | **84.32** | **32.65** | **49.94** | **54.21** | **82.32** | **75.55** | **98.02** | **75.55** | **98.02** | **32.08** | **47.17** | **31.11** | **46.67** |
| Smile | w33 | 11.18 | 16.36 | 11.17 | 16.56 | 11.39 | 17.03 | 33.04 | 54.96 | 11.24 | 16.82 | 31.38 | 52.85 | 50.97 | 74.54 | 50.97 | 74.54 | 11.46 | 16.83 | — | — |
| The Beekeeper | 116893 | 17.12 | 21.80 | 17.13 | 21.96 | 17.55 | 22.33 | 15.74 | 25.18 | 17.65 | 22.49 | 14.09 | 23.69 | 27.47 | 39.47 | 27.47 | 39.47 | 17.50 | 22.07 | — | — |
| The Beekeeper | 119620 | 13.92 | 29.73 | 13.96 | 29.73 | 14.86 | 30.40 | 30.14 | 66.29 | 14.70 | 30.21 | 27.51 | 64.14 | 50.60 | 87.55 | 50.60 | 87.55 | 14.67 | 30.21 | — | — |
| **The Beekeeper** | *average* | **15.52** | **25.77** | **15.55** | **25.84** | **16.20** | **26.37** | **22.94** | **45.73** | **16.17** | **26.35** | **20.80** | **43.92** | **39.03** | **63.51** | **39.03** | **63.51** | **16.08** | **26.14** | — | — |
| The Godfather Part II | w28 | 21.38 | 37.88 | 21.42 | 37.99 | 22.14 | 38.36 | 48.28 | 84.86 | 21.91 | 37.99 | 44.45 | 82.41 | 61.94 | 91.26 | 61.94 | 91.26 | 21.91 | 37.99 | — | — |
| The Godfather Part II | w43 | 27.39 | 36.83 | 27.41 | 37.02 | 28.10 | 37.38 | 54.40 | 82.36 | 27.95 | 37.19 | 51.02 | 79.81 | 73.41 | 95.43 | 73.41 | 95.43 | 27.92 | 37.18 | — | — |
| **The Godfather Part II** | *average* | **24.39** | **37.35** | **24.41** | **37.51** | **25.12** | **37.87** | **51.34** | **83.61** | **24.93** | **37.59** | **47.74** | **81.11** | **67.68** | **93.34** | **67.68** | **93.34** | **24.92** | **37.58** | — | — |
