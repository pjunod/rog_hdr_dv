#!/usr/bin/env python3
"""Render and score stock libplacebo, the Plurx closed form and Dolby's reference.

Runs on the reference host, one frame at a time, from a staged work directory
(see stage_inputs.py) holding frames.json and frames/<id>/{master.rgba16.zst,
m.xml, rpu.json}. For every frame and target it renders:

  reference  Dolby's reference grade, from the frame's original-RPU XML
             unchanged, through REFERENCE_ADAPTER (below);
  closed     Plurx dv_dm.h CPU reference (dm_cpu_control);
  lp-*       unmodified upstream libplacebo (stock_render in its container)
             with default, bt2390 and spline tone curves;

and scores each mapper against the reference with BT.2124 dE_ITP over every
pixel (vectorised arithmetic of tools/dolby_harness/metric.py, cross-checked
against it on sampled pixels). Pixels are also scored inside the L5 active
area. Per-pixel data and rendered pixels stay private on this host or in the
retained private area; only the aggregate rows go to results.jsonl.

REFERENCE_ADAPTER is a private executable kept outside Git. It runs the
licensed reference tools by their normal command-line use in a no-network
sandbox, and knows their invocation; this script does not. Contract:

  REFERENCE_ADAPTER render WORKDIR XML SRC DST FAMILY TARGET NITS BLACK

SRC and DST are 3840x2160 interleaved little-endian f32 PQ BT.2020 RGB. DST is
the display light the reference renders for the target, PQ-encoded by the
reference itself, so it is compared without further decoding. A mapper's SDR
signal, by contrast, is decoded here with the BT.1886 Annex 1 EOTF at
100/0.005 nits (bt1886_to_pq2020) before scoring.
FAMILY is cm29 or cm40; TARGET is sdr100 (BT.709, BT.1886) or p3 (PQ, P3 D65).
It prints one JSON line: exit, command, target_display, tool_sha256.

usage: run_baseline.py WORK REFERENCE_ADAPTER DM_CPU_CONTROL STOCK_IMAGE METRIC_PY [FRAME_ID...]
"""
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

W, H = 3840, 2160
N = W * H
CURVES = ('default', 'bt2390', 'spline')
SDR_BLACK, HDR_BLACK = 0.005, 0.005
TARGETS = ('sdr100', 'p3-600', 'p3-1000')
M1, M2 = 2610 / 16384, 2523 / 32
C1, C2, C3 = 3424 / 4096, 2413 / 128, 2392 / 128
BT709_TO_BT2020 = np.array([[0.6274039, 0.3292830, 0.0433131],
                            [0.0690973, 0.9195404, 0.0113623],
                            [0.0163914, 0.0880133, 0.8955953]])


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 22), b''):
            h.update(block)
    return h.hexdigest()


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    return r.returncode, r.stdout, r.stderr


def pq_eotf(e):
    p = np.power(e, 1 / M2)
    return 10000 * np.power(np.maximum(p - C1, 0) / (C2 - C3 * p), 1 / M1)


def pq_inverse(y):
    p = np.power(np.clip(y, 0, 10000) / 10000, M1)
    return np.power((C1 + C2 * p) / (1 + C3 * p), M2)


def itp(rgb):
    """metric.py rgb_to_itp, vectorised: PQ BT.2020 RGB in [0,1] -> ITP."""
    lin = pq_eotf(rgb)
    lms = lin @ (np.array([[1688, 2146, 262], [683, 2951, 462], [99, 309, 3688]]) / 4096).T
    l, m, s = (pq_inverse(lms[:, k]) for k in range(3))
    return np.stack([(l + m) / 2, (6610 * l - 13613 * m + 7003 * s) / 8192,
                     (17933 * l - 17390 * m - 543 * s) / 4096], axis=1)


