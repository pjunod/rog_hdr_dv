#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Consumer pin re-releases: control rewriting, record validation and repacks."""
import errno
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'packaging/gstreamer-gtk-dovi'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


repack = load('repack_consumers', FOLDER / 'repack-consumers.py')
managed = load('managed_for_repack', ROOT / 'packaging/ubuntu/managed.py')

PINS = {
    'libgstgtk-dovi-core0': '0.1.0+rogdv11',
    'gstreamer1.0-gtk-dovi': '0.1.0+rogdv11',
    'gstreamer1.0-plugins-bad': '1.28.6-1ubuntu1+rogdv11',
    'gstreamer1.0-gtk4': '0.15.2-1ubuntu2+rogdv5.8+depfix2',
}

SINK = '''Package: gstreamer1.0-gtk4
Source: rust-gst-plugin-gtk4
Version: 0.15.2-1ubuntu2+rogdv5.8
Architecture: amd64
Maintainer: Example <example@example.invalid>
Depends: libgstgtk-dovi-core0 (= 0.1.0+rogdv10), libc6 (>= 2.39),
 libgtk-4-1 (>= 4.24), gstreamer1.0-plugins-base | gstreamer1.0-plugins-bad (= 1.28.6-1ubuntu1+rogdv10)
Description: GTK sink
 Long text mentioning libgstgtk-dovi-core0 (= 0.1.0+rogdv10).
'''

SHOWTIME = '''Package: showtime
Version: 50.0-2+rogdv5.15
Architecture: all
Depends: gstreamer1.0-gtk4 (= 0.15.2-1ubuntu2+rogdv5.8), gstreamer1.0-gtk-dovi (= 0.1.0+rogdv10),
 gstreamer1.0-plugins-bad (= 1.28.6-1ubuntu1+rogdv10), python3
Pre-Depends: libgstgtk-dovi-core0 (= 0.1.0+rogdv10)
Description: video player
'''


class ReleaseControl(unittest.TestCase):
    def test_exact_managed_pins_and_version_are_rewritten(self):
        text = repack.release_control(SHOWTIME, '50.0-2+rogdv5.15+depfix3', PINS)
        fields = repack.parse_control(text)
        self.assertEqual(fields['Version'], '50.0-2+rogdv5.15+depfix3')
        self.assertEqual(fields['Depends'], (
            'gstreamer1.0-gtk4 (= 0.15.2-1ubuntu2+rogdv5.8+depfix2), '
            'gstreamer1.0-gtk-dovi (= 0.1.0+rogdv11), '
            'gstreamer1.0-plugins-bad (= 1.28.6-1ubuntu1+rogdv11), python3'))
        self.assertEqual(fields['Pre-Depends'], 'libgstgtk-dovi-core0 (= 0.1.0+rogdv11)')
        self.assertTrue(text.endswith('\n'))

    def test_other_relations_and_fields_are_unchanged(self):
        text = repack.release_control(SINK, '0.15.2-1ubuntu2+rogdv5.8+depfix2', PINS)
        self.assertIn('libc6 (>= 2.39),\n libgtk-4-1 (>= 4.24), ', text)
        self.assertIn('gstreamer1.0-plugins-base | gstreamer1.0-plugins-bad (= 1.28.6-1ubuntu1+rogdv10)', text)
        self.assertIn('libgstgtk-dovi-core0 (= 0.1.0+rogdv11), libc6', text)
        self.assertIn('Long text mentioning libgstgtk-dovi-core0 (= 0.1.0+rogdv10).', text)
        before = [l for l in SINK.splitlines() if l.startswith(('Source', 'Maintainer', 'Architecture'))]
        for line in before:
            self.assertIn(line, text.splitlines())

    def test_minimum_operator_changes_only_named_exact_relations(self):
        fields = repack.parse_control(repack.release_control(
            SHOWTIME, '50.0-2+rogdv5.15+depfix3', PINS, ['gstreamer1.0-plugins-bad']))
        self.assertEqual(fields['Depends'], (
            'gstreamer1.0-gtk4 (= 0.15.2-1ubuntu2+rogdv5.8+depfix2), '
            'gstreamer1.0-gtk-dovi (= 0.1.0+rogdv11), '
            'gstreamer1.0-plugins-bad (>= 1.28.6-1ubuntu1+rogdv11), python3'))
        self.assertEqual(fields['Pre-Depends'], 'libgstgtk-dovi-core0 (= 0.1.0+rogdv11)')

    def test_missing_fields_are_refused(self):
        for field in ('Depends', 'Version', 'Package'):
            stanza = '\n'.join(l for l in SINK.splitlines() if not l.startswith(field + ':'))
            with self.assertRaises(repack.PreparationError):
                repack.release_control(stanza, '1', PINS)


