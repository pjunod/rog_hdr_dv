#!/bin/sh
# Run on the ROG as the session user: one player run with a flip trace.
# usage: run-one.sh LABEL SECONDS PLAYER_ARGV...
# Optional environment:
#   MPV_IPC=1       append --input-ipc-server=runs/.ipc-LABEL to the player argv
#                   and sample the player counters into mpv-counters.jsonl
#   CAPTURE_ARGS    extra arguments for presentation_cadence.py capture,
#                   for example "--crc-crtc 152"
#   EXPECT_VRR=1    this is a fullscreen run: write validity.json, invalid when
#                   capture.json's vrr_samples never show VRR_ENABLED=1 on CRTC 152
# Every run also records a display lifecycle snapshot before the player and
# after it, and the compare verdict (before.json, after.json, lifecycle.json),
# and samples host load (PSI, loadavg, MemAvailable) into host-load.jsonl.
set -u
cd "$(dirname "$0")/.."
LABEL=$1; SECS=$2; shift 2
OUT=runs/$LABEL
mkdir -p runs
[ -e "$OUT" ] && { echo "exists: $OUT"; exit 2; }
export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-0
export DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus
CADENCE="python3 tools/presentation_cadence.py"
# sudo resets HOME, so name the session user's monitors.xml explicitly.
MONITORS=${MONITORS:-$HOME/.config/monitors.xml}
# capture creates OUT itself, so the first snapshot waits beside it.
sudo -n $CADENCE lifecycle snapshot runs/.before-$LABEL.json --monitors-xml "$MONITORS" > /dev/null 2>runs/.snapshot-$LABEL.err
# shellcheck disable=SC2086
sudo -n $CADENCE capture "$OUT" --seconds $((SECS + 6)) ${CAPTURE_ARGS:-} > /dev/null 2>runs/.capture-$LABEL.err &
CAP=$!
python3 tools/host_load.py sample runs/.load-$LABEL.jsonl --seconds $((SECS + 6)) > /dev/null 2>&1 &
LOAD=$!
sleep 2
SAMPLER=
if [ "${MPV_IPC:-0}" = 1 ]; then
  SOCK=runs/.ipc-$LABEL
  set -- "$@" --input-ipc-server="$SOCK"
  (
    n=0
    while [ ! -S "$SOCK" ] && [ $n -lt 150 ]; do sleep 0.1; n=$((n + 1)); done
    [ -S "$SOCK" ] && exec python3 tools/mpv_counters.py sample "$SOCK" runs/.counters-$LABEL.jsonl > /dev/null 2>&1
  ) &
  SAMPLER=$!
fi
START=$(date -u +%Y-%m-%dT%H:%M:%S)
WAYLAND_DEBUG=1 timeout -s INT $((SECS + 10)) "$@" > /dev/null 2> runs/.wl-$LABEL.log
RC=$?
[ -n "$SAMPLER" ] && wait $SAMPLER
rm -f "runs/.ipc-$LABEL"
wait $CAP
wait $LOAD
sudo -n $CADENCE lifecycle snapshot runs/.after-$LABEL.json --monitors-xml "$MONITORS" > /dev/null 2>>runs/.snapshot-$LABEL.err
sudo -n chown -R "$(id -u):$(id -g)" "$OUT" runs/.before-$LABEL.json runs/.after-$LABEL.json 2>/dev/null
mv runs/.wl-$LABEL.log "$OUT/wayland-debug.log"; mv runs/.capture-$LABEL.err "$OUT/capture.err"
mv runs/.before-$LABEL.json "$OUT/before.json" 2>/dev/null; mv runs/.after-$LABEL.json "$OUT/after.json" 2>/dev/null
cat runs/.snapshot-$LABEL.err >> "$OUT/capture.err"; rm -f runs/.snapshot-$LABEL.err
[ -n "$SAMPLER" ] && mv runs/.counters-$LABEL.jsonl "$OUT/mpv-counters.jsonl" 2>/dev/null
mv runs/.load-$LABEL.jsonl "$OUT/host-load.jsonl" 2>/dev/null
# Only failure reports count (any line here fails the lifecycle verdict):
# Mutter's "Page flip failed: drmModeAtomicCommit: ..." (docs/I915_VRR_FASTSET.md)
# and "Failed to post KMS update: ...", and the kernel's "flip_done timed out".
FLIP_ERRORS='Page flip failed|Failed to post KMS update|drmModeAtomicCommit|flip_done timed out'
journalctl --user -b --since "$START" -o short-monotonic --no-pager 2>/dev/null | grep -i -E "$FLIP_ERRORS" > "$OUT/journal-flip.txt"
journalctl -b --since "$START" --no-pager 2>/dev/null | grep -i -E "$FLIP_ERRORS" >> "$OUT/journal-flip.txt"
printf '{"label":"%s","seconds":%s,"player_rc":%s,"argv":"%s"}\n' "$LABEL" "$SECS" "$RC" "$*" > "$OUT/run.json"
LIFE=none
if [ -s "$OUT/before.json" ] && [ -s "$OUT/after.json" ]; then
  python3 tools/presentation_cadence.py lifecycle compare "$OUT/before.json" "$OUT/after.json" \
    --journal "$OUT/journal-flip.txt" > "$OUT/lifecycle.json" 2>/dev/null
  LIFE=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["verdict"])' "$OUT/lifecycle.json" 2>/dev/null || echo error)
fi
VALID=
if [ "${EXPECT_VRR:-0}" = 1 ]; then
  VALID=$(python3 - "$OUT" <<'PY'
import json, sys
out = sys.argv[1]
try:
    samples = json.load(open(out + "/capture.json")).get("vrr_samples", [])
except (OSError, ValueError):
    samples = []
on = any(str(c) == "152" and v == 1 for s in samples for c, v in s[1:])
doc = {"expect_vrr": True, "crtc": 152, "samples": len(samples), "valid": on}
if not on:
    doc["reason"] = "fullscreen run never showed VRR_ENABLED=1 on CRTC 152"
json.dump(doc, open(out + "/validity.json", "w"))
print("valid" if on else "INVALID")
PY
)
  VALID=" validity=$VALID"
fi
LOADCPU=$(python3 tools/host_load.py summarise "$OUT/host-load.jsonl" 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["cpu_some"]["max"])' 2>/dev/null) || LOADCPU=none
[ -n "$LOADCPU" ] || LOADCPU=none
FLIPS=$(grep -c intel_crtc_flip_done "$OUT/trace.txt" 2>/dev/null); DELIV=$(grep -c drm_vblank_event_delivered "$OUT/trace.txt" 2>/dev/null)
echo "$LABEL rc=$RC flip_done=${FLIPS:-0} delivered=${DELIV:-0} pageflip_errors=$(grep -c . "$OUT/journal-flip.txt") lifecycle=$LIFE$VALID load_cpu_some_max=$LOADCPU"
