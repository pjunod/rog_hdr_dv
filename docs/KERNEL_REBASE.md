# Kernel rebase — retain the display fixes on Ubuntu’s released Linux 7.3

Companion to [status](STATUS.md) (the running stack),
[development](DEVELOPMENT.md) (source and review rules), and
[operations](OPERATIONS.md) (deliberate installation and recovery).

## December 27, 2026 candidate: longer self-refresh idle time

Patch 0006 is in `7.3.0-15.15+nativehdr5`, on the same Ubuntu source as
nativehdr4. It passed [a laptop test](#december-28-2026-laptop-test) on December 28.
nativehdr5 has been the boot default since December 30. nativehdr4, patches
0001–0005, stays installed as the fallback.

i915 lets the panel enter Panel Self Refresh (PSR) after 6 frames without an
update. At 240 Hz that is 25 ms, shorter than the gap between two film frames.
The patch asks for at least 60 ms: 15 frames at 240 Hz, which is also the most
the register can hold. Nothing changes at 100 Hz or below. Above 250 Hz the time
gets shorter again, so the fix is incomplete there. Self-refresh starts up to
37.5 ms later in each idle period, a small power cost that is not measured.

The reason is uneven windowed 24 fps video, described with its evidence limits
in [frame-rate matching](FRAME_RATE_MATCHING.md). The independent review found
no stale value, type or side-effect problem. It led to a corrected comment, more
exact commit wording, and keeping the 6-frame floor where the value is read.
Two points were open before the laptop test: that PSR is the cause, and that a
second delay of about 1.6 ms before some commits disappears with it. If that delay
stayed, the simulation left 24 fps alternating between 9 and 11 refreshes.

The unsigned image and headers built on December 27 with the nativehdr4 recipe
and GCC 15.3.0. The only configuration change is the local version. The two
patched objects compile with `W=1` without warnings. All five NVIDIA
`620.73.04` modules build against the packaged headers.

| Item | Value |
|---|---|
| Release | `7.3.5-15-nativehdr5` |
| GNU build ID | `1fc379b6549df407bd12a106bc243c54e95b81cd` |
| Image SHA-256 (unsigned) | `c74d6ca74b6fb52a0f48a09049936c68a435f3f367135e734dd75345cd673d0d` |
| Headers SHA-256 | `813e39dccb94a9898cfa594084fde65c3d01295a7e471824deb601000210f0e6` |

These packages are private. The signed copy was made on the laptop on December 28. The parser's KUnit suite was not rerun: patches 0001–0005 and the
source are the ones it passed on for nativehdr4.

The changed `SHA256SUMS` line is the added patch; patches 0001–0005 are unchanged.
The patch message says the change has not been tested on hardware. It was written
before the laptop test below and is kept so that the patch matches the tested build.

### December 28, 2026 laptop test

The owner approved signing, installing and testing. Afterwards the laptop went back to nativehdr4. The image and all 6,941
modules were signed, and both kernels stayed installed. nativehdr5 was started
once with `grub-reboot`; its running build ID matches the table above, with Secure
Boot on and NVIDIA `620.73.04` loaded. The same silent clips played in windowed
and fullscreen Plurx on both kernels: one run per cell, 36 s analysed windowed and
81 s fullscreen, with no CI job running. A first nativehdr5 pass was stopped
and set aside because a CI job had started at boot; it is not in the table.

| Cell | Two or more refreshes off, nativehdr4 | nativehdr5 | Delayed updates, nativehdr4 | nativehdr5 |
|---|---|---|---|---|
| Windowed 24 | 96.52% | 0.00% | 431 of 865 | 0 of 864 |
| Windowed 24000/1001 | 96.87% | 0.46% | 431 of 863 | 0 of 863 |
| Windowed 25 | 59.51% | 0.00% | 449 of 900 | 0 of 899 |
| Windowed 30000/1001 | 0.28% | 0.00% | 1 of 1,079 | 0 of 1,078 |
| Windowed 60 | 0.00% | 0.28% | 0 of 2,160 | 0 of 2,159 |
| Fullscreen 24000/1001 | 0.36% | 0.41% | not traced | not traced |
| Fullscreen 30000/1001 | 0.16% | 0.08% | not traced | not traced |

A delayed update waited more than 2 ms between `intel_atomic_commit_work` and
`intel_pipe_update_start`. The PSR control register read `0x81f00ee6` (6 idle
frames) on nativehdr4 and `0x81f00eef` (15) on nativehdr5. PSR stayed enabled, no
page flip failed, and the display state was unchanged after every run. The kernel
logged one i915 "Atomic update failure on pipe A", during the repeated nativehdr4
runs described below, and none on nativehdr5. The same error had occurred three
times on nativehdr4 on December 27, before this test. Its cause is not known.

- **Windowed 24 fps is mostly even, not perfect:** 785 of 863 holds are exactly 10
  refreshes, and the rest are 9 or 11, in equal numbers.
- **The change isolates the cause:** the two kernels differ in patch 0006 and the
  local version only. The first nativehdr4 runs followed three days of uptime, so
  windowed 24 and 25 were repeated on nativehdr4 after a fresh boot. The fault
  returned: 99.30% and 60.07% of holds two or more refreshes off, with 431 of 863
  and 449 of 899 updates delayed.
- **The second delay is gone too:** the atomic ioctl came more than 1 ms late after
  the GPU fence in 440 of 914 updates at 24 fps on nativehdr4, and in none on nativehdr5.
- **Limits:** one run per cell on one panel. Windowed 60 fps varies between runs
  (34% of holds one or more refreshes off on December 27, 0.09% and 7.69% here), so
  its small difference is not evidence for or against the patch. Power use, resume
  and other players were not tested. This is not the ten-minute acceptance run.

### December 30, 2026: boot default and sleep check

- **Start:** Secure Boot stayed on, the running build ID matches the tested kernel,
  the NVIDIA driver loaded and no unit failed. The PSR1 control register reads
  `0x81f00eef`, 15 idle frames, on the panel's i915 output.
- **Sleep:** one 60-second s2idle suspend through systemd, on AC power, with an
  external HDMI display connected and nothing playing. `suspend_stats` counted one
  success and no failure, with 58.3 s in the hardware sleep state. The clock alarm
  woke the laptop. Wi-Fi, the NVIDIA driver and the same signed-in session came back,
  and the panel's output was enabled. Nobody checked the picture by eye. The journal
  had no error-priority entry in the minutes after the wake.
- **Not covered:** repeated or long sleeps, battery power, lid close, and sleep during
  playback. The laptop's sleep targets are normally masked;
  they were unmasked for this test and masked again.

## December 17, 2026 refresh

The signed Ubuntu APT index supplies `linux-source-7.3.0` at `7.3.0-15.15`.
Its source reports Linux `7.3.5`. All five existing display patches apply
without conflicts and change only DRM display code and parser tests. The
new source and candidate trees are pinned in [sources.json](../sources.json).
The native candidate uses release `7.3.5-15-nativehdr4`, package revision
`7.3.0-15.15+nativehdr4` and the deployed nativehdr3 configuration as input
to `olddefconfig`. The Ubuntu build uses GCC 15.3.0, Pahole 1.31 and libdw
headers for the retained DWARF symbol versioning. The five affected DRM,
i915 and xe objects compile with `W=1`. The `drm_displayid_luminance` suite
passed all four cases in an isolated x86_64 QEMU boot.

Build the image and matching headers in the same output tree after replacing
the local version and version signature. Use `LOCALVERSION=`,
`KDEB_PKGVERSION=7.3.0-15.15+nativehdr4` and
`DEB_BUILD_PROFILES=pkg.linux-upstream.nokerneldbg` with `bindeb-pkg`.
The build keeps the prior custom configuration's Binder, AppArmor, lockdown,
module signing and BTF settings.

The native image and headers built successfully. All five NVIDIA `620.73.04`
modules built against the packaged headers. The ROG signed the boot image
and all 6,941 kernel modules, and DKMS signed the NVIDIA modules for its
initramfs. The one-time boot matched the built kernel's GNU build ID
`84e31bc18bbf6e789ad4dd1cad5a295b900818c3` with Secure Boot and integrity
lockdown enabled. NVIDIA, the internal panel with its original EDID,
networking, the desktop and the ROG audio services passed live checks. The
new kernel is the GRUB default. Physical HDR playback was outside these checks.

The October results below cover nativehdr3 and its original Ubuntu source
pin, which is retained as the previous source in the manifest. The installed
stock `7.3.0-15-generic` and nativehdr3 are available for recovery.

## October 29, 2026 qualification

**Status:** source replay, review, affected compilation, four parser tests,
complete packages, packaged CVE proof and five NVIDIA modules passed.
Signing, installation and postboot security/driver verification passed.
Bounded fullscreen/VRR acceptance passed November 2; broader physical and optical
acceptance remain pending. **Written:** 2026-10-29; acceptance updated 2026-11-02.

**November 2 reconciliation:** the coordinator's read-only inventory still
reports nativehdr3 running; no new kernel installation is needed. APT userspace
has independently moved to nativehdr13. A later owner-attended silent HDR 24 fps
stock-mpv fixture passed fullscreen/windowed visible stability, with active
i915 CRTC VRR 0 → 1 → 0 and zero page-flip errors. Both players exited 0;
DisplayConfig (except serial) and `monitors.xml` were unchanged. The owner saw
normal output. Only the missing live VRR-property acquisition was repeated in
a 16-second follow-up after the first visual run's debugfs samples lacked it.
This bounded panel-specific result is not optical/calibration, long-duration
cadence, suspend/resume, DPMS/brightness, other-GPU/mode or external-monitor
acceptance. The [software handoff](SOFTWARE_DELIVERY.md)
binds current packages and signed-versus-unsigned recovery artifacts without
repeating the completed kernel qualification below.

## Release and security evidence

The selected base is Ubuntu’s authenticated `linux-source-7.3.0` package
`7.3.0-10.10`, the newest offered by the configured archive at inspection.
Its Makefile is released Linux 7.3: `EXTRAVERSION` is empty. Kernel.org’s
[release feed](https://www.kernel.org/releases.json) also lists 7.3 as the
latest release. The complete source payload, base/candidate trees and
ordered patch hashes are pinned in [sources.json](../sources.json) and
[SHA256SUMS](../SHA256SUMS).

The [upstream CVE-2026-98432 fix](https://github.com/torvalds/linux/commit/e3f33b0a1d89d738e2b913dab519226eaf76e15b)
defers IPv4 socket-option freeing until RCU readers finish. Both corrected
statements are present in the unmodified Ubuntu source and unchanged by
the display patches:

- `inet_sock_destruct()` in `net/ipv4/af_inet.c` uses `kfree_rcu()`.
- `tcp_v4_reqsk_destructor()` in `net/ipv4/tcp_ipv4.c` uses `kfree_rcu()`.

The superseded `7.3.0-rc6-nativehdr2+` lacked both corrections; its running
GNU build ID matched its installed image. The replacement is now running
and its build ID matches the inspected fixed binary, as recorded below.
Raw device captures remain private.

## Why this uses Ubuntu’s source

A vanilla 7.3 preparation was superseded before deployment. It omitted
Ubuntu’s additional deny-all-unprivileged perf gate and its AppArmor
restriction on unconfined user-namespace creation. Writing a larger value
to the upstream perf sysctl does not recreate Ubuntu’s extra permission
check. Disabling namespaces globally would also change unrelated behavior.

The Ubuntu base retains those implementations naturally, as well as its
automatic Secure Boot lockdown and modular Binder support. The running
system’s persistent AppArmor configuration remains applicable. No new
policy workaround or hand-ported security patch is introduced. Postboot
checks confirmed `perf_event_paranoid=4`,
`apparmor_restrict_unprivileged_userns=1`, and integrity lockdown.

## Display changes retained

| Patch | Purpose |
|---|---|
| 0001 | Read native DisplayID luminance into DRM connector information |
| 0002 | Let Intel AUX brightness consume the native luminance range |
| 0003 | Reject invalid physical luminance, revisions and malformed ranges |
| 0004 | Exercise native luminance parsing through the normal EDID iterator |
| 0005 | Preserve i915 set-context latency when VRR disables PSR |
| 0006 | Keep the panel out of self-refresh for at least 60 ms after an update (boot default since December 30; nativehdr4 is the fallback) |

The first four come from the recorded main series. Patch 0005 comes from
`claude/i915-vrr-fastset`, repository commit `a83638c`. Authors and author
dates are preserved; no human signoff or upstream acceptance was added.
All five apply without conflicts to the selected Ubuntu source; 0006 is newer and described above.

Independent review corrected patch 0005 to validate PSR setup timing before
recording VRR as the reason PSR is disabled. Otherwise, a timing-ineligible
mode could change set-context latency on a VRR toggle and reproduce the
original page-flip failure. The corrected series passed re-review on the
Ubuntu base. The first four retain their original stable patch IDs; the
fifth differs from the deployed patch only by that disclosed correction.

## Reconstruct the complete source

Use a fresh owned Linux workspace. Download the exact `.deb` from the
manifest or the configured Ubuntu archive. Before extraction, require its
SHA-256 and the APT metadata SHA-512 to match the pins. Extract its payload
with `dpkg-deb -x`; the inner archive is
`usr/src/linux-source-7.3.0/linux-source-7.3.0.tar.bz2`. Verify its pinned
SHA-256, then extract it with one leading directory removed.

Initialise Git in that fresh source tree and use `git add -f -- .` to retain
the complete source-archive payload, including ignored source files.
Require `git write-tree` to equal `base_tree` before creating a neutral
local import commit. Apply all files from `patches/linux/series` with
`git am`, then require `HEAD^{tree}` to equal `candidate_tree`.

The import commit IDs are local preparation identities, not fetchable
Ubuntu Git revisions. Different committer metadata changes commits but must
not change either tree. Authentication here is the configured Ubuntu APT
archive and matching package metadata; no independent source-maintainer
signature or official Git-tag verification is claimed.

## Build configuration and acceptance

The replacement release is `7.3.0-nativehdr3`, package version
`7.3.0-10.10+nativehdr3`. Start with the running kernel’s configuration and
run `olddefconfig`. The urgent build targets this laptop’s Intel i915/xe
and proprietary NVIDIA path: `DRM_AMDGPU`, `DRM_RADEON` and `DRM_NOUVEAU`
are disabled to avoid compiling unused graphics stacks. Kconfig removes
their unused dependent options. The original full configuration is retained
privately for broader GPU support; `localmodconfig` is not used.

Independent review confirmed that the derived removal of hidden
`PM_GENERIC_DOMAINS` is from unused AMD providers, not Intel/ASUS power
management. ACPI PM and `PM_SLEEP` remain enabled. All Ubuntu security,
Binder and target-hardware settings remain; the other intentional changes
are the two version labels. This package does not support AMD/Radeon or
Nouveau graphics; the generic source patches remain reusable.

Use the fixed unprivileged native x86_64 wrapper with Ubuntu 26.10 and
GCC 15.3. Source, logs, HOME/XDG/TMPDIR and output slots are task-owned.
The earlier upstream attempt is preserved separately. The Ubuntu output
slot is fresh; the shared compiler cache may reuse identical compiler
inputs, rather than reusing stale objects across source replacements.

The package build retains DWARF/BTF configuration and omits only the large
debug-symbol package through the upstream packaging profile:

```bash
make -C "$KERNEL_SOURCE" O="$KERNEL_BUILD" -j20 \
  CC='ccache gcc' LOCALVERSION= KDEB_PKGVERSION=7.3.0-10.10+nativehdr3 \
  DEB_BUILD_PROFILES=pkg.linux-upstream.nokerneldbg bindeb-pkg
```

**How to read the evidence:** the [receipt](../evidence/kernel-7.3-rebase.json)
binds results to the selected Ubuntu tree. Require warnings-enabled
DRM/i915/shared-xe compilation, the four `drm_displayid_luminance` KUnit
cases, complete packages, the two RCU calls in the resulting image, and
NVIDIA compilation against the delivered headers. Results from the
superseded upstream tree do not qualify this candidate.

All selected checks passed. The actual packaged image equals the built
image and its extracted GNU build ID matches the inspected `vmlinux`.
Both IPv4 functions call `kvfree_call_rcu`. All five NVIDIA 615.71.09 modules
compile/link against the extracted header package with the expected
`7.3.0-nativehdr3` vermagic. External-module BTF generation was skipped
because normal delivered headers omit `vmlinux`; this is not a BTF pass.
The original unsigned build artifacts remain unchanged. For deployment,
a separate package was prepared with all 6,942 in-tree modules signed and
the kernel image signed using the existing enrolled image MOK. All module
signature trailers were checked; the image signature passed `sbverify`.
Ubuntu’s module verifier permits the platform keyring, which contains the
enrolled certificate. Private keys never entered the compiler environment.

## Installation and recovery

Install only the versioned image and kernel-header packages. The generated
`linux-libc-dev` package is not part of this kernel deployment. Keep the
current signed test kernel and a stock kernel available. Verify boot space,
the enrolled public certificate, image signature, module trust, NVIDIA
modules, initramfs and a recoverable boot entry before selecting the new
kernel. Signing material stays private and out of Git.

Installation and reboot use the coordinated window in
[operations](OPERATIONS.md). After boot, confirm the release and running
build ID, Ubuntu security controls, NVIDIA loading and HDR/VRR transitions.
An image on disk does not fix the kernel still running. No compositor or
display-library update is part of this rebase.


## Installed and running — October 29

After the owner authorized immediate installation and reboot, only the signed
versioned image and headers were installed. DKMS built and signed all five
NVIDIA modules using its existing enrolled module MOK. Both public MOK
certificates were already enrolled; no new enrollment prompt was needed.
The initramfs and GRUB configuration were generated and checked before a
one-time boot. The old custom and stock kernels were retained.

Postboot verification passed at 23:53 UTC:

- Running release: `7.3.0-nativehdr3`.
- Running GNU build ID: `f634b4b72a42b8d78f30aa786a3e8ab9494255a0`,
  identical to the inspected image with both deferred RCU frees.
- Secure Boot enabled; integrity lockdown active; perf level 4 and the
  AppArmor user-namespace restriction enabled.
- Intel i915 and NVIDIA modules loaded; NVIDIA 615.71.09 responds to
  `nvidia-smi`; the display manager is active.

The verified new kernel is now the persistent boot default. Recovery retains
`7.3.0-rc6-nativehdr2+` and stock `7.3.0-9-generic` with their initramfs files.
Host recovery files and signed packages remain private. These are boot,
security and driver checks; they do not establish new HDR/VRR transition,
resume or optical acceptance.
