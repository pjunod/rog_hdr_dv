#!/usr/bin/env bash
# Build one source of series-builds.json in a clean container: Ubuntu's exact
# source, this repository's patches, and the version the delivery manifest gives.
#
#   packaging/ubuntu/series-build.sh SOURCE OUT [WITH]
#
# OUT must not exist; it receives the listed .deb files and SHA256SUMS. The
# .debs in WITH are installed first. The container gets no credentials.
set -euo pipefail
[ $# -ge 2 ] || { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
source=$1 with=${3:+$(cd "$3" && pwd)}
field() { python3 "$here/series.py" field "$source" "$1"; }
version=$(field version) ubuntu=$(field ubuntu) patches=$(field patches)
packages=$(field packages) options=$(field options) directory=$(field directory) strip=$(field strip_translations)
mkdir "$2"
out=$(cd "$2" && pwd)
container=rog-hdr-series-$$-$RANDOM
# Also when a job is cancelled: the container would go on building.
trap 'docker rm -f "$container" >/dev/null 2>&1 || true' EXIT
trap 'exit 1' HUP INT TERM
docker run --rm --init -i --name "$container" \
  -e SOURCE="$source" -e UBUNTU_VERSION="$ubuntu" -e DEB_VERSION="$version" -e PACKAGES="$packages" \
  -e OPTIONS="$options" -e DIRECTORY="$directory" -e PATCHES="$patches" -e STRIP="$strip" \
  -e EPOCH="$(git -C "$repo" log -1 --format=%ct)" -e OWNER="$(id -u):$(id -g)" \
  -v "$repo/$patches:/patches:ro" -v "$out:/out" ${with:+-v "$with:/with:ro"} \
  ubuntu:26.10 bash -s <<'CONTAINER'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive DEBFULLNAME=rog_hdr_dv DEBEMAIL=noreply@rog-hdr-dv.invalid
trap 'chown -R "$OWNER" /out' EXIT
sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/ubuntu.sources
printf 'Acquire::Retries "5";\n' > /etc/apt/apt.conf.d/80-retries
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  build-essential ca-certificates devscripts fakeroot git libdistro-info-perl pkgbinarymangler >/dev/null
# As in Ubuntu's own builds: language packs carry these translations.
if [ -n "$STRIP" ]; then sed -i 's/^enable: .*/enable: true/' /etc/pkgbinarymangler/striptranslations.conf; fi
mkdir /work
cd /work
apt-get source -qq "$SOURCE=$UBUNTU_VERSION"
cd "$(find . -mindepth 1 -maxdepth 1 -type d)"
[ "$(dpkg-parsechangelog -SVersion)" = "$UBUNTU_VERSION" ]
applied=0
while IFS= read -r patch || [ -n "$patch" ]; do
  case $patch in ''|'#'*) continue ;; esac
  # The patches' own changelog entries name earlier builds.
  git apply -p1 --exclude="${DIRECTORY:+$DIRECTORY/}debian/changelog" --whitespace=nowarn \
    ${DIRECTORY:+--directory="$DIRECTORY"} "/patches/$patch" \
    || { echo "$patch does not apply to $SOURCE $UBUNTU_VERSION" >&2; exit 1; }
  applied=$((applied + 1))
done < /patches/series
[ "$applied" -gt 0 ]
if [ -d /with ]; then apt-get install -y -qq --no-install-recommends /with/*.deb >/dev/null; fi
apt-get build-dep -y -qq ./ >/dev/null
dch -v "$DEB_VERSION" -D stonking --force-distribution \
  "Ubuntu $UBUNTU_VERSION with the rog_hdr_dv series $PATCHES ($applied patches)."
sed -i "0,/^ -- /s/^\( -- .*>\)  .*/\1  $(date -R -u -d "@$EPOCH")/" debian/changelog
DEB_BUILD_OPTIONS="parallel=$(nproc) $OPTIONS" dpkg-buildpackage -b -us -uc >/work/build.log 2>&1 \
  || { tail -80 /work/build.log >&2; exit 1; }
# Only the packages the APT repository lists; it refuses any other.
for package in $PACKAGES; do cp ../"$package"_"${DEB_VERSION#*:}"_*.deb /out/; done
CONTAINER
(cd "$out" && sha256sum -- *.deb > SHA256SUMS)
echo "built $source $version"
