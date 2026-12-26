"""A fake libdrm for the C tools in tools/dv_hdmi (dv-hdmi-reset, dv-hdmi-output).

It declares the handful of libdrm calls the tools make, with the signatures of
libdrm's public headers, and serves connectors described in the FAKE_DRM
environment variable: "ID=VSIF" or "ID=VSIF:FORMAT:BPC" for a connector whose
NV_HDMI_VSIF_METADATA (and NV_CONNECTOR_COLOR_FORMAT and
NV_CONNECTOR_OUTPUT_BPC, which older drivers lack) hold those values, "ID" for
one without the properties. Commits are reported on stderr as
"FAKE commit flags=F ID.PROPERTY=VALUE ...", with property 77 the InfoFrame, 78
the colour format and 79 the depth. The package build compiles the tools
against the real libdrm; these tests cover the tools' own decisions.
"""

from pathlib import Path
import subprocess
import textwrap


XF86DRM_H = """\
#include <stdint.h>
#define DRM_CLIENT_CAP_ATOMIC 3
int drmIsKMS(int fd);
int drmSetClientCap(int fd, uint64_t capability, uint64_t value);
"""

XF86DRMMODE_H = """\
#include <stdint.h>
#define DRM_MODE_OBJECT_CONNECTOR 0xc0c0c0c0
#define DRM_MODE_ATOMIC_ALLOW_MODESET 0x0400
typedef struct { int count_connectors; uint32_t *connectors; } drmModeRes;
typedef struct { uint32_t count_props; uint32_t *props; uint64_t *prop_values; } drmModeObjectProperties;
struct drm_mode_property_enum { uint64_t value; char name[32]; };
typedef struct { uint32_t prop_id; char name[32]; int count_enums; struct drm_mode_property_enum *enums; } drmModePropertyRes;
typedef struct { uint32_t connector_id, connector_type, connector_type_id; } drmModeConnector;
typedef struct fake_req drmModeAtomicReq;
drmModeRes *drmModeGetResources(int fd);
void drmModeFreeResources(drmModeRes *res);
drmModeObjectProperties *drmModeObjectGetProperties(int fd, uint32_t id, uint32_t type);
void drmModeFreeObjectProperties(drmModeObjectProperties *props);
drmModePropertyRes *drmModeGetProperty(int fd, uint32_t id);
void drmModeFreeProperty(drmModePropertyRes *prop);
drmModeConnector *drmModeGetConnectorCurrent(int fd, uint32_t id);
void drmModeFreeConnector(drmModeConnector *connector);
const char *drmModeGetConnectorTypeName(uint32_t type);
drmModeAtomicReq *drmModeAtomicAlloc(void);
void drmModeAtomicFree(drmModeAtomicReq *req);
int drmModeAtomicAddProperty(drmModeAtomicReq *req, uint32_t object, uint32_t property, uint64_t value);
int drmModeAtomicCommit(int fd, drmModeAtomicReq *req, uint32_t flags, void *user_data);
"""

