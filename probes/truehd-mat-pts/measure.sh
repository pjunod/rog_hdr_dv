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
