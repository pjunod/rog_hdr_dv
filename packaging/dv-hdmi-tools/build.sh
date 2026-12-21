#!/usr/bin/env bash
# Build dv-hdmi-tools_*.deb from this checkout.
#
#   packaging/dv-hdmi-tools/build.sh NEW-OUTPUT-DIR
#
# Needs the Build-Depends in debian/control. The tools stay in tools/dv_hdmi;
# this stages them, their tests and debian/ as one native source tree in
# NEW-OUTPUT-DIR, so the package build runs the same offline tests as the
# repository. NEW-OUTPUT-DIR must not exist yet: nothing is overwritten.
# In a container, PID 1 must reap orphans (docker run --init): one test waits
# for an orphaned player to disappear.
set -euo pipefail
out=${1:?usage: build.sh NEW-OUTPUT-DIR}
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
mkdir "$out"
src=$out/dv-hdmi-tools
mkdir -p "$src/tools" "$src/tests"
cp -R "$repo/tools/dv_hdmi" "$src/tools/"
cp "$repo"/tests/dv_hdmi_fakes.py "$repo"/tests/test_dv_hdmi_*.py "$src/tests/"
cp -R "$here/debian" "$src/"
# dpkg-buildpackage writes the packages beside the source tree, in NEW-OUTPUT-DIR.
cd "$src"
dpkg-buildpackage -b -uc -us
