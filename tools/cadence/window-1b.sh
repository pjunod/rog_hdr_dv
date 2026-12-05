#!/bin/sh
# Flip-trace phase: every player, 24000-1001/24/25/30 fps (override with RATES), fullscreen and
# windowed, 45 s each. It can run unattended with the session unlocked; only
# h3-pointer-fs-24 needs a person moving the pointer and runs with ATTENDED=1.
# Run on the ROG as the session user, from the deployment directory
# (tools/, fixtures/, logs/, runs/) with sudo -n usable.
# After the H3 runs, fullscreen-only discriminators h7-wlshm-fs-R and
# h7-dmabuf-fs-R (mpv wlshm and dmabuf-wayland outputs) separate compositor,
# client-GPU and evasion causes of arm jitter in the trace.
# The CRC phase is window-crc.sh and runs after this one.
cd "$(dirname "$0")/.."
SECS=45
GAP=${GAP:-3}
RATES=${RATES:-"24000-1001 24 25 30"}
F=$PWD/fixtures/hdr10-standard
P=/usr/lib/plurx-player/plurx_player/scripts/cinema.lua
V="--vo=gpu-next --gpu-api=vulkan --hwdec=auto-safe --target-colorspace-hint=yes"
WEBKIT=/usr/lib/x86_64-linux-gnu/webkitgtk-6.0/MiniBrowser
RUN_ONE=${RUN_ONE:-tools/run-one.sh}
CADENCE="python3 tools/presentation_cadence.py"
export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-0
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus

LABELS=""
for r in $RATES; do
  for m in fs win; do
    for p in plurxargs gtkvideo showtime webkit; do LABELS="$LABELS $p-$m-$r"; done
  done
done
H7=""
for r in $RATES; do H7="$H7 h7-wlshm-fs-$r h7-dmabuf-fs-$r"; done
LABELS="h3-osd-fs-24$H7$LABELS"
[ "${ATTENDED:-0}" = 1 ] && LABELS="h3-osd-fs-24 h3-pointer-fs-24${LABELS#h3-osd-fs-24}"
N=0; for l in $LABELS; do N=$((N + 1)); done
echo "window-1b: $N runs of ${SECS} s, ETA about $(( N * (SECS + 15) / 60 )) min"

# Refuse before touching anything if any output already exists.
for l in $LABELS; do
  [ -e "runs/$l" ] && { echo "refusing to start: runs/$l exists"; exit 2; }
done
for f in logs/window-1b-start.json logs/window-1b-end.json logs/window-1b-lifecycle.json; do
  [ -e "$f" ] && { echo "refusing to start: $f exists"; exit 2; }
done
for r in $RATES; do
  for f in "$F/cadence-hdr10-$r-1920x1080-660s.mp4" "fixtures/page-$r.html"; do
    [ -e "$f" ] || { echo "missing: $f (pages come from tools/make_webkit_page.py fixtures)"; exit 2; }
  done
done
mkdir -p logs runs
sudo -n true || { echo "sudo -n is not usable"; exit 2; }

snapshot() {
  sudo -n $CADENCE lifecycle snapshot "$1" --monitors-xml "$HOME/.config/monitors.xml" > /dev/null && sudo -n chown "$(id -u):$(id -g)" "$1"
}
snapshot logs/window-1b-start.json || echo "warning: the starting snapshot failed"

run() { # LABEL ARGV...  (mpv runs sample counters; fullscreen runs check VRR engaged)
  label=$1
  case $label in plurxargs-*|h3-*|h7-*) MPV_IPC=1 ;; *) MPV_IPC=0 ;; esac
  case $label in *-fs-*) EXPECT_VRR=1 ;; *) EXPECT_VRR=0 ;; esac
  export MPV_IPC EXPECT_VRR
  sh "$RUN_ONE" "$@"
  sleep $GAP
}

plurx() { # LABEL MODE RATE [EXTRA mpv options...]
  label=$1; mode=$2; r=$3; shift 3
  g=$([ "$mode" = fs ] && echo --fs || echo --geometry=1280x720)
  run "$label" $SECS mpv --no-config $g --no-terminal $V --force-seekable=yes --ytdl=no --osc=no \
    --script=$P --length=$SECS "$@" "$F/cadence-hdr10-$r-1920x1080-660s.mp4"
}

# H3: do the on-screen display or the pointer cause extra flips?
plurx h3-osd-fs-24 fs 24 --osd-level=3 '--osd-msg3=cadence ${playback-time} ${estimated-vf-fps} ${avsync}'
if [ "${ATTENDED:-0}" = 1 ]; then
  echo "H3 POINTER RUN (h3-pointer-fs-24): owner, move the pointer continuously for the whole next ${SECS} s"
  plurx h3-pointer-fs-24 fs 24
else
  echo "skipped h3-pointer-fs-24: needs a person to move the pointer (set ATTENDED=1)"
fi

for r in $RATES; do
  f=$F/cadence-hdr10-$r-1920x1080-660s.mp4
  run h7-wlshm-fs-$r $SECS mpv --no-config --fs --no-terminal --vo=wlshm --hwdec=no --length=$SECS "$f"
  run h7-dmabuf-fs-$r $SECS mpv --no-config --fs --no-terminal --vo=dmabuf-wayland --hwdec=vaapi --length=$SECS "$f"
done

for r in $RATES; do
  f=$F/cadence-hdr10-$r-1920x1080-660s.mp4
  page=file://$PWD/fixtures/page-$r.html
  for m in fs win; do
    plurx plurxargs-$m-$r $m $r
    if [ $m = fs ]; then fsflag=--fullscreen; wkflag=--full-screen; else fsflag=; wkflag=; fi
    # shellcheck disable=SC2086
    run gtkvideo-$m-$r $SECS python3 tools/gtk_video_window.py "$f" $SECS $fsflag
    if [ $m = fs ]; then
      # batch 2: the call returned () but the run exited rc=1 and VRR never engaged;
      # the call is kept, retried until Showtime's window is on the bus. The
      # validity check after the run decides whether fullscreen took effect.
      (
        n=0
        while [ $n -lt 25 ]; do
          sleep 1; n=$((n + 1))
          gdbus call --session --dest org.gnome.Showtime --object-path /org/gnome/Showtime/window/1 \
            --method org.gtk.Actions.Activate toggle-fullscreen "[]" "{}" > logs/showtime-fs-$r.dbus 2>&1 && break
        done
      ) &
    fi
    run showtime-$m-$r $SECS showtime "$f"
    # shellcheck disable=SC2086
    run webkit-$m-$r $SECS $WEBKIT $wkflag --autoplay-policy=allow "$page"
  done
done

snapshot logs/window-1b-end.json || echo "warning: the ending snapshot failed"
python3 tools/presentation_cadence.py lifecycle compare logs/window-1b-start.json logs/window-1b-end.json \
  > logs/window-1b-lifecycle.json
echo "window-1b whole-window lifecycle: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["verdict"])' logs/window-1b-lifecycle.json 2>/dev/null || echo error)"
echo "invalid fullscreen runs: $(grep -l '"valid": false' runs/*/validity.json 2>/dev/null | wc -l)"
echo WINDOW-1B-DONE
