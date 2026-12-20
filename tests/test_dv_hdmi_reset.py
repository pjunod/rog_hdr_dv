"""dv-hdmi-reset (tools/dv_hdmi/dv_hdmi_reset.c), built against a fake libdrm.

The fake below declares the handful of libdrm calls the tool makes, with the
signatures of libdrm's public headers, and serves connectors described in the
FAKE_DRM environment variable: "ID=VALUE" for a connector whose
NV_HDMI_VSIF_METADATA holds VALUE, "ID" for one without the property. Commits
are reported on stderr as "FAKE commit ID=VALUE ...". The real build is
checked against libdrm separately (docs/DV_HDMI.md); this test covers the
tool's own decisions. Needs a C compiler.
"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools/dv_hdmi/dv_hdmi_reset.c"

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
typedef struct { uint32_t prop_id; char name[32]; } drmModePropertyRes;
typedef struct fake_req drmModeAtomicReq;
drmModeRes *drmModeGetResources(int fd);
void drmModeFreeResources(drmModeRes *res);
drmModeObjectProperties *drmModeObjectGetProperties(int fd, uint32_t id, uint32_t type);
void drmModeFreeObjectProperties(drmModeObjectProperties *props);
drmModePropertyRes *drmModeGetProperty(int fd, uint32_t id);
void drmModeFreeProperty(drmModePropertyRes *prop);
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
    static long values[16]; /* -1: no property */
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
            values[count++] = eq ? strtol(eq + 1, NULL, 10) : -1;
        }
        free(spec);
    }

    int drmIsKMS(int fd) { return fd == 3 && !getenv("FAKE_NOT_KMS"); }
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
            p->props = calloc(2, sizeof(uint32_t));
            p->prop_values = calloc(2, sizeof(uint64_t));
            p->props[p->count_props] = OTHER_PROP;
            p->prop_values[p->count_props++] = 1;
            if (values[i] >= 0) {
                p->props[p->count_props] = VSIF_PROP;
                p->prop_values[p->count_props++] = (uint64_t)values[i];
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
        strcpy(p->name, id == VSIF_PROP ? "NV_HDMI_VSIF_METADATA" : "CRTC_ID");
        return p;
    }
    void drmModeFreeProperty(drmModePropertyRes *p) { free(p); }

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


@unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
class ResetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="dvreset")
        d = Path(cls.dir)
        (d / "xf86drm.h").write_text(XF86DRM_H)
        (d / "xf86drmMode.h").write_text(XF86DRMMODE_H)
        (d / "fake.c").write_text(FAKE_C)
        cls.tool = str(d / "dv-hdmi-reset")
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-D_POSIX_C_SOURCE=200809L",
                        "-I", cls.dir, str(SOURCE), str(d / "fake.c"), "-o", cls.tool], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def run_tool(self, *args, **env):
        return subprocess.run([self.tool, *args], capture_output=True, text=True,
                              env=dict(os.environ, **env), timeout=10)

    def test_clears_only_connectors_that_carry_a_vendor_infoframe(self):
        r = self.run_tool("3", FAKE_DRM="10=0,11=42,12,13=7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("FAKE commit flags=1024 11.77=0 13.77=0\n", r.stderr)
        self.assertIn("cleared on 2 connector(s)", r.stdout)

    def test_nothing_to_clear_commits_nothing(self):
        r = self.run_tool("3", FAKE_DRM="10=0,12")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("FAKE commit", r.stderr)
        self.assertIn("cleared on 0 connector(s)", r.stdout)

    def test_a_failed_commit_is_reported(self):
        r = self.run_tool("3", FAKE_DRM="11=42", FAKE_COMMIT_FAIL="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("commit failed", r.stderr)

    def test_refuses_a_descriptor_that_is_not_kms(self):
        r = self.run_tool("3", FAKE_DRM="11=42", FAKE_NOT_KMS="1")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("FAKE commit", r.stderr)

    def test_usage(self):
        for args in ((), ("x",), ("-1",), ("3", "4")):
            self.assertEqual(self.run_tool(*args).returncode, 64, args)


if __name__ == "__main__":
    unittest.main()
