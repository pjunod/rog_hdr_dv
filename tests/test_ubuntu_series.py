import json
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'packaging/ubuntu'))
import series  # noqa: E402


class SeriesBuilds(unittest.TestCase):
    def test_every_recipe_resolves_to_a_reviewed_patched_version(self):
        builds = series.builds()
        self.assertEqual(set(builds), set(json.loads(series.BUILDS.read_text())))
        for source, build in builds.items():
            self.assertRegex(build['version'], series.PROJECT_VERSION, source)
            self.assertTrue((ROOT / build['patches'] / 'series').is_file(), source)
            self.assertTrue(build['ubuntu'] and build['packages'], source)

    def test_a_version_must_match_the_reviewed_source_and_be_unique(self):
        manifest = series.delivery.load_manifest(series.managed.MANIFEST)
        entries = {e['source']: e for e in manifest['packages']}
        with mock.patch.object(series.delivery, 'load_manifest', lambda path: manifest):
            for source, version in (('gst-plugins-good1.0', '1.28.8-1ubuntu0.1+rogdv5'),
                                    ('rust-dolby-vision', '3.3.3-1+rogdv1')):
                with mock.patch.dict(entries[source], version=version), \
                        self.assertRaisesRegex(ValueError, 'does not match the source reviewed'):
                    series.builds()
            with mock.patch.dict(entries['mpv'], version=entries['loupe']['version']), \
                    self.assertRaisesRegex(ValueError, 'another source has version'):
                series.builds()

    def test_patches_change_only_with_the_version(self):
        series.lock()
        with mock.patch.object(series, 'digest', lambda build: 'changed'), \
                self.assertRaisesRegex(ValueError, 'raise its version'):
            series.lock()

    def test_a_source_waits_until_its_new_dependency_is_served(self):
        build = series.builds()['gst-plugins-good1.0']
        self.assertEqual(build['needs'], ['gst-plugins-base1.0'])
        base = series.builds()['gst-plugins-base1.0']['version']
        row = {'Package': 'x', 'Source': 'gst-plugins-base1.0', 'Version': base}
        self.assertEqual(series.missing_needs([row], build), [])
        self.assertEqual(series.missing_needs([{**row, 'Version': 'older'}], build), ['gst-plugins-base1.0'])

    def test_served_needs_every_package_of_the_exact_source_version(self):
        build = {'version': '1-1+rogdv2', 'packages': [('a', 'amd64'), ('b', 'all')]}
        rows = [{'Package': 'a', 'Source': 's', 'Version': '1-1+rogdv2', 'Architecture': 'amd64'},
                {'Package': 'b', 'Source': 's', 'Version': '1-1+rogdv2', 'Architecture': 'all'}]
        self.assertTrue(series.served(rows, 's', build))
        self.assertFalse(series.served(rows[:1], 's', build))
        self.assertFalse(series.served([rows[0], {**rows[1], 'Version': '1-1+rogdv1'}], 's', build))
        self.assertFalse(series.served([rows[0], {**rows[1], 'Source': 'other'}], 's', build))

    def test_only_project_builds_are_fetched_from_the_feed(self):
        simulation = '''Inst libfoo (1.2-3 Ubuntu:26.10/stonking [amd64])
Inst libgst-dev (1.28.7-1+rogdv4.ubuntu0.3 rog-hdr:stonking [amd64])
Inst libold [1.0] (1.0+nativehdr3 rog-hdr:stonking [all])
Conf libgst-dev (1.28.7-1+rogdv4.ubuntu0.3 rog-hdr:stonking [amd64])
'''
        self.assertEqual(series.project_packages(simulation),
                         ['libgst-dev=1.28.7-1+rogdv4.ubuntu0.3', 'libold=1.0+nativehdr3'])

    def test_compare_reports_dependency_and_file_changes(self):
        found = {'new/a_2_amd64.deb': ({'Depends': 'x (>= 2)'}, {'./usr/a', './usr/new'}),
                 'old/a_1_amd64.deb': ({'Depends': 'x'}, {'./usr/a', './usr/gone'})}
        with mock.patch.object(series, 'contents', lambda p: found[str(p)]), \
                mock.patch.object(Path, 'glob', lambda self, pattern: [Path(k) for k in found if k.startswith(f'{self}/')]):
            self.assertEqual(series.compare('new', 'old'), [
                'a: Depends: x -> x (>= 2)', 'a: adds ./usr/new', 'a: lacks ./usr/gone'])


if __name__ == '__main__':
    unittest.main()
