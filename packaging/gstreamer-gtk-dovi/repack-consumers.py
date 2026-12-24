#!/usr/bin/python3
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Record and verify metadata-only re-releases of the GTK sink and Showtime.

Both packages carry exact dependency pins on coupled libraries. When one of
those is re-released the consumers are repacked with the same payload, a new
Version and updated pins; package-inputs/consumer-releases.json records them.
"""

import argparse
import hashlib
import importlib.util
import io
import json
import lzma
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile

FOLDER = Path(__file__).resolve().parent
ROOT = FOLDER.parents[1]
RELEASES = FOLDER / "package-inputs/consumer-releases.json"
PACKAGES = {"rust-gst-plugin-gtk4": "gstreamer1.0-gtk4", "showtime": "showtime"}
SHA = re.compile(r"[0-9a-f]{64}")

_spec = importlib.util.spec_from_file_location("prepare_ubuntu_packages", FOLDER / "prepare-ubuntu-packages.py")
recipe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(recipe)
PreparationError = recipe.PreparationError


def _checked_sha(value, label):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise PreparationError(f"{label}: expected a lowercase 64-hex sha256")
    return value


def _release_number(base, version):
    """Order releases of a base: +depfixN, then +depfixN+ccmNNN; () if neither.

    The +ccm suffix marks a re-release for a libplacebo cohort of that name.
    """
    match = re.fullmatch(re.escape(base) + r"\+depfix([1-9][0-9]*)(?:\+ccm([0-9]{3}))?", version)
    return (int(match[1]), int(match[2] or 0)) if base and match else ()


def _validate_release(source, record):
    base, release = record["base"], record["release"]
    _checked_sha(base.get("deb_sha256"), f"{source} base")
    _checked_sha(release.get("deb_sha256"), f"{source} release")
    number = _release_number(base["version"], release["version"])
    if not number:
        raise PreparationError(f"{source}: release version must be base version + '+depfixN[+ccmNNN]'")
    receipt = Path(release.get("receipt", ""))
    if receipt.is_absolute() or ".." in receipt.parts or receipt.parts[:1] != ("evidence",) \
            or not (ROOT / receipt).is_file():
        raise PreparationError(f"{source}: receipt must be an existing relative path under evidence/")
    pins = release.get("pins")
    if not isinstance(pins, dict) or not pins or any(
        not re.fullmatch(r"[a-z0-9][a-z0-9.+-]+", name)
        or not isinstance(version, str) or not re.fullmatch(r"[0-9A-Za-z.+:~\-]+", version)
        for name, version in pins.items()
    ):
        raise PreparationError(f"{source}: missing or invalid release dependency pins")
    minimum_pins = release.get("minimum_pins", [])
    if not isinstance(minimum_pins, list) or any(
        not isinstance(name, str) or name not in pins for name in minimum_pins
    ) or len(minimum_pins) != len(set(minimum_pins)):
        raise PreparationError(f"{source}: minimum_pins must identify distinct release dependency pins")
    if release.get("archive_method", "legacy") not in ("legacy", "control-member-xz", "verify-only"):
        raise PreparationError(f"{source}: unsupported repack archive method")
    if "input" in release:
        predecessor = release["input"]
        _checked_sha(predecessor.get("deb_sha256"), f"{source} input")
        if not () < _release_number(base["version"], predecessor["version"]) < number:
            raise PreparationError(f"{source}: repack input must be an earlier release of the base")


def consumer_releases():
    """Load and validate the recorded consumer re-releases."""
    data = json.loads(RELEASES.read_text())
    if data.get("schema") != 1 or set(data) != {"schema", "releases"}:
        raise PreparationError("consumer-releases.json: unsupported schema")
    releases = data["releases"]
    if set(releases) != set(PACKAGES):
        raise PreparationError("consumer-releases.json: unexpected source set")
    for source, entry in releases.items():
        if entry.get("package") != PACKAGES[source]:
            raise PreparationError(f"{source}: unexpected package name")
        if not entry.get("architecture"):
            raise PreparationError(f"{source}: missing architecture")
        records = [entry, *entry.get("history", [])]
        for record in records:
            _validate_release(source, record)
        versions = {record["release"]["version"]: record["release"]["deb_sha256"] for record in records}
        if len(versions) != len(records):
            raise PreparationError(f"{source}: duplicate recorded release version")
        for record in records:
            predecessor = record["release"].get("input")
            if predecessor and versions.get(predecessor["version"]) != predecessor["deb_sha256"]:
                raise PreparationError(f"{source}: repack input differs from recorded release history")
    return releases


def current_pins():
    """Exact versions the consumers must pin to for the current library set."""
    pins = dict(recipe.qualified_pipeline())
    pins["libgstgtk-dovi-core0"] = recipe.CORE_VERSION
    pins["gstreamer1.0-gtk-dovi"] = recipe.CORE_VERSION
    releases = consumer_releases()
    pins["gstreamer1.0-gtk4"] = releases["rust-gst-plugin-gtk4"]["release"]["version"]
    for entry in releases.values():
        release = entry["release"]
        minimum_pins = release.get("minimum_pins", ())
        for name, version in release["pins"].items():
            # A minimum is an older floor; it must not replace a current version.
            if name in minimum_pins:
                pins.setdefault(name, version)
            else:
                pins[name] = version
    return pins


def _rewrite_relations(value, pins, minimum_pins):
    def one(match):
        relation = match.group(0)
        exact = re.fullmatch(r"(\s*)([A-Za-z0-9][A-Za-z0-9.+-]*) \(= ([^)\s]+)\)(\s*)", relation)
        if not exact or exact.group(2) not in pins:
            return relation
        lead, name, _, trail = exact.groups()
        operator = ">=" if name in minimum_pins else "="
        return f"{lead}{name} ({operator} {pins[name]}){trail}"
    return re.sub(r"[^,]+", one, value)


def release_control(base_control_text, release_version, pins, minimum_pins=()):
    """Return the binary control stanza for the re-release."""
    text = base_control_text.rstrip("\n")
    for field in ("Package", "Version", "Depends"):
        if not re.search(rf"^{field}:", text, re.M):
            raise PreparationError(f"control lacks {field}")
    text = re.sub(r"^Version:.*$", lambda _: f"Version: {release_version}", text, count=1, flags=re.M)
    text = re.sub(
        r"^((?:Pre-)?Depends:)(.*(?:\n[ \t].*)*)",
        lambda m: m.group(1) + _rewrite_relations(m.group(2), pins, minimum_pins), text, flags=re.M)
    return text + "\n"


def parse_control(text):
    """Parse a control stanza into fields with folded whitespace."""
    fields, name = {}, None
    for line in text.splitlines():
        if line[:1] in " \t" and name:
            fields[name] += " " + line
        elif ":" in line:
            name, value = line.split(":", 1)
            fields[name] = value
    return {key: " ".join(value.split()) for key, value in fields.items()}


def _sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _recorded(source, version=None):
    releases = consumer_releases()
    if source not in releases:
        raise PreparationError(f"unknown consumer source {source}")
    entry = releases[source]
    if version is None or version == entry["release"]["version"]:
        return entry
    for record in entry.get("history", []):
        if record["release"]["version"] == version:
            return {**entry, **record}
    raise PreparationError(f"{source}: unknown release version {version}")


def _require_base(entry, base_deb):
    archive = entry["release"].get("input", entry["base"])
    if _sha256_file(base_deb) != archive["deb_sha256"]:
        raise PreparationError("input package sha256 does not match the recorded input")


def _dpkg_field_text(deb):
    return subprocess.run(["dpkg-deb", "-f", str(deb)], check=True, capture_output=True, text=True).stdout


def _expected_control(entry, base_deb):
    release = entry["release"]
    return release_control(_dpkg_field_text(base_deb), release["version"], release["pins"],
                           release.get("minimum_pins", ()))


def _ar_records(archive):
    """Read the three complete ar records in a Debian binary package."""
    if not archive.startswith(b"!<arch>\n"):
        raise PreparationError("invalid Debian ar archive")
    position, records = 8, {}
    while position < len(archive):
        header = archive[position:position + 60]
        if len(header) != 60 or header[-2:] != b"`\n":
            raise PreparationError("invalid ar member header")
        name = header[:16].decode("ascii").strip().removesuffix("/")
        size = int(header[48:58])
        end = position + 60 + size
        stop = end + size % 2
        if not name or name in records or size < 0 or stop > len(archive) or archive[end:stop] != b"\n" * (size % 2):
            raise PreparationError("invalid ar member")
        records[name] = archive[position:stop]
        position = stop
    names = list(records)
    if len(names) != 3 or names[0] != "debian-binary" or not names[1].startswith("control.tar.") \
            or not names[2].startswith("data.tar."):
        raise PreparationError("unexpected Debian archive members")
    return tuple(records.values())


def _replace_tar_control(tar, release):
    """Replace one ordinary control file, retaining every other tar byte."""
    with tarfile.open(fileobj=io.BytesIO(tar), mode="r:") as archive:
        members = [member for member in archive if member.name == "./control"]
        if len(members) != 1:
            raise PreparationError("expected one control file")
        member = members[0]
        if not member.isfile() or member.pax_headers or member.offset_data != member.offset + 512:
            raise PreparationError("unexpected control tar header")
        original = archive.extractfile(member).read().decode("utf-8")
    content = release_control(original, release["version"], release["pins"],
                              release.get("minimum_pins", ())).encode("utf-8")
    start, data = member.offset, member.offset_data
    end = data + ((member.size + 511) // 512) * 512
    header = bytearray(tar[start:data])
    if header[:100].split(b"\0", 1)[0] != b"./control":
        raise PreparationError("unexpected control file name")
    header[124:136] = f"{len(content):011o}\0".encode("ascii")
    header[148:156] = b" " * 8
    header[148:156] = f"{sum(header):06o}\0 ".encode("ascii")
    return tar[:start] + header + content + b"\0" * (-len(content) % 512) + tar[end:]


def _control_member_repack(base_deb, release):
    binary, control, payload = _ar_records(Path(base_deb).read_bytes())
    tar = subprocess.check_output(["dpkg-deb", "--ctrl-tarfile", str(base_deb)])
    compressed = lzma.compress(_replace_tar_control(tar, release), format=lzma.FORMAT_XZ,
                               check=lzma.CHECK_CRC64, preset=6)
    size = str(len(compressed)).encode("ascii").ljust(10, b" ")
    header = b"control.tar.xz".ljust(16, b" ") + control[16:48] + size + control[58:60]
    return b"!<arch>\n" + binary + header + compressed + b"\n" * (len(compressed) % 2) + payload


def _reuse_archive(output, expected_sha):
    try:
        if stat.S_ISREG(output.lstat().st_mode) and _sha256_file(output) == expected_sha:
            return True
    except FileNotFoundError:
        return False
    raise PreparationError(f"existing archive differs from the recorded release: {output}")


def _publish_archive(output, archive, expected_sha):
    if _reuse_archive(output, expected_sha):
        return
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=f".{output.name}.") as directory:
        staged = Path(directory) / "archive.deb"
        with staged.open("xb") as handle:
            handle.write(archive)
            handle.flush()
            os.fsync(handle.fileno())
        if _sha256_file(staged) != expected_sha:
            raise PreparationError("staged archive sha256 differs from the recorded release")
        try:
            # Linking from the same filesystem publishes the complete file without replacing a peer's output.
            os.link(staged, output)
        except FileExistsError:
            if not _reuse_archive(output, expected_sha):
                raise


def repack(source, base_deb, out_dir, version=None):
    """Build a recorded re-release from its pinned input package."""
    entry = _recorded(source, version)
    if entry["release"].get("archive_method") == "verify-only":
        raise PreparationError("this release was not assembled by this helper; use the published archive and verify it")
    _require_base(entry, base_deb)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    release = entry["release"]
    output = out_dir / f"{entry['package']}_{release['version']}_{entry['architecture']}.deb"
    if release.get("archive_method") == "control-member-xz":
        archive = _control_member_repack(base_deb, release)
        if hashlib.sha256(archive).hexdigest() != release["deb_sha256"]:
            raise PreparationError("repacked archive sha256 differs from the recorded release")
        _publish_archive(output, archive, release["deb_sha256"])
    else:
        with tempfile.TemporaryDirectory() as work:
            tree = Path(work) / "tree"
            subprocess.run(["dpkg-deb", "-R", str(base_deb), str(tree)], check=True)
            (tree / "DEBIAN/control").write_text(_expected_control(entry, base_deb))
            subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(tree), str(output)], check=True)
    print(output)
    print(_sha256_file(output))
    return output


def payload_listing(deb):
    """Return payload members with ownership, mode, link target and content hash."""
    with tempfile.TemporaryDirectory() as work:
        archive = Path(work) / "payload.tar"
        with archive.open("wb") as handle:
            subprocess.run(["dpkg-deb", "--fsys-tarfile", str(deb)], check=True, stdout=handle)
        listing = {}
        with tarfile.open(archive) as tar:
            for member in tar:
                digest = ""
                if member.isreg():
                    digest = hashlib.sha256(tar.extractfile(member).read()).hexdigest()
                listing[member.name] = (
                    member.type, member.mode, member.uid, member.gid, member.uname, member.gname,
                    member.size, member.linkname, digest)
        return listing


def verify(source, base_deb, candidate_deb, recorded=False, version=None):
    """Prove the candidate is the base payload with only the generated control."""
    entry = _recorded(source, version)
    _require_base(entry, base_deb)
    expected = parse_control(_expected_control(entry, base_deb))
    actual = parse_control(_dpkg_field_text(candidate_deb))
    if actual != expected:
        changed = sorted(key for key in set(actual) | set(expected) if actual.get(key) != expected.get(key))
        raise PreparationError(f"candidate control differs from the generated control: {', '.join(changed)}")
    if entry["release"].get("archive_method") == "control-member-xz":
        if Path(candidate_deb).read_bytes() != _control_member_repack(base_deb, entry["release"]):
            raise PreparationError("candidate differs from the deterministic control-member repack")
    elif payload_listing(base_deb) != payload_listing(candidate_deb):
        raise PreparationError("candidate payload differs from the base payload")
    digest = _sha256_file(candidate_deb)
    matches = digest == entry["release"]["deb_sha256"]
    print(f"candidate sha256 {digest} "
          f"{'equals' if matches else 'differs from'} the recorded release sha256")
    if recorded and not matches:
        raise PreparationError("candidate is not the recorded release")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("repack")
    build.add_argument("source")
    build.add_argument("base_deb")
    build.add_argument("out_dir")
    build.add_argument("--release", help="select a recorded historical version")
    check = commands.add_parser("verify")
    check.add_argument("source")
    check.add_argument("base_deb")
    check.add_argument("candidate_deb")
    check.add_argument("--recorded", action="store_true")
    check.add_argument("--release", help="select a recorded historical version")
    args = parser.parse_args(argv)
    try:
        if args.command == "repack":
            repack(args.source, args.base_deb, args.out_dir, args.release)
        else:
            verify(args.source, args.base_deb, args.candidate_deb, args.recorded, args.release)
    except (PreparationError, OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as error:
        print(f"repack refused: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
