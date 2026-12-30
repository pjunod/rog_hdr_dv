#!/bin/sh
# Lifecycle phase (AC-4, design section 8): pause, resume, seek, fullscreen
# toggles, quit, SIGKILL and a mid-stream rate change, all fullscreen with the
# Plurx launcher's mpv arguments. About 9 minutes; needs nobody present.
# Run on the ROG as the session user, from the deployment directory (tools/,
# fixtures/, logs/, runs/), with the session unlocked and sudo -n usable.
# Exits 0 only when every run passed; transitions.py states the checks.
cd "$(dirname "$0")/.."
GAP=${GAP:-3}
RATES=${RATES:-"24000-1001 25 60"}
case $RATES in */*) echo "refusing to start: RATES must use N-D, not N/D (got: $RATES)"; exit 2 ;; esac
F=$PWD/fixtures/hdr10-standard
# make_fixtures.py fixtures/hdr10-rate-change --kind hdr10 --variant rate-change --seconds 60
CHANGE=$PWD/fixtures/hdr10-rate-change/cadence-hdr10-24000-1001-to-60000-1001-1920x1080-60s.mp4
CHANGE_AT=30.03     # 720 frames at 24000/1001, the fixture's first segment
P=/usr/lib/plurx-player/plurx_player/scripts/cinema.lua
V="--vo=gpu-next --gpu-api=vulkan --hwdec=auto-safe --target-colorspace-hint=yes"
RUN_ONE=${RUN_ONE:-tools/run-one.sh}

LABELS="change-fs-24000-1001 kill-fs-24000-1001"
for r in $RATES; do LABELS="$LABELS steps-fs-$r"; done
for l in $LABELS; do
  [ -e "runs/$l" ] && { echo "refusing to start: runs/$l exists"; exit 2; }
done
for r in 24000-1001 $RATES; do
  [ -e "$F/cadence-hdr10-$r-1920x1080-660s.mp4" ] || { echo "missing fixture for $r"; exit 2; }
done
[ -e "$CHANGE" ] || { echo "missing: $CHANGE"; exit 2; }
mkdir -p logs runs
sudo -n true || { echo "sudo -n is not usable"; exit 2; }

FAILED=0
run() { # LABEL SCENARIO SECONDS RATE FILE [JUDGE OPTIONS...]
  label=$1; scenario=$2; secs=$3; rate=$(echo "$4" | tr - /); file=$5; shift 5
  python3 tools/transitions.py drive "runs/.ipc-$label" "runs/.actions-$label.jsonl" "$scenario" \
    2> "logs/$label.drive" & driver=$!
  # shellcheck disable=SC2086
  MPV_IPC=1 EXPECT_VRR=1 sh "$RUN_ONE" "$label" "$secs" mpv --no-config --fs --no-terminal $V \
    --force-seekable=yes --ytdl=no --osc=no --script=$P "$file"
  wait $driver || echo "$label: the driver reported a failure (logs/$label.drive)"
  mv "runs/.actions-$label.jsonl" "runs/$label/actions.jsonl"
  if python3 tools/transitions.py judge "runs/$label" "$scenario" --rate "$rate" "$@" \
      > "runs/$label/transitions.json"; then echo "$label transitions=pass"
  else echo "$label transitions=FAIL"; FAILED=$((FAILED + 1)); fi
  sleep "$GAP"
}

for r in $RATES; do
  run "steps-fs-$r" steps 70 "$r" "$F/cadence-hdr10-$r-1920x1080-660s.mp4"
done
run kill-fs-24000-1001 kill 25 24000-1001 "$F/cadence-hdr10-24000-1001-1920x1080-660s.mp4"
run change-fs-24000-1001 rate-change 65 24000-1001 "$CHANGE" --change-at $CHANGE_AT --new-rate 60000/1001 --length 60
echo "WINDOW-TRANSITIONS-DONE failed=$FAILED"
[ "$FAILED" = 0 ]
