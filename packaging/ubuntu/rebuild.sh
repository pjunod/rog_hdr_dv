#!/usr/bin/env bash
# Rebuild Mutter and libdisplay-info when the signed APT repository lacks the
# reviewed version, and attach each rebuild to a private Forgejo release.
#
#   packaging/ubuntu/rebuild.sh WORK [--release 26.10]
#
# Discover the current authenticated Ubuntu sources and require equality with
# the reviewed source pins before any build. A version the repository serves, or
# one already released, needs nothing: the repository host fetches, checks, signs
# and publishes releases itself (docs/PACKAGE_DELIVERY.md, "Automatic
# publication"). It accepts only a successful run, so releases are attached
# last, after every build and check has passed; libdisplay-info comes first
# because Mutter depends on it.
#
# Needs the three ROG_APT_* settings in signed-feed.sh, and to release also
# ROG_APT_FORGEJO_URL, ROG_APT_FORGEJO_TOKEN, FORGEJO_SHA and FORGEJO_REPOSITORY.
#
# WORK is a private durable retention root, never emptied. A run-* child is
# reserved exclusively when a build is needed; a run with nothing to build
# leaves WORK untouched. Keep failed/partial runs as well as successful ones.
set -euo pipefail

root=${1:?usage: rebuild.sh WORK [--release R]}; shift
work=
umask 077
release=26.10
[ "${1:-}" = --release ] && release=$2
here=$(cd "$(dirname "$0")" && pwd)
releases=$here/../delivery/forgejo-release.py
revision=$(tr -d '[:space:]' < "$here/REVISION")
# A series change without a REVISION bump would look published and never ship.
python3 "$here/../../scripts/check_repository.py" >/dev/null
# shellcheck source=signed-feed.sh
. "$here/signed-feed.sh"

# One "SOURCE UBUNTU-VERSION served|absent" line each. Fails on a source that
# differs from its reviewed pin, even when the patches would still apply.
# shellcheck disable=SC2016  # expanded in the container
discovered=$(with_signed_feed "$release" \
  'python3 /recipe/packaging/ubuntu/managed.py discover --registry "$repository" libdisplay-info mutter')
ldi_ubuntu='' ldi_state='' mutter_ubuntu='' mutter_state=''
while read -r source ubuntu state; do
  case $source in
    libdisplay-info) ldi_ubuntu=$ubuntu ldi_state=$state ;;
    mutter) mutter_ubuntu=$ubuntu mutter_state=$state ;;
  esac
done <<< "$discovered"
[ -n "$ldi_state" ] && [ -n "$mutter_state" ] || {
  echo "rebuild.sh: could not read the source versions" >&2; exit 1; }
ldi=$ldi_ubuntu+nativehdr$revision mutter=$mutter_ubuntu+nativehdr$revision
echo "Ubuntu $release: libdisplay-info $ldi_ubuntu, mutter $mutter_ubuntu; series revision $revision"

# Refine "absent" to "released" or "absent". An interrupted draft stops the run
# here, not after an hour of building.
state_of() {  # state_of VERSION STATE
  [ "$2" = absent ] || { echo "$2"; return; }
  python3 "$releases" --project rog_hdr_dv --state "$1"
}
ldi_state=$(state_of "$ldi" "$ldi_state")
mutter_state=$(state_of "$mutter" "$mutter_state")
echo "libdisplay-info $ldi: $ldi_state"
echo "mutter $mutter: $mutter_state"

ensure_work() {
  [ -z "$work" ] || return 0
  work=$(python3 "$here/outputs.py" reserve "$root")
  mkdir -m 0700 "$work/tmp"
  TMPDIR=$work/tmp
  export TMPDIR
  echo "retained build outputs: $work"
}

# Capture raw build diagnostics privately rather than upload them as CI logs.
# The producer writes directly into this run; no archive copy can go stale.
build_retained() {  # build_retained SOURCE ARCH UBUNTU-VERSION VERSION [BUILD-ARGS...]
  local src=$1 arch=$2 ubuntu=$3 version=$4 out; shift 4
  ensure_work
  out=$work/$src-$arch
  mkdir "$out"
  if ! "$here/build.sh" "$src" "$out" --release "$release" --arch "$arch" \
      --version "$ubuntu" "$@" >"$out/invocation.log" 2>&1; then
    echo "rebuild.sh: $src $arch build failed; private diagnostics retained in $out" >&2
    return 1
  fi
  python3 "$here/outputs.py" seal "$out" "$out.manifest.json" \
    "$src" "$ubuntu" "$version" "$arch"
}

# The complete family's packages and their checksums, ready to attach.
stage_release() {  # stage_release SOURCE BUILD-DIRECTORY...
  local stage=$work/release-$1; shift
  python3 "$here/managed.py" bundle "$@" >/dev/null
  mkdir "$stage"
  local directory
  for directory in "$@"; do cp -- "$directory"/*.deb "$stage/"; done
  (cd "$stage" && sha256sum -- *.deb > SHA256SUMS)
}

# Both architectures: a Multi-Arch: same library must ship byte-identical
# shared files (its changelog, copyright) on each.
if [ "$ldi_state" = absent ]; then
  for arch in amd64 i386; do
    build_retained libdisplay-info "$arch" "$ldi_ubuntu" "$ldi"
  done
  for name in libdisplay-info3 libdisplay-info-dev; do
    "$here/multiarch-same.sh" "$work"/libdisplay-info-amd64/"$name"_*.deb \
      "$work"/libdisplay-info-i386/"$name"_*.deb
  done
  stage_release libdisplay-info "$work/libdisplay-info-amd64" "$work/libdisplay-info-i386"
fi

if [ "$mutter_state" = absent ]; then
  # Mutter builds against this version of libdisplay-info: the one just built,
  # or the one the repository serves.
  [ "$ldi_state" != released ] || {
    echo "rebuild.sh: mutter needs libdisplay-info $ldi, which is released but not served yet; run again once it is. If the run that released it failed, delete that release and its tag instead" >&2
    exit 1; }
  ensure_work
  mkdir "$work/with"
  if [ "$ldi_state" = absent ]; then
    cp -- "$work"/libdisplay-info-amd64/libdisplay-info3_*_amd64.deb \
      "$work"/libdisplay-info-amd64/libdisplay-info-dev_*_amd64.deb "$work/with/"
  else
    # shellcheck disable=SC2016  # expanded in the container
    with_signed_feed "$release" '
      cd /with
      apt-get -qq -o APT::Sandbox::User=root download \
        "libdisplay-info3:amd64=$LDI" "libdisplay-info-dev:amd64=$LDI" >&2
      chown "$OWNER" ./*.deb' \
      -e "LDI=$ldi" -e "OWNER=$(id -u):$(id -g)" -v "$work/with:/with"
  fi
  build_retained mutter amd64 "$mutter_ubuntu" "$mutter" --with "$work/with"
  stage_release mutter "$work/mutter-amd64"
fi

for source in libdisplay-info mutter; do
  [ -z "$work" ] || [ ! -d "$work/release-$source" ] || \
    python3 "$releases" --project rog_hdr_dv --attach \
      "$(git -C "$here" rev-parse HEAD)" "$work/release-$source"
done
