#!/usr/bin/env python3
"""The Ubuntu sources that CI rebuilds from a patch series, one at a time.

series-builds.json names them. The delivery manifest gives the version to
build, its binaries and its patch directory; sources.json gives the Ubuntu
source version the patches were reviewed against. `state`, `fetch` and
`compare` run in a signed-feed.sh container.
"""
import argparse
import functools
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

import managed
import delivery

BUILDS = Path(__file__).resolve().parent / 'series-builds.json'
LOCK = BUILDS.with_name('series-patches.lock')
PROJECT_VERSION = re.compile(r'\+rog|\+nativehdr|private')


def builds():
    entries = {e['source']: e for e in delivery.load_manifest(managed.MANIFEST)['packages']}
    pins = {e['component']: e for e in json.loads((managed.ROOT / 'sources.json').read_text())['series']}
    versions = [e['version'] for e in entries.values() if e['project'] == 'rog_hdr_dv']
    owners = {name: e['source'] for e in entries.values() for name in e['binaries']}
    result = {}
    for source, recipe in json.loads(BUILDS.read_text()).items():
        entry = entries[source]
        packages = {(name, arch) for name in entry['binaries']
                    for arch in delivery.binary_architectures(entry, name)}
        if 'i386' in {arch for _, arch in packages}:
            raise ValueError(f'{source}: an i386 package needs its own build')
        pin = pins[Path(entry['reconcile_with']).name]
        version, ubuntu = entry['version'], pin['source_origin']['version']
        candidate = pin.get('candidate_package_version')
        # The version must belong to the pinned Ubuntu source: raised alone, it
        # would hide Ubuntu's newer package behind a build of the old one.
        if version != candidate if candidate else not version.startswith(ubuntu + '+'):
            raise ValueError(f'{source}: {version} does not match the source reviewed in sources.json ({candidate or ubuntu})')
        if versions.count(version) != 1:
            raise ValueError(f'{source}: another source has version {version}; release tags name only the version')
        result[source] = {'version': version, 'ubuntu': ubuntu,
                          'patches': entry['reconcile_with'], 'packages': sorted(packages),
                          'options': recipe['options'], 'directory': recipe.get('directory', ''),
                          'strip_translations': recipe.get('strip_translations', ''),
                          'with': recipe.get('with', []),
                          'needs': sorted({owners[name] for name in recipe.get('with', [])})}
    return result


def digest(build):
    """Of the patches a build applies, in order."""
    directory = managed.ROOT / build['patches']
    total = hashlib.sha256()
    for name in (directory / 'series').read_text().splitlines():
        if name.strip() and not name.startswith('#'):
            total.update((directory / name.strip()).read_bytes())
    return total.hexdigest()


def lock(write=False):
    """Patches may change only together with the version, or CI never ships them."""
    current = {source: [build['version'], digest(build)] for source, build in builds().items()}
    recorded = dict((line.split(' ')[0], line.split(' ')[1:]) for line in LOCK.read_text().splitlines()) if LOCK.exists() else {}
    for source, (version, patches) in current.items():
        old = recorded.get(source)
        if old and old[0] == version and old[1] != patches:
            raise ValueError(f'{source}: its patches changed; raise its version in the delivery manifest')
    if write:
        LOCK.write_text(''.join(f'{s} {v} {d}\n' for s, (v, d) in sorted(current.items())))
    elif current != recorded:
        raise ValueError('packaging/ubuntu/series-patches.lock is out of date; run packaging/ubuntu/series.py lock')


def served(index, source, build):
    """Whether the feed has every package of this version."""
    return set(build['packages']) <= {
        (row['Package'], row['Architecture']) for row in index
        if row['Version'] == build['version'] and managed.source_matches(row, source, build['version'])}


def missing_needs(index, build):
    """Sources whose manifest version must be served before this one can build."""
    entries = {e['source']: e for e in delivery.load_manifest(managed.MANIFEST)['packages']}
    return [need for need in build['needs'] if not any(
        row['Version'] == entries[need]['version'] and managed.source_matches(row, need, row['Version'])
        for row in index)]


