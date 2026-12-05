#!/usr/bin/env python3
"""Make a CPU-only build of Plurx's closed-form display-management control.

The Plurx control `tools/dv_processing/controls/dm_shader_control.c` renders a
raster with the production shader and with `dv_dm_cpu_render`, the
double-precision CPU reference of the same `dv_dm.h` equations (Plurx qualifies
the shader against it). This copy keeps metadata preparation and the CPU
reference only, so it needs no libplacebo. The Plurx checkout is read, never
edited. Output: OUT/dv_processing/*.h, OUT/dv_processing/controls/dm_cpu_control.c,
OUT/libdovi/rpu_parser.h and OUT/source.sha256.

usage: prepare_closed_form_control.py PLURX_CHECKOUT LIBDOVI_RPU_PARSER_H OUT
Build: cc -O2 -std=c11 -IOUT OUT/dv_processing/controls/dm_cpu_control.c -o dm_cpu_control -lm
Run:   dm_cpu_control PARAMS RGBA_F32_IN W H CPU_OUT   (PARAMS as dm_shader_control.c)
"""
import hashlib
import shutil
import sys
from pathlib import Path


def once(text, old, new, label):
    if text.count(old) != 1:
        raise SystemExit(f'expected exactly one {label}')
    return text.replace(old, new, 1)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    plurx, rpu_parser, out = map(Path, sys.argv[1:4])
    src_dir = plurx / 'tools/dv_processing'
    control = src_dir / 'controls/dm_shader_control.c'
    dv = out / 'dv_processing'
    (dv / 'controls').mkdir(parents=True)
    (out / 'libdovi').mkdir()
    shutil.copy2(rpu_parser, out / 'libdovi/rpu_parser.h')
    for header in sorted(src_dir.glob('*.h')):
        shutil.copy2(header, dv / header.name)

    header = (dv / 'dv_dm.h').read_text()
    marker = '// ------------------------------------------------------------------ GLSL'
    if header.count(marker) != 1:
        raise SystemExit('expected one GLSL section in dv_dm.h')
    header = header[:header.index(marker)] + '#endif\n'
    header = once(header, '#include <libplacebo/shaders/custom.h>\n', '', 'custom.h include')
    header = once(header, '#include <libplacebo/dispatch.h>\n', '', 'dispatch.h include')
    (dv / 'dv_dm.h').write_text(header)

    text = control.read_text()
    text = once(text, '#include <libplacebo/vulkan.h>\n', '', 'vulkan include')
    start = text.index('static char *replace_all(')
    end = text.index('int main(int argc, char **argv) {', start)
    text = text[:start] + text[end:]
    text = once(text, '  if (argc > 1 && !strcmp(argv[1], "--pq-helper")) return pq_helper(argc, argv);\n',
                '', 'pq-helper branch')
    text = once(text, 'require(argc == 7', 'require(argc == 6', 'argc check')
    text = once(text,
                '  float *pix = malloc(n * 16), *gpu_out = malloc(n * 16), *cpu_out = malloc(n * 16);\n'
                '  require(pix && gpu_out && cpu_out, "memory");',
                '  float *pix = malloc(n * 16), *cpu_out = malloc(n * 16);\n  require(pix && cpu_out, "memory");',
                'allocation')
    gpu_start = text.index('  pl_log log = pl_log_create(PL_API_VER, NULL);')
    cpu_call = '  require(dv_dm_cpu_render(&f, pix, w, h, cpu_out), "CPU reference");\n'
    gpu_end = text.index(cpu_call, gpu_start) + len(cpu_call)
    text = text[:gpu_start] + cpu_call + text[gpu_end:]
    text = once(text,
                '  FILE *o1 = fopen(argv[5], "wb"), *o2 = fopen(argv[6], "wb");\n'
                '  require(o1 && o2 && fwrite(gpu_out, 16, n, o1) == n && fwrite(cpu_out, 16, n, o2) == n'
                ' && !fclose(o1) && !fclose(o2), "outputs");',
                '  FILE *o = fopen(argv[5], "wb");\n'
                '  require(o && fwrite(cpu_out, 16, n, o) == n && !fclose(o), "CPU output");',
                'outputs')
    text = once(text,
                '  pl_tex_destroy(gpu, &rb); pl_tex_destroy(gpu, &source); dv_dm_destroy(gpu);\n'
                '  pl_vulkan_destroy(&vk); pl_log_destroy(&log);\n'
                '  free(pix); free(gpu_out); free(cpu_out);',
                '  free(pix); free(cpu_out);', 'cleanup')
    text = ('// CPU-only copy of Plurx dm_shader_control.c made by rog_hdr_dv\n'
            '// tools/libplacebo_baseline/prepare_closed_form_control.py.\n'
            '// usage: dm_cpu_control PARAMS RGBA_F32_IN W H CPU_OUT\n' + text)
    (dv / 'controls/dm_cpu_control.c').write_text(text)

    lines = [f'{sha(control)}  plurx:{control.relative_to(plurx)}',
             f'{sha(rpu_parser)}  libdovi/rpu_parser.h']
    lines += [f'{sha(h)}  plurx:{h.relative_to(plurx)}' for h in sorted(src_dir.glob('*.h'))]
    lines.append(f'{sha(dv / "controls/dm_cpu_control.c")}  generated:dm_cpu_control.c')
    (out / 'source.sha256').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
