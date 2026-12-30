/* dv-hdmi-output: choose a television's output format and depth, then play.
 *
 *   dv-hdmi-output LEASE-FD FORMAT BPC COMMAND [ARG...]
 *   dv-hdmi-output --check CONNECTOR FORMAT BPC
 *
 * Many televisions take low-latency Dolby Vision only as 12-bit YCbCr 4:2:2.
 * NVIDIA's driver (seen in 620.73.04, absent from 615.71.09) chooses the
 * output with two connector properties, NV_CONNECTOR_COLOR_FORMAT and
 * NV_CONNECTOR_OUTPUT_BPC. FORMAT and BPC are their value names, such as
 * YCbCr422 and 10.
 *
 * Ask for 10 rather than 12: HDMI carries 4:2:2 in 12-bit slots whatever the
 * depth, and nvidia-modeset offers no more than its max_output_color_depth
 * parameter, 10 unless an administrator raised it.
 *
 * The first form sets both on the connector of an inherited DRM lease, in one
 * atomic commit, and becomes COMMAND. The driver keeps the values in every
 * later connector state, so they hold for the modeset the command makes, and
 * after it: dv-hdmi-reset puts them back. The driver refuses a modeset the
 * display or the link cannot carry in that format; it does not substitute one.
 *
 * The second form changes nothing. It reads the named connector (HDMI-A-1)
 * and reports whether the driver has both properties with those values. It
 * says nothing about the display.
 *
 * Exit status: 0 or COMMAND's own, 64 usage, 69 when the output cannot be set
 * (COMMAND was not started) or the check fails.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <xf86drm.h>
#include <xf86drmMode.h>

#define EX_USAGE 64
#define EX_UNAVAILABLE 69
#define MAX_CARDS 16

struct setting {
    const char *property;
    const char *value;
    uint32_t prop_id;
    uint64_t number;
    int found;
};

static void find_settings(int fd, uint32_t connector, struct setting *settings, int count)
{
    for (int k = 0; k < count; k++)
        settings[k].found = 0;
    drmModeObjectProperties *props =
        drmModeObjectGetProperties(fd, connector, DRM_MODE_OBJECT_CONNECTOR);
    if (!props)
        return;
    for (uint32_t i = 0; i < props->count_props; i++) {
        drmModePropertyRes *info = drmModeGetProperty(fd, props->props[i]);
        for (int k = 0; info && k < count; k++) {
            if (strcmp(info->name, settings[k].property))
                continue;
            for (int e = 0; e < info->count_enums; e++) {
                if (strcmp(info->enums[e].name, settings[k].value))
                    continue;
                settings[k].prop_id = info->prop_id;
                settings[k].number = info->enums[e].value;
                settings[k].found = 1;
            }
        }
        drmModeFreeProperty(info);
    }
    drmModeFreeObjectProperties(props);
}

static const struct setting *missing(const struct setting *settings, int count)
{
    for (int k = 0; k < count; k++)
        if (!settings[k].found)
            return &settings[k];
    return NULL;
}

static int set_output(int fd, struct setting *settings, int count)
{
    if (!drmIsKMS(fd)) {
        fprintf(stderr, "dv-hdmi-output: descriptor %d is not a KMS device\n", fd);
        return -1;
    }
    if (drmSetClientCap(fd, DRM_CLIENT_CAP_ATOMIC, 1)) {
        fprintf(stderr, "dv-hdmi-output: no atomic modesetting: %s\n", strerror(errno));
        return -1;
    }
    drmModeRes *res = drmModeGetResources(fd);
    drmModeAtomicReq *req = drmModeAtomicAlloc();
    int status = -1;
    if (!res || !req) {
        fprintf(stderr, "dv-hdmi-output: cannot read DRM resources\n");
    } else if (res->count_connectors != 1) {
        /* A lease holds the one connector it was asked for. */
        fprintf(stderr, "dv-hdmi-output: expected one leased connector, found %d\n", res->count_connectors);
    } else {
        uint32_t connector = res->connectors[0];
        find_settings(fd, connector, settings, count);
        const struct setting *none = missing(settings, count);
        if (none) {
            fprintf(stderr, "dv-hdmi-output: the driver has no %s=%s\n", none->property, none->value);
        } else {
            status = 0;
            for (int k = 0; k < count; k++)
                if (drmModeAtomicAddProperty(req, connector, settings[k].prop_id, settings[k].number) < 0)
                    status = -1;
            if (status || drmModeAtomicCommit(fd, req, DRM_MODE_ATOMIC_ALLOW_MODESET, NULL)) {
                fprintf(stderr, "dv-hdmi-output: the output format was not accepted: %s\n", strerror(errno));
                status = -1;
            }
        }
    }
    drmModeAtomicFree(req);
    drmModeFreeResources(res);
    return status;
}

