# Dolby Vision over HDMI

**Status:** started 2026-12-20. The sink model (stage S0) is implemented and tested offline. Nothing signals Dolby Vision yet. Nothing here has run on a television.

The owner decided on 2026-12-19 to pursue Dolby Vision over HDMI from the ROG to a television, both directly and through an AVR (Plurx effort E-90A3817DCA, rows 1 and 7). The target is TV-led Dolby Vision, where the television runs display management. Player-led low-latency Dolby Vision (LLDV) comes first, because both routes need the same display route, vendor InfoFrame and restore path, and LLDV can reuse this repository's provider for the mapping.

## Stages

| # | Stage | State |
|---|---|---|
| S0 | **Sink model.** EDID → the Dolby routes the sink accepts and the target an LLDV mapping aims for | Implemented: `tools/dv_hdmi/dv_sink.{c,h}`, test `tests/test_dv_hdmi_sink.py` |
| S1 | **Signalling.** Dolby vendor InfoFrame, HDR metadata and colour format for each route | Not started. The InfoFrame byte layout still needs a public source or a capture |
| S2 | **Display route.** Lease the TV connector from Mutter (`wp_drm_lease_v1`, monitor configured for lease), render with mpv's DRM output on the lessee fd, and restore the previous monitor configuration on every exit path | Not started |
| S3 | **Attended LLDV.** TV directly and through the AVR, then RGB 10-bit and YUV 4:2:2 12-bit after a driver move to NVIDIA 621 | Needs the owner |
| S4–S5 | **TV-led tunnel.** Independent specification from public sources (Dolby patent US9906765B2) and captures of a licensed source, then an encoder | Needs the owner's capture hardware |

## Sink model (S0)

`dv_hdmi_sink_from_edid()` reads the EDID's Dolby Vendor-Specific Video Data Block (CTA-861 extended tag 0x01, OUI 00-D0-46) through libdisplay-info's public `di_cta_data_block_get_dolby_video()`. It does no byte parsing of its own. It reports:

- **Routes.** Version 0 blocks offer only the standard (TV-led) route. Version 1 always offers standard, and low latency when its flag is set. Version 2 always offers low latency over YUV 4:2:2 12-bit, and optionally standard and low latency over RGB/YUV 4:4:4 at a stated depth (10 or 12 bits; 0 if the block states none).
- **Target.** Minimum and maximum target luminance (12-bit PQ codes through the ST 2084 EOTF for versions 0 and 2, nits for version 1) and primaries. Versions 1 and 2 state no white point, so it is D65.
- **Refusals.** An EDID that isn't whole 128-byte blocks, or that libdisplay-info cannot parse. A block of unknown version. A target range that is empty, negative or above 10000 cd/m². Primaries that are degenerate, out of range, or have the white outside their triangle.

An LLDV renderer passes this target to `dv_provider387_map_v2()` as the destination display's `pl_color_space` (BT.2020/PQ, `hdr.prim` = the sink's xy, `min_luma`/`max_luma` = its range). The provider then derives its named fallback from the physical primaries, as it does for the laptop panel.

`dv-sink-json EDID-FILE` prints the result as one JSON line. It opens only that file, so it can read `/sys/class/drm/card*-HDMI-A-*/edid` without changing anything.

### Check

```sh
python3 -m unittest tests.test_dv_hdmi_sink
```

It needs a C compiler and libdisplay-info 0.3.0 or later on pkg-config. Set `PKG_CONFIG_PATH` for a private prefix. On a host without hwdata, configure libdisplay-info with a stub `hwdata.pc` whose `pkgdatadir` holds a one-line `pnp.ids`. Its vendor table plays no part here. The test writes its own EDIDs from the block layouts libdisplay-info parses, and computes every expectation independently in Python. Forcing the version 2 standard flag on and reading the maximum level from the minimum, together, failed eight of its checks.

## Display route (S2 design)

The television must get pixels and InfoFrames that the compositor neither maps nor dithers. Mutter 48 and later can lend a desktop connector to one client through `wp_drm_lease_device_v1`, once the monitor is configured for lease and disabled for the desktop (`monitors-for-lease` in `ApplyMonitorsConfig`, `gdctl set --for-lease-monitor`, or `<forlease>` in monitors.xml). The lessee gets the connector, one CRTC and its primary plane. The kernel lets it commit properties on those objects. Whether nvidia-drm accepts `NV_HDMI_VSIF_METADATA` from a lessee is the first attended check.

Three pieces:

1. **mpv: `--drm-lease-fd=N`** (new patch in `patches/mpv-fel-system-dv`). mpv's DRM output always opens a card path and installs a VT switcher. With a lease fd it duplicates the inherited fd instead, checks `drmIsKMS`, uses only the leased connector and CRTC that `drmModeGetResources` returns, and installs no VT switcher. Inside a desktop session the compositor owns VT switching, and a VT switch revokes the lease. Without the option, nothing changes.
2. **`dv-hdmi-lease` helper** (new, `tools/dv_hdmi`). It is the parent process:
   - saves the current monitor configuration (`org.gnome.Mutter.DisplayConfig.GetCurrentState`) to `$XDG_RUNTIME_DIR/dv-hdmi/restore.json` before changing anything;
   - applies a temporary configuration with the TV connector for lease and disabled, leaving every other monitor as it was;
   - requests a lease for that connector by its `wp_drm_lease_connector_v1` name and starts mpv with the lessee fd and `--drm-lease-fd`;
   - when mpv exits, is killed or loses the route (lease `finished`), it ends the lease, re-applies the saved configuration and deletes the state file.
   - A temporary configuration is never written to monitors.xml, so a crash of the helper itself leaves at worst an unsaved state that the next login discards. The next helper start also finds the state file and restores before anything else.
3. **Plurx player** offers the route only when the sink model reports a usable route, the connector can be leased and the renderer carries the lease option. Otherwise it plays on the desktop as today.

AC-1's restore rows are tested against this design: normal exit, `kill -9` of mpv, `kill -9` of the helper (restore on the next start), unplugging the cable, and a VT switch.

## Limits

- The sink model is offline and synthetic. No real television EDID has been read through it yet. The attended capture (Plurx effort E-90A3817DCA, `display-capture.sh`) saves raw EDIDs for this.
- libdisplay-info names the version 1 compact 7-byte layout `unique_primaries`. The model reports it as `v1-compact` and does not interpret that flag further.
- What each route requires of the pixels, the InfoFrame and the output format is outside S0.
- No Hades, CB1 or other GPL code or test vector was used. libdisplay-info is MIT.
