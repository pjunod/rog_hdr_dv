# GStreamer submissions

Upstream: <https://gitlab.freedesktop.org/gstreamer/gstreamer> (merge requests
into `main`). Base: `3e29c9a77650d5d1b860d5538aa9d41883f9f258`
(December 24, 2026). Nothing here has been submitted.

| NN | Inventory | Change | Helper status | Remaining |
|---|---|---|---|---|
| [01](01-h265parse-profile-query/DESCRIPTION.md) | GST-17 | h265parse: stop querying downstream for repeated, unchanged parameter sets when it takes the stream's own profile | hold | Your review, and a description in your own words |

## Before sending unit 01

1. Read the [patch](01-h265parse-profile-query/0001-h265parse-Compare-the-profile-without-upstream-s-cod.patch)
   and its test until you can explain both.
2. Rewrite the description, the commit message and the new code comments in your
   own words. An assistant wrote all three. GStreamer's
   [contribution guide](https://gstreamer.freedesktop.org/documentation/contribute/index.html)
   asks for your own thoughts, not LLM output verbatim.
3. Change `hold` to `ready` in `units.tsv`, then run
   `python3 scripts/check_upstream.py --write-checksums` from the repository root.
4. Preview, then send:

```bash
./submit.sh 01 --dry-run   # Applies the patch to current main; sends nothing.
./submit.sh 01             # Forks if needed, pushes and opens the merge request.
```

You need a **verified** freedesktop GitLab account that may fork, and a token
with `api` and `write_repository` in
`~/.config/upstream/gitlab.freedesktop.org.token` (mode 600).

GStreamer refuses `Signed-off-by` lines, so this kit sets `SIGNOFF=no` and the
helper adds none. A real submission stops if `main` has moved past the base
above; rebuild and retest there first.

## Evidence

[Receipt](../../evidence/upstream-small-ports-20261226.json). Only
gst-plugins-bad's parser and its dependencies were enabled, on macOS. In that
build 12 other gst-plugins-bad tests fail with and without the patch. GStreamer
CI, `gst-indent` and a Linux build of `main` were not run.
