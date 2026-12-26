# h265parse: Compare the profile without upstream's codec_data

**Notes for the contributor, not text to paste.** GStreamer asks people not to
share LLM output verbatim. Replace everything below the title with your own
description before submitting.

## What goes wrong

For packetized input, `ensure_caps_profile()` compares candidate caps that
still hold upstream's `codec_data` with the source pad's caps, which hold the
one rebuilt from the parameter sets. They differ whenever upstream's contains
anything else, such as the SEI that x265 writes. The comparison then always
fails, so each repeated parameter set queries the whole downstream chain, even
though the profile did not change.

In WebKitGTK that query took about 0.15 s. Files with parameter sets in every
access unit showed one frame and then froze.

## What changes

The comparison uses a copy of the caps without `codec_data`. The caps sent
downstream are unchanged.

## Tested

On `3e29c9a776`, macOS. The new test repeats unchanged parameter sets ten times
and counts downstream caps queries after the first two pictures. Unpatched
code makes 16; patched code makes none. The h264parse, h265parse, h266parse
and h265parser suites pass.

The WebKitGTK playback result comes from a patched Ubuntu 1.28.6 package on a
headless compositor, not from this `main` build.

## Likely review questions

If downstream takes only a compatible profile, such as `main-10` for a `main`
stream, the profiles still differ and each parameter set still queries. That
was already so and the patch does not change it. Found by reading, not tested.

`h264parse` has the same comparison in its own `ensure_caps_profile()`. It was
read, not reproduced or changed. Expect to be asked whether to fix both.

## AI assistance

Prepared with Anthropic Claude Opus 5.6 through Claude Code. The contribution
guide states no disclosure rule; say so anyway. Human review is pending.
