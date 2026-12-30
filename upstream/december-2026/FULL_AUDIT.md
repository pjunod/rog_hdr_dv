# December 30 audit — Cinema, rog_audio and earlier omissions

**Updated:** 2026-12-30 · **Audits:** rog_audio from `6f4ce3e` through `1093cc6`;
Plurx (Cinema) from `8ab61a77` through `83a7b706`, meaning its `.patch` files and
`vendor/` copies; rog_hdr_dv patches added since `ac82059` that no entry named.

This pass adds 22 inventory entries. The [late December pass](LATE_DECEMBER.md)
left rog_audio and Cinema out. The [December refresh](README.md) read only
Cinema's Linux media patches, so its vendored Raft code had not been read since
the November review. Several rog_hdr_dv patches from November were missed too.

The audit itself ported, built and tested nothing. HQ-29 was ported
afterwards. Nothing was submitted. "Upstream" below means that the
project's current source was read on December 30, at the commit in
[Source read](#source-read). The rules on authorship and packaging in the
[December refresh](README.md#before-any-of-these-becomes-a-kit) apply here too.

## Audio

| Unit | Source | Disposition | Upstream, and what remains |
|---|---|---|---|
| PW-1: alsa: keep a passthrough sink fed while its stream is paused | rog_audio `patches/pipewire/alsa-passthrough-gap.patch` | Held | Still present. An encoded sink with no buffer writes nothing, so the device underruns and restarts until it is suspended. Rebase: the non-mmap silence code changed. Test interrupt mode first, where a source review found a possible repeated wakeup. Evidence: 88 stale bursts before and one silence after on `snd-aloop`; no restarts on one laptop and television. |
| WP-1: si-audio-adapter: do not take the old ports for the new ones | rog_audio `patches/wireplumber/port-config-race.patch` | Superseded upstream | Development code replaced this module and waits for the server before it reports the ports. The 0.5 branch still has the race; a backport there is the only thing left to offer. |
| CAV-4: DAMF: keep the event's own ID, and apply object gain and activity | rog_audio `probes/atmos/patches/0004`, `0005` | Held | Still present. The channel number overwrites the event's ID, `active` is never read and only position is applied. Only the ID fix can go first: the gain and activity change needs CAV-5's code and its ramp rule. No commit messages yet. |
| CAV-5: DAMF: start ramps at the event's sample instead of ending there | rog_audio `probes/atmos/patches/0006` | Discussion draft | Upstream documents a ramp that ends at the event. Ours starts there, because the tool that wrote our files stores a start and a length. Settle what the format says before proposing it. |

rog_audio's EasyEffects patch `0005` corrects a field that this project's own
patch `0001` adds. Upstream has no such field, so it stays local with EE-1.

## Media

| Unit | Source | Disposition | Upstream, and what remains |
|---|---|---|---|
| FF-8: dovi_isom: keep the ten feature-flag bits of the Dolby Vision configuration | Plurx `scripts/linux-video-ffmpeg-patches/0007` and the identical macOS copy | Held | Still present: the muxer writes zeros there. Adding a field to a public struct needs an APIchanges entry and a minor version bump. Add a remux test. |
| JF-5: tonemap_videotoolbox: recover when Dolby metadata gives no usable scene peak | Plurx `scripts/macos-video-ffmpeg-patches/0008` | Held | Partly present: a zero scene peak is corrected only when the filter initializes, not on later frames. Our patch covers BT.2390 to SDR without an enhancement layer only. Check whether the shared helper is the better place, and read jellyfin-ffmpeg PR 774, which touches these filters. |
| DV-7: keep RPU extension blocks the parser has no type for | Plurx `vendor/dolby_vision`, patch 6 | Held | Still present: one unknown level makes the whole RPU unreadable. Port with the round-trip tests. Open dovi_tool PR 362 adds types for levels 15 to 18 but still refuses other levels; ask there first. |
| MPV-19: wayland: stop dispatching after a fatal display error | `patches/mpv-fel-system-dv/0009`; Plurx mpv `0009` | Superseded upstream | mpv master now leaves that loop when dispatch fails. Drop the patch when the packaged mpv includes it. |
| MPV-20: keep describing a Wayland Vulkan window's colour without a hint | `patches/mpv-fel-system-dv/0008` | Held | The no-hint path on master still clears the description. The code around it was rewritten, so this needs a new patch and a fresh reproduction on a driver that then takes over the surface's colour management. Related to MPV-4. |

## Raft storage

These come from Cinema's vendored `hiqlite`, `hiqlite-wal` and `openraft`. Each
needs a reproduction and a focused port to current upstream. hiqlite now uses
OpenRaft 0.10, and Cinema's copy is older.

| Unit | Source (row in `PLURX-PATCH.md`) | Disposition | Upstream, and what remains |
|---|---|---|---|
| HQ-28: hold a committed entry that this node's own storage refuses | hiqlite 43 | Discussion draft | Still present, and the most serious here. The applied index moves before the statement runs, so a node with a full disk can skip an entry and stay different from its peers. The fix is large; open an issue with a full-disk reproduction first. |
| HQ-29: keep the SQLite writer alive when a reply's receiver is gone | hiqlite 32 | Held | [Kit](../hiqlite/README.md) unit 08, ported after this audit. The writer panicked if the Raft apply waiting for its reply was cancelled. The maintainer turned the same change down in PR 359, so [an issue](../hiqlite/08-abandoned-writer-replies/ISSUE.md) comes first. |
| HQ-30: a snapshot build does not panic after the SQL writer has stopped | hiqlite 34 | Held | Partly fixed. Shutdown now returns an error, but the build still panics on a closed channel. Port only that part. |
| HQ-31: serve on sockets the caller has already bound | hiqlite 36 | Discussion draft | Not available upstream. A new option, not a bug fix. |
| HQ-32: deliver answers the old leader still owes after a leader change | hiqlite 41 | Discussion draft | Still present: one forwarded request fails every other request in flight. The change is large; agree the contract first. |
| HQ-33: reuse Raft client connections instead of dialling for each client | hiqlite 28 | Superseded upstream | Heartbeats now have their own sockets, and leader reads are confirmed through them. Votes and replication still dial per client. Cinema keeps the patch while it uses OpenRaft 0.9. |
| WAL-4: keep the log writer alive when a vote or shutdown reply's receiver is gone | hiqlite-wal 7 | Superseded upstream | Upstream no longer panics and releases its lock file. It still stops the writer, on purpose, after an abandoned vote reply; ours keeps running. An abandoned shutdown reply is tolerated. |
| OR-1: queue committed entries as log ranges, not in memory | openraft 2 | Superseded upstream | OpenRaft 0.10 queues ranges, through channels that are bounded by default. The 0.9 branch still loads every entry. |
| OR-POL: pre-vote and an added election delay on OpenRaft 0.9 | openraft 1, 3 | Not for upstream | OpenRaft 0.10 has its own optional pre-vote. The delay is Cinema policy. |

HQ-POL now covers 29 Cinema policy patches in `hiqlite` (17 in November) and 4 in
`hiqlite-wal` (3 in November). The new one there, row 8, limits how much one log
read returns. The count of 29 includes the probe policy that HQ-2 also records.

## Display

| Unit | Source | Disposition | What remains |
|---|---|---|---|
| MUT-R: encode built-in native SDR over a declared physical range | `patches/ubuntu-mutter/0108` | Discussion draft | Depends on the declared targets in MUT-H and MUT-J. Current Mutter was not read. |
| WK-5: keep decoded image profiles and float precision through Skia and page buffers | `patches/ubuntu-webkitgtk-native-hdr/0002`–`0014`, `0017` | Discussion draft | Fourteen patches, several of whose messages say they were untested when written. Current WebKit was not read. Raise the design before any port. |

- **GTK-1** also covers `patches/ubuntu-gtk4-display-target/0017`, `0018`, `0020`
  and `0022`: ordinary colour descriptions share the same per-surface owner.
  **GTK-5** also covers `0013` and `0015`.
- **GST-7** and **GST-8** also cover `patches/ubuntu-gst-plugins-bad-rpu/0005`,
  `0006`, `0008`, `0010`, `0012`, `0015` and `0017`, which extend that work.
- **MPV-12** also covers `patches/mpv-fel-system-dv/0006` and `0007`, which add the
  same private properties.
- **GST-17** has a sibling: patch `0025` makes the same change to `h264parse`,
  and `0026` makes both parsers notice a changed consumer. The kit covers `h265parse` only.
- `patches/ubuntu-webkitgtk-native-hdr/0016` backports WebKit commits
  `63f86c394bc8` and `c5b6ec5b34d7`. Nothing to submit. Patch
  `0015` only fixes how this project finds its own SDK.

## Showtime

| Unit | Source | Disposition | Upstream, and what remains |
|---|---|---|---|
| SHT-1: mpris: give each track its own ID and honour it in SetPosition | `packaging/gstreamer-gtk-dovi/0009` | Held | Still present: SetPosition ignores the track ID, and loaded media publishes none. Port to main and test with an MPRIS client. |
| SHT-2: wait for media info before selecting default subtitles | `packaging/gstreamer-gtk-dovi/0010` | Held | Still present: opening a file selects subtitle 0 before the file has loaded. Port to main. Open merge requests 70 and 85 also change subtitle selection; read them first. |

The other patches in that directory from this period, `0006` to `0008`, serve the
private Dolby mapper and stay local. `0001` to `0005` are older and were not
reassessed.

## Owned elsewhere

Cinema's `deploy/packaging/tailscale-gvisor-wifi.patch` is already public as the
owner's open gVisor pull request
[18985](https://github.com/google/gvisor/pull/18985). A separate effort runs it.
It has no entry here, so that nobody sends it twice.

## Source read

| Project | Commit |
|---|---|
| PipeWire | master `3181412` |
| WirePlumber | master `a3e4be7`, 0.5 `65f7074` |
| EasyEffects | `8b70798` |
| Cavern | `060724d` |
| FFmpeg | master `d5f3aa3` |
| jellyfin-ffmpeg | `97f6b83` |
| dovi_tool | `9752fa9` |
| mpv | master `26d96d4` |
| Showtime | main `c9f5b22` |
| hiqlite | `d0b92c4` |
| OpenRaft | main `b47dda5e`, 0.9 `b4a00534`, tag `v0.10.2` |

Overlap searches used titles and short keyword queries, so an open pull request
may have been missed. Search again before porting any entry.
