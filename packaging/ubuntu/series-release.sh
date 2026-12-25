#!/usr/bin/env bash
# CI only.
#
#   series-release.sh build DIR           build each version neither served nor released
#   series-release.sh build DIR SOURCE    rebuild SOURCE to test it, whatever its state
#   series-release.sh attach DIR          attach the builds in DIR to private releases
#
# Needs the settings of signed-feed.sh and ROG_APT_FORGEJO_URL and _TOKEN. The
# builds get none of them.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
releases=("$repo/packaging/delivery/forgejo-release.py" --project rog_hdr_dv)
mode=${1:?} dir=${2:?} only=${3:-}
mkdir -p "$dir"
dir=$(cd "$dir" && pwd)
# shellcheck source=signed-feed.sh
. "$here/signed-feed.sh"

if [ "$mode" = attach ]; then
  for bundle in "$dir"/out-*/; do
    [ -d "$bundle" ] || continue
    python3 "${releases[@]}" --attach "$(git -C "$repo" rev-parse HEAD)" "$bundle"
  done
  exit
fi
[ "$mode" = build ] || { echo "series-release.sh: unknown mode $mode" >&2; exit 2; }

# shellcheck disable=SC2016  # expanded in the containers
states=$(with_signed_feed 26.10 'python3 /recipe/packaging/ubuntu/series.py state "$repository"')
found=
while read -r source version state <&4; do
  [ -z "$only" ] || [ "$source" = "$only" ] || continue
  found=1
  [ "$state" = served ] || state=$(python3 "${releases[@]}" --state "$version")
  echo "$source $version: $state"
  [ "$state" = absent ] || [ -n "$only" ] || continue
  with=
  if [ -n "$(python3 "$here/series.py" field "$source" with)" ]; then
    with=$dir/with-$source
    mkdir "$with"
    with_signed_feed 26.10 'python3 /recipe/packaging/ubuntu/series.py fetch "$SOURCE" /with >&2; chown -R "$OWNER" /with' \
      -e "SOURCE=$source" -e "OWNER=$(id -u):$(id -g)" -v "$with:/with"
  fi
  env -u ROG_APT_FORGEJO_TOKEN -u ROG_APT_READER_PASSWORD -u FORGEJO_TOKEN -u GITHUB_TOKEN -u GITEA_TOKEN \
    "$here/series-build.sh" "$source" "$dir/out-$source" ${with:+"$with"} </dev/null
  # What changes on the laptop, for whoever reads the log. Not a check.
  with_signed_feed 26.10 '
    mkdir /old; cd /old
    apt-get -qq -o APT::Sandbox::User=root download $PACKAGES >&2 || true
    python3 /recipe/packaging/ubuntu/series.py compare /new /old' \
    -e "PACKAGES=$(python3 "$here/series.py" field "$source" packages)" -v "$dir/out-$source:/new:ro"
done 4<<< "$states"
[ -n "$found" ] || { echo "series-release.sh: no source ${only:-in series-builds.json}" >&2; exit 1; }
