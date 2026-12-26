# libplacebo submissions

Upstream: <https://code.videolan.org/videolan/libplacebo> (merge requests into
`master`). Base: `aaafef9d3f42daadb89511a04a83f6355443abae`
(December 21, 2026). Nothing here has been submitted.

| NN | Inventory | Change | Helper status | Remaining |
|---|---|---|---|---|
| [01](01-pass-through-10bit/DESCRIPTION.md) | LP-4 | Prefer 10-bit formats on pass-through surfaces | hold | Settle how mpv's linear and scRGB output keeps 16 bits |

```bash
./submit.sh 01 --dry-run   # Applies the patch to current master; sends nothing.
```

A real submission is refused while the unit is on hold. It will also need a
VideoLAN GitLab account that may fork, and a token with `api` and
`write_repository` in `~/.config/upstream/code.videolan.org.token` (mode 600).

libplacebo's `CONTRIBUTING.md` requires that a human authors every commit and
answers for the code, and that AI use is disclosed with the exact model and
tool. It also says agents must never pretend to be human, so discuss this with
the maintainers yourself.

## Evidence

[Receipt](../../evidence/upstream-small-ports-20261226.json). No Linux build of
`master`, NVIDIA run or Wayland session was made with this port.
