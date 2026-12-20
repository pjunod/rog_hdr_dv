#include "dv_sink.h"

#include <math.h>
#include <string.h>

#include <libdisplay-info/cta.h>
#include <libdisplay-info/edid.h>
#include <libdisplay-info/info.h>

/* D65 in CIE 1931 xy, as CTA-861 and BT.2020 state it. */
#define D65_X 0.3127
#define D65_Y 0.3290

double dv_hdmi_pq12_to_nits(int code)
{
    /* SMPTE ST 2084 constants. */
    const double m1 = 2610.0 / 16384, m2 = 2523.0 / 4096 * 128;
    const double c1 = 3424.0 / 4096, c2 = 2413.0 / 4096 * 32, c3 = 2392.0 / 4096 * 32;
    if (code <= 0)
        return 0;
    if (code > 4095)
        code = 4095;
    double e = pow(code / 4095.0, 1 / m2);
    double num = e - c1 > 0 ? e - c1 : 0;
    return 10000 * pow(num / (c2 - c3 * e), 1 / m1);
}

static int refuse(struct dv_hdmi_sink *out, const char **why, int status, const char *reason)
{
    memset(out, 0, sizeof(*out));
    *why = reason;
    return status;
}

static const struct di_cta_dolby_video_block *find_block(const struct di_edid *edid)
{
    const struct di_edid_ext *const *ext = di_edid_get_extensions(edid);
    for (; ext && *ext; ext++) {
        if (di_edid_ext_get_tag(*ext) != DI_EDID_EXT_CEA)
            continue;
        const struct di_edid_cta *cta = di_edid_ext_get_cta(*ext);
        const struct di_cta_data_block *const *block = cta ? di_edid_cta_get_data_blocks(cta) : NULL;
        for (; block && *block; block++) {
            if (di_cta_data_block_get_tag(*block) == DI_CTA_DATA_BLOCK_DOLBY_VIDEO)
                return di_cta_data_block_get_dolby_video(*block);
        }
    }
    return NULL;
}

static void set_xy(struct dv_hdmi_sink *s, double rx, double ry, double gx, double gy,
                   double bx, double by, double wx, double wy)
{
    const double xy[8] = {rx, ry, gx, gy, bx, by, wx, wy};
    memcpy(s->xy, xy, sizeof(xy));
}

/* The primaries must form a counter-clockwise or clockwise triangle of real
 * chromaticities with the white inside it; a block that fails this is not a
 * display a mapping can aim for. */
static bool xy_usable(const double v[8])
{
    for (int i = 0; i < 8; i++)
        if (!(v[i] > 0 && v[i] < 1))
            return false;
    double area = (v[2] - v[0]) * (v[5] - v[1]) - (v[4] - v[0]) * (v[3] - v[1]);
    if (!(fabs(area) > 1e-6))
        return false;
    for (int i = 0; i < 3; i++) {
        const double *a = &v[2 * i], *b = &v[2 * ((i + 1) % 3)];
        double side = (b[0] - a[0]) * (v[7] - a[1]) - (b[1] - a[1]) * (v[6] - a[0]);
        if (side * area <= 0)
            return false;
    }
    return true;
}

int dv_hdmi_sink_from_edid(const uint8_t *edid, size_t size,
                           struct dv_hdmi_sink *out, const char **why)
{
    memset(out, 0, sizeof(*out));
    *why = NULL;
    if (!edid || size < 128 || size % 128)
        return refuse(out, why, -1, "the EDID is not a whole number of 128-byte blocks");
    struct di_info *info = di_info_parse_edid(edid, size);
    if (!info)
        return refuse(out, why, -1, "libdisplay-info cannot parse the EDID");
    const struct di_edid *parsed = di_info_get_edid(info);
    const struct di_cta_dolby_video_block *dv = parsed ? find_block(parsed) : NULL;
    if (!dv) {
        di_info_destroy(info);
        return refuse(out, why, 0, "the EDID has no Dolby Vision block");
    }

    struct dv_hdmi_sink s = {0};
    int status = 1;
    const char *reason = NULL;
    /* libdisplay-info 0.3.0 parses versions 3-7 as a success with version 0
     * and no block, so a missing block, not the version, says "unknown". */
    switch (dv->version) {
    case DI_CTA_DOLBY_VIDEO_VERSION0: {
        if (!dv->v0)
            goto unknown;
        const struct di_cta_dolby_video_block_v0 *b = dv->v0;
        s.block_version = 0;
        s.standard = true;
        s.yuv422_12bit = b->yuv422_12bit;
        s.global_dimming = b->global_dimming;
        s.min_nits = dv_hdmi_pq12_to_nits(b->target_pq_12b_level_min);
        s.max_nits = dv_hdmi_pq12_to_nits(b->target_pq_12b_level_max);
        s.luminance_source = "pq-12bit";
        set_xy(&s, b->red_x, b->red_y, b->green_x, b->green_y, b->blue_x, b->blue_y,
               b->white_x, b->white_y);
        s.xy_source = "v0-12bit";
        break;
    }
    case DI_CTA_DOLBY_VIDEO_VERSION1: {
        if (!dv->v1)
            goto unknown;
        const struct di_cta_dolby_video_block_v1 *b = dv->v1;
        s.block_version = 1;
        s.standard = true;
        s.low_latency = b->mode_low_latency;
        s.yuv422_12bit = b->yuv422_12bit;
        s.global_dimming = b->global_dimming;
        s.min_nits = b->target_luminance_min;
        s.max_nits = b->target_luminance_max;
        s.luminance_source = "nits";
        set_xy(&s, b->red_x, b->red_y, b->green_x, b->green_y, b->blue_x, b->blue_y,
               D65_X, D65_Y);
        /* libdisplay-info marks the compact 7-byte layout unique_primaries. */
        s.xy_source = b->unique_primaries ? "v1-compact" : "v1-8bit";
        break;
    }
    case DI_CTA_DOLBY_VIDEO_VERSION2: {
        if (!dv->v2)
            goto unknown;
        const struct di_cta_dolby_video_block_v2 *b = dv->v2;
        s.block_version = 2;
        s.standard = b->mode_standard;
        s.low_latency = true;
        s.low_latency_444 = b->mode_low_latency_hdmi;
        s.low_latency_444_bits = !b->mode_low_latency_hdmi ? 0
                                : b->yuv444 == DI_CTA_DOLBY_VIDEO_YUV444_12_BITS ? 12
                                : b->yuv444 == DI_CTA_DOLBY_VIDEO_YUV444_10_BITS ? 10 : 0;
        s.yuv422_12bit = b->yuv422_12bit;
        s.global_dimming = b->global_dimming;
        s.min_nits = dv_hdmi_pq12_to_nits(b->target_pq_12b_level_min);
        s.max_nits = dv_hdmi_pq12_to_nits(b->target_pq_12b_level_max);
        s.luminance_source = "pq-12bit";
        set_xy(&s, b->red_x, b->red_y, b->green_x, b->green_y, b->blue_x, b->blue_y,
               D65_X, D65_Y);
        s.xy_source = "v2-compact";
        break;
    }
    default:
    unknown:
        status = -1;
        reason = "the Dolby block has an unknown version";
    }
    di_info_destroy(info);
    if (status < 0)
        return refuse(out, why, -1, reason);
    if (!(s.max_nits > s.min_nits) || !(s.min_nits >= 0) || !(s.max_nits <= 10000))
        return refuse(out, why, -1, "the Dolby block's target luminance range is unusable");
    if (!xy_usable(s.xy))
        return refuse(out, why, -1, "the Dolby block's primaries are unusable");
    *out = s;
    return 1;
}
