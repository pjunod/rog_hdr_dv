#!/bin/bash
# In the container: run_one.sh NAME FILE start|seek|end [mpv options]
# Plays with the unmodified packaged mpv and judges the run.
set -u
name=$1 file=$2 mode=$3; shift 3
here=$(dirname "$0") o=${OUT:-/p/out}/$name
args=(--no-config --vo=null --ao=null --no-audio --no-sub --untimed --msg-level=all=v --vd-lavc-threads=2)
case $mode in
  start) args+=(--frames="${FRAMES:-240}");;
  end) args+=(--start=-"${TAIL:-8}");;
  seek) export SEEKS=${SEEKS:-0.1,0.3333,0.5,0.0417,0.7,0.9,0.62,0.25} SPAN=${SPAN:-1}
        args+=(--script="$here/seeks.lua");;
esac
PICTURE_TRACE=$o.trace LD_PRELOAD=${SHIM:-/p/picture_trace.so} \
  timeout "${LIMIT:-240}" mpv "${args[@]}" "$@" "$file" > "$o.log" 2>&1
code=$?
python3 "$here/analyze.py" "$o.trace" "$o.log" > "$o.json"
echo "$name $mode exit=$code $(cat "$o.json")"
