// Banding: a shallow PQ ramp drawn by libplacebo into a 10-bit target (dithered)
// and into RGBA16F that is then rounded to 10 bits without dither, as a
// compositor with a 10-bit framebuffer would store it.
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <libplacebo/log.h>
#include <libplacebo/vulkan.h>
#include <libplacebo/renderer.h>
enum { W = 3840, H = 64, B = 16 };
static float half(uint16_t h) { int e = h >> 10 & 31; float m = h & 1023; return e ? ldexpf(1024 + m, e - 25) : ldexpf(m, -24); }
static void on_log(void *p, enum pl_log_level l, const char *m) { if (l <= PL_LOG_ERR) fprintf(stderr, "libplacebo: %s\n", m); }
static void report(const char *n, const double *v, const double *want)
{   // v: green, 0..1023 codes. Block means show what the eye averages; runs show flat bands.
    double worst = 0, sum = 0; int run = 0, longest = 0, levels = 0;
    for (int x = 0; x + B <= W; x += B) {
        double m = 0; for (int y = 0; y < H; y++) for (int i = 0; i < B; i++) m += v[y * W + x + i];
        double t = 0; for (int i = 0; i < B; i++) t += want[x + i];
        double e = fabs(m / (B * H) - t / B); sum += e; worst = fmax(worst, e);
    }
    for (int x = 1; x < W; x++) { bool same = true; for (int y = 0; y < H; y++) same &= v[y * W + x] == v[y * W + x - 1]; run = same ? run + 1 : 0; if (!same) levels++; longest = run > longest ? run : longest; }
    printf("%-30s block error mean %.3f worst %.3f codes | longest flat band %d px | column changes %d\n", n, sum / (W / B), worst, longest + 1, levels);
}
int main(void)
{
    pl_log log = pl_log_create(PL_API_VER, pl_log_params(.log_cb = on_log, .log_level = PL_LOG_WARN));
    pl_vulkan vk = pl_vulkan_create(log, pl_vulkan_params(.allow_software = true)); if (!vk) return 2;
    pl_gpu gpu = vk->gpu; pl_renderer rr = pl_renderer_create(log, gpu);
    static uint16_t src[H][W][4]; static double want[W], v[W * H];
    struct { const char *n; double lo, hi; } R[] = { { "dark", 0.10, 0.13 }, { "mid", 0.40, 0.43 }, { "bright", 0.70, 0.73 } };
    for (int r = 0; r < 3; r++) {
        for (int x = 0; x < W; x++) { double s = R[r].lo + (R[r].hi - R[r].lo) * x / (W - 1); uint16_t q = lrint(s * 65535); want[x] = q / 65535.0 * 1023; for (int y = 0; y < H; y++) for (int c = 0; c < 4; c++) src[y][x][c] = c < 3 ? q : 65535; }
        pl_tex in = pl_tex_create(gpu, pl_tex_params(.w = W, .h = H, .format = pl_find_named_fmt(gpu, "rgba16"), .sampleable = true, .initial_data = src));
        for (int k = 0; k < 2; k++) {
            pl_fmt f = pl_find_named_fmt(gpu, k ? "rgba16hf" : "rgb10a2"); if (!in || !f) return 3;
            pl_tex out = pl_tex_create(gpu, pl_tex_params(.w = W, .h = H, .format = f, .renderable = true, .host_readable = true, .storable = f->caps & PL_FMT_CAP_STORABLE, .blit_dst = f->caps & PL_FMT_CAP_BLITTABLE)); if (!out) return 4;
            struct pl_frame a = { .num_planes = 1, .planes = {{ .texture = in, .components = 4, .component_mapping = {0,1,2,3} }}, .repr = pl_color_repr_rgb, .color = pl_color_space_hdr10 };
            struct pl_frame b = a; b.planes[0].texture = out; int bits = k ? 16 : 10; b.repr.bits = (struct pl_bit_encoding) { bits, bits, 0 };
            if (!pl_render_image(rr, &a, &b, &pl_render_default_params)) return 5;
            void *buf = malloc((size_t) W * H * 8); if (!pl_tex_download(gpu, pl_tex_transfer_params(.tex = out, .ptr = buf))) return 6;
            for (int i = 0; i < W * H; i++) v[i] = k ? rint(half(((uint16_t *) buf)[i * 4 + 1]) * 1023) : (((uint32_t *) buf)[i] >> 10 & 1023);
            char n[64]; snprintf(n, sizeof n, "%s: %s", R[r].n, k ? "16F, rounded" : "10-bit, dithered"); report(n, v, want);
            free(buf); pl_tex_destroy(gpu, &out);
        }
        pl_tex_destroy(gpu, &in);
    }
    pl_renderer_destroy(&rr); pl_vulkan_destroy(&vk); pl_log_destroy(&log); return 0;
}
