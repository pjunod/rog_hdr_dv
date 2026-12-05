#!/usr/bin/env python3
"""Aggregate tables for docs/LIBPLACEBO_DV_BASELINE.md.

usage: summarize.py RESULTS_JSONL JELLYFIN_JSONL
       summarize.py --manifest WORK

--manifest prints MANIFEST.json instead: input, tool and output SHA-256 per
cell, without reference-tool text.

Reads the private per-frame result rows written by run_baseline.py and
run_jellyfin.py and prints Markdown tables of full-frame and L5 active-area
mean and p95 Delta E ITP, one row per frame and one summary row per title
(the plain average of that title's frame values). Only aggregates are printed;
no per-pixel data and no reference-tool output text.
"""
import json
import sys
from collections import defaultdict

TARGETS = [('sdr100', '100-nit SDR (BT.709, BT.1886)'), ('p3-600', '600-nit PQ, P3 D65'),
           ('p3-1000', '1000-nit PQ, P3 D65')]
LP_MAPPERS = [('closed-form', 'closed form (in-sample)'), ('libplacebo-default', 'libplacebo default'),
              ('libplacebo-bt2390', 'libplacebo BT.2390')]
JF_MAPPERS = [('jellyfin-tonemapx-default', 'tonemapx default'), ('jellyfin-tonemapx-plurx', 'tonemapx Plurx'),
              ('jellyfin-cuda-default', 'CUDA default'), ('jellyfin-cuda-plurx', 'CUDA Plurx'),
              ('jellyfin-opencl-default', 'OpenCL default'), ('jellyfin-opencl-plurx', 'OpenCL Plurx'),
              ('jellyfin-vaapi-default', 'VAAPI default'), ('jellyfin-vaapi-plurx', 'VAAPI Plurx'),
              ('jellyfin-videotoolbox-default', 'VT default'), ('jellyfin-videotoolbox-plurx', 'VT Plurx minus guard')]


def load(path):
    with open(path) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def cell(row, key):
    return '—' if row is None or row.get('status', 'scored') != 'scored' else f'{row[key]:.2f}'


