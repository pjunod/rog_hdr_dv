#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Showtime source/packaging boundary controls.

Set SHOWTIME_PINNED_PLAY to the exact upstream play.py. The test reads its
sibling mpris.py unless SHOWTIME_PINNED_MPRIS names a separate fixture.
The original widgets may be supplied by SHOWTIME_PINNED_WIDGETS, which
defaults to the widgets directory next to play.py.
"""
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'packaging/gstreamer-gtk-dovi'
spec = importlib.util.spec_from_file_location('showtime_packages', FOLDER / 'prepare-ubuntu-packages.py')
packages = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packages)


class ShowtimeOverlayPackaging(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = os.environ.get('SHOWTIME_PINNED_PLAY')
        if not fixture:
            raise AssertionError('SHOWTIME_PINNED_PLAY must name authenticated upstream Showtime 50.0 play.py')
        play = Path(fixture)
        try:
            cls.upstream = play.read_bytes()
        except OSError as error:
            raise AssertionError(f'Cannot read Showtime play.py from SHOWTIME_PINNED_PLAY at {play}') from error
        provenance = json.loads((FOLDER / 'package-inputs/provenance.json').read_text())['showtime']
        cls.series = provenance['source_series']
        cls.mpris_series = provenance['mpris_series']
        cls.subtitle_series = provenance['subtitle_startup']
        cls.spinner_series = provenance['invisible_spinner']
        if hashlib.sha256(cls.upstream).hexdigest() != cls.series['upstream_play_sha256']:
            raise AssertionError(f'Showtime play.py at {play} does not match the pinned upstream source')
        override = os.environ.get('SHOWTIME_PINNED_MPRIS')
        mpris = Path(override) if override else play.resolve().with_name('mpris.py')
        try:
            cls.upstream_mpris = mpris.read_bytes()
        except OSError as error:
            raise AssertionError(
                f'Cannot read Showtime mpris.py at {mpris}. '
                'Set SHOWTIME_PINNED_MPRIS if the authenticated fixture is stored separately.'
            ) from error
        if hashlib.sha256(cls.upstream_mpris).hexdigest() != cls.mpris_series['upstream_mpris_sha256']:
            raise AssertionError(f'Showtime mpris.py at {mpris} does not match the pinned upstream source')
        widgets = Path(os.environ.get('SHOWTIME_PINNED_WIDGETS', play.resolve().parent / 'widgets'))
        cls.widgets = {}
        for name, stage in cls.subtitle_series['files'].items():
            if name.startswith('widgets/'):
                source = widgets / Path(name).name
                data = source.read_bytes()
                if hashlib.sha256(data).hexdigest() != stage['input_sha256']:
                    raise AssertionError(f'Showtime {name} at {source} does not match the pinned upstream source')
                cls.widgets[name] = data

    def workspace(self, root):
        for label, name in [('gtk', 'source'), ('showtime', 'showtime-50.0')]:
            debian = root / name / 'debian'; debian.mkdir(parents=True)
            for field in packages.INPUT_FILES:
                shutil.copyfile(FOLDER / 'package-inputs' / label / field, debian / field)
        play = root / 'showtime-50.0/showtime/play.py'; play.parent.mkdir()
        play.write_bytes(self.upstream)
        play.with_name('mpris.py').write_bytes(self.upstream_mpris)
        (play.parent / 'widgets').mkdir()
        for name, data in self.widgets.items():
            (play.parent / name).write_bytes(data)
        return play

    def test_real_pinned_source_replays_all_consumer_patches_and_records_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); play = self.workspace(root)
            packages.prepare(root)
            receipt = json.loads((root / 'showtime-source-preparation.json').read_text())
            self.assertEqual(receipt['source_version'], '50.0-2+rogdv5.19')
            self.assertEqual(receipt['patches'], self.series['patches'])
            self.assertEqual(receipt['subtitle_startup'], self.subtitle_series)
            self.assertEqual(receipt['invisible_spinner'], self.spinner_series)
            results = {name: stage['result_sha256'] for series in (self.subtitle_series, self.spinner_series)
                       for name, stage in series['files'].items()}
            for name, digest in results.items():
                self.assertEqual(hashlib.sha256((play.parent / name).read_bytes()).hexdigest(), digest)
            self.assertEqual(receipt['mpris']['output_sha256'], self.mpris_series['patches'][-1]['result_mpris_sha256'])
            self.assertEqual(hashlib.sha256(play.with_name('mpris.py').read_bytes()).hexdigest(), receipt['mpris']['output_sha256'])
            changelog = root / 'showtime-50.0/debian/changelog'
            self.assertEqual(hashlib.sha256(changelog.read_bytes()).hexdigest(),
                             '187b37f90f3be14ba7b2684458902b832bb9f7805107d05cc24b4ca5c973406f')
            # The released 5.18 changelog follows the candidate's entry unchanged.
            released = changelog.read_text()
            released = released[released.index('showtime (50.0-2+rogdv5.18)'):]
            self.assertEqual(hashlib.sha256(released.encode()).hexdigest(),
                             'ae58f414b7f1a04c90d233f3c61698f82b1e632bc5e7161382e01e1e3ddf6488')
            qualified = packages.qualified_pipeline()
            showtime_control = (root / 'showtime-50.0/debian/control').read_text()
            gtk_control = (root / 'source/debian/control').read_text()
            baseline = json.loads((FOLDER / 'package-inputs/consumer-releases.json').read_text())
            build_pins = baseline['releases']['showtime']['base']['build_pins']
            for name in ('gstreamer1.0-gl', 'gstreamer1.0-plugins-good',
                         'gstreamer1.0-plugins-base', 'gstreamer1.0-plugins-bad',
                         'gstreamer1.0-plugins-extra', 'gstreamer1.0-libav'):
                self.assertIn(f'{name} (= {build_pins[name]})', showtime_control)
            self.assertEqual(build_pins['gstreamer1.0-plugins-bad'], '1.28.6-1ubuntu1+rogdv11')
            for name in ('gstreamer1.0-gl', 'libgstreamer-gl1.0-0',
                         'libgstreamer-plugins-base1.0-0'):
                self.assertIn(f'{name} (= {qualified[name]})', gtk_control)
            self.assertIn('gstreamer1.0-gtk4 (= 0.15.2-1ubuntu2+rogdv5.8+depfix2)', showtime_control)
            self.assertIn('libgtk-4-1 (= 4.24.1+ds-1+rogdv6)', showtime_control)
            inventory = json.loads((root / 'package-output-inventory.json').read_text())
            self.assertEqual(inventory['showtime_source']['output_play_sha256'], receipt['output_play_sha256'])
            before = play.read_bytes()
            packages.prepare(root)
            self.assertEqual(play.read_bytes(), before, 'prepared source rerun is idempotent')
            self.assertEqual(packages.CORE_VERSION, '0.1.0+rogdv11')
            self.assertEqual(packages.GTK_VERSION, '0.15.2-1ubuntu2+rogdv5.8')

    def test_rapid_same_uri_loads_do_not_consume_subtitle_default_early(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.workspace(root)
            sources, _ = packages.showtime_source_candidate(root / 'showtime-50.0')
        tree = ast.parse(sources['widgets/window.py'])
        window = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'Window')
        methods = [node for node in window.body if isinstance(node, ast.FunctionDef)
                   and node.name in ('_on_uri_loaded', '_on_media_info_updated')]
        env = {'GstPlay': SimpleNamespace(PlayMediaInfo=object), 'get_title': lambda _: None,
               'GLib': SimpleNamespace(timeout_add=lambda *_: None)}
        exec(compile(ast.Module(body=methods, type_ignores=[]), 'widgets/window.py', 'exec'), env)
        calls = []
        info = SimpleNamespace(get_uri=lambda: 'file:///same', get_subtitle_streams=lambda: [
            SimpleNamespace(get_index=lambda: 0)])
        state = SimpleNamespace(_startup_subtitle_uri='file:///same', _uri_loads_pending=2,
                                play=SimpleNamespace(props=SimpleNamespace(uri='file:///same'),
                                                     get_media_info=lambda: info),
                                select_subtitles=calls.append, title_label=SimpleNamespace(props=SimpleNamespace()),
                                options=SimpleNamespace(menus_building=0, build_menus=lambda *_: None),
                                emit=lambda *_: None)
        env['_on_uri_loaded'](state, None, 'file:///same')
        env['_on_media_info_updated'](state, None, info)
        self.assertEqual(calls, [])
        env['_on_uri_loaded'](state, None, 'file:///same')
        env['_on_media_info_updated'](state, None, info)
        self.assertEqual(calls, [0])

    def test_buffering_spinner_is_shown_before_its_fade_and_only_while_buffering(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); self.workspace(root)
            sources, _ = packages.showtime_source_candidate(root / 'showtime-50.0')
        window = next(node for node in ast.parse(sources['widgets/window.py']).body
                      if isinstance(node, ast.ClassDef) and node.name == 'Window')
        method = next(node for node in window.body if getattr(node, 'name', '') == '_reveal_spinner')
        env = {}
        exec(compile(ast.Module(body=[method], type_ignores=[]), 'widgets/window.py', 'exec'), env)
        for buffering in (False, True):
            spinner = SimpleNamespace(props=SimpleNamespace(visible=False))
            seen = []
            state = SimpleNamespace(buffering=buffering, spinner=spinner,
                                    _reveal_overlay=lambda widget: seen.append(widget.props.visible))
            self.assertFalse(env['_reveal_spinner'](state), 'the timeout must fire once')
            self.assertEqual(seen, [True] if buffering else [])

    def test_showtime_only_preparation_preserves_unrelated_gtk_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); self.workspace(root)
            unrelated = root / 'source/debian/control'
            unrelated.write_text(unrelated.read_text() + '\n# caller-owned GTK work\n')
            before = {str(p.relative_to(root / 'source')): p.read_bytes()
                      for p in (root / 'source').rglob('*') if p.is_file()}
            packages.prepare(root, showtime_only=True)
            after = {str(p.relative_to(root / 'source')): p.read_bytes()
                     for p in (root / 'source').rglob('*') if p.is_file()}
            self.assertEqual(after, before)
            inventory = json.loads((root / 'package-output-inventory.json').read_text())
            self.assertEqual(set(inventory['outputs']), {'showtime'})

    def test_unrecognized_source_is_refused_without_metadata_or_source_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); play = self.workspace(root)
            play.write_bytes(play.read_bytes() + b'\n# unrecognized caller edit\n')
            before = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}
            with self.assertRaises(packages.PreparationError): packages.prepare(root)
            after = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}
            self.assertEqual(after, before)


if __name__ == '__main__':
    unittest.main()
