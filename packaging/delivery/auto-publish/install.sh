#!/bin/sh
# Install or update the automatic publisher from this checkout. Run as root on
# the repository host. The timer is left alone: enabling it is a separate step.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
source=$(dirname -- "$here")
library=/usr/local/lib/rog-apt-auto

[ "$(id -u)" = 0 ] || { echo "install.sh: run as root" >&2; exit 1; }
getent passwd aptly >/dev/null || { echo "install.sh: no aptly account here" >&2; exit 1; }
if ! getent passwd rog-apt-intake >/dev/null; then
    useradd --system --user-group --no-create-home --home-dir /var/lib/rog-apt-intake \
        --shell /usr/sbin/nologin --comment "APT release intake" rog-apt-intake
fi
install -d -m 0755 "$library"
for name in auto_publish.py delivery.py forgejo-release.py publish.py manifest.json; do
    install -m 0644 "$source/$name" "$library/$name"
done
# systemd reads the token as root and passes it to the intake service only.
install -d -m 0700 /etc/rog-apt-intake
for unit in rog-apt-intake.service rog-apt-intake.timer rog-apt-publish.service; do
    install -m 0644 "$here/$unit" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
echo "installed; put the read-only token in /etc/rog-apt-intake/forgejo-token (0600)," \
     "then enable rog-apt-intake.timer"
