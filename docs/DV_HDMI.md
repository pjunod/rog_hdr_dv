# Dolby Vision over HDMI

**Status:** started 2026-12-20. The sink model (S0), the display route (S2) and the InfoFrame options (S1, as far as public sources allow) are implemented and tested offline, and mpv with all of them builds warning-free as a package. Output in YCbCr 4:2:2 (2026-12-26) is implemented and tested offline too. Nothing here has run on the ROG or a television.

The owner decided on 2026-12-19 to pursue Dolby Vision over HDMI from the ROG to a television, both directly and through an AVR (Plurx effort E-90A3817DCA, rows 1 and 7). The target is TV-led Dolby Vision, where the television runs display management. Player-led low-latency Dolby Vision (LLDV) comes first, because both routes need the same display route, vendor InfoFrame and restore path, and LLDV can reuse this repository's provider for the mapping.

## Stages

| # | Stage | State |
|---|---|---|
| S0 | **Sink model.** EDID → the Dolby routes the sink accepts and the target an LLDV mapping aims for | Implemented: `tools/dv_hdmi/dv_sink.{c,h}`, test `tests/test_dv_hdmi_sink.py` |
| S1 | **Signalling.** Dolby vendor InfoFrame, HDR metadata and colour format for each route | Partly implemented: mpv patch 0026 (`--drm-vsif-metadata`, `--drm-hdr-metadata`), `tools/dv_hdmi/dv_vsif.py`, test `tests/test_dv_hdmi_vsif.py`. Payload fields after the flags byte have no public layout; a capture of a licensed source supplies them. YCbCr 4:2:2: `tools/dv_hdmi/dv_hdmi_output.c`, test `tests/test_dv_hdmi_output.py`; needs a driver with the output-format properties (620.73.04 has them, 615.71.09 does not) |
| S2 | **Display route.** Lease the TV connector from Mutter (`wp_drm_lease_v1`, monitor configured for lease), render with mpv's DRM output on the lessee fd, and restore the previous monitor configuration on every exit path | Implemented: mpv patch 0025, `tools/dv_hdmi/dv_hdmi_lease.py`, test `tests/test_dv_hdmi_lease.py` ([receipt](../evidence/dv-hdmi-lease-s2-20261220.json)). Not run on hardware |
| S3 | **Attended LLDV.** TV directly and through the AVR, in the format the sink model names: RGB 10-bit, or YCbCr 4:2:2 | Needs the owner |
| S4–S5 | **TV-led tunnel.** Independent specification from public sources and captures of a licensed source, then an encoder | [Public part written](DV_HDMI_TUNNEL.md), with an offline reference and capture analyser: `tools/dv_hdmi/dv_tunnel.py`, test `tests/test_dv_hdmi_tunnel.py`. No encoder: the scrambler, CRC parameters and packet header are not public. Needs a capture of a licensed source |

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

## Display route (S2)

The television must get pixels and InfoFrames that the compositor neither maps nor dithers. Mutter 48 and later can lend a desktop connector to one client through `wp_drm_lease_device_v1`, once the monitor is configured for lease and disabled for the desktop (`monitors-for-lease` in `ApplyMonitorsConfig`). The lessee gets the connector, one CRTC and its primary plane, and the kernel lets it commit properties on them. Mutter does not put the previous configuration back when a lease ends, so a helper does.

```sh
dv-hdmi-lease run --connector HDMI-1 -- \
    mpv --vo=gpu-next --gpu-api=opengl --gpu-context=drm \
        --drm-lease-fd={lease_fd} movie.mkv
dv-hdmi-lease restore     # apply a configuration an earlier run left saved
dv-hdmi-lease status      # JSON: lease devices and their offered connectors, monitors, saved state
```

**mpv: `--drm-lease-fd=N`** ([patch 0025](../patches/mpv-fel-system-dv/0025-accept-an-inherited-DRM-lease.patch)). mpv's DRM backends (`--vo=drm`, and `gpu`/`gpu-next` with `--gpu-context=drm`) always opened a card and installed a VT switcher. With the option they use a close-on-exec copy of the inherited descriptor and leave the original to its owner. They refuse a descriptor that is not KMS, install no VT switcher, and neither set nor drop DRM master, which a lessee already holds and cannot drop. Connector, CRTC and plane selection are unchanged, because the kernel shows a lessee only its leased objects. Without the option nothing changes.

