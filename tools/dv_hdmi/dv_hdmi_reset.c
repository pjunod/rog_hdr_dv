/* dv-hdmi-reset FD: clear the Dolby Vision output settings of a leased connector.
 *
 * nvidia-drm copies a connector's vendor InfoFrame, output colour format and
 * output depth into every later connector state, and applies them to whatever
 * the compositor shows next. A player that ends without clearing them (killed,
 * or after its lease was revoked) would leave a television in Dolby Vision
 * mode, or in YCbCr 4:2:2, under the desktop. dv-hdmi-lease runs this tool on
 * a short second lease after the player.
 *
 * FD is an inherited DRM lease descriptor. The tool sets the properties below
 * to 0 (no InfoFrame; the driver's own choice of format and depth) on every
 * leased connector where they are set, in one atomic commit, and changes
 * nothing else. Exit status: 0 cleared or nothing to clear, 1 failure,
 * 64 usage.
 */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <xf86drm.h>
#include <xf86drmMode.h>

static const char *const properties[] = {
    "NV_HDMI_VSIF_METADATA",
    "NV_CONNECTOR_COLOR_FORMAT", /* 0 is Auto, as for the depth */
    "NV_CONNECTOR_OUTPUT_BPC",
};
#define PROPERTIES (sizeof(properties) / sizeof(properties[0]))

/* Adds a clear for every listed property that is set. Returns their number,
 * or -1 when the connector cannot be read or the request cannot grow. */
static int clear_connector(int fd, uint32_t connector, drmModeAtomicReq *req)
{
    drmModeObjectProperties *props =
        drmModeObjectGetProperties(fd, connector, DRM_MODE_OBJECT_CONNECTOR);
    if (!props)
        return -1;
    int added = 0;
    for (uint32_t i = 0; i < props->count_props && added >= 0; i++) {
        drmModePropertyRes *info = drmModeGetProperty(fd, props->props[i]);
        for (size_t k = 0; info && props->prop_values[i] && k < PROPERTIES; k++) {
            if (strcmp(info->name, properties[k]))
                continue;
            if (drmModeAtomicAddProperty(req, connector, info->prop_id, 0) < 0)
                added = -1;
            else
                added++;
            break;
        }
        drmModeFreeProperty(info);
    }
    drmModeFreeObjectProperties(props);
    return added;
}

int main(int argc, char **argv)
{
    char *end = NULL;
    long fd = argc == 2 ? strtol(argv[1], &end, 10) : -1;
    if (argc != 2 || !end || *end || fd < 0 || fd > INT32_MAX) {
        fprintf(stderr, "usage: dv-hdmi-reset LEASE-FD\n");
        return 64;
    }
    if (!drmIsKMS((int)fd)) {
        fprintf(stderr, "dv-hdmi-reset: descriptor %ld is not a KMS device\n", fd);
        return 1;
    }
    if (drmSetClientCap((int)fd, DRM_CLIENT_CAP_ATOMIC, 1)) {
        fprintf(stderr, "dv-hdmi-reset: no atomic modesetting: %s\n", strerror(errno));
        return 1;
    }
    drmModeRes *res = drmModeGetResources((int)fd);
    if (!res) {
        fprintf(stderr, "dv-hdmi-reset: cannot read DRM resources: %s\n", strerror(errno));
        return 1;
    }
    drmModeAtomicReq *req = drmModeAtomicAlloc();
    int pending = 0, status = 0;
    for (int i = 0; req && i < res->count_connectors; i++) {
        int added = clear_connector((int)fd, res->connectors[i], req);
        if (added < 0) {
            fprintf(stderr, "dv-hdmi-reset: cannot read connector %u\n", res->connectors[i]);
            status = 1;
        } else if (added > 0) {
            pending++;
        }
    }
    if (!req)
        status = 1;
    if (pending && !status &&
        drmModeAtomicCommit((int)fd, req, DRM_MODE_ATOMIC_ALLOW_MODESET, NULL)) {
        fprintf(stderr, "dv-hdmi-reset: commit failed: %s\n", strerror(errno));
        status = 1;
    }
    if (!status)
        printf("dv-hdmi-reset: output settings cleared on %d connector(s)\n", pending);
    drmModeAtomicFree(req);
    drmModeFreeResources(res);
    return status;
}