/* 1: supported, 0: the connector exists without the values, -1: not on this card. */
static int check_card(int fd, const char *name, struct setting *settings, int count)
{
    int result = -1;
    drmModeRes *res = drmModeGetResources(fd);
    for (int i = 0; res && i < res->count_connectors && result < 0; i++) {
        /* The Current form reads what the kernel knows without probing. */
        drmModeConnector *connector = drmModeGetConnectorCurrent(fd, res->connectors[i]);
        if (!connector)
            continue;
        const char *type = drmModeGetConnectorTypeName(connector->connector_type);
        char own[64];
        snprintf(own, sizeof(own), "%s-%u", type ? type : "Unknown", connector->connector_type_id);
        if (!strcmp(own, name)) {
            find_settings(fd, connector->connector_id, settings, count);
            result = !missing(settings, count);
        }
        drmModeFreeConnector(connector);
    }
    drmModeFreeResources(res);
    return result;
}

static int check(const char *name, struct setting *settings, int count)
{
    const char *directory = getenv("DV_HDMI_DRI_DIR"); /* the tests' stand-in for /dev/dri */
    for (int card = 0; card < MAX_CARDS; card++) {
        char path[512];
        snprintf(path, sizeof(path), "%s/card%d", directory ? directory : "/dev/dri", card);
        int fd = open(path, O_RDWR | O_CLOEXEC);
        if (fd < 0)
            continue;
        int result = drmIsKMS(fd) ? check_card(fd, name, settings, count) : -1;
        close(fd);
        if (result > 0)
            return 0;
        if (result == 0) {
            const struct setting *none = missing(settings, count);
            fprintf(stderr, "dv-hdmi-output: the driver has no %s=%s on %s\n", none->property, none->value, name);
            return EX_UNAVAILABLE;
        }
    }
    fprintf(stderr, "dv-hdmi-output: no connector %s\n", name);
    return EX_UNAVAILABLE;
}

static int usage(void)
{
    fprintf(stderr, "usage: dv-hdmi-output LEASE-FD FORMAT BPC COMMAND [ARG...]\n"
                    "       dv-hdmi-output --check CONNECTOR FORMAT BPC\n");
    return EX_USAGE;
}

int main(int argc, char **argv)
{
    int checking = argc > 1 && !strcmp(argv[1], "--check");
    if (checking ? argc != 5 : argc < 5)
        return usage();
    struct setting settings[] = {
        {.property = "NV_CONNECTOR_COLOR_FORMAT", .value = argv[checking ? 3 : 2]},
        {.property = "NV_CONNECTOR_OUTPUT_BPC", .value = argv[checking ? 4 : 3]},
    };
    int count = sizeof(settings) / sizeof(settings[0]);
    if (checking)
        return check(argv[2], settings, count);
    char *end = NULL;
    long fd = strtol(argv[1], &end, 10);
    if (end == argv[1] || *end || fd < 0 || fd > INT32_MAX)
        return usage();
    if (set_output((int)fd, settings, count))
        return EX_UNAVAILABLE;
    execvp(argv[4], argv + 4);
    fprintf(stderr, "dv-hdmi-output: cannot start %s: %s\n", argv[4], strerror(errno));
    return EX_UNAVAILABLE;
}