FAKE_C = textwrap.dedent("""\
    #include <errno.h>
    #include <stdio.h>
    #include <stdlib.h>
    #include <string.h>
    #include "xf86drm.h"
    #include "xf86drmMode.h"

    #define VSIF_PROP 77
    #define OTHER_PROP 5
    static uint32_t ids[16];
    static long values[16][3]; /* -1: no property */
    static const char *const names[3] = {
        "NV_HDMI_VSIF_METADATA", "NV_CONNECTOR_COLOR_FORMAT", "NV_CONNECTOR_OUTPUT_BPC"};
    static int count = -1;
    struct fake_req { int n; uint32_t obj[16], prop[16]; uint64_t val[16]; };

    static void load(void)
    {
        if (count >= 0)
            return;
        count = 0;
        char *spec = getenv("FAKE_DRM"), *save = NULL;
        spec = spec ? strdup(spec) : strdup("");
        for (char *t = strtok_r(spec, ",", &save); t && count < 16; t = strtok_r(NULL, ",", &save)) {
            char *eq = strchr(t, '=');
            ids[count] = (uint32_t)strtoul(t, NULL, 10);
            char *next = eq;
            for (int k = 0; k < 3; k++) {
                values[count][k] = next ? strtol(next + 1, NULL, 10) : -1;
                next = next ? strchr(next + 1, ':') : NULL;
            }
            count++;
        }
        free(spec);
    }

    int drmIsKMS(int fd) { return fd >= 3 && !getenv("FAKE_NOT_KMS"); }
    int drmSetClientCap(int fd, uint64_t c, uint64_t v) { (void)fd; (void)c; (void)v; return 0; }

    drmModeRes *drmModeGetResources(int fd)
    {
        (void)fd;
        load();
        drmModeRes *r = calloc(1, sizeof(*r));
        r->count_connectors = count;
        r->connectors = calloc(16, sizeof(uint32_t));
        memcpy(r->connectors, ids, sizeof(ids));
        return r;
    }
    void drmModeFreeResources(drmModeRes *r) { if (r) free(r->connectors); free(r); }

    drmModeObjectProperties *drmModeObjectGetProperties(int fd, uint32_t id, uint32_t type)
    {
        (void)fd;
        if (type != DRM_MODE_OBJECT_CONNECTOR)
            return NULL;
        for (int i = 0; i < count; i++) {
            if (ids[i] != id)
                continue;
            drmModeObjectProperties *p = calloc(1, sizeof(*p));
            p->props = calloc(4, sizeof(uint32_t));
            p->prop_values = calloc(4, sizeof(uint64_t));
            p->props[p->count_props] = OTHER_PROP;
            p->prop_values[p->count_props++] = 1;
            for (int k = 0; k < 3; k++) {
                if (values[i][k] < 0)
                    continue;
                p->props[p->count_props] = VSIF_PROP + k;
                p->prop_values[p->count_props++] = (uint64_t)values[i][k];
            }
            return p;
        }
        return NULL;
    }
    void drmModeFreeObjectProperties(drmModeObjectProperties *p)
    {
        if (p) { free(p->props); free(p->prop_values); }
        free(p);
    }

    drmModePropertyRes *drmModeGetProperty(int fd, uint32_t id)
    {
        (void)fd;
        drmModePropertyRes *p = calloc(1, sizeof(*p));
        p->prop_id = id;
        strcpy(p->name, id >= VSIF_PROP && id < VSIF_PROP + 3 ? names[id - VSIF_PROP] : "CRTC_ID");
        /* The value names nvidia-drm 620.73.04 gives the two enums. */
        static const char *const formats[] = {"auto", "RGB", "YCbCr422", "YCbCr444"};
        static const char *const depths[] = {"auto", "6", "8", "10", "12"};
        const char *const *enums = id == VSIF_PROP + 1 ? formats : id == VSIF_PROP + 2 ? depths : NULL;
        p->count_enums = !enums ? 0 : id == VSIF_PROP + 1 ? 4 : 5;
        p->enums = calloc(5, sizeof(*p->enums));
        for (int i = 0; i < p->count_enums; i++) {
            p->enums[i].value = (uint64_t)i;
            strcpy(p->enums[i].name, enums[i]);
        }
        return p;
    }
    void drmModeFreeProperty(drmModePropertyRes *p) { if (p) free(p->enums); free(p); }

    /* Every fake connector is HDMI-A, numbered by its place in FAKE_DRM. */
    drmModeConnector *drmModeGetConnectorCurrent(int fd, uint32_t id)
    {
        (void)fd;
        for (int i = 0; i < count; i++) {
            if (ids[i] != id)
                continue;
            drmModeConnector *c = calloc(1, sizeof(*c));
            c->connector_id = id;
            c->connector_type = 11;
            c->connector_type_id = (uint32_t)i + 1;
            return c;
        }
        return NULL;
    }
    void drmModeFreeConnector(drmModeConnector *c) { free(c); }
    const char *drmModeGetConnectorTypeName(uint32_t type) { return type == 11 ? "HDMI-A" : NULL; }

    drmModeAtomicReq *drmModeAtomicAlloc(void) { return calloc(1, sizeof(struct fake_req)); }
    void drmModeAtomicFree(drmModeAtomicReq *r) { free(r); }
    int drmModeAtomicAddProperty(drmModeAtomicReq *r, uint32_t o, uint32_t p, uint64_t v)
    {
        r->obj[r->n] = o; r->prop[r->n] = p; r->val[r->n] = v;
        return ++r->n;
    }
    int drmModeAtomicCommit(int fd, drmModeAtomicReq *r, uint32_t flags, void *data)
    {
        (void)fd; (void)data;
        fprintf(stderr, "FAKE commit flags=%u", flags);
        for (int i = 0; i < r->n; i++)
            fprintf(stderr, " %u.%u=%llu", r->obj[i], r->prop[i], (unsigned long long)r->val[i]);
        fprintf(stderr, "\\n");
        if (getenv("FAKE_COMMIT_FAIL")) { errno = EACCES; return -1; }
        return 0;
    }
""")


def build(source, directory, name):
    """Compile one tool against the fake; the path of the binary."""
    d = Path(directory)
    (d / "xf86drm.h").write_text(XF86DRM_H)
    (d / "xf86drmMode.h").write_text(XF86DRMMODE_H)
    (d / "fake.c").write_text(FAKE_C)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-D_GNU_SOURCE", "-I", str(d),
                    str(source), str(d / "fake.c"), "-o", str(d / name)], check=True)
    return str(d / name)