The renderer is `gpu-next` on the OpenGL DRM context because that context runs on this DRM code and already writes `HDR_OUTPUT_METADATA` and `Colorspace` to the connector, which is where S1 adds the Dolby InfoFrame. The Vulkan display context (`displayvk`) uses `VK_KHR_display` and would need `VK_EXT_acquire_drm_display` to take a lease: a separate patch, if OpenGL on GBM proves unusable on NVIDIA. The renderer's automatic physical target (patches 0002 and 0004) is Wayland-only. On this route, an LLDV run states the sink model's target explicitly (`--target-prim=bt.2020 --target-trc=pq --target-peak=` the sink's maximum), and the provider maps to it.

**Connector names.** GNOME calls the kernel's `HDMI-A-1` `HDMI-1`, with the same number. `dv-hdmi-lease` prints GNOME's names and takes either; `/sys/class/drm` and `dv-hdmi-output --check` use the kernel's.

**`dv-hdmi-lease`** ([`tools/dv_hdmi/dv_hdmi_lease.py`](../tools/dv_hdmi/dv_hdmi_lease.py), Python 3 with PyGObject, both already on the ROG). `run`:

1. restores a configuration an earlier run left saved;
2. saves the current configuration to `$XDG_RUNTIME_DIR/dv-hdmi/restore.json`. From `GetCurrentState` it keeps each desktop monitor's position, scale, transform, primary flag and current mode, plus its colour mode (HDR), RGB range and underscanning, because `ApplyMonitorsConfig` resets these to defaults when they are left out. It also keeps the layout mode;
3. applies a temporary configuration (never written to monitors.xml) with the connector for lease and out of the desktop, and every other monitor unchanged. Mutter requires the smallest x and y to be 0 and the monitors to form one group joined by shared edges, so the remaining monitors are shifted to the origin. When the connector was primary, the first remaining monitor becomes primary. It refuses to lend the only desktop monitor, or one whose removal splits the desktop into groups that no longer touch (move it to an edge in Settings);
4. requests the lease by the connector's `wp_drm_lease_connector_v1` name through its own small Wayland client, and starts the command with the descriptor, as `{lease_fd}` in its arguments and `DV_HDMI_LEASE_FD` in its environment. It then closes its own copy. The compositor revokes the lease when the lease object is destroyed or the helper's Wayland connection closes, so on Linux the command gets SIGTERM if the helper dies (`PR_SET_PDEATHSIG`);
5. when the command exits or is killed, or the compositor ends the lease (cable unplugged, VT switch, another configuration applied), it stops the command (SIGTERM, then SIGKILL after 3 s) and ends the lease. While its own configuration is still in place (the connector still marked for lease), it applies the saved configuration again, without monitors that are no longer connected. A newer configuration, applied by the user in Settings or by Mutter after a hotplug, is kept instead. Then it deletes the saved file. SIGTERM, SIGINT and SIGHUP stop the command, never the restore: while a connector may be lent, the helper finishes putting the desktop back first.

**Resets still owed.** A reset cannot always run: the television is unplugged or switched off, a newer configuration is in place, or the command fails. It then stays owed for that connector in `$XDG_STATE_HOME/dv-hdmi/resets.json`, which survives a logout and lapses at the next boot, as the driver's own state does. The helper leaves a small `dv-hdmi-lease watch` process behind that looks every five seconds and runs the reset once the display is back: it lends the connector for a moment under the configuration of that day and puts that configuration back, so the television goes dark briefly. A later `run` or `restore` does the same. A reset command that ran and failed three times is dropped with a message; a refused lease does not count. Until the reset has run, the desktop or another display on that connector gets the player's format, and stays dark if it cannot take it. The watch ends with the session: after a logout, the next start of the Plurx player runs the reset.

A lock admits one run at a time, and `restore` leaves a live run's saved configuration alone. If the helper itself is killed, the lease ends with it, the player is stopped, and the saved file remains: the next `run` or `restore` applies it. The Plurx player runs `restore` when it starts. A restore that fails, for example during a VT switch, keeps the file and exits 75; after three refusals the file is dropped and the monitors are left to Settings. A restore with every saved monitor still present reapplies the saved layout as it was, because the leased television reports no current mode during the lease; when a monitor is gone, sizes come from the modes saved with the layout.

Exit status of `run`: the command's own status (128 + signal when it was killed), 64 for a usage error, 69 when the lease or configuration is unavailable (nothing changed, or changed and already restored), 75 when the restore failed.

**Plurx player** offers the route (an opt-in picture output) only when the sink model reports a usable route, `status` lists a lease device and the television among the desktop's monitors, and the renderer carries the lease options. Mutter offers a connector over `wp_drm_lease_v1` only once a configuration marks it for lease, which `run` does itself, so at the desktop the offered list is empty. Otherwise the player plays on the desktop as today.

### Check

```sh
python3 -m unittest tests.test_dv_hdmi_lease tests.test_mpv_system_dv_series
```

The helper runs in its own process against a fake compositor that serves `wp_drm_lease_device_v1` over a real Unix socket, plus a file standing in for `org.gnome.Mutter.DisplayConfig`. The stand-in enforces the serial, connector presence, a single primary monitor, for-lease monitors left out of the desktop, a layout at the origin whose monitors touch, and Mutter's reset of omitted monitor settings. The compositor's wire encoding is written separately from the helper's, from the protocol XML. The tests cover AC-1's restore rows offline: a normal exit, `kill -9` of the player, `kill -9` of the helper followed by `restore` or a new run, the compositor ending the lease, an unplugged television, a player that ignores SIGTERM, SIGTERM to the helper, a refused lease, a lease revoked in the same message that grants it, an unknown connector, the only monitor, a television left of or between other monitors, a configuration the user changed during the lease, a middle monitor whose removal splits the desktop, a restore of a television whose saved mode is not its preferred one, the reset command on a second lease (also from a stale restore), a restore Mutter keeps refusing, a saved file of the first format, HDR colour mode and other monitor settings across the lease, a failed restore, and concurrent runs. On Linux, a further test checks that the player stops when the helper dies. Deliberate breakage was caught each time: skipping the final restore, dropping string padding on the wire, dropping monitor settings, not shifting to the origin, always restoring, checking only for a neighbour instead of a connected layout, measuring the television by its current mode, and skipping the reset. Further tests cover resets that could not run (unplugged and replugged, with and without the watch, a changed configuration, one or three failures, a television that cannot be lent, a run on another connector, a dropped configuration, a restart), signals while a connector is lent, a configuration Mutter applied without answering, and the two connector names.

## Signalling (S1)

**The InfoFrame outlives the player.** nvidia-drm copies the connector's `NV_HDMI_VSIF_METADATA` into every later connector state and resends it with whatever is shown next; Mutter does not know the property, so its commits never clear it. A player that is killed, or whose lease the compositor revoked before mpv's clearing commit, would leave the television in Dolby Vision mode under the desktop. `dv-hdmi-lease run --reset-command 'dv-hdmi-reset {lease_fd}'` therefore takes a short second lease after the player and runs **`dv-hdmi-reset`** ([`tools/dv_hdmi/dv_hdmi_reset.c`](../tools/dv_hdmi/dv_hdmi_reset.c), libdrm): it sets that property, and the output format and depth below, to 0 on each leased connector where they are not already 0, in one atomic commit, and changes nothing else. The reset is recorded as owed before the player starts, so a stale `restore` runs it too. Whether a revoke or a Mutter modeset already clears it is an S3 check; the reset is harmless either way. Test: `tests/test_dv_hdmi_reset.py` builds it against a fake libdrm.

A low-latency Dolby Vision source sends a CTA-861 vendor-specific InfoFrame (type 0x81) with Dolby's IEEE OUI 00-D0-46, and no HDR static metadata InfoFrame. Public sources show that much, and also:

- 27 payload bytes (length 0x1B);
- the OUI least significant byte first (`46 D0 00`);
- PB4 = 0x03 for low latency and 0x02 for TV-led.

Captures of low-latency sources show the rest as zero. The fields Dolby defines there (backlight metadata, effective maximum luminance, auxiliary run mode) have no public layout. Source notes: Plurx effort E-90A3817DCA, `research-dv-vsif-20261220.md`. No GPL driver code was read.

**Output format.** Every version 2 low-latency sink takes YCbCr 4:2:2, and many take nothing else (`low_latency_444` false in the sink model). nvidia-drm 620.73.04 has two connector properties for it, `NV_CONNECTOR_COLOR_FORMAT` (`auto`, `RGB`, `YCbCr422`, `YCbCr444`) and `NV_CONNECTOR_OUTPUT_BPC` (`auto`, `6`, `8`, `10`, `12`); 615.71.09 has neither. **`dv-hdmi-output`** ([`tools/dv_hdmi/dv_hdmi_output.c`](../tools/dv_hdmi/dv_hdmi_output.c), libdrm) sets both on the leased connector and then becomes the player, so mpv needs no change. These points come from reading the 620.73.04 source, not from a run:

- The driver keeps both values in every later connector state, like the InfoFrame, so `dv-hdmi-reset` clears them too.
- It converts mpv's RGB to limited-range BT.2020 YCbCr itself, and refuses a modeset it cannot carry instead of choosing another format. mpv then reports "Failed to commit ModeSetting" and exits.
- **Depth 10, not 12.** For a television with an EDID 1.3 base block, the driver offers 4:2:2 at up to `nvidia-modeset`'s `max_output_color_depth`, which is 10 unless an administrator raised it, so a request for 12 is refused. HDMI carries 4:2:2 in 12-bit slots at any depth, and the picture mpv hands over is 10-bit, so asking for 10 needs no driver option. The driver also requires 30-bit deep colour in the television's HDMI vendor block and a GPU that sends 10-bit HDMI. At 4K60 the link must carry 594 MHz (HDMI 2.0). Whether the television accepts it is an S3 check.

`dv-hdmi-output --check HDMI-A-1 YCbCr422 10` reports, without changing anything, whether the driver has the properties. Test: `tests/test_dv_hdmi_output.py`.

**mpv** ([patch 0026](../patches/mpv-fel-system-dv/0026-send-a-vendor-InfoFrame-and-optionally-no-HDR-metadata.patch)):
- `--drm-vsif-metadata=<hex>` takes the payload from PB1. mpv creates one property blob at start and attaches it to the connector's `NV_HDMI_VSIF_METADATA` with each HDR colour change; it clears it for SDR and when it exits cleanly. Both options need `--gpu-context=drm`. NVIDIA's driver writes the header and checksum and takes the length from the blob size. Other drivers have no such property: mpv warns once and sends nothing.
- `--drm-hdr-metadata=no` clears `HDR_OUTPUT_METADATA` instead of writing it.
- mpv knows no vendor's payload.

**`dv-vsif`** ([`tools/dv_hdmi/dv_vsif.py`](../tools/dv_hdmi/dv_vsif.py)):
- `lldv` and `standard` print the public payloads.
- `capture HEX` takes a payload, or a whole InfoFrame with its checksum, captured from a licensed source. It checks the length, the OUI and the signal bit before printing it.
- Tests: `python3 -m unittest tests.test_dv_hdmi_vsif`.

An LLDV run on this route:

```sh
dv-hdmi-lease run --connector HDMI-1 --reset-command 'dv-hdmi-reset {lease_fd}' -- \
    mpv --vo=gpu-next --gpu-api=opengl --gpu-context=drm --drm-lease-fd={lease_fd} \
        --drm-format=xrgb2101010 --drm-vsif-metadata=$(dv-vsif lldv) --drm-hdr-metadata=no \
        --target-prim=bt.2020 --target-trc=pq --target-peak=<sink maximum> movie.mkv
```

For a sink that takes only 4:2:2, put `dv-hdmi-output {lease_fd} YCbCr422 10` before `mpv`.

What S3 decides at the television:
- whether the sink accepts the public payload or needs captured bytes;
- whether nvidia-drm lets a lessee set these properties, and whether a revoke or a Mutter modeset clears the vendor InfoFrame;
- whether the sink shows a correct low-latency picture from YCbCr 4:2:2 at depth 10, and from RGB 10-bit where it offers low latency over RGB/4:4:4. The television's own signal information is the proof; the driver reports only that it accepted the modeset.

## Packages

[`packaging/dv-hdmi-tools`](../packaging/dv-hdmi-tools/) builds one package, `dv-hdmi-tools`, with the five commands in `/usr/bin`. It has no service and changes nothing when installed.

```sh
packaging/dv-hdmi-tools/build.sh NEW-OUTPUT-DIR
```

The build needs the `Build-Depends` in its `debian/control`. It compiles the C tools with warnings as errors and runs the `tests/test_dv_hdmi_*.py` files. The delivery manifest lists it with no installed version, because it follows the order mpv `+rogdv5.11` took: side-load for the attended check, publish after it passes. mpv's lease and InfoFrame options were built in `+rogdv5.12` ([receipt](../evidence/mpv-rogdv512-build-20261221.json)) and published in `+rogdv5.13` before the attended check, by the owner's decision ([receipt](../evidence/mpv-rogdv513-publish-20261222.json)).

The scheduled "Ubuntu packages" workflow builds only Mutter and libdisplay-info. It never builds mpv or these tools.

## Limits

- The sink model is offline and synthetic. No real television EDID has been read through it yet. The attended capture (Plurx effort E-90A3817DCA, `display-capture.sh`) saves raw EDIDs for this.
- libdisplay-info names the version 1 compact 7-byte layout `unique_primaries`. The model reports it as `v1-compact` and does not interpret that flag further.
- What each route requires of the pixels, the InfoFrame and the output format is outside S0 and S2 (S1).
- S2 has not run under Mutter, on NVIDIA or with a television. The first attended checks are: Mutter's real response to `monitors-for-lease`; EGL on GBM on a lessee descriptor with NVIDIA 620; and whether nvidia-drm accepts `HDR_OUTPUT_METADATA` and `NV_HDMI_VSIF_METADATA` from a lessee.
- mpv's lease and InfoFrame options are in the published `+rogdv5.13` package, linked against libplacebo 7.387. They have not run on a real DRM device.
- No Hades, CB1 or other GPL code or test vector was used. libdisplay-info is MIT.
