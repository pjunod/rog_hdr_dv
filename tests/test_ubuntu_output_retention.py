"""Offline output lifecycle regressions; no Docker, network or real packages.

Exercise the real rebuild and retention code with fake build, signed-feed
container and forge release boundaries. Fake records stay under ignored work/
for failure diagnosis, never in system temporary storage or public artifacts.
"""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging/ubuntu"
SPEC = importlib.util.spec_from_file_location("ubuntu_outputs", PACKAGING / "outputs.py")
assert SPEC is not None and SPEC.loader is not None
OUTPUTS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(OUTPUTS)


class UbuntuOutputRetentionTests(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "work/ubuntu-output-retention-tests"
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(prefix="case-", dir=scratch))
        self.here = self.root / "repo/packaging/ubuntu"
        self.here.mkdir(parents=True)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.work = self.root / "retained outputs"
        for name in ("rebuild.sh", "signed-feed.sh", "outputs.py", "REVISION", "managed.py"):
            shutil.copy2(PACKAGING / name, self.here / name)
        delivery = self.here.parent / "delivery"
        delivery.mkdir()
        for name in ("manifest.json", "delivery.py"):
            shutil.copy2(ROOT / "packaging/delivery" / name, delivery)
        shutil.copy2(ROOT / "sources.json", self.root / "repo/sources.json")
        origins = {entry["component"]: entry.get("source_origin", {})
                   for entry in json.loads((ROOT / "sources.json").read_text())["series"]}
        self.ldi_version = origins["ubuntu-libdisplay-info"]["version"]
        self.mutter_version = origins["ubuntu-mutter"]["version"]
        self.revision = (self.here / "REVISION").read_text().strip()
        self.write(self.root / "repo/scripts/check_repository.py", "# fake offline prerequisite\n")
        self.executable(self.bin / "docker", r'''#!/usr/bin/env python3
import os, sys
from pathlib import Path
args = sys.argv[1:]
if os.environ["FAIL_DISCOVERY"] == "yes":
    sys.exit(19)
script = args[-1]
if "managed.py discover" in script:
    print("libdisplay-info", os.environ["LDI_VERSION"], os.environ["LDI_STATE"])
    print("mutter", os.environ["MUTTER_VERSION"], os.environ["MUTTER_STATE"])
elif "download" in script:
    out = Path(next(a for a in args if a.endswith(":/with"))[:-len(":/with")])
    version = next(a for a in args if a.startswith("LDI="))[4:]
    for name in ("libdisplay-info3", "libdisplay-info-dev"):
        (out / f"{name}_{version}_amd64.deb").write_bytes(b"served dependency")
else:
    sys.exit("unexpected container")
''')
        self.executable(self.bin / "git", "#!/bin/sh\necho " + "c" * 40 + "\n")
        self.write(delivery / "forgejo-release.py", r'''import os, subprocess, sys
from pathlib import Path
args = sys.argv[1:]
assert args[:2] == ["--project", "rog_hdr_dv"]
log = Path(os.environ["RELEASE_LOG"])
if args[2] == "--state":
    if os.environ["RELEASED"] == "draft":
        sys.exit("forgejo-release: unfinished draft")
    print("released" if args[3] in os.environ["RELEASED"].split() else "absent")
else:
    assert args[2:4] == ["--attach", "c" * 40]
    stage = Path(args[4])
    if os.environ["FAIL_ATTACH"] == "yes":
        sys.exit(7)
    subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=stage, check=True, stdout=subprocess.DEVNULL)
    with log.open("a") as stream:
        stream.write(stage.name + " " + " ".join(sorted(p.name for p in stage.iterdir())) + "\n")
''')
        self.executable(self.bin / "dpkg-deb", r'''#!/usr/bin/env python3
import json, sys
from pathlib import Path
assert sys.argv[1] == "-f"
row = json.loads(Path(sys.argv[2]).read_text())
print("".join(f"{key}: {value}\n" for key, value in row.items()))
''')
        self.executable(self.here / "build.sh", r'''#!/usr/bin/env python3
import json
import hashlib
import os
import sys
from pathlib import Path
src, out = sys.argv[1:3]
out = Path(out)
arch = sys.argv[sys.argv.index("--arch") + 1]
ubuntu = sys.argv[sys.argv.index("--version") + 1]
version = ubuntu + "+nativehdr" + os.environ["REVISION"]
print("private full build diagnostic", flush=True)
(out / "partial").write_bytes(b"partial bytes")
if os.environ["FAIL_BUILD"] in ("yes", src):
    sys.exit(9)
(out / "partial").unlink()
for suffix in ("changes", "buildinfo"):
    (out / f"{src}_{version}_{arch}.{suffix}").write_bytes(b"fake " + suffix.encode())
import runpy
spec = runpy.run_path(os.environ["MANAGED_SCRIPT"])["families"]()[src]
for package_arch, names in spec["packages"].items():
    if package_arch != arch and not (arch == "amd64" and package_arch == "all"):
        continue
    for name in names:
        (out / f"{name}_{version}_{package_arch}.deb").write_text(json.dumps({
            "Package": name, "Source": src, "Version": version, "Architecture": package_arch}))
if os.environ.get("MISSING_BINARY") == "yes" and src == "libdisplay-info" and arch == "amd64":
    next(out.glob("libdisplay-info3_*.deb")).unlink()
if arch == "amd64":
    archive = f"{src}_{ubuntu}.orig.tar.xz"
    data = b"fake original source archive"
    (out / archive).write_bytes(data)
    (out / f"{src}_{version}.dsc").write_text(
        f"Source: {src}\nVersion: {version}\nChecksums-Sha256:\n {hashlib.sha256(data).hexdigest()} {len(data)} {archive}\n")
(out / f"{src}-{arch}-build.log").write_text("fake complete build log\n")
''')
        self.executable(self.here / "multiarch-same.sh", "#!/bin/sh\nexit 0\n")
        self.env = os.environ.copy()
        self.env.update(PATH=str(self.bin) + os.pathsep + self.env["PATH"],
                        MANAGED_SCRIPT=str(self.here / "managed.py"),
                        LDI_VERSION=self.ldi_version, MUTTER_VERSION=self.mutter_version,
                        REVISION=self.revision, LDI_STATE="absent", MUTTER_STATE="absent",
                        RELEASED="", RELEASE_LOG=str(self.root / "releases"),
                        FAIL_DISCOVERY="no", FAIL_BUILD="no", FAIL_ATTACH="no",
                        ROG_APT_REPOSITORY_URL="https://apt.invalid/", ROG_APT_READER_PASSWORD="reader",
                        ROG_APT_CA="certificate")

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def executable(self, path, text):
        self.write(path, text)
        path.chmod(0o755)

    def start(self, **env):
        return subprocess.Popen(["bash", str(self.here / "rebuild.sh"), str(self.work)],
                                env=dict(self.env, **env), text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def run_rebuild(self, expected=0, **env):
        process = self.start(**env)
        stdout, stderr = process.communicate(timeout=30)
        self.assertEqual(process.returncode, expected, stdout + stderr)
        return stdout, stderr

    def snapshot(self):
        return {p.relative_to(self.work).as_posix():
                (p.stat().st_mode, p.stat().st_mtime_ns,
                 hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None)
                for p in [self.work, *self.work.rglob("*")]}

    def old_outputs(self):
        self.write(self.work / "successful/original.dsc", "previous exact source\n")
        self.write(self.work / "failed/partial.log", "previous failure\n")
        self.write(self.work / "unknown", "caller-owned data\n")

    def releases(self):
        log = self.root / "releases"
        return [line.split() for line in log.read_text().splitlines()] if log.exists() else []

    def runs(self):
        return sorted(self.work.glob("run-*"))

    def test_authenticated_source_discovery_failure_propagates_before_mutation(self):
        self.old_outputs()
        before = self.snapshot()
        self.run_rebuild(expected=19, FAIL_DISCOVERY="yes")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.runs(), [])

    def test_published_noop_leaves_successful_partial_and_unknown_bytes_and_metadata(self):
        self.old_outputs()
        before = self.snapshot()
        stdout, _ = self.run_rebuild(LDI_STATE="served", MUTTER_STATE="served")
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn("retained build outputs:", stdout)
        self.assertEqual(self.runs(), [])

    def test_published_noop_does_not_create_output_root(self):
        self.run_rebuild(LDI_STATE="served", MUTTER_STATE="served")
        self.assertFalse(self.work.exists())

    def test_concurrent_runs_are_exclusive_and_do_not_mix_outputs(self):
        first, second = self.start(), self.start()
        for process in (first, second):
            stdout, stderr = process.communicate(timeout=30)
            self.assertEqual(process.returncode, 0, stdout + stderr)
        runs = self.runs()
        self.assertEqual(len(runs), 2)
        self.assertNotEqual(runs[0], runs[1])
        for run in runs:
            self.assertEqual(run.stat().st_mode & 0o777, 0o700)
            for name in ("libdisplay-info-amd64", "libdisplay-info-i386", "mutter-amd64"):
                OUTPUTS.verify(run / name, run / (name + ".manifest.json"))
            self.assertEqual(len(list(run.glob("with/*.deb"))), 2)

    def test_release_failure_preserves_completed_original_records(self):
        self.old_outputs()
        before = {p: p.read_bytes() for p in self.work.rglob("*") if p.is_file()}
        stdout, stderr = self.run_rebuild(expected=7, FAIL_ATTACH="yes")
        self.assertNotIn("private full build diagnostic", stdout + stderr)
        self.assertEqual(len(self.runs()), 1)
        run = self.runs()[0]
        for arch in ("amd64", "i386"):
            out = run / ("libdisplay-info-" + arch)
            OUTPUTS.verify(out, out.with_suffix(".manifest.json"))
            self.assertEqual(len(list(out.glob("*.buildinfo"))), 1)
            self.assertEqual(len(list(out.glob("*.changes"))), 1)
            self.assertIn("private full build diagnostic", (out / "invocation.log").read_text())
        amd64 = run / "libdisplay-info-amd64"
        self.assertEqual(len(list(amd64.glob("*.dsc"))), 1)
        self.assertEqual(len(list(amd64.glob("*.orig.tar.xz"))), 1)
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)

    def test_incomplete_local_family_is_never_released(self):
        _, stderr = self.run_rebuild(expected=1, MISSING_BINARY="yes")
        self.assertIn("incomplete family", stderr)
        self.assertFalse((self.runs()[0] / "mutter-amd64").exists())
        self.assertEqual(self.releases(), [])

    def test_both_families_are_released_last_dependency_first(self):
        self.run_rebuild()
        self.assertEqual([line[0] for line in self.releases()], ["release-libdisplay-info", "release-mutter"])
        version = f"{self.ldi_version}+nativehdr{self.revision}"
        self.assertEqual(set(self.releases()[0][1:]), {"SHA256SUMS"} | {
            f"{name}_{version}_{arch}.deb" for arch in ("amd64", "i386")
            for name in ("libdisplay-info3", "libdisplay-info-dev", "libdisplay-info-bin")})

    def test_a_failed_mutter_build_releases_nothing(self):
        # Intake accepts only successful runs, so a lone release would be stuck.
        self.run_rebuild(expected=1, FAIL_BUILD="mutter")
        self.assertTrue((self.runs()[0] / "release-libdisplay-info").is_dir())
        self.assertEqual(self.releases(), [])

    def test_mutter_alone_builds_against_the_served_libdisplay_info(self):
        self.run_rebuild(LDI_STATE="served")
        (run,) = self.runs()
        self.assertEqual({p.read_bytes() for p in run.glob("with/*.deb")}, {b"served dependency"})
        self.assertEqual([line[0] for line in self.releases()], ["release-mutter"])

    def test_released_versions_are_not_built_again(self):
        ldi, mutter = (f"{v}+nativehdr{self.revision}" for v in (self.ldi_version, self.mutter_version))
        self.run_rebuild(RELEASED=f"{ldi} {mutter}")
        self.assertFalse(self.work.exists())
        _, stderr = self.run_rebuild(expected=1, RELEASED=ldi)
        self.assertIn("released but not served yet", stderr)
        self.assertFalse(self.work.exists())
        self.run_rebuild(expected=1, RELEASED="draft")
        self.assertFalse(self.work.exists())
        self.assertEqual(self.releases(), [])

    def test_build_failure_preserves_partial_output_and_diagnostics(self):
        self.run_rebuild(expected=1, FAIL_BUILD="yes")
        out = self.runs()[0] / "libdisplay-info-amd64"
        self.assertEqual((out / "partial").read_bytes(), b"partial bytes")
        self.assertIn("private full build diagnostic", (out / "invocation.log").read_text())
        self.assertFalse(out.with_suffix(".manifest.json").exists())
        self.run_rebuild(LDI_STATE="served", MUTTER_STATE="served")
        self.assertEqual((out / "partial").read_bytes(), b"partial bytes")

    def test_manifest_detects_changed_missing_and_additional_bytes(self):
        out = self.root / "build"
        self.write(out / "source.dsc", "original source\n")
        self.write(out / "nested/source.tar.xz", "original archive\n")
        manifest = self.root / "build.manifest.json"
        OUTPUTS.seal(out, manifest, "mutter", "2.0-1", "2.0-1+nativehdr13", "amd64")
        record = json.loads(manifest.read_text())
        self.assertEqual((record["source"], record["version"], record["architecture"]),
                         ("mutter", "2.0-1+nativehdr13", "amd64"))
        original = (out / "source.dsc").read_bytes()
        (out / "source.dsc").write_bytes(b"different source\n")
        with self.assertRaises(ValueError):
            OUTPUTS.verify(out, manifest)
        (out / "source.dsc").write_bytes(original)
        (out / "nested/source.tar.xz").unlink()
        with self.assertRaises(ValueError):
            OUTPUTS.verify(out, manifest)
        self.write(out / "nested/source.tar.xz", "original archive\n")
        self.write(out / "extra", "unexpected bytes\n")
        with self.assertRaises(ValueError):
            OUTPUTS.verify(out, manifest)
        (out / "extra").unlink()
        OUTPUTS.verify(out, manifest)
        with self.assertRaises(FileExistsError):
            OUTPUTS.seal(out, manifest, "mutter", "2.0-1", "2.0-1+nativehdr13", "amd64")

    def test_manifest_rejects_symlink_outputs(self):
        out = self.root / "build"
        out.mkdir()
        (out / "external").symlink_to(self.here, target_is_directory=True)
        with self.assertRaises(ValueError):
            OUTPUTS.inventory(out)


if __name__ == "__main__":
    unittest.main()
