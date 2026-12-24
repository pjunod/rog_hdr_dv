#!/usr/bin/env bash
# Signed Ubuntu source AND project binary publication freshness. Never rebase,
# publish, or rewrite host APT state; the bounded container is disposable.
#
#   ROG_APT_REPOSITORY_URL=https://... ROG_APT_READER_PASSWORD=... \
#   ROG_APT_CA="$(cat ca.pem)" packaging/ubuntu/monitor.sh [RELEASE]
#
# Project packages are read from the signed Aptly repository that machines
# use, through the source stanza and key rog-apt-config ships. The reader
# password reaches the container only through its environment.
set -euo pipefail
release=${1:-26.10}
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
missing=()
for name in ROG_APT_REPOSITORY_URL ROG_APT_READER_PASSWORD ROG_APT_CA; do
  [ -n "${!name:-}" ] || missing+=("$name")
done
if [ ${#missing[@]} -gt 0 ]; then
  echo "monitor.sh: cannot read the signed APT repository; not set: ${missing[*]}" >&2
  exit 2
fi
# The reader password must never travel in clear text.
[[ $ROG_APT_REPOSITORY_URL == https://* ]] || {
  echo 'monitor.sh: ROG_APT_REPOSITORY_URL must be an https:// address' >&2; exit 2; }
export ROG_APT_REPOSITORY_URL ROG_APT_READER_PASSWORD ROG_APT_CA
docker run --rm --cpus=2 --memory=1g --memory-swap=1g --pids-limit=256 \
  -e DEBIAN_FRONTEND=noninteractive \
  -e ROG_APT_REPOSITORY_URL -e ROG_APT_READER_PASSWORD -e ROG_APT_CA \
  -v "$repo:/recipe:ro" "ubuntu:$release" bash -euc '
  sed -i "s/^Types: deb$/Types: deb deb-src/" /etc/apt/sources.list.d/ubuntu.sources
  dpkg --add-architecture i386
  apt-get update -qq -o APT::Update::Error-Mode=any
  apt-get install -y -qq --no-install-recommends python3 ca-certificates >/dev/null
  config=/recipe/packaging/delivery/rog-apt-config
  work=$(mktemp -d)
  cp "$config/debian/render-source.py" "$config/debian/rog-hdr.sources.in" "$work/"
  python3 "$work/render-source.py"
  install -m 0644 "$config/keyrings/rog-hdr-archive-keyring.asc" /usr/share/keyrings/
  # The CA is trusted for this host only; the password is sent to it only.
  printf "%s\n" "$ROG_APT_CA" > /etc/apt/rog-hdr-ca.pem
  repository=${ROG_APT_REPOSITORY_URL%/}
  authority=${repository#https://}; authority=${authority%%/*}
  printf "Acquire::https::%s::CAInfo \"/etc/apt/rog-hdr-ca.pem\";\n" "${authority%:*}" \
    > /etc/apt/apt.conf.d/50rog-hdr-ca
  (umask 077
   printf "machine https://%s/\nlogin rog-apt-reader\npassword %s\n" "$authority" \
     "$ROG_APT_READER_PASSWORD" > /etc/apt/auth.conf.d/rog-hdr.conf)
  unset ROG_APT_READER_PASSWORD
  install -m 0644 "$work/rog-hdr.sources" /etc/apt/sources.list.d/
  apt-get update -qq -o APT::Update::Error-Mode=any
  python3 /recipe/packaging/ubuntu/managed.py freshness --registry "$repository"
'
