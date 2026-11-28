#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Prepare pinned Debian firefox source; no download, compilation or installation.

Order: authenticate every input, extract the pinned orig and debian archives
into a new directory, apply Debian's own quilt series, then the reviewed
Dolby Vision series as further quilt patches, then the Ubuntu packaging
overlay. Any mismatch refuses before the next step.
"""
import argparse
import hashlib
import json
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PRODUCT_SUBDIR = 'rog-dolby-vision'


class VerificationError(Exception):
    pass


def run(command, cwd, **kwargs):
    subprocess.run(command, cwd=cwd, check=True, **kwargs)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def verify_archives(pin, downloads):
    """Size and SHA256 of the descriptor, orig and debian archives."""
    for name, record in pin['debian_source_files'].items():
        path = downloads / name
        if path.is_symlink() or not path.is_file():
            raise VerificationError('keep the authenticated ' + name + ' as a regular file in ' + str(downloads))
        if path.stat().st_size != record['size'] or sha256(path) != record['sha256']:
            raise VerificationError(name + ' differs from the pinned Debian source')
    # The descriptor's own checksum list must name the same archives: the
    # descriptor is the record a signature check authenticates.
    dsc = (downloads / (pin['source_package'] + '_' + pin['source_version'] + '.dsc')).read_text()
    block = dsc.split('Checksums-Sha256:', 1)
    if len(block) != 2:
        raise VerificationError('descriptor has no Checksums-Sha256 field')
    listed = {}
    for line in block[1].splitlines()[1:]:
        if not line.startswith(' '):
            break
        digest, size, name = line.split()
        listed[name] = (digest, int(size))
    for name, record in pin['debian_source_files'].items():
        if name.endswith('.dsc'):
            continue
        if listed.get(name) != (record['sha256'], record['size']):
            raise VerificationError('descriptor does not list the pinned ' + name)
    l10n = [name for name in listed if '.orig-l10n-' in name]
    if len(l10n) != pin['l10n_components']['count']:
        raise VerificationError('descriptor l10n component count differs from the pin')


def product_patches(pin, series):
    """Authenticate the complete ordered product series before any mutation."""
    records = pin.get('product_patch_series') or []
    if not records:
        raise VerificationError('the Dolby Vision series is not pinned yet; '
                                'record every patch name and SHA256 in source-pin.json first')
    names = []
    for record in records:
        if (set(record) != {'name', 'sha256'}
                or not isinstance(record['name'], str)
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*[.]patch', record['name'])
                or not isinstance(record['sha256'], str)
                or not re.fullmatch(r'[0-9a-f]{64}', record['sha256'])):
            raise VerificationError('invalid reviewed product patch manifest')
        names.append(record['name'])
    if len(set(names)) != len(names):
        raise VerificationError('reviewed product patch manifest is duplicated')
    if series.is_symlink() or not series.is_file():
        raise VerificationError('product series must be a regular file')
    # No quilt options, comments, traversal, duplicates or reordered components.
    if series.read_text().splitlines() != names:
        raise VerificationError('product series differs from reviewed names and order')
    patches = [series.parent / name for name in names]
    for file, record in zip(patches, records):
        if file.is_symlink() or not file.is_file():
            raise VerificationError('product patch must be a regular file: ' + str(file))
        if sha256(file) != record['sha256']:
            raise VerificationError('product patch differs from reviewed source pin: ' + record['name'])
    return patches


def debian_series(source):
    lines = [line.strip() for line in (source / 'debian/patches/series').read_text().splitlines()]
    entries = [line for line in lines if line and not line.startswith('#')]
    for entry in entries:
        if len(entry.split()) != 1 or entry.startswith('/') or '..' in Path(entry).parts:
            raise VerificationError('unexpected entry in Debian series: ' + entry)
    return entries


def quilt(source, *args):
    env = dict(os.environ, QUILT_PATCHES='debian/patches', QUILT_PC='.pc')
    run(['quilt', '--quiltrc', '/dev/null', *args], source, env=env)


def control_stanzas(text):
    return [stanza for stanza in text.split('\n\n') if stanza.strip()]


def field(stanza, name):
    match = re.search(r'^' + re.escape(name) + r':(.*(?:\n[ \t].*)*)', stanza, re.MULTILINE)
    if match is None:
        return []
    return [item.strip() for item in match[1].replace('\n', ' ').split(',') if item.strip()]


def verify_prepared(source, pin):
    """Static checks of the overlay result; they do not replace a build."""
    first = (source / 'debian/changelog').read_text().splitlines()[0]
    expected = f"{pin['source_package']} ({pin['package_version']}) {pin['distribution']}; urgency=medium"
    if first != expected:
        raise VerificationError('unexpected changelog head: ' + first)
    rules = (source / 'debian/rules').read_text()
    if not re.search(r'^USE_SYSTEM_NSS =$', rules, re.MULTILINE):
        raise VerificationError('rules do not select the bundled NSS')
    stanzas = control_stanzas((source / 'debian/control').read_text())
    build = field(stanzas[0], 'Build-Depends')
    if pin['core_build_dependency'] not in build or any(item.startswith('libnss3-dev') for item in build):
        raise VerificationError('control Build-Depends do not match the bundled-NSS core build')
    browser = [stanza for stanza in stanzas if re.search(r'^Package: firefox$', stanza, re.MULTILINE)]
    if len(browser) != 1:
        raise VerificationError('control does not contain exactly one firefox package')
    depends = field(browser[0], 'Depends')
    if pin['core_runtime_dependency'] not in depends or any(item.startswith('libnss3') for item in depends):
        raise VerificationError('firefox Depends do not match the bundled-NSS core runtime')


def prepare(downloads, source, product_series):
    downloads = downloads.resolve()
    pin = json.loads((HERE / 'source-pin.json').read_text())
    if sha256(HERE / 'ubuntu-packaging.diff') != pin['overlay_sha256']:
        raise VerificationError('packaging overlay differs from the pin')
    patches = product_patches(pin, product_series)
    verify_archives(pin, downloads)
    if source.exists() or source.is_symlink():
        raise VerificationError('source directory exists; prepare into a fresh path')
    source.mkdir()
    source = source.resolve()
    upstream = pin['upstream_version']
    # GNU tar refuses absolute and parent-relative members by default.
    run(['tar', '--no-same-owner', '--strip-components=1', '-xf',
         str(downloads / f"firefox_{upstream}.orig.tar.xz")], source)
    if (source / 'debian').exists():
        raise VerificationError('orig archive unexpectedly contains debian/')
    run(['tar', '--no-same-owner', '-xf',
         str(downloads / f"firefox_{pin['source_version']}.debian.tar.xz")], source)
    for name, digest in pin['packaging_inputs_sha256'].items():
        if sha256(source / name) != digest:
            raise VerificationError('Debian ' + name + ' differs from the overlay base')
    series = debian_series(source)
    if len(series) != pin['debian_patch_count']:
        raise VerificationError(f'Debian series has {len(series)} patches, pin records {pin["debian_patch_count"]}')
    # Debian's own series first, exactly as dpkg-source -x would apply it.
    quilt(source, 'push', '-a', '--fuzz=0')
    # Then the reviewed Dolby Vision series, as ordinary quilt patches that
    # keep their own headers and authorship.
    target = source / 'debian/patches' / PRODUCT_SUBDIR
    if target.exists():
        raise VerificationError('Debian already has debian/patches/' + PRODUCT_SUBDIR)
    target.mkdir()
    with open(source / 'debian/patches/series', 'a') as handle:
        for patch in patches:
            shutil.copyfile(patch, target / patch.name)
            handle.write(PRODUCT_SUBDIR + '/' + patch.name + '\n')
    quilt(source, 'push', '-a', '--fuzz=0')
    applied = (source / '.pc/applied-patches').read_text().splitlines()
    if applied != series + [PRODUCT_SUBDIR + '/' + patch.name for patch in patches]:
        raise VerificationError('applied quilt state differs from Debian then product order')
    # The overlay changes only debian/ files pinned above.
    run(['patch', '--batch', '--forward', '-p1', '-i', str(HERE / 'ubuntu-packaging.diff')], source)
    verify_prepared(source, pin)
    print(f'Prepared firefox {pin["package_version"]}: {len(series)} Debian and {len(patches)} '
          'Dolby Vision patches applied. Nothing was downloaded, compiled or installed.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--downloads', required=True, type=Path,
                        help='directory holding the pinned .dsc, orig and debian archives')
    parser.add_argument('--source', required=True, type=Path,
                        help='new directory to prepare; must not exist')
    parser.add_argument('--product-series', required=True, type=Path,
                        help='patches/firefox-dolby-vision/series; patch files must be adjacent')
    args = parser.parse_args()
    prepare(args.downloads, args.source, args.product_series)


if __name__ == '__main__':
    try:
        main()
    except (VerificationError, subprocess.CalledProcessError, OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f'Firefox source preparation refused: {error}')
