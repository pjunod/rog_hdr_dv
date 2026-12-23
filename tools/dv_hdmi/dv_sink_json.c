/* dv-sink-json EDID-FILE: print what dv_hdmi_sink_from_edid() reads from an
 * EDID file (for example /sys/class/drm/card1-HDMI-A-1/edid) as one JSON
 * line. Read-only: it opens the file it is given and nothing else.
 * Exit 0 with a sink, 1 with no Dolby block, 2 for an unusable EDID or block. */
#include <stdio.h>
#include <stdlib.h>

#include "dv_sink.h"

static void string_or_null(const char *s)
{
    if (s) printf("\"%s\"", s); else printf("null");
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        fprintf(stderr, "usage: dv-sink-json EDID-FILE\n");
        return 2;
    }
    FILE *f = fopen(argv[1], "rb");
    if (!f) {
        perror(argv[1]);
        return 2;
    }
    uint8_t buf[32768];
    size_t size = fread(buf, 1, sizeof(buf), f);
    int more = fgetc(f) != EOF;
    fclose(f);
    if (more) {
        fprintf(stderr, "%s: larger than %zu bytes\n", argv[1], sizeof(buf));
        return 2;
    }
    struct dv_hdmi_sink s;
    const char *why;
    int status = dv_hdmi_sink_from_edid(buf, size, &s, &why);
    if (status <= 0) {
        printf("{\"status\":%d,\"why\":", status);
        string_or_null(why);
        printf("}\n");
        return status == 0 ? 1 : 2;
    }
    printf("{\"status\":1,\"block_version\":%d,\"standard\":%s,\"low_latency\":%s,"
           "\"low_latency_444\":%s,\"low_latency_444_bits\":%d,\"yuv422_12bit\":%s,"
           "\"global_dimming\":%s,\"min_nits\":%.6f,\"max_nits\":%.6f,\"xy\":[",
           s.block_version, s.standard ? "true" : "false", s.low_latency ? "true" : "false",
           s.low_latency_444 ? "true" : "false", s.low_latency_444_bits,
           s.yuv422_12bit ? "true" : "false", s.global_dimming ? "true" : "false",
           s.min_nits, s.max_nits);
    for (int i = 0; i < 8; i++)
        printf("%s%.8f", i ? "," : "", s.xy[i]);
    printf("],\"luminance_source\":");
    string_or_null(s.luminance_source);
    printf(",\"xy_source\":");
    string_or_null(s.xy_source);
    printf("}\n");
    return 0;
}
