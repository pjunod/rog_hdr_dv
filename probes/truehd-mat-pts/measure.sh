#!/bin/sh
# Offline TrueHD/E-AC-3 start placement: compare mpv's audio start for
# passthrough with decoded audio of the same file. Usage: measure.sh MPV DIR
# DIR receives the generated controls. Needs ffmpeg with the truehd encoder.
set -eu
MPV=$1; D=$2; mkdir -p "$D"; cd "$D"
ffmpeg -v error -y -f lavfi -i testsrc2=size=320x180:rate=24 -t 4 -c:v libx264 -pix_fmt yuv420p v.mkv
ffmpeg -v error -y -f lavfi -i "sine=f=500:r=48000,aformat=channel_layouts=5.1" -t 4 -c:a truehd -strict -2 a.thd.mka
ffmpeg -v error -y -f lavfi -i "sine=f=500:r=48000" -ac 6 -t 4 -c:a eac3 -b:a 640k a.eac3.mka
for c in thd eac3; do for off in 0 0.005 0.0134 0.025; do
  f=av-$c-$off.mkv
  ffmpeg -v error -y -i v.mkv -itsoffset $off -i a.$c.mka -map 0:v -map 1:a -c copy $f
  for mode in passthrough decode; do
    spdif=truehd,eac3; [ $mode = decode ] && spdif=
    d=$("$MPV" --no-config --vo=null --ao=null --audio-spdif=$spdif --end=1 \
        --msg-level=all=no,cplayer=debug $f 2>&1 | sed -n 's/.*delaying audio start \([0-9.]*\) vs.*/\1/p' | head -1)
    echo "$c $off $mode ${d:-0}"
  done
done; done

# 44.1 kHz family: a MAT frame holds 24 units of 40 samples (21.77 ms).
ffmpeg -v error -y -f lavfi -i "sine=f=500:r=44100,aformat=channel_layouts=5.1" -t 4 -c:a truehd -strict -2 a441.thd.mka
for off in 0 0.0134; do
  f=av-thd441-$off.mkv
  ffmpeg -v error -y -i v.mkv -itsoffset $off -i a441.thd.mka -map 0:v -map 1:a -c copy $f
  for mode in passthrough decode; do
    spdif=truehd; [ $mode = decode ] && spdif=
    d=$("$MPV" --no-config --vo=null --ao=null --audio-spdif=$spdif --end=1 \
        --msg-level=all=no,cplayer=debug $f 2>&1 | sed -n 's/.*delaying audio start \([0-9.]*\) vs.*/\1/p' | head -1)
    echo "thd441 $off $mode ${d:-0}"
  done
done

# A backward timestamp jump of about 50 s inside one transport stream must
# still reach the player's timestamp-reset handling.
ffmpeg -v error -y -i v.mkv -i a.thd.mka -map 0:v -map 1:a -c:v copy -c:a copy -t 2 -output_ts_offset 50 j1.ts
ffmpeg -v error -y -i v.mkv -i a.thd.mka -map 0:v -map 1:a -c:v copy -c:a copy -t 2 j2.ts
cat j1.ts j2.ts > jump.ts
for mode in passthrough decode; do
  spdif=truehd; [ $mode = decode ] && spdif=
  n=$("$MPV" --no-config --vo=null --ao=null --audio-spdif=$spdif \
      --msg-level=all=warn jump.ts 2>&1 | grep -c 'Invalid audio PTS\|audio timestamp reset' || true)
  echo "jump $mode reset_warnings=$n"
done

# Several TrueHD units per Matroska block: mpv's parser leaves most units
# without a timestamp. Set GROUP_UNITS to a build of group_units.c to run.
if [ -n "${GROUP_UNITS:-}" ]; then
  ffmpeg -v error -y -f lavfi -i testsrc2=size=320x180:rate=24 -t 4 -c:v libx264 -g 12 -pix_fmt yuv420p vk.mkv
  ffmpeg -v error -y -i vk.mkv -itsoffset 0.0134 -i a.thd.mka -map 0:v -map 1:a -c copy avk.mkv
  for g in 1 5 7 30; do
    "$GROUP_UNITS" avk.mkv g$g.mkv $g 2>/dev/null
    for st in 0 1.3 2.1; do
      for mode in passthrough decode; do
        spdif=truehd; [ $mode = decode ] && spdif=
        d=$("$MPV" --no-config --vo=null --ao=null --hr-seek=no --start=$st --end=3.5 \
            --audio-spdif=$spdif --msg-level=all=no,cplayer=debug g$g.mkv 2>&1 |
            sed -n 's/.*delaying audio start \([0-9.]*\) vs. \([0-9.]*\).*/\1-\2/p' | head -1)
        echo "group$g start=$st $mode ${d:-no-delay}"
      done
    done
  done
fi

# A +60 ms container timestamp step at 1.0 s with continuous input_timing:
# both modes should start audio 60 ms later. Plain and 30-unit blocks. Set
# SHIFT_AUDIO to a build of shift_audio.c (and GROUP_UNITS) to run.
if [ -n "${SHIFT_AUDIO:-}" ] && [ -n "${GROUP_UNITS:-}" ]; then
  # Group first, then shift whole blocks: a block carries one timestamp.
  "$SHIFT_AUDIO" avk.mkv step.mkv 1.0 0.06 2>/dev/null
  "$GROUP_UNITS" avk.mkv g30step.mkv 30 2>/dev/null
  "$SHIFT_AUDIO" g30step.mkv step30.mkv 1.0 0.06 2>/dev/null
  for f in step step30; do
    for st in 1.3 2.1; do
      for mode in passthrough decode; do
        spdif=truehd; [ $mode = decode ] && spdif=
        d=$("$MPV" --no-config --vo=null --ao=null --hr-seek=no --start=$st --end=3.5 \
            --audio-spdif=$spdif --msg-level=all=no,cplayer=debug $f.mkv 2>&1 |
            sed -n 's/.*delaying audio start \([0-9.]*\) vs. \([0-9.]*\).*/\1-\2/p' | head -1)
        echo "$f start=$st $mode ${d:-no-delay}"
      done
    done
  done
fi
