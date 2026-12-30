# Package delivery — one APT repository for every project package

The ROG uses the authenticated Aptly HTTPS repository for managed project
packages. See [APT client setup](UBUNTU_APT_REPOSITORY.md) and the
[deployment status](STATUS.md) for the source switch and verification.

The source-only cutover on November 28 published 78 archives and confirmed
that all 61 covered installed versions stayed exact APT candidates. The
only package installed was `rog-apt-config` 1.0. The live upgrade
simulation proposed zero package changes. The earlier Forgejo source and
pin were retained for rollback. That initial snapshot excluded the three
ASUS utilities while their original release was being located.

## Goal

Every package built by the owner's projects reaches a machine from one APT
repository and is updated by ordinary `apt update` and `apt upgrade`.
Nothing of ours is installed from a local `.deb`. "Our projects" means this
repository, plurx (plurx Player), rog_audio, and the ROG tools, once their
owners confirm them. Vendor packages (browsers, game clients, VPN, GPU
container tooling, kernel installers) keep their vendors' channels.

## Why the Forgejo registry is not enough

| Need | Forgejo Debian registry | Consequence |
|---|---|---|
| Publish several packages as one release | One `.deb` per upload, and each upload rebuilds the index | During a multi-source release the index is inconsistent; `apt upgrade` keeps packages back, and `full-upgrade` can propose removals |
| Rollback archive | Superseded versions are deleted (see the APT guide) | Rollback depends on hand-kept `.deb` files |
| Distinct Origin and Label | Generic Forgejo strings | A pin can only match the whole forge host |
| Private visibility | Per owner only | Workable, but every package of that owner shares it |

## Design

### Server

- **aptly**, from Ubuntu's archive, runs on lab3, the forge host, as a dedicated service account.
- aptly holds one local repository per suite and signs with a **project repository key**.
  - The private key stays on lab3, under that account.
  - The public key is published and shipped in the config package (below).
- Releases carry `Origin: rog-hdr` and `Label: rog-hdr`. Pins can therefore name this repository rather than a host.
- A dedicated nginx site on lab3 serves the published tree over HTTPS with basic authentication. The ROG trusts its dedicated CA for this APT host.
  - There is no anonymous read: some builds are not cleared for publication.
  - Machines read as one read-only machine account. The credential lives in `/etc/apt/auth.conf.d/rog-hdr.conf` (mode 0600) and never in Git or in a package.

### Releases are snapshots

1. The publisher initializes a temporary local repository from the live snapshot.
2. It adds the release, takes a new snapshot and drops the temporary repository.
3. It runs `aptly publish switch` to the new snapshot.
4. It keeps the last 20 release snapshots.

Every release is therefore atomic: a machine sees either the whole previous set or the whole new set. Rolling back means switching the published snapshot back. Pinned at 1001, apt follows a rollback as an ordinary downgrade. That closes the "not a rollback archive" gap in the APT guide.

Within the local repository, each **binary package name** keeps one version. A new version replaces that name only. Versioned names coexist and are never removed by a newer release:
- library ABIs such as `libplacebo-rog1-360` and `libplacebo-rog387`;
- kernels.

### The manifest

[`packaging/delivery/manifest.json`](../packaging/delivery/manifest.json) is the
one list of what is delivered. Each entry is a source package with these fields:

- `project`: which repository owns it (`rog_hdr_dv`, `plurx`, `rog_audio`, …).
  The publisher accepts a binary only from the project its entry names.
