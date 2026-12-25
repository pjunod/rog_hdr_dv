#!/usr/bin/env bash
# CI only.
#
#   series-release.sh DIR           build and release each version that is neither
#                                   served nor released
#   series-release.sh DIR SOURCE    only test the build of SOURCE
#
# Needs the settings of signed-feed.sh and, to release, ROG_APT_FORGEJO_URL and
# _TOKEN. The build containers get none of them. One source's failure does not
# stop the others: publishing a release takes an approval, not a successful run.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
releases=("$repo/packaging/delivery/forgejo-release.py" --project rog_hdr_dv)
dir=${1:?} only=${2:-}
mkdir -p "$dir"
dir=$(cd "$dir" && pwd)
# shellcheck source=signed-feed.sh
. "$here/signed-feed.sh"

one() {  # one SOURCE VERSION STATE
  local source=$1 version=$2 state=$3 with=
  if [ -z "$only" ]; then
    if [ "$state" != served ]; then
      local released
      released=$(python3 "${releases[@]}" --state "$version" --source "$source")
      [ "$released" = absent ] || state=$released
    fi
    echo "$source $version: $state"
    case $state in
      served|released) return ;;
      waits:*) echo "$source must be built with the new ${state#waits:}; publish that, then run this again" >&2; return 1 ;;
    esac
  fi
  if [ -n "$(python3 "$here/series.py" field "$source" with)" ]; then
    with=$dir/with-$source
    mkdir "$with"
    # shellcheck disable=SC2016  # expanded in the container
    with_signed_feed 26.10 'python3 /recipe/packaging/ubuntu/series.py fetch "$SOURCE" /with; chown -R "$OWNER" /with' \
      -e "SOURCE=$source" -e "OWNER=$(id -u):$(id -g)" -v "$with:/with"
  fi
  "$here/series-build.sh" "$source" "$dir/out-$source" ${with:+"$with"}
  # For whoever approves the release; a failure here says nothing about the build.
  # shellcheck disable=SC2016  # expanded in the container
  with_signed_feed 26.10 'mkdir /old; python3 /recipe/packaging/ubuntu/series.py compare "$repository" /new /old' \
    -v "$dir/out-$source:/new:ro" || echo "$source: could not compare with the served packages" >&2
  [ -n "$only" ] || python3 "${releases[@]}" --attach "$(git -C "$repo" rev-parse HEAD)" "$dir/out-$source"
}

# shellcheck disable=SC2016  # expanded in the container
states=$(with_signed_feed 26.10 'python3 /recipe/packaging/ubuntu/series.py state "$repository"')
found='' failed=''
while read -r source version state <&4; do
  [ -z "$only" ] || [ "$source" = "$only" ] || continue
  found=1
  # Not `one || ...`, which would switch off errexit inside it.
  set +e
  (set -e; one "$source" "$version" "$state") </dev/null
  status=$?
  set -e
  [ $status = 0 ] || failed="$failed $source"
done 4<<< "$states"
[ -n "$found" ] || { echo "series-release.sh: no source ${only:-in series-builds.json}" >&2; exit 1; }
[ -z "$failed" ] || { echo "series-release.sh: failed:$failed" >&2; exit 1; }
