# Read the signed APT repository that machines use, from a disposable
# container. Sourced by monitor.sh and rebuild.sh; never writes to either side.
#
#   with_signed_feed RELEASE COMMAND [DOCKER-ARG...]
#
# COMMAND runs in a fresh ubuntu:RELEASE container after an authenticated
# `apt-get update` of Ubuntu's binary and source indexes and the project
# repository. This checkout is at /recipe (read-only) and $repository holds the
# repository address. Only COMMAND writes to standard output.
#
# Needs ROG_APT_REPOSITORY_URL, ROG_APT_READER_PASSWORD and ROG_APT_CA (PEM).
# The source stanza and key are the ones rog-apt-config ships. The password
# reaches the container only through its environment.

require_signed_feed() {
  local name missing=()
  for name in ROG_APT_REPOSITORY_URL ROG_APT_READER_PASSWORD ROG_APT_CA; do
    [ -n "${!name:-}" ] || missing+=("$name")
  done
  if [ ${#missing[@]} -gt 0 ]; then
    echo "signed-feed.sh: cannot read the signed APT repository; not set: ${missing[*]}" >&2
    return 2
  fi
  # The reader password must never travel in clear text.
  [[ $ROG_APT_REPOSITORY_URL == https://* ]] || {
    echo 'signed-feed.sh: ROG_APT_REPOSITORY_URL must be an https:// address' >&2; return 2; }
}

with_signed_feed() {
  local release=$1 command=$2 checkout; shift 2
  require_signed_feed || return
  checkout=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd) || return
  export ROG_APT_REPOSITORY_URL ROG_APT_READER_PASSWORD ROG_APT_CA
  docker run --rm --cpus=2 --memory=1g --memory-swap=1g --pids-limit=256 \
    -e DEBIAN_FRONTEND=noninteractive \
    -e ROG_APT_REPOSITORY_URL -e ROG_APT_READER_PASSWORD -e ROG_APT_CA \
    -v "$checkout:/recipe:ro" "$@" "ubuntu:$release" bash -euc '
    exec 3>&1 >&2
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
    exec >&3 3>&-
    '"$command"
}
