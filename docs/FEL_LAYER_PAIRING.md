# Profile 7 FEL layer pairing in mpv

**December 18, 2026, updated December 22.** mpv's `filters/f_enhancement_pair.c` joins each decoded base-layer (BL) picture with its enhancement-layer (EL) picture before libplacebo composes them. The mpv-fel-system-dv series changes it in patch 0001: the raw RPU and the reconstruction state now come from the same EL picture. Patch 0027 makes it wait for a late EL picture. Patch 0028 makes it pair by picture instead of by timestamp. This page records how the filter pairs and what the regression test shows.

## How the filter pairs

The filter holds up to 8 decoded frames per layer. Each frame carries an identity of its coded picture, and only frames with the same identity are joined:

- **Both layers in one track** (the usual single-file case): the splitter marks both halves of an access unit with its position in the file. The value is the same whenever that part is read again. Sources without positions use a counter.
- **Each layer in its own track:** the layers share only the container's timestamps, so the stored timestamp is the identity. On a disc the clip is part of it, because clips can reuse timestamps. mpv's later corrections and guesses do not change it. A file that repeats a timestamp and also loses an EL picture can still give a wrong pair here.
- **Decoders:** FFmpeg's own HEVC decoder returns the identity with the frame. Decoders that wrap another library, such as `hevc_cuvid`, can attach the wrong packet's data. The filter does not trust them, so they show the BL alone. Pairing by timestamp could serve those decoders, so this is a loss for anyone who selects one. Video filters built on libavfilter keep the identity.

A BL picture is output alone when a later pair is already held, the EL stream has ended, or its picture cannot be identified. Otherwise it waits. Timestamps are used in one case only: when both queues are full of pictures without partners, the older one is given up. If EL packets stop, the demuxer ends that stream once its packet queue is full, so in forward play the wait ends after at most `demuxer-max-bytes` of reading. That can take long on a slow source, and it does not apply to reverse play. A separate EL track without any timestamps fills the queue before the first BL picture is given up, so it adds up to eight pictures of delay after each seek. The filter never refuses a stream.

A picture shown without its EL is reported. mpv warns once per seek, and the `enhancement-layer-missing` property gives the count for the file and the last reason (`skipped`, `ended` or `unidentified`).

A decoded frame without a timestamp rarely reaches the filter. With the default `correct-pts`, mpv's decoder wrapper gives it the previous timestamp plus 1/fps (25 fps when the stream gives none).

## Regression test

`tests/test_fel_pair_filter.py` compiles the filter exactly as the series builds it. It takes upstream mpv's file at the series base commit, applies the series' own hunks and requires the candidate digests. Identities are made with the series' own `demux/au_id.h`. The filter is built against minimal mpv declarations (`tests/fel_pair_filter/`). The test then runs it over thirty frame sequences whose picture identity is known. It counts exact pairs, wrong pairs (a BL composed with a different EL picture), BL pictures output alone and why, and EL pictures dropped. It requires zero wrong pairs. It also checks five things: every BL picture output alone says why, every paired BL picture carries the RPU of its own EL picture, every BL picture leaves once and in order, each queue stays within 8 frames, and nothing leaks. As in mpv, a frame wakes the filter only if the filter asked for one, so a filter that waits without asking never reaches the end and fails.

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

Exact pairs, wrong pairs and BL pictures output alone, before and after patch 0028:

| Sequence | Before | With patch 0028 |
|---|---|---|
| Two EL pictures carry each other's access-unit timestamps | 3 / **2** / 0 | 4 / 0 / 1 |
| No EL timestamps, one EL picture lost, guessed at mpv's 25 fps fallback | 1 / **3** / 2 | 5 / 0 / 1 |
| The same, guessed at a 24000/1001 fps stream rate | 1 / 0 / 5 | 5 / 0 / 1 |
| The file repeats a timestamp and one EL picture is lost | 3 / **1** / 1 | 4 / 0 / 1 |
| An EL picture without a BL picture carries a wrong, later timestamp | 0 / 0 / 8 | 8 / 0 / 0 |
| No EL timestamps, guessed at 25 fps | 4 / 0 / 2 | 6 / 0 / 0 |
| No EL timestamps, guessed at 24000/1001 fps | 1 / 0 / 5 | 6 / 0 / 0 |
| Separate tracks, one of them without timestamps (two sequences) | 2 / 0 / 1 | 0 / 0 / 3 |
| Separate tracks, eleven pictures, no EL timestamps | 8 / 0 / 3 | 0 / 0 / 11 |
| Separate tracks, one EL timestamp missing | 4 / 0 / 0 | 3 / 0 / 1 |
| Decoders return no identity, one EL picture lost | 3 / 0 / 1 | 0 / 0 / 4 |

