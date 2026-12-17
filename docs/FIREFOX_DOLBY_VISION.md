# Firefox Dolby Vision renderer — implementation design (E-8084F0D3B5)

**Status:** design of record, written 2026-11-27 by the coordinating session. It supersedes the spike's design notes.
**Applies to:** Firefox 161.0 (Debian `firefox 161.0-1` source), Ubuntu 26.10, GNOME on Wayland, the ROG.

Every statement is marked by where it comes from:

- **[measured]** observed by the implementing session on the ROG or in the source tree (the implementing session's status page and spike notes, kept outside the repository).
- **[decision]** a design choice made here. Deviate only after telling the coordinating session why.
- **[verify]** an assumption about Firefox internals that must be confirmed in the 161 tree before code depends on it. If it is false, report back rather than working around it. Settled items are marked **[confirmed]** or **[corrected]** with the file and line in the 161 tree.

## 1. What is being built

A patched Firefox that plays clear Dolby Vision Profile 5 and Profile 8 in an HTML video element with the Dolby grade applied for the display that shows it. It uses the project's namespaced libplacebo and provider, as mpv and WebKitGTK do. Profile 7 composition is out of scope; the Plurx server converts Profile 7 to 8.1 for browsers.

Two deliverables, in two PR batches:

1. **A shared mapping core** in `rog_hdr_dv`: a GStreamer-free C library that the GTK element and Firefox both call.
2. **A Firefox patch series and Ubuntu package** in `rog_hdr_dv`.

## 2. The decision that shapes everything: map in the RDD process

**[decision]** Mapping runs in Firefox's RDD (decoder) process, immediately after decode. The parent process only presents an already-mapped RGB buffer. This replaces the spike's hook in the parent at `NativeLayerWaylandExternal::AttachExternalImage`.

Reasons, in order of weight:

1. **Untrusted bytes stay sandboxed.** The RPU is content from the web. The provider parses the raw RPU bytes. Linux Firefox has no GPU process and the parent is unsandboxed **[measured]**, so mapping in the parent would put a private parser of web content in the most privileged process. That defeats the purpose of the sandbox even though no policy line changes. The effort's constraint is to keep standard sandboxing.
2. **A mapper fault must not take the browser down.** A Vulkan device loss or provider crash in RDD ends one decoder, which Firefox already recovers from. In the parent it ends the session.
3. **The compositor's frame budget stays intact.** A 4K libplacebo render plus provider call per frame on the parent's WebRender render thread would stall composition of every window. The decoder already runs several frames ahead of presentation, so RDD absorbs the cost.
4. **Every consumer gets the mapped picture.** An already-mapped RGB surface flows through canvas `drawImage`, WebGL upload, capture, picture-in-picture and in-scene WebRender composition with no extra hook. A hook only at the native-layer attach leaves all of those showing the base layer, which for Profile 5 is raw IPT.

Costs accepted: the display target must travel from the parent to RDD (section 6), and a paused picture needs a re-map round trip when its target changes (section 7).

What survives from the spike unchanged: plumbing patches 0001 and 0002 (demux, `VideoInfo`), and the core's DMABuf-in/DMABuf-out shape. Patch 0003 is reworked: the FFmpeg record is handed to the mapper in RDD, not attached to surfaces (section 5.3). Patch 0004 changes: the Dolby record no longer crosses to the parent; only a small tag on the mapped surface does (section 5.4). **[decision]** 2026-11-28, recorded as ask A-DC8B28C0 for the owner's review.

## 3. Process and data flow

```text
content process            RDD process (sandboxed)                    parent process
MediaFormatReader  ──►  FFmpegVideoDecoder (system libavcodec)
                          │ AVFrame + DOVI_RPU_BUFFER + DOVI_METADATA
                          ▼
                        DolbyVisionMapper ── dlopen ──► librog-dovi-map.so.1
                          │   in: decoded picture (DMABuf or CPU planes),      ◄── target table
                          │       per-picture record, target for this stream       (per compositor)
                          │   out: RGB DMABuf, already mapped
                          ▼
                        VideoData(DMABufSurfaceRGBA + DisplayMapped tag) ──► WebRender / native layer
                                                                              describes and presents
```

## 4. The shared mapping core (`librog-dovi-map`)

### 4.1 Why it exists

**[measured]** `libgstgtk-dovi-core` holds the qualification rules (profile and compatibility checks, bit-depth match, geometry, target validation, transport gain, the SDR destination, provider selection), but its API is typed on `GstBuffer`. **[decision]** Extract those rules into a library with a plain C ABI. The GTK element becomes an adapter over it. Firefox must not carry a copy of the rules: one owner per transform.

### 4.2 Location and packaging

- Source: `packaging/dovi-map-core/` in `rog_hdr_dv`. Library `librog-dovi-map.so.1`, package `librog-dovi-map1`, headers in `librog-dovi-map-dev`.
- It links the namespaced libplacebo (`libplacebo.so.387rog…`, the one the GTK core links today), `dv_provider387`, system libavutil, libgbm and libdrm. It has no GLib or GStreamer dependency.
- `libgstgtk-dovi-core` depends on it with an exact version pin, like the other coupled packages.

### 4.3 ABI

Start from `wip/firefox-dv-spike/dovi-map-core/rog-dovi-map.h` and make these changes. Keep every struct size-prefixed and add `rog_dovi_map_abi()` checks at each caller.

| Item | Requirement |
|---|---|
| Device selection | Two render nodes, not one. Nodes are passed by the caller as `dev_t`; the core opens only `/dev/dri/renderD<minor>` for a given node and checks its `st_rdev`, and never scans `/dev/dri` (the RDD sandbox). The **input node** (the GPU that produced a DMABuf picture) selects the Vulkan device for a DMABuf input. The **output node** (the compositor's render node, passed by the caller) is where the output is allocated. For CPU-plane input the device is the output node's. The core also accepts **no node**, meaning libplacebo's default device selection, which is what the shipped GTK mapper does today: the GTK adapter passes that, and Firefox always passes explicit nodes. **[measured]** libplacebo's default picked NVIDIA and could not import Intel's tiled P010. When the two nodes differ (a DMABuf decoded on one GPU, presented on another), the core **declines** with `ROG_DOVI_DECLINE_CROSS_DEVICE`; Profile 5 fails. There is no pixel reference for that case **[measured]**: NVIDIA's GBM refuses a linear ABGR2101010 buffer, so no same-device reference can be made, and NVIDIA rendering into a linear Intel buffer differed from Intel's own output by up to 1 code at the PQ destination and up to 5 codes at the SDR destination. That costs nothing today, because Firefox's NVIDIA route is software decode, which renders on the output node. Revisit it if NVIDIA DMABuf decode arrives. |
| Frame construction | One path. The DMABuf route wraps the picture as a DRM-PRIME `AVFrame` and calls `pl_map_avframe_ex`; the CPU-plane route builds an `AVFrame` over the host planes (as the GTK adapter does today with `av_image_copy`) and calls `pl_map_avframe_ex`. Colour and repr fields are filled the same way on both. No hand-built `pl_frame` anywhere. |
| CPU input | Add `rog_dovi_map_planes()`: 8- or 10-bit planar/semiplanar pictures in host memory (the formats in `native-input-formats.h`). Needed for software decode, which is what NVIDIA gets today **[measured]**, and it is the path the GTK adapter uses. |
| Output allocation | The core allocates its own output with GBM on the same render node, using a modifier list the caller passes (the compositor's advertised modifiers), and returns fds, format, modifier and pitches. **[measured]** libplacebo's exported textures carry no usable modifier or pitch, and **[decision]** allocation inside the core serves both adopters without a second allocator. A caller-allocated variant stays for the GTK adapter's CPU download path. |
| Destination kind | `ROG_DOVI_DESTINATION_DISPLAY_PQ` and `ROG_DOVI_DESTINATION_STANDARD_SDR_SRGB`, with the same meaning as `GstGtkDoviDestinationKind`. |
| Result codes | `1` mapped, `0` declined (caller may present the ordinary picture; never returned for Profile 5), `-1` failure with a static error string. Add `rog_dovi_map_last_decline()` returning the reason bit, so adopters log the same named reasons the GTK mapper logs. |
| Enhancement layer | An optional second picture for a decoded Profile 7 residual. Firefox never passes it. It exists so the GTK adapter loses nothing. |
| Reset | `rog_dovi_mapper_reset()` calls the provider reset. Callers invoke it on flush and seek. |
| Device lifetime | An explicit creation flag keeps the Vulkan device for the process lifetime (Firefox's RDD, section 5.4). Without it, the shipped GTK behaviour holds: the last mapper out destroys the device off-thread. `rog_dovi_map_profiles()` honours the same flag. If the exit crash on the default path is shown to be the driver-unload cause, its fix uses this same mechanism. |
| Capability | `rog_dovi_map_profiles()` returns a bit mask of profiles the installed core and provider can map, after actually creating a provider. This is what capability answers are derived from (section 8). |
| Metadata blob | `rog_dovi_picture.metadata` is an `AVDOVIMetadata` copy. Add `libavutil_version` to the struct; the core rejects a blob whose producer's libavutil major differs from its own, and bounds-checks every internal offset against `metadata_size` before use. |

### 4.4 Rules the core owns (moved, not rewritten)

Move these from `mapper.c`, `stream.h` and `render-preconditions.h` verbatim in behaviour:

- Profile 5 with compatibility id 0 and Profile 8 with compatibility id 1 only; version 1.0; `rpu_present`, `bl_present`; uncompressed metadata.
- Profile 5 has no base fallback: it maps or fails.
- The base-layer bit depth must equal the decoded picture's depth.
- Target validation: finite values, `min < max`, `reference > 0`, valid primaries. An invalid target declines Profile 8 and selects the SDR destination for Profile 5.
- The provider call order (`map_v2` when present, else `map`), the target-strategy witness log, and the transport gain.
- A picture without its own record is never mapped with a previous picture's RPU.

### 4.5 Extraction acceptance

The GTK adapter over the new core must reproduce the shipped mapper exactly. Before the extraction merges:

- Profile 5, Profile 8.1, a MEL title and a FEL title through Showtime and through WebKitGTK: mapped-frame counts equal to the pre-extraction build, and the captured mapped picture **bit-identical** for the chart frames already used in the project's receipts.
- The negotiation probe (169/0 today) unchanged.
- **Extraction acceptance:** the GTK adapter over the new core is compared with the shipped mapper **with no device pinning at all**, on the ROG as installed, and must be bit-identical. Showtime and WebKitGTK produce the same pixels before and after.
- **Firefox-route acceptance:** the core with an explicit Intel node is bit-identical with the GTK reference pinned to Intel, for VA-API P010 and for an 8-bit NV12 input. "All within half a code" is not a pass. A residual difference would mean an import differs from an upload; report it before anything ships on it. The 8-bit NV12 case is **open** until a clear 8-bit Dolby fixture exists.
- **The spike's 5.4% difference is explained [measured].** The shipped GTK mapper creates its Vulkan device with libplacebo's default, which on the ROG is the NVIDIA GPU; the spike core ran on Intel. With both on Intel the output is bit-identical (100%, maximum difference 0) for the hand-built frame, for `pl_map_avframe_ex` on the VA-API frame and for `pl_map_avframe_ex` on a host P010 copy; and the GTK mapper on NVIDIA equals its default output exactly. Excluded along the way: decoded input layout, chroma siting, dither, output bit depth and the destination texture path.
- **The GTK adapter keeps libplacebo's default device in this effort [decision].** Moving Showtime and WebKitGTK to the decoding GPU would change the qualified, installed picture by rounding, change which GPU wakes during playback, and interact with the NVDEC FEL path that was qualified on NVIDIA. That is its own change with its own acceptance and the owner's decision; it is recorded as an open finding in `docs/STATUS.md`.

## 5. Firefox changes, stage by stage

### 5.1 Demux (patch 0001, written)

- `third_party/rust/mp4parse`: accept `dvh1` and `dvhe` sample entries as HEVC, and parse a `dvcC` or `dvvC` child box of any HEVC sample entry into a 24-byte configuration record. `hvc1` with `dvvC` (Profile 8 cross-compatible) carries the same record.
- Reject a configuration record that is truncated or whose reserved layout is wrong; the track then plays as plain HEVC only if its sample entry is `hvc1`/`hev1`, and fails for `dvh1`/`dvhe`.
- Media Source Extensions use the same parser for initialization segments **[confirmed]**: `dom/media/mediasource/ContainerParser.cpp:94` and `:108` call `MP4Metadata` on init segments. Add an MSE test for an init segment with `dvh1`.
- Matroska is out of scope: Plurx delivers fragmented MP4.

### 5.2 Configuration in `VideoInfo` (patch 0002, written)

- `VideoInfo` gains an optional `DolbyVisionConfig` (profile, level, the three presence flags, compatibility id, compression).
- It crosses to RDD in the decoder creation parameters.

### 5.3 Decode and the per-picture record (patch 0003, written)

- HEVC decodes through system libavcodec in RDD; FFVPX has no HEVC decoder **[measured]**. The deb build loads the ROG's patched `libavcodec62` **[measured]**.
- Give the codec context the configuration as `AV_PKT_DATA_DOVI_CONF` coded side data. FFmpeg 8.1 then exports `AV_FRAME_DATA_DOVI_RPU_BUFFER` and `AV_FRAME_DATA_DOVI_METADATA` on each output frame **[measured]**.
- After `avcodec_receive_frame`, copy both side-data buffers into an immutable ref-counted record and hand it to `DolbyVisionMapper` in the same `DoDecode` call. FFmpeg has already reordered, so the record belongs to the picture it arrives with. All three paths (VA-API, Vulkan, software) hand it over. The record never leaves RDD: it is not attached to surfaces or descriptors, and Dolby software frames keep decoding into Firefox's shared buffers.
- Stamp the record with the loaded library's `avutil_version()`, not the version of the headers Firefox compiles against. **[measured]** Firefox 161 bundles libavutil 60.29.100 headers for FFmpeg 8 (`dom/media/platforms/ffmpeg/ffmpeg62/include/libavutil/version.h`), while the ROG runs 60.26.102; the blob's layout is the loaded library's. Firefox reads no blob field through its bundled struct definitions beyond the head and offset bounds check. `avutil_version`, `av_dict_get` and `av_opt_find` are resolved as optional symbols; without them a picture has no record.
- Bound the sizes at creation: reject an RPU larger than 64 KiB or a metadata blob that is not exactly the size libavutil reports. A rejected record means "this picture has no record".
- **Native size and geometry (patch 0003 must add them).** The core maps a picture only when its record carries the native picture size and the coded size plus visible rectangle, and they agree with the picture (section 4.4, the GTK geometry rule). Without them every picture is declined as unqualified. They are never guessed or computed from cropping:
  - Open the HEVC decoder with the option `dovi_metadata_strict=1`. The project's FFmpeg (patches 0005 and 0007 of `patches/ubuntu-ffmpeg-system-dv`) then validates each RPU strictly (CRC and references) and, on the `DOVI_RPU_BUFFER` side data's metadata dictionary, records `lavc.dovi.geometry.coded_width`, `coded_height`, `x`, `y`, `width` and `height`. These are captured from the SPS and the frame's crop fields before automatic cropping.
  - Use them only when the same dictionary has `lavc.dovi.strict` equal to exactly `crc+references+geometry-v2`, compared as a whole string. Any other value, including a future FFmpeg's changed contract, means the picture has no record, so a change fails closed instead of silently changing what the geometry means. FFmpeg writes that marker only when every field is present and the output window equals the SPS conformance window, with no extra display crop. A picture without the marker has no record.
  - The native picture size is the geometry's `width` × `height`, which must equal the decoded frame's visible size.
  - A system FFmpeg without the `dovi_metadata_strict` option (stock Ubuntu) produces no records, so the Dolby codec strings are declined (section 8). That is detection, not a gate.

### 5.4 Map in RDD (new patch, replaces 0004's transport)

A new class `DolbyVisionMapper` in `dom/media/platforms/ffmpeg/` (or `dom/media/platforms/`), owned by the decoder, used on the decoder's task queue.

1. **Load.** `dlopen("librog-dovi-map.so.1")` and resolve symbols once per RDD process. The library must be opened before the sandbox forbids it, or the RDD broker policy must allow it; follow whatever already lets RDD open system `libavcodec` and `libva`. **[confirmed]** the RDD broker policy (`security/sandbox/linux/broker/SandboxBrokerPolicyFactory.cpp`, `GetRDDPolicy`) grants read access to `/lib`, `/lib64`, `/usr/lib`, `/usr/lib32`, `/usr/lib64`, `/run/opengl-driver/lib` and the ldconfig paths, and the seccomp filter allows `mprotect` without a `PROT_EXEC` restriction (`security/sandbox/linux/SandboxFilter.cpp` ~:1180), so dlopen is governed by the file broker alone. Check `rog_dovi_map_abi()`.
2. **Vulkan in the RDD sandbox.** RDD already has `/dev/dri` read-write and the NVIDIA nodes; the Vulkan allowances (ICD manifests, loader, shader cache) are today only added for Vulkan video decode **[measured]**. Add the same allowances whenever the core library is installed. This is capability-dependent policy, not a preference. **[confirmed]** `AddVulkanDependencies` (`SandboxBrokerPolicyFactory.cpp:941`) is called from `GetRDDPolicy` only under `MOZ_ENABLE_VULKAN_VIDEO` and `gfxVars::CanUseVulkanHardwareVideoDecoding()`, together with the Wayland socket allowance.
   - **Device lifetime (from WebKit).** The core's Vulkan device lives for the RDD process lifetime and is never destroyed on a thread that has an EGL context current. RDD already creates GL/EGL for VA-API (the comment in `GetRDDPolicy`), so the WebKit failure (unloading a driver library released the current EGL context; `docs/WEBKIT_NATIVE_HDR.md`, "Source change after Profile 7") applies here.
3. **Per picture.** If the stream has a `DolbyVisionConfig` and the picture has a record:
   - VA-API or Vulkan picture: pass its DMABuf planes, format and modifier (`rog_dovi_map_dmabuf`).
   - Software picture: pass the planes (`rog_dovi_map_planes`).
   - Use the current target for this stream (section 6) and the destination kind it names.
4. **Result.**
   - `1`: wrap the returned fds in a `DMABufSurfaceRGBA` and emit that as the frame's image, tagged `DisplayMapped{destination, targetGeneration, streamId, pictureId}`. The surface holds a reference to its source picture and record in RDD until it is released (section 7).
   - **Identifiers.** `streamId` names one decoder instance and keys the witness and target table (section 6.3). `pictureId` names one mapped surface and its retained source, and is what `RemapDolbyVision` and the readback request carry (sections 7 and 9).
   - `0` (Profile 8 only): emit the ordinary decoded picture, exactly as an unpatched Firefox would. Log the named reason once per stream.
   - `-1`, or any non-mapped result for Profile 5: fail the decode with a decode error. Never emit a Profile 5 base picture.
5. **Flush and seek** call `rog_dovi_mapper_reset()`.
6. **Format.** `DISPLAY_PQ` output is `DRM_FORMAT_ABGR2101010`; `STANDARD_SDR_SRGB` output is `DRM_FORMAT_ABGR8888`, opaque and premultiplied, holding full-range sRGB. Each is allocated with its own modifier list, which the parent publishes to RDD; never another format's list. **[corrected]** An earlier version said the 10-bit output matches what Firefox's HLG-to-PQ conversion allocates, so the presentation path already accepts it. It does not: on Linux WebRender has no 10-bit RGBA image format (`DMABUFTextureHostOGL::PushResourceUpdates` and `PushDisplayItems` have no R10G10B10A2 case; neither `SurfaceFormatToImageFormat` nor `wr::ImageFormat` has one), and Firefox's HLG-to-PQ buffer is made inside `NativeLayerWaylandExternal::AttachExternalImage`, after promotion, so it never passes through WebRender. 8-bit RGBA is drawn in-scene and promoted today. Decision recorded as ask A-F51BCC4E for the owner's review.

IPC: the mapped surface travels as an ordinary `SurfaceDescriptorDMABuf`. Add four small fields beside `hdrMetadata`: `displayMappedKind`, `targetGeneration`, `streamId`, `pictureId`. No RPU or metadata crosses to the parent or to content.

### 5.5 Present (parent)

- A surface tagged `DISPLAY_PQ` is described on its Wayland subsurface as BT.2020 primaries, PQ transfer, luminances min 0, max 10000, reference 203, with no mastering block. This is how GTK describes the project's native plane **[measured]**, and the project's Mutter has been qualified against that description.
- Do not reuse `SetColorProperties`' existing derivation for these surfaces. **[measured]** it reads the monitor peak as 10000, passes a null `GdkWindow` and falls back to 80-nit SDR white for MaxCLL. Give display-mapped surfaces an explicit description path that touches none of that.
- **[decision]** The Dolby path does not depend on `gfx.color_management.hdr`. That preference stays at its upstream default (false on Linux **[measured]**), so HDR10 and SDR video behave exactly as in an unpatched 161 (acceptance criterion 5). A display-mapped PQ surface takes the HDR subsurface route because of its tag.
- A surface tagged `STANDARD_SDR_SRGB` is an ordinary sRGB RGB image for every consumer.
- **A `DISPLAY_PQ` surface is only ever presented on a native layer [decision].** `DMABUFTextureHostOGL` pushes it as a compositor-surface item (prefer compositor surface, external compositing) with an opaque `RGBA8` descriptor; no WebRender format is added, because the descriptor is never sampled. **Invariant:** a `DISPLAY_PQ` surface never gets a GL texture. `RenderDMABUFTextureHost::Lock` with a GL context (in-scene drawing), and `MapPlane` (software WebRender's in-scene path), return an invalid image for it, which draws nothing, and that refusal demotes the stream's witness to SDR at once. RGB images promote only as overlays, so in-scene fallback (masks, complex transforms, filters, the overlay limit) is a steady state, not a rare case.
- **The description follows the buffer.** The subsurface's image description is set from the attached surface's tag in the same commit as the buffer, through a re-describe entry on the existing colour surface. `SetColorProperties` describes a layer once, at `Map()`, and `WaylandSurface::SetColorManagementLocked` asserts it is not called twice, so it cannot do this. An SDR-tagged buffer never keeps a stale PQ description.
- Fix the three description bugs upstream-style only if a criterion needs them; otherwise leave HDR10 presentation alone and record them in `docs/` as findings.

## 6. The display target

### 6.1 Where it comes from

- **[measured]** Nothing in `widget/gtk` uses surface feedback today, and Firefox is a GTK3 application, so the project's GTK4 HDR lease is not available to it.
- **[decision]** For each top-level Wayland window, create a `wp_color_management_surface_feedback_v1` on its `wl_surface`, call `get_preferred`, and read the parametric description: `target_primaries`, `target_luminance` (min and max) and `luminances` (reference). Listen for `preferred_changed`.
- Use `target_primaries` and `target_luminance` as the physical target. They are what the project's Mutter publishes from the panel (see `docs/MUTTER_TARGET_LUMINANCE.md` and `docs/NATIVE_TARGET_GAMUT.md`). Never use the screen list's first monitor, mastering metadata from the content, or nominal signal primaries.
- Each change increments a per-window `generation`.

### 6.2 The render witness decides the destination

The GTK design requires an actual per-view native render witness before it uses the PQ destination. Firefox follows the same contract:

| Situation for a video | Destination |
|---|---|
| Its layer is currently presented as an HDR subsurface, the compositor advertises parametric descriptions with PQ, and the window's target is valid | `DISPLAY_PQ` with that target |
| Anything else: no colour management, SDR output, X11, software WebRender, video not promoted to its own layer, video not in any window | `STANDARD_SDR_SRGB` |

A new stream starts at `STANDARD_SDR_SRGB`. It is upgraded when the parent first reports the witness for it. The witness is issued at attach, which is the actual presentation and the only point where the layer's window and target are known. A `DISPLAY_PQ` surface refused for in-scene drawing (section 5.5) demotes its stream to `STANDARD_SDR_SRGB` at once.

### 6.3 How it reaches RDD

- **[corrected]** RDD has no compositor or window identity per decoder. `RemoteVideoDecoderParent` asks the VideoBridge for a `TextureFactoryIdentifier` keyed per content process (`dom/media/ipc/RemoteVideoDecoder.cpp:221-247`, "No compositor for content process"), and that struct holds only compositor capabilities: backend, maximum texture size, ANGLE/DComp flags and the sync handle (`gfx/layers/CompositorTypes.h` ~:172-185).
- **[decision]** The parent sends `{streamId → destination, target, generation}` to RDD in the witness message. It learns a stream's window from the layer its tagged surfaces are attached to, so a video that moves between windows needs nothing from RDD.
- **Who decides [decision, 2026-11-28].** The parent's WebRender render thread owns the per-stream witness table: it serves every window, so it sees every presenter of a stream, picture-in-picture included (`VideoSink` writes one image to two containers). A stream gets `DISPLAY_PQ` only if every current presenter is an HDR native layer with the same target; any in-scene refusal, SDR-layer attach or disagreeing targets give `STANDARD_SDR_SRGB`. Demotion is sticky until the set of presenters changes, so a video shown natively and in-scene at once cannot alternate. Recorded as ask A-290B4064.
- **RDD tells content.** When a stream's destination or target changes, RDD sends a new notice to the content process that owns the stream's images (a child-direction `PRemoteMediaManager` message from its `RemoteMediaManagerParent`). No parent-to-content channel is needed.
- **Bootstrap.** A stream with no table entry maps to the SDR destination. The parent can only issue a witness after it has seen a tagged surface from that stream attached to an HDR-capable layer, so a stream's first pictures are always SDR and are then upgraded.
- **Cleanup.** An entry lives as long as the stream's mapper, which outlives its decoder while mapped pictures are alive: a paused video goes dormant and shuts its decoders down, and its still picture must stay re-mappable. RDD keeps no entries for streams whose pictures are all gone. Stream ids carry a per-RDD-process random component, so a restarted RDD never reuses an old stream's entry in the parent's witness table.

## 7. Target changes and paused pictures

- Each mapped surface carries the generation it was mapped for. During playback a target change corrects itself within the decoder's queue depth.
- **Stale surfaces are still described truthfully.** A `DISPLAY_PQ` surface mapped for an old target is still PQ/BT.2020 and is presented as such.
- **Re-map on demand.** Content requests it, because only the media pipeline knows a picture will keep being presented. On RDD's notice, and on pause, end and seek completion when no newer picture is imminent, `VideoSink` sends `RemapDolbyVision` with the current image's descriptor to RDD over `PRemoteMediaManager`. RDD finds the image in the same `mImageMap` that `Readback` uses, returns nothing if its tag already matches or it is not a Dolby picture, and otherwise maps the retained source again and returns a new image. Content sets it on its containers through the ordinary current-frame path, so every window, picture-in-picture included, receives a new texture and display item. **[corrected]** An earlier version had the parent send the request and replace the attached surface; texture hosts are immutable, the display item and screenshots would describe the old surface, and the parent cannot tell a paused picture from one about to be replaced. Safety does not depend on content: the parent's in-scene refusal keeps a PQ picture from ever being drawn as sRGB, and a misbehaving content process can only blank its own video.
- **Destination mismatch is not presentable.** A `DISPLAY_PQ` surface must never be drawn as sRGB (washed out). On demotion content requests the SDR re-map after RDD's notice, and the parent draws nothing for that video until it arrives: once the native layer is gone there is no correct picture to hold in-scene, so the gap is a blank bounded by the notice and one re-map round trip. A paused video always receives its SDR re-map and never stays blank. An SDR surface on an HDR layer is presented while the PQ re-map is pending, because its description is switched with the buffer (section 5.5).
- **Ordering [decision].** The PQ witness is enabled in the same slice as `RemapDolbyVision`, so a paused PQ picture can always be re-mapped. This is ordering of work, not a gate.
- **Retention.** A mapped surface keeps its source picture and record alive in RDD for exactly as long as the surface is alive. This does not lengthen VA surface lifetimes beyond today's, where the VA surface itself is the output.
- **What retention holds.** The retained source is the ordinary `layers::Image` an unpatched Firefox would have emitted for that picture, plus the record: the `DMABufSurfaceImage` for VA-API and Vulkan pictures, and the shared-buffer image for software pictures. A bare `DMABufSurface` or `AVBufferRef` is not enough. **[confirmed]** The frame pool treats a surface as free once its global reference drops (`FFmpegVideoFramePool.cpp:140`, `:197-202`) and only `DMABufSurfaceImage` takes that reference (`gfx/layers/DMABUFSurfaceImage.cpp:39`), so FFmpeg would reuse the VA surface under a re-map; a raw `AVBufferRef` outliving the decoder trips the shared-buffer release assertion (`FFmpegVideoDecoder.cpp:1035`). The entry hangs off the mapped RDD-side image, which `RecvReadback` already finds in `mImageMap` (`RemoteMediaManagerParent.cpp:300-304`); the mapper keeps only a weak `pictureId` table for `RemapDolbyVision`. Entries can outlive their decoder, so the mapper and its core handle are reference-counted.

## 8. Capability answers

- **The profile mask RDD reports is the intersection of three checks made once at startup, before any frame is decoded:** the core's `rog_dovi_map_profiles()`; an HEVC Main 10 decoder being present; and the loaded libavcodec's HEVC decoder actually having the `dovi_metadata_strict` option, looked up on the decoder's `AVClass` (never inferred from a version number or a package name). A missing option declines the Dolby strings and `hvc1`+`dvvC` plays its base, exactly as with a missing core. This keeps a page from being told `dvh1` is supported and then failing a Profile 5 title at its first frame. Test it by loading a stock libavcodec in the gtest or mochitest setup.
- RDD calls `rog_dovi_map_profiles()` once and reports the mask to the parent and content through the same mechanism that reports which codecs RDD's decoders support. **[confirmed]** RDD sends `UpdateMediaCodecsSupported` (`dom/media/ipc/RDDParent.cpp:144` and `:180-184`), consumed in `RDDChild.cpp`, `RemoteDecoderModule.cpp` and `RemoteMediaManagerChild.cpp`. If the `MediaCodecsSupport` enum cannot carry a per-profile mask, add explicit entries for Dolby Vision Profile 5 and Profile 8 rather than overloading HEVC.
- `ExtractH265CodecDetails` and `MP4Decoder::IsSupportedType` (`dom/media/VideoUtils.cpp`, `dom/media/mp4/MP4Decoder.cpp`) accept `dvh1.05.*`, `dvhe.05.*`, `dvh1.08.*` and `dvhe.08.*` only when: HEVC Main 10 decodes, the mask includes that profile, and this build's renderer for that profile is complete. They decline Profile 7 and everything else. `canPlayType`, `MediaSource.isTypeSupported` and `mediaCapabilities.decodingInfo` follow from that.
- Because the SDR destination always exists, a claimed profile is always renderable: on an SDR display it is mapped to SDR.
- If the core library or provider is absent, the strings are declined and `hvc1`+`dvvC` files play their base as today. That is detection, not a gate.
- Profile 8 may be claimed when sections 5 and 6 work. Profile 5 may be claimed only when section 9's readback rule is also done, because it has no base to fall back to.

## 9. Other consumers of video frames

Because the frame leaving RDD is ordinary RGB, picture-in-picture, in-scene composition, screenshots and capture need no hook when the destination is SDR, which is the default (section 6.2).

One case needs work: a `DISPLAY_PQ` surface read back by content (`drawImage` to canvas, WebGL texture upload, `captureStream`, `requestVideoFrameCallback` consumers that copy).

- **Invariant:** readback never returns PQ code values as if they were sRGB, and never returns Profile 5 base pixels.
- **[decision]** Readback of a `DISPLAY_PQ` surface asks RDD for the `STANDARD_SDR_SRGB` mapping of the same `pictureId` and returns that. Find the single function all content readback of a `DMABufSurface` image passes through (`GetAsSourceSurface` or its 161 equivalent; the entry is confirmed below, the full audit of every readback path is open) and put the request there. If no synchronous route to RDD exists from that point, report back before choosing anything else.
- **[confirmed] The route exists.** `PRemoteMediaManager` has `sync Readback(SurfaceDescriptorGPUVideo sd) returns (SurfaceDescriptor aResult)` (`dom/media/ipc/PRemoteMediaManager.ipdl`), called from `RemoteMediaManagerChild::Readback` (`dom/media/ipc/RemoteMediaManagerChild.cpp:1201`, `:1215`). Content enters it through `GPUVideoImage::GetAsSourceSurface` (`gfx/layers/GPUVideoImage.h:100`). This is the mechanism.
- Profile 5 stays unclaimed until an audit shows that WebGL upload and `captureStream` also pass through that route, or are handled otherwise.

## 10. Decode routes on the ROG

| GPU | Today **[measured]** | In this design |
|---|---|---|
| Intel | VA-API zero-copy, `powerEfficient` true | DMABuf input to the core on the Intel render node. This is the first route to qualify. |
| NVIDIA | `vaInitialize` fails (no NVIDIA VA-API driver installed), so software decode with drops | CPU-plane input to the core. Output is allocated on the compositor's render node. Dropped frames are a decode limit, not a mapping one: record measured rates per resolution. |
| NVIDIA via Vulkan video | `CanUseVulkanHardwareVideoDecoding` stays false even with the preference set; cause not traced | Trace the cause. If it is a missing capability on this driver, record it as the concrete refusal criterion 6 asks for. Do not force the variable. |

Measure mapping cost per picture (1080p and 2160p, each route) and record it. If 2160p at 24 fps cannot be sustained on Intel, report before optimising.

**Open: per-picture output allocation.** Today every DMABuf output is a fresh GBM allocation, a Vulkan import and a texture destroy per picture (`allocate_output` in the core). Measure that first in the Firefox stage, separately from the render itself. If it matters, the answer is an output pool inside the core, not a cache on the caller's side. **[measured 2026-12-04, lab5, Intel]** Firefox also creates a new wl_buffer for every mapped picture, while plain HEVC reuses 29 to 47 per run. The map takes about 21 ms per picture on the RDD decoder thread (p50, 2560x1280; allocation and render not separated). At 24 fps the Profile 8.1 drop rate equalled plain HEVC's on the HDR-surface prefs (the cause of the change from window 1 is not established), but 21 ms does not fit a 60 fps frame, and 2160p is untested ([window 2 receipt](../evidence/firefox-presentation-lab5-window2-20261204.json)). Next: time allocate_output apart from the render, and play a 50 or 60 fps clip. `rog_dovi_map_profiles()` creates a device and a provider: call it once per RDD process, off any latency-sensitive path, with `ROG_DOVI_MAPPER_KEEP_DEVICE`, so that the device it builds is the one playback uses.

## 11. Failure and decline matrix

| Event | Profile 8 | Profile 5 |
|---|---|---|
| Core or provider not installed | Strings declined; `hvc1`+`dvvC` plays base | Strings declined; a well-formed Profile 5 `dvh1`/`dvhe` track is accepted at demux and fails to load (fatal decoder Init) |
| Picture has no record | Ordinary picture for that frame | Decode error |
| Core declines (`0`) | Ordinary picture, reason logged once | Not possible; treated as failure |
| Core fails (`-1`) | Decode error | Decode error |
| Target invalid | SDR destination | SDR destination |
| RDD crashes | Firefox's normal decoder recovery | Same |
| Configuration changes mid-stream | New record applies per picture; `reset` at the boundary | Same |

No retry loops, timers or watchdogs. A failure surfaces as the media element's error.

**Profile 5 at demux [decision, 2026-11-28].** Demux accepts exactly a `dvh1`/`dvhe` entry with profile 5, version 1, RPU and base present, no enhancement layer, compatibility 0 and no metadata compression, and carries its configuration; it never depends on whether RDD has reported. Every other track without a displayable base keeps being skipped. Two behaviour changes follow: without the core, a Profile 5 file fails to load instead of playing audio only; and a file with a Profile 5 track plus a fallback video track selects the Profile 5 track. No decoder other than the mapping RDD decoder may accept a configuration with no base fallback. Recorded as ask A-DA36ECC8.

## 12. Source line, build and package

- **Source:** Debian unstable `firefox 161.0-1`, bundled NSS because Ubuntu 26.10 has NSS 3.127 and Debian's floor is 3.133 **[measured]**. Firefox 162 ships on 2026-12-04; rebase the series then.
- **Series:** `patches/firefox-dolby-vision/` in `rog_hdr_dv`, registered in `sources.json` with the base and candidate tree pins, like the WebKit series. Recipe and overlay in `packaging/firefox-dolby-vision/`.
- **Version:** Ubuntu's own `firefox` is a snap transition package. **[confirmed]** its version carries epoch 1: the ROG has `firefox 1:1snap1-0ubuntu11`. Publish as `1:161.0-1+rogdv1` so the patched build sorts above every revision of the transition package without a forced downgrade or a blind hold. If there is no epoch, use the project's usual pin.
- **Dependencies:** `firefox` depends on `librog-dovi-map1` with a minimum version, not an exact pin: Firefox checks the ABI at run time and declines the codec strings if the core is missing or older.
- **Build capacity:** blocked on the owner's choice of build host (which CI runner the owner drains). Do not stop a runner or raise a memory cap yourself. The interim low-memory build is a development build only; record any flag that differs from Debian's before shipping one.
- **Update path:** a monitor compares the pinned Debian source version with Debian unstable and with Mozilla's release calendar, and reports a new release or a failed rebase as an ask. It never lets a distribution update replace the patched build silently, and it never hides a pending security release behind a hold.
- **Profiles:** the deb and the snap keep separate profile directories. Document that in the install notes; do not migrate anything.

## 13. Tests

| Level | Test |
|---|---|
| Rust unit | mp4parse: `dvh1`, `dvhe`, `hvc1`+`dvvC`, truncated and malformed configuration boxes (95 pass today **[measured]**) |
| gtest | `DolbyVisionFrameMetadata` size bounds; codec-string parsing accepts and declines exactly the strings in section 8 |
| Core | `map-probe` against the GTK mapper: Profile 5 and 8.1 charts at the 616-nit target and at the SDR destination; the unexplained-difference rule in 4.5 |
| Mochitest | `canPlayType`, `isTypeSupported` and `decodingInfo` with the core present and absent; MSE init segment with `dvh1` |
| Runtime, private Mutter | Pixel sampler (`tools/sample-screen-pixel.c`) on the presented picture: mapped differs from the stripped base, agrees with the mpv or WebKitGTK reference; paused re-target 616 → 308 → 616 cd/m² restores the first capture exactly, as in the Showtime receipt |
| Controls | Same Firefox with the core package removed: SDR and HDR10 fixtures pixel-identical to stock 161; sandbox status in `about:support` unchanged |
| Plurx | A Profile 5 and a Profile 8 title play the original stream; a Profile 7 title plays the 8.1 conversion; no Plurx change |

Map each to its acceptance criterion with `effort check --criteria` when run.

## 14. Order of work

1. Get a Firefox build through (owner ask). In parallel: core extraction.
2. **PR batch A (core):** `librog-dovi-map` with the ABI in 4.3, the GTK adapter over it, extraction acceptance 4.5. Review, fast lane, merge, install with the owner present.
3. Compile and test patches 0001–0003.
4. `DolbyVisionMapper` in RDD with the SDR destination only; sandbox policy; Profile 8 on Intel end to end.
5. Target feedback, witness, `DISPLAY_PQ`, compositor-only PQ presentation, per-buffer description, and re-map on target change and destination switch (section 7), as one slice; pixel comparisons.
6. Paused re-target test.
7. Profile 8 capability answers; Plurx Profile 8 and Profile 7-as-8.1.
8. Readback rule (section 9); then Profile 5 and its capability answers.
9. NVIDIA routes; record limits.
10. Packaging, APT publication, update monitor, rollback rehearsal.
11. **PR batch B (Firefox):** review by the coordinating session, fast lane once, merge, install with the owner present.

## 15. Open items to report back on

- Each **[verify]** above, with the file and line that settles it.
- ~~Why 5.4% of pixels differ from the GTK mapper.~~ Explained in section 4.5: the GPU.
- Whether a synchronous content-to-RDD route exists for the readback rule.
- Mapping cost per picture on each route.
- The cause of `CanUseVulkanHardwareVideoDecoding` being false on NVIDIA.
