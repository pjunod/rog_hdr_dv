/* What an HDMI sink accepts as Dolby Vision, read from its EDID.
 *
 * The Dolby Vendor-Specific Video Data Block (CTA-861 extended tag 0x01,
 * OUI 00-D0-46) is parsed by libdisplay-info (MIT); this file only turns its
 * public result into the routes a source can choose and the display target
 * a player-led (low-latency) mapping must aim for. Nothing here signals,
 * sets a mode or touches a device.
 */
#ifndef DV_HDMI_SINK_H
#define DV_HDMI_SINK_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

struct dv_hdmi_sink {
    int block_version;          /* 0, 1 or 2: the Dolby block's version */
    /* Routes the sink advertises. */
    bool standard;              /* TV-led: the sink runs display management */
    bool low_latency;           /* player-led over YUV 4:2:2 12-bit */
    bool low_latency_444;       /* player-led over RGB / YUV 4:4:4 too (v2) */
    int low_latency_444_bits;   /* 10 or 12; 0 when not offered or the block states no depth */
    bool yuv422_12bit;          /* the block's YUV 4:2:2 12-bit flag, as sent */
    bool global_dimming;
    /* The target a player-led mapping aims for. */
    double min_nits, max_nits;
    double xy[8];               /* Rx,Ry,Gx,Gy,Bx,By,Wx,Wy; W is D65 unless v0 states one */
    const char *luminance_source; /* "pq-12bit" (v0, v2) or "nits" (v1) */
    const char *xy_source;      /* "v0-12bit", "v1-8bit", "v1-compact", "v2-compact" */
};

/* 1: the EDID has a usable Dolby block, *out filled.
 * 0: no Dolby block; *why says so.
 * -1: the EDID or its Dolby block cannot be used; *why names the reason.
 * *why is a static string. *out is zeroed on every return. */
int dv_hdmi_sink_from_edid(const uint8_t *edid, size_t size,
                           struct dv_hdmi_sink *out, const char **why);

/* ST 2084 EOTF of a 12-bit PQ code (0..4095), in cd/m². */
double dv_hdmi_pq12_to_nits(int code);

#endif
