# GNOME Shell popups and the unredirect lock

**State: patched packages installed on lab5 · December 22, 2026.** Shortly
after the new login the test window got variable refresh. The lock was held
again later in the same login, so these patches do not remove every cause.
Cinema's dropped frames at 60 fps came largely from its output format; see [10-bit pass-through output](PASS_THROUGH_10BIT.md).

## Fault

Some popups must show above an unredirected full-screen window, so GNOME
Shell's `BoxPointer` takes Mutter's compositor-wide "unredirect inhibited"
lock while one is up. Ubuntu's `51.0-2ubuntu3` takes it on `notify::visible`.
That property does not mean the popup is on screen, and property
notifications stop when an actor is destroyed, so the lock could stay held.
While it is held, variable refresh does not engage on any output, and only a
new login clears a leaked lock.

On lab5 a login running the stock package reported "unredirect inhibited" on
all 456 checks of a TV output, with `VRR_ENABLED` 0. Which popup held the
lock was not identified.

## Fix

[`ubuntu-gnome-shell-unredirect`](../patches/ubuntu-gnome-shell-unredirect/series)
backports two upstream GNOME Shell commits to `js/ui/boxpointer.js`, both
part of GNOME Shell 51.1, by Florian Müllner:

1. `e2f53842` takes the lock on `notify::mapped`.
2. `cf96728a` releases it on destroy.

The package is Ubuntu's `gnome-shell 51.0-2ubuntu3` as
`51.0-2ubuntu3+nativehdr1`, with binaries `gnome-shell` (amd64) and
`gnome-shell-common` (all). [`sources.json`](../sources.json) records the
source archives and the base and candidate trees.

## Build

In a clean `ubuntu:26.10` amd64 container: fetch the source with
`apt-get source gnome-shell=51.0-2ubuntu3`, add the two patches to
`debian/patches/series`, apply with `quilt push -a --fuzz=0`, set the version
with `dch`, and run `dpkg-buildpackage -b -us -uc`. GNOME's tests gave 22 OK
and 0 failures; none of them names `BoxPointer`. Compared with Ubuntu's
packages, only `boxpointer.js` differs among the shell's scripts, and linked
libraries and imports are unchanged. `gnome-shell-common` also carries 95
translation files that Ubuntu strips from its own build.
[Receipt](../evidence/gnome-shell-unredirect-20261222.json).

## Result on lab5

The install changed those two packages and removed none. It takes effect at
the next login. After that login:

- With the test window playing, the lock count was 0. TV frames accepted for
  variable refresh were 440, 440 and 439 of 459; the rest fell in window
  opening and closing. `VRR_ENABLED` was 1 in 3 of 4 samples per run.
- The test window's presentation gaps more than 4 ms off fell to 0.0%, 0.5% and 1.2%, from
  32.9%, 57.9%, 63.3% and 60.0% with the lock held. The lock release and the
  new login changed together.
- Cinema's player at 60 fps had all 594 frames accepted and `VRR_ENABLED` 1,
  but 66.3% of the compositor's frame-update gaps were still more than 4 ms
  off (72.6% before). mpv's
  trace log was on in both recordings. A later comparison ruled the log out:
  without it 42.1% and 45.9% of gaps were off, with 18 and 16 dropped frames.
  Variable refresh was off in that comparison. A 24 fps clip dropped none.
  About 59 updates per second at 4K suggests a throughput limit; that is not
  proven.

The test window's gaps come from Wayland presentation feedback. The player's are
compositor commit times, not display times, so the two are not comparable.

## The lock can still be held

About two and a half hours into the patched login, the lock count was 1 in all
seven recorded clips and variable refresh was off. It read 0 again about 20
minutes later. A separate headless shell showed one mechanism these patches do
not change: a notification pop-up that appears while the user is idle holds the
lock until there is keyboard or mouse input. A notification had appeared shortly
before those clips. That it held the lock is likely, not shown. Check
`VRR_ENABLED` in every measurement instead of assuming it.

## Keeping and dropping it

**An Ubuntu update can replace this package with one that lacks the fix.**
`51.0-2ubuntu3.2`, in `stonking-proposed` on December 22, sorts above
`+nativehdr1`, and the changelog seen for it does not mention either commit.
No `dpkg` hold is set on lab5.

The delivery manifest entry generates two preferences. The `rog-hdr` origin
pin covers only packages offered by that repository, and these are not
published there. The version preference written by
[`setup-apt.sh`](../packaging/ubuntu/setup-apt.sh) keeps an installed
`+nativehdr` build, but only on a machine where it has been run again with
this entry, and that has not been checked for `gnome-shell`. A preference
that holds the package also holds back Ubuntu's fixes to it; the source
monitor reports when Ubuntu moves past `51.0-2ubuntu3`.

Drop the component once Ubuntu ships GNOME Shell 51.1 or a package with both
commits: remove the manifest entry, regenerate the pin file, and install
Ubuntu's `gnome-shell` and `gnome-shell-common` together. To return to stock
earlier, install both `51.0-2ubuntu3` packages with `--allow-downgrades`,
then log out and in. That rollback was prepared on lab5 and has not been run.
