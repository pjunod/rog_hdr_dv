#!/usr/bin/env python3
"""jellyfin-ffmpeg tone-mapping filters on the baseline frames.

Subcommands (WORK is the staged directory used by run_baseline.py):

  clips WORK MOVIES IMAGE
      Re-cut each frame's 12-second source clip from the movie library exactly
      as the corpus selection did (ffmpeg stream copy + mkvmerge inside the
      Plurx server image) and compare it with the recorded clip SHA-256.
  verify WORK IMAGE SUMMARIES
      Compare each re-cut clip's Dolby Vision RPU summary (dovi_tool info -s in
      the same image) with the recorded corpus summary SUMMARIES/<id>.txt.
  render WORK FFMPEG PLATFORM
      Decode the captured frame of each clip with an unmodified jellyfin-ffmpeg
      release and run every filter variant available on PLATFORM (linux|mac).
      Each output is converted by the same release's swscale to planar float
      RGB (gbrpf32le) in the filter's output encoding. Variants already rendered
      are skipped, so a second run with another build fills only what failed:
      the baseline ran the portable build first, then the release's .deb build
      (with its packaged Intel driver) for tonemap_vaapi.
  score WORK METRIC_PY
      Score SDR outputs against the 100-nit Dolby reference (signal decoded with
      the BT.1886 EOTF at 100/0.005 nits, as for libplacebo), and the
      unreshaped base layer against the reconstructed master the other
      mappers receive. Appends aggregate rows to WORK/jellyfin.jsonl.

The frame list and clip provenance come from WORK/jellyfin-frames.json.
"""
import hashlib
import json
import os
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

SDR_RGB = 'scale=in_color_matrix=bt709:in_range=tv:flags=accurate_rnd+full_chroma_int+full_chroma_inp,format=gbrpf32le'
PQ_RGB = 'scale=in_color_matrix=bt2020:in_range=tv:flags=accurate_rnd+full_chroma_int+full_chroma_inp,format=gbrpf32le'
# Plurx crates/plurx-core/src/transcode: mod.rs dovi_tonemapx_sdr_filter, pipeline.rs graphs
PLURX_TONEMAPX = 'tonemapx=tonemap=bt2390:transfer=bt709:matrix=bt709:primaries=bt709:range=tv:format=yuv420p:apply_dovi=1'
PLURX_HDR_TERMS = 'tonemap=hable:tonemap_mode=max:desat=0:transfer=bt709:matrix=bt709:primaries=bt709:range=tv:format=nv12'
# Plurx also appends require_dovi=1, a refuse-unless-DV guard that the unmodified
# 8.1.3-1 release does not declare; it changes no rendering term, so it is omitted.
PLURX_VT_DOVI = ('tonemap_videotoolbox=tonemap=bt2390:transfer=bt709:matrix=bt709:primaries=bt709:'
                 'range=tv:format=nv12:apply_dovi=1')

# name: (platform, hardware init argv, filter chain after the selected software frame, output kind)
VARIANTS = {
    'tonemapx-default': ('linux', [], 'tonemapx', 'sdr'),
    'tonemapx-plurx': ('linux', [], PLURX_TONEMAPX, 'sdr'),
    # The decoded base layer with no filter: what every jellyfin filter starts from when it
    # does not reshape (all filters on profile 7 FEL; tonemapx on every RPU whose
    # vdr_rpu_profile is not 0, profile 8 included). Scored against the reconstructed
    # master, it measures the reshaping that path leaves out. (tonemapx's PQ passthrough
    # is not used: off a reshaped RPU it runs the SDR kernel into PQ codes, and Plurx
    # selects it only after proving the RPU reshapes.)
    'base-layer': ('linux', [], 'null', 'pq'),
    'cuda-default': ('linux', ['-init_hw_device', 'cuda=cu:0', '-filter_hw_device', 'cu'],
                     'format=p010,hwupload_cuda,tonemap_cuda,hwdownload,format=p010', 'sdr'),
    'cuda-plurx': ('linux', ['-init_hw_device', 'cuda=cu:0', '-filter_hw_device', 'cu'],
                   f'format=p010,hwupload_cuda,tonemap_cuda={PLURX_HDR_TERMS},hwdownload,format=nv12', 'sdr'),
    'opencl-default': ('linux', ['-init_hw_device', 'opencl=ocl:0.0', '-filter_hw_device', 'ocl'],
                       'format=p010,hwupload,tonemap_opencl,hwdownload,format=p010', 'sdr'),
    'opencl-plurx': ('linux', ['-init_hw_device', 'opencl=ocl:0.0', '-filter_hw_device', 'ocl'],
                     f'format=p010,hwupload,tonemap_opencl={PLURX_HDR_TERMS},hwdownload,format=nv12', 'sdr'),
    'vaapi-default': ('linux', ['-init_hw_device', 'vaapi=va:/dev/dri/renderD129', '-filter_hw_device', 'va'],
                      'format=p010,hwupload,tonemap_vaapi,hwdownload,format=p010', 'sdr'),
    'vaapi-plurx': ('linux', ['-init_hw_device', 'vaapi=va:/dev/dri/renderD129', '-filter_hw_device', 'va'],
                    'format=p010,hwupload,tonemap_vaapi=format=nv12:matrix=bt709:transfer=bt709:primaries=bt709,'
                    'hwdownload,format=nv12', 'sdr'),
    'videotoolbox-default': ('mac', ['-init_hw_device', 'videotoolbox=vt', '-filter_hw_device', 'vt'],
                             'format=p010le,hwupload,tonemap_videotoolbox,hwdownload,format=p010le', 'sdr'),
    'videotoolbox-plurx': ('mac', ['-init_hw_device', 'videotoolbox=vt', '-filter_hw_device', 'vt'],
                           f'format=yuv420p10le,setparams=colorspace=unknown,format=p010le,hwupload,{PLURX_VT_DOVI},'
                           'hwdownload,format=nv12', 'sdr'),
}
W, H = 3840, 2160
N = W * H


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 22), b''):
            h.update(block)
    return h.hexdigest()