The other sequences give the same counts with both. Every wrong pair came from two different pictures carrying equal timestamps. In the last four rows nothing identifies some pictures, so the filter no longer guesses and shows more BL pictures alone.

## On real titles

mpv 5.11, installed until December 22, loses enhancement pictures on real files. In runs of 8 seeks it showed a picture without its enhancement layer in 8 of 16 library titles, one picture each. Five followed a keyframe seek and two a precise seek. One came 0.2 s into plain playback, before the first seek. The separate runs from the start and to the end showed none.

The filter released a BL picture alone once 8 were waiting, although its EL picture was only late. That rule explains every loss. One source of lateness was the player: it gave a precise seek's target to the BL decoder only, which skipped non-reference pictures while the EL decoder decoded all of them. The logs do not show why the EL was late in the other cases. [Patch 0027](../patches/mpv-fel-system-dv/0027-wait-for-a-late-enhancement-frame.patch) removes that rule and sets the target on both decoders.

| Run | Without patch 0027 | With it |
|---|---|---|
| 16 titles, 8 seeks each: titles that showed a picture without EL | 8 | 0 |
| EL pictures decoded and discarded, all runs of those titles | 307 | 0 |
| Synthetic clip, EL decoder slowed by 60 ms a packet, independent decoder threads: pictures shown without EL, of 96 | 88 | 0 |

Of the 307, 295 belonged to BL pictures that were skipped before a seek target, so nothing was lost on screen. No run paired two different pictures. These runs predate patch 0028. The title rows compare 5.11 with 5.12 plus the patch; the synthetic row compares 5.12 with and without it. These runs used software decoding on a shared host, not the ROG. They ran untimed and without audio, so they do not show seek latency or audio sync. An EL decoder that stays too slow now delays the video, where the old filter fell back to BL pictures. `--framedrop=decoder`, which is not the default, still drops frames in the BL decoder only ([receipt](../evidence/mpv-fel-pairing-real-media-20261221.json)). The tools are in `probes/fel-pair-real`: `run_one.sh` plays a file with an unmodified mpv under a preload shim that records which packet each decoded picture came from, and `analyze.py` judges the run.

### Pairing by picture

[Patch 0028](../patches/mpv-fel-system-dv/0028-pair-enhancement-layers-by-picture.patch) was run on the same 16 titles in the same way. All 13,360 base packets had an identity, and none named two different pictures when checked against the content of the packets. No picture was shown without its EL and no EL picture was discarded.

A synthetic clip shows the difference in the real player. It loses eight EL pictures, and the next picture repeats the timestamp of the last lost one. mpv 5.11 joins that last BL picture with the wrong EL picture. With patch 0028 all eight are shown alone and the next picture pairs correctly.

These runs have the same limits as those above. Files with a separate EL track, and discs, were checked only with synthetic sequences of the filter ([receipt](../evidence/mpv-fel-picture-identity-20261222.json)).

### On the ROG

Four titles were decoded with both layers in hardware, on the Intel and the NVIDIA GPU, with frames copied back and no display. The patched player paired every picture. One minute of desktop playback with NVDEC and 45 skips also lost no picture and dropped no frame ([receipt](../evidence/mpv-fel-rog-check-20261222.json)).

The published `+rogdv5.13` is now installed there. It and 5.11 played the same clip on the laptop panel with NVDEC, null audio and the same 12 skips. Neither showed a picture without its EL or dropped a frame. After the four exact seeks 5.11 discarded 21 EL pictures and 5.13 none. Skips took about the same time ([receipt](../evidence/mpv-rogdv513-install-20261222.json)). So the missing-layer fault did not appear in these runs, nor in the four-title check above. That is too little to rule it out for 5.11 on the ROG: with software decoding it showed in 8 of 16 titles, one picture each. Nobody has judged picture or lip sync by eye and ear.

The tracking effort is E-9B11A1F45D in the agent effort registry.