def bt1886_to_pq2020(v, lw=100.0, lb=SDR_BLACK):
    """Displayed light of a BT.1886 (Annex 1) BT.709 signal, re-encoded as PQ BT.2020."""
    a = (lw ** (1 / 2.4) - lb ** (1 / 2.4)) ** 2.4
    b = lb ** (1 / 2.4) / (lw ** (1 / 2.4) - lb ** (1 / 2.4))
    lin = a * np.power(np.maximum(np.clip(v, 0, 1) + b, 0), 2.4)
    return pq_inverse(lin @ BT709_TO_BT2020.T)


def nearest_rank(values, q):
    s = np.sort(values)
    return float(s[int(np.ceil(q * len(s))) - 1])


def load_rgb(path, channels):
    a = np.fromfile(path, np.float32)
    assert a.size == N * channels, (path, a.size)
    return a.reshape(N, channels)[:, :3].astype(np.float64)


def score(candidate, reference, l5, metric):
    """Full-frame and active-area dE_ITP; inputs clamped to the metric's [0,1] domain."""
    clamped = [int(((x < 0) | (x > 1)).any(axis=1).sum()) for x in (candidate, reference)]
    assert np.isfinite(candidate).all() and np.isfinite(reference).all()
    a, r = np.clip(candidate, 0, 1), np.clip(reference, 0, 1)
    de = np.empty(N)
    for s in range(0, N, 1 << 20):
        d = itp(a[s:s + (1 << 20)]) - itp(r[s:s + (1 << 20)])
        de[s:s + (1 << 20)] = 720 * np.sqrt((d ** 2).sum(axis=1))
    rng = np.random.default_rng(20261204)
    for i in rng.choice(N, 64, replace=False):     # identical arithmetic to the harness metric
        ref = metric.delta_itp(metric.rgb_to_itp(tuple(a[i])), metric.rgb_to_itp(tuple(r[i])))
        assert abs(ref - de[i]) <= 1e-9 * max(1, ref), (i, ref, de[i])
    yy, xx = np.divmod(np.arange(N), W)
    act = (xx >= l5[0]) & (xx < W - l5[1]) & (yy >= l5[2]) & (yy < H - l5[3])
    out = {'pixels': N, 'mean': float(de.mean()), 'p95': nearest_rank(de, 0.95),
           'p99': nearest_rank(de, 0.99), 'max': float(de.max()),
           'active_pixels': int(act.sum()), 'active_mean': float(de[act].mean()),
           'active_p95': nearest_rank(de[act], 0.95),
           'clamped_pixels_candidate': clamped[0], 'clamped_pixels_reference': clamped[1]}
    return out


def levels(rpu_path):
    rpu = json.loads(Path(rpu_path).read_text())[0]
    dm = rpu['vdr_dm_data']
    blocks = []
    for key in ('cmv29_metadata', 'cmv40_metadata'):
        for b in (dm.get(key) or {}).get('ext_metadata_blocks', []):
            blocks.extend(b.items())
    return dm, blocks


def closed_form_params(rpu_path, nits, floor, prim, smast):
    """dm_shader_control PARAMS lines from the frame's original RPU export (raw RPU units)."""
    _, blocks = levels(rpu_path)
    out = []
    for name, v in blocks:
        if name == 'Level1':
            out.append(f"l1 {v['min_pq']} {v['avg_pq']} {v['max_pq']}")
        elif name == 'Level2':
            out.append('l2 ' + ' '.join(str(v[k]) for k in (
                'target_max_pq', 'trim_slope', 'trim_offset', 'trim_power',
                'trim_chroma_weight', 'trim_saturation_gain', 'ms_weight')))
        elif name == 'Level3':
            out.append(f"l3 {v['min_pq_offset']} {v['avg_pq_offset']} {v['max_pq_offset']}")
        elif name == 'Level5':
            out.append('l5 ' + ' '.join(str(v[k]) for k in (
                'active_area_left_offset', 'active_area_right_offset',
                'active_area_top_offset', 'active_area_bottom_offset')))
        elif name == 'Level6':
            out.append(f"l6 {v['min_display_mastering_luminance']} {v['max_display_mastering_luminance']}")
        elif name == 'Level8':
            g = lambda k, d: v.get(k, d)
            vals = [v['target_display_index'], v['length'], v['trim_slope'], v['trim_offset'],
                    v['trim_power'], v['trim_chroma_weight'], v['trim_saturation_gain'], v['ms_weight'],
                    g('target_mid_contrast', 2048), g('clip_trim', 2048)]
            vals += [g(f'saturation_vector_field{k}', 128) for k in range(6)]
            vals += [g(f'hue_vector_field{k}', 128) for k in range(6)]
            out.append('l8 ' + ' '.join(map(str, vals)))
        elif name == 'Level9':
            out.append(f"l9 {v['source_primary_index']}")
        elif name == 'Level10':
            out.append(f"l10 {v['target_display_index']} {v['target_max_pq']} {v['target_min_pq']} "
                       f"{v['target_primary_index']}")
        elif name == 'Level254':
            out.append('l254')
    out.append(f'target {nits:g} {floor:g} {prim} {smast:g}')
    return '\n'.join(out) + '\n'