class RecordedReleases(unittest.TestCase):
    def test_real_file_is_accepted(self):
        releases = repack.consumer_releases()
        self.assertEqual(releases['showtime']['release']['version'], '50.0-2+rogdv5.18+depfix2')
        sink = releases['rust-gst-plugin-gtk4']
        self.assertEqual(sink['release']['input']['version'], '0.15.2-1ubuntu2+rogdv5.8+depfix4')
        pins = repack.current_pins()
        self.assertEqual(pins['libgstgtk-dovi-core0'], repack.recipe.CORE_VERSION)
        self.assertEqual(pins['gstreamer1.0-gtk4'], '0.15.2-1ubuntu2+rogdv5.8+depfix4+ccm001')
        self.assertEqual(pins['libgtk-4-1'], '4.24.1+ds-1+rogdv7')
        self.assertEqual(pins['gstreamer1.0-plugins-bad'], '1.28.6-1ubuntu1+rogdv13')

    def test_cohort_releases_sort_after_their_base_release(self):
        base = '1-1+rogdv5'
        order = [base + suffix for suffix in ('+depfix1', '+depfix2', '+depfix2+ccm001', '+depfix2+ccm002', '+depfix3')]
        numbers = [repack._release_number(base, version) for version in order]
        self.assertEqual(numbers, sorted(set(numbers)))
        for version in (base, base + '+ccm001', base + '+depfix2+ccm1', base + '+depfix2+other', base + '+depfix2+ccm001+x'):
            self.assertFalse(repack._release_number(base, version), version)

    def test_release_built_elsewhere_is_never_rebuilt_under_its_version(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(repack.PreparationError, 'published archive'):
                repack.repack('rust-gst-plugin-gtk4', Path(directory) / 'absent.deb', Path(directory) / 'out')
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_minimum_pins_never_replace_a_current_version(self):
        pins = repack.current_pins()
        floors = repack.consumer_releases()['showtime']['release']
        self.assertIn('gstreamer1.0-plugins-bad', floors['minimum_pins'])
        self.assertNotEqual(floors['pins']['gstreamer1.0-plugins-bad'], pins['gstreamer1.0-plugins-bad'])

    def test_historical_release_retains_its_original_pins(self):
        rollback = repack._recorded('showtime', '50.0-2+rogdv5.16+depfix1')
        self.assertEqual(rollback['release']['deb_sha256'],
                         'efde9bb2edb0b18ad7dfa8f38aeae4347f22f004379b2d8801cb438f7b00a700')
        entry = repack._recorded('showtime', '50.0-2+rogdv5.15+depfix3')
        self.assertEqual(entry['base']['version'], '50.0-2+rogdv5.15')
        self.assertEqual(entry['release']['pins']['libgtk-4-1'], '4.24.1+ds-1+rogdv6')
        self.assertEqual(entry['release']['pins']['gstreamer1.0-gtk4'], PINS['gstreamer1.0-gtk4'])
        with self.assertRaises(repack.PreparationError):
            repack._recorded('showtime', '50.0-2+rogdv5.16+depfix2')

    def mutated(self, change):
        data = json.loads((FOLDER / 'package-inputs/consumer-releases.json').read_text())
        change(data['releases'])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'consumer-releases.json'
            path.write_text(json.dumps(data))
            original, repack.RELEASES = repack.RELEASES, path
            try:
                return repack.consumer_releases()
            finally:
                repack.RELEASES = original

    def test_malformed_records_are_refused(self):
        def version(r): r['showtime']['release']['version'] = '50.0-2+rogdv5.15+fix3'
        def zero(r): r['showtime']['release']['version'] = '50.0-2+rogdv5.15+depfix0'
        def sha(r): r['showtime']['base']['deb_sha256'] = 'A' * 64
        def receipt(r): r['showtime']['release']['receipt'] = '../evidence/x.json'
        def missing(r): r['showtime']['release']['receipt'] = 'evidence/does-not-exist.json'
        def name(r): r['showtime']['package'] = 'other'
        def predecessor(r): r['rust-gst-plugin-gtk4']['release']['input']['deb_sha256'] = '9' * 64
        for change in (version, zero, sha, receipt, missing, name, predecessor):
            with self.subTest(change=change.__name__), self.assertRaises(repack.PreparationError):
                self.mutated(change)

    def test_publisher_uses_recorded_release_versions(self):
        self.assertEqual(managed.expected_version('rust-gst-plugin-gtk4', {}),
                         '0.15.2-1ubuntu2+rogdv5.8+depfix4+ccm001')
        self.assertEqual(managed.expected_version('showtime', {}), '50.0-2+rogdv5.18+depfix2')

    def test_an_unreleased_gtk_candidate_does_not_replace_the_released_version(self):
        manifest = json.loads((ROOT / 'packaging/delivery/manifest.json').read_text())
        released = next(e['version'] for e in manifest['packages'] if e['source'] == 'gtk4')
        self.assertEqual(managed.expected_version('gtk4', managed.families()['gtk4']), released)


class AtomicArchivePublication(unittest.TestCase):
    def test_failed_flush_leaves_no_partial_archive_or_staging_file(self):
        archive = b'pinned archive bytes'
        digest = hashlib.sha256(archive).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / 'candidate.deb'
            with unittest.mock.patch.object(repack.os, 'fsync', side_effect=OSError(errno.ENOSPC, 'disk full')):
                with self.assertRaises(OSError) as error:
                    repack._publish_archive(destination, archive, digest)
            self.assertEqual(error.exception.errno, errno.ENOSPC)
            self.assertEqual(list(Path(directory).iterdir()), [])
            repack._publish_archive(destination, archive, digest)
            self.assertEqual(destination.read_bytes(), archive)

    def test_matching_concurrent_publish_reuses_the_winner(self):
        archive = b'pinned archive bytes'
        digest = hashlib.sha256(archive).hexdigest()
        link = repack.os.link

        def concurrent_link(staged, output):
            link(staged, output)
            raise FileExistsError(output)

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / 'candidate.deb'
            with unittest.mock.patch.object(repack.os, 'link', side_effect=concurrent_link):
                repack._publish_archive(destination, archive, digest)
            self.assertEqual(destination.read_bytes(), archive)
            self.assertEqual(list(Path(directory).iterdir()), [destination])


@unittest.skipUnless(shutil.which('dpkg-deb'), 'dpkg-deb is required')
class RepackRoundTrip(unittest.TestCase):
    def build(self, root, name, control, payload):
        tree = root / name
        (tree / 'DEBIAN').mkdir(parents=True)
        (tree / 'DEBIAN').chmod(0o755)
        (tree / 'DEBIAN/control').write_text(control)
        script = tree / 'DEBIAN/postinst'
        script.write_text('#!/bin/sh\nexit 0\n')
        script.chmod(0o755)
        (tree / 'usr/share/demo').mkdir(parents=True)
        (tree / 'usr/share/demo/file').write_text(payload)
        output = root / f'{name}.deb'
        subprocess.run(['dpkg-deb', '--root-owner-group', '--build', str(tree), str(output)],
                       check=True, stdout=subprocess.DEVNULL)
        return output

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        control = SHOWTIME + 'Maintainer: Example <example@example.invalid>\n'
        self.base = self.build(self.root, 'base', control, 'payload\n')
        base_sha = hashlib.sha256(self.base.read_bytes()).hexdigest()
        releases = repack.consumer_releases()
        current = dict(releases['showtime'])
        current['history'] = [
            {**item, 'base': {**item['base'], 'deb_sha256': base_sha}}
            if item['release']['version'] == '50.0-2+rogdv5.15+depfix3' else item
            for item in current['history']
        ]
        self.patcher = unittest.mock.patch.object(
            repack, 'consumer_releases', lambda: dict(releases, showtime=current))
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.legacy = '50.0-2+rogdv5.15+depfix3'

    def test_repack_then_verify(self):
        output = repack.repack('showtime', self.base, self.root / 'out', self.legacy)
        self.assertEqual(output.name, 'showtime_50.0-2+rogdv5.15+depfix3_all.deb')
        fields = repack.parse_control(repack._dpkg_field_text(output))
        self.assertEqual(fields['Version'], '50.0-2+rogdv5.15+depfix3')
        repack.verify('showtime', self.base, output, version=self.legacy)
        with self.assertRaises(repack.PreparationError):
            repack.verify('showtime', self.base, output, recorded=True, version=self.legacy)

    def test_verify_refuses_different_payload_or_base(self):
        output = repack.repack('showtime', self.base, self.root / 'out', self.legacy)
        other = self.build(self.root, 'other', SHOWTIME, 'changed\n')
        with self.assertRaises(repack.PreparationError):
            repack.verify('showtime', other, output, version=self.legacy)
        tampered = self.build(self.root, 'tampered', repack.release_control(
            SHOWTIME, '50.0-2+rogdv5.15+depfix3', repack.current_pins()), 'changed\n')
        with self.assertRaises(repack.PreparationError):
            repack.verify('showtime', self.base, tampered, version=self.legacy)
        wrong_control = self.build(self.root, 'wrong', SHOWTIME, 'payload\n')
        with self.assertRaises(repack.PreparationError):
            repack.verify('showtime', self.base, wrong_control, version=self.legacy)

    def test_control_member_repack_preserves_scripts_and_compressed_payload(self):
        releases = repack.consumer_releases()
        entry = releases['showtime']
        entry['release']['input']['deb_sha256'] = repack._sha256_file(self.base)
        release = entry['release']
        expected = repack._control_member_repack(self.base, release)
        release['deb_sha256'] = hashlib.sha256(expected).hexdigest()
        with unittest.mock.patch.object(repack, 'consumer_releases', return_value=releases):
            output = repack.repack('showtime', self.base, self.root / 'raw')
            inode = output.stat().st_ino
            self.assertEqual(repack.repack('showtime', self.base, output.parent), output)
            self.assertEqual(output.stat().st_ino, inode)
            repeat = repack.repack('showtime', self.base, self.root / 'repeat')
            self.assertEqual(output.read_bytes(), repeat.read_bytes())
            repack.verify('showtime', self.base, output, recorded=True)
            before = repack._ar_records(self.base.read_bytes())
            after = repack._ar_records(output.read_bytes())
            self.assertEqual((after[0], after[2]), (before[0], before[2]))
            candidate = bytearray(output.read_bytes())
            candidate[-1] ^= 1
            output.write_bytes(candidate)
            with self.assertRaises(repack.PreparationError):
                repack.verify('showtime', self.base, output)
            with self.assertRaises(repack.PreparationError):
                repack.repack('showtime', self.base, output.parent)
            self.assertEqual(output.read_bytes(), candidate)
            self.assertEqual(list(output.parent.iterdir()), [output])


if __name__ == '__main__':
    unittest.main()