def served_version(index, name):
    """The newest served NAME=VERSION, or None."""
    newer = functools.cmp_to_key(lambda a, b: 1 if subprocess.run(['dpkg', '--compare-versions', a, 'gt', b]).returncode == 0 else -1)
    versions = {row['Version'] for row in index if row['Package'] == name}
    return f'{name}={max(versions, key=newer)}' if versions else None


def download(directory, packages):
    if packages:
        subprocess.run(['apt-get', '-qq', '-o', 'APT::Sandbox::User=root', 'download', *packages],
                       cwd=directory, check=True, stdout=sys.stderr)


def project_packages(simulation):
    """NAME=VERSION of each project build that a simulated install would add."""
    found = re.findall(r'^Inst (\S+) (?:\[[^\]]+\] )?\((\S+)', simulation, re.M)
    return [f'{name}={version}' for name, version in found if PROJECT_VERSION.search(version)]


def contents(path):
    """Dependency fields and shipped paths; build IDs change with every build."""
    listing = managed.run('dpkg-deb', '-c', str(path))
    paths = {' '.join(line.split()[5:]) for line in listing.splitlines() if not line.startswith('d')}
    control = managed.records(managed.run('dpkg-deb', '-f', str(path)))[0]
    fields = {k: control.get(k) for k in ('Pre-Depends', 'Depends', 'Recommends', 'Provides', 'Conflicts', 'Breaks', 'Replaces')}
    return fields, {p for p in paths if '/.build-id/' not in p}


def compare(new, old):
    """Lines describing how the packages in directory NEW differ from OLD's."""
    lines = []
    for path in sorted(Path(new).glob('*.deb')):
        name = path.name.split('_')[0]
        before = list(Path(old).glob(f'{name}_*.deb'))
        if not before:
            lines.append(f'{name}: not in the feed')
            continue
        (fields, files), (old_fields, old_files) = contents(path), contents(before[0])
        lines += [f'{name}: {k}: {old_fields[k]} -> {v}' for k, v in fields.items() if v != old_fields[k]]
        lines += [f'{name}: adds {p}' for p in sorted(files - old_files)]
        lines += [f'{name}: lacks {p}' for p in sorted(old_files - files)]
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('field').add_argument('names', nargs=2, metavar=('SOURCE', 'FIELD'))
    sub.add_parser('state').add_argument('registry')
    fetch = sub.add_parser('fetch')
    fetch.add_argument('source')
    fetch.add_argument('directory')
    diff = sub.add_parser('compare', help='how the packages in directory NEW differ from the served ones')
    diff.add_argument('registry')
    diff.add_argument('new')
    diff.add_argument('old', help='an empty directory')
    sub.add_parser('lock')
    args = parser.parse_args()
    if args.command == 'compare':
        index = managed.authenticated_project_index(args.registry)
        names = {path.name.split('_')[0] for path in Path(args.new).glob('*.deb')}
        download(args.old, sorted(filter(None, (served_version(index, name) for name in names))))
        print('\n'.join(compare(args.new, args.old)) or 'same paths and dependencies as the served packages')
        return
    if args.command == 'lock':
        lock(write=True)
        return
    data = builds()
    if args.command == 'field':
        value = data[args.names[0]][args.names[1]]
        print(value if isinstance(value, str) else ' '.join(v if isinstance(v, str) else v[0] for v in value))
    elif args.command == 'state':
        index = managed.authenticated_project_index(args.registry)
        for source, build in data.items():
            waiting = missing_needs(index, build)
            print(source, build['version'], 'served' if served(index, source, build) else
                  'waits:' + ','.join(waiting) if waiting else 'absent')
    elif args.command == 'fetch':
        download(args.directory, project_packages(managed.run(
            'apt-get', '-s', 'install', '--no-install-recommends', *data[args.source]['with'])))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        print(f'series.py: {error}', file=sys.stderr)
        sys.exit(1)
