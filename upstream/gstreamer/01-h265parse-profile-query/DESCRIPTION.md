# h265parse: Compare the profile without upstream's codec_data

**Notes for the contributor, not text to paste.** GStreamer asks people not to
share LLM output verbatim. Replace everything below the title with your own
description before submitting.

## What goes wrong

For packetized input, `ensure_caps_profile()` compares candidate caps that
still hold upstream's `codec_data` with the source pad's caps, which hold the
one rebuilt from the parameter sets. Unless the two are byte-identical, the
comparison always fails. Then every access unit with parameter sets queries the
whole downstream chain, even though the profile did not change. An SEI in
upstream's `codec_data` is enough to cause it.

In WebKitGTK that query took 0.15 s or more. Files with parameter sets in every
access unit showed one frame and then froze.

## What changes

- The comparison uses a copy of the caps without `codec_data`.
- After a reconfigure event, the next parameter sets query downstream again.
  The unwanted queries used to notice, by accident, when downstream changed
  which profiles it accepts. Without this part the patch would lose that.
  Byte-stream output, which never had the unwanted queries, now notices too,
  at the cost of one query per reconfigure where `main` made none.

## Tested

On `68789e4df6`, macOS. Two new tests use a `codec_data` that differs from the
rebuilt one only by an SEI. They check that:

1. eight more pictures with unchanged parameter sets cause no caps query;
2. when downstream then accepts only `main-10`, the parser queries and switches.

| Tree | hev1 output | byte-stream output |
|---|---|---|
| Unpatched | fails at 1, with 8 queries | fails at 2 |
| `codec_data` left out, no reconfigure check | fails at 2 | fails at 2 |
| Patched | passes | passes |

The h264parse, h265parse, h266parse and h265parser suites pass.

The WebKitGTK playback result comes from a patched Ubuntu 1.28.6 package on a
headless compositor, not from this `main` build. That package lacks the
reconfigure check.

## Likely review questions

If downstream takes only a compatible profile, such as `main-10` for a `main`
stream, the profiles still differ and each access unit with parameter sets
still queries. That happens with and without the patch.

`h264parse` has the same comparison in its own `ensure_caps_profile()`. It was
read, not reproduced or changed. Expect to be asked whether to fix both.

Open merge request 6293 also touches h265parse's reconfigure handling. It
does not change this comparison, but the two may need to be reconciled.

## AI assistance

Prepared with Anthropic Claude Opus 5.6 and reviewed with Claude Fable, through
Claude Code. The contribution guide states no disclosure rule; say so anyway.
Human review is pending.
