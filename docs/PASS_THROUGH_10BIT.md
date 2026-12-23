# 10-bit output for pass-through surfaces

On a Wayland desktop with colour management, mpv describes its picture to the
compositor itself and asks Vulkan for a `PASS_THROUGH` surface. libplacebo then
chose RGBA16F, 8 bytes a pixel, over A2B10G10R10, 4 bytes a pixel. Patch
[0006](../patches/libplacebo-fel-system-dv/0006-vulkan-swapchain-prefer-10-bit-formats-for-pass-thro.patch)
of `libplacebo-fel-system-dv` ranks these surfaces like the HDR ones, which
already prefer 10 bits.

**Status: published to APT as `libplacebo-rog387 -4+ccm001+10bit1` and installed
on lab5 on December 23, 2026.**

## Why the size matters on lab5

GNOME renders on the Intel GPU, while the HDMI port and the player use the
NVIDIA GPU. The frames therefore cross PCIe. On December 22, 2026, the
installed mpv, started with Cinema's libraries but not through Cinema, scaled
1080p60 clips to the 3840x2160 television, about 7.5 s a run. The 10-bit runs hid RGBA16F from the unchanged player with a preload
filter; they did not use the patched library.

| | RGBA16F | 10-bit |
|---|---|---|
| SDR, frames dropped | 8 and 11 | 0 and 0 |
| HDR10, frames dropped | 15 | 0 |
| GPU use | 100% | 87-91% |
| PCIe transmit per frame | 100-104 MB | 52-65 MB |
| Without a frame-rate limit | 58.6/s | 67.0/s |

On paused HDR10 and synthetic Profile 7 clips, the player's picture parameters,
Dolby state and announced colours were the same in both formats.

## The candidate library on the television

Later the same evening the candidate library ran in the same way, loaded from a
private folder in place of the installed one. Each run counted about 10 s.

| Clip | Installed, frames dropped | Candidate, frames dropped |
|---|---|---|
| 1080p60 SDR | 9, 52 and 15 | 0, 0 and 0 |
| 1080p60 HDR10 | 56 | 0 |
| 3840x2160 60 fps HDR10 | 25 and 26 | 0, 0 and 0 |
| 1080p24 Dolby Vision Profile 7, synthetic | 0 | 0 |

A compile job used one to two CPU cores during these runs, which may have added
to the installed library's drops. Without a frame-rate limit the candidate
reached 64.5/s on the 4K clip and 64.1/s on the Dolby Vision clip, where the
installed library reached 57.3/s. On paused HDR10 and Dolby Vision frames the
picture parameters, Dolby target state and announced colours again matched. All
12 candidate runs logged dithering to 10 bits.

## Installed, through Cinema

After the install on December 23, `plurx-player` 0.5.17 played the clips on the
television from a local test server, without sound. Each run counted 14 s, and
every run used the 10-bit format.

| Clip | Laptop otherwise quiet | Server image build under way |
|---|---|---|
| 3840x2160 60 fps HDR10 | 0, 0 and 0 | 0, 6 and 9 |
| 1080p60 HDR10 | 0 | not run |
| 1080p60 SDR | not run | 0 |

A compile started about 6 s before the first of the nine drops and averaged
about 18 of the 22 CPU threads over its first 51 s. The load was not sampled at
the moment of the drops, nor during the run with six, so their cause is not
proven. In one more run during that compile the player answered too slowly to
be measured.

## Checks of the patch

The earlier library, `libplacebo-rog387 -4+ccm001`, is patches 0001-0004. It
was rebuilt from its retained inputs and matched byte for byte. The candidate,
`-4+ccm001+10bit1`, is the same build plus patch 0006. It leaves out 0005,
which has not shipped. Both builds had no compiler warnings, and the SONAME,
libraries and 537 exports are the same. The [test sources](../tools/pass_through_format)
ran against both on Mesa's CPU Vulkan driver.

- **Format choice.** Given the surface formats that NVIDIA's driver offers on
  lab5, only the pass-through choice changed, from RGBA16F to A2B10G10R10.
  HDR10, HLG, SDR, scRGB and linear stayed the same. Pass-through with 8 alpha
  bits requested still gets RGBA16F.
- **Why 10 bits need not band.** This compares two ways to reach 10 bits, not
  the library with and without the patch. On shallow PQ ramps, dithering in
  libplacebo left flat bands of at most 6 pixels. RGBA16F rounded to 10 bits
  without dither left bands of up to 141 pixels, one per 10-bit code. Earlier
  captures on lab5 showed 10-bit (AB30) framebuffers for the television; that
  GNOME rounds without dither is an assumption.
- **libplacebo's tests.** In a separate build of all six patches, without
  libdovi, all 14 pass, but `vulkan.c` skipped the CPU driver.

[Receipt](../evidence/pass-through-10bit-20261222.json).

## Limits

- **Linear light and scRGB lose 16 bits.** libplacebo cannot see which transfer
  mpv describes. If a compositor asks for linear light or scRGB, this mpv would
  now send it in 10 bits, which bands and clips. GNOME on lab5 asks for PQ. mpv
  would have to request 16 colour bits in those cases; it does not yet.
- Runs were short and on one machine. The spare capacity at 60 fps is about 7%,
  so other GPU load can still cause drops. The drops during the server build are
  not explained.
- The picture on the television was not captured or measured, and banding was
  tested on HDR10 ramps only, not through the Dolby Vision mapper.
- GNOME's own copy of each frame to the NVIDIA GPU remains.
