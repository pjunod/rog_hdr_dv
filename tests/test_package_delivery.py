"""Manifest, pins and publisher for the rog-hdr APT repository.

The publisher runs against tests/delivery_fakes.py: a local ssh and an aptly
double whose state lives in a scratch directory. No test contacts a host.
"""

import base64
import copy
import datetime
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

REPOSITORY = Path(__file__).resolve().parents[1]
DELIVERY = REPOSITORY / "packaging" / "delivery"
FAKES = Path(__file__).resolve().parent / "delivery_fakes.py"
sys.path.insert(0, str(DELIVERY))
import auto_publish  # noqa: E402
import delivery  # noqa: E402
import publish  # noqa: E402


def tar_bytes(members, compression="gz"):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=f"w:{compression}") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size, info.mtime = len(data), 0
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def ar_member(name, data):
    header = f"{name:<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n".encode()
    return header + data + (b"\n" if len(data) & 1 else b"")


def make_deb(directory, name, version, arch, source=None, depends=None, multiarch=None,
             files=None, compression="gz", extra_control="", members=None):
    control = [f"Package: {name}", f"Version: {version}", f"Architecture: {arch}",
               "Maintainer: Test <test@invalid>", "Description: test package", " Long text."]
    if source:
        control.insert(1, f"Source: {source}")
    if depends:
        control.append(f"Depends: {depends}")
    if multiarch:
        control.append(f"Multi-Arch: {multiarch}")
    files = files if files is not None else {f"./usr/share/doc/{name}/copyright": b"text\n"}
    body = (b"!<arch>\n" + ar_member("debian-binary", b"2.0\n")
            + ar_member(f"control.tar.{compression}", tar_bytes({"./control": ("\n".join(control) + "\n" + extra_control).encode(), **(members or {})}, compression))
            + ar_member(f"data.tar.{compression}", tar_bytes(files, compression)))
    path = Path(directory) / f"{name}_{version.split(':')[-1]}_{arch}.deb"
    path.write_bytes(body)
    return path


class ReleaseIntakeTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("fetch_release", DELIVERY / "forgejo-release.py")
        self.fetch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.fetch)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.output = root / "received"
        self.package = make_deb(root, "plurx-player", "0.5.8-1", "amd64")
        self.server = "https://forge.example.invalid"
        self.tag = "plurx-player-deb-0.5.8-1"
        self.receipt = "0" * 40
        api = f"{self.server}/api/v1/repos/noirr/plurx"
        download_path = f"{self.server}/noirr/plurx/releases/download/{self.tag}"
        self.asset = f"{download_path}/{self.package.name}"
        self.checksums = f"{download_path}/SHA256SUMS"
        self.release_url = f"{api}/releases/tags/{self.tag}"
        self.tag_url = f"{api}/tags/{self.tag}"
        self.requested = []
        self.routes = {
            self.release_url: json.dumps({
                "draft": False, "tag_name": self.tag, "body": f"Source commit `{self.receipt}`.",
                "assets": [
                    {"name": self.package.name, "type": "attachment"},
                    {"name": "SHA256SUMS", "type": "attachment"},
                ],
            }).encode(),
            self.tag_url: json.dumps({"commit": {"sha": self.receipt}}).encode(),
            self.checksums: f"{publish.sha256(self.package)}  {self.package.name}\n".encode(),
            self.asset: self.package.read_bytes(),
        }

    def response(self, request, timeout):
        self.assertEqual(request.get_header("Authorization"), "token local-fixture")
        self.requested.append(request.full_url)
        return io.BytesIO(self.routes[request.full_url])

    def retrieve(self):
        with patch.object(self.fetch, "build_opener") as opener:
            opener.return_value.open.side_effect = self.response
            self.fetch.retrieve(delivery.load_manifest(), "plurx", self.tag, self.output,
                                self.server, "local-fixture")

    def publish_with(self, *approval):
        args = ["forgejo-release.py", "--project", "plurx", "--publish",
                *approval, self.tag, str(self.output)]
        with patch.object(sys, "argv", args), patch.object(self.fetch, "build_opener") as opener:
            opener.return_value.open.side_effect = self.response
            with patch.dict(os.environ, ROG_APT_FORGEJO_URL=self.server, ROG_APT_FORGEJO_TOKEN="local-fixture",
                            ROG_APT_HOST="aptly@example.invalid"):
                self.fetch.main()

    def test_release_preserves_verified_bytes_and_commit(self):
        self.retrieve()
        self.assertEqual((self.output / self.package.name).read_bytes(), self.package.read_bytes())
        receipt = json.loads((self.output / "release.json").read_text())
        self.assertEqual(receipt["source_commit"], self.receipt)

    def test_failed_checksum_keeps_output_absent(self):
        self.routes[self.asset] = b"changed bytes"
        with self.assertRaisesRegex(ValueError, "differs from the released digest"):
            self.retrieve()
        self.assertFalse(self.output.exists())

    def test_link_asset_is_rejected_before_request(self):
        release = json.loads(self.routes[self.release_url])
        release["assets"][0]["type"] = "external"
        self.routes[self.release_url] = json.dumps(release).encode()
        with self.assertRaisesRegex(ValueError, "not an uploaded Forgejo asset"):
            self.retrieve()
        self.assertFalse(self.output.exists())


    def test_publisher_refuses_modified_fetched_bytes(self):
        self.retrieve()
        package = self.output / self.package.name
        package.write_bytes(b"changed after receipt")
        with self.assertRaisesRegex(ValueError, "differ from the verified release receipt"):
            publish.verify_release_receipt(self.output, [package], delivery.load_manifest(), "plurx", required=True)

    def test_publish_uses_the_approved_receipt_and_existing_publisher(self):
        checksums_digest = hashlib.sha256(self.routes[self.checksums]).hexdigest()
        with patch.object(publish, "publish") as switch:
            self.publish_with("--expected-commit", self.receipt, "--expected-checksums-sha256", checksums_digest)
        switch.assert_called_once()
        _, project, debs, remote = switch.call_args.args
        self.assertEqual(project, "plurx")
        self.assertEqual([deb.path for deb in debs], [self.output / self.package.name])
        self.assertEqual(remote.host, "aptly@example.invalid")
        self.assertEqual(switch.call_args.kwargs["release_hashes"],
                         {self.package.name: publish.sha256(self.package)})
        receipt = json.loads((self.output / "release.json").read_text())
        self.assertEqual(receipt["checksums_sha256"], checksums_digest)

    def test_publish_requires_both_pins_and_rejects_mismatches_before_archives(self):
        checksums_digest = hashlib.sha256(self.routes[self.checksums]).hexdigest()
        cases = [
            (["--expected-commit", self.receipt], "2", []),
            (["--expected-commit", "a" * 40, "--expected-checksums-sha256", checksums_digest],
             "does not match the approved source commit", [self.release_url, self.tag_url]),
            (["--expected-commit", self.receipt, "--expected-checksums-sha256", "0" * 64],
             "does not match the approved digest", [self.release_url, self.tag_url, self.checksums]),
        ]
        for approval, reason, requested in cases:
            with self.subTest(reason=reason), patch.object(publish, "publish") as switch:
                self.requested.clear()
                with self.assertRaisesRegex(SystemExit, reason):
                    self.publish_with(*approval)
                switch.assert_not_called()
                self.assertFalse(self.output.exists())
                self.assertEqual(self.requested, requested)


    def test_attach_publishes_only_after_the_package_and_checksum_upload(self):
        commit = "a" * 40
        checksums = self.package.parent / "SHA256SUMS"
        checksums.write_text(f"{publish.sha256(self.package)}  {self.package.name}\n")
        calls = []
        api = f"{self.server}/api/v1/repos/noirr/plurx"
        uploads = []
        draft = True

        def response(request, timeout):
            nonlocal draft
            self.assertEqual(request.get_header("Authorization"), "token local-fixture")
            url, method = request.full_url, request.get_method()
            calls.append((method, url))
            if url == api:
                return io.BytesIO(b'{"private":true}')
            if url == f"{api}/tags/{self.tag}":
                if draft:
                    raise HTTPError(url, 404, "not published", {}, io.BytesIO())
                return io.BytesIO(json.dumps({"commit": {"sha": commit}}).encode())
            if url == self.release_url:
                raise HTTPError(url, 404, "no release", {}, io.BytesIO())
            if url == f"{api}/releases" and method == "POST":
                request_body = json.loads(request.data)
                self.assertEqual(request_body["target_commitish"], commit)
                self.assertTrue(request_body["draft"])
                return io.BytesIO(json.dumps({"id": 1, "assets": [], **request_body}).encode())
            if url.startswith(f"{api}/releases/1/assets?name=") and method == "POST":
                uploads.append(url.rsplit("=", 1)[-1])
                return io.BytesIO()
            if url == f"{api}/releases/1" and method == "PATCH":
                self.assertEqual(uploads, [self.package.name, "SHA256SUMS"])
                self.assertEqual(json.loads(request.data), {"draft": False})
                draft = False
                return io.BytesIO()
            self.fail(f"Unexpected fixture request {method} {url}")

        with patch.dict(os.environ, FORGEJO_SHA=commit, FORGEJO_REPOSITORY="noirr/plurx"):
            with patch.object(self.fetch, "build_opener") as opener:
                opener.return_value.open.side_effect = response
                self.fetch.attach(delivery.load_manifest(), "plurx", self.package.parent, commit,
                                  self.server, "local-fixture")
        self.assertFalse(draft)
        self.assertEqual(calls[-1], ("GET", f"{api}/tags/{self.tag}"))


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest = delivery.load_manifest()

    def test_checked_in_manifest_is_valid(self):
        self.assertEqual(delivery.validate(self.manifest, root=REPOSITORY), [])

    def test_binaries_are_unique(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["packages"][1]["binaries"].append(manifest["packages"][0]["binaries"][0])
        self.assertTrue(any("more than one source" in e for e in delivery.validate(manifest)))

    def test_unconfirmed_name_cannot_also_be_published(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["unconfirmed"].append({"binaries": ["pending-tool"], "reason": "source unknown in fixture"})
        manifest["packages"][0]["binaries"].append("pending-tool")
        self.assertTrue(any("both published and unconfirmed" in e for e in delivery.validate(manifest)))

    def test_schema_rejects_unknown_class_and_missing_series(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["packages"][0]["class"] = "vendored"
        built = next(e for e in manifest["packages"] if e["class"] == "built" and e["source"] != manifest["packages"][0]["source"])
        del built["series"]
        errors = delivery.validate(manifest)
        self.assertTrue(any("class must be" in e for e in errors))
        self.assertTrue(any("needs a series" in e for e in errors))

    def test_kernels_are_imported_without_shadowing(self):
        kernels = [e for e in self.manifest["packages"] if e.get("kernel")]
        self.assertTrue(kernels)
        for entry in kernels:
            self.assertEqual(entry["class"], "imported")
            self.assertFalse(any(n in ("linux-image-generic", "linux-generic") for n in entry["binaries"]))

    def test_vendor_and_stock_packages_are_not_published(self):
        index = delivery.binary_index(self.manifest)
        for name in ("google-chrome-stable", "steam-launcher", "mullvad-vpn", "mainline", "libbz2-1.0",
                     "nvidia-container-toolkit"):
            self.assertNotIn(name, index)

    def test_pins_are_deterministic_and_match_checked_in(self):
        first = delivery.generate_pins(self.manifest)
        shuffled = copy.deepcopy(self.manifest)
        shuffled["packages"].reverse()
        for entry in shuffled["packages"]:
            entry["binaries"].reverse()
        self.assertEqual(first, delivery.generate_pins(shuffled))
        self.assertEqual(first, delivery.PIN_FILE.read_text(encoding="utf-8"))

    def test_pin_priorities(self):
        pins = delivery.generate_pins(self.manifest)
        stanzas = [dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith("#"))
                   for block in pins.split("\n\n") if "Pin-Priority" in block]
        by_priority = {s["Pin-Priority"]: s["Package"].split() for s in stanzas}
        self.assertIn("mutter:amd64", by_priority["1001"])
        self.assertIn("mutter-common:any", by_priority["1001"])
        self.assertIn("libdisplay-info3:i386", by_priority["1001"])
        self.assertLessEqual({"network-manager:amd64", "network-manager-tui:amd64",
                              "libnm0:amd64", "libnm0:i386"}, set(by_priority["1001"]))
        self.assertNotIn("libavfilter11:i386", by_priority["1001"])
        asus_tools = {"asus-rog-battery:any", "asus-rog-fwupd-refresh:any", "asus-rog-tools:any"}
        self.assertLessEqual(asus_tools, set(by_priority["500"]))
        self.assertTrue(asus_tools.isdisjoint(by_priority["1001"]))
        self.assertIn("plurx-player:amd64", by_priority["500"])
        self.assertIn("linux-image-7.3.0-nativehdr3:amd64", by_priority["500"])
        self.assertEqual(by_priority["-1"], ["*"])
        self.assertTrue(all(s["Pin"] == "release o=rog-hdr" for s in stanzas))

    def test_config_package_carries_no_credential_and_runs_no_apt(self):
        package = DELIVERY / "rog-apt-config"
        debian = package / "debian"
        for script in ("preinst", "postinst", "prerm", "postrm"):
            self.assertFalse((debian / script).exists(), script)
        sources = (debian / "rog-hdr.sources.in").read_text()
        fingerprint = self.manifest["repository"]["signing_key"]
        self.assertIn(f"Signed-By: /usr/share/keyrings/rog-hdr-archive-keyring.asc {fingerprint}\n", sources)
        self.assertIn("URIs: @REPOSITORY_URL@", sources)
        self.assertNotIn("http:", sources)
        self.assertNotIn("https:", sources)
        self.assertEqual((debian / "signing-key-fingerprint").read_text().strip(),
                         self.manifest["repository"]["signing_key"])


    def test_config_source_uses_a_supplied_endpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            debian = DELIVERY / "rog-apt-config" / "debian"
            for name in ("render-source.py", "rog-hdr.sources.in"):
                (root / name).write_bytes((debian / name).read_bytes())
            script = [sys.executable, str(root / "render-source.py")]
            env = dict(os.environ, ROG_APT_REPOSITORY_URL="https://apt.example.invalid/rog")
            subprocess.run(script, env=env, check=True)
            self.assertIn("URIs: https://apt.example.invalid/rog/\n", (root / "rog-hdr.sources").read_text())
            for invalid in ("", "https://user:pw@apt.example.invalid", "https://apt.example.invalid\nEnabled: no"):
                with self.subTest(uri=invalid):
                    env["ROG_APT_REPOSITORY_URL"] = invalid
                    result = subprocess.run(script, env=env, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)


class OpenPGPTests(unittest.TestCase):
    def test_fingerprint_of_a_v4_key_packet(self):
        body = bytes([4]) + (0).to_bytes(4, "big") + bytes([22]) + b"\x09+\x06\x01\x04\x01\xdaG\x0f\x01" + b"\x01\x07" + b"@" + bytes(32)
        packet = bytes([0x99]) + len(body).to_bytes(2, "big") + body  # old-format tag 6, two-byte length
        armored = ("-----BEGIN PGP PUBLIC KEY BLOCK-----\n\n"
                   + base64.b64encode(packet).decode() + "\n=AAAA\n-----END PGP PUBLIC KEY BLOCK-----\n")
        expected = hashlib.sha1(b"\x99" + len(body).to_bytes(2, "big") + body).hexdigest().upper()
        self.assertEqual(delivery.openpgp_fingerprint(armored), expected)


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.dir = Path(self.temporary.name)
        self.manifest = delivery.load_manifest()

    def check(self, paths, project="rog_hdr_dv", allow=False):
        return publish.verify(self.manifest, project, [delivery.Deb(p) for p in paths], allow)

    def libdisplay(self, version="0.3.0-1+nativehdr18", i386_files=None, compression="gz"):
        shared = {"./usr/share/doc/libdisplay-info3/copyright": b"same\n"}
        pair = [make_deb(self.dir, "libdisplay-info3", version, "amd64", "libdisplay-info", multiarch="same",
                         files=dict(shared, **{"./usr/lib/x86_64-linux-gnu/libdisplay-info.so.3": b"64"}),
                         compression=compression),
                make_deb(self.dir, "libdisplay-info3", version, "i386", "libdisplay-info", multiarch="same",
                         files=i386_files or dict(shared, **{"./usr/lib/i386-linux-gnu/libdisplay-info.so.3": b"32"}),
                         compression=compression)]
        return pair + [make_deb(self.dir, name, version, arch, "libdisplay-info")
                       for name in ("libdisplay-info-bin", "libdisplay-info-dev")
                       for arch in ("amd64", "i386")]

    def test_complete_identical_pair_passes(self):
        errors, _ = self.check(self.libdisplay())
        self.assertEqual(errors, [])

    def test_xz_and_zstd_members_are_read(self):
        self.assertEqual(self.check(self.libdisplay(compression="xz"))[0], [])
        if sys.version_info >= (3, 14):
            other = Path(self.temporary.name) / "zst"
            other.mkdir()
            self.dir = other
            self.assertEqual(self.check(self.libdisplay(compression="zst"))[0], [])

    def test_ambiguous_control_data_is_rejected(self):
        cases = {
            "second stanza": {"extra_control": "\nPackage: mutter\n"},
            "field in another case": {"extra_control": "package: mutter\n"},
            "second member": {"members": {"control": b"Package: mutter\n"}},
        }
        with tempfile.TemporaryDirectory() as directory:
            for name, crafted in cases.items():
                with self.subTest(name), self.assertRaises(delivery.DebError):
                    delivery.Deb(make_deb(directory, "plurx-player", "1-1", "amd64", **crafted))
            decoy = make_deb(directory, "plurx-player", "1-1", "amd64",
                             members={"../control": b"Package: mutter\n", ".control": b"Package: mutter\n"})
            self.assertEqual(delivery.Deb(decoy).name, "plurx-player")
            damaged = Path(directory) / "damaged.deb"
            damaged.write_bytes(b"!<arch>\n" + ar_member("control.tar.gz", b"garbage"))
            with self.assertRaises(delivery.DebError):
                delivery.Deb(damaged)

    def test_incomplete_pair_is_rejected(self):
        errors, _ = self.check(self.libdisplay()[:1])
        self.assertTrue(any("pair is incomplete, missing i386" in e for e in errors), errors)

    def test_differing_shared_file_is_rejected(self):
        files = {"./usr/share/doc/libdisplay-info3/copyright": b"different\n"}
        errors, _ = self.check(self.libdisplay(i386_files=files))
        self.assertTrue(any("copyright differs between amd64 and i386" in e for e in errors), errors)

    def test_unlisted_unconfirmed_wrong_project_arch_and_source(self):
        self.manifest["unconfirmed"].append({"binaries": ["pending-tool"], "reason": "source unknown in fixture"})
        paths = [make_deb(self.dir, "unknown-tool", "1", "amd64"),
                 make_deb(self.dir, "pending-tool", "1", "all"),
                 make_deb(self.dir, "plurx-player", "0.5.7-1", "amd64"),
                 make_deb(self.dir, "mutter", "51.0-1ubuntu3+nativehdr18", "i386"),
                 make_deb(self.dir, "libdovi3", "3.3.2-3+rogdv2", "amd64", source="other-source")]
        errors, _ = self.check(paths)
        text = "\n".join(errors)
        self.assertIn("unknown-tool is not published (not in the manifest)", text)
        self.assertIn("pending-tool is not published (unconfirmed:", text)
        self.assertIn("plurx-player belongs to project plurx, not rog_hdr_dv", text)
        self.assertIn("architecture i386 is not listed for mutter", text)
        self.assertIn("Source other-source is not the manifest's rust-dolby-vision", text)

    def test_source_architectures_do_not_extend_sibling_binaries(self):
        paths = [make_deb(self.dir, "mutter-common", "1", "amd64", "mutter"),
                 make_deb(self.dir, "libavformat62", "1", "i386", "ffmpeg"),
                 make_deb(self.dir, "mutter-common-bin", "1", "amd64", "mutter"),
                 make_deb(self.dir, "libgtk-4-common", "1", "all", "gtk4")]
        errors, _ = self.check(paths)
        self.assertGreaterEqual(len(errors), 2, errors)
        self.assertIn("binary mutter-common", errors[0])
        self.assertIn("binary libavformat62", errors[1])

    def test_network_manager_requires_matching_daemon_tui_and_both_library_architectures(self):
        version = "1.58.1-1ubuntu3+rogsleep1"
        daemon = make_deb(self.dir, "network-manager", version, "amd64")
        tui = make_deb(self.dir, "network-manager-tui", version, "amd64", "network-manager")
        libraries = [make_deb(self.dir, "libnm0", version, arch, "network-manager", multiarch="same")
                     for arch in ("amd64", "i386")]
        self.assertIn("incomplete source release", "\n".join(self.check([daemon])[0]))
        self.assertEqual(self.check([daemon, tui, *libraries])[0], [])
        wrong_tui = make_deb(self.dir, "network-manager-tui", version + ".1", "amd64", "network-manager")
        self.assertIn("source release has mixed versions", "\n".join(
            self.check([daemon, wrong_tui, *libraries])[0]))

    def test_asus_baseline_requires_all_three_architecture_independent_binaries(self):
        project = "asus-rog"
        tools = [make_deb(self.dir, name, "0.2.0", "all", source=project)
                 for name in ("asus-rog-battery", "asus-rog-fwupd-refresh", "asus-rog-tools")]
        self.assertEqual(self.check(tools, project=project)[0], [])
        missing = self.check(tools[:-1], project=project)[0]
        self.assertIn("asus-rog: incomplete source release, missing asus-rog-tools:all", missing)
        other = make_deb(self.dir, "asus-rog-tools", "0.2.1", "all", source=project)
        self.assertIn("asus-rog: source release has mixed versions", self.check([*tools[:-1], other], project=project)[0])

    def test_unknown_project_is_rejected(self):
        errors, _ = self.check([make_deb(self.dir, "plurx-player", "1", "amd64")], project="someone")
        self.assertIn("unknown project", errors[0])

    def test_duplicate_name_and_architecture(self):
        paths = [make_deb(self.dir, "libdovi3", "3.3.2-3+rogdv2", "amd64", "rust-dolby-vision"),
                 make_deb(self.dir, "libdovi3", "3.3.2-3+rogdv3", "amd64", "rust-dolby-vision")]
        errors, _ = self.check(paths)
        self.assertTrue(any("is also in" in e for e in errors), errors)

    def test_exact_dependency_on_another_source(self):
        built = make_deb(self.dir, "mutter", "51.0-1ubuntu3+nativehdr18", "amd64",
                         depends="libmutter-51-0 (= 51.0-1ubuntu3+nativehdr18), libdisplay-info3 (= 0.3.0-1+nativehdr18)")
        imported = make_deb(self.dir, "showtime", "50.0-2+rogdv5.16", "all",
                            depends="python3-gi, libgtk-4-1 (= 4.24.1+ds-1+rogdv6) | foo, rog-dv-hevc-runtime (= 2)")
        errors, notes = self.check([built, imported])
        self.assertEqual(len(errors), 3, errors)
        self.assertTrue(any("mutter" in e and "libdisplay-info" in e for e in errors))
        errors, notes = self.check([built, imported], allow=True)
        self.assertEqual(len(errors), 2, errors)
        self.assertIn("libdisplay-info3", errors[1])
        self.assertTrue(any("libgtk-4-1" in n and "accepted for the baseline" in n for n in notes))
        self.assertTrue(any("rog-dv-hevc-runtime" in n and "unlisted" in n for n in notes))
        self.assertFalse(any("Depends libmutter-51-0" in error for error in errors))


class ReleaseReplayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.manifest = delivery.load_manifest()
        self.deb = delivery.Deb(make_deb(self.directory, "plurx-player", "1:0.5.7-1", "amd64"))
        self.remote = Mock(dry_run=False)
        self.state = (f"Packages:\n plurx-player_{self.deb.version}_amd64\n")
        self.checksum = publish.sha256(self.deb.path)
        self.receipt_hashes = {self.deb.path.name: self.checksum}

        def aptly(*args):
            if args[:2] == ("publish", "show"):
                return "Sources:\n  main: active [snapshot]\n"
            if args[:2] == ("repo", "show"):
                return self.state
            if args[:2] == ("snapshot", "search"):
                return self.checksum
            return ""

        self.remote.aptly.side_effect = aptly

    def publish(self):
        return publish.publish(self.manifest, "plurx", [self.deb], self.remote,
                               release_hashes=self.receipt_hashes)

    def assert_no_switch(self):
        self.assertFalse(any(call.args[:2] == ("publish", "switch")
                             for call in self.remote.aptly.call_args_list))
        self.remote.run.assert_called_with(["rmdir", publish.LOCK])

    def test_exact_replay_does_not_create_another_snapshot(self):
        self.assertEqual(self.publish(), "active")
        self.assert_no_switch()
        self.remote.upload.assert_not_called()

    def test_same_version_changed_bytes_or_unavailable_digest_are_rejected(self):
        for checksum in ("0" * 64, "", "a" * 64 + " " + "b" * 64):
            with self.subTest(checksum=checksum):
                self.checksum = checksum
                with self.assertRaisesRegex(RuntimeError, "published bytes|published hash"):
                    self.publish()
        self.assert_no_switch()
        self.remote.upload.assert_not_called()

    def test_stale_version_cannot_reach_upload_or_switch(self):
        self.state = "Packages:\n plurx-player_2:0.5.1-1_amd64\n"
        self.remote.run.return_value = "1\n"
        with self.assertRaisesRegex(RuntimeError, "is not newer"):
            self.publish()
        comparison = self.remote.run.call_args_list[1].args[0]
        self.assertEqual(comparison[-2:], ["1:0.5.7-1", "2:0.5.1-1"])
        self.assert_no_switch()
        self.remote.upload.assert_not_called()

    def test_staging_compares_upload_with_the_original_receipt_digest(self):
        self.deb.path.write_bytes(self.deb.path.read_bytes() + b"replacement")
        uploaded_hash = publish.sha256(self.deb.path)
        remote_path = f"staging/{self.deb.path.name}"
        self.remote.run.side_effect = ["staging", f"{uploaded_hash}  {remote_path}\n", ""]
        with self.assertRaisesRegex(RuntimeError, "does not match its expected hash"):
            publish.prepare_snapshot(self.remote, "repo", "snapshot", [self.deb], {},
                                     self.receipt_hashes)
        self.remote.aptly.assert_not_called()

    def test_newer_release_reaches_snapshot_preparation(self):
        self.state = "Packages:\n plurx-player_0.5.8-1_amd64\n"
        self.remote.run.return_value = "0\n"
        with patch.object(publish, "prepare_snapshot") as prepare:
            self.assertNotEqual(self.publish(), "active")
        prepare.assert_called_once()


class AutomaticIntakeTests(unittest.TestCase):
    """The rules a release must meet before the intake account fetches it."""

    COMMIT = "a" * 40
    HEAD = "b" * 40
    CHECK = "main fast lane / Main promotion gate (pull_request)"

    def setUp(self):
        self.manifest = delivery.load_manifest()
        self.channel = self.manifest["release_channels"]["plurx"]
        self.release = self.make_release("0.5.18-1", "plurx-player")
        self.answers = {
            "/tags/plurx-player-deb-0.5.18-1": {"commit": {"sha": self.COMMIT}},
            f"/commits/{self.COMMIT}/pull": {
                "number": 7, "merged": True, "merge_commit_sha": self.COMMIT, "head": {"sha": self.HEAD},
                "base": {"ref": "main", "repo": {"full_name": "noirr/plurx"}}},
            f"/compare/main...{self.COMMIT}": {"total_commits": 0},
            f"/commits/{self.HEAD}/status": {"statuses": [{"context": self.CHECK, "status": "success"}]},
            f"/actions/runs?head_sha={self.COMMIT}&limit=50": {"workflow_runs": [{
                "id": 9, "workflow_id": "linux-player-apt.yml", "commit_sha": self.COMMIT, "prettyref": "main",
                "is_fork_pull_request": False, "status": "success",
                "started": "2026-12-22T12:00:00Z", "stopped": "2026-12-22T13:00:00Z"}]},
        }
        self.pull = self.answers[f"/commits/{self.COMMIT}/pull"]
        self.run_record = self.answers[f"/actions/runs?head_sha={self.COMMIT}&limit=50"]["workflow_runs"][0]

    @staticmethod
    def make_release(version, *binaries, created="2026-12-22T12:59:00Z", draft=False):
        names = [f"{name}_{version}_amd64.deb" for name in binaries] + ["SHA256SUMS"]
        return {"tag_name": f"plurx-player-deb-{version}", "draft": draft, "created_at": created,
                "assets": [{"name": name, "created_at": created} for name in names]}

    def check(self):
        return auto_publish.check_origin(self.answers.__getitem__, self.channel, "plurx-player", self.release)

    def test_merged_and_tested_build_is_accepted(self):
        self.assertEqual(self.check(), {"source_commit": self.COMMIT, "pull_request": 7, "run": 9})

    def test_each_origin_rule_refuses(self):
        cases = [
            ("not merged", lambda: self.pull.update(merged=False), "not built from a pull request"),
            ("other commit", lambda: self.pull.update(merge_commit_sha="c" * 40), "not built from a pull request"),
            ("other branch", lambda: self.pull["base"].update(ref="release"), "not built from a pull request"),
            ("no pull request", lambda: self.pull.clear(), "not built from a pull request"),
            ("left main", lambda: self.answers[f"/compare/main...{self.COMMIT}"].update(total_commits=1), "not on main"),
            ("gate failed", lambda: self.answers[f"/commits/{self.HEAD}/status"]["statuses"][0].update(
                status="failure"), "did not pass"),
            ("gate absent", lambda: self.answers[f"/commits/{self.HEAD}/status"].update(statuses=None), "did not pass"),
            ("build failed", lambda: self.run_record.update(status="failure"), "no successful"),
            ("other workflow", lambda: self.run_record.update(workflow_id="ci.yml"), "no successful"),
            ("other ref", lambda: self.run_record.update(prettyref="topic"), "no successful"),
            ("file replaced by hand", lambda: self.release["assets"][0].update(
                created_at="2026-12-22T15:00:00Z"), "uploaded these files"),
        ]
        for name, change, reason in cases:
            with self.subTest(name):
                self.setUp()
                change()
                with self.assertRaisesRegex(ValueError, reason):
                    self.check()

    def test_running_build_waits(self):
        self.run_record.update(status="running", stopped="1970-01-01T00:00:00Z")
        with self.assertRaises(auto_publish.Waiting):
            self.check()

    def test_only_the_newest_release_of_the_automatic_source_is_considered(self):
        binaries = auto_publish.automatic_binaries(self.manifest, "plurx", "plurx-player")
        older = self.make_release("0.5.17-1", "plurx-player", created="2026-12-20T00:00:00Z")
        runtime = self.make_release("8.1.3-1", "plurx-cinema-jellyfin-runtime", created="2026-12-23T00:00:00Z")
        mixed = self.make_release("0.5.19-1", "plurx-player", "plurx-cinema-jellyfin-runtime",
                                  created="2026-12-23T00:00:00Z")
        draft = self.make_release("0.5.20-1", "plurx-player", created="2026-12-23T00:00:00Z", draft=True)
        def newer(left, right):
            return [int(n) for n in re.findall("[0-9]+", left)] > [int(n) for n in re.findall("[0-9]+", right)]

        late = self.make_release("0.5.9-1", "plurx-player", created="2026-12-23T00:00:00Z")
        chosen = auto_publish.newest_release([older, runtime, mixed, draft, self.release, late],
                                             self.channel, binaries, newer)
        self.assertIs(chosen, self.release)
        self.assertIsNone(auto_publish.newest_release([runtime], self.channel, binaries))

    def test_one_broken_project_does_not_stop_the_other(self):
        def api(manifest, project, server, token):
            if project == "plurx":
                raise tarfile.ReadError("damaged")
            return None, "", lambda path: io.BytesIO(b"[]"), None

        with tempfile.TemporaryDirectory() as state, patch.object(
                auto_publish.forgejo_release, "project_release_api", side_effect=api) as opened:
            self.assertEqual(auto_publish.intake(self.manifest, Path(state), "", ""), 1)
        self.assertEqual([call.args[1] for call in opened.call_args_list], ["plurx", "rog_audio", "rog_hdr_dv", "rog_hdr_dv"])

    def test_files_swapped_during_the_download_are_refused(self):
        for number, asset in enumerate(self.release["assets"]):
            asset.update(id=number, size=1)
        swapped = copy.deepcopy(self.release)
        swapped["assets"][0]["id"] = 99
        tag = self.release["tag_name"]
        self.answers.update({"/releases?limit=50": [self.release], f"/releases/tags/{tag}": swapped})

        def retrieve(manifest, project, tag, bundle, *_, **__):
            bundle.mkdir()

        with tempfile.TemporaryDirectory() as state, patch.object(
                auto_publish.forgejo_release, "project_release_api", return_value=(
                    None, "", lambda path: io.BytesIO(json.dumps(self.answers[path]).encode()), None)), patch.object(
                auto_publish.forgejo_release, "retrieve", side_effect=retrieve):
            manifest = copy.deepcopy(self.manifest)
            for project in ("rog_audio", "rog_hdr_dv"):
                del manifest["release_channels"][project]
            self.assertEqual(auto_publish.intake(manifest, Path(state), "", ""), 1)
            self.assertEqual(list((Path(state) / "ready").iterdir()), [])
            self.answers[f"/releases/tags/{tag}"] = self.release
            self.assertEqual(auto_publish.intake(manifest, Path(state), "", ""), 0)
            self.assertEqual([p.name for p in (Path(state) / "ready").iterdir()], [f"plurx--{tag}"])

    def test_both_sources_of_a_project_are_fetched_in_order_and_kept(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["release_channels"] = {"rog_hdr_dv": manifest["release_channels"]["rog_hdr_dv"]}
        prefix = manifest["release_channels"]["rog_hdr_dv"]["tag_prefix"]

        def release(source, version):
            names = auto_publish.automatic_binaries(manifest, "rog_hdr_dv", source)
            return {"tag_name": prefix + version, "draft": False, "assets": [
                {"id": n, "size": 1, "created_at": "", "name": f"{name}_{version}_amd64.deb"}
                for n, name in enumerate(sorted(names))]}

        library, first = release("libdisplay-info", "0.3"), release("mutter", "51.0")
        answers = {}
        fetched = []

        def offer(*releases):
            answers["/releases?limit=50"] = list(releases)
            answers.update({f"/releases/tags/{r['tag_name']}": r for r in releases})

        def retrieve(manifest, project, tag, bundle, *_, **__):
            fetched.append(tag.removeprefix(prefix))
            bundle.mkdir()

        with tempfile.TemporaryDirectory() as state, patch.object(
                auto_publish.forgejo_release, "project_release_api", return_value=(
                    None, "", lambda path: io.BytesIO(json.dumps(answers[path]).encode()), None)), patch.object(
                auto_publish, "check_origin", return_value={"source_commit": self.COMMIT}), patch.object(
                auto_publish.forgejo_release, "retrieve", side_effect=retrieve):
            offer(library, first)
            self.assertEqual(auto_publish.intake(manifest, Path(state), "", ""), 0)
            self.assertEqual(fetched, ["0.3", "51.0"])
            for number in range(1, auto_publish.KEEP_READY + 4):
                offer(library, release("mutter", f"51.{number}"))
                self.assertEqual(auto_publish.intake(manifest, Path(state), "", ""), 0)
            kept = {path.name for path in (Path(state) / "ready").iterdir()}
        self.assertEqual(fetched.count("0.3"), 1)
        self.assertIn(f"rog_hdr_dv--{prefix}0.3", kept)
        self.assertEqual(len(kept), auto_publish.KEEP_READY + 1)

    def test_a_release_is_trusted_only_from_its_own_source_workflow(self):
        channel = copy.deepcopy(self.channel)
        channel["automatic"]["sources"]["plurx-extra"] = "other.yml"
        get = self.answers.__getitem__
        self.assertEqual(auto_publish.check_origin(get, channel, "plurx-player", self.release)["run"], 9)
        with self.assertRaisesRegex(ValueError, "no successful other.yml run"):
            auto_publish.check_origin(get, channel, "plurx-extra", self.release)

    def test_a_whole_audio_family_fits_in_one_bundle(self):
        largest = max(len(entry["binaries"]) for entry in self.manifest["packages"] if not entry.get("kernel"))
        self.assertGreater(auto_publish.MAX_FILES, largest + 4)  # receipts and source beside the packages

    def test_rules_must_name_one_owned_non_kernel_source(self):
        kernel = next(e for e in self.manifest["packages"] if e.get("kernel"))
        for project, source in (("plurx", "rog-audio-easyeffects"), (kernel["project"], kernel["source"])):
            manifest = copy.deepcopy(self.manifest)
            manifest["release_channels"][project] = {
                "repository": "example/project", "tag_prefix": "example-deb-",
                "automatic": {"sources": {source: "build.yml"}}}
            with self.subTest(source):
                self.assertTrue(any("not one non-kernel source" in e for e in delivery.validate(manifest)))
        self.assertEqual(set(auto_publish.automatic_channels(self.manifest)), {"plurx", "rog_audio", "rog_hdr_dv"})
        for sources in ({}, ["plurx-player"], "plurx-player", {"plurx-player": ""}, {"plurx-player": 1}):
            manifest = copy.deepcopy(self.manifest)
            manifest["release_channels"]["plurx"]["automatic"]["sources"] = sources
            with self.subTest(sources):
                self.assertTrue(any("invalid automatic publication rules" in e for e in delivery.validate(manifest)))


class ReleaseStateTests(unittest.TestCase):
    """The rebuild asks before building; an unfinished draft must stop it."""

    def state(self, answer, tag_answer=404, source=None):
        seen = []

        def request(url):
            seen.append(url)
            if "/releases/" not in url and tag_answer == 200:
                return io.BytesIO(json.dumps({"commit": {"sha": "a" * 40}}).encode())
            if isinstance(answer, int):
                raise HTTPError(url, answer if "/releases/" in url else tag_answer, "", {}, io.BytesIO())
            return io.BytesIO(json.dumps(answer).encode())

        with patch.object(auto_publish.forgejo_release, "project_release_api", return_value=(
                {"tag_prefix": "x-deb-"}, "api", request, "")):
            result = auto_publish.forgejo_release.release_state(
                {"packages": [{"source": "s", "binaries": ["a", "b"]}]}, "p", "1:2~rc1-1", "", "", source)
        self.assertEqual(seen[0], "api/releases/tags/x-deb-1_c2_trc1-1")
        return result

    def test_states(self):
        self.assertEqual(self.state(404), "absent")
        self.assertEqual(self.state({"draft": False}), "released")
        with self.assertRaisesRegex(ValueError, "unfinished draft"):
            self.state({"draft": True})
        ours = {"draft": False, "assets": [{"name": "a_2_amd64.deb"}, {"name": "SHA256SUMS"}]}
        self.assertEqual(self.state(ours, source="s"), "released")
        with self.assertRaisesRegex(ValueError, "another source's packages"):
            self.state({"draft": False, "assets": [{"name": "c_2_amd64.deb"}]}, source="s")
        with self.assertRaisesRegex(ValueError, "tag without a release"):
            self.state(404, tag_answer=200)
        with self.assertRaises(HTTPError):
            self.state(500)


class PublisherTests(unittest.TestCase):
    """End to end against the fake aptly, as the publisher's CLI."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = Path(self.temporary.name)
        self.home, self.root, self.debs = base / "home", base / "aptly", base / "debs"
        for d in (self.home, self.debs):
            d.mkdir()
        self.config = base / "aptly.conf"
        self.config.write_text(json.dumps({"rootDir": str(self.root)}))
        self.manifest_path = base / "manifest.json"
        manifest = delivery.load_manifest()
        manifest["repository"]["keep_snapshots"] = 2
        self.manifest_path.write_text(json.dumps(manifest))
        self.environment = dict(
            os.environ, ROG_APT_HOST="aptly@repository.test", FAKE_HOME=str(self.home),
            ROG_APT_SSH=f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKES))} ssh",
            ROG_APT_APTLY=f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKES))} aptly -config={self.config}")

    def run_publisher(self, directory, *extra, project="rog_hdr_dv", environment=None):
        return subprocess.run([sys.executable, str(DELIVERY / "publish.py"), str(directory),
                               "--project", project, "--manifest", str(self.manifest_path), *extra],
                              capture_output=True, text=True, timeout=60, env=environment or self.environment)

    def state(self):
        return json.loads((self.root / "state.json").read_text())

    def release(self, name, version):
        directory = self.debs / name
        directory.mkdir()
        files = {"./usr/share/doc/libdisplay-info3/copyright": b"same\n"}
        make_deb(directory, "libdisplay-info3", f"0.3.0-1+{version}", "amd64", "libdisplay-info", multiarch="same", files=files)
        make_deb(directory, "libdisplay-info3", f"0.3.0-1+{version}", "i386", "libdisplay-info", multiarch="same", files=files)
        for name in ("libdisplay-info-bin", "libdisplay-info-dev"):
            for arch in ("amd64", "i386"):
                make_deb(directory, name, f"0.3.0-1+{version}", arch, "libdisplay-info")
        return directory

    def test_dry_run_checks_and_touches_nothing(self):
        environment = dict(self.environment)
        del environment["ROG_APT_HOST"]
        result = self.run_publisher(self.release("a", "nativehdr18"), "--dry-run", environment=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("verified 6 package(s)", result.stdout)
        self.assertIn("repo add rog-stonking-incoming-", result.stdout)
        self.assertIn("publish switch -batch -gpg-key=2DA6B7DE09D5671941650C1A36DDB628371F0745 stonking", result.stdout)
        self.assertFalse(self.root.exists())
        self.assertFalse((self.home / "ssh.log").exists())

    def test_rejected_release_never_contacts_the_host(self):
        directory = self.release("a", "nativehdr18")
        (directory / "libdisplay-info3_0.3.0-1+nativehdr18_i386.deb").unlink()
        result = self.run_publisher(directory)
        self.assertEqual(result.returncode, 1)
        self.assertIn("pair is incomplete", result.stderr)
        self.assertIn("nothing was published", result.stderr)
        self.assertFalse((self.home / "ssh.log").exists())

    def test_missing_host_is_an_error(self):
        environment = dict(self.environment)
        del environment["ROG_APT_HOST"]
        result = self.run_publisher(self.release("a", "nativehdr18"), environment=environment)
        self.assertEqual(result.returncode, 2)
        self.assertIn("set ROG_APT_HOST", result.stderr)

    def test_publish_replace_same_name_only_keep_kernels_and_prune(self):
        # Another name, and a kernel, published first.
        other = self.debs / "other"
        other.mkdir()
        make_deb(other, "libdovi3", "3.3.2-3+rogdv1", "amd64", "rust-dolby-vision")
        make_deb(other, "linux-image-7.3.0-nativehdr3", "7.3.0-10.10+nativehdr3", "amd64", "linux-upstream")
        self.assertEqual(self.run_publisher(other).returncode, 0)

        kernel = self.debs / "kernel"
        kernel.mkdir()
        make_deb(kernel, "linux-image-7.3.0-nativehdr3", "7.3.0-10.10+nativehdr3.1", "amd64", "linux-upstream")
        self.assertEqual(self.run_publisher(kernel).returncode, 0)

        first = self.run_publisher(self.release("v18", "nativehdr18"))
        self.assertEqual(first.returncode, 0, first.stderr)
        second = self.run_publisher(self.release("v19", "nativehdr19"))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("removed libdisplay-info3 0.3.0-1+nativehdr18 amd64", second.stdout)
        self.assertIn("removed libdisplay-info3 0.3.0-1+nativehdr18 i386", second.stdout)

        state = self.state()
        self.assertEqual(state["repos"], {})
        published = state["published"]["stonking"]
        refs = set(next(s["refs"] for s in state["snapshots"] if s["name"] == published))
        self.assertEqual(refs, {
            "libdovi3_3.3.2-3+rogdv1_amd64",
            "linux-image-7.3.0-nativehdr3_7.3.0-10.10+nativehdr3_amd64",
            "linux-image-7.3.0-nativehdr3_7.3.0-10.10+nativehdr3.1_amd64",
            "libdisplay-info3_0.3.0-1+nativehdr19_amd64",
            "libdisplay-info3_0.3.0-1+nativehdr19_i386",
            "libdisplay-info-bin_0.3.0-1+nativehdr19_amd64",
            "libdisplay-info-bin_0.3.0-1+nativehdr19_i386",
            "libdisplay-info-dev_0.3.0-1+nativehdr19_amd64",
            "libdisplay-info-dev_0.3.0-1+nativehdr19_i386",
        })
        names = [s["name"] for s in state["snapshots"] if s["name"] != "rog-stonking-0000-empty"]
        self.assertEqual(len(names), 2, names)  # keep_snapshots is 2 here
        self.assertTrue(all(n.startswith("rog-stonking-") and n.endswith("-rog_hdr_dv") for n in names))
        self.assertEqual(state["published"]["stonking"], names[-1])
        self.assertEqual(state["signing_key"], "2DA6B7DE09D5671941650C1A36DDB628371F0745")
        # The previous release stays in the pool for rollback, through the kept snapshot.
        self.assertIn("libdisplay-info3_0.3.0-1+nativehdr18_amd64", next(s["refs"] for s in state["snapshots"] if s["name"] == names[0]))
        self.assertIn("libdisplay-info3_0.3.0-1+nativehdr18_amd64", state["pool"])
        leftovers = sorted(p.name for p in self.home.iterdir() if not p.name.startswith((".fake-bin", "ssh.log")))
        self.assertEqual(leftovers, [])  # staging removed, lock released

    def test_switch_status_is_verified_after_a_cleanup_error(self):
        result = self.run_publisher(self.release("a", "nativehdr18"),
                                    environment=dict(self.environment, FAKE_SWITCH_CLEANUP_FAIL="1"))
        self.assertEqual(result.returncode, 0, result.stderr)
        active = self.state()["published"]["stonking"]
        self.assertIn(f"published {active}", result.stdout)
        self.assertIn(f"{active} is live", result.stderr)

    def test_failed_release_cannot_leak_into_a_later_snapshot(self):
        failed = self.release("failed", "nativehdr18")
        result = self.run_publisher(failed, environment=dict(self.environment, FAKE_SWITCH_FAIL="1"))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["published"]["stonking"], "rog-stonking-0000-empty")

        other = self.debs / "other"
        other.mkdir()
        make_deb(other, "plurx-player", "0.5.8-1", "amd64")
        result = self.run_publisher(other, project="plurx")
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.state()
        published = state["published"]["stonking"]
        refs = next(s["refs"] for s in state["snapshots"] if s["name"] == published)
        self.assertEqual(refs, ["plurx-player_0.5.8-1_amd64"])

    def test_conflicting_bytes_for_a_published_version_fail(self):
        self.assertEqual(self.run_publisher(self.release("a", "nativehdr18")).returncode, 0)
        directory = self.release("b", "nativehdr18")
        make_deb(directory, "libdisplay-info-bin", "0.3.0-1+nativehdr18", "amd64", "libdisplay-info",
                 files={"./usr/bin/di-edid-decode": b"changed"})
        result = self.run_publisher(directory)
        self.assertEqual(result.returncode, 1)
        self.assertIn("conflict", result.stderr)
        self.assertEqual(len(self.state()["snapshots"]), 2)
        self.assertFalse((self.home / publish.LOCK).exists())

    def test_held_lock_stops_a_second_publisher(self):
        (self.home / publish.LOCK).mkdir()
        result = self.run_publisher(self.release("a", "nativehdr18"))
        self.assertEqual(result.returncode, 1)
        self.assertIn(publish.LOCK, result.stderr)
        self.assertFalse(self.root.exists())
        self.assertTrue((self.home / publish.LOCK).exists())

    def test_snapshot_name_format(self):
        remote = publish.Remote("host", dry_run=True)
        manifest = delivery.load_manifest()
        when = datetime.datetime(2026, 11, 27, 13, 4, 5, tzinfo=datetime.timezone.utc)
        with open(os.devnull, "w") as sink:
            stdout, sys.stdout = sys.stdout, sink
            try:
                name = publish.publish(manifest, "plurx", [], remote, now=when)
            finally:
                sys.stdout = stdout
        self.assertEqual(name, "rog-stonking-20261127T130405000000Z-plurx")



class AutomaticPublisherTests(unittest.TestCase):
    """The aptly account's half, end to end against the fake aptly."""

    def setUp(self):
        PublisherTests.setUp(self)
        base = Path(self.temporary.name)
        self.signer_state, self.ready = base / "signer", base / "ready"
        self.signer_state.mkdir()
        self.ready.mkdir()

    def offer(self, version, name="plurx-player", project="plurx", tag=None, **receipt):
        tag = tag or f"plurx-player-deb-{version}"
        bundle = self.ready / f"{project}--{tag}"
        bundle.mkdir()
        deb = make_deb(bundle, name, version, "amd64", files={"./usr/share/doc/x": version.encode()})
        (bundle / "release.json").write_text(json.dumps({
            "forgejo_repository": "noirr/plurx", "tag": tag, "source_commit": "a" * 40,
            "package_sha256": {deb.name: publish.sha256(deb)}, **receipt}))
        (bundle / "origin.json").write_text('{"run": 9}')
        return bundle

    def sign(self, **environment):
        return subprocess.run([sys.executable, str(DELIVERY / "auto_publish.py"), "--manifest",
                               str(self.manifest_path), "publish", str(self.signer_state), str(self.ready)],
                              capture_output=True, text=True, timeout=60, env={**self.environment, **environment})

    def handled(self):
        return json.loads((self.signer_state / "handled.json").read_text())

    def served(self):
        state = PublisherTests.state(self)
        return next(s["refs"] for s in state["snapshots"] if s["name"] == state["published"]["stonking"])

    def test_release_is_served_once_and_a_rollback_stays(self):
        self.offer("0.5.17-1")
        self.assertEqual(self.sign().returncode, 0)
        first = PublisherTests.state(self)["published"]["stonking"]
        self.offer("0.5.18-1")
        result = self.sign()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.served(), ["plurx-player_0.5.18-1_amd64"])
        state = PublisherTests.state(self)
        state["published"]["stonking"] = first
        (self.root / "state.json").write_text(json.dumps(state))
        self.assertEqual(self.sign().returncode, 0)
        self.assertEqual(self.served(), ["plurx-player_0.5.17-1_amd64"])
        self.offer("0.5.19-1")
        self.assertEqual(self.sign().returncode, 0)
        self.assertEqual(self.served(), ["plurx-player_0.5.19-1_amd64"])

    def test_untrusted_bundles_are_refused_and_never_published(self):
        self.offer("0.5.17-1")
        self.sign()
        before = self.served()
        cases = {
            "manual sibling": lambda: self.offer("8.1.3-1", name="plurx-cinema-jellyfin-runtime"),
            "unlisted name": lambda: self.offer("1.0-1", name="openssh-server"),
            "older version": lambda: self.offer("0.5.16-1"),
            "wrong tag": lambda: self.offer("0.5.30-1", tag="plurx-player-deb-0.5.31-1"),
            "wrong digest": lambda: self.offer("0.5.32-1", package_sha256={"plurx-player_0.5.32-1_amd64.deb": "0" * 64}),
            "bad origin": lambda: (self.offer("0.5.33-1") / "origin.json").write_text("{"),
        }
        for name, offer in cases.items():
            with self.subTest(name):
                known = set(self.handled())
                offer()
                self.assertEqual(self.sign().returncode, 1)
                (added,) = set(self.handled()) - known
                self.assertEqual(self.handled()[added]["outcome"], "refused")
                self.assertEqual(self.served(), before)
        self.offer("6.0-1", project="asus-rog")
        self.assertEqual(self.sign().returncode, 0)
        self.assertEqual(self.served(), before)

    def offer_rebuild(self, directory):
        (deb, *_) = directory.glob("*.deb")
        tag = "rog-hdr-dv-ubuntu-deb-" + deb.name.split("_")[1]
        bundle = self.ready / f"rog_hdr_dv--{tag}"
        directory.rename(bundle)
        (bundle / "release.json").write_text(json.dumps({
            "forgejo_repository": "pjunod/rog_hdr_dv", "tag": tag, "source_commit": "a" * 40,
            "package_sha256": {deb.name: publish.sha256(deb) for deb in bundle.glob("*.deb")}}))
        (bundle / "origin.json").write_text('{"run": 9}')
        return bundle

    def test_each_rebuilt_source_is_published_whole_and_alone(self):
        self.offer_rebuild(PublisherTests.release(self, "v18", "nativehdr18"))
        mutter = self.debs / "mutter"
        mutter.mkdir()
        entry = next(e for e in delivery.load_manifest()["packages"] if e["source"] == "mutter")
        for name in entry["binaries"]:
            make_deb(mutter, name, "51.0-1ubuntu3+nativehdr18", *delivery.binary_architectures(entry, name), "mutter")
        self.offer_rebuild(mutter)
        result = self.sign()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.served()), 6 + len(entry["binaries"]))
        before = self.served()

        incomplete = PublisherTests.release(self, "v19", "nativehdr19")
        (incomplete / "libdisplay-info-bin_0.3.0-1+nativehdr19_i386.deb").unlink()
        self.offer_rebuild(incomplete)
        manual = self.debs / "manual"  # a source of the same project that is not automatic
        manual.mkdir()
        make_deb(manual, "libdovi3", "3.3.2-3+rogdv1", "amd64", "rust-dolby-vision")
        self.offer_rebuild(manual)
        self.assertEqual(self.sign().returncode, 1)
        reasons = [e.get("reason", "") for e in self.handled().values() if e["outcome"] == "refused"]
        self.assertEqual(len(reasons), 2)
        self.assertIn("incomplete source release", " ".join(reasons))
        self.assertIn("only one of the channel's automatic sources", " ".join(reasons))
        self.assertEqual(self.served(), before)

    def test_links_in_a_bundle_are_not_followed(self):
        bundle = self.offer("0.5.17-1")
        (bundle / "extra.deb").symlink_to(self.config)
        self.assertEqual(self.sign().returncode, 1)
        self.assertIn("not an ordinary file", self.handled()[bundle.name]["reason"])
        self.assertFalse((self.root / "state.json").exists())

    def test_malformed_bundles_do_not_block_the_next_one(self):
        damaged = self.offer("0.5.15-1")
        (deb,) = damaged.glob("*.deb")
        deb.write_bytes(b"!<arch>\n" + ar_member("control.tar.gz", b"garbage"))
        receipt = json.loads((damaged / "release.json").read_text())
        receipt["package_sha256"] = {deb.name: publish.sha256(deb)}
        (damaged / "release.json").write_text(json.dumps(receipt))
        (self.offer("0.5.16-1") / "release.json").write_text("[]")
        self.offer("0.5.17-1")
        self.assertEqual(self.sign().returncode, 1)
        self.assertEqual(sorted(e["outcome"] for e in self.handled().values()), ["refused", "refused", "served"])
        self.assertEqual(self.served(), ["plurx-player_0.5.17-1_amd64"])
        self.assertEqual(self.sign().returncode, 0)

    def test_packages_aptly_reads_differently_are_never_served(self):
        self.offer("0.5.17-1")
        self.sign()
        bundle = self.offer("0.5.18-1")
        self.assertEqual(self.sign(FAKE_ADD_ALSO="mutter_99-1_amd64").returncode, 1)
        self.assertIn("aptly read different packages", self.handled()[bundle.name]["reason"])
        self.assertEqual(self.served(), ["plurx-player_0.5.17-1_amd64"])

    def test_a_retried_release_holds_back_its_projects_later_ones(self):
        self.offer("0.5.17-1")
        self.offer("0.5.18-1")
        (self.home / publish.LOCK).mkdir()
        result = self.sign()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.count("will retry"), 1, result.stderr)
        (self.home / publish.LOCK).rmdir()
        self.assertEqual(self.sign().returncode, 0)
        self.assertEqual(self.served(), ["plurx-player_0.5.18-1_amd64"])

    def test_failed_switches_keep_the_rollback_history(self):
        self.offer("0.5.17-1")
        self.sign()
        good = PublisherTests.state(self)["published"]["stonking"]
        self.offer("0.5.18-1")
        for _ in range(3):  # the fixture keeps two snapshots
            self.assertEqual(self.sign(FAKE_SWITCH_FAIL="1").returncode, 1)
        self.assertEqual(self.sign().returncode, 0)
        self.assertIn(good, [s["name"] for s in PublisherTests.state(self)["snapshots"]])

    def test_an_unrecorded_switch_never_happens(self):
        self.offer("0.5.17-1")
        (self.signer_state / "handled.tmp").mkdir()
        self.assertEqual(self.sign().returncode, 1)
        state = PublisherTests.state(self)
        self.assertEqual([s["name"] for s in state["snapshots"]], [state["published"]["stonking"]])
        (self.signer_state / "handled.tmp").rmdir()
        self.assertEqual(self.sign().returncode, 0)
        self.assertEqual(self.served(), ["plurx-player_0.5.17-1_amd64"])

    def test_a_run_killed_after_the_switch_is_not_repeated(self):
        self.offer("0.5.17-1")
        self.sign()
        first = PublisherTests.state(self)["published"]["stonking"]
        for rolled_back, outcome, live in ((False, "served", "0.5.18-1"), (True, "held", "0.5.17-1")):
            with self.subTest(outcome):
                bundle = self.offer("0.5.18-1" if not rolled_back else "0.5.19-1")
                pid = self.signer_state.parent / "pid"
                script = ("import os,runpy,sys; open(os.environ['FAKE_SWITCH_KILL'],'w').write(str(os.getpid())); "
                          "sys.argv=sys.argv[1:]; sys.path.insert(0, os.path.dirname(sys.argv[0])); "
                          "runpy.run_path(sys.argv[0], run_name='__main__')")
                killed = subprocess.run(
                    [sys.executable, "-c", script, str(DELIVERY / "auto_publish.py"), "--manifest",
                     str(self.manifest_path), "publish", str(self.signer_state), str(self.ready)],
                    capture_output=True, text=True, timeout=60,
                    env={**self.environment, "FAKE_SWITCH_KILL": str(pid)})
                self.assertEqual(killed.returncode, -9, killed.stderr)
                self.assertEqual(self.handled()[bundle.name]["outcome"], "switching")
                (self.home / publish.LOCK).rmdir()
                if rolled_back:
                    state = PublisherTests.state(self)
                    state["published"]["stonking"] = first
                    (self.root / "state.json").write_text(json.dumps(state))
                self.assertEqual(self.sign().returncode, 1)
                self.assertEqual(self.handled()[bundle.name]["outcome"], outcome)
                self.assertEqual(self.sign().returncode, 0)
                self.assertEqual(self.served(), [f"plurx-player_{live}_amd64"])

    def test_a_failed_switch_is_retried(self):
        self.offer("0.5.17-1")
        self.assertEqual(self.sign(FAKE_SWITCH_FAIL="1").returncode, 1)
        self.assertEqual(self.handled(), {})
        self.assertEqual(self.sign().returncode, 0)
        self.assertEqual(self.served(), ["plurx-player_0.5.17-1_amd64"])


if __name__ == "__main__":
    unittest.main()
