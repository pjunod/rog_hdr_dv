/*
 * Stock libplacebo display mapping of one reconstructed Dolby Vision frame.
 *
 * Renders an already reshaped (post-RPU-reconstruction) PQ BT.2020 RGB frame
 * with an unmodified upstream libplacebo and `pl_render_default_params`,
 * supplying the Dolby Vision metadata that upstream consumes for display
 * mapping: the RPU source minimum/maximum (as `pl_map_avdovi_metadata` sets
 * hdr.min_luma/max_luma) and level-1 max/avg (hdr.max_pq_y/avg_pq_y). Upstream
 * does not consume L2/L8 trims, L3 or L5, so none are passed.
 *
 * Only the tone-mapping function may be overridden. Everything else is the
 * library default (perceptual gamut mapping, peak detection, metadata ANY).
 *
 * usage: stock_render CONTROL INPUT_RGB_F32LE OUTPUT_RGB_F32LE
 * CONTROL (whitespace separated):
 *   W H
 *   SRC_MIN_NITS SRC_MAX_NITS L1_MAX_PQ L1_AVG_PQ      (PQ values in [0,1])
 *   pq|bt1886 TARGET_MIN_NITS TARGET_MAX_NITS bt2020|p3|bt709
 *   default|bt2390|spline
 * pq targets are written as PQ BT.2020 with the target gamut declared as the
 * target volume (hdr.prim); bt1886 targets are written as BT.1886 signal in
 * the target primaries and decoded downstream with the BT.1886 EOTF.
 */
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <libplacebo/colorspace.h>
#include <libplacebo/renderer.h>
#include <libplacebo/vulkan.h>

static void die(const char *msg)
{
    fprintf(stderr, "stock_render: %s\n", msg);
    exit(2);
}

static enum pl_color_primaries prim_of(const char *s)
{
    if (!strcmp(s, "bt2020")) return PL_COLOR_PRIM_BT_2020;
    if (!strcmp(s, "p3")) return PL_COLOR_PRIM_DISPLAY_P3;
    if (!strcmp(s, "bt709")) return PL_COLOR_PRIM_BT_709;
    die("unknown primaries");
    return PL_COLOR_PRIM_UNKNOWN;
}

