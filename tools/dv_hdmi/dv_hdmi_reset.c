/* dv-hdmi-reset FD: clear the vendor InfoFrame on a leased connector.
 *
 * nvidia-drm keeps a connector's NV_HDMI_VSIF_METADATA blob in every later
 * connector state and resends it with whatever the compositor shows next.
 * A player that ends without clearing it (killed, or after its lease was
 * revoked) would leave a television in Dolby Vision mode under the desktop.
 * dv-hdmi-lease runs this tool on a short second lease after the player.
 *
 * FD is an inherited DRM lease descriptor. The tool sets the property to 0
 * on every leased connector that has it, in one atomic commit, and changes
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

#define PROPERTY "NV_HDMI_VSIF_METADATA"

static int find_property(int fd, uint32_t connector, uint32_t *prop, uint64_t *value)
{
    drmModeObjectProperties *props =
        drmModeObjectGetProperties(fd, connector, DRM_MODE_OBJECT_CONNECTOR);
    if (!props)
        return -1;
    int found = 0;
    for (uint32_t i = 0; i < props->count_props && !found; i++) {
        drmModePropertyRes *info = drmModeGetProperty(fd, props->props[i]);
        if (info && !strcmp(info->name, PROPERTY)) {
            *prop = info->prop_id;
            *value = props->prop_values[i];
            found = 1;
        }
        drmModeFreeProperty(info);
    }
    drmModeFreeObjectProperties(props);
    return found;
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
        uint32_t prop = 0;
        uint64_t value = 0;
        int found = find_property((int)fd, res->connectors[i], &prop, &value);
        if (found < 0) {
            fprintf(stderr, "dv-hdmi-reset: cannot read connector %u\n", res->connectors[i]);
            status = 1;
        } else if (found && value) {
            if (drmModeAtomicAddProperty(req, res->connectors[i], prop, 0) < 0)
                status = 1;
            else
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
        printf("dv-hdmi-reset: %s cleared on %d connector(s)\n", PROPERTY, pending);
    drmModeAtomicFree(req);
    drmModeFreeResources(res);
    return status;
}
