#!/usr/bin/env python3
"""The Ubuntu sources that CI rebuilds from a patch series, one at a time.

series-builds.json names them. The delivery manifest gives the version to
build, its binaries and its patch directory; sources.json gives the Ubuntu
source version the patches were reviewed against. `state`, `fetch` and
`compare` run in a signed-feed.sh container.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

import managed
import delivery

BUILDS = Path(__file__).resolve().parent / 'series-builds.json'
PROJECT_VERSION = re.compile(r'\+rog|\+nativehdr|private')


def builds():
    entries = {e['source']: e for e in delivery.load_manifest(managed.MANIFEST)['packages']}
    pins = {e['component']: e for e in json.loads((managed.ROOT / 'sources.json').read_text())['series']}
    result = {}
    for source, recipe in json.loads(BUILDS.read_text()).items():
        entry = entries[source]
        packages = {(name, arch) for name in entry['binaries']
                    for arch in delivery.binary_architectures(entry, name)}
        if 'i386' in {arch for _, arch in packages}:
            raise ValueError(f'{source}: an i386 package needs its own build')
        origin = pins[Path(entry['reconcile_with']).name]['source_origin']
        result[source] = {'version': entry['version'], 'ubuntu': origin['version'],
                          'patches': entry['reconcile_with'], 'packages': sorted(packages),
                          'options': recipe['options'], 'directory': recipe.get('directory', ''),
                          'strip_translations': recipe.get('strip_translations', ''),
                          'with': recipe.get('with', [])}
    return result


def served(index, source, build):
    """Whether the feed has every package of this version."""
    return set(build['packages']) <= {
        (row['Package'], row['Architecture']) for row in index
        if row['Version'] == build['version'] and managed.source_matches(row, source, build['version'])}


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
    diff = sub.add_parser('compare')
    diff.add_argument('new')
    diff.add_argument('old')
    args = parser.parse_args()
    if args.command == 'compare':
        print('\n'.join(compare(args.new, args.old)) or 'same files and dependencies as the served packages')
        return
    data = builds()
    if args.command == 'field':
        value = data[args.names[0]][args.names[1]]
        print(value if isinstance(value, str) else ' '.join(v if isinstance(v, str) else v[0] for v in value))
    elif args.command == 'state':
        index = managed.authenticated_project_index(args.registry)
        for source, build in data.items():
            print(source, build['version'], 'served' if served(index, source, build) else 'absent')
    elif args.command == 'fetch':
        wanted = project_packages(managed.run('apt-get', '-s', 'install', '--no-install-recommends', *data[args.source]['with']))
        subprocess.run(['apt-get', '-qq', '-o', 'APT::Sandbox::User=root', 'download', *wanted],
                       cwd=args.directory, check=True, stdout=sys.stderr)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        print(f'series.py: {error}', file=sys.stderr)
        sys.exit(1)