int main(int argc, char **argv)
{
    if (argc != 4)
        die("usage: stock_render CONTROL INPUT_RGB_F32LE OUTPUT_RGB_F32LE");
    FILE *c = fopen(argv[1], "r");
    if (!c) die("control open");
    int w, h;
    float smin, smax, l1max, l1avg, tmin, tmax;
    char kind[16], tprim[16], curve[16];
    if (fscanf(c, "%d %d %f %f %f %f %15s %f %f %15s %15s", &w, &h, &smin, &smax,
               &l1max, &l1avg, kind, &tmin, &tmax, tprim, curve) != 11)
        die("control syntax");
    fclose(c);
    if (w < 1 || h < 1 || w > 8192 || h > 8192 || !(smax > smin) || !(tmax > tmin) ||
        l1max < 0 || l1max > 1 || l1avg < 0 || l1avg > l1max)
        die("control values");

    struct pl_frame src = {.num_planes = 1}, dst = {.num_planes = 1};
    src.repr = (struct pl_color_repr) {
        .sys = PL_COLOR_SYSTEM_RGB, .levels = PL_COLOR_LEVELS_FULL, .alpha = PL_ALPHA_NONE};
    src.color = (struct pl_color_space) {
        .primaries = PL_COLOR_PRIM_BT_2020, .transfer = PL_COLOR_TRC_PQ,
        .hdr = {.min_luma = smin, .max_luma = smax, .max_pq_y = l1max, .avg_pq_y = l1avg}};
    dst.repr = (struct pl_color_repr) {
        .sys = PL_COLOR_SYSTEM_RGB, .levels = PL_COLOR_LEVELS_FULL, .alpha = PL_ALPHA_NONE};
    if (!strcmp(kind, "pq")) {
        dst.color = (struct pl_color_space) {
            .primaries = PL_COLOR_PRIM_BT_2020, .transfer = PL_COLOR_TRC_PQ,
            .hdr = {.min_luma = tmin, .max_luma = tmax,
                    .prim = *pl_raw_primaries_get(prim_of(tprim))}};
    } else if (!strcmp(kind, "bt1886")) {
        dst.color = (struct pl_color_space) {
            .primaries = prim_of(tprim), .transfer = PL_COLOR_TRC_BT_1886,
            .hdr = {.min_luma = tmin, .max_luma = tmax}};
    } else {
        die("unknown target kind");
    }
    src.crop = dst.crop = (pl_rect2df) {0, 0, w, h};

    struct pl_color_map_params cmap = pl_color_map_default_params;
    struct pl_render_params params = pl_render_default_params;
    if (!strcmp(curve, "bt2390")) {
        cmap.tone_mapping_function = &pl_tone_map_bt2390;
        params.color_map_params = &cmap;
    } else if (!strcmp(curve, "spline")) {
        cmap.tone_mapping_function = &pl_tone_map_spline;
        params.color_map_params = &cmap;
    } else if (strcmp(curve, "default")) {
        die("unknown tone curve");
    }

    size_t n = (size_t) w * h;
    float *rgb = malloc(n * 12), *in = calloc(n * 4, sizeof(float)), *out = calloc(n * 4, sizeof(float));
    if (!rgb || !in || !out) die("memory");
    FILE *f = fopen(argv[2], "rb");
    if (!f || fread(rgb, 12, n, f) != n || fgetc(f) != EOF) die("exact input raster");
    fclose(f);
    for (size_t i = 0; i < n; i++) {
        in[4 * i + 0] = rgb[3 * i + 0];
        in[4 * i + 1] = rgb[3 * i + 1];
        in[4 * i + 2] = rgb[3 * i + 2];
        in[4 * i + 3] = 1.0f;
    }

    pl_log log = pl_log_create(PL_API_VER, pl_log_params(
        .log_cb = pl_log_simple, .log_priv = stderr, .log_level = PL_LOG_WARN));
    pl_vulkan vk = pl_vulkan_create(log, pl_vulkan_params(.allow_software = true));
    if (!vk) die("vulkan");
    pl_gpu gpu = vk->gpu;
    pl_fmt fmt = pl_find_fmt(gpu, PL_FMT_FLOAT, 4, 32, 32,
                             PL_FMT_CAP_SAMPLEABLE | PL_FMT_CAP_RENDERABLE);
    if (!fmt) die("rgba32f format");
    pl_tex stex = pl_tex_create(gpu, pl_tex_params(.w = w, .h = h, .format = fmt,
                                .sampleable = true, .initial_data = in));
    pl_tex dtex = pl_tex_create(gpu, pl_tex_params(.w = w, .h = h, .format = fmt,
                                .renderable = true, .host_readable = true));
    pl_renderer rr = pl_renderer_create(log, gpu);
    if (!stex || !dtex || !rr) die("gpu objects");
    src.planes[0] = (struct pl_plane) {.texture = stex, .components = 3,
                                       .component_mapping = {0, 1, 2, -1}};
    dst.planes[0] = (struct pl_plane) {.texture = dtex, .components = 3,
                                       .component_mapping = {0, 1, 2, -1}};
    if (!pl_render_image(rr, &src, &dst, &params))
        die("render");
    struct pl_render_errors errs = pl_renderer_get_errors(rr);
    if (!pl_tex_download(gpu, pl_tex_transfer_params(.tex = dtex, .ptr = out)))
        die("download");
    for (size_t i = 0; i < n; i++) {
        rgb[3 * i + 0] = out[4 * i + 0];
        rgb[3 * i + 1] = out[4 * i + 1];
        rgb[3 * i + 2] = out[4 * i + 2];
    }
    f = fopen(argv[3], "wb");
    if (!f || fwrite(rgb, 12, n, f) != n || fclose(f)) die("output write");
    printf("{\"libplacebo\":\"%s\",\"api\":%d,\"device\":\"%s\",\"curve\":\"%s\",\"render_errors\":%d}\n",
           PL_VERSION, PL_API_VER, vk->phys_device ? "vulkan" : "?", curve, (int) errs.errors);

    pl_renderer_destroy(&rr);
    pl_tex_destroy(gpu, &stex);
    pl_tex_destroy(gpu, &dtex);
    pl_vulkan_destroy(&vk);
    pl_log_destroy(&log);
    free(rgb); free(in); free(out);
    return errs.errors ? 3 : 0;
}
