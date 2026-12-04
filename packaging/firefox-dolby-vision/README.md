# Firefox packages — rebuild Debian firefox with the Dolby Vision series on Ubuntu

**Status:** recipe written; not built, not installed; the product series is
not pinned yet · **Updated:** 2026-11-28

This recipe prepares Debian unstable `firefox 161.0-1` plus the reviewed
Firefox Dolby Vision series as `1:161.0-1+rogdv1` for Ubuntu 26.10
(`stonking`). The design of record is
[Firefox Dolby Vision renderer](../../docs/FIREFOX_DOLBY_VISION.md#12-source-line-build-and-package).
It keeps Debian's debhelper sequence, its own 19 quilt patches, its
preprocessed control and mozconfig templates and `dh_shlibdeps`. This
directory contains no decoder, mapping core, media, binary package or captured
reference data.

| File | Role |
|---|---|
| [source-pin.json](source-pin.json) | Descriptor, orig and debian archive SHA256 and size; overlay base hashes; the ordered product series (empty until it compiles) |
| [prepare-source.py](prepare-source.py) | Verifies, extracts and applies Debian's series, the product series and the overlay; refuses on any mismatch |
| [ubuntu-packaging.diff](ubuntu-packaging.diff) | The `debian/` delta against Debian's `firefox 161.0-1` packaging |
| [check-upstream.py](check-upstream.py) | Read-only monitor: pinned source against Debian unstable and Mozilla |

## Prepare authenticated distribution source

Use an owned task directory on the configured external storage volume. The
[official source descriptor](https://deb.debian.org/debian/pool/main/f/firefox/firefox_161.0-1.dsc)
names the exact archives and hashes recorded in [the pin](source-pin.json).
Verify the descriptor through your authenticated Debian source setup (its
OpenPGP signature against the Debian keyring); the recipe's hash check does
not replace that signature verification. No helper downloads source or
allocates a compiler slot.

```bash
# Download the descriptor, orig and debian archives into your owned directory.
cd "$downloads"
for f in firefox_161.0-1.dsc firefox_161.0.orig.tar.xz firefox_161.0-1.debian.tar.xz; do
  curl -fLO "https://deb.debian.org/debian/pool/main/f/firefox/$f"
done
# Verify, extract, apply Debian's series, then the product series and overlay.
python3 "$recipe/prepare-source.py" --downloads "$downloads" \
  --source "$task_source" --product-series "$product_series"
```

Set `product_series` to
`patches/firefox-dolby-vision/series` in this repository, with every named
patch beside it. The series exists only after it compiles; until
`product_patch_series` in [the pin](source-pin.json) names each patch and its
SHA256 in order, preparation refuses. The helper checks, in order and before
it writes anything:

1. The overlay's own SHA256 against the pin.
2. The product series: exact names and order (no quilt options, comments,
   duplicates or traversal), regular files, and each patch's SHA256.
3. The size and SHA256 of the descriptor, orig and debian archives, and that
   the descriptor's `Checksums-Sha256` lists the same two archives.

It then extracts into a new `--source` directory (it refuses an existing one),
checks the four `debian/` files the overlay changes against their pinned
hashes, checks that Debian's series has the pinned 19 entries, and applies it
with `quilt push -a --fuzz=0`. The product patches are copied into
`debian/patches/rog-dolby-vision/`, appended to Debian's `series` and pushed
the same way, so each keeps its own header and authorship and the result is an
ordinary `3.0 (quilt)` tree. Last it applies the overlay with GNU patch and
checks the changelog head, the bundled-NSS selection and the core dependencies
in `debian/control`. Preparation needs GNU tar, xz, GNU patch and quilt. A
failure can leave the new directory partially prepared: keep it for
diagnosis and prepare again into a fresh path.

The descriptor also names 102 `firefox_161.0.orig-l10n-*.tar.bz2` components.
They build only the `Architecture: all` `firefox-l10n-*` language packs. This
recipe builds the `Architecture: any` `firefox` package alone, so it neither
needs nor fetches them; they stay pinned through the descriptor's SHA256.
Because the prepared tree lacks those components, it is a binary-build tree:
do not generate a source package from it with `dpkg-buildpackage -S`.

## Build

```bash
cd "$task_source"
# Install the declared build dependencies in the isolated Ubuntu 26.10 builder,
# including librog-dovi-map-dev from the project channel.
sudo apt-get build-dep .
# Architecture-dependent packages only: firefox and its debug symbols.
DEB_BUILD_OPTIONS='parallel=2 nocheck' dpkg-buildpackage -B -us -uc
```

The build host is the owner's choice (see the design's build capacity item);
do not stop a runner or raise a memory cap to make room. A low-memory
development build is not a shipping build: record any flag that differs from
Debian's before shipping one. Debian's test suite is already disabled in its
rules; `nocheck` is not browser acceptance.

## What the overlay changes

| `debian/` file | Change |
|---|---|
| `changelog` | New head entry `1:161.0-1+rogdv1`, distribution `stonking` |
| `rules` | `USE_SYSTEM_NSS =` after Debian's `SYSTEM_LIBS` selection |
| `control.in`, `control` | Build-Depends `librog-dovi-map-dev (>= 0.1.0)`; firefox Depends `librog-dovi-map1 (>= 0.1.0)`; the checked-in `control` drops `libnss3-dev`/`libnss3` to match what the template generates |

**Bundled NSS.** Debian's rules add `nss` to `SYSTEM_LIBS` for any
distribution other than bullseye, bookworm and trixie. Its `DIST` comes from
the changelog distribution, and `stonking` gives `DIST = unknown`, so Debian
would select system NSS. Ubuntu 26.10 has NSS 3.127, below this release's
3.133 floor. Debian's `system_lib` definition uses `USE_SYSTEM_NSS ?= 1`, so
an explicit empty `USE_SYSTEM_NSS` keeps NSS out of the preprocessor variables;
the control template and mozconfig then omit `libnss3`, `libnss3-dev` and
`--with-system-nss`, exactly as on Debian's own bundled-NSS distributions.
NSPR, libvpx, zlib, libffi and libevent stay system libraries. `DIST = unknown`
selects the same compiler (clang) and the plain `rustc`/`cargo`/`cbindgen`
build dependencies as Debian unstable.

**Versioning and epoch.** Ubuntu's own `firefox` is a snap transition package
with epoch 1 (`1:1snap1-0ubuntu11` on the ROG). `1:161.0-1+rogdv1` sorts above
every revision of it, so installation is an ordinary upgrade, without a forced
downgrade or a hold, and an Ubuntu transition-package update cannot silently
replace the patched build. The same property means Ubuntu will not deliver
Firefox security updates either: [the monitor](#update-monitor) exists so a
pending release is always reported. Raise `+rogdvN` for every rebuild of the
same Debian source; take a new Debian source as `1:<version>+rogdv1`.

**The mapping core.** The build needs `librog-dovi-map-dev` for the ABI
header; the runtime dependency is a minimum (`>= 0.1.0`), not an exact pin.
Firefox `dlopen`s `librog-dovi-map.so.1`, checks its ABI at run time and
declines the Dolby Vision codec strings when the core is missing or older.

## Profiles stay separate from the snap

The deb keeps its profile under `~/.mozilla/firefox`; the snap keeps its own
under `~/snap/firefox/common/.mozilla/firefox`. Installing this package does
not migrate, copy, import or remove either profile, and does not remove the
snap: the transition package is replaced, the installed snap stays until its
owner removes it. A user who wants their snap bookmarks or logins in the deb
moves them with Firefox's own export and import.

## Rollback

Retain the original package archives of the installed version before any
upgrade. Rollback reinstalls either Ubuntu's transition package
(`apt-get install --allow-downgrades firefox=1:1snap1-0ubuntu11`) or the
previous retained `+rogdvN` deb. Both keep the deb profile directory in place.

Rehearse in a disposable Ubuntu 26.10 container or chroot before touching a
real machine; this procedure is described, not yet run:

1. Install the transition package at the ROG's version; record
   `dpkg-query -W` for all packages.
2. Install `librog-dovi-map1` and the candidate `firefox` deb with `apt-get`;
   simulate first (`apt-get -s`) and require zero unexpected removals.
3. Check `firefox --version`, `dpkg -s firefox` (version, Depends) and that
   `ldd /usr/lib/firefox/libxul.so` resolves `libnss3` from `/usr/lib/firefox`, not the system.
4. Downgrade to the transition package, then reinstall the candidate and roll
   back to a retained earlier `+rogdvN`; after each step compare the package
   inventory with step 1 apart from the intended packages.

## Update monitor

`check-upstream.py` compares the pinned Debian source with the current
`firefox` source in Debian unstable, from the documented
[sources.debian.org API](https://sources.debian.org/doc/api/)
(`/api/src/firefox/`, versions listed in suite `sid`), and with Mozilla's
latest release from
[product-details](https://product-details.mozilla.org/1.0/firefox_versions.json)
(`LATEST_FIREFOX_VERSION`, with the last and next release dates). It prints
one JSON verdict: `up-to-date`, `new-debian-source`, `new-mozilla-release` or
`error`, and lists every pending release under `pending`, so a Mozilla
release stays visible even when Debian's is the headline. Exit status is 0,
1 (a release is pending) or 2 (error); an error is never reported as current.
Product-details does not mark security releases, so `security_release` is
`null` with a pointer to the Mozilla security advisories rather than a guess.

The monitor only reads. It never modifies the pin, holds a package or
silences a release. The agent turns any verdict other than `up-to-date` into
an effort ask, and a failed rebase of the series is reported the same way.
`--debian-json` and `--mozilla-json` substitute recorded responses; the
focused test is
`python3 -m unittest discover -s tests -p 'test_firefox_upstream_monitor.py'`.

## Acceptance boundary

A successful preparation or package build is not acceptance. Acceptance is
the effort's criteria in the design of record: decode and mapping tests,
the capability and decline matrix, and the physical checks on the ROG. This
recipe does not install packages, merge, publish or grant panel or optical
acceptance.
