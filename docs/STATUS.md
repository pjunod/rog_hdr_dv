# Status — what is working and what remains

**January 2, 2027 — why Showtime shows film unevenly: a likely cause and two source fixes.**
Showtime held 23.976, 24 and 25 fps pictures for 33 and 50 ms in turn in every recording.
GTK assumes 60 Hz while variable refresh is on, and Showtime's invisible loading spinner
keeps GTK's clock ticking at that rate. GTK patch 0024 (`+rogdv8`) and Showtime patch 0011
(`+rogdv5.19`) address both. Neither is installed or published, and no playback run has
confirmed them yet. GTK Video's unevenness is only partly explained, by the sound clock.
[Measurements and limits](FRAME_RATE_MATCHING.md#january-2--how-gtk-video-and-showtime-deliver-pictures).

**December 31, 2026 — WebKit's uneven pictures came from the sound clock.**
Every 1.5 s the sound position jumped, and the picture timing with it. The fix is in
PipeWire (`+rogaudio3`, pjunod/rog_audio), installed on the laptop. Off screen it removed the
jumps at 24 and 25 fps. No run on the panel has used it yet.
[Result and limits](FRAME_RATE_MATCHING.md#december-31--webkits-uneven-commits-come-from-the-sound-clock).

**December 30, 2026 — fullscreen WebKit pages can use variable refresh, but the fix is held from release.**
WebKitGTK patch 0021 (`+rogdv10`, a test build that is not installed) turned variable refresh
on in all three clips on the ROG: 23.976, 24 and 60 fps. The installed version never did. With the
installed Mutter, 24 fps frames were then spaced *less* evenly: 19% within 1 ms of the ideal, against 77–79%.
With the vrrrepeat13 Mutter that rose to 79–80%, but no rate passed every rule fixed beforehand:
the result is only about level with today's installed pair, except at 25 fps (0% to 56%).
Neither is installed, and `+rogdv10` stays unpublished until the pair passes those rules.
[Result and limits](FRAME_RATE_MATCHING.md#december-30--webkit-fullscreen-and-variable-refresh).

**December 30, 2026 — the nativehdr5 kernel is cleared for the APT repository.**
The owner cleared the signed `7.3.5-15-nativehdr5` image and its headers, which the
ROG already runs. nativehdr4 stays published as the fallback. Publishing installs
nothing. The pins for the new names are in `rog-apt-config` 1.5, published on
December 31. The ROG installs it only when `apt upgrade` is next run there. [Kernel rules](PACKAGE_DELIVERY.md#kernels).

**December 30, 2026 — 22 sources stay hand-built.**
The owner accepted them as known exceptions to building every package in CI. The
other nine `rog_hdr_dv` sources in the delivery manifest are rebuilt in CI.
[Which, and why](PACKAGE_DELIVERY.md#packages-rebuilt-in-ci).

**December 30, 2026 — the laptop's sound packages are cleared for automatic publication.**
The owner cleared the spatial speaker service `0.1.0~rog24`, which the ROG already
runs, and the `+rogaudio2` rebuilds of PipeWire and WirePlumber, which nobody has
listened to. The repository host takes these three, and later releases of them,
once it has this manifest. Installing them stays a separate, attended step.
[Rules, limits and rollback](PACKAGE_DELIVERY.md#automatic-publication).

**December 30, 2026 — the upstream inventory now covers Cinema and rog_audio.**
Twenty-two entries join the [submission ledger](UPSTREAM_SUBMISSIONS.md), now 182 across
34 destinations: ten held, six discussion drafts, five
already fixed or replaced upstream and one exclusion. Six come from November patches that earlier passes missed.
Current upstream source was read for all but two. HQ-29, a crash in hiqlite's
database writer, is ported and tested but
[on hold](../upstream/hiqlite/README.md): the maintainer turned the same change down
in August, so a drafted issue goes first. Nothing was submitted. [Findings](../upstream/december-2026/FULL_AUDIT.md).

**December 30, 2026 — the public part of the TV-led Dolby Vision tunnel is written down.**
Two Dolby patents give the pixel layout, the position of the metadata bits, the packet size and the repetition ([specification](DV_HDMI_TUNNEL.md)). A small offline tool reads those packets from a captured frame. The scrambler, the CRC parameters and the packet header are not public, so there is no encoder. The next step needs a capture of a licensed source.

**December 28, 2026 — the kernel fix for uneven windowed film playback works on the laptop.**
Windowed 24 fps video on the 240 Hz panel alternated between 8 and 12 refreshes
instead of holding 10, because the panel entered Panel Self Refresh between two
frames. Kernel patch 0006 waits at least 60 ms instead of 25 ms. In one run per
rate, frames two or more refreshes off fell from 96.5% to 0% at 24 fps, and from
59.5% to 0% at 25 fps. The signed kernel `nativehdr5` has been the laptop's boot
default since December 30 and passed one 60-second sleep and wake. nativehdr4
stays installed as the fallback.
[Result and limits](KERNEL_REBASE.md#december-28-2026-laptop-test) ·
[sleep check](KERNEL_REBASE.md#december-30-2026-boot-default-and-sleep-check).

**December 28, 2026 — GStreamer `+rogdv14` is built and on hold at the owner's request.**
It corrects the side effect described below in both `h264parse` and `h265parse`,
and stops `h264parse` repeating the slow downstream query for some files. The
parser tests pass on Linux. The owner chose on December 28 not to test, publish or
install it for now. If that changes, playback in WebKitGTK and GstPlay on the ROG
must first show no repeated queries.
[Receipt](../evidence/gstreamer-rogdv14-candidate-20261228.json).

**December 28, 2026 — the GStreamer `h265parse` fix is revised after a second review.**
The cause was confirmed. The first version had a side effect: the parser stopped
noticing when downstream changed which profiles it accepts. The
[upstream kit](../upstream/gstreamer/README.md) now handles that and is again
ready for the owner's review. The package installed on the ROG since December 24
still has the side effect; no player has shown it. Nothing was submitted.
[Receipt](../evidence/gstreamer-h265parse-review-20261228.json).

**December 26, 2026 — three small fixes are ported to current upstream code.**
On macOS the mpv and libplacebo suites pass, and so do GStreamer's parser tests.
Twelve other GStreamer tests fail with and without the change in the reduced
build used. The GStreamer `h265parse` fix is
[ready for the owner's review](../upstream/gstreamer/README.md). The mpv TrueHD
fix is held because another open pull request already has it. The libplacebo
10-bit fix needs a design answer first: alone, it would give mpv too few bits
for linear and scRGB output on Wayland. Nothing was submitted.

**December 26, 2026 — the upstream inventory covers the December patches.**
Ten entries join the [submission ledger](UPSTREAM_SUBMISSIONS.md), now 160 across
30 destinations: five held, three discussion drafts, one third-party and one
excluded. None was ready for review at that point, and nothing was submitted. rog_audio and
Cinema were not re-audited. [What each needs](../upstream/december-2026/LATE_DECEMBER.md).

**December 26, 2026 — Dolby Vision over HDMI gets YCbCr 4:2:2.**
The owner's Hisense television advertises low-latency Dolby Vision only over YCbCr 4:2:2, by its saved EDID. A new tool, `dv-hdmi-output`, selects that format on the leased connector before the player starts, `dv-hdmi-reset` puts it back, and `dv-hdmi-lease` now keeps a reset it could not run, such as after a pulled cable ([details](DV_HDMI.md#signalling-s1)). It needs a driver with NVIDIA's output-format properties, which 620.73.04 has. Offline tests only: nothing has run on the ROG or the television.

**December 24, 2026 — two playback faults found by the first player matrix attempt are fixed and released.**
Both are in the signed APT repository and installed on the ROG since December 24. `gst-gtk-dovi-map +rogdv12` stops the GTK
Dolby mapper from keeping every picture it does not map, about 7 MB per 1080p
frame in GTK video, Showtime and software-decoded WebKit. Patch 0024 for
`gst-plugins-bad1.0` stops `h265parse` from repeating a slow downstream query at
every repeated header, which froze default WebKit on all-keyframe clips and
stalled it at keyframes in ordinary ones. The December 23 matrix attempt itself
stopped during the stock pass: no verdict, and vrrrepeat13 stays uninstalled.
Showtime's frames can now be measured, checked so far only on a private headless
compositor. The matrix can now be repeated; it waits for a four-hour slot.
[Findings](FRAME_RATE_MATCHING.md#december-23--first-matrix-attempt-stopped-during-the-stock-pass).

**December 23, 2026 — Mutter and libdisplay-info rebuilds use the signed APT repository.**
The rebuild workflow now attaches finished packages to private Forgejo releases
instead of the retired registry, and the automatic publisher accepts both
sources. The monitor is a separate daily job. No rebuild has gone through this
path yet: the reviewed versions, `+nativehdr17`, are already served.
[How it runs](UBUNTU_APT_REPOSITORY.md#keeping-it-current--githubworkflowsubuntu-packagesyml).

**December 23, 2026 — the package monitor reads the signed APT repository.**
It had failed on every run since November 28: first its container could not reach
the forge, then it found GStreamer and Showtime releases missing from the retired
Forgejo registry, where they were never published. It now checks the signed
repository machines use. That exposed two releases this repository had
not recorded: the December 13 `+ccm001` builds of the GTK sink and the GTK Dolby mapper.
Their files are identical to the versions recorded before; only versions and
dependencies changed ([receipt](../evidence/ccm001-metadata-releases-20261213.json)).
[The monitor](UBUNTU_APT_REPOSITORY.md#original-automatic-builder).

**December 23, 2026 — automatic publication enabled for two packages.**
New Plurx Player and EasyEffects releases are now added to the private APT
repository automatically once they are merged and built. The first runs
accepted the current releases, player `0.5.17-1` and EasyEffects `+rog7`. Both
were already served, so the live snapshot did not change. No new release has
gone through it yet. Everything else stays manual, and nothing is installed on
the ROG automatically.
[Rules, limits and rollback](PACKAGE_DELIVERY.md#automatic-publication).

**December 23, 2026 — approved Aptly intake and package monitor.**
The publisher can fetch, verify and publish one Forgejo release bound to an
approved commit and checksum list. It published the EasyEffects `+rog6`
release on December 4. The Ubuntu package monitor could then reach a Forgejo
listener on the runner's loopback address (replaced by the change above). Signing needed an
operator until the change above.
[Package delivery](PACKAGE_DELIVERY.md#publishing).

**December 23, 2026 — 10-bit output for pass-through surfaces installed on lab5.**
mpv, started with Cinema's libraries, dropped 8 to 15 frames in 7.5 s when it
scaled 1080p60 video to the 4K television. The GPU was at 100% with RGBA16F
frames. libplacebo patch 0006 makes 10-bit the choice. It is published and
installed as `libplacebo-rog387 -4+ccm001+10bit1`. Through Cinema on the television,
four 60 fps HDR10 runs, three of them 4K, dropped none on a quiet laptop. While a server image was
being built there, three 4K runs dropped 0, 6 and 9 frames in 14 s and a fourth could
not be measured; the cause of those drops is not proven.
[Cause, checks and limits](PASS_THROUGH_10BIT.md).

**December 25, 2026 — CI can rebuild seven more patched Ubuntu sources.**
The GStreamer base and good plugins, GNOME Shell and its extensions,
Loupe, Glycin and libdovi no longer need a hand-made build for a new release.
Trial rebuilds of the served versions had the same dependencies and the same
paths, except that some GStreamer changelogs are now links. Publishing one still
needs an approval. About 20 sources are still built by
hand. [Which, and why](PACKAGE_DELIVERY.md#packages-rebuilt-in-ci).

**December 25, 2026 — No project package is installed from a local file any more.**
The signed feed now also serves GNOME Shell `+nativehdr1`, the signed
`7.3.5-15-nativehdr4` kernel, `rog_audio`'s spatial speaker service, PipeWire
and WirePlumber, and `rog-apt-config` 1.4 with their pins. They are the installed
builds, so nothing on the ROG changes: a simulated `apt upgrade` there offers
only the new config package from this feed ([receipt](../evidence/apt-side-loaded-publish-20261225.json)).
The daily Ubuntu check covers PipeWire and WirePlumber too: their pins
outrank Ubuntu's, so an Ubuntu update no longer replaces them and must be
rebuilt with the patches. Each source can now name its own release workflow,
which `rog_audio` needs before these three can be published automatically.
[Package delivery](PACKAGE_DELIVERY.md).

**December 22, 2026 — APT pins reconciled with the published config.**
The signed feed serves `rog-apt-config` 1.3, which pins Firefox and the Dolby
Vision mapper. Its manifest entries were never committed, so a config package
built from `main` would have stopped APT offering them. The manifest now lists
both, and the 1.4 source adds the `dv-hdmi-tools` and GNOME Shell pins. 1.4,
GNOME Shell and the current kernel followed on December 25 (entry above).
[Package delivery](PACKAGE_DELIVERY.md).

**December 22, 2026 — GNOME Shell unredirect lock fix installed on lab5.**
Ubuntu's `gnome-shell` could leave the compositor's "unredirect inhibited"
lock held, so variable refresh never engaged on any output. `51.0-2ubuntu3+nativehdr1`
adds upstream commits `e2f53842` and `cf96728a`. Shortly after a new login
the test window's TV frames were accepted for variable refresh, but the lock was
held again later in that login; a notification pop-up shown while the user is
idle can still hold it. Cinema's dropped frames at 60 fps are covered in the 10-bit entry above.
An Ubuntu update can replace the package without the fix. [Fault, build, results and limits](GNOME_SHELL_UNREDIRECT.md).

**December 22, 2026 — mpv `+rogdv5.13` installed on the ROG.**
The owner installed it with `apt upgrade`. The installed player is identical to the published one. In a silent run on the laptop panel with NVDEC and 12 skips, it showed every picture with its enhancement layer and dropped no frame. 5.11 did the same with the same steps. One clip and one run per version do not rule out the missing-layer fault, seen with software decoding, for 5.11 on the ROG ([receipt](../evidence/mpv-rogdv513-install-20261222.json)). Nobody has judged picture or lip sync by eye and ear. The television and a receiver are untested with this package.

**December 22, 2026 — mpv `+rogdv5.13` published.**
The ROG's APT repository now serves mpv `+rogdv5.13`: patches 0001–0028, so everything in 5.12 plus both FEL pairing fixes. `apt upgrade` offers it; the ROG got it the same day (entry above). In a container with the published packages the upgrade changed mpv only, going back to 5.11 worked, and four library titles kept every enhancement picture ([receipt](../evidence/mpv-rogdv513-publish-20261222.json)). The owner chose to publish before the television and lip-sync checks, which are still open. The composition-reporting revision below is not in it.

**December 21, 2026 — Dolby Vision enhancement-layer reporting candidate.**
The private ABI 387 renderer reports composition independently of display
mapping. The paired mpv patch also reports VA-API DRM modifiers, CCM 001
dispatch counts and completed GPU timing samples. The provider's deliberate
fallback for frames without Level 1 stays in place. Both components compiled
on native x86-64 with warnings treated as errors. With software Vulkan, the
synthetic no-Level-1 control reported two fresh compositions and four
dispatches with completed timing samples while the physical target was
inactive. The renderer also passed failed-acquire and attached-but-unused
controls. On an Intel Iris Xe with VA-API, every render of three 1080p clips was attested, including the one without Level 1, and both decoded layers reported the Y-tiled modifier ([receipt](../evidence/mpv-composition-report-vaapi-20261221.json)). On the RTX 4080 with NVDEC, every render of the same clips was attested too, using the same source built with CUDA support ([receipt](../evidence/mpv-composition-report-nvdec-20261222.json)). The review before merging found three reporting defects, now corrected: an interpolated picture could go unreported, screenshots skewed the GPU counters, and a minimal layer did not read as reconstructed. Both runs were repeated with the corrected patches 0001–0027 and passed, including a synthetic minimal-layer clip. The Intel run passed again with patch 0028 added; the NVIDIA run has not been repeated with it. Interpolated renders without an attested composition fell from 337 of 2,407 to none on Intel, and there were none on NVIDIA. No run covers active display mapping or the older-renderer fallback. On the ROG's Arc graphics one clip passed before the headless compositor crashed. The other Arc clips, 2160p, HDR output and the physical display remain open.
No package contains this revision yet: 5.11, the unpublished 5.12 and the installed 5.13 carry the earlier patch 0021. [Renderer contract and diagnostics](SYSTEM_DOLBY_VISION.md#enhancement-layer-composition-reporting).

**December 22, 2026 — FEL layers paired by picture.**
mpv [patch 0028](FEL_LAYER_PAIRING.md#pairing-by-picture) joins the two layers by an identity of the coded picture instead of by timestamp. The regression test has no wrong pair in 30 sequences. On 16 library titles a local build paired every picture. A picture that cannot be identified is shown without its enhancement layer and reported; that includes every picture from the `hevc_cuvid` decoder. On the ROG, hardware decoding on both GPUs passed on four titles, and one minute of playback on the laptop panel lost no picture. An operator's verdict on picture and lip sync is still open. The fix is installed in `+rogdv5.13`.

**December 21, 2026 — FEL pictures shown without their enhancement layer.**
mpv 5.11 can show a picture without its enhancement layer when that layer is decoded late, mostly just after a seek. It did so in 8 of 16 library titles, in runs of 8 seeks each. [Patch 0027](FEL_LAYER_PAIRING.md#on-real-titles) gives the seek target to both layers' decoders, waits for a late enhancement picture, and reports any picture shown without one. A local build with it lost none on the same titles and seeks. This was untimed software decoding without audio on a shared host. The later check on the ROG is in the December 22 entry.

**December 21, 2026 — TrueHD start timing checked in the built package.**
In a container with null outputs and the ROG's FFmpeg, the unpublished mpv `+rogdv5.12` starts TrueHD passthrough together with decoded audio. From the beginning of a file, `+rogdv5.11` starts it 20 ms late, or 38 ms at 44.1 kHz ([receipt](../evidence/mpv-rogdv512-truehd-timing-20261221.json)). Timing at a receiver is still unmeasured.

**December 21, 2026 — Pause bursts checked on a television.**
Audio-only test builds with and without [patch 0024](SYSTEM_DOLBY_VISION.md#pause-bursts-in-dolby-carrier-gaps) played E-AC-3 and TrueHD to a Hisense television. The laptop microphone found no tone dropout of 100 ms or more with either build. After a stall the tone returned within 0.06 s of the build without the patch, and no click or loud steady noise was detected. The microphone was overdriven, so clicks during a stall are not ruled out, and each combination was played once ([evidence](../evidence/mpv-pause-burst-hisense-20261221.json)).

**December 21, 2026 — Dolby Vision over HDMI packages built, unpublished.**
mpv `+rogdv5.12` carries the whole series 0001–0026 and builds warning-free with the 5.11 inputs ([receipt](../evidence/mpv-rogdv512-build-20261221.json)). The display route tools are now a package, [`dv-hdmi-tools`](DV_HDMI.md#packages), whose build runs their 51 offline tests. The tools package still waits for the attended television check before publication. mpv `+rogdv5.13` superseded 5.12 on December 22 and was published without that check; the ROG runs it since the same day.

**December 20, 2026 — Dolby Vision over HDMI started.**
The owner decided to pursue Dolby Vision from the ROG to a television, directly and through an AVR. The [staged plan](DV_HDMI.md) starts with player-led low latency. Its first stage, a sink model, reads a television's Dolby block through libdisplay-info and reports the routes it accepts and the target a player-led mapping aims for. It passes nine offline checks on synthetic EDIDs. The second stage is the display route. It lends the television output from GNOME to mpv through a DRM lease ([mpv patch 0025](../patches/mpv-fel-system-dv/0025-accept-an-inherited-DRM-lease.patch), `--drm-lease-fd`) and puts the desktop back on every exit path (`dv-hdmi-lease`). It passes 26 offline checks against a fake compositor. That includes HDR colour modes and other monitor settings across the lease, which an adversarial review found reset. [Patch 0026](../patches/mpv-fel-system-dv/0026-send-a-vendor-InfoFrame-and-optionally-no-HDR-metadata.patch) sends a vendor InfoFrame through NVIDIA's connector property and can leave out the HDR10 metadata. `dv-vsif` writes the bytes of Dolby's InfoFrame that public sources show. The changed mpv files compile warning-free. Nothing has signalled Dolby Vision to a television yet. Nothing has run on the ROG, and no television has been read.

**December 19, 2026 — Pause bursts in Dolby carrier gaps.**
During a seek or an underrun, the Dolby passthrough carrier now sends IEC 61937 pause bursts instead of zeros or nothing ([patch 0024](SYSTEM_DOLBY_VISION.md#pause-bursts-in-dolby-carrier-gaps)). A new [capture scanner](../tools/scan_iec61937.py) checks the result byte by byte. On a Linux virtual receiver, a 2.75-second stall arrived as pause bursts in every patched run; without the patch nothing was sent ([runs](../evidence/mpv-pause-burst-linux-20261219.json)). A check on an AV receiver is pending; a television was checked on December 21.

**December 19, 2026 — TrueHD passthrough timestamps.**
mpv labelled every TrueHD MAT burst with the time of the packet that returned it, the first unit of the next burst, so each label was about one frame (20 ms) late. With passthrough, mpv started audio a frame after its start for decoded audio. The steady-state offset this implies is inferred, not measured. [Patches 0022 and 0023](SYSTEM_DOLBY_VISION.md#truehd-mat-timestamps) label each burst with its own first unit on the TrueHD sample clock, and carry 44.1 kHz-family TrueHD at 176.4 kHz. Offline, the passthrough start now equals decoding in every comparable case, including multi-unit Matroska blocks and a 60 ms timestamp step, and a timestamp jump still resets playback. The package check is dated December 21; there is no install or receiver measurement.

**December 18, 2026 — FEL layer pairing test.**
A new [regression test](FEL_LAYER_PAIRING.md) builds mpv's enhancement-layer pairing filter exactly as the series does. It runs the filter over thirteen dual-layer sequences with known picture identity. The filter composes wrong pairs whenever two different pictures carry equal timestamps. That gave 2 wrong pairs from recorded timestamps, and 3 more when missing EL timestamps were guessed at mpv's 25 fps fallback with one picture lost; at 23.976 fps those guesses give base-only pictures instead. Real-media reproduction on the ROG comes before any fix. No package or pin changed.

**December 18, 2026 — Dolby seek alignment.**
The [offline receiver](SYSTEM_DOLBY_VISION.md#verify-dolby-seeks-offline)
found no silent periods or decoded tone drops during the updated normal
and stressed TrueHD runs or the stressed DD+ run. A 4096-frame pull
immediately after reset previously inserted 40 ms of silence in the
controlled TrueHD test. The source fix allows up to one pull interval
before flushing. Production packages and speaker acceptance are unchanged.

**December 18, 2026 — Real-time Dolby delivery.**
The [follow-up](SYSTEM_DOLBY_VISION.md#dolby-carrier-boundaries-on-seek)
kept callback intervals under 22 ms during a controlled 85 ms event-loop
stall. A stressed TrueHD seek still needed 40 ms of padding. Both versions
delivered full callbacks across the physical HDMI seeks. The acoustic
control did not distinguish playback from the planned pause, so audible
recovery remains open. No installation or package pin change.

**December 18, 2026 — Dolby seek source candidate.**
The [PipeWire seek change](SYSTEM_DOLBY_VISION.md#dolby-carrier-boundaries-on-seek)
kept the active encoded stream running and preserved period alignment across
four native Linux seek boundaries in the virtual receiver. One complete
silent period occurred in the TrueHD run. The package pins are unchanged.
Audible recovery on a physical receiver remains to be verified.

**December 17, 2026 — Ubuntu package refresh.**
The five HDR and VRR kernel patches replay cleanly on Ubuntu `7.3.0-15.15`
(Linux `7.3.5`). The ported GStreamer Base and Good source packages retain
Ubuntu's new stream-discovery and V4L2 fixes alongside the custom media
patches. The current GTK4 sink and Showtime accept newer compatible
GStreamer packages through minimum dependencies. The kernel's five display objects compile with warnings enabled and all four
DisplayID parser cases pass. Both GStreamer packages passed native builds, their focused runtime tests and
the live ROG upgrade. The Base package keeps the same generated ABI table as
its predecessor. The signed release installed exactly nine packages. A live
FLAC encode and decode pipeline ran to completion. The ROG booted the signed
`7.3.5-15-nativehdr4` kernel with Secure Boot enabled, NVIDIA `620.73.04`,
and its original internal-panel EDID. The new kernel is the GRUB default.
The previous custom and stock kernels remain available for recovery.
[Kernel rebase](KERNEL_REBASE.md) · [GStreamer port](UBUNTU_UPDATE_RECOVERY.md#december-17-2026-package-refresh).

**December 17, 2026 — NetworkManager security rebase and suspend verified.**
The signed `1.58.1-1ubuntu3.1+rogsleep2` release retains Ubuntu's Whoopsie
policy removal and the existing suspend fix. The daemon, TUI and both
library architectures were installed together on the ROG. Wi-Fi and SSH
recovered, and the running daemon matched the installed package. One physical
`s2idle` cycle on `7.3.5-15-nativehdr4` passed. Wi-Fi reconnected, and the same
in-progress hard-NFS reader resumed network reads.
[Suspend test](SUSPEND_NFS_READER.md#nativehdr4-suspend-verification--december-17) ·
[Package delivery](PACKAGE_DELIVERY.md).

**December 4, 2026 — Firefox system FFmpeg packaging.**
The `+rogdv4.5` source sets an ABI-specific minimum for libavfilter's
libplacebo 360rog1 dependency. The Firefox decoder and TrueHD MAT source
remain at the reviewed `+rogdv4.4` implementation. All five native packages
were published in the signed feed and installed on the ROG the same day.
[Packaging patch](../patches/ubuntu-ffmpeg-system-dv/0020-use-an-ABI-specific-libplacebo-minimum-for-libavfilter.patch).

**December 4, 2026 — stock libplacebo and jellyfin-ffmpeg measured against Dolby's reference grade.**
On 14 retained reconstructed frames from 8 titles, unmodified libplacebo v7.387.0
lands at a mean ΔE ITP of 17.0 at 100-nit SDR with its default (spline) curve
and 10.5 with BT.2390. At 600 nits the figures are 8.8 and 6.5; at 1000 nits,
7.4 and 4.1. The in-sample closed form scores 1.6–1.9. jellyfin-ffmpeg
8.1.3-1's tonemapx, CUDA, OpenCL and VideoToolbox defaults land near 18 at
SDR, and Intel VPP near 52. Its filters reshape only Dolby Vision content
without an enhancement layer; tonemapx reshapes only profile 5-style RPUs.
This is a measurement only: virtual display, selected frames, no optical
receipt. [Method, limits and tables](LIBPLACEBO_DV_BASELINE.md).

**December 3, 2026 — ASUS utility baseline recovered.**
The original 0.2.0 release contains all three Debian packages and their
corresponding source. All three archives match the ROG's installed file
checksums and package scripts. The signed Aptly snapshot adds the same
runtime archives. The ROG selected all three at version 0.2.0 after upgrading
only `rog-apt-config` to 1.2.
[Package delivery](PACKAGE_DELIVERY.md).

**December 3, 2026 — authored FLAC channel layouts.**
The GStreamer Good candidate reads valid FLAC channel-mask metadata before
negotiating PCM. This preserves the side-surround positions declared by a
six-channel file, preserves explicitly unpositioned audio and keeps the
default for missing, partial or inconsistent assignments. Debian packaging
pins the deployed adaptive HLS libgcrypt backend. The Ubuntu source, existing
RTP security patches and installed recovery package are retained. The
corrected Debian build and package qualification are in progress.
[Decoder source and regression](../patches/ubuntu-gst-plugins-good-dovi/0010-flacdec-preserve-authored-channel-positions.patch).

**November 29, 2026 — packaged WebKitGTK DTS channel labels verified.**
GStreamer bad12 maps the DTS core three-front, two-surround layout to
side surrounds. The exact decoder passed WebKitGTK 5.1 and stereo checks.
The paired Showtime repack preserves application data and replaces exact
cross-source dependencies with compatible minimum versions. APT simulated
six upgrades with no additions or removals. The installed candidate pair
passed a private GstPlay pause, subtitle switch, and subsequent seek test.
The signed Aptly snapshot and the ROG's ordinary upgrade changed exactly
those six packages. The existing APT marks and holds were preserved.
[Candidate hashes and test results](../evidence/gstreamer-dts-showtime-candidate-20261129.json).

**November 28, 2026 — the ROG switched to the authenticated Aptly HTTPS feed.**
The signed baseline contains 78 verified archives. APT kept the existing
version for all 61 covered installed packages and proposed zero runtime
changes. Only the config package was installed. mpv remains at 0.42 `+rogdv5.8`,
and EasyEffects remains at `+rog3`. The previous source and pin are saved for recovery.
The three ASUS utilities remained outside the feed at that cutover.
[Cutover and publication details](PACKAGE_DELIVERY.md).

**November 28, 2026 — WebKit and Showtime pass the installed recovery suite.**
The final package set includes WebKit `+rogdv9`, GTK `+rogdv7` and
Showtime `+rogdv5.18+depfix1` with matching GStreamer packages. Showtime
waits for current tracks before applying the default subtitle selection.
Attribution and caption acceptance passed, with exact restoration across
all 921,600 viewport pixels. All twelve fresh browser cases and 54 phases
passed independent replay in the launch boot. Installation audit and
rollback rehearsal passed, and all owned test processes were reaped.
[Final installed runtime receipt](../evidence/ubuntu-installed-frozen-runtime-20261128-v21.json).

The managed APT registry publishes all 33 verified archives across nine
recovery families. A signed index refresh matched each hash. All 27 installed
members stayed at priority 999 and an ordinary upgrade selected zero
recovery changes, including in the isolated registry-outage simulation.
The signed source monitor flagged a separate NetworkManager rebase.
[Publication and update protection](../evidence/ubuntu-update-protection-20261128.json).

**November 28, 2026 — DTS-HD MA software fallback keeps PCM continuous.**
With the private matbench2 mpv package and the corrected Cinema launcher,
an active muxed HLS title preserved eight-channel PCM sample for sample
across a route policy update. In the monitor-driven bench run, 132,096
frames matched and the same process returned to bit-exact DTS-HD MA
passthrough. The attended HDMI check is deferred.
[Cause, patch and controls](SYSTEM_DOLBY_VISION.md#pipewire-passthrough-and-pcm-fallback).

The reviewed `matbench3` package also kept PCM when the selected sink
advertised AC-3 but could not carry DTS-HD. Both monitored runs matched
133,120 eight-channel frames across the policy update, and each restored
bit-exact DTS-HD output in the same process. The installed 5.8 package
remains available for its outstanding measurement.
[Final candidate receipt](../evidence/mpv-dts-pcm-landing-20261128.json).

**November 28, 2026 — TrueHD MAT drain passed in private Debian packages.**
The new FFmpeg and mpv source pins replay cleanly. The private prototype
recovered 128 of 128 Atmos access units and all 1,869,792 bytes of a
longer TrueHD stream through Cinema. The existing mpv 5.9 binary with
the prototype FFmpeg library recovered 120 Atmos access units. The
combined prototype passed TrueHD seek and pause/resume and the AC-3
route-switch regression. Release packaging, Plurx server selection,
and receiver testing remain open. [Source and coverage](SYSTEM_DOLBY_VISION.md#truehd-mat-at-end-of-stream).

The private amd64 mpv and standard FFmpeg packages built and installed together.
The installed pair recovered both TrueHD streams and DTS-HD MA byte for byte.
DTS-HD PCM matched all eight channels and AC-3 switched to PCM once in the
same process. [Paired package receipt](../evidence/media-cinema-truehd-debian-20261128.json).

**November 28, 2026 — mpv PipeWire PCM fallback passed at startup and during playback.**
Patch 0013 handles encoded startup and patch 0014 reopens audio when the
active encoded link is removed. Forced startup AC-3 and TrueHD produced the
expected PCM channel matrix. In a private graph, one running AC-3 title
switched to the PCM-only default and reached EOF in the same process. The
old sink received no additional bytes after PCM resumed. The 5.9 binary
packages built and installed in a private runtime container. Its mpv
preserved bit-exact AC-3 and switched to PCM in the same process. The
project package is local. Real-title Cinema and receiver checks remain open.
[Binary and transport receipt](../evidence/mpv-pipewire-debian-binary-20261128.json). [Source and coverage](SYSTEM_DOLBY_VISION.md#pipewire-passthrough-and-pcm-fallback).

**November 27, 2026 — package delivery through APT is expanding.**
Forgejo delivers Mutter, libdisplay-info, mpv `+rogdv5.8` and plurx Player
`0.5.7-1` to the ROG. The delivery manifest, publisher, pin generator and
config package landed after review and the fast lane. An isolated Aptly
1.6.2 rehearsal published the 19 interim packages as two signed snapshots
and verified the resulting index. The baseline import, project CI
publishing and ROG migration remain open.
[Design, phases and decisions](PACKAGE_DELIVERY.md).

**November 27, 2026 — the renderer tells a full enhancement layer from a minimal one; installed.**
plurx Player's EL pill could say FEL or MEL only after the server's whole-title
scan, although the renderer decides per frame. Patch 0012 of `mpv-fel-system-dv`
(`+rogdv5.8`) adds `enhancement-layer-nlq-active` to `native-dovi-target-state`:
libplacebo's own NLQ decision for the presented, composed frame (true: FEL;
false: MEL). On private Weston, Gran Turismo (MEL) reached EOF. Avatar (FEL)
and Can't Hardly Wait (MEL) reported their initial kind through the last
samples at 71% and 84%, with zero reported drops. That coverage was accepted
for release validation on November 29. The two tails remain unmeasured.
plurx Player 0.5.7's pill follows the live level and keeps the server's
whole-title scan as a cross-check. `+rogdv5.8` was built on
the ROG; its relations and files equal the installed `+rogdv5.7+depfix2`. It was
installed on the ROG through the project APT channel (forge Debian registry),
not with dpkg; audit and verify are clean, rollback is `+rogdv5.7+depfix2`.
plurx Player 0.5.7-1 followed through the same channel (rollback 0.5.6-1). The
attended visual check is the owner's.
[Design and limits](SYSTEM_DOLBY_VISION.md#one-system-mpv-for-native-launchers)
· [Receipt](../evidence/mpv-el-nlq-level-20261127.json).

**November 26, 2026 — Dolby titles with a default PGS subtitle track start in Showtime; installed on the ROG.**
Full Dolby titles whose default subtitle track is PGS never started in
Showtime, with no error. NVDEC chose CUDA memory from the GTK Dolby mapper's
answer to a Dolby-marked query. The PGS renderer (`dvdspu`) then asked
downstream without a filter, got only identity memory, refused the caps and
renegotiated forever. The earlier entry's "subtitle overlay refuses the
caps" was wrong. Plugins-bad `+rogdv11` (series patch 0021) makes `dvdspu`,
`assrender` and `dvbsuboverlay` pass their overlay caps as the query filter,
as `textoverlay` already does; the mapper is unchanged. With those plugins,
Gran Turismo and a second MEL title started and mapped (stock: never
started); a FEL title and an HDR10 title with a PGS track were unchanged. A
six-package release (five plugins-bad binaries and a Showtime pin repack)
was installed in an owner-attended window (audit and `dpkg -V` clean,
nothing restarted). On the installed packages both MEL titles mapped and the
FEL and HDR10 titles were unchanged; the owner then saw subtitles over the
second MEL title (a visual report). Not run: ASS or DVB subtitles and the
browser. Showtime first played without sound; the likely cause, outside
this release, was a saved per-application mute in WirePlumber. Once a
separate audio session cleared it, the owner reported sound in Showtime (an
audible report, November 27). The installed plugins-bad `rogdv10` holds a
paused-subtitle change this repository's series lacks; `rogdv11` was built
from that installed source.
[Change, controls and limits](DV_FALLBACK_REPRODUCTION.md#subtitles-with-nvdec-decoded-dolby-video-in-showtime)
· [Receipt](../evidence/showtime-pgs-subtitles-20261126.json).

**November 26, 2026 — GTK Dolby plugin maps Profile 7 MEL; installed on the ROG.**
The GTK Dolby mapper (Showtime, browser) declined every Profile 7 picture
without active NLQ before libplacebo saw it, so MEL titles kept losing their
grade there after the mpv fix. `0.1.0+rogdv11` uploads the enhancement layer
only for an active NLQ and lets the renderer decide whether the master is
reconstructed. Run from its build tree in Showtime, two MEL titles changed
from declined to mapped. A FEL title mapped as before, and an HDR10 title
never reached the provider. The seven-package release was installed on the
ROG in an owner-attended window (audit and `dpkg -V` clean, nothing
restarted). With the installed packages, both MEL titles mapped (652 and 654
frames), the FEL title mapped as before and HDR10 never reached the
provider. The owner then watched a
video-only copy of MEL title A in Showtime and saw no visible problems,
but could not tell by eye whether the Dolby mapping was active; the mapper
log for that play shows it applied with no decline (not a measurement). The release holds the rebuilt core and plugin plus metadata-only repacks
that carry the exact pins. The repacks also restore the `shlibs` files that
libplacebo `-3` and the provider and GTK Dolby core `+depfix1` repacks left empty. The
browser was not run. Full MEL files whose PGS subtitle track is selected
by default did not start in Showtime; see the entry above.
[Change, controls and limits](DV_FALLBACK_REPRODUCTION.md#the-gtk-dolby-plugin-showtime-browser)
· [Receipt](../evidence/gtk-dovi-mel-20261125.json).

**November 25, 2026 — Profile 7 MEL titles declined by the mapper; fixed and installed.**
A newly downloaded Profile 7 title played without its Dolby Vision grade
("display mapper unavailable", no FEL pill). It is MEL: an enhancement layer
with an identity residual. libplacebo skipped that layer and reported it not
composed, and the provider, which requires a reconstructed master whenever
the RPU does not disable the residual, declined every frame. Patch 0003 of
`libplacebo-fel-system-dv` reports the master as reconstructed when the frame's
raw RPU enables a residual that is exactly zero, decided with libdovi from the
bytes the provider reads. Two MEL titles now map with the layer composed in
mpv; FEL, base-only, HDR10 and Profile 8 controls are pixel-identical to the
stock rebuild. The GTK Dolby plugin (Showtime, browser) declined MEL until
`0.1.0+rogdv11` (above). libplacebo-rog387 `-3`, with six metadata-only repacks for exact
version pins, was installed on the ROG (audit and verify clean; its release's rollback
restores the previous seven packages). In the owner's attended check the MEL title showed
the mapper active and the FEL pill on, and the player logged a mapped frame with
the enhancement layer composed.
libplacebo `-3` and the provider `+depfix1` repack shipped empty `shlibs` files
(the other repacks ship none). Content-identical libplacebo-rog387 `-4`, provider
`-5+depfix2` and mpv `+rogdv5.7+depfix2` restore them and are now installed with
the GTK MEL release (the shared object is unchanged); that release's rollback
returns to `-3`.
[Diagnosis, controls and limits](DV_FALLBACK_REPRODUCTION.md#profile-7-mel--an-identity-enhancement-layer-declined-by-the-mapper).

**November 25, 2026 — EL composition reported as a level; installed.**
The success record that plurx Player's EL pill relied on attests a successful
map, not enhancement-layer composition, and it is edge-triggered. Patch 0011
of `mpv-fel-system-dv` (`+rogdv5.7`) adds
`enhancement-layer-composed` to `native-dovi-target-state`: true while the
frame covering the presented instant was privately mapped with its enhancement
layer composed; false for a frame mapped without it, a failed or blank render,
a frame-queue reset or a generation change; notified on every change. plurx Player's EL pill now reads it for
the native renderer. The patched tree compiles and links warning-free on native
x86_64. mpv `+rogdv5.7` with it was built from the `+rogdv5.5` source package
plus patches 0010 and 0011 and installed on the ROG on November 25 with the
release tooling; its features, relations and files match `+rogdv5.6`, and
rollback is `+rogdv5.6`. The installed binary carries the field; the attended
play and seek check of the EL pill is pending.
[Design and limits](SYSTEM_DOLBY_VISION.md#one-system-mpv-for-native-launchers) ·
[compile receipt](../evidence/mpv-el-composition-level-compile-20261125.json) ·
[install receipt](../evidence/mpv-rogdv57-install-20261125.json).

**November 25, 2026 — EL pill lost after session re-creation; source fix.**
In an owner-attended play, a seek that re-created the live plurx Player session
left RPU and DYN shown but no longer the enhancement-layer pill (the owner's
"FEL"; most likely the player's local EL pill on this route). The cause is the
VO's success record. mpv logged it once per render generation, and a
re-created session keeps generation 1, so the player never received the fresh
record its contract requires after a source change. A second owner-attended
run with the mapper probe confirmed it on the installed build: after
re-creation every frame was mapped with the enhancement layer composed, while
the overlay's renderer record stayed empty. Patch 0010
of `mpv-fel-system-dv` logs the record again on the first successful map after
each reset. mpv `+rogdv5.6` with it was built from the `+rogdv5.5` source package
and installed on the ROG on November 25 with the release tooling; its features,
relations and files match `+rogdv5.5`, and rollback is `+rogdv5.5`
([install receipt](../evidence/mpv-rogdv56-install-20261125.json)). In the owner's
attended re-check on `+rogdv5.6`, a session re-created by a seek kept the EL pill. [Observation, cause and limits](DV_FALLBACK_REPRODUCTION.md#owner-attended-session-re-creation--the-el-pill-not-the-mapping).

**November 20, 2026 — Ubuntu update recovery: colour/subtitle correction installed; runtime acceptance in progress.**
Since November 25–26 the MEL and PGS releases above installed bad `+rogdv11`,
the GTK Dolby plugin `0.1.0+rogdv11` and payload-identical repacks of the sink
(`+depfix2`) and Showtime (`+depfix3`) that carry their exact pins; WebKit,
JavaScriptCore and the base and good families are unchanged. Those repacks
are now a recorded recipe step ([consumer pin re-releases](UBUNTU_APT_REPOSITORY.md#consumer-pin-re-releases)):
both installed files verify as the qualified payload with the generated
control. The re-scoped 33-package bundle passes the publisher's family and
version validation; publication still waits for runtime acceptance.
The first combined caption/target acceptance attempt failed on two distinct
causes: a caption mask that chose its core by alpha alone, although the glyphs
use subpixel antialiasing, and a one-code first-presentation difference after
the mapper that is not yet attributed ([details](UBUNTU_UPDATE_RECOVERY.md#ordinary-video-colour-correction-after-restoration)).
On November 26 a source-derived caption mask v2, a staged attribution
diagnostic and new browser seek-reference times (start 3/2 s) were designed.
On November 27 all three were implemented, independently reviewed and frozen.
Review moved the attribution diagnostic's anomalous capture to the seek
presentation and moved the p7 still case from 0.5 s to 2 s. The 0.5 s p7
still picture is now uncovered
([corrections](RUNTIME_ACCEPTANCE_CORRECTIONS.md)).

**November 27 test window: invalid GPU environment.** The frozen runners were first
re-bound to the installed packages (bad family and GTK Dolby at rogdv11, plus
the sink and Showtime pin repacks). That re-freeze changed only paths, pins
and versions.
- **Both Showtime runs stopped on the first frame of the Profile 5 file.** The
  mapper reported its generic "mapping failed" error, so the first-picture
  test was invalid and was correctly not rerun.
- **The browser cohort exposed three harness defects, now fixed.** The
  controller left the closed GNOME session directory in place, the paired
  session holder did not match its runner, and the corrected runtime path
  exceeded WebKit's proxy socket limit.
- **The browser's first case then played no on-screen frames.** The painter's
  first mapper render never completed.

A temporary diagnostics build named the first-render failures. Showtime
reported `VK_ERROR_INITIALIZATION_FAILED` during device creation. The browser
reported `VK_ERROR_OUT_OF_DEVICE_MEMORY`. Concurrent measurements occupied
about 10.8 GiB of the 12 GiB GPU. The window supplies no runtime acceptance.
The owner chose to restore the frozen `rogdv11` package set and rerun once
the GPU is free. The rollback passed the package audit and verification.
The reviewed rerun controller used freeze r4, fresh run names and before/after
GPU observations. [Run history](RUNTIME_ACCEPTANCE_CORRECTIONS.md#november-27-runs).

**November 28 frozen rerun: runtime acceptance remains open.** The GPU was
clear at launch and all three phases ran in the same boot. The attribution
runner captured its sequence, but the evaluator rejected a 31 ns timestamp
difference between the original and fresh Showtime instances. At 616 nits
their mapper pixel hashes matched. The caption run recovered the original
mapper frame, but 8,544 of 921,600 viewport pixels changed by one RGB10 code
after caption restore. The browser stopped on the first Profile 5 case before
its explicit seek. The page's playback-quality counter stayed at zero while
its frame callback reported 49 presented frames. The remaining eleven browser
cases were unattempted. All owned supervisors reaped their children.
[Same-boot results](RUNTIME_ACCEPTANCE_CORRECTIONS.md#november-28-frozen-rerun).

The browser counter reset was reproduced with two GStreamer sinks, and the
corrected fixture passed that check on the lab. The first case then stopped
at its source-restoration proof because the decoder continued reading ahead.
The Showtime timestamp difference came from a relative MPRIS seek. The
staged `+rogdv5.16` package exposes the track identifier needed for an
absolute seek. The build and exact APT simulations passed. In a private
candidate run both seeks reached the exact timestamp, and the frozen
evaluator attributed the viewport difference to GTK client state changed
by the target round trip. A full-redraw diagnostic then eliminated the
entire delta and matched normal A2, isolating GTK's damage-dependent path.
A private GTK diagnostic then applied nearest sampling to the unit-grid
resolve and reproduced the 8,544-pixel difference. A separate private
correction changed how GTK computes rectangle coverage and eliminated
8,543 of the 8,544 one-code differences with normal damage tracking. A
same-boot readback and render trace identified the sole draw covering the
remaining pixel at `(667, 40)` as the first-pass PQ-to-linear video
conversion. The focused correction uses the physical Vulkan pixel center
for eligible draws. All six active 616-nit viewport captures then matched
byte for byte with normal damage tracking. The installed run followed.

The full installed rerun captured all seven Showtime presentations with
exact viewport restoration. It failed when Showtime selected a subtitle
before the new URI reported its tracks. All twelve fresh browser cases
and 54 phases passed independent replay in the launch boot.
[Installed run receipt](../evidence/ubuntu-installed-frozen-runtime-20261128-v20.json).

The paired browser cohort passed all twelve cases and 54 phases on
November 28. The final window captured four clip cases and independently
replayed eight retained cases in the same boot. The evaluator verified
the package and reference pins and clean teardown. The full three-phase
run at that stage still failed its Showtime caption check.
[Focused follow-up](RUNTIME_ACCEPTANCE_CORRECTIONS.md#focused-follow-up).

The earlier eight-package follow-up installed WebKit/JavaScriptCore
`2.52.6-1ubuntu1.1+rogdv9`, the five bad-family packages
`1.28.6-1ubuntu1+rogdv10`, and Showtime `50.0-2+rogdv5.15`.
Forward and inverse simulations passed with eight changes and no removals;
root sealing, package audit, owner-session preservation and unchanged APT
configuration passed. [Sanitized installation receipt](../evidence/ubuntu-colour-subtitle-install-20261120.json).

The v9 shader correction qualifies 25 focused native cases: 23 retained
passes plus corrected P010 and affected NV12 GPU passes with unchanged
assertions. Six normal WebKit packages and eleven normal GStreamer bad outputs
built. Only GstPlay changes among 178 compared runtime ELFs; its real public
API regression reproduces the old paused-subtitle failure and passes against
the correction. Showtime's exact dependency pins move coherently with bad v10;
its application/resources are byte identical. Fresh WebKit source replay
matches 34,395 paths and modes. The original twenty-eight-case v8 captures
remain intact. All ten installed-browser core cases now qualify, retaining
seven initial passes and correcting only three capture analyses without
recapture. The source/seek transition cohort has its own same-boot evaluation.
Normal Showtime
also removes and restores a paused subtitle with exact image restoration and
unchanged mapped-video samples. Detailed caption geometry/colour and HDR-target
acceptance are still in progress. [Bounded core qualification](../evidence/ubuntu-browser-core-20261120.json).
Complete runtime and optical acceptance are not inferred from these results.

The exact thirteen-package recovery transaction passed: WebKit/JavaScriptCore
`2.52.6-1ubuntu1.1+rogdv8`, eight GStreamer base packages
`1.28.7-1+rogdv4.ubuntu0.2`, good `1.28.7-1ubuntu0.1+rogdv4`, GTK sink
`0.15.2-1ubuntu2+rogdv5.8` and Showtime `50.0-2+rogdv5.14`.
The owner session and unrelated package marks were preserved. The complete
public bundle contains 33 packages across nine families; development/GIR
companions outside the installed subset remain publication-only.

Authenticated Ubuntu security changes are retained. The base derivative's
version ordering was corrected without weakening source-declared ABI minima;
all non-NOTE allocated sections of 49 base ELFs and 300 runtime files
match the tested cohort. Consumer payloads are byte identical, with
only exact dependency controls changed. The policy fast lane now qualifies
70 methods cumulatively (66 retained plus four final passes on `0a1dd85`).
The earlier 17 GStreamer cases, 24 API assertions and nineteen native WebKit
cases retain their actual tested versions and limits. Scoped priority-999
preferences protect the installed fallback; the existing Mutter 15 local
exception remains. Publication and final installed Showtime acceptance are
pending. Both installed ordinary-image controls passed once: F16 A/B import
and a single failed import retaining A before source-bound SHM recovery to B.
Their actual WebProcess engine was i915; NVIDIA-specific and optical coverage
remain unclaimed. The browser matrix has a retained P5 clipped capture; P7
acceptance is correcting the harness's raw-PTS/media-timeline conversion.
The November 15 browser results below remain historical `+rogdv7`
evidence. [Recovery and limits](UBUNTU_UPDATE_RECOVERY.md) ·
[Sanitized install receipt](../evidence/ubuntu-recovery-install-20261120.json).

**November 20, 2026 — fractional HDR source fixtures source-qualified.** The
existing [IQ stimulus pipeline](IMAGE_QUALITY_STIMULI.md) carries exact
24000/1001, 30000/1001 and 60000/1001 through Y4M headers, versioned manifests,
capture plans and source-clock barcode diagnostics. Integer defaults and
filenames remain compatible. Independent review and 54 focused checks passed
(generator 26, runner 10, analyzer 18), including mixed-rate source association.
Actual FFprobe 9.0.2 decode of authored 192×108 sources retained exact rates
and PTS/time bases, with 24, 23, 29 and 59 frames for one requested second
at 24, 24000/1001, 30000/1001 and 60000/1001 respectively. Nominal-24 substitution was refused.
Repository publication checks remain separate. This is source/software-decode
qualification, without a new player run, capture, panel-cadence or optical
measurement. Parked algorithms and observer records remain untouched.

**November 20, 2026 — source validation regression follow-up.** The existing
subtitle-carrier verifier now compares probed pixel format and chroma location
alongside color descriptions and exact rational packet identities. Authored
fractional-rate remux controls cover equivalent time bases, a 1 ms shift,
same-count loss/duplication and independent encoding-field changes. The IQ
runner refuses an explicit range declaration that conflicts with its fixed
limited-range interpretation; LIMITED and absent legacy declarations remain
admissible. [Carrier boundary](SYSTEM_DOLBY_VISION.md) · [IQ input contract](IMAGE_QUALITY_STIMULI.md).
These source-level checks do not establish decoded-sample equivalence, new
capture or optical/display acceptance. No parked algorithm or runtime install
is enabled by this validation-only follow-up. Earlier runtime evidence below
retains its original date and limits.

**November 17 historical checkpoint (UTC and Eastern).**
Latest: a normal catalog Play selected live HLS through fresh
`vod_index_pending` recovery. An actual Lua OSC timeline click replaced the
session; passive normal HTTP responses directly accepted sequence 1 on the
changed binding, then later sequences with the same client and no captured
409. All 18 captured exchanges were HTTP 200 across initial/main/cleanup
bindings. The 30.0579-second control window is separate from the later
7.594-second sampled DV progression and successful mapper callbacks. Mapping
resumed in a 26.194–27.194-second bucket interval after the click; the first
new-origin active-Dolby snapshot arrived at 27.083 seconds. This characterizes
slow recovery, without accepting low-latency UX or establishing its cause. It
qualifies one bounded runtime boundary of the already-merged Player 0.5.1
repair; spontaneous DV loss remains unreproduced and no new production fix is
claimed. The helper's cleanup criterion failed; follow-up normal UI reset
verified zero/unwatched state, preserving a new row rather than restoring the
original absence. Preferences are byte-identical and owned processes stopped.
No owner visual or optical acceptance is claimed.
[Actual live replacement and limits](DV_FALLBACK_REPRODUCTION.md#actual-live-osc-replacement--one-bounded-control-acceptance)
· [Receipt](../evidence/dv-live-session-replacement-20261117.json).

Earlier indexed-VOD check (November 16 Eastern / November 17 UTC): a fresh
agent-issued normal Resume produced a bounded 180-second P7
startup with retained DV state after startup transition. Normal quality 1080
settled as transcode/HLS/VOD; Auto restoration settled with native DV generation
3 and Dolby decoder representation. Neither route exposed live film metadata,
so no outside-range OSC seek was issued: that earlier trial left the live
replacement boundary unexercised. The obsolete SQLite helper poll is excluded;
no authoritative
control-sequence receipt follows. Preferences are byte-identical and owned
processes/measurement units are stopped. Cleanup seek acceptance does not prove
exact restored or persisted position. No owner visual acceptance or production
fix is claimed.
[Normal-route boundary and limits](DV_FALLBACK_REPRODUCTION.md#normal-quality-round-trip--live-boundary-unexercised)
· [Receipt](../evidence/dv-normal-route-boundary-20261117.json).

Historical timing recovery: read-only recovery of the original journal
establishes reset diagnostics
23.864949/6.470154 s after first mapping, then outside-range recreation logs
1.577518/0.811647 s later and 9/10 stale-fence 409 responses before session end.
This is historical software-log analysis, not fresh playback; persistent
fallback and action initiators/owner attendance remain unverified. The separate
Player `0.5.1-1` sequence repair (Plurx PR 1577, `a4c316d0baac`) retains inherited
source/test qualification; Player tests were not rerun. The later actual live
trial above supplies one bounded runtime replacement observation.
[Timeline and limits](DV_FALLBACK_REPRODUCTION.md#original-timing-recovered--persistent-fallback-remains-unproved)
· [Receipt](../evidence/dv-historical-journal-timeline-20261117.json).
Ten NFS-reader suspend cycles and item-7 digital diagnostics remain bounded;
physical cadence, optical quality and long-duration/other-topology suspend
acceptance remain open. The following November 13 observations are historical.

**November 13 installed baseline.**
Showtime `50.0-2+rogdv5.12` and Plurx Player `0.5.1-1` are installed with
clean package audits and retained rollback packages. Owner-attended display
transitions returned to baseline, but suspend failed before device PM on an
NFS media read. After one approved boot into the qualified `nativehdr3`
kernel, owner-started Profile 7 playback advanced through a seek with native
DV active. Text-subtitle handoff also passed. Runtime session replacement,
successful suspend and optical acceptance remain open.

**Cross-app image mismatch fixed on the real screen (November 15).** With
GTK `+rogdv6` and WebKit `+rogdv7` installed, the P3 chart was captured from
the ROG's compositor output (10-bit, before scanout) in a normal unlocked
session. On this chart GNOME Web matches Image Viewer within 1 median PQ10
code on all 48 channels, against up to 140 before. All three scenes are also
within 1.04 codes of an independent model (the chart's linear BT.2020 values
PQ-encoded at 203 nits). Before the fix, even Image Viewer was off from that
model by up to 125 on red; it only matched its own reference because both were
drawn by the same viewer and GTK path. The same tool fails the November 13 captures and
passes these. No optical, gradient or other-size claim.
[Receipt](../evidence/image-colour-screen-20261115.json).

**Cross-app image mismatch reproduced (November 13).** The installed P3
comparison matched Image Viewer to the retained float reference within 0.5
median PQ10 code across all 48 channels; Web differed by up to 140 on saturated
patches, with neutral patches equal. A source-derived clamp/quantization plus
untagged gamma-2.2 model predicts the Web medians exactly. The proposed GTK/
WebKit shared source correction is in progress. Four unchanged GTK compiler
objects passed with pinned dependencies authenticated; the four selected
unchanged WebKit objects also passed with Clang 22.1.8. GTK and WebKit source/regressions are prepared. The single independent
adversarial review is complete; its shipping corrections and the targeted
test-only teardown correction are integrated. GTK `+rogdv6` is now
built and its 15 protocol cases pass. The first run found and fixed a
display-teardown crash after a compositor rejection, shared with upstream.
The first full WebKit `+rogdv7` compile and test run found five
compile errors in the series (four 2.52.6 API mismatches, and the mapper
SDK root reaching the compile line as `-isystem /usr/include`), three
focused-fixture defects, and a product teardown defect: 2.52.6's defaulted
`~SkiaGLContext` released Skia's GL objects with no context current. Four
added patches fix them; the teardown fix backports WebKit `63f86c394bc8` and
`c5b6ec5b34d7`. All 19 normal cases and the actual ES 2.0 legacy case pass
once with clean process exits, under software Mesa llvmpipe (surfaceless EGL;
ES 2.0 via Mesa's version override, declared). That is API and storage
evidence, not physical-GPU or on-screen acceptance. The GTK sink and
Showtime pin `libgtk-4-1 (= …)` exactly, so they are rebuilt as
`0.15.2-1ubuntu2+rogdv5.7` and `50.0-2+rogdv5.13` against GTK `+rogdv6`.
Installing GTK alone would remove them; installs use `--no-remove`.

**Installed and runtime-checked on the ROG (November 15).** GTK `+rogdv6`,
WebKit/JavaScriptCore `+rogdv7`, the sink `+rogdv5.7` and Showtime `5.13`
are installed in one `--no-remove` transaction (10 upgraded, none removed,
clean audit), with byte-verified rollback retained. In a private headless
Mutter session on the NVIDIA laptop:
- The GTK colour-owner fixture passes both scenes. With real pass-through,
  default GSK is Vulkan and every swapchain declares pass-through. With
  pass-through removed from the real format list, GTK falls back to GL and
  attempts no swapchain. Each scene has exactly one colour-management owner
  for its surface.
- The WebKit UI import fixture passes. The positive A→B run imports F16 for
  both pages. With one injected import error on B, A stays committed without
  blanking, and B arrives through the SHM fallback. That fallback call is bound
  to the installed library's exact code bytes.

These are private-compositor results, not optical or physical-panel claims. No candidate is deployed. Target feedback
is separate from committed source metadata; no optical claim follows.
[Cause, limits and proposed contract](GTK_WEBKIT_IMAGE_COLOUR.md).

**Image-quality digital capture (November 16).** The synthetic sources now
have normal-session XR30 compositor captures and bounded diagnostics. Both
ramps retain 33 distinct, increasing source-code plateau means; identity-PQ
residuals are at most 4.00 near black and 1.20 at mid grey. Chroma tag pairs
shift the observed RGB edges by about half a source pixel. A rejected duplicate
final scaling frame was replaced by an exact one-frame extraction; its median
10–90% edge width is 1.178 output px at 2/3 scale. Explicit mapped-white
calibration decodes every captured barcode. PTS intervals follow source rate,
not 240 Hz refresh, with some index gaps/repeats in the capture stream; their
cause is not isolated to playback. These are digital diagnostics, not a quality
pass, optical calibration, dither classification or panel-cadence acceptance.
[Method and limits](IMAGE_QUALITY_STIMULI.md#november-16-digital-capture--bounded-findings)
· [Receipt](../evidence/image-quality-digital-20261116.json).

**Showtime precision-filter correction and installation (November 13).**
Review approved the overlay-feature correction; three affected packaging
regressions and 38 linked native caps checks passed. Implementation integrity
lane 43516852485 is green for source revision `8b7970f`. The normal Showtime
`50.0-2+rogdv5.12` package is now installed with a clean audit; GStreamer,
mapper core and sink versions are unchanged.

Before installation, the uninstalled candidate reached regular EOS at 1× in
the retained private virtual-HDR fixture. That software run remains separate
from the later bounded installed desktop checks. Neither grants every-frame
RPU continuity, drop counts, optical accuracy or full-film Plurx Player
acceptance. [Cause and scope](GSTREAMER_DOLBY_RECONSTRUCTION.md#showtime-precision-filter-overlays-november-13).

**Owner-attended installed desktop results (November 13).** The owner confirmed
that HDR playback, brightness, fullscreen and tiling returned to normal. DPMS
was instrumented On→Off→On; Night Light changed to 2138 K and returned off at
6500 K. The monitor configuration remained unchanged and the owned application
was closed at the end. Showtime's MPRIS fullscreen API is unimplemented, so
the owner used the normal UI. These are bounded operational observations;
startup subtitle-index-0 and JavaScript rounding warnings remain unassigned,
and no error-free, optical or per-frame fidelity claim follows.

One normal GNOME suspend request produced two kernel suspend/freezer attempts
within one sleep-service invocation and one NetworkManager sleep/wake cycle.
After transport teardown, an owned Showtime hard-NFS buffered read prevented
user-task freezing. Each attempt timed out after about 20 seconds with
`-EBUSY`, before device PM; neither entered actual sleep. Playback recovered after the failure and network
restoration. This is an unresolved suspend qualification failure, not a
proved GPU cause. The installed NVIDIA session-prefreeze drop-in is a separate
contract and was not overridden. The owner window has ended; further physical
tests need a new coordinated window. On November 16 the same freezer failure
was reproduced in an isolated VM: the reader in the same folio wait freezes in
0.039 s with the link up and refuses for the full 20 s once the transport is
removed first. NetworkManager removes it first for every managed hardware
device without wake-on-LAN/WLAN. The chosen fix, NetworkManager
`1.58.1-1ubuntu3+rogsleep1`, is meant to keep devices carrying a network
filesystem up through the freeze. It passed the VM freezer test (direct NIC and
bridge port) and, installed on the ROG, one real suspend and resume with an NFS
reader blocked mid-read: freeze in 0.025 s, Wi-Fi back in about 5 s, and the
read continued.
[NFS source diagnosis, reproducer and fix options](SUSPEND_NFS_READER.md).

**NetworkManager repeated-cycle qualification (November 16).** Ten actual
s2idle cycles with a hard-NFS reader passed: success count 1→11, all kernel
failure counters unchanged, netfs skip logged each cycle and post-connection
reader I/O advancing each time. User freezing took 0.005–5.337 s; actual sleep
24.10–29.50 s. Wi-Fi was observed connected within 4.41 s of the harness's
resume observation. Four initial plus six continuation cycles are recorded
separately: a setup-only RPC wait stopped the first invocation before any fifth
suspend, and the continuation separated reader startup from folio observation.
Exact logging/RTC state, process identities, binary and display configuration
were restored or unchanged; visual/optical, long-duration, battery and other
topology acceptance remain open.
[Per-cycle receipt](../evidence/networkmanager-suspend-rog-soak-20261116.json).

**DV observation attribution corrected (November 16).** The playback records
are machine traces only. Earlier wording attributing the launches or physical
attendance to the owner is withdrawn; neither the launch initiator nor an owner
visual observation was verified. No visual acceptance follows.

**DV-loss reproduction check (November 16).** Two normal 180-second Profile 8
and Profile 7 starts retained active target generation 1 and decoded Dolby
representation after their first mapped picture. Two separate indexed
+60-second seeks reproduced the provider's reset notice. The seek-spanning
45-second probe observed 1,075 mapped callback returns, no unsupported/error
returns and successful maps in each full post-seek second checked. A reset
notice alone therefore does not establish sustained HDR10 fallback. The
inherited persistent-fallback claim remains unconfirmed; the recovered original
6–24-second log intervals are documented above. No production fix is claimed.
[Method and limits](DV_FALLBACK_REPRODUCTION.md) ·
[Receipt](../evidence/dv-fallback-reproduction-20261116.json).

**Installed Player and corrected-kernel acceptance (November 13).**
The owner explicitly instructed installation of Player `0.5.1-1` from the
merged source. Package verification, dependency checks and preservation of
APT marks/holds passed; the original installed-matching `0.5.0-1` rollback
is retained. No server deployment was performed by this task.

The first owner-started Profile 7 run froze its clock while native-DV state
remained active and its cache was full. A silent audio-only PipeWire probe
also stalled, with a suspended zero-port node. Restoring the physical card's
existing saved Analog Stereo Duplex profile alone did not recover negotiation.
One controlled WirePlumber restart restored ports, clock progression and
normal completion of the same failed six-channel probe. No audio policy,
driver or gain change was made. This is recovery evidence, not an audio
source repair or proof of the original sustained DV-loss cause; audio source
ownership remains in `rog_audio`.

The owner approved one reboot into the already-installed corrected kernel.
The running `7.3.0-nativehdr3` build ID matches the retained qualification
receipt, Secure Boot remains enabled and NVIDIA 615.71.09 is loaded.
The one-shot selection was consumed; persistent boot selection was already
nativehdr3 and was not changed. The reason the prior boot used the older rc5
kernel is unproved. A read-only DRM query sampled VRR enabled before screen
capture. A bounded Shell journal interval, 02:27:37–02:42:02 UTC, contained
zero page-flip errors. Neither result proves the prior clock freeze's cause
or successful suspend on the corrected baseline.

After the owner's normal web handoff, Profile 7 advanced through a +60 s
seek, then from 1747.478 to 1777.401 s during a roughly 30-second probe with native-DV state
active throughout. No stale 409 was captured. This indexed VOD seek did not
replace its server session: the replacement boundary remains qualified by
the 105 affected client tests, without runtime replacement acceptance.
A subsequent normal web handoff selected an external WebVTT text subtitle.
The observe-only probe recorded six distinct nonempty cues across 16 samples,
and clock progression from 1800.382 to 1830.412 s during a roughly 30-second
probe with native
DV active throughout. Subtitle text and credentials were not retained. Both
owned test windows quit normally through Player IPC; exact task-owned log
followers were cleaned up. These are bounded P7/seek/text-subtitle results;
full-film Player, every-frame RPU continuity and optical fidelity are not claimed.

Operational correction: the approved reboot interrupted three CI containers
missed by this task's preflight. Their owner was notified directly; retained
passing test receipts were preserved for bounded recovery. Future host
maintenance must establish CI quiescence as well as display-owner approval.
No further maintenance is queued during the coordinated recovery window.

**Installed Image Viewer route (November 13).** Loupe and Glycin executable
hashes match the qualified candidate packages; no reinstall was needed.
After correction of the harness's private-path confinement failure and
incompatible browser flags, the owner confirmed that installed Image Viewer
and GNOME Web both showed the same synthetic P3 chart normally. The explicitly
authorized temporary Pictures copy and test windows were removed, with monitor
configuration and Night Light unchanged. This is normal-route/appearance
acceptance, not measured cross-app equivalence or optical qualification.
[Installation, inherited numeric receipts and current limits](GNOME_IMAGE_COLOUR.md#installed-normal-desktop-route-check--november-13).

**November 9 deployment (historical).** The coordinated install completed all
45 planned package changes with zero removals and a clean `dpkg --audit`. The
installed versions at that time included mpv 0.42 `+rogdv5.1`, FFmpeg
libavfilter `+rogdv4.2` and Mutter `nativehdr15`. The running GNOME Shell PID
remained unchanged during installation. A later normal login loaded the
installed Mutter library. Its display state reported the internal panel at
2560×1600 and 240 Hz with colour mode 1. Historical private-compositor playback
receipts retain their original scope. [Release and recovery](SYSTEM_DOLBY_VISION.md)
· [Desktop handoff](SOFTWARE_DELIVERY.md).

**November 13 visible Profile 5 checks and Player fix.** On the real eDP-2
desktop, colour mode 1 stayed unchanged during bounded playback. GNOME Web
reported `visible native redraw result=mapped` at target 616; its 2560×1600
XR30 digital capture had peak Y 524.34 cd/m² and page white 202.92 cd/m².
Showtime reported `visible native redraw result=mapped` at target 616; its
digital capture had peak Y 551.06 cd/m² during a 40-second run. These are
digital PQ-surface and
compositor-capture results, not measurements of emitted panel light or a
calibration claim. The final warning appeared 115 ms after capture during
intentional group SIGTERM, so this run does not establish either a spontaneous
crash or crash-free endurance. Initial browser launch flags were incompatible
and were corrected for the browser check only.

In a separate earlier owner-started Plurx Player observation, Profile 7's
enhancement layer was composed and native-DV state remained active beyond the
previous 6–24-second observation window. Plurx Player 0.5.0 was installed;
the stale control-sequence fence during session replacement was a client-side
counter defect, not a new server sequence regression. The 0.5.1 source fix
merged as Plurx PR 1577, landing `a4c316d0baac`, after 105 affected tests and
the green required main lane (run 7462). That merge addresses stale control
sequences on replacement; it does not explain or prove the cause of the earlier
RPU disappearance. The private Showtime whole-feature check is recorded above;
full-film Player product acceptance remains open.

**plurx-player titles play again with the system mpv (November 12).** mpv `0.42.0-0ubuntu0+rogdv5.4` is installed. Since plurx-player 0.5.0 began using the system mpv, a title opened from the web UI closed its window before any picture. The idle window let the NVIDIA Vulkan driver claim the window's colour management, and mpv's own HDR request then broke the Wayland connection. mpv now describes the idle window itself. [Details](SYSTEM_DOLBY_VISION.md#one-system-mpv-for-native-launchers).

**mpv no longer spins on a dead Wayland connection (November 12, source).** Patch 0009 of the `mpv-fel-system-dv` series (package `+rogdv5.5`) stops the video-output thread pinning a CPU core and the GPU after the compositor ends the connection. The `+rogdv5.5` package is built and installed on the ROG (November 12) with the release tooling; rollback is `+rogdv5.4`. [Details](SYSTEM_DOLBY_VISION.md#one-system-mpv-for-native-launchers).

**Looping web videos and Profile 7 after a seek (November 12).** In GNOME Web every short looping
video restarted as soon as its download finished. A 3 s clip played its first 0.75 s over and over,
and after a seek near its end it stopped for good. WebKit `+rogdv6` loops media from its web source
with a flushing seek at end of stream. Profile 7 FEL also stayed black after a seek into its last
0.8 s, because NVDEC held 19 pictures in flight. bad/extra `rogdv9` keep the normal output delay, and
Showtime `+rogdv5.11` carries the pin. A one-picture clip set to loop does not reach the native
plane, so the ROG's browser demo loops only its moving clips.
[Details](WEBKIT_NATIVE_HDR.md#looping-media-from-webkitwebsrc).

**WebKit sandbox GStreamer registry (November 12).** WebKit `2.52.6-1ubuntu1+rogdv2` gives
sandboxed processes their own GStreamer registry. Previously a WebKit app that scanned plugins first
after an update could cache the NVIDIA plugin without elements in the shared registry, and Showtime
then lost NVDEC and Profile 7 FEL. Browser playback is unchanged.
[Details](WEBKIT_NATIVE_HDR.md#the-sandbox-keeps-its-own-gstreamer-registry).

**Intel VA decoder crash fixed (November 12).** The recurring crash in Intel's media driver
(`iHD_drv_video.so`) came from GStreamer copying a decoded picture with `vaCopy`, which the driver
reports it does not support on Meteor Lake and then crashes in. WebKit copies the current picture at
every flush, so seeks and source changes with Intel decoding could kill the web process. bad/extra
`rogdv8` copies through a VA image instead; Showtime `+rogdv5.10` carries the pin. The same release keeps
NVDEC pictures in CUDA memory on their way to Showtime's mapper; they used to be downloaded to system
memory first.
[Details](GSTREAMER_DOLBY_RECONSTRUCTION.md#browser-runtime-fixes-november-11).

**Browser source change after Profile 7 no longer crashes (November 12).** Profile 7 under a CSS
clip, then another source, then Profile 7 again crashed the web process. Freeing the last mapper on
the main thread destroyed its Vulkan device there, which unloaded the NVIDIA driver library, and that
unload released the main thread's EGL context behind WebKit's back. Mapper core `0.1.0+rogdv10`
destroys devices on its own thread. [Details](WEBKIT_NATIVE_HDR.md#runtime-qualification).

**Showtime plays Dolby video decoded on Intel, with subtitles (November 12).** When NVDEC
refuses a stream (the Profile 8 test clip is HEVC main-10 intra), Showtime falls back to the Intel
VA decoder, and Dolby playback stopped with a negotiation error. Playsink's deinterlacer hid the
decoder's candidates from the mapper; good `rogdv3` forwards them. Mapper core `0.1.0+rogdv10`
takes subtitle overlays as metadata, and base `rogdv3` stops playsink's converter bin from asking
about VA memory as system memory, so Dolby video with subtitles works on VA. Sink `+rogdv5.6` and
Showtime `+rogdv5.9` carry the pins.

**Installed on the ROG (November 12).** Eight transactions ran with the desktop session open, each
with zero removals, an empty `dpkg --audit`, a clean `dpkg --verify` and a prepared rollback set
equal to the previously installed bytes:
- WebKit `+rogdv2` (sandbox GStreamer registry);
- mpv `+rogdv5.4` (plurx-player titles);
- the mapper core `rogdv8` family (browser start without drops);
- the Profile 7 family of 11 packages, followed by sink `+rogdv5.5` and Showtime `+rogdv5.7`;
- 13 packages: base and good `rogdv3`, mapper core `rogdv10`, sink `+rogdv5.6` and Showtime
  `+rogdv5.9` (Intel-decoded and subtitled Dolby in Showtime, browser source change after Profile 7);
- 6 packages: bad/extra `rogdv8` and Showtime `+rogdv5.10` (the Intel VA copy crash, NVDEC on the
  GPU in Showtime);
- 8 packages: bad/extra `rogdv9`, Showtime `+rogdv5.11` and WebKit `+rogdv4` (looping web videos,
  Profile 7 after a seek), then WebKit `+rogdv6` (review fixes). A WebKit `+rogdv5` attempt was
  installed and rolled back; see the WebKit notes.

After installation, Showtime mapped Profile 5 and Profile 7 FEL in both SDR and HDR modes of the
private compositor without errors, on NVDEC (CUDA memory) and on Intel VA, with and without
subtitles, and Profile 8 on VA. GNOME Web left the host's NVIDIA decoder registered. The browser
qualification on the same mapper core and bad/extra builds passed all 33 steps of 21 cases,
including Profile 7 under a CSS clip with source changes. In-session visual and optical acceptance
remain pending.

**Showtime plays Profile 5 on an SDR-mode display (November 12).** The GTK sink asked the mapper
for an HDR redraw even when the display was in SDR mode, and Profile 5 then failed with a stream
error. Sink `+rogdv5.5` requests the SDR destination for a non-HDR target; Showtime `+rogdv5.7`
carries the pin. [Details](GSTREAMER_DOLBY_RECONSTRUCTION.md#browser-runtime-fixes-november-11).

**Profile 7 FEL in the browser (November 12).** WebKit `2.52.6-1ubuntu1+rogdv3` binds the NVIDIA
unified-memory device and orders decoders by the page's GPU, so Profile 7 FEL composes on NVDEC while
ordinary video stays on Intel. Mapper core `0.1.0+rogdv9` keeps later ordinary video presented after an
NVDEC picture. The family adds bad/extra `rogdv7`, sink `+rogdv5.4` and Showtime `+rogdv5.6`. All 30
qualification steps passed, including Profile 7 native and its source changes.
[Details](WEBKIT_NATIVE_HDR.md#runtime-qualification).

**Browser playback starts without dropped pictures (November 12).** Mapper core `0.1.0+rogdv8`
shares one Vulkan device per process. The browser compositor no longer creates a device on the
first visible picture, which had held playback for about 450 ms and dropped the opening 14
pictures. The family moves to sink `+rogdv5.3` and Showtime `+rogdv5.5` for the exact pins. The
browser qualification repeated with identical verdicts and no drops.
[Details](GSTREAMER_DOLBY_RECONSTRUCTION.md#browser-runtime-fixes-november-11).

**Browser native HDR, qualified and installed (November 11).**

- **Scope.** Ordinary clear WebKitGTK `<video>` now negotiates the destination-aware mapper and
  presents a native HDR plane under the GTK view lease. It passed 20 of 21 normal-sandbox runtime
  steps.
- **Results.** Profile 5 and Profile 8 were native at 462–478 cd/m² against 203 cd/m² page white.
  Paused HDR↔SDR retargeting, seek and source changes, SDR/HDR10/base controls and CSS effects
  passed.
- **Known gaps.**
  - Profile 7 FEL plays its base layer ordinarily, because the browser sandbox does not expose the
    CUDA device. Fixed by the November 12 Profile 7 release (above).
- **Release family.** WebKit `2.52.6-1ubuntu1+rogdv1`, GTK `4.24.1+ds-1+rogdv5`, mapper core
  `0.1.0+rogdv7`, bad/extra `1.28.6-1ubuntu1+rogdv6`, sink `+rogdv5.2` and Showtime `+rogdv5.3`.
- **Installed.** The 20-package release was installed on the laptop with the desktop session open:
  20 changes, zero removals, marks preserved.
  - `dpkg --audit` is empty, and `dpkg --verify` matches every installed file.
  - The archives were digest-checked in a root-owned staging copy before APT ran.
  - Afterwards the installed VA decoder negotiated marked P010 VAMemory, and the installed mapper
    mapped all 122 pictures of the Profile 5 clip.
  - The rollback set equals the previously installed bytes. It is prepared and was not used.
  - In-session visual and optical acceptance remain pending.

[Browser results](WEBKIT_NATIVE_HDR.md#runtime-qualification) · [Producer and mapper fixes](GSTREAMER_DOLBY_RECONSTRUCTION.md#browser-runtime-fixes-november-11).

**Native GStreamer FEL candidate, not installed.** The active five-patch NVIDIA source series pairs decoded Profile 7 enhancement planes with their exact base picture. The candidate paired all 70 pictures before and after seek, retained copied planes, and passed duplicate/missing timestamp and missing/corrupt enhancement controls. Actual GTK mapped the same 4K picture at 616 cd/m² before and after a flush seek; its mapped output and ten-bit PQ compositor pixels remained identical. A control preserving all 70 coded base pictures, RPU bytes and timestamps while removing only enhancement NALs used ordinary base conversion. The complete Ubuntu source tree is pinned, and all 18 normal amd64/all candidate packages built with coherent client dependencies. A distinct GtkVideo package-overlay trial advanced its clock and reached EOS, but its heavily instrumented run dropped frames; clean full-rate playback and rebuilt-client runtime qualification remain open. GPU trials are stopped, and no candidate package was installed. These are private GPU-compositor digital checks; the installed 45-package release, browser playback and optical acceptance remain separate. [Source, exact scope and results](GSTREAMER_DOLBY_RECONSTRUCTION.md#profile-7-native-source-and-digital-qualification) · [Sanitized receipt](../evidence/gstreamer-native-fel-20261109.json).

After installation, the system FFmpeg chart output matched the qualified output byte for byte across 19,660,800 bytes. The installed Display P3 loader preserved 16 colors with mean absolute error 0.00012436 and maximum error 0.0004883 in normalized linear channels. These checks cover installed software output; post-login visual acceptance and optical measurement remain pending.

A fresh installed `/usr/bin/mpv` played the genuine 3840×2160 Profile 7 FEL clip on a private native GPU-backed Weston compositor. The run requested 24 frames, reported `EL composed=1`, selected the 616 cd/m² target and logged zero Vulkan errors. A separate software-rendered Weston harness could not create a Vulkan swapchain and was inconclusive. These are private-compositor software checks; post-login visual and optical acceptance remain pending.

The installed image loader and staged Loupe now have a native macOS Display P3 software comparison. Sixteen colours preserved extended linear values, and private HDR compositor readback matched the unclipped reference within one ten-bit PQ code across 49,152 channel samples. [Image colour scope and controls](GNOME_IMAGE_COLOUR.md).

| On the laptop today | Current development result |
|---|---|
| mpv 0.42 `+rogdv5.1`, FFmpeg libavfilter `+rogdv4.2` and the installed Vulkan update | Before installation, mpv 0.42 played the 4K FEL sample at 24 fps on NVIDIA. |
| Mutter nativehdr15 and the updated GTK runtime are installed; post-login visual acceptance pending | The updated GTK runtime fixes black Showtime output. The staged player regraded the same paused Profile 5 picture when a virtual GNOME monitor changed from 616 to 308 cd/m². Returning to 616 restored the exact original screen pixels. [GNOME capture](../evidence/gnome-showtime-paused-retarget.json). |
| Firmware provides panel color and luminance data | On the neutral CM4 chart, using the panel's actual primary coordinates reduced mean ΔE ITP from 0.650 to 0.578. Creative-colour trims still use the named target. Optical calibration is pending. |

**GNOME screen capture.** Mutter wrote 8-bit pixels into shared-memory buffers advertised as 10-bit HDR. With the corrected writer, two 10-bit channel layouts reproduced identical colors across six patches. The half-float capture agreed to within 0.58 of a 10-bit code value. The same paused Dolby movie changed across 397,853 native 10-bit pixels when retargeted from 616 to 308 cd/m². Restoring 616 reproduced the original capture byte for byte. Both checks used a private GNOME monitor on the ROG GPU. [Format and pixel evidence](../evidence/mutter-shared-memory-color-formats.json).

**GtkVideo +4 installed; post-login visual acceptance pending.** Normal Ubuntu packages preserve a separate target and
retained native picture for each realized video view. Package-extracted
Profile 5 passed paused 616→308→616 cd/m² retargeting on default Vulkan:
both video bytes and independent ten-bit PQ compositor output returned exactly
to A. Five source/offload/view lifecycle controls and four optional-SDK startup
controls passed. Upgrading the six GTK packages alone would remove the two
older playback clients. The matched 45-package upgrade preserves them both.
These pre-install GtkVideo checks cover Profile 5. The release is installed on the ROG; post-login visual acceptance remains pending.
[Combined package rehearsal](../evidence/panel-desktop-release-bundle.json).
[View contract](GDK_DISPLAY_TARGET.md#gtkvideo-owns-the-view-target) ·
[Source and product receipt](../evidence/gtkvideo-view-normal-packages-20261108.json).

**Photographs, pre-install qualification.** The candidate GNOME Image Viewer preserved Adobe RGB color on the HDR desktop. Across six patches its output matched an independent BT.2020 reference within one 10-bit value per channel. The normal loader also retained the embedded color profile in small TIFFs. [Image viewer, package versions and qualification](GNOME_IMAGE_COLOUR.md).

**Release rehearsal.** The corrected 45-package candidate completed its upgrade and rollback rehearsal after review. The corrected GTK mapper passed 65 negotiation checks and graded real Dolby frames on both the NVIDIA and Intel decoders. The second fix preserves subtitles changed downstream when the display target changes during pause. Its normal distribution package built and replayed from source. The packaged sink preserved added, replaced and removed subtitles across a paused 616→308→616 cd/m² target change. Video pixels returned exactly to their original values, and subtitle order, alpha, bounds and the paused timestamp stayed correct. [Paused subtitle controls](../packaging/gstreamer-gtk-dovi/probes/paused-overlay-product-receipt.json). [Mapper source, packages and hardware results](../evidence/gstreamer-gtk-mapper-negotiation.json). Offline APT accepted the complete upgrade and an inverse transaction restoring 36 previous packages and removing the nine additions. Normal APT policy selected all 45 intended versions with the five-package compositor preference applied in the simulation. The running desktop still uses the installed versions listed above. [Versions and solver results](../evidence/gnome-desktop-release-bundle.json).

**Embedded subtitles.** Both ordinary GtkVideo and Showtime rendered a real subtitle over a graded Profile 5 frame. Regrading the paused picture changed the video, preserved the visible cue, and restored the original compositor pixels at 616 cd/m². Both 819-packet excerpts retained the original Dolby configuration and matched the first 819 of the source’s 6,314 video packets in coded bytes and timing. [Paired control and results](../evidence/gnome-embedded-dolby-subtitles.json).

**Held-out creative grade.** At the authored 100 cd/m² BT.709 target, the final FFmpeg release reduced mean ΔE ITP against the matched Dolby reference from 9.14 with mapping disabled to 1.84 with mapping enabled. The mapped p95 was 5.93, and 13.85% of pixels exceeded 3. The comparison used one full 4K frame from a separate shot and identical decoded input. [Method and controls](../evidence/creative-trim-heldout-720.json) · [Final package replay](../evidence/creative-trim-heldout-720-final41.json).

On a separate shot, changing only the six authored creative controls to their documented neutral values moved the official image by mean ΔE ITP 9.934 and the Linux image by 9.917. The mean disagreement in that response was 0.128. The remaining authored-image error was 0.985. These digital results identify neutral luminance mapping as the next comparison. [Authored and neutral controls](../evidence/creative-trim-third-shot-1078.json).

On that shot with neutral trims, the scalar and Vulkan mappers differed by mean ΔE ITP 0.004 when given identical RGB. The independent YUV-to-RGB conversion and the video pixels arriving at the normal FFmpeg mapper differed by 0.732. Giving Dolby’s reference processor the actual FFmpeg mapper input reduced the measured official-versus-export error from 1.049 to 0.679. A separate control verified that capturing these stages preserved the original export byte for byte. [Matched-input reconstruction and mapping comparisons](../evidence/creative-trim-neutral-render-stages.json).

**Movie-frame quality.** At 600 cd/m² the staged Intel filter measured mean ΔE ITP 2.61 and p95 7.20 on one 4K *Sol Levante* frame against Dolby’s render of the original master. The published 1080p Profile 5 release measured 9.21 and 26.31 against the downsampled reference. When the official processor received the same decoded base and a private XML copy carrying the three brightness values actually present in the stream, the Linux filter measured mean 0.65 and p95 1.60. [Source, individual controls and interpretation](../evidence/dolby-sol-levante-frame714.json).

**Panel-specific release.** At the panel’s declared 616 cd/m², the raw-xy path reduced the chart’s mean ΔE ITP from 0.650 to 0.578. The final FFmpeg +4.2 filter reproduced all 19,660,800 bytes of the qualified chart and all 49,766,400 bytes in each of three held-out movie renders. Both architectures retained the same three shared package files. The 32-bit codec preserved all 544 decoders, 218 encoders and 67 hardware configurations. APT accepted the final 45-package set and its exact inverse. Creative-colour trims still use the named target. Emitted panel light remains unmeasured. [Panel target and release scope](SYSTEM_DOLBY_VISION.md#physical-xy-target-candidate) · [Package rehearsal](../evidence/panel-desktop-release-bundle.json).

**Browser coverage.** Stock Chrome and Firefox on the laptop played the AVC control and rejected the clear Dolby Vision chart. WebKitGTK played the chart. Both its 3,276,800-pixel software canvas and its 480,000-pixel accelerated compositor capture matched the HEVC base with the metadata removed. [Browser versions, codec queries and playback conditions](SYSTEM_DOLBY_VISION.md#browser-playback-on-the-rog).

**The normal player was compared with Dolby’s reference output.** On one 2560×1280 Profile 8.1 chart at a matched 1,000 cd/m² BT.2020 target, the staged NVIDIA mpv window had mean ΔE ITP 0.62 and p95 1.12 over all pixels. At a second 600 cd/m² target, the corresponding mean was 0.58 and p95 was 1.06. The maximum at 1,000 cd/m² was 56.49 at a color boundary. The 10-bit 4:2:0 transport control also showed much larger errors at boundaries than within patches. The 1,000 cd/m² target has neutral Level 8 trims. Further moving-content, isolated nonneutral-trim and optical comparisons remain open. [Methods, population and controls](../evidence/dolby-official-chart-consumer.json).

**The default NVIDIA path sustained 24 fps.** On a private hardware-backed Weston compositor, mpv chose the RTX 4080 and NVDEC automatically. It graded the entire 4K sample for 616 cd/m² with the enhancement layer composed. From media time 0.25 to 2.50 s, 2.255 s elapsed, with zero decoder drops, output drops or delayed frames. Before the Intel clock fix, explicitly selecting Intel on that compositor took 71.71 s and dropped 16 output frames. The 2.999-second, 24 fps Dolby Vision Profile 7 FEL clip reached EOF in the staged Intel run. On the earlier software-compositor run, its first and last sampled positions were 63.46 seconds apart, with 24 output drops and zero decoder drops. This test selected the Intel Vulkan ICD and used a software-rendered Weston compositor. Automatic selection chose NVIDIA in that fixture and swapchain creation failed. On the actual GNOME desktop an invisible probe successfully created both 10-bit PQ swapchain formats on each GPU. Physical desktop playback speed still needs measurement. [Continuous playback receipt](../evidence/profile7-continuous-playback.json).

The Intel pacing fault was traced to Mesa comparing two different clocks. On a 60 Hz compositor advertising `CLOCK_MONOTONIC_RAW`, the installed driver requested the next frame about 4,124 ms after presentation. The source fix keeps Wayland deadlines in the compositor clock and converts completion timestamps only when reporting them to Vulkan. The corrected private driver requested a median of 16.17 ms. The full three-second clip reached EOF at playback speed with eight output drops and zero decoder drops. A separate Vulkan client requested both absolute and unspecified presentation times. All 69 returned timestamps were within 12 ms of its monotonic clock while the two clocks differed by 4.12 s. Both 64-bit and 32-bit distribution drivers built. The release rehearsal included the two updated runtime archives and their exact rollback versions. [Timing and wire evidence](../evidence/mesa-wsi-presentation-clock.json).

The mpv 0.42 `+rogdv4` package and updated decoder played the complete three-second genuine 4K Profile 7 FEL fixture and a nine-second native Profile 5 interval at 24 fps with zero decoder or output drops on the default NVIDIA GPU. Its ten-package upgrade and exact rollback passed offline simulation and were backed up privately. It also preserves the displayed grade in a tagged window screenshot. Its saved PNG carries BT.2020/PQ. A Level 8 trim edit changed the intended frame, and an untouched frame plus ordinary HDR10 controls matched exactly. [File-level evidence](../evidence/mpv-window-grade-capture.json).

### GNOME still-image colour in development

The ordinary Image Viewer candidate preserves ICC-tagged photographs as linear
BT.2020 floating-point textures. Native analytic controls retained 256 gray
levels and adjacent 16-bit midtones, and verified alpha and metadata precedence.
A separate sandboxed decoder correction preserves valid ICC metadata in small
TIFF files. The ordinary candidate and an independently encoded reference agreed
within one 10-bit PQ code on six synthetic patches in an isolated compositor;
stock materially clipped wide colour. Both normal Ubuntu packages built from
reconstructed DSC source; the exact two-package offline upgrade and rollback
passed with zero removals. Nothing is installed, and physical
panel accuracy remains unmeasured. [Source, digital controls and recovery](GNOME_IMAGE_COLOUR.md).

### GNOME playback in development

The GTK default Vulkan renderer presented an actual floating-point RGB surface using BT.2020/PQ in the isolated Wayland session. A separate EGL framebuffer readback placed SDR white, half white, a 400 cd/m² patch and a translucent SDR overlay over that patch within one 10-bit code value of their expected encodings. These are digital checks of GTK composition. The GStreamer software and Intel VA decoder paths preserved frame metadata across a seek. Playback of a complete movie through the GNOME player and installation on the running desktop remain open. [GTK presentation](GDK_DISPLAY_TARGET.md) · [GStreamer picture ownership](GSTREAMER_DOLBY_RECONSTRUCTION.md).

The NVIDIA HEVC decoder now preserves each decoded picture’s Dolby configuration, crop and metadata across seeking and changes of configuration. All 95 cropped pictures matched the software decoder. Ordinary Showtime automatically chose NVIDIA, ran the Profile 5 mapper and retained the same paused native picture when the target changed. The CPU-side handoff contained nonblack, opaque pixels. The private compositor still saw an all-black Showtime output on the same frame that rendered visibly in mpv. A standalone GTK OpenGL ES texture reproduced the black output. GTK queried the framebuffer read format and type with an unsupported OpenGL ES command. The supported query returned the expected 16-bit format, and direct readback recovered the exact pixel. The corrected GTK library recovered the exact 16-bit pixel and showed 44,730 distinct colors in the Showtime framebuffer on the original GL path. A paused target change still produced identical framebuffer bytes and remains under investigation. [NVIDIA producer qualification](../evidence/gstreamer-nvidia-picture-qualification.json).

## ThinkPad X1 Carbon Gen 6 — native-gamma HDR installed and visually checked

**2026-11-12 install (owner: Claude, owner attended):** Mutter and
libdisplay-info `+nativehdr17` were installed from the registry: 5 packages
upgraded, none removed, with a local rollback kit (not executed). GNOME Shell
restarted after the install with no replaced Mutter library still mapped.
The built-in panel is configured as `sdr-native` with a declared 530 cd/m²
peak and 0.38 cd/m² black, the owner kept the configuration, and it is
saved. On the hardware, `gdctl` reports the reference-white backlight
(10–210, at 100), and the sysfs backlight is held at its maximum, 1060 of 1060. Stock Ubuntu mpv
0.41 (`gpu-next`, Vulkan, `--target-colorspace-hint`) received the gamma 2.2
0.38–530 cd/m² preferred description, with a 142 cd/m² reference. It
submitted PQ BT.2020 with a 759 cd/m² mastering peak, consistent with
530 × 203 / 142 ≈ 758. The owner saw a PQ patch clip at 80, 203, 400, 530
and 1000 cd/m² as five distinct steps, the upper three brighter than desktop
white. This is bounded visual acceptance, not optical measurement. Stock GTK
and Showtime made no colour-management surface requests in this test.
The ROG's patched client packages are not installed here.

### 2026-11-12 evidence

**2026-11-12 (owner: Claude):** Windows binds the panel as LEN40AE with an
SDR desktop and a driver-reported 0.5–270 cd/m² range. Windows is configured
for HDR video playback, disabled on battery, and the Dolby Vision HDR app is
installed; actual playback was not observed. The panel's sink OUI appears in
Intel's eDP HDR OUI registry list, but the panel advertises none of Intel's
TCON HDR registers. Notebookcheck's meter measurement of the panel model
gives 533 cd/m² average and 0.38 cd/m² black at maximum backlight. The [native-gamma HDR
contract](NATIVE_GAMMA_HDR.md) is frozen, and Mutter patch 0108 implements
it. Patched libdisplay-info passed 45/45 tests in a private prefix. Mutter
built with `-Dwerror` on the ThinkPad, and all 48 colour and HDR test entries
passed, including the new native-gamma case.

### 2026-11-09 inspection


**2026-11-09:** read-only stage 1 inspection is closed. UHD 620/i915 Gen 9
uses an eight-bit native-gamma wide-gamut eDP panel, AUO B140QAN02.0. The
EDID has no HDR declaration, the connector has no `HDR_OUTPUT_METADATA`, and
GNOME offers SDR/native modes 0 and 2, with no HDR mode 1. Cached Windows
LEN40AE records match the model timing/chromaticities and link the OEM
monitor driver to its SDR profile; they do not prove a current Windows
runtime binding. The opaque OEM Dolby ICC is not a physical peak calibration.

The ThinkPad still runs stock Ubuntu kernel `7.3.0-10.10` and Mutter
`51.0-1ubuntu3`. Source implementation and installation are pending. Trace
normal Windows operation and backlight behaviour first; then freeze separate
physical-peak, SDR-white and grade-peak contracts and qualify synthetic Mutter
controls plus the actual ThinkPad GPU/Dolby/transport path before installation.
The nominal OEM 500 cd/m² specification is not an optical measurement, and
the owner has no meter. [Evidence, guardrails and staged acceptance](THINKPAD_X1_CARBON_GEN6.md).

## Shared Dolby Vision renderer — November 7

Normal Ubuntu mpv and FFmpeg’s libplacebo filter now have source integrations with a separately packaged display mapper. Each passes frame-owned Dolby metadata and a destination target. The packaged FFmpeg filter passed Profile 5 and synthetic Profile 8.1 checks, ordinary fallback controls and separate Level 2/Level 8 creative-trim comparisons. The ROG’s Intel GPU mapped Profile 5 to a 616 cd/m² P3 target offscreen. With the reviewed mpv and Mesa fixes the Vulkan surface was accepted and a real nonblack frame with an authored Level 2 trim rendered. A separately verified HEVC Main 10 HDR10 control matched stock mpv pixel for pixel. Automatic replay of the panel profile used mpv’s normalized 880.644-nit mapper target for the 616-nit physical peak at reference white 142. Both Vulkan driver architectures built. APT simulated the seven-package installation and its exact stock rollback offline. All seven packages are installed and dpkg-verified. The installed FFmpeg mapped genuine Profile 5 on Intel at 616 cd/m². Installed mpv mapped the same title on a private Wayland surface, where the 880.644-nit automatic trim-selection issue remains reproducible. The existing GNOME session stayed open. [Source, operating commands and recovery](SYSTEM_DOLBY_VISION.md).

### Panel target correction and Profile 7

The staged mpv `+rogdv4` selects creative trims using the panel declaration of 0.0004–616 cd/m² at reference white 142. A private compositor changed the target to 308 cd/m² and back. The player selected each new physical target even though normalized headroom stayed constant. Desktop and native screenshot paths used their respective encodings. The Ubuntu-default package built and both offline APT plans changed only mpv. [Qualification and package](../packaging/system-dv/physical-target-runtime-receipt.json).

A separate staged mpv 0.42 rendered a genuine 3840×2160 Profile 7 FEL picture on the laptop’s Intel GPU. The renderer combined the matched enhancement layer at native resolution before applying CM v4 trims for an explicit 616 cd/m² destination. Disabling the enhancement layer made the shared mapper decline the residual-dependent picture. A subsequent 0.42 build also selected the 616 and 308 cd/m² trims with the enhancement layer composed, retained PQ on a paused cached frame, and cleared its display state when an ordinary video replaced it. Distribution and comparison with an independent Dolby reference remain open. [Matched-frame digital receipt](../evidence/profile7-intel-dual-layer.json).

### Packaged Profile 7 and MP4 configuration

The normal mpv 0.42 Debian package rendered a 3840×2160 Profile 7 FEL frame on Intel. It reconstructed the full enhancement layer, selected the CM v4 trim for 0.0004–616 cd/m², and presented BT.2020/PQ through an isolated compositor configured with the panel declaration. The screenshot framebuffer retained PQ with file tagging disabled. The resulting PNG carried no transfer declaration. An HDR10 control produced the same decoded screenshot pixels as upstream mpv 0.42. Package installation and optical validation remain open. [Source and qualification](SYSTEM_DOLBY_VISION.md#physical-trim-selection-and-the-staged-dual-layer-player).

The 32-bit decoder retained all 544 stock decoders, 218 encoders and 67 hardware configurations. A native 32-bit client parsed a genuine Profile 7 RPU into an owned metadata snapshot. The combined ten-package upgrade and eight-package rollback plus removal of the two new runtimes passed offline APT simulation. The signed stock packages and private candidate are backed up. [Playback and package hashes](../evidence/profile7-ubuntu-packages.json).

Ubuntu's MP4 demuxer now carries the sample description's Dolby configuration through `h265parse`. Genuine Profile 5 and synthetic 8.1 preserved all 24 bytes. Plain HDR10, duplicate boxes and invalid fields carried no Dolby configuration. A four-byte legacy record retained its explicit unknown base compatibility. GTK player rendering remains a separate work item. [Demux and parser controls](../evidence/gstreamer-dovi-isobmff-controls.json).

The corrected packaged player also ran with the laptop’s existing mpv video options and the Intel Vulkan ICD selected by the test environment. Both HEVC layers selected NVDEC copy-back, the Intel GPU performed the grade, and the captured picture matched the explicit-renderer check. The compositor source now preserves the correct 616 cd/m² grade where integer Wayland peak rounding had triggered extra highlight mapping. The five normal Ubuntu compositor packages built, and their upgrade and exact five-package rollback passed offline simulation. That observation predates the November 9 installation; post-login visual acceptance remains pending. [Compositor decision and controls](MUTTER_TARGET_LUMINANCE.md#integer-client-peak-declarations).

## GStreamer RPU transport — native scope passed, November 7

Exact Ubuntu base `1.28.7-1` and bad `1.28.6-1ubuntu1` source series now carry
immutable original RPU bytes with each matched decoded codec frame. Native
software avdec and Intel VA each verified 30 pre-seek and 60 post-seek pictures,
including real coded-order reordering and 12 RPU gaps. A native same-format,
same-size VA 180-degree rotation removed the original metadata from all 90
transformed outputs. Independent correction review and exact signed-source
replay/compilation passed. No packages or applications were installed and no
defaults changed. This remains unshipped metadata transport: reconstruction,
FEL residuals, normal GTK player rendering, physical target signalling and
full-feature/multiarch packaging remain open. Five supplementary controls passed. These cover malformed duplicate/oversize units, NAL-aligned output, partial region copies and 26 matched resized VA pictures with format and colorimetry retained. [Contract and receipt](GSTREAMER_DOLBY_TRANSPORT.md).

## GNOME playback integration

Software HEVC and Intel VA now publish owned, frame-matched Dolby state across seeks, reordered pictures and conformance crops. Both decoded all 95 pictures when the container changed Dolby configuration without changing the video sequence. Earlier software decoding lost 32 pictures at that transition. The normal Ubuntu base runtime and SDK and the shared picture library built. The GTK player and real high-precision surface still require end-to-end qualification. [Controls and package contract](GSTREAMER_DOLBY_RECONSTRUCTION.md).

## GTK preferred display target — November 7

GTK now exposes the compositor's preferred output through a surface-owned snapshot. The ordinary Wayland path passed initial discovery, target changes, destruction and delayed color-manager startup in an isolated compositor. The six GTK packages already present on the ROG were rebuilt with the normal Ubuntu feature set. Offline APT simulation accepted all six candidate packages and the exact six-package stock rollback. The ROG still runs stock GTK. GStreamer playback needs a renderer that consumes the snapshot. [Native observer and package receipt](GDK_DISPLAY_TARGET.md).

## Kernel security rebase — 2026-10-29

The signed `7.3.0-nativehdr3` was installed and booted in the owner-authorized
window on October 29. Its running GNU build ID matches the image whose two
IPv4 teardown functions call `kvfree_call_rcu()`: CVE-2026-98432 is fixed in
the running kernel. The superseded `7.3.0-rc6-nativehdr2+` lacked both fixes.

All five deployed display patches now apply to Ubuntu `7.3.0-10.10`, whose
Makefile is released Linux 7.3. Both CVE corrections are already in that
base. It retains Ubuntu's perf level-4 enforcement, AppArmor restrictions
on unprivileged user namespaces, automatic Secure Boot lockdown and modular
Binder. The urgent target build retains Intel i915/xe and proprietary
NVIDIA, omitting unused AMD/Radeon/Nouveau stacks; the original full config
is preserved. Independent configuration review approved the derived changes.

Fresh export replay matches the complete pinned source tree, and independent
re-review approved the Ubuntu candidate. All five affected display objects
compiled with warnings enabled and zero warnings; all four focused parser
KUnit cases passed. The image/header packages built successfully; the actual
packaged image has both RCU corrections, and all five NVIDIA 615.71.09
modules compile/link against its delivered headers. The image and all 6,942
in-tree modules were signed with the existing enrolled image MOK; DKMS built
and signed all five NVIDIA modules with its existing enrolled module MOK.
No new MOK enrollment was needed. Secure Boot, integrity lockdown, perf level
4, the AppArmor user-namespace restriction, NVIDIA 615.71.09 and the display
manager passed postboot checks. The new kernel is the persistent boot default;
the old custom and stock kernels remain available for recovery. The
[kernel rebase ledger](KERNEL_REBASE.md) separates these checks from the bounded
November 2 fullscreen/VRR pass and still-pending broader physical/optical acceptance.

## Where it stands (2026-11-07)

| Area | State | Evidence |
|---|---|---|
| Desktop | APT Mutter `51.0-1ubuntu3+nativehdr13`, libdisplay-info `0.3.0-1+nativehdr13` installed (library amd64+i386) | Coordinator read-only inventory and package verification; current effective target about 0.0005–616 cd/m², firmware-declared; no override, Night Light off |
| Ubuntu packages | Current registry versions equal the installed candidates at priority 1001 | All 15 registry binaries size/hash-checked; changelogs name `479d61de3f78`, unchanged Ubuntu series on current main. [Receipt](../evidence/software-delivery-20261102.json); not a new build/test/transaction |
| Package output lifecycle | Retention repair implemented | Exclusive durable private run directories, no destructive reuse, verified output inventories; [retention and original-record recovery limits](UBUNTU_APT_REPOSITORY.md#private-source-and-recovery-output-retention). No package rebuild or original nativehdr13 recovery claimed |
| Dolby Vision display mapping | Closed form for CM v4.0 and CM v2.9, in plurx main | Mean ΔE_ITP 0.0036–0.0055 from Dolby's reference on four titles at 600 nits (plurx #1289) |
| Dolby Vision playback | External plurx Player 0.4.1 installed | Exact package version in [handoff](SOFTWARE_DELIVERY.md); October 27 P7 FEL observation is retained history, not a new player acceptance |
| Fullscreen/VRR | Bounded owner-attended pass on nativehdr3/nativehdr13 | November 2 silent HDR 24 fps stock-mpv fixture: active i915 CRTC VRR 0 → 1 → 0, zero page-flip errors, owner saw normal output; [scope and retained receipt](SOFTWARE_DELIVERY.md#acceptance-ledger-retained-observations-versus-new-requirements) |
| Frame-rate matching | Repeat series met the owner's four criteria on hardware (vrrrepeat7, Dec 4) and passed the pre-registered smoke gates (vrrrepeat8, Dec 4); unattended, one run per rate per boot, rolled back to stock; merged as wip | Measured contributor: stock Mutter created a KMS framebuffer per commit, and each commit waited about 1.1 ms on a GuC TLB invalidation (Meteor Lake DPT bind). Patch 0000 reuses framebuffers. Why November 30 measured 92–97% within 1 ms and later boots do not is unexplained. 0004 splits colliding content (23.976, 24, 25, 50 Hz) into evenly spaced flips with an empirical 3 ms jitter guard. Film collision holds: 54% → 3–6%. 25 fps holds past the panel repeat: 18–19% → 0.1–0.4% (pre-registered gate passed in v8). Within 1 ms: 43–54% fullscreen DMA-BUF; Plurx fullscreen: 27–33%. 59.94/60 fps: 11.5–13.5% of holds over period + 12%, unchanged. [inferred from the within-1 ms gains] Most of the compositor render-time spread (GPU composite 3.5–7.4 ms p5–p95) no longer reaches the flip: vrrrepeat10 holds steady VRR content to a phase-locked slot (0006) and honours VRR targets in the deadline path (0007). All pre-registered gates passed on Dec 4, with 79–90% of holds within 1 ms at 24/25/30/60 fps (stock 13–42%), for +0.5–2.7 ms median latency. Revision 11 (vrrrepeat11) fixes the adversarial-review findings on v10: holds of off-cadence updates, locking on games, the scope of commit-timing targets, and missing unlock and atomic gates. It passed the same gates: 83–93% within 1 ms (stock 12–45%), for +2.6–4.5 ms median latency; one run per rate. Its own review found two medium defects, and revision 12 (vrrrepeat12) mitigates the first and fixes the second: a held frame dropped when the next frame was ready before its slot, and up to one interval of latency after locking. v12 passed the same gates: 80–93% within 1 ms (stock 13–45%), with median latency +2.5–4.4 ms, below v11 at every rate. Its 30 fps p95 latency of 27.4 ms was a start-up ramp of the slot grid. Revision 13 (vrrrepeat13) steers the grid to the content phase and passed G1–G6: 81–90% within 1 ms (stock 14–43%), and 30 fps p95 13.0 ms. A quiet-host replication on Dec 5 passed again. The GPU composite matched stock, and a private probe showed one lock per run with targets within ±0.24 ms of the content phase. On Dec 5 Mutter was frozen at v13, and a matrix of every driven player (fullscreen and windowed, 8 rates, stock vs v13) was pre-registered with per-cell gates; it has not run yet (73 runs per pass, fullscreen 90 s, gates evaluated by `tools/cadence/matrix_gates.py`). On Dec 21 it was still waiting: fullscreen playback on the current kernel did not engage variable refresh (cause unknown), and the runner now checks that with one short clip before it starts. Firefox, Dolby Vision and 4K stay unmeasured. An empty display state at the first v12 session start recovered on a bounded retry and is unexplained. The coordinator-added v7 collision-band gate at 25 fps was missed and stays recorded; see [frame-rate matching](FRAME_RATE_MATCHING.md). Series in [`wip/mutter-vrr-repeat`](../wip/mutter-vrr-repeat/README.md) |
| Tiling animation | Installed November 2; bounded visible pass | `51.26.10.6ubuntu+nativehdr2` installed and dpkg-verified November 2 after PR14 merged at `663a0a2`; package and kernel `7.3.0-nativehdr3` reconfirmed November 7. Normal logout/login, system extension ACTIVE, and owner-observed tile/restore/drag/maximize/rapid left-right passed; no animation errors in that interval. Stock rollback retained, not executed; November 7 visible stages passed with two centering JS TypeErrors; nativehdr3 correction built, not activated; fullscreen/cross-mode unverified; historical warning attribution remains open ([handoff](TILING_ANIMATION_OWNERSHIP.md)) |

November 7 [local-video Open With](LOCAL_VIDEO.md) acceptance passed: the corrected
entry is installed/visible/file-capable in GIO All Applications, all eight implicit
defaults remain `mpv.desktop`, and a spaced filename reached packaged mpv as one
operand. A three-second silent P5/RPU fixture reached EOF, exit 0; active GPU
CM v2.9/L2 mapping is scoped to frames reporting it, with initial resize/no-RPU
log states retained. Renderer-relative 880.6 nits at reference white 142 corresponds
to firmware-declared 616 via `616 × 203 / 142`; neither is optical measurement.
[Target receipt](../evidence/local-video-target-20261107.json). The separate
nativehdr3 animation correction is built with all 28 packaged JavaScript files
matching replay and the exact five-path stock payload delta. Version
`51.26.10.6ubuntu+nativehdr3` was installed and package-verified November 7.
The existing Shell session continued running. A normal new login is needed
to observe centering with the corrected code.
[Build receipt](../evidence/tiling-animation-nativehdr3-build-20261107.json).

**Remaining.**

- APT setup/qualification on the second test machine; ROG already has the builds.
- Broader post-APT/nativehdr3 HDR/SDR transitions, brightness/DPMS and
  suspend/resume acceptance, Night Light/override visual checks, and plurx Player
  product acceptance. Fullscreen VRR engagement and visible stability passed
  in the bounded November 2 attended fixture; no optical, long-duration cadence,
  other-GPU/mode or external-monitor acceptance is inferred.
  **Do not mark October 15 observations outstanding:** the owner accepted the
  warm roundtrip, decorations, SDR video and HDR10 stability; persistence passed
  across logout/login. These remain bounded prior-stack results, not new-stack passes.
- Animation continuation on November 7: center, reduced motion, extension
  INACTIVE → ACTIVE, restored enablement/settings and normal application close
  passed visibly. Two centering JS TypeErrors at `windowAnimation.js:185`
  (`actor.ease(...)` returned undefined before `.catch`) were fixed in the
  installed nativehdr3 package. Runtime confirmation awaits a new login.
  Fullscreen transitions and cross-mode SDR/HDR remain unverified; the harness
  saw no F11 callbacks and only current eDP color-mode 1 was observed mid-run.
  Retain the 35 inherited offline passes and twelve packaging guards separately.
- Recover original current APT source archives/build records from retained
  runner output or backups; bounded searches so far have not found them. New retention does not recover those originals; the binary-only
  registry and changelog binding do not supply them.
- Upstream submission of `patches/mutter` and `patches/libdisplay-info`
  (the owner's identity and decision).
- Panel measurement and calibration (needs a colourimeter); the Windows
  trace of the OEM pipeline (needs a Windows boot).

## Upstream preparation — 2026-11-09

The [submission ledger](UPSTREAM_SUBMISSIONS.md) now accounts for 124 entries
across 27 upstream destinations, plus local converter observations. The
[November audit](../upstream/november-2026/README.md) adds 35 entries to the
original 89: 30 from the Linux display effort, three from Runner and two from
Plurx. It inspects public source through `ac82059`, the recorded Runner and
Plurx source heads, and existing receipts. Active source/build work is identified separately.

The additions are 18 held candidates, 15 discussion drafts and two groups
of imported upstream fixes. They cover Mesa, Mutter, Tiling Assistant,
GTK/GDK, GStreamer, FFmpeg, mpv, libplacebo, Glycin, the Rust TIFF crate,
WebKit's public baseline and Runner's library changes. Original authorship
is retained; private mapping code and distribution-only glue stay outside
submission scope. LNX-3 now records its real downstream fix and bounded
November 2 VRR pass instead of claiming that no patch or hardware evidence
exists. The newer MPV-1 delivery is context for the existing item.

The 43 October patch units retain their exact source qualifications and
[submission commands](../upstream/README.md). This inventory pass does not
advance those bases or claim newly run native tests. New candidates need
the source extraction, upstream design agreement and focused qualifications
listed in their notes before acquiring a submission helper. The owner still
reviews descriptions, supplies sign-offs/accounts/mail setup and resolves
named holds. No upstream submission or display change is performed here.

## Snapshot — 2026-10-18

**Updated:** 2026-10-18 (America/New_York) · **Current:** frozen ABI368 mapping
main-based integration independently reviewed and affected checks qualified; publication in progress.
Exact unchanged full-raster256/27 and714/27 development PASS and independent
1200/48 PASS retained (mean0.535635380895007/p951.1341677325267563,
8,847,360pixels,GPUinvalid0). No new observations or broader Dolby claim.

Done: scoped transplantation directly on public mainb13ceae3 without heldPR16
ancestry; original library patch replay to frozen treefb4c3879/all249 hashes;
unchanged historical compiler/accuracy receipts; separate package-relative
consumer compile with actual ELF RUNPATH inspection and additive genuine parser
fixture preparation. The owner selected scoped MIT licensing for original
utilities/docs; the full grant, package copyright and licence propagation are
integrated without changing numerical/native/upstream bytes. Fable's final
independent review APPROVES exact `a6b8dcc` / tree `60c573e4` after resolving F1:
shipped demos CC0-1.0 and valid fast_float DEP5 Apache-2.0 or MIT terms
(BSL not elected). The reviewed out-of-BT.2020 source-domain rejection limit is
documented, not changed. The approved once-only supported-baseline fixture is
prepared; missing historical log retention was repaired with exact-SHA copies,
not manifest edits or new vendor calls. The single affected batch returned
75/76 Python passes (zero skips), four effective native passes and repository
gate PASS (249 patches, six series and documentation links). Its fifth native
check exited zero but skipped the CPU and remains INVALID/UNCOUNTED. Fable's
narrow review APPROVES test-only `5d6d1e2` and the CPU-enabled Vulkan recipe.
Only the failed binary64-PQ black expectation and invalidated CPU Vulkan check
were retried: both PASS, with actual llvmpipe texture/render markers and no skip
or failed markers. All 76 Python and five native checks now have valid passing
receipts; no production/numerical changes or successful-suite repeats.
[Granular qualification evidence](../evidence/abi368-qualification.json).
Current: scoped PR/exact-head CI/merge `t_656472e9`; final documentation links
are checked separately without repeating units.
Remaining: broader 30-new-frame/target-pair validation `t_857c31e4` (pending,
not a general-accuracy pass), then actual source+binary packages and isolated
install/rollback `t_c97cbefb`. Existing upstream terms and LGPL source/relink
obligations remain. No package construction/transaction, repeated official
renders/metrics or device action in this qualification.
[Current delivery boundaries](MAPPING_ABI368_DELIVERY.md),
[equations/evidence/limits](SQRTSUM_PQ_Y_POST.md). PR16 remains held/unmerged.

**Previous source state:** main-targeting HDR
foundations/tooling/experimental-launcher source independently reviewed and qualified;
three support-helper defects corrected and re-reviewed, all 29 affected methods passed.
Previously qualified component source and exact historical receipts are selected
without importing held PR16/17 history. [PR20](https://github.com/pjunod/rog_hdr_dv/pull/20)
records final publication/merge disposition. Full Dolby Vision and measured image-quality
acceptance remain open; source qualification authorizes no deployment.

The [visual status page](STATUS.html) shows the workboard. [Provenance](PROVENANCE.md)
distinguishes inherited evidence from new work, [development](DEVELOPMENT.md)
defines validation, and [review](REVIEW.md) records findings and their resolution.
Source qualification is separate from package delivery and physical measurement.

## Measurement-driven development — adopted 2026-10-18

The open mapping is now developed by measuring the reference tools with
synthetic colour grids (see [the method](MEASUREMENT_DRIVEN_DEVELOPMENT.md)),
not by scoring whole frames for each idea. Reason: the broader random30 batch
of new frame/target pairs passed 13 of 30; 12 failed on accuracy and 5
produced invalid native output pixels. Whole-frame scores could not show
where the model diverges. The owner reviewed synthetic-input use against the
tools' licences on 2026-10-18. Binary inspection remains excluded, vendor
outputs stay private, and the held-out acceptance bar is unchanged. Current:
grid viability and diagnosis on four shots, then the random30 shots, which
thereby become development shots and are retired from acceptance; new
held-out frames will be reserved before the next freeze. The native
invalid-pixel defect is being root-caused separately.

Since the same date the primary remote is the owner's forge, which mirrors
public branches here ([remotes and branches](DEVELOPMENT.md#remotes-branches-and-the-public-mirror)).

## HDR foundations — main-targeting candidate

Merged-package lane `t_b2f97e54` now owns [normal Ubuntu source/binary packaging](MERGED_UBUNTU_PACKAGES.md)
in a new isolated clone from actual main2735b97f. Done: source/receipt inventory;
done: launcher experimental3 and coherent nine-package Mutter nativehdr10.1 normal
source/binary construction, including .dsc/archive/.changes/.buildinfo and matched
debug symbols, with nocheck/no repeated upstream units. Retained hdr9 source
applicability, private kit and isolated-install qualification are now complete
within the explicitly recorded architecture/baseline limits.
Done: independent review REVIEW316 (CHANGES NEEDED) and its four corrections:
typed source manifests bound to the final .dsc, real artifact closure/ABI/debug/
source inspections with two negative regressions, current launcher instructions
with `1.0~experimental4` reserved, and a hash-bound provenance/errata companion;
focused closure of those corrections (two blockers fixed at `249ccf7`). Done,
run 317 ([receipt](../evidence/merged-ubuntu-packages-run317.json)): launcher
`1.0~experimental4` constructed once, existing-source audits clean, provenance
companion written, the one affected batch passed 14/14, the actual isolated
forward/rollback transaction adjudicated PASS with one labelled limit
(baseline-owned trigger directories), host state invariant, and the canonical
kit retrieved and hash-verified (78 checksum-listed files, 54 source-manifest
entries). Remaining: final repository fast lane and [PR21](https://github.com/pjunod/rog_hdr_dv/pull/21) landing. The kit is constructed,
qualified and retrieved — NOT released and NOT physically installed; a ROG
installation stays owner / Linux-Media coordinated. Unqualified Dolby work is excluded.

Done: selected nativehdr10 upstream90/Ubuntu105 source, unchanged library pins,
the qualified public schema1/schema2 headless harness and experimental2 launcher.
Imported source/test bytes and retained evidence are compared against qualified
donors, not described as new executions. Component receipts retain their actual
heads/trees; no unit suite runs in this preparation phase.
See [scope/provenance/applicability](QUALIFIED_HDR_FOUNDATIONS.md).

Done: canonical library10/upstream90/Ubuntu105 replay and all selected native
compiler stages, including both full Mutter builds. The [compiler receipt](../evidence/qualified-main-compiler.json)
binds the original 302-file source transfer, zero unit execution and recovered
original Ubuntu success. Final static binding finds 299 identical transferred
files plus three corrected shell helpers not invoked by the direct replay/compiler
drivers; actual consumed compiler inputs remain unchanged. Whole-candidate review of [PR20](https://github.com/pjunod/rog_hdr_dv/pull/20)
completed with changes required: unsafe commit-build prerequisites/ownership,
fail-open publication scanning, and masked Wine initialization/test exits.
All three findings closed in independent focused re-review at `2bf1912`;
the one hermetic helper batch passed 29/29, with no failures/errors/skips.
The [qualification receipt](../evidence/qualified-main-final.json) binds the actual
review, source hashes, executed IDs and logs. Component suites were not repeated.
Inherited support-tool prerequisites are explicit new review scope, not
implicitly qualified by use on an older branch. Main's audio ownership and security policy are preserved.
PR16 remains closed/unmerged and held; PR17 is superseded source history, not the qualified delivery.

Qualification lane `t_f06aa8f3` retains final source-integrity/publication and
actual merge readbacks. Whole-candidate review `t_c00009d9` required changes;
focused re-review `t_d1b8661c` approved their correction. Evidence/status-only
closeout does not change executable/test/patch/dependency/build/scanner/CI inputs.
Do not repeat successful component units without actual invalidation. The broader programme
still owns KMS scanout/size-warning causes, transitions/resume, exact target
handoff/no-double-mapping, Dolby minimum/creative trims/reference agreement,
Windows comparison, optical measurement and upstream disposition. A bounded
historical laptop trial is not clean-log or full hardware acceptance.

Owner clarification: main-only builds/installs apply only to mobile builds
intended for installation on physical devices, and those installations.
Non-mobile HDR pre-merge compiler work follows the existing authorized workflow;
all device restrictions, independent-review gates and PR16 hold remain.

The installation sections below are dated historical evidence, not a fresh
inventory or permission to install their artifacts.

## Audio — moved to rog_audio on 2026-10-12

At the owner's request, all active speaker, latency and Atmos implementation
moved to [rog_audio](https://github.com/pjunod/rog_audio). Its
[status ledger](https://github.com/pjunod/rog_audio/blob/main/docs/STATUS.md)
tracks the GPT-6.1 Sol builds, review, validation and remaining measurements.
The read-only hardware inventory and detailed build contracts moved with it.
The original documentation review remains below in the review history.
No live audio settings changed during the repository split.

## Installation — hdr9 and nativehdr8 (2026-10-11)

In a coordinated window with the owner logged out, the six packages were
installed (6 upgraded, 0 added, 0 removed), held, and the display manager
restarted. The new login screen runs on the installed compositor with no
colour or EDID warnings; it is in SDR mode and publishes a coherent
description ([receipt](../evidence/install-2026-10-11.json)). The kernel,
boot selection, Secure Boot, profiles and display settings are unchanged.
The previous hdr6/nativehdr2 packages remain the hash-verified rollback.
The owner's HDR desktop session then started on the new compositor in
BT.2100 mode. It now reports the panel's firmware-declared target to clients
(primaries and 0.0004–616 cd/m², not a measurement) separately from the
BT.2020/PQ encoding, with no colour warnings in the session journal. The owner then
checked the picture and accepted it ("the picture looks awesome"); that is
a subjective check, not an optical measurement. At the owner's request, the old agent build
containers from earlier batches were removed.

## Tenth batch — general availability: targets and upstream port

Until now only an internal panel whose DisplayID declares native RGB
BT.2020 PQ (the ROG route) had a declared colour target; every other output
used the encoding fallback, so nothing was tone-mapped or gamut-compressed.
[Display target sources](DISPLAY_TARGET_SOURCES.md) widens target selection
in the colour device. In BT.2100, the peak and black come from DisplayID
physical luminance (10% window peak required), else from CTA-861 HDR static
metadata. A peak at or below the encoding's nominal reference white is not
a target. The BT.2100 gamut still comes only from DisplayID. In the native
SDR mode, the base EDID gamut (the encoding's own) is the target, so wider
content is compressed rather than clipped. Gamut containment is now judged
after adapting the target to D65, in the frame the pixels use. Otherwise a
native SDR output whose white is not D65 judged its own encoding out of
gamut.

The whole colour programme was also ported to upstream Mutter main
(`d82671c`) as the upstream-facing series (`patches/mutter/`, 49 patches):
43 ported commits, debian excluded, with messages in upstream form, plus
the six target commits. Every commit builds with warnings as errors against
the upstream-facing libdisplay-info series. That series needed no rebase:
upstream libdisplay-info is still at its base. Neither series has been
submitted upstream. The Ubuntu series gained the same six commits as
`nativehdr9` (Mutter patches 0053–0061).

An adversarial Fable review found the white-point containment defect (by
executing a probe), the low-peak risk and the base-EDID-gamut-in-HDR risk,
plus smaller items. All were fixed or decided, and a Fable re-review found
no remaining code defects ([findings](REVIEW.md#tenth-batch--general-targets-and-upstream-port)).
The colour test set (23 invocations including two new compositor cases) passed on
the upstream-facing head ([receipt](../evidence/general-targets-fast-lane.json)).

A second test machine, `lab6` (ThinkPad X1 Extreme, Intel UHD 630, an SDR
panel with base EDID only), was inspected read-only
([hardware](HARDWARE.md#second-test-machine-lab6)). It cannot use BT.2100 on
its built-in screen. It tests the native SDR target path on Intel graphics.

`nativehdr9` was installed on `lab6` in a coordinated window: 5 upgrades, 0
added, 0 removed, held, with a stock rollback set. The login screen and the
owner's session run on it with no colour messages. In the default mode, the
session publishes sRGB with the fallback target. In native SDR mode
(selected with `gdctl`), the encoding and target primaries are the panel's
base EDID gamut ([receipt](../evidence/install-lab6-2026-10-11.json)). The
owner's visual check is pending.

An independent Fable review of the whole plan followed (strategy, design,
upstreaming, measurement, process). Its recommendations and the decisions it
puts to the owner are in [review](REVIEW.md#independent-plan-review-2026-10-11).

## Ninth batch — independent review and fixes

At the owner's request, independent Fable 5.1 reviews covered the whole
compositor stack, the library, Wine and Dolby activation work, and the
evidence, packaging and install kit ([findings](REVIEW.md#ninth-batch--independent-review-and-fixes)).
The most important finding: plain PQ video without a declared peak was being
tone-mapped from the 10000 cd/m² encoding capacity, which would have dimmed
ordinary HDR. `nativehdr8` (Mutter patches 0044–0052) now leaves such content
unmapped, publishes descriptions on the renderer's exact identity, and
applies the other fixes. The Wine DisplayMonitor took three fixes (lock, EDID copy, output
technologies; patches 0010–0017). A Fable re-review found no blockers and
approved the fixes (recorded in [review](REVIEW.md#ninth-batch--independent-review-and-fixes)),
and the affected fast lanes passed (synthetic headless tests;
[receipt](../evidence/review-fixes-fast-lane.json)).

The delivery set was the hdr9 library (hdr8 code; it provides the native
HDR API as a virtual package the compositor depends on) with `nativehdr8`
([receipt](../evidence/hdr9-nativehdr8-packages.json)). The install kit holds
the six packages, checks the rollback packages first and snapshots the
package state. The `nativehdr6` comparison set was dropped: it lacks the
review fixes. The hdr9 + `nativehdr8` set was installed on 2026-10-11 (see
above).

## Eighth batch — gamut compression and delivery (merged, PR 8)

`nativehdr7` (Mutter patches 0039–0043) compresses colours outside the
panel's declared gamut into it, using the ACES reference gamut compression
with limits derived from the source and target gamuts
([contract](HDR_MAPPING.md#gamut-compression-nativehdr7)). It applies only
when the content can exceed the declared gamut, so sRGB content on a
panel whose declared gamut contains sRGB, and P3 masters on a P3 panel, are
untouched. It was reviewed adversarially and
passed its affected fast lane on the first run (synthetic headless tests,
software rendering; [receipt](../evidence/mutter-gamut-compression.json)).
Whether the panel itself clips out-of-gamut input, and so how much this
changes on screen, needs the installed system and an instrument.

## Seventh batch — HLG and tone mapping (merged, PR 7)

`nativehdr6` (Mutter patches 0028–0038) implements the
[HLG and tone-mapping contract](HDR_MAPPING.md): HLG decoding with its OOTF,
validated source mastering metadata, and BT.2390 highlight mapping to the
panel's declared target luminance. Mapping is applied once per surface and
only when content exceeds that target. It was reviewed adversarially and
passed its affected fast lane (synthetic headless tests, software rendering;
[receipt](../evidence/mutter-hdr-mapping.json)).

## Sixth batch — colour input and processor activation (merged, PR 6)

With DisplayMonitor merged, the recovered OEM processor now **activates**
under Wine in the isolated fixture. It returns an `IMFTransform` that reports
one input and one output stream. It offers P010/NV12 input and 10-bit RGB,
half-float or 8-bit RGB output.
[The activation section](DOLBY_ACTIVATION_PROBE.md#displaymonitor-follow-up--the-processor-activates)
records what that does and does not prove. No media type has been set and no
frame has been processed. The next stage negotiates the offered types and
traces the metadata the transform requests. It has not started and awaits the
owner's scope confirmation.

The compositor's colour-input defects from the
[audit](COLOUR_PIPELINE_AUDIT.md#implementation-status) are fixed in
`nativehdr5`, which was reviewed and passed its affected fast lane
([receipt](../evidence/mutter-colour-input.json)).

## Fifth batch — display contracts and delivery (merged, PR 5)

Before this batch, the qualified Wine candidate loaded the exact recovered
Dolby DLL but its factory request stopped at the missing Windows
`DisplayMonitor` runtime class
([evidence](DOLBY_ACTIVATION_PROBE.md#wine-11-follow-up--the-dll-loads-displaymonitor-activation-is-missing)).
The batch delivered a [generic monitor contract](WINE_DISPLAY_MONITOR.md)
backed by actual display data, and native
[physical-target gamut reporting](NATIVE_TARGET_GAMUT.md) in the library
(hdr8 and upstream series) and the compositor (`nativehdr4`). It also added
the bounded read-only Wayland colour inspector
([guide](DISPLAY_DIAGNOSTICS.md#inspect-the-compositors-actual-colour-descriptions)).
The [optical measurement procedure](PANEL_MEASUREMENT.md) defines conditions,
initial accuracy goals and held-out validation; this unit has not been
measured.

Baseline packaging preceded the batch. The exact qualified hdr7 library
source produced amd64 and i386 packages, and nativehdr3 compositor packaging
completed in the isolated native builder. The
[package receipt](../evidence/baseline-native-packages.json) records source
identities and the six runtime artifacts. Read-only APT simulations found a
coherent six-package upgrade and modeled six-package rollback, with no
additions or removals. Recovery artifacts are hashed and retained privately;
the live installation is unchanged. Delivery now targets the newer reviewed
candidates instead of installing this baseline.

The adversarial review found two blockers and a set of should-fix defects;
all are addressed ([review](REVIEW.md#fifth-batch--display-contracts-pr-5)).
The pre-merge fast lane then passed: library groups and legacy consumers,
Mutter `native-hdr` and all Wayland target-volume invocations, 23 probe
cases, and the Wine `displaymonitor` and `displayconfig` tests
([receipt](../evidence/batch5-fast-lane.json)). Nothing was installed at that point.

On 2026-10-10 the previous agents' macOS temporary clones were gone and two
local commits had never been pushed. Every unfinished change was recovered:
the probe test selectors are byte-identical to their recorded hash, the
library, nativehdr3 and Wine baselines reproduce their recorded trees, the
Mutter edit was replayed from the implementing agent's log, and the Wine
component was copied from the retained offline compiler container. Recovered
work keeps its original authorship; corrections are separate commits.

## Fourth batch — native target feedback and processor prerequisites

[PR 4](https://github.com/pjunod/rog_hdr_dv/pull/4) adds three components:

| Component | Qualified evidence | Remaining delivery or acceptance |
|---|---|---|
| [Mutter physical-target feedback](MUTTER_TARGET_LUMINANCE.md) | Compiled with warnings as errors; independent review corrections addressed; all eleven selected checks passed across initial runs and focused retries | Package and verify active physical output |
| [Wine file API](WINE_FILE_FROMAPP.md) | Reviewed, compiled; 123 focused assertions passed with no failures or skips; loaded module identity verified | Continue processor activation investigation |
| [Synthetic HDR corpus](HDR_REFERENCE_CORPUS.md) | Eleven new tests passed; private official-reference experiment completed | Creative-trim and consumer-profile comparisons |

Mutter now keeps firmware-declared physical target luminance separate from PQ
encoding and renderer state. Immutable Wayland descriptions preserve old
snapshots and notify clients of target changes. The first test pass exposed a
shutdown lifetime defect; explicit manager cleanup before output destruction
fixes its demonstrated cause. Synthetic forced-HDR tests preserve
their manually selected output mode while testing target policy. This fixed-route
fixture does not qualify real monitor reconfiguration.

Wine is used to investigate the Windows Dolby processor recovered from the
factory image. The missing file function now passes its desktop API contract.
DLL loading now passes; actual processor activation remains open; Wine is a candidate compatibility
route, not a confirmed requirement of the final Linux solution. The HDR and
colour-management changes are native Linux code.

The owner supplied and accepted official Dolby Professional Tools v5.6.4.
Private offline reference processing has completed. Proprietary tools,
documentation, generated metadata, rendered outputs and numerical comparisons
remain private. This establishes a reference workflow, not general playback,
creative-trim fidelity or calibrated panel accuracy. Its processing container
and owned runtime image were removed after retaining private evidence.

No host package, live display setting, boot selection or calibration changed
in this batch. Mutter remains ARM64 source qualification; delivery needs amd64
Mutter and matching amd64/i386 library packaging.

## Overall remaining work

| Area | State | Remaining work or acceptance |
|---|---|---|
| Native HDR detection | Implemented and installed | Wider hardware and upstream acceptance |
| Kernel and AUX brightness | Test kernel booted with Secure Boot | HDR/SDR transitions, DPMS, suspend/resume, brightness and display-mode coverage |
| Physical luminance library | hdr9 (hdr8 luminance and gamut API) installed for amd64 and i386 | Wider hardware and upstream acceptance |
| Compositor feedback | nativehdr8 (target luminance and gamut, colour input, HLG, highlight mapping, gamut compression, review fixes) installed; nativehdr9 (targets on CTA HDR outputs and native SDR panels) packaged | Install and check nativehdr9 on lab5 and lab6; optical verification needs an instrument |
| Upstream | Upstream-facing Mutter series (49) and libdisplay-info series (10) current on upstream main | Owner decides submission (merge requests under the owner's identity) |
| Full Dolby Vision | OEM processor activates and describes its transform under Wine (proven with Wine patches 0001–0009; the review-fix modules 0010–0017 passed the DisplayMonitor tests but have not been re-run against the processor); reference workflow available; the OEM plugin does not register Profile 7, so P7 FEL is outside this route | Negotiate types, establish the device and metadata contract, process frames, validate profiles and trims, integrate playback |
| General colour quality | Audit complete; input defects fixed (nativehdr5); HLG and BT.2390 highlight mapping (nativehdr6); gamut compression (nativehdr7); all reviewed with fast lanes passed | Output characterization (contract defined; needs a measurement, see [HDR mapping](HDR_MAPPING.md#output-characterization--defined-deferred-until-measured)), SDR/HDR consistency and cross-application checks; optical verification (the owner's visual check passed) |
| Exact-panel tuning | Four factory profiles inspected privately | Obtain measurement equipment and measure this unit, then implement the [output-characterization contract](HDR_MAPPING.md#output-characterization--defined-deferred-until-measured) |
| Applications | Shared platform path first | Qualify independent consumers; Plurx integration belongs in its separate repository |
| Browser Dolby Vision | WebKitGTK is patched to put the shared Dolby mapper at the head of its page video sink ([browser change](WEBKIT_NATIVE_HDR.md)). Firefox: in progress. Design of record: [Firefox Dolby Vision renderer](FIREFOX_DOLBY_VISION.md). Stock 161 baseline recorded; a spike mapping core matched the GTK mapper on the Profile 8.1 chart to within half a 10-bit code. Ubuntu packaging recipe and update monitor written ([recipe](../packaging/firefox-dolby-vision/README.md)). Firefox 161 `+rogdv1` built and installed on lab5 (2026-12-03); dvh1/dvhe 05 and 08 report supported in the desktop session (a capability query; it does not show presentation). FFmpeg `+rogdv4.4` (series 0001–0019, reviewed in PR 96) was installed and held on lab5 (2026-12-04, owner present); by 21:00 UTC that day lab5 had `+rogdv4.5`, installed by another effort, whose content is not documented in this repository. It fixes the Profile 5 drop of the picture before each keyframe (0018: dvhe streams carry the next keyframe's parameter sets after the RPU) and strict mode passing the previous picture's metadata to a picture without its own RPU (0019; present since 0005, also in the briefly installed 4.3). On lab5 Firefox decoded Profile 5 for 469 frames and Profile 8.1 for 240 frames with 0 dropped, but the desktop session was locked and idle during those runs (LockedHint=yes), so these counts do not show presentation. The earlier 4.3 Firefox counts, and the finding that cold-start drops also occur on plain HEVC, were not taken in an established unlocked session either and are likewise decode-only. They were repeated on 2026-12-04 in an unlocked session with the window composited (below). Profile 7 output is identical to 4.2. mpv and GStreamer ran without errors (output not compared). AC-3 and E-AC-3 passthrough is byte-identical to 4.3; TrueHD gains the final MAT burst from patch 0017. After a picture without an accepted RPU, strict mode publishes nothing until a self-contained RPU arrives; this is by design and untested. The Firefox build on lab5 contains wip series patches 0001–0014 ([receipt](../evidence/ffmpeg-rogdv43-rpu-locator.json)). **Acceptance criterion AC-3 (HDR surface): both halves observed structurally on the Intel route, 2026-12-04/05; whole-display SDR and pixels open.** In an unlocked session with the window composited (the fleet controller's unattended windows, under the owner's standing approval), Profile 8.1 and Profile 5 on a native layer reached the compositor as 10-bit (AB30) buffers on a video subsurface described as BT.2020/PQ (0–10000, reference 203), with the render witness at DISPLAY_PQ and the provider mapping to the window's 616 cd/m² target. The destination follows the compositor's preferred description and native-layer presentation, as designed; `gfx.color_management.hdr` is not consulted, and runs with it removed or false still reached DISPLAY_PQ. Drawn in-scene (a CSS filter prevents promotion), every picture of the same streams was mapped to ABGR8888, which the core produces only for its 100-nit BT.709 SDR target, and composited into the window's sRGB surface with no PQ description ([window 3](../evidence/firefox-presentation-lab5-window3-20261205.json)). Not shown: the whole display in SDR mode (needs an attended display change) and pixels (AC-2). Drops: window 1 (FFmpeg 4.4, base prefs) had Profile 8.1 dropping 37 of 356 frames (10.4%) against 18 of 415 for plain HEVC ([window 1](../evidence/firefox-presentation-lab5-20261204.json)). Window 2 (FFmpeg 4.5) measured parity on the HDR-surface prefs: 21 of 638 (3.3%) for Profile 8.1 and 20 of 649 (3.1%) for plain HEVC. It did not rerun base prefs, so the base-pref excess is not shown to be gone, and its cause is not established ([window 2](../evidence/firefox-presentation-lab5-window2-20261204.json)). Mapping takes about 21 ms per picture on the decoder thread (p50; allocation and render not separated): within the 41.7 ms of a 24 fps frame, but beyond a 60 fps frame. The core allocates a new output buffer per picture and Firefox creates a new wl_buffer for each; timing the allocation apart and playing a 50/60 fps clip are next. In-scene Profile 8.1 dropped 16 of 168 in one run. Pixel acceptance (AC-2) open. Chromium: scoped only | **To do, not started:** a Chromium renderer. Scope, costs and the check to make first are in [Chromium renderer](SYSTEM_DOLBY_VISION.md#chromium-renderer--to-do-not-started) |
| GTK Dolby mapper GPU | **Open finding (2026-11-27).** The GTK Dolby mapper renders on the discrete GPU by default, including for Intel-decoded video. Cause: libplacebo default device selection. Effect: a half-code rounding difference versus Intel (bit-identical when both use the same GPU) and discrete-GPU power use during playback. Not changed by the Firefox work; a fix needs its own acceptance and the owner's decision. [Design note](FIREFOX_DOLBY_VISION.md#45-extraction-acceptance) | Owner decision on whether to move the GTK stack to the decoding GPU |

The owner has no colourimeter or spectrophotometer yet and is open to obtaining
one. Software work continues independently. Define the measurement procedure
and OLED correction before choosing equipment. Firmware and factory-profile
values are not measurements of this particular unit.

## Completed source batches

1. **Repository, diagnostics and activation probe:** ordered patch provenance,
   public source reconstruction inputs, read-only diagnostics and an isolated
   activation probe. Review findings resolved; 45 Python tests and repository
   integrity passed. Live capture reported BT.2100 at 2560×1600/240 Hz, but the
   display was powered off, so active scanout remains unqualified. The original
   Wine 9 probe initialized COM/WinRT/Media Foundation and stopped at DLL loading.
2. **Profile interpretation and colour audit:** four factory ICC variants were
   parsed privately. MHC2 transforms are identity; standard characterisation
   differs by GPU route. All 16 new ICC tests passed across the initial run and
   one corrected-fixture retry. Stock Wine 11 isolated the missing file export.
3. **[Native physical-luminance API](NATIVE_LUMINANCE_API.md):** merged in
   [PR 3](https://github.com/pjunod/rog_hdr_dv/pull/3). Additive API preserves
   fractional physical luminance and field presence separately from CTA metadata.
   ARM64 and emulated amd64 builds passed with warnings as errors; 12 selected
   checks passed with only the corrected synthetic fixture retried. Previous
   consumer binaries passed against the new libraries; both series reconstructed.

## Installed baseline and inherited evidence

- libdisplay-info `0.3.0-1ubuntu1~hdr9` (amd64, i386) and Mutter
  `51.0-1ubuntu3+nativehdr8`, installed and held on 2026-10-11.
- Kernel `7.3.0-rc5-nativehdr1`, from Ubuntu `7.3.0-8.8` plus four patches. The
  installed stock fallback kernel is now `7.3.0-9-generic` (the `7.3.0-8`
  image named in the older recovery notes has been removed).
- Replaced on 2026-10-11 and kept as the hash-verified rollback:
  libdisplay-info `0.3.0-1ubuntu1~hdr6` (amd64, i386) and Mutter
  `51.0-1ubuntu3+nativehdr2`.
- NVIDIA `615.71.09`; Secure Boot remains enabled.
- mpv `0.41.0`, libplacebo `7.360.1`, FFmpeg `8.1.2` at inspection.

Historical receipts record upstream library GCC/Clang suites at 75/75, Ubuntu
library suites at 40/40 per architecture, ABI/export checks and actual package
install/offline rollback. Mutter's six focused regressions passed; its ordinary
package batch had 190 passes and five expected failures. A marked-flaky batch
had one unresolved `map-after-headless` failure; isolated passes did not establish
that it was unrelated.

Kernel receipts record affected DRM/i915/xe compilation, sparse, four KUnit
groups, full package builds, signature checks and delivered-header NVIDIA
builds. Initial physical boot and working HDR10 were subsequently reported.
These are scoped historical results, not freshly repeated tests.

## Next work

`nativehdr9` is ready to install, in a coordinated window, on `lab6` (stock
26.10, native SDR path) and then `lab5`. An external HDR monitor on `lab6`
would test the CTA path. Submitting the upstream-facing series is the
owner's decision. Two further steps wait on the owner, and one comparison
is optional. The KMS
metadata question can be settled by an on-screen comparison if the owner
wants it; the owner's subjective check of the current picture passed. The Dolby processor's next
stage waits for the owner's scope confirmation and, before it can say
anything about this panel, a monitor descriptor source in Wine
([prerequisites](DOLBY_ACTIVATION_PROBE.md#displaymonitor-follow-up--the-processor-activates)).
Output characterization waits for a measurement instrument (owner to
obtain).
The staged acceptance criteria remain in
[Dolby Vision and display quality](DOLBY_VISION_AND_QUALITY.md#5-work-in-stages-with-observable-acceptance).

## Decisions taken without the owner

Recorded for review; each can be revisited.

- Audio implementation moved to rog_audio on 2026-10-12 and uses GPT-6.1 Sol chats in
  isolated clones. The coordinator owns design, review and integration; this
  does not change the existing display team or its held work.
- Since the fifth batch, display agent commits use `Claude Agent <claude-agent@invalid>`
  with a co-author trailer, and implementation and review agents are Claude
  agents. Earlier agent commits used `Codex <codex@invalid>`; recovered work
  keeps its original authorship.
- Compositor and library builds, compositor tests, the Wine fast lane and the
  packages run in disposable agent containers off the laptop (native amd64;
  the i386 library is cross-built; Wine tests use WineHQ 11.0 with the
  candidate modules overlaid). The Wine compiler and the Dolby activation
  probe run in agent-owned containers on the laptop (`lab5`) with no network,
  mounts or GPU. Package simulations and staging happened on the laptop
  before the coordinated installation of 2026-10-11; agent build containers
  from earlier batches were removed at the owner's request that day.
- The Wine DisplayMonitor uses base EDID 1.4 facts where DisplayID declares
  none.
- HLG is decoded for its declared nominal peak and then fitted by the common
  tone mapper, rather than rendered for the panel's peak.
- The BT.2390 tone mapper applies only when the content's effective peak
  exceeds the panel's declared peak. It never expands or raises black, and
  monitor screencasts are not mapped.
- `extended_target_volume` is advertised; declared mastering primaries set
  gamut-compression limits when compression applies.
- Gamut compression uses ACES reference gamut compression with limits derived
  from the source and target gamuts, tolerating the declaration's own
  quantization.
- Output characterization is not applied until a measurement exists.
- The delivery set is hdr9 with `nativehdr8`; the earlier `nativehdr6`
  comparison set was dropped because it lacks the review fixes.
- PQ content without a declared peak is not tone-mapped; its overshoot is
  left to the panel.
- KMS static metadata keeps zero ("unknown") luminance fields; whether to
  declare the target is decided by an on-screen comparison on the
  owner's HDR desktop session.
- Display targets use CTA-861 desired content luminance as the BT.2100 peak
  where DisplayID declares none. Its own provenance is `cta-declared`. It
  is a content preference, not a measurement, but most HDR displays declare
  no other peak.
- A target peak at or below the encoding's nominal reference white
  (203 cd/m² for PQ) is no target, so a bogus low peak cannot dim SDR. The
  rule uses the nominal value, not the brightness-scaled one, so a target
  does not appear and disappear with the brightness setting.
- Base EDID primaries are not a BT.2100 gamut target. Many HDR displays
  declare their SDR gamut there, so compressing toward it risks visible
  desaturation without a measurement. They are the native SDR target only.
- The upstream-facing Mutter series is a port of the reviewed Ubuntu series
  to upstream main, with commit messages rewritten to upstream rules
  (authorship, trailers and inherited validation claims preserved). A
  separate test machine, `lab6`, was added for general-availability
  checks; it stays a stock Ubuntu 26.10 baseline and is not used for builds.
