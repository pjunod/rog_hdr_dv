# ad_spdif: carry 44.1 kHz-family TrueHD at 176.4 kHz

**Do not open this as a pull request while
[mpv #18892](https://github.com/mpv-player/mpv/pull/18892) is open.** That pull
request, by ThatDevopsGuy, already contains the same rate selection in its own
commit. It also falls back to the major-sync rate bits when probing fails,
which this patch does not. Send this only if #18892 is closed or drops that
commit.

## Change

A MAT frame holds 24 TrueHD access units in 3840 carrier frames. It lasts
20 ms for 48 kHz-family content and 21.77 ms for 44.1 kHz-family content.
mpv opens every TrueHD stream at 192 kHz, so 44.1 kHz-family audio is sent
faster than it should play. This selects 176.4 kHz when the parsed rate is a
multiple of 44.1 kHz.

## Tested

On `a3348ef215`, macOS, Homebrew FFmpeg. The full Meson suite passes, 42 of 42,
with and without the change. Generated TrueHD files played with
`--ao=null --audio-spdif=truehd` opened the output at:

| Content rate | Before | After |
|---|---|---|
| 44.1, 88.2, 176.4 kHz | 192 kHz | 176.4 kHz |
| 48, 96, 192 kHz | 192 kHz | 192 kHz |

Not tested: a real HDMI receiver at 176.4 kHz. A receiver that refuses that
rate must fall back to PCM; that path was not exercised here.

## A comment you could make on #18892 instead

Write it in your own words. The facts above are the useful part: an
independent patch reached the same condition, and the output rate before the
change was measured as wrong for all three 44.1 kHz-family rates. #18892 itself
was read, not built or run.

## AI assistance

Prepared with Anthropic Claude Opus 5.5 and Claude Opus 5.6 through Claude
Code. mpv requires this disclosure in the pull request or comment, and forbids
it in commit messages. Human review is pending.
