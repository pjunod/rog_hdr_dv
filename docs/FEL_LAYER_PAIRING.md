# Profile 7 FEL layer pairing in mpv

**December 18, 2026.** mpv's `filters/f_enhancement_pair.c` joins each decoded base-layer (BL) picture with its enhancement-layer (EL) picture before libplacebo composes them. The mpv-fel-system-dv series changes it in patch 0001: the raw RPU and the reconstruction state now come from the same EL picture. This page records how the filter pairs and what the regression test shows.

## How the filter pairs

The filter holds up to 8 decoded frames per layer. It joins the oldest BL picture with the oldest EL picture when their timestamps are within 1 µs, or when either has none. It drops an EL picture older than the oldest BL. It outputs a BL picture alone in three cases: the EL stream has ended, the oldest EL picture is newer, or 8 BL pictures are waiting after any EL has been seen. It never refuses a stream.

A decoded frame without a timestamp rarely reaches the filter. With the default `correct-pts`, mpv's decoder wrapper gives it the previous timestamp plus 1/fps (25 fps when the stream gives none).

## Regression test

`tests/test_fel_pair_filter.py` compiles the filter exactly as the series builds it. It takes upstream mpv's file at the series base commit, applies the series' own hunk and requires the candidate digest. The filter is built against minimal mpv declarations (`tests/fel_pair_filter/`). The test then runs it over eleven frame sequences whose picture identity is known. It counts exact pairs, wrong pairs (a BL composed with a different EL picture), BL pictures output alone and EL pictures dropped. It also checks that every paired BL picture carries the RPU of its own EL picture.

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
| No EL timestamps, one EL picture lost | 1 | **3** | 2 |
| No EL timestamps | 4 | 0 | 2 |
| EL ten pictures behind | 8 | 0 | 3 |
| Seven other sequences (aligned, late within the queue, lost picture, later EL start, seek, BL ends first, bursts) | — | 0 | 0 to 2 |

Every wrong pair comes from two different pictures carrying equal timestamps, either recorded or guessed. Ignoring an absent timestamp would remove none of them. The fix that the evidence points to is pairing by picture identity carried from the splitter and decoder.

That fix waits on a reproduction with real Profile 7 FEL media in a real mpv-fel-system-dv build on the ROG. Until then these are synthetic results. The tracking effort is E-9B11A1F45D in the agent effort registry. The same behaviour was first measured against the Cinema helper's pairing matrix (Cinema §5.5).
