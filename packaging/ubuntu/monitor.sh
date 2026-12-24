#!/usr/bin/env bash
# Signed Ubuntu source AND project binary publication freshness. Never rebase,
# publish, or rewrite host APT state; the bounded container is disposable.
#
#   ROG_APT_REPOSITORY_URL=https://... ROG_APT_READER_PASSWORD=... \
#   ROG_APT_CA="$(cat ca.pem)" packaging/ubuntu/monitor.sh [RELEASE]
set -euo pipefail
# shellcheck source=signed-feed.sh
. "$(cd "$(dirname "$0")" && pwd)/signed-feed.sh"
# shellcheck disable=SC2016  # expanded in the container
with_signed_feed "${1:-26.10}" \
  'python3 /recipe/packaging/ubuntu/managed.py freshness --registry "$repository"'
