# Unmodified upstream libplacebo on Mesa lavapipe (CPU Vulkan), for the
# stock-libplacebo baseline. Build context: a directory holding
#   libplacebo/   the release tag checkout with its pinned submodules
#   stock_render.c
# The libplacebo source is never patched; only its default meson options for a
# headless Vulkan build are chosen.
# Base pinned to the digest the recorded image was built from.
FROM ubuntu:26.10@sha256:1c2a84ae3f2a24aeb97cded5b41f0211b441662f1a188cbd2e139e7625f6f1d6
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        build-essential meson ninja-build pkg-config python3 \
        libvulkan-dev glslang-dev glslang-tools spirv-tools mesa-vulkan-drivers vulkan-tools \
    && rm -rf /var/lib/apt/lists/*
COPY libplacebo /src/libplacebo
RUN meson setup /build /src/libplacebo --prefix=/opt/placebo --libdir=lib \
        --buildtype=release -Dvulkan=enabled -Dglslang=enabled -Dshaderc=disabled \
        -Dopengl=disabled -Dd3d11=disabled -Dlcms=disabled -Dlibdovi=disabled \
        -Ddemos=false -Dtests=false \
    && ninja -C /build install
COPY stock_render.c /src/stock_render.c
RUN mkdir -p /opt/placebo/bin && cc -O2 -std=c11 -I/opt/placebo/include /src/stock_render.c -o /opt/placebo/bin/stock_render \
        -L/opt/placebo/lib -Wl,-rpath,/opt/placebo/lib -lplacebo
ENV VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json
ENTRYPOINT ["/opt/placebo/bin/stock_render"]