def table(rows, mappers, target, keys):
    by = {(r['frame'], r['mapper']): r for r in rows if r['target'] == target}
    frames = []
    for r in rows:
        if r['target'] == target and r['frame'] not in [f for f, _ in frames] and r['mapper'] != 'all':
            frames.append((r['frame'], r['title']))
    frames.sort(key=lambda f: (f[1], f[0]))
    head = ['Title', 'Frame'] + [f'{label} {k}' for _, label in mappers for k in keys]
    out = ['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)]
    titles = defaultdict(list)
    for fid, title in frames:
        titles[title].append(fid)
    for title, fids in titles.items():
        for fid in fids:
            out.append('| ' + ' | '.join([title, fid.split('-', 1)[1]] +
                                         [cell(by.get((fid, m)), k) for m, _ in mappers for k in keys]) + ' |')
        if len(fids) > 1:
            avg = []
            for m, _ in mappers:
                for k in keys:
                    vals = [by[(f, m)][k] for f in fids if (f, m) in by and by[(f, m)].get('status', 'scored') == 'scored']
                    avg.append(f'**{sum(vals) / len(vals):.2f}**' if len(vals) == len(fids) else '—')
            out.append('| ' + ' | '.join([f'**{title}**', '*average*'] + avg) + ' |')
    return '\n'.join(out)


def reconcile(lp):
    titles = ['The Godfather Part II', 'The Sound of Music', 'Smile', 'Dumb Money']
    fmt = lambda v: f'{v:.4f}' if v < 0.1 else f'{v:.2f}'
    out = ['| Title | Frames | ' + ' | '.join(f'{l} full mean / p95 | {l} active mean / p95' for _, l in LP_MAPPERS) + ' |',
           '|---|---|' + '---|---|' * len(LP_MAPPERS)]
    for t in titles:
        cells = []
        for m, _ in LP_MAPPERS:
            rs = [r for r in lp if r['title'] == t and r['target'] == 'p3-600' and r['mapper'] == m
                  and r.get('status', 'scored') == 'scored']
            avg = lambda k: sum(r[k] for r in rs) / len(rs)
            cells += [f"{fmt(avg('mean'))} / {fmt(avg('p95'))}", f"{fmt(avg('active_mean'))} / {fmt(avg('active_p95'))}"]
        out.append(f'| {t} | {len(rs)} | ' + ' | '.join(cells) + ' |')
    return '\n'.join(out)


def overall(rows, mappers, target, key):
    out = {}
    for m, label in mappers:
        vals = [r[key] for r in rows if r['target'] == target and r['mapper'] == m and r.get('status', 'scored') == 'scored']
        out[label] = (sum(vals) / len(vals), len(vals)) if vals else None
    return out


def main():
    lp = [r for r in load(sys.argv[1]) if r['mapper'] != 'all']
    jf = load(sys.argv[2])
    same = [r for r in lp if r['mapper'] == 'libplacebo-default']
    spline = {(r['frame'], r['target']): r['output_sha256'] for r in lp if r['mapper'] == 'libplacebo-spline'}
    identical = all(spline.get((r['frame'], r['target'])) == r['output_sha256'] for r in same)
    print(f'<!-- libplacebo default output identical to spline in every cell: {identical} -->\n')
    print('### Frame averages by target\n')
    head = ['Target', 'Statistic'] + [label for _, label in LP_MAPPERS]
    print('| ' + ' | '.join(head) + ' |\n|' + '---|' * len(head))
    for t, tlabel in TARGETS:
        for key in ('mean', 'p95', 'active_mean', 'active_p95'):
            o = overall(lp, LP_MAPPERS, t, key)
            print('| ' + ' | '.join([tlabel, key.replace('_', ' ')] +
                                    [f'{v[0]:.2f} (n={v[1]})' if v else '—' for v in o.values()]) + ' |')
    for t, tlabel in TARGETS:
        for keys, kind in ((('mean', 'p95'), 'Full frame'), (('active_mean', 'active_p95'), 'L5 active area')):
            print(f'\n### {tlabel}: {kind if kind.startswith('L5') else kind.lower()}\n')
            print(table(lp, LP_MAPPERS, t, keys))
    print('\n### 100-nit SDR on the jellyfin frames: frame averages\n')
    print('Closed form and libplacebo rows are restricted to the frames jellyfin was scored on.\n')
    print('| Mapper | n | mean | p95 | active mean | active p95 |\n|---|---|---|---|---|---|')
    jf_frames = {r['frame'] for r in jf if r['target'] == 'sdr100'}
    lp_same = [r for r in lp if r['frame'] in jf_frames]
    for m, label in list(LP_MAPPERS) + [
            (m, f'jellyfin {l}') for m, l in JF_MAPPERS]:
        vals = [r for r in lp_same + jf if r['mapper'] == m and r['target'] == 'sdr100'
                and r.get('status', 'scored') == 'scored']
        if vals:
            avg = [sum(r[k] for r in vals) / len(vals) for k in ('mean', 'p95', 'active_mean', 'active_p95')]
            print(f'| {label} | {len(vals)} | ' + ' | '.join(f'{v:.2f}' for v in avg) + ' |')
    print('\n### jellyfin-ffmpeg at 100-nit SDR: full frame\n')
    print(table(jf, JF_MAPPERS, 'sdr100', ('mean', 'p95')))
    print('\n### The four plurx #1289 titles at 600 nits\n')
    print(reconcile(lp))
    print('\n### jellyfin-ffmpeg unreshaped base layer against the reconstructed master\n')
    print('| Title | Frame | Profile | mean | p95 | active mean | aligned |\n|---|---|---|---|---|---|---|')
    for r in sorted((r for r in jf if r['target'] == 'base-layer'), key=lambda r: (r['title'], r['frame'])):
        print(f"| {r['title']} | {r['frame'].split('-', 1)[1]} | {r['profile']} | {r['mean']:.2f} | {r['p95']:.2f} | "
              f"{r['active_mean']:.2f} | {r['aligned']} |")


def manifest(work):
    from pathlib import Path
    work = Path(work)
    frames = json.load(open(work / 'frames.json'))
    keep = ('id', 'title', 'family', 'master_rgba16_sha256', 'xml_sha256', 'rpu_json_sha256', 'l5')
    clips = {r['id']: r for r in json.load(open(work / 'jellyfin-frames.json'))}
    cells = []
    for r in load(work / 'results.jsonl') + load(work / 'jellyfin.jsonl'):
        cell = {k: r[k] for k in ('frame', 'target', 'mapper', 'status') if k in r}
        cell.update({k: r[k] for k in ('reference_sha256', 'output_sha256', 'frame_index', 'aligned') if k in r})
        cells.append(cell)

    def clip(fid):
        if fid not in clips:
            return {'jellyfin': 'not measured: source no longer in the library'}
        d = work / 'clips' / fid
        return {'clip_recorded_sha256': clips[fid]['clip_sha256'],
                'clip_recut_sha256': (d / 'clip.sha256').read_text().split()[0],
                'profile': clips[fid]['profile'], 'capture_pts': clips[fid]['pts']}
    print(json.dumps({
        'effort': 'E-4CA434043B', 'date': '2026-12-04',
        'frames': [{**{k: f[k] for k in keep}, **clip(f['id'])} for f in frames],
        'tools': {
            'libplacebo': {'tag': 'v7.387.0', 'commit': '275f7dea27924cdd34ab2e6c20e448b6bc4fab65',
                           'image': 'sha256:145e4f5c874bcdeaec1caa7c1822d631c0aee8f8f4ad05158614a8e566ebc618',
                           'base': 'ubuntu:26.10@sha256:1c2a84ae3f2a24aeb97cded5b41f0211b441662f1a188cbd2e139e7625f6f1d6',
                           'vulkan': 'Mesa 26.2.4 lavapipe, LLVM 22.1.8'},
            'closed_form': {'plurx_commit': '5330359009c4e06448de2023dbbfecf292f6ba1b',
                            'method': 'dolby-closed-form-cm4-cm29-v6'},
            'jellyfin_ffmpeg': {'tag': 'v8.1.3-1', 'commit': '253db2a7b0a8045c54ce68ce33d7f601229b1822', 'assets': {
                'jellyfin-ffmpeg_8.1.3-1_portable_linux64-gpl.tar.xz': 'b86dc023c64a5a9a410e6e3a938a970460214fae78f31c1553c9f88f1c289b6a',
                'jellyfin-ffmpeg8_8.1.3-1-resolute_amd64.deb': '2f4cf15936625c4bb13ea8ea0e2f35536be7ecb84af83372ff5df45cd861576a',
                'jellyfin-ffmpeg_8.1.3-1_portable_macarm64-gpl.tar.xz': '22445d7299742749ad2eeb9ce87963d50def0357e45b3e6c7b69987c8365dbf6'}},
            'metric': 'tools/dolby_harness/metric.py'},
        'cells': cells}, indent=1))

if __name__ == '__main__':
    if sys.argv[1] == '--manifest':
        manifest(sys.argv[2])
    else:
        main()