- `class`:
  - `built`: built from a source pin and series, or a packaging directory, in this repository. Of this class, CI builds Mutter and libdisplay-info. It also [rebuilds seven `imported` sources](#packages-rebuilt-in-ci).
  - `imported`: the source is held elsewhere, and a build produced there is published as is, with its hash recorded.
- `binaries` and `architectures`. `Multi-Arch: same` pairs (libdisplay-info, Mesa Vulkan) are checked for byte-identical shared files and always land in the same snapshot.
- `shadows_ubuntu`: whether it replaces an Ubuntu package. Those packages get priority 1001 and a follow-Ubuntu policy (below).

### Dependencies

Exact `(= version)` pins remain only **within** one source package. Between
source packages, dependencies come from `shlibs` or symbols files, or from an
explicit ABI `>=`. A source package whose `shlibs` file is empty is a
packaging bug fixed in that package, not a repack. The `+depfix` repacks
retire as each source is rebuilt or re-imported with correct metadata.

### Who publishes

One publishing job, on the repository's own runner on lab3, holds the only
credential that can change the repository.

- **This repository's packages:** its workflows build them and hand them to the publisher.
- **Other projects:** they attach their `.deb` files to a release in their own repository, as they already can. The publisher fetches the release with read access, checks every binary against the manifest's `project`, and publishes it. No other project holds a repository credential.

### Machines: the config package

`rog-apt-config` installs three things:
- the deb822 source;
- the public repository key;
- the pin file, generated from the manifest:

| Packages | Priority |
|---|---|
| Listed names that shadow Ubuntu | 1001: always ours, even over a newer Ubuntu version |
| Other listed names | 500, the normal priority |
| Any other name from this origin | -1: never installed |

Changes to the source, key or pin then arrive through apt like everything else. A one-time setup step installs the config package and writes the auth file. That step is the only manual part.

`unattended-upgrades` must not act on this origin. Ubuntu's default `Allowed-Origins` doesn't include it; the setup step checks this and records it.

### Following Ubuntu

At 1001, Ubuntu's security fixes to a shadowed package stop reaching the
machine until we rebuild. For every `shadows_ubuntu` entry, a scheduled job
compares Ubuntu's current version with the base we built from and does one of two things:
- for a `built` entry, it rebuilds, as the Mutter rebuild already does;
- for an `imported` entry, it reports the lag on the status page.

This covers Mutter and libdisplay-info today. It is to extend to WebKitGTK, FFmpeg, GTK 4, Mesa,
GStreamer and NetworkManager.

### Kernels

Kernels are signed by hand with the owner's key, so they are `imported` and
published from signed artifacts, never built or signed on a runner. There is
no meta package. `apt upgrade` never installs a new kernel; the owner runs
`apt install linux-image-<version>` when releasing one. The saved GRUB default
stays the owner's.

## Previous interim channel (November 27–28)

The WebKit recovery effort extended the Forgejo registry to cover WebKit,
GStreamer and their families. It was the ROG’s interim feed before the
Aptly source switch. Its operating rules were:

- **New builds published to the Forgejo registry** at that time, through one publisher (this effort), using `packaging/ubuntu/publish.sh` and `registry.sh`. Machines now read the Aptly repository instead. Sessions that build packages hand over a folder of `.deb` files with their SHA-256s; they don't upload or `dpkg -i`.
- **Upload order:** dependencies first and consumers last, so the index never offers a package whose dependencies are missing. Each release is rehearsed on the ROG with `apt-get -s` before and after it is published.
- **Pins on the ROG come from the delivery manifest.** The interim policy
  uses 999 by registry host and derivative version, such as `+rogdv` or
  `+nativehdr`. The version rule protects an installed derivative when its
  remote version is temporarily unavailable.
- **Interim limits.** A Forgejo release updates its index one file at a time.
  Keep the released `.deb` files for rollback.

The publishing tools, the Ubuntu freshness monitor and the generated APT
preferences all read the same delivery manifest. Its `forgejo` fields
record interim publication and monitoring rules for each applicable source.
An optional binary may accompany a complete release, while an omitted
binary keeps its separate release path until cutover. At phase 6 the ROG
switches to the final Origin-based pin.

## Phases

1. **Server.** Set up aptly, the key, the authenticated web server and the machine account on lab3, then publish an empty snapshot.
2. **Manifest and publisher.** Write the manifest; build the publisher, the pin generator and `rog-apt-config`; add repository checks:
   - the manifest's binaries are unique;
   - the pins match the manifest;
   - no cross-source `(= …)` dependency is left among `built` entries.
3. **Baseline import.** Publish the exact `.deb` files installed on the ROG. To prove they are the installed bytes, compare each file's control fields and per-file md5sums with `/var/lib/dpkg`. Switching the ROG to this repository then changes no installed file.
4. **Source reconciliation.**
   - Bring this repository's series up to what is installed. For example, the plugins-bad paused-subtitle change is in `rogdv10` and `rogdv11` but not in the series.
   - Record where each `imported` source lives.
   - No rebuilt revision ships until its source is reconciled.
5. **Project publishing.** plurx and rog_audio attach their `.deb` files to their releases, through PRs in those repositories, and the publisher picks them up.
6. **Migration.** In a window agreed with the owner:
   - save the ROG's package inventory, holds, marks, sources and `.deb` files to private storage;
   - install `rog-apt-config` and the auth file;
   - run `apt-get update`;
   - require that `apt-get -s upgrade` changes nothing.

   Then retire the Forgejo registry source. No compositor or session restart, and no boot change, happens without the owner.
7. **Proof.** On the ROG:
   - no `,local` packages of ours;
   - `apt-cache policy` names this origin for each one;
   - one real new build reaches the machine through `apt upgrade`.

## Aptly server and HTTPS access

The initial server published an empty snapshot. The live HTTPS publication
now serves the signed ROG baseline.

| Part | As built |
|---|---|
| aptly | Ubuntu's `aptly` 1.6.2, run as the system account `aptly` (home `/srv/aptly`, mode 0750); config in `/srv/aptly/.aptly.conf`, data in `/srv/aptly/data`, signer `gpg2` |
| Local repository | `rog-stonking`, distribution `stonking`, component `main`, architectures amd64 and i386 |
| Published | The signed ROG baseline, `Origin: rog-hdr`, `Label: rog-hdr`. The initial empty snapshot is retained. |
| Repository key | ed25519 signing key `2DA6B7DE09D5671941650C1A36DDB628371F0745` (`ROG HDR package repository <rog-hdr@invalid>`), no expiry; the private key and its revocation certificate stay in the `aptly` account's GnuPG home. The public key is served as `rog-hdr-archive-keyring.asc` |
| Web server | A dedicated HTTPS nginx listener on port 8095 serves the Aptly tree with basic authentication. `www-data` reads it through the `aptly` group. |
| Reader | One user, `rog-apt-reader`, in `/etc/nginx/rog-apt.htpasswd` (root:www-data 0640). The password is kept in the operator's secret store as `rog-apt-reader`, never in Git |

APT trusts the operator-provided CA for the repository host. Archive
signatures independently authenticate the index and package hashes.
Scope the machine credential to `machine https://<repository-host>:8095/`.
After publication, check reader-group permissions on the index and pool
before a client refresh. Nginx needs group traversal on the published
directories and group read on the files.

Anonymous requests get 401. An authenticated fetch of `dists/stonking/InRelease`
returns the signed release with `Origin: rog-hdr`.

Run managed releases through [the central publisher](#publishing), using
the active signed snapshot as the base. The publisher checks packages,
serializes publication with a lock, verifies uploaded hashes, and switches
the signed snapshot after staging completes.

## Manifest and publisher (phase 2, November 27)

Everything is under [`packaging/delivery/`](../packaging/delivery/), in
Python with only the standard library. It reads `.deb` files itself, so no
dpkg is needed; zstd members need Python 3.14 or newer.

| File | What it does |
|---|---|
| `manifest.json` | One entry per delivered source package (fields below), plus `unconfirmed` (ours, owner not known) and `excluded` (vendor or stock), each with a reason |
| `publish.py` | The single publisher: checks a directory of `.deb` files, then adds, replaces, snapshots, switches and prunes over ssh |
| `pins.py` | Generates `rog-apt-config/preferences.d/rog-hdr` from the manifest |
| `fetch-key.py` | Fetches the served public key into `rog-apt-config/keyrings/`, refusing any other fingerprint |
| `rog-apt-config/` | The debhelper source package for machines |
| `delivery.py` | The shared code: manifest schema, `.deb` reader, pin generator, OpenPGP fingerprint |

### The manifest

Each entry has `source`, `project`, `class`, `binaries`, `architectures`,
`shadows_ubuntu` and `version`, which is the version installed on the ROG,
or null when the package is not installed. Optional fields:

- `series`: for a `built` entry, where its series lives in this repository;
- `reconcile_with`: for an `imported` entry, the series that phase 4
  reconciles it with. This is a pointer, not a claim that the installed bytes
  were built from it;
- `multiarch_same`: names that must arrive on every listed architecture
  together;
- `binary_architectures`: per-binary architecture limits for sources that
  build different packages on different architectures;
- `coherent_release`: publish an imported source's complete package set at
  one version when its binaries have exact sibling dependencies;
- `binary_versions`: binaries whose installed version differs from the
  source's, which today means the `+depfix` repacks;
- `kernel`: the publisher never removes a kernel's older versions;
- `note`.

The manifest was populated on November 27 from a read-only inventory of the ROG:
`apt list --installed` for local packages, and `dpkg-query` for their source names.
The baseline inventory covers 29 sources, with additional companion
binaries from their release definitions:

| Project | Built | Imported |
|---|---|---|
| `rog_hdr_dv` | 3: Mutter, libdisplay-info, `rog-apt-config` | 24, including two kernels |
| `plurx` | 0 | 1: `plurx-player` |
| `rog_audio` | 0 | 1: `rog-audio-easyeffects` |
| `asus-rog` | 0 | 1: `asus-rog` |

`dv-hdmi-tools` (`built`) and the Jellyfin runtime were added later.
So were the patched GNOME Shell, Firefox and the Dolby Vision mapper (`rog-dovi-map`),
the `7.3.5-15-nativehdr4` and `7.3.5-15-nativehdr5` kernels, and `rog_audio`'s spatial speaker service,
PipeWire and WirePlumber. `rog-apt-config` 1.3 already pinned Firefox and the
mapper; 1.4 pins the rest except nativehdr5, which 1.5 adds. Until a machine has
1.5, apt does not offer it that kernel; an installed copy is unaffected.

A name missing from the manifest gets priority -1 from this origin, so building
the config package from an incomplete manifest withdraws that package. Commit
the manifest entry before publishing a new package, and compare the generated
pin with the served config package before releasing it.

CI builds Mutter, libdisplay-info and the sources under [Packages rebuilt in CI](#packages-rebuilt-in-ci). Everything else from this repository is built by hand.

The original `asus-rog` 0.2.0 release owns the battery, firmware refresh and
tools binaries. The release checksums, Debian source and installed package
payload were verified before admission. The three were published as one cohort,
and `rog-apt-config` 1.2 and later pin them. Never publish a config version
older than the served one: it would replace the newer package in the feed.
The vendor packages and stock Ubuntu bzip2 are excluded.

### Publishing

```bash
# Every check, and the plan; contacts nothing.
packaging/delivery/publish.py --project rog_hdr_dv DIR --dry-run

# On the publishing runner, as the aptly account on the repository host.
ROG_APT_HOST=aptly@<repository host> packaging/delivery/publish.py --project rog_hdr_dv DIR
```

The host comes only from the environment; the repository never names it.

For packages built by other projects, the publisher first retrieves the
named release from its owning Forgejo repository. Keep the retrieved
bundle and its source commit with the release receipt.

```bash
python3 packaging/delivery/forgejo-release.py --project plurx \
  plurx-player-deb-<version> <new-output-directory>
```

Set `ROG_APT_FORGEJO_URL` to the HTTPS service or its authenticated loopback
tunnel. Provide a read-only
`ROG_APT_FORGEJO_TOKEN` through the runner environment. The tool checks
the actual Git tag, the package digests and the delivery manifest before
making the output directory available for publication. Invoke `publish.py`
with `--require-release-receipt` when publishing CI bundles.

The dedicated publisher can retrieve and publish one approved source release
in a single command. Supply the exact tag, protected source commit and SHA-256
of the release's `SHA256SUMS` attachment from the qualification receipt.

```bash
python3 packaging/delivery/forgejo-release.py --project rog_audio --publish \
  --expected-commit "$APPROVED_COMMIT" \
  --expected-checksums-sha256 "$APPROVED_SUMS_SHA256" \
  "$APPROVED_TAG" "$NEW_RECEIPT_DIRECTORY"
```

Set `ROG_APT_HOST` in the publisher environment. Use the same exact inputs
without `--publish` to rehearse retrieval and verify the bundle locally.
Keep the receipt directory for audit. If publication is interrupted, check the
active snapshot before retrying with a fresh directory. After an intentional
rollback, obtain fresh approval before publishing that release again. The publisher checks
newness and exact replays against the active snapshot while holding its lock.
Releases that must switch together still require one combined publication.
Only this command requires the approved commit and checksum. Retrieving without
them and then running `publish.py` checks the release's origin and digests,
but does not check or record that approval.

### Packages rebuilt in CI

[`ubuntu-series.yml`](../.github/workflows/ubuntu-series.yml) rebuilds the
patched Ubuntu sources listed in
[`series-builds.json`](../packaging/ubuntu/series-builds.json). To release a new
version, change the patches, raise the source's `version` in the manifest and in
`sources.json`, and run `packaging/ubuntu/series.py lock`, all in the same pull
request. The repository check rejects changed patches without a new version, and
a version that does not belong to the pinned Ubuntu source. After the merge the workflow builds each listed version
that is neither served nor released, in a clean container and from the Ubuntu
source version in `sources.json`. It attaches the packages to a private release,
which still needs the approved command above. The log lists the file paths and
dependencies that differ from the served packages; it does not compare what is
inside the files. A source built against another one, such as the good plugins
against the base plugins, waits until the other's new version is published.

Start the workflow by hand with a source name to test a rebuild; that releases
nothing.

These 22 sources are built by hand. The owner accepted them as known exceptions
on December 30, 2026, so a new version of one still needs a manual build:

| Source | What CI lacks |
| --- | --- |
| `ffmpeg`, `mpv`, `libplacebo-rog1-360`, `libplacebo-rog387`, `librog-dv-provider1`, `librog-dv-provider387-1` | the private provider SDK or its source |
| `gst-plugins-bad1.0`, `gst-libav1.0` | `libgstdovipicture-1.0-dev`, which the repository does not serve |
| `gtk4` | the patched `libavcodec-dev`, which the repository does not serve |
| `mesa`, `network-manager` | a 32-bit build |
| `webkit2gtk`, `gst-gtk-dovi-map`, `gstreamer-dovi-picture`, `rust-gst-plugin-gtk4`, `showtime`, `firefox`, `rog-dovi-map` | a job for their own packaging recipes |
| `rog-apt-config`, `dv-hdmi-tools` | a job; `dv-hdmi-tools` is also held back until its television check |
| the kernels `linux-upstream` and `linux-native-hdr-test` | nothing: they are signed and released by hand on purpose |

### Automatic publication

Seven sources are published without an operator: `plurx-player`,
`rog-audio-easyeffects`, `pipewire`, `wireplumber`, `rog-audio-spatial`,
`libdisplay-info` and `mutter`. A channel's
`automatic` entry in the manifest names its sources, in publication order, and
the workflow that builds each one.
Kernels, the Cinema Jellyfin runtime and every other source still need the
approved command above. Nothing is installed on any machine; `apt upgrade`
remains a separate, attended step.

[`auto_publish.py`](../packaging/delivery/auto_publish.py) runs on the
repository host as two accounts, so that neither can do the other's job:

| Account | Can | Cannot |
| --- | --- | --- |
| `rog-apt-intake` | read releases through the forge's loopback listener with a read-only token | use the signing key, reach `/srv/aptly`, or connect to another machine |
| `aptly` | check, sign and publish what intake left in its `ready` directory | use the network, or see the forge token |

Every five minutes intake looks at the highest-versioned release of each source. It
fetches the release only if all of these hold:

- its commit is the merge commit of a pull request merged into `main`, and is still on `main`;
- the pull request passed the check named by `pull_request_check`, when the channel has one;
- the source's workflow succeeded for that commit on `main`, and
  every attached file was uploaded while that run was active, and did not
  change during the download.

The `aptly` half copies the bundle, repeats every check in this section on its
copy, and publishes under the normal lock. It also refuses any binary other
than those of one automatic source, and any version that is not newer.

**What these checks do not show.** The forge holds no review records for
these projects, so a merge is the only evidence of review. `rog_audio` and
`rog_hdr_dv` have no pull-request check; the packaging run is their only test. A person or token with
write access to a project could replace a file during that project's build.
A compromised intake account could offer a false build of these seven sources,
but of nothing else.

A re-run build starts a new upload window, so files kept from its first
attempt are refused. Publish such a release with the approved command.

libdisplay-info and Mutter are separate releases, published one after the other
in the same run. A machine that updates between them is offered the new library
with the old Mutter; the packages' own dependencies decide whether apt allows
that pair. If the library release has to be retried, Mutter waits for it; if it is
refused, Mutter is still published.
The same holds for `rog_audio`: while one of its four releases is being retried, the
others wait. If the publish service keeps failing, fix that release first.

**Rolling back.** The switch below does not take the publisher's lock. Stop the
timer, wait until both services print `inactive` or `failed` (a running one prints
`activating`), and check that no other publisher
holds `~/.rog-apt-publish.lock`. Then switch the snapshot back as the `aptly`
account, and start the timer again:

```bash
systemctl stop rog-apt-intake.timer
systemctl is-active rog-apt-intake.service rog-apt-publish.service
aptly publish switch -batch -gpg-key=2DA6B7DE09D5671941650C1A36DDB628371F0745 stonking <older-snapshot>
```

A snapshot holds the whole repository, so this also takes back every other
package published since. None of those is offered again automatically either.

`/var/lib/rog-apt-publish/handled.json` records the result for every release
offered. A recorded release is never offered again, so the rollback holds until
a newer release is merged. A run interrupted while switching is recorded as
`served` or `held`, depending on which snapshot is live, and is not repeated. To publish a refused, held or rolled-back release after all, use the
approved command.

**Installing, pausing and removing.** Run
[`auto-publish/install.sh`](../packaging/delivery/auto-publish/install.sh) as
root from a checkout of `main`. Repeat it after changing the manifest or the
publisher: the host runs its own copy. Put a Forgejo token limited to reading
the three repositories in `/etc/rog-apt-intake/forgejo-token`, then enable
`rog-apt-intake.timer`. `systemctl disable --now rog-apt-intake.timer` stops
automatic publication. To remove it, also delete the three units, the
`rog-apt-intake` account, the token and `/usr/local/lib/rog-apt-auto`.

**Checks on each `.deb`.** The publisher refuses the whole directory, before
it contacts the host, when any of these fails:

- the binary name is not listed, or its entry belongs to another project;
- a built source or a source marked `coherent_release` is missing a listed
  binary or combines multiple versions in the same release;
- its `Source` is not the entry's source, or its architecture is not listed;
- a name or architecture appears twice;
- a `multiarch_same` pair is incomplete;
- a `Multi-Arch: same` package present on two architectures differs in version or in any shared file;
- it has an exact `(= …)` dependency on a binary of another manifest entry.

`--allow-baseline-exact-deps` accepts that last case for `imported` entries,
for the baseline import of the installed bytes only. It never applies to a
`built` entry. Exact pins on names the manifest doesn't list are printed as
notes. Those names are Ubuntu binaries or virtual ABI names such as
`rog-dv-hevc-runtime`.

**Remote steps.** Every remote step runs over ssh, under a lock directory in the account's home:

1. Upload into a fresh staging directory and compare SHA-256 sums.
2. Initialize a temporary repo from the currently published snapshot and add
   the staged files.
3. Remove every other version of each published name and architecture. Kernels are never removed, and no other name is touched.
4. Create the snapshot `rog-stonking-<UTC timestamp>-<project>` and drop
   the temporary repository.
5. `aptly publish switch -gpg-key=2DA6B7DE…0745 stonking <snapshot>`.
6. Drop all but the newest 20 publisher snapshots. The published snapshot is never dropped; neither is the original `rog-stonking-0000-empty`.
7. `aptly db cleanup`.

A failure before step 5 leaves the live snapshot in place. The next
release starts from that live snapshot, so a failed candidate cannot ride
along with a later release. If the switch reports an error, the publisher
checks which snapshot is live before reporting the outcome.

A crashed run leaves the lock `~/.rog-apt-publish.lock` behind. The next run then refuses to start until someone removes the lock by hand.

`ROG_APT_SSH` and `ROG_APT_APTLY` override the transport and the aptly
command. That is how the tests run the publisher against a scratch state. A
throwaway aptly also works: `ROG_APT_APTLY='aptly -config=<scratch>/aptly.conf'`.

### Pins and the config package

```bash
packaging/delivery/pins.py --write   # after any manifest change
packaging/delivery/pins.py --check   # what scripts/check_repository.py enforces
```

`rog-apt-config` installs three files:
- `/etc/apt/sources.list.d/rog-hdr.sources`, rendered from the build
  environment's `ROG_APT_REPOSITORY_URL`;
- `/usr/share/keyrings/rog-hdr-archive-keyring.asc`;
- `/etc/apt/preferences.d/rog-hdr`.

Build the config package with `ROG_APT_REPOSITORY_URL` set to the real
endpoint reachable by clients. The build rejects an absent URL or one
containing credentials. The packaged source contains the URL and the public
signing fingerprint. APT authentication still comes from the local auth file.

The key file is checked in, and the source stanza restricts APT to the
approved fingerprint. `fetch-key.py` fetches the public key with the
reader account and checks the fingerprint before writing the file.
`debian/rules` refuses to build without it, or with any other fingerprint.

### Repository checks

`scripts/check_repository.py` now also checks:
- the manifest schema, and that the `series` and `reconcile_with` paths exist;
- that each binary is listed by one source only, and is not also unconfirmed or excluded;
- that the checked-in pin equals the generated one;
- that the package's recorded fingerprint, and the key file once present, match the manifest;
- that no maintainer script runs apt.

The cross-source rule for `built` entries needs the built `.deb` files, so the
publisher enforces it, not the offline check.
`tests/test_package_delivery.py` covers the publisher against
`tests/delivery_fakes.py`, an ssh and aptly double.

### Limits found in phase 2

- **Partial sources.** For FFmpeg, Mesa, glycin and WebKitGTK we deliver only some binaries; Ubuntu supplies the rest. `libavfilter11` pins Ubuntu's `libavutil60 (= 7:8.1.2-2ubuntu2)` exactly, so an Ubuntu FFmpeg update is held back until we rebuild. Following Ubuntu has to cover these sources too.
- **ABI-named sources.** `libplacebo-rog1-360`, `libplacebo-rog387` and the two `librog-dv-provider` libraries are each their own source, named after the binary. Each ABI is therefore a separate entry, and a new ABI needs a manifest entry before it can be published. Old ABI names are never removed automatically; retiring one is a manifest change plus an explicit `aptly repo remove`.
- **Versioned names accumulate.** The same applies to `libmutter-51-0` when Mutter moves to 52, and to kernels.
- **`+depfix` repacks** give binaries versions that differ from their source's (`binary_versions`). They retire as phase 4 rebuilds each source.
- **NetworkManager.** The ROG replaced the signed baseline's `+rogsleep1` cohort with `1.58.1-1ubuntu3.1+rogsleep2`, which preserves Ubuntu's security change and the existing suspend patch. The daemon, TUI and both library architectures were installed together during a coordinated window. Wi-Fi and SSH recovered, and the old cohort remains available for rollback. A [physical suspend test](SUSPEND_NFS_READER.md#nativehdr4-suspend-verification--december-17) on `7.3.5-15-nativehdr4` verified Wi-Fi reconnection and continued reads from the same hard-NFS reader.

## Decisions

Recorded November 27, when the owner accepted all four recommendations after
an independent review.

1. **One private repository for everything,** read by a read-only machine account. Splitting the public and private builds across two repositories would break the dependency chains that cross them.
2. **A single publisher holds the only write credential.** The pin is generated from the manifest, so no unlisted name can win.
3. **Kernels go through apt with no meta package and no hold.** The owner installs each kernel and keeps the GRUB default.
4. **Aptly replaces the Forgejo registry** for managed ROG delivery. Phase 6 completed on November 28 with a source-only cutover.