def frame_index(row, ffprobe):
    """Decoded-frame number of the capture. A clip cut on an open GOP starts after leading
    frames the decoder drops, so frames are counted from the first decoded timestamp."""
    first = subprocess.run([str(ffprobe), '-v', 'error', '-select_streams', 'v:0', '-read_intervals', '%+#1',
                            '-show_entries', 'frame=pts_time', '-of', 'csv=p=0', str(row['clip'])],
                           capture_output=True, text=True, check=True).stdout.split()[0].rstrip(',')
    fps = Fraction(row['fps'])
    return round(Fraction(str(row['pts'])) * fps) - round(Fraction(first) * fps), first


def clips(work, movies, image):
    for row in json.loads((work / 'jellyfin-frames.json').read_text()):
        d = work / 'clips' / row['id']
        if (d / 'clip.mkv').exists() and sha(d / 'clip.mkv') == row['clip_sha256']:
            continue
        d.mkdir(parents=True, exist_ok=True)
        num, den = row['fps'].split('/')
        script = (f'set -eu; cd /out; ffmpeg -v error -nostdin -ss {row["ss"]} -i "/m/{row["movie"]}" -t 12 '
                  f'-map 0:v:0 -c copy -bsf:v hevc_mp4toannexb -f hevc clip.hevc; '
                  f'mkvmerge -q -o clip.mkv --default-duration 0:{num}/{den}p clip.hevc; rm -f clip.hevc')
        subprocess.run(['docker', 'run', '--rm', '--network', 'none', '--memory', '3g', '--memory-swap', '3g',
                        '--cpus', '2', '--user', f'{os.getuid()}:{os.getgid()}', '-v', f'{movies}:/m:ro', '-v', f'{d}:/out',
                        '--entrypoint', 'sh', image, '-c', script], check=True)
        got = sha(d / 'clip.mkv')
        (d / 'clip.sha256').write_text(got + '\n')
        print(row['id'], 'clip', 'hash-match' if got == row['clip_sha256'] else 'HASH-DIFFERS', flush=True)


def verify(work, image, summaries):
    def lines(text):
        return [l for l in text.splitlines() if l.strip() and not l.startswith(('Parsing', '['))]
    for row in json.loads((work / 'jellyfin-frames.json').read_text()):
        d = work / 'clips' / row['id']
        if not (d / 'clip.mkv').exists():
            print(row['id'], 'NO-CLIP', flush=True)
            continue
        script = ('cd /tmp && ffmpeg -v error -i /c/clip.mkv -map 0:v:0 -c copy -bsf:v hevc_mp4toannexb -f hevc - '
                  '| dovi_tool extract-rpu - -o r.bin >/dev/null && dovi_tool info -s -i r.bin')
        r = subprocess.run(['docker', 'run', '--rm', '--network', 'none', '--user', f'{os.getuid()}:{os.getgid()}',
                            '-v', f'{d}:/c:ro', '--entrypoint', 'sh', image, '-c', script],
                           capture_output=True, text=True)
        (d / 'summary.txt').write_text(r.stdout)
        same = r.returncode == 0 and lines(r.stdout) == lines((summaries / f"{row['id']}.txt").read_text())
        print(row['id'], 'rpu-summary-match' if same else 'RPU-SUMMARY-DIFFERS', flush=True)