def target_plan(frame, target):
    """(nits, reference target kind, closed-form prim code, lp control tail) or None."""
    peak = (frame['l6'] or {}).get('max_display_mastering_luminance', 4000)
    if target == 'sdr100':
        return 100, 'sdr100', 2, f'bt1886 {SDR_BLACK} 100 bt709'
    nits = int(target.split('-')[1])
    if nits == peak:
        if frame['family'] == 'cm29':
            return None      # CM v2.9 offers fixed targets only, and a same-peak target is refused
        nits -= 1            # CM v4.0 custom target one nit below; every mapper uses it
    return nits, 'p3', 1, f'pq {HDR_BLACK} {nits} p3'


def render_reference(adapter, d, xml, src, dst, family, kind, nits, black):
    r = subprocess.run([str(adapter), 'render', str(d), str(xml), str(src), str(dst), family, kind,
                        f'{nits:g}', f'{black:g}'], capture_output=True, text=True, timeout=900)
    lines = r.stdout.strip().splitlines()
    if r.returncode or not lines:
        return {'exit': r.returncode or -1, 'command': None, 'target_display': [], 'tool_sha256': None}
    return json.loads(lines[-1])


def main():
    work, adapter, dmc, image, metric_py = (Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]),
                                           sys.argv[4], Path(sys.argv[5]))
    spec = importlib.util.spec_from_file_location('harness_metric', metric_py)
    metric = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(metric)
    frames = json.loads((work / 'frames.json').read_text())
    only = set(sys.argv[6:])
    results = work / 'results.jsonl'
    done = set()
    if results.exists():
        done = {(r['frame'], r['target'], r['mapper']) for r in map(json.loads, results.read_text().splitlines())}
    for frame in frames:
        if only and frame['id'] not in only:
            continue
        fd = work / 'frames' / frame['id']
        src_rgb, src_rgba = fd / 'src_rgb.f32', fd / 'src_rgba.f32'
        if not src_rgb.exists():
            raw = subprocess.run(['zstd', '-dc', str(fd / 'master.rgba16.zst')], check=True,
                                 capture_output=True).stdout
            assert hashlib.sha256(raw).hexdigest() == frame['master_rgba16_sha256']
            u = np.frombuffer(raw, np.uint16).reshape(N, 4)
            assert (u[:, 3] == 65535).all()
            rgb = (u[:, :3].astype(np.float64) / 65535.0).astype(np.float32)
            rgb.tofile(src_rgb)
            np.concatenate([rgb, np.ones((N, 1), np.float32)], axis=1).tofile(src_rgba)
        dm, blocks = levels(fd / 'rpu.json')
        l1 = dict(blocks)['Level1']
        smin = float(pq_eotf(np.array(dm['source_min_pq'] / 4095.0)))
        smax = float(pq_eotf(np.array(dm['source_max_pq'] / 4095.0)))
        smast = (frame['l6'] or {}).get('max_display_mastering_luminance', 4000)
        for target in TARGETS:
            plan = target_plan(frame, target)
            base = {'frame': frame['id'], 'title': frame['title'], 'family': frame['family'], 'target': target}
            if plan is None:
                if (frame['id'], target, 'all') not in done:
                    with results.open('a') as f:
                        f.write(json.dumps({**base, 'mapper': 'all', 'status': 'unavailable',
                                            'reason': 'stock CM v2.9 targets only; same-peak target refused'}) + '\n')
                continue
            nits, ref_kind, prim, lp_tail = plan
            td = fd / target
            td.mkdir(exist_ok=True)
            ref = td / 'reference.yuv'
            if not ref.exists():
                info = render_reference(adapter, td, fd / 'm.xml', src_rgb, ref, frame['family'], ref_kind, nits,
                                        SDR_BLACK if ref_kind == 'sdr100' else HDR_BLACK)
                rc, shown = info['exit'], info['target_display']
                ok = rc == 0 and ref.exists() and ref.stat().st_size == N * 12
                (td / 'reference.json').write_text(json.dumps({
                    **info, 'output_sha256': sha(ref) if ok else None}, indent=1) + '\n')
                if not ok:
                    with results.open('a') as f:
                        f.write(json.dumps({**base, 'mapper': 'all', 'status': 'reference-failed',
                                            'exit': rc, 'target_display': shown}) + '\n')
                    ref.unlink(missing_ok=True)
                    continue
            refinfo = json.loads((td / 'reference.json').read_text())
            R = load_rgb(ref, 3)
            mappers = {}
            cf_out = td / 'closed.f32'
            if not cf_out.exists():
                (td / 'closed.params').write_text(closed_form_params(fd / 'rpu.json', nits, HDR_BLACK if prim != 2 else SDR_BLACK, prim, smast))
                rc, so, se = run([str(dmc), str(td / 'closed.params'), str(src_rgba), str(W), str(H), str(cf_out)], timeout=1800)
                (td / 'closed.log').write_text(so + se)
                assert rc == 0, se[-2000:]
            mappers['closed-form'] = (cf_out, 4, None)
            for curve in CURVES:
                out = td / f'lp-{curve}.f32'
                ctl = td / f'lp-{curve}.ctl'
                if not out.exists():
                    ctl.write_text(f'{W} {H}\n{smin:.9g} {smax:.9g} {l1["max_pq"] / 4095.0:.9g} '
                                   f'{l1["avg_pq"] / 4095.0:.9g}\n{lp_tail}\n{curve}\n')
                    rc, so, se = run(['docker', 'run', '--rm', '--network', 'none', '--cpus', '4', '--memory', '3g', '--memory-swap', '3g',
                                      '--user', f'{os.getuid()}:{os.getgid()}', '-v', f'{td}:/w',
                                      '-v', f'{src_rgb}:/in/src.f32:ro', image,
                                      f'/w/{ctl.name}', '/in/src.f32', f'/w/{out.name}'], timeout=1800)
                    (td / f'lp-{curve}.log').write_text(so + se)
                    assert rc == 0, se[-2000:]
                mappers[f'libplacebo-{curve}'] = (out, 3, 'bt1886' if target == 'sdr100' else None)
            for name, (path, ch, decode) in mappers.items():
                if (frame['id'], target, name) in done:
                    continue
                X = load_rgb(path, ch)
                if decode == 'bt1886':
                    X = bt1886_to_pq2020(X)
                t0 = time.time()
                row = {**base, 'mapper': name, 'status': 'scored', 'target_nits': nits,
                       'target_black_nits': SDR_BLACK if target == 'sdr100' else HDR_BLACK,
                       'reference_target_display': refinfo['target_display'],
                       'reference_sha256': refinfo['output_sha256'], 'output_sha256': sha(path),
                       **score(X, R, frame['l5'], metric)}
                row['score_seconds'] = round(time.time() - t0, 1)
                with results.open('a') as f:
                    f.write(json.dumps(row) + '\n')
                print(json.dumps({k: row[k] for k in ('frame', 'target', 'mapper', 'mean', 'p95')}), flush=True)


if __name__ == '__main__':
    main()
