# Profile 7 FEL layer pairing in mpv

**December 18, 2026, updated December 21.** mpv's `filters/f_enhancement_pair.c` joins each decoded base-layer (BL) picture with its enhancement-layer (EL) picture before libplacebo composes them. The mpv-fel-system-dv series changes it in patch 0001: the raw RPU and the reconstruction state now come from the same EL picture. Patch 0027 makes it wait for a late EL picture. This page records how the filter pairs and what the regression test shows.

## How the filter pairs

The filter holds up to 8 decoded frames per layer. It joins the oldest BL picture with the oldest EL picture when their timestamps are within 1 µs, or when either has none. It drops an EL picture older than the oldest BL. It outputs a BL picture alone in two cases: the EL stream has ended, or the oldest EL picture is newer. Otherwise it waits. If EL packets stop, the demuxer ends that stream once its packet queue is full, so in forward play the wait ends after at most `demuxer-max-bytes` of reading. That can take long on a slow source, and it does not apply to reverse play. It never refuses a stream.

A picture shown without its EL is reported. mpv warns once per seek, and the `enhancement-layer-missing` property gives the count for the file and the last reason (`skipped` or `ended`).

A decoded frame without a timestamp rarely reaches the filter. With the default `correct-pts`, mpv's decoder wrapper gives it the previous timestamp plus 1/fps (25 fps when the stream gives none).

## Regression test

`tests/test_fel_pair_filter.py` compiles the filter exactly as the series builds it. It takes upstream mpv's file at the series base commit, applies the series' own hunks and requires the candidate digests. The filter is built against minimal mpv declarations (`tests/fel_pair_filter/`). The test then runs it over fifteen frame sequences whose picture identity is known. It counts exact pairs, wrong pairs (a BL composed with a different EL picture), BL pictures output alone and why, and EL pictures dropped. It also checks five things: every BL picture output alone says why, every paired BL picture carries the RPU of its own EL picture, every BL picture leaves once and in order, each queue stays within 8 frames, and nothing leaks. As in mpv, a frame wakes the filter only if the filter asked for one, so a filter that waits without asking never reaches the end and fails.

The fast lane fetches the two upstream files and sets `MPV_ENHANCEMENT_PAIR_UPSTREAM`. To run it locally:

```sh
dir=$(mktemp -d)
for f in c h; do
  curl -fsSL -o "$dir/f_enhancement_pair.$f" \
    "https://raw.githubusercontent.com/mpv-player/mpv/b0841e8c4d156b8403dc1876c4cbd9011eb583f3/filters/f_enhancement_pair.$f"
done
MPV_ENHANCEMENT_PAIR_UPSTREAM=$dir PYTHONPATH=tests python3 -m unittest -v test_fel_pair_filter
```

## Current findings

| Sequence | Exact | Wrong | BL alone |
|---|---|---|---|
| Two EL pictures carry each other's access-unit timestamps | 3 | **2** | 0 |
| No EL timestamps, one EL picture lost, guessed at mpv's 25 fps fallback | 1 | **3** | 2 |
| No EL timestamps, guessed at 25 fps | 4 | 0 | 2 |
| The same two, guessed at a 24000/1001 fps stream rate | 1 | 0 | 5 |
| EL ten pictures behind | 11 | 0 | 0 |
| Base skips to a seek target while EL decodes everything | 10 | 0 | 0 |
| After a seek, both queues full and every EL picture stale | 8 | 0 | 0 |
| Seven other sequences (aligned, late within the queue, lost picture, later EL start, seek, BL ends first, bursts) | 3 to 8 | 0 | 0 to 2 |

Every wrong pair comes from two different pictures carrying equal timestamps. Recorded equal timestamps give wrong pairs at any frame rate. Guessed timestamps give wrong pairs only when a guess lands on another picture's time; otherwise they give BL pictures alone. These synthetic slot times are 40, 30 and 50 ms in turn, so the guessed rows depend on that choice and on the frame rate. With mpv's default `correct-pts`, the filter's own absent-timestamp branch never fires in these runs. The fix that the evidence points to is pairing by picture identity carried from the splitter and decoder.

That change is not made yet and is the next step; patch 0027 below still pairs by timestamp. No wrong pair has been seen on real media. In a single-track file mpv copies the base packet's timestamp onto the EL packet split from it. Equal timestamps then mean the same picture unless the file repeats a timestamp and an EL picture is also lost. Files with a separate EL track are not covered by that argument or by the runs below.

## On real titles

The installed mpv package (5.11) loses enhancement pictures on real files. In runs of 8 seeks it showed a picture without its enhancement layer in 8 of 16 library titles, one picture each. Five followed a keyframe seek and two a precise seek. One came 0.2 s into plain playback, before the first seek. The separate runs from the start and to the end showed none.

The filter released a BL picture alone once 8 were waiting, although its EL picture was only late. That rule explains every loss. One source of lateness was the player: it gave a precise seek's target to the BL decoder only, which skipped non-reference pictures while the EL decoder decoded all of them. The logs do not show why the EL was late in the other cases. [Patch 0027](../patches/mpv-fel-system-dv/0027-wait-for-a-late-enhancement-frame.patch) removes that rule and sets the target on both decoders.

| Run | Without patch 0027 | With it |
|---|---|---|
| 16 titles, 8 seeks each: titles that showed a picture without EL | 8 | 0 |
| EL pictures decoded and discarded, all runs of those titles | 307 | 0 |
| Synthetic clip, EL decoder slowed by 60 ms a packet, independent decoder threads: pictures shown without EL, of 96 | 88 | 0 |

Of the 307, 295 belonged to BL pictures that were skipped before a seek target, so nothing was lost on screen. No run paired two different pictures. The title rows compare 5.11 with 5.12 plus the patch; the synthetic row compares 5.12 with and without it. These runs used software decoding on a shared host, not the ROG. They ran untimed and without audio, so they do not show seek latency or audio sync. An EL decoder that stays too slow now delays the video, where the old filter fell back to BL pictures. `--framedrop=decoder`, which is not the default, still drops frames in the BL decoder only ([receipt](../evidence/mpv-fel-pairing-real-media-20261221.json)). The tools are in `probes/fel-pair-real`: `run_one.sh` plays a file with an unmodified mpv under a preload shim that records which packet each decoded picture came from, and `analyze.py` judges the run.

The tracking effort is E-9B11A1F45D in the agent effort registry.
