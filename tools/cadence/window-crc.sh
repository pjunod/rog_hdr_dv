#!/bin/sh
# Owner-attended window, CRC phase: runs last, with the owner present. Run on
# the ROG as the session user, from the deployment directory (tools/,
# fixtures/, logs/, runs/) with sudo -n usable.
cd "$(dirname "$0")/.."
GAP=${GAP:-3}
RATES="24000-1001 24 25 30"
F=$PWD/fixtures/hdr10-standard
P=/usr/lib/plurx-player/plurx_player/scripts/cinema.lua
V="--vo=gpu-next --gpu-api=vulkan --hwdec=auto-safe --target-colorspace-hint=yes"
CRTC=152
RUN_ONE=${RUN_ONE:-tools/run-one.sh}
export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-0
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
CAL=runs/crc-calibration
SOCK=runs/.ipc-crc-calibration
FIX24=$F/cadence-hdr10-24-1920x1080-660s.mp4

LABELS="crc-sanity-24 crc-plurxargs-win-24000-1001"
for r in $RATES; do LABELS="$LABELS crc-plurxargs-fs-$r"; done
for l in $LABELS crc-calibration; do
  [ -e "runs/$l" ] && { echo "refusing to start: runs/$l exists"; exit 2; }
done
[ -e runs/crc-calibration.json ] && { echo "refusing to start: runs/crc-calibration.json exists"; exit 2; }
for r in $RATES; do
  [ -e "$F/cadence-hdr10-$r-1920x1080-660s.mp4" ] || { echo "missing fixture for $r"; exit 2; }
done
mkdir -p logs runs
sudo -n true || { echo "sudo -n is not usable"; exit 2; }

echo "CRC PHASE: the pipe CRC opens now and causes one screen blink (a full modeset on CRTC $CRTC)."
echo "Each capture closes the CRC when it exits."

# 1. Calibration: frame-step once through the 16-picture cycle, paused.
#    The fixture's frame 0 carries the once-per-second sync flash, so the
#    first stepped picture is the flash and pattern 0 is seen again at step 16.
mpv --no-config --fs --pause --no-terminal $V --ytdl=no --osc=no --cursor-autohide=always \
  --input-ipc-server="$SOCK" "$FIX24" > /dev/null 2>&1 &
MPV=$!
n=0; while [ ! -S "$SOCK" ] && [ $n -lt 150 ]; do sleep 0.1; n=$((n + 1)); done
[ -S "$SOCK" ] || { echo "mpv never opened $SOCK"; kill $MPV 2>/dev/null; exit 1; }
sleep 3     # first frame on screen before the CRC opens
sudo -n python3 tools/presentation_cadence.py capture "$CAL" --seconds 40 --crc-crtc $CRTC > /dev/null 2>runs/.capture-crc-calibration.err &
CAP=$!
sleep 3     # the modeset from opening the CRC settles
python3 - "$SOCK" <<'PY'
import socket, sys, time
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(sys.argv[1])
for _ in range(20):
    s.sendall(b'{"command":["frame-step"]}\n')
    time.sleep(1.5)
s.sendall(b'{"command":["quit"]}\n')
time.sleep(0.5)
PY
wait $MPV 2>/dev/null
wait $CAP
rm -f "$SOCK"
sudo -n chown -R "$(id -u):$(id -g)" "$CAL"
mv runs/.capture-crc-calibration.err "$CAL/capture.err"
if ! python3 tools/presentation_cadence.py calibrate "$CAL/trace.txt" --first-pattern 0 --flash-position 0 \
    > runs/crc-calibration.json; then
  echo "CRC calibration failed; not running the CRC runs"
  rm -f runs/crc-calibration.json.failed; mv runs/crc-calibration.json runs/crc-calibration.json.failed
  exit 1
fi
echo "calibration written: runs/crc-calibration.json"

run() { # LABEL SECONDS ARGV...   (CRC held open for the run; mpv counters sampled)
  label=$1
  CAPTURE_ARGS="--crc-crtc $CRTC"
  MPV_IPC=1
  case $label in *-fs-*) EXPECT_VRR=1 ;; *) EXPECT_VRR=0 ;; esac
  export CAPTURE_ARGS MPV_IPC EXPECT_VRR
  sh "$RUN_ONE" "$@"
  sleep $GAP
}

# 2. Sanity: a paused frame with the pointer hidden must give one CRC.
run crc-sanity-24 15 mpv --no-config --fs --pause --no-terminal $V --ytdl=no --osc=no \
  --cursor-autohide=always "$FIX24"
python3 - runs/crc-sanity-24 <<'PY'
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("pc", "tools/presentation_cadence.py")
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)
out = sys.argv[1]
with open(out + "/trace.txt", errors="replace") as handle:
    crcs = pc.parse_trace(handle)[2]
distinct = len({crc for _, _, crc in crcs})
doc = {"refreshes_with_crc": len(crcs), "distinct_crc": distinct, "expected": 1, "ok": distinct == 1}
json.dump(doc, open(out + "/crc-sanity.json", "w"))
print("crc-sanity:", json.dumps(doc))
if distinct != 1:
    print("WARNING: a paused frame did not give one CRC; the CRC runs below may not be trustworthy")
PY

# 3. CRC runs, 60 s each.
for r in $RATES; do
  run crc-plurxargs-fs-$r 60 mpv --no-config --fs --no-terminal $V --force-seekable=yes --ytdl=no \
    --osc=no --script=$P --length=60 "$F/cadence-hdr10-$r-1920x1080-660s.mp4"
done
run crc-plurxargs-win-24000-1001 60 mpv --no-config --geometry=1280x720 --no-terminal $V \
  --force-seekable=yes --ytdl=no --osc=no --script=$P --length=60 \
  "$F/cadence-hdr10-24000-1001-1920x1080-660s.mp4"
echo WINDOW-CRC-DONE