def render(work, ffmpeg, platform):
    for row in json.loads((work / 'jellyfin-frames.json').read_text()):
        clip = work / 'clips' / row['id'] / 'clip.mkv'
        out = work / 'frames' / row['id'] / 'jellyfin'
        out.mkdir(exist_ok=True)
        k, first = frame_index({**row, 'clip': clip}, ffmpeg.with_name('ffprobe'))
        for name, (plat, hw, chain, kind) in VARIANTS.items():
            if plat != platform or (out / f'{name}.f32').exists():
                continue
            # The base layer decodes three neighbours so the frame alignment is checked, not assumed.
            sel = f'select=between(n\\,{k - 1}\\,{k + 1})' if kind == 'pq' else f'select=eq(n\\,{k})'
            cmd = [str(ffmpeg), '-nostdin', '-v', 'error', *hw, '-i', str(clip), '-map', '0:v:0',
                   '-vf', f'{sel},{chain},{SDR_RGB if kind == "sdr" else PQ_RGB}', '-fps_mode', 'passthrough',
                   '-f', 'rawvideo', str(out / f'{name}.f32')]
            r = subprocess.run(cmd, capture_output=True, text=True)
            (out / f'{name}.json').write_text(json.dumps({'command': cmd, 'exit': r.returncode,
                                                          'stderr': r.stderr[-4000:], 'frame_index': k,
                                                          'first_decoded_pts': first}, indent=1) + '\n')
            if r.returncode or not (out / f'{name}.f32').exists():
                (out / f'{name}.f32').unlink(missing_ok=True)
                print(row['id'], name, 'FAILED', r.stderr.strip().splitlines()[-1:] if r.stderr else r.returncode, flush=True)
            else:
                print(row['id'], name, 'ok', flush=True)


def planar(path, frames):
    import numpy as np  # scoring only; rendering needs no numpy
    a = np.fromfile(path, np.float32)
    assert a.size == frames * 3 * N, (path, a.size)
    # gbrpf32le: planes G, B, R
    a = a.reshape(frames, 3, N)
    return [np.stack([f[2], f[0], f[1]], axis=1).astype(np.float64) for f in a]


def score(work, metric_py):
    import importlib.util
    import numpy as np
    spec = importlib.util.spec_from_file_location('rb', Path(__file__).with_name('run_baseline.py'))
    rb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rb)
    mspec = importlib.util.spec_from_file_location('harness_metric', metric_py)
    metric = importlib.util.module_from_spec(mspec)
    mspec.loader.exec_module(metric)
    frames = {f['id']: f for f in json.loads((work / 'frames.json').read_text())}
    results = work / 'jellyfin.jsonl'
    done = set()
    if results.exists():
        done = {(r['frame'], r['mapper']) for r in map(json.loads, results.read_text().splitlines())}
    for row in json.loads((work / 'jellyfin-frames.json').read_text()):
        f = frames[row['id']]
        out = work / 'frames' / row['id'] / 'jellyfin'
        ref = work / 'frames' / row['id'] / 'sdr100' / 'reference.yuv'
        refinfo = json.loads((ref.parent / 'reference.json').read_text())
        R = rb.load_rgb(ref, 3)
        for name, (_, _, _, kind) in VARIANTS.items():
            path = out / f'{name}.f32'
            if (row['id'], f'jellyfin-{name}') in done:
                continue
            if not path.exists():
                log = out / f'{name}.json'
                if log.exists() and json.loads(log.read_text())['exit']:
                    with results.open('a') as fh:   # an aborted filter is a result, not a gap
                        fh.write(json.dumps({'frame': row['id'], 'title': f['title'], 'family': f['family'],
                                             'profile': row['profile'], 'mapper': f'jellyfin-{name}',
                                             'target': 'sdr100' if kind == 'sdr' else 'base-layer',
                                             'status': 'aborted',
                                             'error': json.loads(log.read_text())['stderr'].strip().splitlines()[-1]})
                                 + '\n')
                continue
            base = {'frame': row['id'], 'title': f['title'], 'family': f['family'], 'profile': row['profile'],
                    'mapper': f'jellyfin-{name}', 'jellyfin_ffmpeg': row['jellyfin_ffmpeg'],
                    'output_sha256': sha(path),
                    'frame_index': json.loads((out / f'{name}.json').read_text())['frame_index']}
            if kind == 'pq':
                master = rb.load_rgb(work / 'frames' / row['id'] / 'src_rgb.f32', 3)
                cands = planar(path, 3)
                scored = [rb.score(np.asarray(c), master, f['l5'], metric) for c in cands]
                best = min(range(3), key=lambda i: scored[i]['mean'])
                rowout = {**base, 'target': 'base-layer', 'compared_with': 'reconstructed master',
                          'neighbour_means': [s['mean'] for s in scored], 'aligned': best == 1, **scored[1]}
            else:
                X = rb.bt1886_to_pq2020(planar(path, 1)[0])
                rowout = {**base, 'target': 'sdr100', 'compared_with': 'Dolby reference',
                          'reference_sha256': refinfo['output_sha256'], **rb.score(X, R, f['l5'], metric)}
            with results.open('a') as fh:
                fh.write(json.dumps(rowout) + '\n')
            print(json.dumps({k: rowout[k] for k in ('frame', 'mapper', 'target', 'mean', 'p95')}), flush=True)


if __name__ == '__main__':
    cmd, work = sys.argv[1], Path(sys.argv[2])
    if cmd == 'clips':
        clips(work, sys.argv[3], sys.argv[4])
    elif cmd == 'verify':
        verify(work, sys.argv[3], Path(sys.argv[4]))
    elif cmd == 'render':
        render(work, Path(sys.argv[3]), sys.argv[4])
    elif cmd == 'score':
        score(work, Path(sys.argv[3]))
    else:
        raise SystemExit(__doc__)
