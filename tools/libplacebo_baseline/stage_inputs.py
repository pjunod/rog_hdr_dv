#!/usr/bin/env python3
"""Stage the retained reconstructed frames for the stock-libplacebo baseline.

Copies, per selected frame, the private post-reshape master (rgba16, zstd),
its original-RPU JSON export and the L5-aware Dolby XML from the retained
corpus8-v1 evidence into OUT/frames/<id>/, verifying the recorded master hash,
and writes OUT/frames.json. Everything staged stays private (outside Git).

It also writes OUT/jellyfin-frames.json: each frame's source clip provenance
(movie path, clip start, frame rate, recorded clip SHA-256) and the capture
timestamp of the master inside that clip, from the corpus selection records.

usage: stage_inputs.py CORPUS8_FRAMES_DIR OUT
"""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

# (frame id, title, Dolby CM family, corpus8 variant holding the matching XML)
FRAMES = [
    ('beekeeper-116893', 'The Beekeeper', 'cm40', 'beekeeper-116893'),
    ('beekeeper-119620', 'The Beekeeper', 'cm40', 'beekeeper-119620'),
    ('companion-19377', 'Companion', 'cm40', 'companion-19377'),
    ('companion-91133', 'Companion', 'cm40', 'companion-91133'),
    ('lastbreath-98208', 'Last Breath', 'cm40', 'lastbreath-98208'),
    ('lastbreath-122865', 'Last Breath', 'cm40', 'lastbreath-122865'),
    ('littlebrother-10762', 'Little Brother', 'cm40', 'littlebrother-10762'),
    ('littlebrother-94639', 'Little Brother', 'cm40', 'littlebrother-94639'),
    # The base Dumb Money variant carried a CM v4-shaped XML (invalid for CM v2.9);
    # its 600main variant has the XML 2.0.5 bridge for the same master.
    ('dumbmoney-31386', 'Dumb Money', 'cm29', 'dumbmoney-31386-600main'),
    ('godfather2-w28', 'The Godfather Part II', 'cm29', 'godfather2-w28'),
    ('godfather2-w43', 'The Godfather Part II', 'cm29', 'godfather2-w43'),
    ('smile-w33', 'Smile', 'cm29', 'smile-w33-600main'),
    ('soundofmusic-w7', 'The Sound of Music', 'cm29', 'soundofmusic-w7'),
    ('soundofmusic-w32', 'The Sound of Music', 'cm29', 'soundofmusic-w32'),
]


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def rpu_levels(path):
    dm = json.loads(path.read_text())[0]['vdr_dm_data']
    blocks = {k: v for b in dm['cmv29_metadata']['ext_metadata_blocks'] for k, v in b.items()}
    l5 = blocks.get('Level5', {})
    return {'l5': [l5.get(k, 0) for k in ('active_area_left_offset', 'active_area_right_offset',
                                          'active_area_top_offset', 'active_area_bottom_offset')],
            'l6': blocks.get('Level6'), 'cm40_blocks': bool(dm.get('cmv40_metadata'))}


def clip_row(corpus, fid):
    sel = corpus.parent / 'selection'
    movies = dict(line.split('|', 1) for line in (sel / 'scan/scan.sh').read_text().split('<<LIST\n')[1]
                  .split('\nLIST')[0].splitlines())
    clipdir = sel / 'clips' / fid
    capture = json.loads(next(corpus.glob(f'{fid}/*capture*/captures/*_G/sealed-capture.json')).read_text())
    clip_sha = (clipdir / 'SHA256SUMS').read_text().split()[0]
    if capture['media_sha256'] != clip_sha:
        raise SystemExit(f'{fid}: capture media is not the recorded clip')
    probe = dict(l.split('=', 1) for l in (clipdir / 'clip.probe').read_text().splitlines() if '=' in l)
    summary = (clipdir / 'clip.summary.txt').read_text()
    return {'id': fid, 'movie': movies[fid.split('-')[0]], 'ss': (clipdir / 'prep.log').read_text()
            .splitlines()[0].split('=', 1)[1], 'fps': probe['r_frame_rate'], 'pts': capture['pts'],
            'clip_sha256': clip_sha, 'profile': next(l.split(':', 1)[1].strip() for l in summary.splitlines()
                                                     if l.strip().startswith('Profile:')),
            'jellyfin_ffmpeg': '8.1.3-1 portable gpl (unmodified release)'}


def main():
    corpus, out = Path(sys.argv[1]), Path(sys.argv[2])
    rows = []
    for fid, title, family, variant in FRAMES:
        post = corpus / variant / f'corpus8-claude09-post-{variant}-v1'
        params = json.loads((post / 'params.json').read_text())
        dest = out / 'frames' / fid
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(post / 'master.rgba16.zst', dest / 'master.rgba16.zst')
        shutil.copy2(post / 'expanded.xml', dest / 'm.xml')
        shutil.copy2(post / 'frame.rpu.json', dest / 'rpu.json')
        raw = subprocess.run(['zstd', '-dc', str(dest / 'master.rgba16.zst')], check=True,
                             capture_output=True).stdout
        if hashlib.sha256(raw).hexdigest() != params['master_sha256']:
            raise SystemExit(f'{fid}: master hash differs from the corpus record')
        rows.append({'id': fid, 'title': title, 'family': family, 'corpus8_variant': variant,
                     'master_rgba16_sha256': params['master_sha256'],
                     'master_zst_sha256': sha(dest / 'master.rgba16.zst'),
                     'xml_sha256': sha(dest / 'm.xml'), 'rpu_json_sha256': sha(dest / 'rpu.json'),
                     **rpu_levels(dest / 'rpu.json')})
    (out / 'frames.json').write_text(json.dumps(rows, indent=1) + '\n')
    clips = [clip_row(corpus, fid) for fid, _, _, _ in FRAMES]
    (out / 'jellyfin-frames.json').write_text(json.dumps(clips, indent=1) + '\n')


if __name__ == '__main__':
    main()
