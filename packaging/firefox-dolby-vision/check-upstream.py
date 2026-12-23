#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Report whether the pinned Firefox source is behind Debian or Mozilla.

Reads two public JSON endpoints and prints one JSON verdict on stdout:

  up-to-date           neither Debian unstable nor Mozilla has a newer release
  new-debian-source    Debian unstable has a newer firefox source (rebase input)
  new-mozilla-release  Mozilla has released a newer Firefox that Debian has
                       not packaged yet
  error                an endpoint failed or returned unexpected data

Every pending release is listed under "pending", including a Mozilla release
when the verdict is new-debian-source. The script never modifies anything,
never holds or pins a package and never treats a failure as up-to-date. The
agent turns any verdict other than up-to-date into an effort ask.

Exit status: 0 up-to-date, 1 a release is pending, 2 error.
"""
import argparse
import json
from pathlib import Path
import re
import sys
import urllib.request

HERE = Path(__file__).resolve().parent
# sources.debian.org API, documented at https://sources.debian.org/doc/api/
DEBIAN_URL = 'https://sources.debian.org/api/src/firefox/'
DEBIAN_SUITE = 'sid'
# Mozilla product-details, documented at https://product-details.mozilla.org/
MOZILLA_URL = 'https://product-details.mozilla.org/1.0/firefox_versions.json'


def _order(char):
    if char == '~':
        return -1
    if char.isalpha():
        return ord(char)
    return ord(char) + 256


def _compare_part(left, right):
    """dpkg's verrevcmp for one upstream or revision string."""
    while left or right:
        lead_l = re.match(r'[^0-9]*', left)[0]
        lead_r = re.match(r'[^0-9]*', right)[0]
        for index in range(max(len(lead_l), len(lead_r))):
            a = _order(lead_l[index]) if index < len(lead_l) else 0
            b = _order(lead_r[index]) if index < len(lead_r) else 0
            if a != b:
                return -1 if a < b else 1
        left, right = left[len(lead_l):], right[len(lead_r):]
        num_l = re.match(r'[0-9]*', left)[0]
        num_r = re.match(r'[0-9]*', right)[0]
        if int(num_l or 0) != int(num_r or 0):
            return -1 if int(num_l or 0) < int(num_r or 0) else 1
        left, right = left[len(num_l):], right[len(num_r):]
    return 0


def split_debian(version):
    if not isinstance(version, str) or not re.fullmatch(r'(\d+:)?[0-9][A-Za-z0-9.+~:-]*', version):
        raise ValueError('not a Debian version: ' + repr(version))
    epoch, _, rest = version.rpartition(':') if ':' in version else ('0', '', version)
    upstream, _, revision = rest.rpartition('-') if '-' in rest else (rest, '', '0')
    return int(epoch), upstream, revision


def compare_debian(left, right):
    (epoch_l, up_l, rev_l), (epoch_r, up_r, rev_r) = split_debian(left), split_debian(right)
    if epoch_l != epoch_r:
        return -1 if epoch_l < epoch_r else 1
    return _compare_part(up_l, up_r) or _compare_part(rev_l, rev_r)


def mozilla_key(version):
    """Numeric key for a release version such as 161.0 or 161.0.1."""
    if not isinstance(version, str) or not re.fullmatch(r'\d+(\.\d+)*', version):
        raise ValueError('not a Firefox release version: ' + repr(version))
    parts = [int(part) for part in version.split('.')]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def debian_upstream(version):
    """Mozilla version a Debian version packages (161.0.1-1 -> 161.0.1)."""
    upstream = split_debian(version)[1]
    return re.split(r'[+~]', upstream, maxsplit=1)[0]


def latest_debian(document):
    if not isinstance(document, dict) or 'error' in document or not isinstance(document.get('versions'), list):
        raise ValueError('unexpected Debian sources response')
    versions = [entry['version'] for entry in document['versions']
                if isinstance(entry, dict) and DEBIAN_SUITE in (entry.get('suites') or [])]
    if not versions:
        raise ValueError('Debian sources response lists no firefox in ' + DEBIAN_SUITE)
    latest = versions[0]
    for version in versions[1:]:
        if compare_debian(version, latest) > 0:
            latest = version
    return latest


def evaluate(pin, debian_document, mozilla_document):
    """Pure verdict from the pin and the two decoded responses."""
    pinned = pin['source_version']
    debian = latest_debian(debian_document)
    if not isinstance(mozilla_document, dict):
        raise ValueError('unexpected Mozilla product-details response')
    mozilla = mozilla_document.get('LATEST_FIREFOX_VERSION')
    mozilla_key(mozilla)
    pending = []
    if compare_debian(debian, pinned) > 0:
        pending.append({'kind': 'new-debian-source', 'version': debian})
    # Compare Mozilla with the newest of the pin and Debian: a Mozilla release
    # Debian already packages is reported once, as the Debian source.
    packaged = max(mozilla_key(debian_upstream(pinned)), mozilla_key(debian_upstream(debian)))
    if mozilla_key(mozilla) > packaged:
        # product-details carries no security flag; say so instead of guessing.
        pending.append({'kind': 'new-mozilla-release', 'version': mozilla,
                        'security_release': None,
                        'security_basis': 'not stated by product-details; read the Mozilla '
                                          'Foundation Security Advisories for this version'})
    verdict = pending[0]['kind'] if pending else 'up-to-date'
    return {
        'verdict': verdict,
        'pinned_debian_source': pinned,
        'debian_unstable_source': debian,
        'mozilla_latest_release': mozilla,
        'mozilla_last_release_date': mozilla_document.get('LAST_RELEASE_DATE'),
        'mozilla_next_release_date': mozilla_document.get('NEXT_RELEASE_DATE'),
        'pending': pending,
        'sources': {'debian': DEBIAN_URL, 'mozilla': MOZILLA_URL},
    }


def fetch(url, timeout):
    request = urllib.request.Request(url, headers={'Accept': 'application/json',
                                                   'User-Agent': 'firefox-source-monitor'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--pin', type=Path, default=HERE / 'source-pin.json')
    parser.add_argument('--debian-json', type=Path, help='recorded Debian response instead of the network')
    parser.add_argument('--mozilla-json', type=Path, help='recorded Mozilla response instead of the network')
    parser.add_argument('--timeout', type=float, default=30)
    args = parser.parse_args(argv)
    try:
        pin = json.loads(args.pin.read_text())
        debian = (json.loads(args.debian_json.read_text()) if args.debian_json
                  else fetch(DEBIAN_URL, args.timeout))
        mozilla = (json.loads(args.mozilla_json.read_text()) if args.mozilla_json
                   else fetch(MOZILLA_URL, args.timeout))
        result = evaluate(pin, debian, mozilla)
    except (OSError, ValueError, KeyError, TypeError) as error:
        result = {'verdict': 'error', 'error': f'{type(error).__name__}: {error}',
                  'sources': {'debian': DEBIAN_URL, 'mozilla': MOZILLA_URL}}
    print(json.dumps(result, indent=2, sort_keys=True))
    return {'up-to-date': 0, 'error': 2}.get(result['verdict'], 1)


if __name__ == '__main__':
    sys.exit(main())
