#!/bin/sh
# Bounded compiler loop for the Ubuntu Mutter series, run on a Linux host that
# has rootless podman or docker. Nothing is installed on the host: the build
# runs in a throwaway container of the target release, all output stays in
# WORK, and the container is removed on exit.
#
# usage: build-ubuntu-mutter-loop.sh REPO_SNAPSHOT WORK [EXTRA_PATCH_DIR]
#   REPO_SNAPSHOT    a checkout or export of this repository at a pinned commit
#   WORK             a new, empty directory for sources, build and logs
#   EXTRA_PATCH_DIR  optional git-format patches applied after the pinned
#                    series, in name order (the change under development)
# Environment: IMAGE (default ubuntu:stonking, the ROG's release),
#   RUNTIME (podman or docker; default whichever exists), JOBS (container CPU
#   limit, default 6), NETWORK (container network, default bridge),
#   PACKAGE (1: after the tests pass, also build the Mutter binary packages
#   with dpkg-buildpackage -b, nocheck, into WORK/debs with SHA256SUMS and
#   their control fields; default 0). The
#   container gets 8 GiB of memory and no swap, and is not privileged; it
#   needs no daemon socket and runs no nested builder.
#
# Steps, each logged to WORK/logs/: reconstruct ubuntu-libdisplay-info and
# ubuntu-mutter with tools/reconstruct.py (tree hashes checked against
# sources.json), apply EXTRA_PATCH_DIR, package and install the pinned
# libdisplay-info, install Mutter's build dependencies inside the container,
# build libdisplay-info and Mutter with -Dwerror=true (tools/build-upstream.sh),
# then run the kms-utils and frame-clock tests (kms-update is a vkms test
# and is not built in this configuration).
# WORK/logs/result.json records each step's outcome. The packaging step
# also runs dpkg-gensymbols (check level 4), which the meson build does not.
# The libdisplay-info packages it builds against stay in WORK/src and are
# not for installation: the target keeps its own matched amd64/i386 pair.
set -eu
[ $# -ge 2 ] || { sed -n '2,20p' "$0"; exit 2; }
repo=$(cd "$1" && pwd); work=$2; extra=${3:-}
[ -e "$work" ] && { echo "refusing: $work exists"; exit 2; }
[ -n "$extra" ] && extra=$(cd "$extra" && pwd)
IMAGE=${IMAGE:-ubuntu:stonking}
JOBS=${JOBS:-6}
if [ -z "${RUNTIME:-}" ]; then
  if command -v podman > /dev/null; then RUNTIME=podman
  elif command -v docker > /dev/null; then RUNTIME=docker
  else echo "no podman or docker on this host"; exit 3; fi
fi
mkdir -p "$work/logs"; work=$(cd "$work" && pwd)
git -C "$repo" rev-parse HEAD > "$work/logs/repo-commit.txt" 2>/dev/null || echo unknown > "$work/logs/repo-commit.txt"
{ uname -a; echo "runtime=$RUNTIME image=$IMAGE jobs=$JOBS"; } > "$work/logs/host.txt"

cat > "$work/inner.sh" <<'INNER'
#!/bin/sh
set -u
cd /work
step() { # NAME COMMAND...
  name=$1; shift
  if "$@" > "logs/$name.log" 2>&1; then echo "\"$name\": \"ok\"," >> logs/steps; return 0; fi
  echo "\"$name\": \"failed\"," >> logs/steps; return 1
}
finish() { { echo "{"; cat logs/steps; echo "\"done\": true}"; } > logs/result.json; exit "$1"; }
: > logs/steps
export DEBIAN_FRONTEND=noninteractive
step apt-base sh -c 'apt-get update && apt-get install -y --no-install-recommends ca-certificates git python3 dpkg-dev devscripts equivs meson ninja-build pkgconf' || finish 1
export GIT_AUTHOR_NAME=build GIT_AUTHOR_EMAIL=build@invalid GIT_COMMITTER_NAME=build GIT_COMMITTER_EMAIL=build@invalid
step reconstruct-ldi python3 /repo/tools/reconstruct.py ubuntu-libdisplay-info /work/src || finish 1
step reconstruct-mutter python3 /repo/tools/reconstruct.py ubuntu-mutter /work/src || finish 1
if [ -d /extra ] && ls /extra/*.patch > /dev/null 2>&1; then
  step extra-patches sh -c 'for p in $(ls /extra/*.patch | sort); do git -C /work/src/ubuntu-mutter am --keep-cr "$p" || exit 1; done' || finish 1
  git -C /work/src/ubuntu-mutter log --oneline -n 20 > logs/mutter-head.txt
fi
# The patched Mutter build-depends on the pinned HDR libdisplay-info
# (0.3.0-1ubuntu1~hdr8 or later), which the public archive lacks, so that
# library is packaged from its reconstructed tree and installed first.
MKDEPS='mk-build-deps -i -r -t "apt-get -y --no-install-recommends" debian/control'
step ldi-build-deps sh -c "cd /work/src/ubuntu-libdisplay-info && $MKDEPS" || finish 1
step ldi-package sh -c 'cd /work/src/ubuntu-libdisplay-info && DEB_BUILD_OPTIONS="nocheck parallel=$JOBS" dpkg-buildpackage -b -uc -us' || finish 1
step ldi-install sh -c 'cd /work/src && ls *.deb > /work/logs/ldi-debs.txt && sha256sum *.deb >> /work/logs/ldi-debs.txt && apt-get install -y --no-install-recommends $(ls ./*.deb | grep -v -- -dbgsym_)' || finish 1
step build-deps sh -c "cd /work/src/ubuntu-mutter && $MKDEPS" || finish 1
step build sh /repo/tools/build-upstream.sh /work/src/ubuntu-libdisplay-info /work/src/ubuntu-mutter /work/build || { cp build/*.log logs/ 2>/dev/null; finish 1; }
cp build/*.log logs/ 2>/dev/null
step test-list meson test -C build/mutter --list
apt-get install -y --no-install-recommends dbus xauth xvfb > logs/apt-test.log 2>&1
step tests sh -c 'cd build/mutter && dbus-run-session -- meson test --no-rebuild --print-errorlogs --num-processes 4 kms-utils frame-clock frame-clock-passive frame-clock-timeline'
rc=$?
if [ "${PACKAGE:-0}" = 1 ] && [ "$rc" = 0 ]; then
  # The tree is dpkg-source's extraction, so its real .pc state and
  # subprojects/gvdb are already present; nothing is fabricated here.
  step package sh -c 'cd /work/src/ubuntu-mutter && DEB_BUILD_OPTIONS="nocheck parallel=$JOBS" dpkg-buildpackage -b -uc -us' || finish 1
  step collect sh -c 'set -e
    v=$(dpkg-parsechangelog -l /work/src/ubuntu-mutter/debian/changelog -S Version); v=${v#*:}
    mkdir /work/debs; cd /work/src
    cp -- *_"$v"_*.deb *_"$v"_*.buildinfo *_"$v"_*.changes /work/debs/
    cd /work/debs; sha256sum -- *.deb > SHA256SUMS
    for d in *.deb; do dpkg-deb -f "$d" Package Version Architecture Depends Provides; echo; done > control.txt
    cp SHA256SUMS /work/logs/mutter-debs.sha256; cat SHA256SUMS' || finish 1
fi
finish $rc
INNER
chmod +x "$work/inner.sh"

mount_extra=""
[ -n "$extra" ] && mount_extra="-v $extra:/extra:ro"
rc=0
# shellcheck disable=SC2086
$RUNTIME run --rm --network="${NETWORK:-bridge}" --cpus="$JOBS" --memory=8g --memory-swap=8g \
  -e JOBS="$JOBS" -e PACKAGE="${PACKAGE:-0}" -v "$repo:/repo:ro" -v "$work:/work" $mount_extra \
  "$IMAGE" sh /work/inner.sh || rc=$?
cat "$work/logs/result.json" 2>/dev/null
echo "build-ubuntu-mutter-loop: exit $rc, logs in $work/logs"
exit $rc
