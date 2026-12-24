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
# Overrides: SECS (default 45) for every run; FS_SECS (default SECS) for the
# fullscreen project-player runs (plurxargs, gtkvideo, showtime, webkit fs);
# H7_VOS (default "wlshm dmabuf") selects the h7 discriminators that run.
# Pages load from serve_fixtures.py on 127.0.0.1:PORT (default 18973).
# RATES are N or N-D (24000-1001); a "/" is refused.
cd "$(dirname "$0")/.."
SECS=${SECS:-45}
FS_SECS=${FS_SECS:-$SECS}
GAP=${GAP:-3}
RATES=${RATES:-"24000-1001 24 25 30"}
H7_VOS=${H7_VOS:-"wlshm dmabuf"}
# WEBKIT_CELLS (default: every rate, fs and win) limits the default WebKit cells;
# WEBKIT_SW_RATES (default none) adds h7-webkitsw-fs-R diagnostics with software decoding.
WEBKIT_CELLS=${WEBKIT_CELLS:-$(for r in $RATES; do echo "fs-$r win-$r"; done)}
WEBKIT_SW_RATES=${WEBKIT_SW_RATES:-}
listed() { case " $(echo $2) " in *" $1 "*) return 0 ;; esac; return 1; }
case $RATES in */*) echo "refusing to start: RATES must use N-D, not N/D (got: $RATES)"; exit 2 ;; esac
for vo in $H7_VOS; do
  case $vo in wlshm|dmabuf) ;; *) echo "refusing to start: unknown H7_VOS entry: $vo"; exit 2 ;; esac
done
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
    for p in plurxargs gtkvideo showtime; do LABELS="$LABELS $p-$m-$r"; done
    listed "$m-$r" "$WEBKIT_CELLS" && LABELS="$LABELS webkit-$m-$r"
  done
done
H7=""
for r in $RATES; do for vo in $H7_VOS; do H7="$H7 h7-$vo-fs-$r"; done; done
for r in $WEBKIT_SW_RATES; do H7="$H7 h7-webkitsw-fs-$r"; done
LABELS="h3-osd-fs-24$H7$LABELS"
[ "${ATTENDED:-0}" = 1 ] && LABELS="h3-osd-fs-24 h3-pointer-fs-24${LABELS#h3-osd-fs-24}"
N=0; for l in $LABELS; do N=$((N + 1)); done
LONGEST=$(( FS_SECS > SECS ? FS_SECS : SECS ))
echo "window-1b: $N runs of ${SECS} s (fullscreen players ${FS_SECS} s), ETA at most about $(( N * (LONGEST + 15) / 60 )) min"

# Refuse before touching anything if any output already exists.
PREFLIGHT=logs/window-1b-preflight
for f in "$PREFLIGHT" runs/preflight-fs-24 "$PREFLIGHT-showtime" runs/preflight-showtime-fs-24; do
  [ -e "$f" ] && { echo "refusing to start: $f exists"; exit 2; }
done
for l in $LABELS; do
  [ -e "runs/$l" ] && { echo "refusing to start: runs/$l exists"; exit 2; }
done
for f in logs/window-1b-start.json logs/window-1b-end.json logs/window-1b-lifecycle.json; do
  [ -e "$f" ] && { echo "refusing to start: $f exists"; exit 2; }
done
[ -e "$F/cadence-hdr10-24-1920x1080-660s.mp4" ] || { echo "missing: the 24 fps fixture"; exit 2; }
for r in $RATES; do
  for f in "$F/cadence-hdr10-$r-1920x1080-660s.mp4" "fixtures/page-$r.html"; do
    [ -e "$f" ] || { echo "missing: $f (pages come from tools/make_webkit_page.py fixtures)"; exit 2; }
  done
done
# GTK requests no presentation feedback for Showtime's offloaded video, so its
# cells add it (tools/feedback_shim.c, measurement only).
SHIM=$PWD/tools/feedback_shim.so
[ -e "$SHIM" ] || { echo "missing: $SHIM (build tools/feedback_shim.c as its header says)"; exit 2; }
mkdir -p logs runs
sudo -n true || { echo "sudo -n is not usable"; exit 2; }

snapshot() {
  sudo -n $CADENCE lifecycle snapshot "$1" --monitors-xml "$HOME/.config/monitors.xml" > /dev/null && sudo -n chown "$(id -u):$(id -g)" "$1"
}
# WebKit's media sandbox cannot read file:// videos under the home directory.
PORT=${PORT:-18973}
python3 tools/serve_fixtures.py "$PWD/fixtures" "$PORT" & SERVER=$!
trap 'kill "$SERVER" 2>/dev/null' EXIT
trap 'exit 130' INT; trap 'exit 143' TERM    # dash runs no EXIT trap on a signal
sleep 1
kill -0 "$SERVER" 2>/dev/null || { echo "refusing to start: the fixture server exited (is port $PORT in use?)"; exit 2; }
python3 -c 'import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=5)' "http://127.0.0.1:$PORT/page-${RATES%% *}.html" \
  || { echo "refusing to start: the fixture server does not answer"; exit 2; }
snapshot logs/window-1b-start.json || echo "warning: the starting snapshot failed"

run() { # LABEL ARGV...  (mpv runs sample counters; fullscreen runs check VRR engaged)
  label=$1
  case $label in h7-webkitsw-*) MPV_IPC=0 ;; plurxargs-*|h3-*|h7-*) MPV_IPC=1 ;; *) MPV_IPC=0 ;; esac
  case $label in *-fs-*) EXPECT_VRR=1 ;; *) EXPECT_VRR=0 ;; esac
  export MPV_IPC EXPECT_VRR
  sh "$RUN_ONE" "$@"
  sleep $GAP
}

PLURX_SECS=
plurx() { # LABEL MODE RATE [EXTRA mpv options...]  (PLURX_SECS, when set, overrides SECS)
  label=$1; mode=$2; r=$3; shift 3
  ps=${PLURX_SECS:-$SECS}
  g=$([ "$mode" = fs ] && echo --fs || echo --geometry=1280x720)
  run "$label" $ps mpv --no-config $g --no-terminal $V --force-seekable=yes --ytdl=no --osc=no \
    --script=$P --length=$ps "$@" "$F/cadence-hdr10-$r-1920x1080-660s.mp4"
}

showtime() { # LABEL MODE RATE SECONDS
  if [ "$2" = fs ]; then
    # batch 2: the call returned () but the run exited rc=1 and VRR never engaged;
    # the call is kept, retried until Showtime's window is on the bus. The
    # validity check after the run decides whether fullscreen took effect.
    (
      n=0
      while [ $n -lt 25 ]; do
        sleep 1; n=$((n + 1))
        # Calling a name nobody owns makes D-Bus start a second, windowless
        # Showtime, and the measured one then exits as "already running".
        gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
          --method org.freedesktop.DBus.NameHasOwner org.gnome.Showtime 2>/dev/null | grep -q true || continue
        gdbus call --session --dest org.gnome.Showtime --object-path /org/gnome/Showtime/window/1 \
          --method org.gtk.Actions.Activate toggle-fullscreen "[]" "{}" > logs/$1.dbus 2>&1 && break
      done
    ) &
  fi
  run "$1" "$4" env LD_PRELOAD="$SHIM" showtime "$F/cadence-hdr10-$3-1920x1080-660s.mp4"
}

# Preflight: a pass is worth its 1.6 hours only if fullscreen playback engages
# VRR on the panel. One short run proves it before the first measured cell; it
# is not a matrix cell and stays out of runs/.
F24=$F/cadence-hdr10-24-1920x1080-660s.mp4
run preflight-fs-24 10 mpv --no-config --fs --no-terminal --vo=dmabuf-wayland --hwdec=vaapi --length=10 "$F24"
mv runs/preflight-fs-24 "$PREFLIGHT"
refuse() { echo "refusing to start the matrix: $1 (see $PREFLIGHT)"; exit 3; }
PRE=$(python3 -c 'import json,sys
d = sys.argv[1]
print(json.load(open(d + "/run.json"))["player_rc"], json.load(open(d + "/lifecycle.json"))["verdict"])' "$PREFLIGHT" 2>/dev/null)
case $PRE in
  "0 pass") ;;
  "0 "*) refuse "the preflight changed the display state or logged a page-flip error" ;;
  *) refuse "the preflight player or its capture failed" ;;
esac
python3 tools/presentation_cadence.py validity "$PREFLIGHT/capture.json" --min-on-seconds 7 \
  || refuse "the preflight did not keep VRR on"

# The added feedback must report real page flips on this panel and compositor.
PREFLIGHT=$PREFLIGHT-showtime
showtime preflight-showtime-fs-24 fs 24 15
mv runs/preflight-showtime-fs-24 "$PREFLIGHT"
python3 tools/parse_wayland_debug.py "$PREFLIGHT/wayland-debug.log" --rate 24 --subsurface --match-flips "$PREFLIGHT/trace.txt" \
  > "$PREFLIGHT/flip-match.json" || refuse "Showtime's added presentation feedback does not match the page flips"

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
  for vo in $H7_VOS; do
    case $vo in
      wlshm) run h7-wlshm-fs-$r $SECS mpv --no-config --fs --no-terminal --vo=wlshm --hwdec=no --length=$SECS "$f" ;;
      dmabuf) run h7-dmabuf-fs-$r $SECS mpv --no-config --fs --no-terminal --vo=dmabuf-wayland --hwdec=vaapi --length=$SECS "$f" ;;
    esac
  done
done

for r in $WEBKIT_SW_RATES; do
  run h7-webkitsw-fs-$r $SECS env WEBKIT_GST_ENABLE_HW=0 GST_PLUGIN_FEATURE_RANK=vah265dec:NONE,vah265lpdec:NONE,nvh265dec:NONE \
    $WEBKIT --full-screen --autoplay-policy=allow "http://127.0.0.1:$PORT/page-$r.html"
done

for r in $RATES; do
  f=$F/cadence-hdr10-$r-1920x1080-660s.mp4
  page=http://127.0.0.1:$PORT/page-$r.html
  for m in fs win; do
    if [ $m = fs ]; then s=$FS_SECS; else s=$SECS; fi
    PLURX_SECS=$s; plurx plurxargs-$m-$r $m $r
    if [ $m = fs ]; then fsflag=--fullscreen; wkflag=--full-screen; else fsflag=; wkflag=; fi
    # shellcheck disable=SC2086
    run gtkvideo-$m-$r $s python3 tools/gtk_video_window.py "$f" $s $fsflag
    showtime showtime-$m-$r $m $r $s
    # shellcheck disable=SC2086
    listed "$m-$r" "$WEBKIT_CELLS" && run webkit-$m-$r $s $WEBKIT $wkflag --autoplay-policy=allow "$page"
  done
done

snapshot logs/window-1b-end.json || echo "warning: the ending snapshot failed"
python3 tools/presentation_cadence.py lifecycle compare logs/window-1b-start.json logs/window-1b-end.json \
  > logs/window-1b-lifecycle.json
echo "window-1b whole-window lifecycle: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["verdict"])' logs/window-1b-lifecycle.json 2>/dev/null || echo error)"
echo "invalid fullscreen runs: $(grep -l '"valid": false' runs/*/validity.json 2>/dev/null | wc -l)"
echo WINDOW-1B-DONE
