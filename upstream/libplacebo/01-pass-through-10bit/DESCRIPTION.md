# vulkan/swapchain: prefer 10-bit formats for pass-through surfaces

**Held: merged alone, this would degrade some mpv output.** On Wayland,
when mpv has colour information to send, it asks libplacebo for a pass-through
surface and describes the colours to the compositor itself. It accepts `--target-trc=linear` and `scrgb` there, and
it never sets `color_bits` for Vulkan. With this patch those two would get a
10-bit surface: linear light would band, and scRGB would lose everything below
0 and above 1. This was found by reading mpv `a3348ef215`, not by running it on
Wayland.

## Change

Pass-through currently scores 16-bit formats above 10-bit ones, so RGBA16F is
picked. This swaps the two scores, matching the HDR transfers.

## Why it matters

On a hybrid laptop (NVIDIA rendering, Intel compositing) at 3840x2160, mpv
dropped 8 to 15 frames in 7.5 s with RGBA16F and none with 10 bits. The 10-bit
runs hid RGBA16F with a preload filter. Later runs with this change in a
downstream library also dropped none. This port was not run there.

## What to settle first

Ask the maintainers, or change mpv first:

1. **mpv requests 16 bits for linear and scRGB.** `color_bits` is fixed when the
   swapchain is created, while `--target-trc` can change during playback.
2. **libplacebo lets the caller say what it will describe.** This needs new API,
   but keeps the choice in one place.
3. **mpv requests 10 bits for everything else.** This needs no libplacebo
   change, but has the same runtime limit as option 1.

## Tested

On `aaafef9d3f`, macOS with MoltenVK. The full suite passes, 17 of 17, with and
without the change. With the format list an NVIDIA driver offered mpv on the
laptop, only one case changes. macOS scoring prefers A2R10G10B10; on Linux the
10-bit choice is A2B10G10R10:

| Request | Before | After |
|---|---|---|
| Pass-through | RGBA16F | A2R10G10B10 |
| Pass-through, 8 alpha bits | RGBA16F | RGBA16F |
| HDR10, HLG, sRGB | A2R10G10B10 | A2R10G10B10 |
| scRGB, linear | RGBA16F | RGBA16F |

The scRGB and linear rows are requests made to libplacebo directly, not the
mpv Wayland case above.

## AI assistance

Prepared with Anthropic Claude Opus 5.6 through Claude Code. libplacebo
requires the exact model and tool here, and forbids AI co-author lines in
commits. Human review is pending.
