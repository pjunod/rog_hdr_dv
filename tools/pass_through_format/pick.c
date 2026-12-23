// Which surface format does libplacebo pick from the list lab5's driver gave?
// Uses a headless surface on a CPU Vulkan driver with that list substituted.
#include <stdio.h>
#include <string.h>
#include <vulkan/vulkan.h>
#include <libplacebo/log.h>
#include <libplacebo/vulkan.h>
#include "formats.h"
static VKAPI_ATTR VkResult VKAPI_CALL fake(VkPhysicalDevice d, VkSurfaceKHR s, uint32_t *n, VkSurfaceFormatKHR *o)
{
    uint32_t have = sizeof offered / sizeof *offered;
    if (!o) { *n = have; return VK_SUCCESS; }
    uint32_t k = *n < have ? *n : have;
    memcpy(o, offered, k * sizeof *o); *n = k;
    return k < have ? VK_INCOMPLETE : VK_SUCCESS;
}
static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL gipa(VkInstance i, const char *n)
{
    return strcmp(n, "vkGetPhysicalDeviceSurfaceFormatsKHR") ? vkGetInstanceProcAddr(i, n) : (PFN_vkVoidFunction) fake;
}
static char picked[256];
static void on_log(void *p, enum pl_log_level l, const char *m)
{
    const char *s = strstr(m, "Picked surface configuration");
    if (s) snprintf(picked, sizeof picked, "%s", s + 29);
    if (l <= PL_LOG_ERR) fprintf(stderr, "libplacebo: %s\n", m);
}
int main(void)
{
    pl_log log = pl_log_create(PL_API_VER, pl_log_params(.log_cb = on_log, .log_level = PL_LOG_INFO));
    const char *ext[] = { VK_KHR_SURFACE_EXTENSION_NAME, VK_EXT_HEADLESS_SURFACE_EXTENSION_NAME, "VK_EXT_swapchain_colorspace" };
    pl_vk_inst inst = pl_vk_inst_create(log, pl_vk_inst_params(.get_proc_addr = gipa, .extensions = ext, .num_extensions = 3));
    if (!inst) return 2;
    PFN_vkCreateHeadlessSurfaceEXT mk = (void *) vkGetInstanceProcAddr(inst->instance, "vkCreateHeadlessSurfaceEXT");
    PFN_vkDestroySurfaceKHR rm = (void *) vkGetInstanceProcAddr(inst->instance, "vkDestroySurfaceKHR");
    struct { const char *name; enum pl_color_primaries p; enum pl_color_transfer t; int alpha; } c[] = {
        { "pass-through",         PL_COLOR_PRIM_UNKNOWN, PL_COLOR_TRC_UNKNOWN, 0 },
        { "pass-through, alpha8", PL_COLOR_PRIM_UNKNOWN, PL_COLOR_TRC_UNKNOWN, 8 },
        { "HDR10",                PL_COLOR_PRIM_BT_2020, PL_COLOR_TRC_PQ,      0 },
        { "HLG",                  PL_COLOR_PRIM_BT_2020, PL_COLOR_TRC_HLG,     0 },
        { "SDR sRGB",             PL_COLOR_PRIM_BT_709,  PL_COLOR_TRC_SRGB,    0 },
        { "scRGB",                PL_COLOR_PRIM_BT_709,  PL_COLOR_TRC_SCRGB,   0 },
        { "linear",               PL_COLOR_PRIM_BT_709,  PL_COLOR_TRC_LINEAR,  0 },
    };
    int bad = 0;
    for (size_t i = 0; i < sizeof c / sizeof *c; i++) {
        VkSurfaceKHR s;
        VkHeadlessSurfaceCreateInfoEXT info = { .sType = VK_STRUCTURE_TYPE_HEADLESS_SURFACE_CREATE_INFO_EXT };
        if (mk(inst->instance, &info, NULL, &s)) return 3;
        pl_vulkan vk = pl_vulkan_create(log, pl_vulkan_params(.instance = inst->instance, .get_proc_addr = gipa, .surface = s, .allow_software = true));
        if (!vk) return 4;
        pl_swapchain sw = pl_vulkan_create_swapchain(vk, pl_vulkan_swapchain_params(.surface = s, .present_mode = VK_PRESENT_MODE_FIFO_KHR, .alpha_bits = c[i].alpha));
        if (!sw) return 5;
        struct pl_color_space hint = { .primaries = c[i].p, .transfer = c[i].t };
        // an unknown/unknown hint reads as "no hint": drive it the way mpv does
        pl_swapchain_colorspace_hint(sw, &hint);
        int w = 64, h = 64; struct pl_swapchain_frame f; bool ok = pl_swapchain_resize(sw, &w, &h) && pl_swapchain_start_frame(sw, &f);
        printf("%-22s %-70s frame %s\n", c[i].name, picked, ok ? f.fbo->params.format->name : "none"); bad += !ok;
        if (ok) { pl_swapchain_submit_frame(sw); pl_swapchain_swap_buffers(sw); }
        pl_swapchain_destroy(&sw); pl_vulkan_destroy(&vk); rm(inst->instance, s, NULL);
    }
    pl_vk_inst_destroy(&inst); pl_log_destroy(&log);
    return bad != 0;
}
