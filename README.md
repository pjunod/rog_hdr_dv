# rog_hdr_dv — HDR and Dolby Vision on Linux for the ROG Zephyrus G16

Research and patch work on the Linux display stack for the ASUS ROG
Zephyrus G16 (GU605MZ) and its 2560×1600, 240 Hz Samsung OLED panel. It aims
for the picture macOS gives you on the same kind of screen: HDR that just
turns on, Dolby Vision that follows the colourist's grade, and colour that is
consistent from one app to the next. Fixes go into shared Linux components
(the kernel, libdisplay-info, GNOME's Mutter compositor, the playback
libraries) rather than into one app, so that other software and other
machines can benefit. Plurx, the owner's media server, is one consumer; this
repository owns the operating-system display work.

> **Patches to the display stack, with one installer.** The patches change
> the kernel, the display library and the compositor. The compositor and
> display library install as ordinary Ubuntu packages from an APT repository
> ([APT repository](docs/UBUNTU_APT_REPOSITORY.md)); a kernel is installed
> deliberately, per [operations](docs/OPERATIONS.md), never by a repository
> check. Nothing here is upstream yet, and no colour accuracy is claimed
> without an optical measurement of the panel.

[Dolby Vision enhancement-layer reporting](docs/SYSTEM_DOLBY_VISION.md#enhancement-layer-composition-reporting) describes the renderer's composition report, the mpv diagnostics and the headless NVIDIA and Intel checks.

## Current recovery (2026-11-20)

The current-Ubuntu-source security recovery and eight-package colour/subtitle
follow-up are installed: WebKit9, bad10 and matching Showtime5.15, with no
removals and the desktop session kept open. Both earlier ordinary-image
import/recovery controls passed. The new YUV GPU and paused-subtitle API
regressions pass; refreshed browser and normal-player capture acceptance are
in progress.
Scoped APT preferences preserve the patched families, while source monitoring
reports pending security rebuilds.
[Update recovery](docs/UBUNTU_UPDATE_RECOVERY.md) records the confirmed cause,
the package-management fix and the remaining deployment checks.

## Historical qualified baseline (2026-11-17)

That baseline installed GTK `+rogdv6`, WebKit `+rogdv7` and Showtime `+rogdv5.13`.
On the measured P3 chart GNOME Web and Image Viewer agree within one PQ10
code. The first item-7 range, chroma, scaling and cadence-source captures now
have bounded digital diagnostics; the damage-driven stream cannot establish
240 Hz panel cadence or optical accuracy. Ten actual s2idle suspend/resume cycles with the corrected NetworkManager and
a hard-NFS reader passed in two invocations, with one setup-only stop retained.
[Per-cycle results and limits](docs/SUSPEND_NFS_READER.md#ten-cycle-rog-soak--november-16-protocol).
The inherited DV-loss claim remains unconfirmed: normal Profile 8/Profile 7
playback retained DV state, and a seek reproduced the reset log while mapped
callbacks continued. Recovered historical logs place the original resets
6.470154/23.864949 seconds after first mapping, followed by outside-range
session-recreation notices and stale controls; they do not establish persistent
fallback. On November 17 an ordinary live fallback and actual OSC timeline
click replaced the session; captured normal HTTP responses accepted sequence 1
on the new binding; DV progression/mapped returns resumed about 27 seconds
after the click. This adds one bounded runtime acceptance for the existing
Player repair; full-film, every-frame and optical acceptance remain open.
[Reproduction evidence and limits](docs/DV_FALLBACK_REPRODUCTION.md).
These are technical traces; earlier launch initiators and owner visual
observation were not verified, and earlier personal attribution is withdrawn.
[Current status](docs/STATUS.md) ·
[Image-quality methods and findings](docs/IMAGE_QUALITY_STIMULI.md).
The offline source generator also supports exact broadcast fractional cadences;
its capture planner and barcode analyzer retain rational frame timing.
Independent source review, 54 focused checks and an authored FFprobe decode
passed. Source/software-decode evidence and remaining playback/capture
acceptance are distinguished in the [status page](docs/STATUS.md).

mpv's Profile 7 FEL pairing filter now has a regression test that builds it exactly as the series does. Up to `+rogdv5.11` the player paired by timestamp, so two different pictures carrying equal timestamps were composed together; synthetic material shows this, no real title has. On real titles it showed pictures without their enhancement layer, mostly after seeks. Patches 0027 and 0028 fix both; they are installed on the ROG in mpv `+rogdv5.13`. [Layer pairing and findings](docs/FEL_LAYER_PAIRING.md).

The historical coordinated November 9 install completed all 45 planned package changes with zero removals and a clean `dpkg --audit`. At that install, versions included mpv 0.42 `+rogdv5.1`, FFmpeg libavfilter `+rogdv4.2` and Mutter `nativehdr15`. The running GNOME Shell PID remained unchanged during installation. A later normal login loaded the installed Mutter library. Its display state reports the internal panel at 2560×1600 and 240 Hz with colour mode 1. Post-login visual acceptance was pending at that historical handoff; the bounded November 13 checks are recorded above and in the current status. Historical private-compositor playback receipts retain their original scope. [Release and recovery](docs/SYSTEM_DOLBY_VISION.md) · [Desktop handoff](docs/SOFTWARE_DELIVERY.md).

The installed 45-package panel release extends target-aware Dolby playback to ordinary GTK video widgets. In pre-install qualification, two views sharing a movie retained their own display state. A 616→308→616 cd/m² round trip changed 194,000 ten-bit compositor pixels and returned exactly to the original frame. APT rehearsed the full install and exact rollback. [Current status and held-out quality measurements](docs/STATUS.md).

Before installation, the candidate player also ran a genuine movie-frame comparison against Dolby's render of the original master. The published 1080p Profile 5 release and the 4K master differ in resolution and delivered metadata. The controls quantify both effects. The project provides an offline APT rehearsal for testing a candidate and its exact rollback on the destination system. [Movie-frame comparison](evidence/dolby-sol-levante-frame714.json) · [Package rehearsal](docs/SYSTEM_DOLBY_VISION.md#rehearse-a-local-package-bundle).

The October 29 kernel was build-ID verified to contain CVE-2026-98432's fix. The five display patches
are rebased onto Ubuntu `7.3.0-10.10` (released Linux 7.3), which includes
the fix and retains Ubuntu security policies; see the
[kernel rebase](docs/KERNEL_REBASE.md) for build and deployment evidence.

| Area | State | Where it stands |
|---|---|---|
| HDR detection on the internal panel | **Working** since 2026-10-08 | The panel's DisplayID HDR description is parsed, so HDR is offered and HDR10 plays |
| Kernel security rebase | **Installed; CVE fix verified** (2026-10-29); **nativehdr5 is the boot default** (2026-12-30) | October rebase: Ubuntu `7.3.0-10.10` (Linux 7.3) plus the four HDR patches and the i915 VRR patch; bounded owner-attended fullscreen/VRR pass on November 2. It has since been replaced by `7.3.0-15.15+nativehdr5`, which adds a sixth patch for the panel's self-refresh delay; nativehdr4 is the fallback ([rebase](docs/KERNEL_REBASE.md)) |
| HDR desktop session | **Installed** | Current effective range about 0.0005–616 cd/m² (firmware values) and primaries are reported separately from the BT.2020/PQ encoding |
| HLG, highlight mapping, gamut compression | **Installed** | The compositor maps highlights to the panel and compresses out-of-gamut colour toward it |
| HDR targets on external CTA monitors and native SDR panels | **Installed** (in `nativehdr10`) | Not yet tried on an external monitor |
| Night Light in HDR, per-monitor overrides | **Installed** (since `nativehdr10`, now installed `nativehdr15`; post-login visual acceptance pending) | October 15 warm HDR/SDR observations and persistence accepted; no post-update acceptance inferred |
| Ubuntu packages | **Aptly HTTPS feed active** | The ROG source switch preserved all runtime versions. New runtime releases use the central publisher after qualification. [Package delivery](docs/PACKAGE_DELIVERY.md) |
| Private package output retention | **Implemented** | Exclusive durable run directories preserve future source/build/rollback outputs without destructive reuse; existing nativehdr13 original-record recovery is separate ([retention](docs/UBUNTU_APT_REPOSITORY.md#private-source-and-recovery-output-retention)) |
| Dolby Vision display mapping | **Reference comparison on four titles** | The private CM v4.0 and CM v2.9 implementation achieved mean ΔE_ITP of 0.0036–0.0055 on selected frames at 600 cd/m². At the firmware-declared panel target, the staged mpv window had mean ΔE ITP 0.651 and p95 1.274 on one full-raster chart, after decoding the window’s reference-white gain. Optical calibration remains open. |
| Shared Dolby Vision playback and export | **mpv Wayland and FFmpeg Intel export verified** | Normal Ubuntu mpv and FFmpeg’s libplacebo filter consume per-frame metadata through the same target-aware renderer. [Packages, commands and qualification](docs/SYSTEM_DOLBY_VISION.md) |
| GStreamer per-picture RPU transport | **Installed baseline; security rebase staged** | Core/mapper `+rogdv10`, bad plugins `+rogdv9`, sink `+rogdv5.7` and Showtime `+rogdv5.13` are installed. Current-source base/good security rebuilds passed focused native checks. The matching sink and Showtime packages built; fresh browser acceptance awaits WebKit restoration. Historical FEL controls, full-film and every-frame limits remain distinct ([recovery](docs/UBUNTU_UPDATE_RECOVERY.md), [native source and controls](docs/GSTREAMER_DOLBY_RECONSTRUCTION.md#profile-7-native-source-and-digital-qualification)). |
| GtkVideo per-view Dolby Vision | **Normal +4 packages digitally qualified** | Profile 5 retained its paused source across target changes, independent views and source replacement on default Vulkan. Optional SDK absence preserves SDR startup. [View binding and evidence](docs/GDK_DISPLAY_TARGET.md#gtkvideo-owns-the-view-target) |
| Dolby Vision playback | **Installed; bounded playback checks** | The earlier uninstalled 1× whole-feature run reached regular EOS in the retained virtual-HDR fixture. Plurx Player 0.5.1 has bounded P7/seek/text-subtitle checks and one November 17 agent-issued normal live OSC replacement with direct control receipts and resumed mapping. Full-film, every-frame RPU/drop and optical acceptance remain open ([current scope](docs/STATUS.md)). |
| Panel calibration | **Not started** | Needs a colourimeter; the [procedure](docs/PANEL_MEASUREMENT.md) is defined |
| Tiling animation accounting | **Installed November 2; bounded visible pass** | `51.26.10.6ubuntu+nativehdr2` installed and dpkg-verified November 2 after PR14 merged at `663a0a2`; package and kernel `7.3.0-nativehdr3` reconfirmed November 7. Normal logout/login, system extension ACTIVE, and owner-observed tile/restore/drag/maximize/rapid left-right passed; no animation errors in that interval. Stock rollback retained, not executed; November 7 visible stages passed with two centering JS TypeErrors; nativehdr3 correction built, not activated; fullscreen/cross-mode unverified; historical warning attribution remains open ([handoff](docs/TILING_ANIMATION_OWNERSHIP.md)) |

[Local video Open With](docs/LOCAL_VIDEO.md) supplies an explicit local-file route
through the existing packaged mapper. The corrected entry passed a bounded November 7 local-file launch/playback trial
while preserving all eight implicit mpv defaults; no other-application or optical
acceptance is inferred.

The [GTK/WebKit image-colour diagnosis](docs/GTK_WEBKIT_IMAGE_COLOUR.md)
records the later installed comparison: Image Viewer retained the float
reference within 0.5 median PQ10 code, while Web differed by up to 140 on
saturated patches. The shared correction is installed; the November 15 real-screen comparison
now agrees within one PQ10 code. Appearance alone is not optical acceptance.

[Status](docs/STATUS.md) is the authoritative, dated version of this table.
The [i915 VRR diagnosis](docs/I915_VRR_FASTSET.md) explains the retained
page-flip fix and the outstanding hardware checks.
[Frame-rate matching](docs/FRAME_RATE_MATCHING.md) is the design of record for even
video cadence, with the measurement tooling, model and dated results.

The system mpv source candidate falls back to PCM when PipeWire cannot
link encoded startup or loses the active encoded link during playback.
It also retains the PCM decoder after a native fallback while the selected
route cannot carry the playing track’s encoded format.
[Private bench results and package status](docs/SYSTEM_DOLBY_VISION.md#pipewire-passthrough-and-pcm-fallback).

The [Dolby seek candidate](docs/SYSTEM_DOLBY_VISION.md#dolby-carrier-boundaries-on-seek) finishes a partial DD+ or TrueHD burst before playing the new position. Its real-time callback now reserves whole periods to cover brief queue contention. The package is unchanged. A [digital receiver check](docs/SYSTEM_DOLBY_VISION.md#verify-dolby-seeks-offline) detects silent periods and decoded tone loss without laptop access.

The paired FFmpeg and mpv TrueHD EOF source changes restored the final MAT
burst in private Cinema playback. [Source replay and qualification](docs/SYSTEM_DOLBY_VISION.md#truehd-mat-at-end-of-stream).

## How the pieces fit

```text
 Video file / app
   │  decoded pixels + per-frame metadata (Dolby Vision RPU: L1/L2/L8 trims)
   ▼
 Player: FFmpeg decode ─▶ libplacebo reshaping ─▶ open display mapping
   │                                              (Dolby Vision's per-shot
   │                                               tone and colour mapping)
   ▼
 Wayland colour description (what the pixels mean)
   ▼
 Mutter compositor ── HLG, highlight mapping, gamut compression,
   │                  Night Light, per-monitor targets
   ▼
 DRM/KMS output ── kernel: native DisplayID HDR, AUX brightness
   ▼
 Samsung OLED panel (240 Hz, ~616 cd/m² declared peak)
```

The player is plurx Player: plurx's closed-form display mapping, with the
per-shot trims, runs inside its libplacebo at the panel's peak, and it
describes the result to Mutter so the compositor does not map it a second
time. [Architecture](docs/ARCHITECTURE.md) assigns each responsibility to a
component and explains why.

## Dolby Vision — the equations and where they run

Open-source decoding and reshaping of Dolby Vision exist (FFmpeg and
libplacebo). **Display mapping** did not: the step that fits a film mastered
on a 1,000–4,000-nit reference display into what this panel can show,
following the colourist's per-shot trims. Dolby supplies that code only to
licensees, and open players substitute a generic tone mapper.

This work derived it in closed form, for both of Dolby's content-mapping
versions, by measuring Dolby's reference renderer as a black box (synthetic
colour grids, then real frames) and scoring every change with the BT.2124
ΔE_ITP colour difference ([measurement-driven
development](docs/MEASUREMENT_DRIVEN_DEVELOPMENT.md)):

- **Result (2026-10-26):** mean ΔE_ITP 0.0036–0.0055 from the reference on
  selected frames of four titles at a 600-nit target, against 0.11–0.31
  before the last CM v2.9 correction. A ΔE_ITP of 1 is about the smallest
  difference a viewer can see. These are differences from the reference
  renderer's output, not measurements of what the panel displays.
- **Where they run:** in plurx, the owner's media server — its processing
  helper and **plurx Player**, an mpv build launched from the plurx web app
  that maps each frame on the laptop's GPU at the panel's own peak, and
  combines Profile 7's full enhancement layer itself. The separate system
  packages bring the mapper to ordinary mpv and FFmpeg. The pre-install mpv 0.42 candidate
  build supports the matched enhancement layer. [System playback](docs/SYSTEM_DOLBY_VISION.md).
- **What stays private:** the derivations and Dolby's measured outputs live on
  a private branch, never on `main` or its mirror.

The alternative route, running the laptop's own Windows Dolby Vision
processor under Wine, activates but has not processed a frame
([activation probe](docs/DOLBY_ACTIVATION_PROBE.md)); the closed form made it
unnecessary for playback.

## Working with the repository

The repository holds patch series, source pins and tooling, not full
vendored source trees. It needs Git and Python 3 for its checks; rebuilding a
component needs that component's pinned Linux build environment.

```bash
python3 scripts/check_repository.py                      # patch integrity, series order, doc links
PYTHONPATH=tests python3 -m unittest discover -s tests -v   # Python tooling tests
git status --short                                        # see local work before changing it
```

No check installs packages, changes the display or contacts the laptop.
Some tests need the private reference corpus or the native build
environment and fail without them; that is expected outside those hosts.

**To apply a series**, follow [development](docs/DEVELOPMENT.md) in a
disposable source checkout. **Before any live compositor or kernel change**,
follow [operations](docs/OPERATIONS.md): it covers rollback packages,
Secure Boot signing and recovery access.

**Issues and pull requests on GitHub are welcome.** This GitHub repository
is a push mirror of the maintainer's private forge (`main`, `codex/*`,
`claude/*` and `hermes/*`), so accepted changes are carried through the forge
rather than merged here. Maintainers and agents follow [AGENTS.md](AGENTS.md):
work on a branch, get an adversarial review when ready to merge, then run the
fast lane (the two checks above, also available as a manual GitHub workflow)
once before merging. [Development](docs/DEVELOPMENT.md#remotes-branches-and-the-public-mirror)
has the remote and branch rules.

## Documentation

### Start here

| Document | Answers |
|---|---|
| [GNOME image colour](docs/GNOME_IMAGE_COLOUR.md) | Ordinary Image Viewer ICC gamut, precision, sandboxed TIFF metadata, package source and recovery |
| [GTK colour-owner fixture](docs/GTK_COLOUR_OWNER_FIXTURE.md) | Testing default Vulkan rejection and renderer fallback without invented capabilities |
| [GStreamer per-picture RPU transport](docs/GSTREAMER_DOLBY_TRANSPORT.md) | Picture-owned RPU contract, Software/VA/NVIDIA transport and phase boundaries |
| [Authored FLAC speaker layouts](docs/STATUS.md) | Decoder channel-mask validation and package status |
| [GStreamer resolved Dolby pictures](docs/GSTREAMER_DOLBY_RECONSTRUCTION.md) | Decoder-owned frame state, native software and Intel controls, and the ABI for renderers |
| [Status](docs/STATUS.md) · [status page](docs/STATUS.html) | What is proven, what is installed, what remains |
| [Hardware](docs/HARDWARE.md) | Exactly which panel this is and what its firmware declares |
| [ThinkPad X1 Carbon Gen 6](docs/THINKPAD_X1_CARBON_GEN6.md) | Closed read-only inspection and the pending native-gamma HDR qualification plan |
| [Native-gamma HDR](docs/NATIVE_GAMMA_HDR.md) | HDR on a gamma 2.2 panel: declared physical range, reference white and backlight contract |
| [Architecture](docs/ARCHITECTURE.md) | Which component owns which part of the colour path |
| [Dolby Vision and display quality](docs/DOLBY_VISION_AND_QUALITY.md) | The overall plan and its staged acceptance criteria |
| [Full HDR programme ledger](docs/FULL_HDR_HANDOFF.md) · [continuation](docs/HANDOFF.md) | Done, current and remaining work across the programme |

### HDR in the compositor and kernel

| Document | Answers |
|---|---|
| [HLG and tone mapping](docs/HDR_MAPPING.md) | How HLG, highlights and out-of-gamut colour are mapped to the panel |
| [Display target sources](docs/DISPLAY_TARGET_SOURCES.md) | Where the target luminance and gamut come from on any HDR output |
| [Night Light and overrides](docs/NIGHT_LIGHT_AND_OVERRIDES.md) | Night Light in HDR and per-monitor target overrides |
| [Native luminance API](docs/NATIVE_LUMINANCE_API.md) | The libdisplay-info API for physical luminance declarations |
| [Native target gamut](docs/NATIVE_TARGET_GAMUT.md) | Keeping the panel's physical primaries intact |
| [Mutter target feedback](docs/MUTTER_TARGET_LUMINANCE.md) | How the compositor reports the physical target to clients |
| [Colour pipeline audit](docs/COLOUR_PIPELINE_AUDIT.md) | Encoding, targets, calibration and KMS metadata, traced in source |
| [Asynchronous lifetime](docs/COLOUR_ASYNC_LIFETIME.md) · [offscreen reuse](docs/OFFSCREEN_REUSE.md) | Two reviewed compositor follow-up fixes |

### Dolby Vision

| Document | Answers |
|---|---|
| [Dolby Vision over HDMI](docs/DV_HDMI.md) | Television output, player-led and TV-led: sink model, staged route and limits |
| [TV-led Dolby Vision tunnel](docs/DV_HDMI_TUNNEL.md) | What public sources specify, what is missing, and how to read a capture |
| [Open display management](docs/OPEN_DV_DISPLAY_MANAGEMENT.md) | The full-fidelity open Dolby Vision target and what it requires |
| [Measurement-driven development](docs/MEASUREMENT_DRIVEN_DEVELOPMENT.md) | How the mapping is derived from reference measurements, and the rules |
| [Historical mapping](docs/SQRTSUM_PQ_Y_POST.md) · [ABI368 delivery](docs/MAPPING_ABI368_DELIVERY.md) | Earlier frozen candidate and its source-bound evidence; not the current plurx Player product |
| [Headless harness](docs/DOLBY_HARNESS.md) | How references are rendered and scored, and the private boundary |
| [10-bit pass-through output](docs/PASS_THROUGH_10BIT.md) | Why mpv dropped frames at 4K 60 fps on lab5's television, and the libplacebo patch |
| [Stock libplacebo and jellyfin-ffmpeg baseline](docs/LIBPLACEBO_DV_BASELINE.md) | How far stock libplacebo and jellyfin-ffmpeg land from Dolby's reference grade, next to the closed form |
| [HDR reference corpus](docs/HDR_REFERENCE_CORPUS.md) | Reproducible test images, and what may leave the private area |
| [Image-quality source stimuli](docs/IMAGE_QUALITY_STIMULI.md) | Y4M chroma-siting, scaling, dither and cadence sources; not a measurement |
| [DV fallback reproduction](docs/DV_FALLBACK_REPRODUCTION.md) | Bounded playback checks separating metadata, target eligibility and successful mapping |
| [Profile 7 MEL mapping](docs/DV_FALLBACK_REPRODUCTION.md#profile-7-mel--an-identity-enhancement-layer-declined-by-the-mapper) | Why MEL titles lost the native mapping and how an identity enhancement layer is reported |
| [Authored-master transport](docs/AUTHORED_MASTER_BASELINE.md) · [frame-owned mapping](docs/OPEN_XML205_CANDIDATE.md) · [absolute-PQ](docs/OPEN_ABSOLUTE_PQ_SOP.md) · [public RGB/Y](docs/PUBLIC_RGB_MAPPING.md) | Earlier mapping candidates, kept for their evidence |
| [Historical native player](tools/native_player/README.md) · [qualification](tools/native_player/QUALIFICATION.md) | Retained experimental work, not the current install path; use external plurx Player |
| [Activation probe](docs/DOLBY_ACTIVATION_PROBE.md) · [Wine API contract](docs/WINE_API_CONTRACT.md) · [Wine file API](docs/WINE_FILE_FROMAPP.md) · [Wine monitor discovery](docs/WINE_DISPLAY_MONITOR.md) | The Windows-processor-under-Wine route and its prerequisites |

### Packaging, validation and diagnostics

| Document | Answers |
|---|---|
| [Runtime acceptance corrections](docs/RUNTIME_ACCEPTANCE_CORRECTIONS.md) | Why the November 20 caption/target attempt failed, the corrected caption mask, the first-presentation attribution diagnostic and the new seek-reference times |
| [Package delivery](docs/PACKAGE_DELIVERY.md) | The design that delivers every project package from one APT repository (aptly, snapshots, one publisher); phases and decisions; the manifest, publisher, pins and `rog-apt-config` in [`packaging/delivery/`](packaging/delivery/) |
| [APT repository](docs/UBUNTU_APT_REPOSITORY.md) | Installing the HDR desktop packages on a machine, and how they follow Ubuntu's updates |
| [Software install/rollback handoff](docs/SOFTWARE_DELIVERY.md) | Current package/source hashes, recovery boundaries and retained versus remaining acceptance |
| [Tiling animation ownership](docs/TILING_ANIMATION_OWNERSHIP.md) | Installed nativehdr2 target errors; additive nativehdr3 API correction built, target activation pending; historical offline evidence retained |
| [GNOME Shell popups and the unredirect lock](docs/GNOME_SHELL_UNREDIRECT.md) | Patched `gnome-shell` installed on lab5 so variable refresh can engage; an idle-time notification can still block it, and Cinema's dropped frames at 60 fps are covered under 10-bit pass-through output |
| [Merged Ubuntu packages](docs/MERGED_UBUNTU_PACKAGES.md) | The hand-built 2026-10-17 release and its install/rollback test |
| [Ubuntu delivery](docs/NATIVEHDR10_UBUNTU_DELIVERY.md) · [validation receipts](docs/NATIVEHDR10_VALIDATION.md) | The nativehdr10 delivery and its scoped validation |
| [GTK frames compatibility](docs/GTK_FRAMES_COMPATIBILITY.md) | A packaging compatibility correction and its source pins |
| [WebKitGTK native HDR video](docs/WEBKIT_NATIVE_HDR.md) · [Ubuntu packaging](packaging/webkitgtk-native-hdr/README.md) | Browser clear-video SDR destination, native HDR plane lease and GTK4-only Ubuntu packages |
| [Firefox Dolby Vision renderer](docs/FIREFOX_DOLBY_VISION.md) · [Ubuntu packaging](packaging/firefox-dolby-vision/README.md) | Design of record for clear Profile 5 and 8 in Firefox: mapping in the decoder process with the shared mapping core; in progress. The packaging rebuilds Debian `firefox` as `1:161.0-1+rogdv1` with bundled NSS and a read-only update monitor. Presented-playback receipts from lab5: [window 1](evidence/firefox-presentation-lab5-20261204.json), [window 2](evidence/firefox-presentation-lab5-window2-20261204.json) (drops, per-picture buffers), [window 3](evidence/firefox-presentation-lab5-window3-20261205.json) (SDR destination) |
| [GTK display target](docs/GDK_DISPLAY_TARGET.md) | Proposed native preferred-target snapshot API, source pins and remaining GTK/GStreamer checks |
| [HDR foundations](docs/QUALIFIED_HDR_FOUNDATIONS.md) | The reviewed main-targeting source batch and its provenance |
| [Display diagnostics](docs/DISPLAY_DIAGNOSTICS.md) | The read-only inspector and Wayland colour probe |
| [IEC 61937 capture scanner](tools/scan_iec61937.py) · [tests](tests/test_scan_iec61937.py) | Segments a raw E-AC-3 or TrueHD passthrough capture, reports what fills each gap and fails on burst violations; `--require-pause` fails a gap left as zeros |
| [Virtual IEC 61937 receiver](tools/pw_iec61937_receiver.c) | PipeWire sink that accepts E-AC-3 or TrueHD passthrough at 192 kHz and writes every received byte to a capture file |
| [Suspend with an NFS reader](docs/SUSPEND_NFS_READER.md) | Why an attended request produced two kernel freezer failures, integration ownership and the remaining qualification |
| [ICC characterisation](docs/ICC_CHARACTERISATION.md) | Reading factory profiles without applying them |
| [Panel measurement](docs/PANEL_MEASUREMENT.md) | The optical procedure required before any calibration claim |

### Process and provenance

| Document | Answers |
|---|---|
| [Development](docs/DEVELOPMENT.md) | Reconstructing source, proving changes, remotes and branches |
| [Upstream submissions](docs/UPSTREAM_SUBMISSIONS.md) · [November review](upstream/november-2026/README.md) · [submission kits](upstream/README.md) | 182 tracked entries across 34 upstream destinations, source/evidence boundaries and remaining preparation |
| [Operations](docs/OPERATIONS.md) | Inspecting the laptop safely and keeping recovery possible |
| [Review](docs/REVIEW.md) | Adversarial review findings and their dispositions |
| [Provenance](docs/PROVENANCE.md) | Where imported work came from and how to read its evidence |
| [Licensing and attribution](LICENSES.md) | Retained upstream terms and the owner's MIT grant |

## Repository layout

- `patches/libdisplay-info/` · `patches/mutter/` — upstream-facing series on
  upstream main, with exact bases in `sources.json`; not yet submitted.
- `patches/ubuntu-libdisplay-info/` · `patches/ubuntu-mutter/` — the Ubuntu
  packaging path: delivered prefixes (now the rollback) plus the candidate.
- `patches/linux/` — native luminance, AUX backlight, VRR and panel
  self-refresh patches, with parser tests.
- `patches/wine/` — Windows API compatibility for the processor route.
- `sources.json` · `SHA256SUMS` — source identities and patch integrity.
- `packaging/ubuntu/` — build, publish and nightly rebuild of the Ubuntu
  packages, and `setup-apt.sh`, the one installer.
- `tools/` · `scripts/` — the native player, harness and validation tools; no
  installation side effects.
- `evidence/` — small validation receipts. Large or private captures, OEM
  binaries, vendor outputs and signing keys never go in Git.
- `upstream/` — reviewed submission material, descriptions and per-project
  preparation commands; actual submissions and sign-offs belong to the owner.
- `docs/` — the documentation indexed above.

Audio (speakers, latency, Dolby Atmos) lives in
[rog_audio](https://github.com/pjunod/rog_audio).

## Progress

- [x] Native HDR detection on the internal panel (HDR10 working 2026-10-08)
- [x] Compositor colour pipeline: physical targets, HLG, highlight mapping,
  gamut compression
- [x] Night Light warm HDR/SDR observations and override persistence on the
  October 15 stack; retained acceptance, not a pass on later APT/kernel updates
- [x] Ubuntu packages in an APT repository, rebuilt when Ubuntu updates
- [x] Open Dolby Vision display mapping — closed-form CM v4.0 and CM v2.9
- [x] Dolby Vision playback — plurx Player, Profile 5, 8.1 and 7 FEL
- [x] Bounded post-APT/nativehdr3 fullscreen/VRR engagement and visible stability
  on this panel (owner-attended silent HDR 24 fps stock-mpv fixture, November 2)
- [ ] Broader post-APT/nativehdr3 HDR/SDR, Night Light/override visual checks,
  brightness, DPMS, suspend/resume and long-duration cadence qualification
- [~] Tiling-animation nativehdr3 API correction built; target activation and live acceptance remain
- [ ] Panel measurement and calibration (needs an instrument)
- [~] Qualification across apps — plurx Player's acceptance on the laptop is
  next
- [ ] Upstream submission (the owner's decision)
