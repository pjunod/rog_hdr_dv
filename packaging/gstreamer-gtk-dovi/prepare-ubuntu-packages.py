#!/usr/bin/python3
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Prepare the qualified binary outputs from the pinned Ubuntu source inputs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

# Payload builds use these versions. Pin-only re-releases of the sink and
# Showtime go through repack-consumers.py and package-inputs/consumer-releases.json;
# a new payload build must use a version above every recorded release.
CORE_VERSION = "0.1.0+rogdv11"
GTK_VERSION = "0.15.2-1ubuntu2+rogdv5.8"
SHOWTIME_VERSION = "50.0-2+rogdv5.19"
# 5.19 is a source candidate: not built, released or published. Until its build
# is recorded, it takes the dependency pins recorded for this release.
SHOWTIME_PINS_VERSION = "50.0-2+rogdv5.18"
FIXED_GTK = "4.24.1+ds-1+rogdv6"
FEATURES = "gtk_v4_20,x11egl,x11glx,waylandegl,dmabuf,v1_28"
INPUT_DIR = Path(__file__).with_name("package-inputs")
INPUT_FILES = ("control", "rules", "changelog")
GTK_SOURCE_PACKAGES = ("librust-gst-plugin-gtk4-dev", "gstreamer1.0-gtk4")
OUTPUT_INVENTORY = {
    "gtk": {
        "source": "rust-gst-plugin-gtk4",
        "binary_packages": ["gstreamer1.0-gtk4"],
        "excluded_packages": {
            "librust-gst-plugin-gtk4-dev":
                "This recipe builds the native plugin, not a Debian Rust crate SDK."
        },
    },
    "showtime": {"source": "showtime", "binary_packages": ["showtime"]},
}

CARGO_CONFIG = '''[source.crates-io]
replace-with = "vendored-sources"
[source.vendored-sources]
directory = "debian/missing-sources"
'''

GTK_RULES = '''#!/usr/bin/make -f
include /usr/share/dpkg/architecture.mk

# Defaults are source-owned and removed by clean. External overrides must name
# task-owned absolute paths; their owner is responsible for cache retention.
ifneq ($(strip $(GTK_DOVI_CARGO_HOME)),)
ifeq ($(filter /%,$(GTK_DOVI_CARGO_HOME)),)
$(error GTK_DOVI_CARGO_HOME must be an absolute task-owned path)
endif
export CARGO_HOME = $(GTK_DOVI_CARGO_HOME)
else
export CARGO_HOME = $(CURDIR)/debian/cargo_home
endif
ifneq ($(strip $(GTK_DOVI_CARGO_TARGET_DIR)),)
ifeq ($(filter /%,$(GTK_DOVI_CARGO_TARGET_DIR)),)
$(error GTK_DOVI_CARGO_TARGET_DIR must be an absolute task-owned path)
endif
export CARGO_TARGET_DIR = $(GTK_DOVI_CARGO_TARGET_DIR)
else
export CARGO_TARGET_DIR = $(CURDIR)/target
endif
export CARGO_BUILD_JOBS = 1
export CARGO_PROFILE_RELEASE_LTO = false
FEATURES = @FEATURES@

%:
\tdh $@ --buildsystem=cargo

override_dh_auto_configure:
\ttest -f .cargo/config.toml
\ttest -d debian/missing-sources

override_dh_auto_build:
\tcargo build --offline --release -j1 --features $(FEATURES)

override_dh_auto_install:
\tinstall -D "$(CARGO_TARGET_DIR)/release/libgstgtk4.so" debian/tmp/usr/lib/$(DEB_HOST_MULTIARCH)/gstreamer-1.0/libgstgtk4.so

override_dh_auto_test:
ifeq (,$(filter nocheck,$(DEB_BUILD_OPTIONS)))
\tcargo test --offline --release -j1 --features $(FEATURES)
else
\t@echo "Skipping unit tests (DEB_BUILD_OPTIONS=nocheck)"
endif

override_dh_auto_clean:
\trm -rf -- target debian/cargo_home

override_dh_clean:
\t# Vendor Cargo.toml.orig files are authenticated source/checksum inputs.
\tdh_clean --exclude=debian/missing-sources

override_dh_shlibdeps:
\tdh_shlibdeps $(if $(GTK_DOVI_CORE_LIBDIR),-l$(GTK_DOVI_CORE_LIBDIR))
'''.replace("@FEATURES@", FEATURES)


class PreparationError(Exception):
    pass


def qualified_pipeline():
    """Use actual binary metadata, grouped by its independently built source."""
    expected = {
        "gst-plugins-base1.0": {
            "gstreamer1.0-gl", "gstreamer1.0-plugins-base", "libgstreamer-gl1.0-0",
            "libgstreamer-plugins-base1.0-0",
        },
        "gst-plugins-good1.0": {"gstreamer1.0-plugins-good"},
        "gst-plugins-bad1.0": {
            "gstreamer1.0-plugins-bad", "gstreamer1.0-plugins-extra",
        },
        "gst-libav1.0": {"gstreamer1.0-libav"},
    }
    families = json.loads((INPUT_DIR / "qualified-pipeline.json").read_text())["source_families"]
    if set(families) != set(expected):
        raise PreparationError("unrecognized qualified GStreamer source families")
    versions = {}
    for source, names in expected.items():
        family = families[source]
        if not family["source_version"] or set(family["binary_packages"]) != names:
            raise PreparationError(f"unrecognized binary inventory for {source}")
        for name, binary in family["binary_packages"].items():
            if not binary["version"] or not re.fullmatch(r"[0-9a-f]{64}", binary["deb_sha256"]):
                raise PreparationError(f"incomplete qualified binary metadata: {name}")
            versions[name] = binary["version"]
    return versions


def replace_once(text, old, new, label):
    count = text.count(old)
    if count != 1:
        raise PreparationError(f"{label}: expected one match, found {count}")
    return text.replace(old, new, 1)


def field_pattern(name):
    return re.compile(rf"^{re.escape(name)}:[^\n]*(?:\n[ \t][^\n]*)*", re.M)


def field_text(stanza, name):
    matches = list(field_pattern(name).finditer(stanza))
    if len(matches) != 1:
        raise PreparationError(f"{name}: expected one field, found {len(matches)}")
    return matches[0].group()


def field_value(stanza, name):
    return " ".join(field_text(stanza, name).split(":", 1)[1].split())


def replace_field(stanza, name, replacement):
    # Locate exactly one complete field; never consume following sibling fields.
    old = field_text(stanza, name)
    return replace_once(stanza, old, replacement, name)


def control_stanzas(text, source, expected_packages):
    stanzas = text.rstrip("\n").split("\n\n")
    if field_value(stanzas[0], "Source") != source:
        raise PreparationError(f"expected Source: {source}")
    packages = [field_value(stanza, "Package") for stanza in stanzas[1:]]
    if tuple(packages) != tuple(expected_packages):
        raise PreparationError(f"{source}: unexpected binary inventory {packages!r}")
    return stanzas


def gtk_control(original):
    qualified = qualified_pipeline()
    source, rust_sdk, plugin = control_stanzas(
        original, "rust-gst-plugin-gtk4", GTK_SOURCE_PACKAGES
    )
    # The excluded SDK stanza is named and validated above; no tail slicing.
    source = replace_field(source, "Build-Depends", "Build-Depends: " + ", ".join([
        "debhelper-compat (= 13)", "dh-sequence-cargo", "cargo:native", "rustc:native (>= 1.92)",
        "pkgconf", "libgtk-4-dev (>= 4.20)",
        "libgstreamer-plugins-base1.0-dev (>= 1.28.7)",
        f"libgstgtk-dovi-core-dev (= {CORE_VERSION})",
    ]))
    depends = field_text(plugin, "Depends")
    depends = replace_once(
        depends, " ${misc:Depends},",
        f" libgtk-4-1 (= {FIXED_GTK}),\n"
        f" gstreamer1.0-gl (= {qualified['gstreamer1.0-gl']}),\n"
        f" libgstreamer-gl1.0-0 (= {qualified['libgstreamer-gl1.0-0']}),\n"
        f" libgstreamer-plugins-base1.0-0 (= {qualified['libgstreamer-plugins-base1.0-0']}),\n"
        f" libgstgtk-dovi-core0 (= {CORE_VERSION}),\n ${{misc:Depends}},",
        "gtk plugin runtime dependencies",
    )
    plugin = replace_field(plugin, "Depends", depends)
    return source + "\n\n" + plugin + "\n"


def showtime_control(original):
    base = json.loads((INPUT_DIR / "consumer-releases.json").read_text())["releases"]["showtime"]["base"]
    build_pins = base["build_pins"]
    if (base["version"] != SHOWTIME_PINS_VERSION or build_pins["libgtk-4-1"] != FIXED_GTK
            or build_pins["gstreamer1.0-gtk-dovi"] != CORE_VERSION):
        raise PreparationError("Showtime source build does not match its recorded version and pins")
    sink_release = build_pins["gstreamer1.0-gtk4"]
    source, binary = control_stanzas(original, "showtime", ("showtime",))
    depends = field_text(binary, "Depends")
    depends = replace_once(
        depends, " gstreamer1.0-gtk4,",
        f" gstreamer1.0-gtk4 (= {sink_release}),\n"
        f" gstreamer1.0-gtk-dovi (= {CORE_VERSION}),\n"
        f" libgtk-4-1 (= {FIXED_GTK}),",
        "showtime sink dependencies",
    )
    depends = replace_once(
        depends, " gir1.2-gtk-4.0 (>= 4.20),",
        f" gir1.2-gtk-4.0 (>= {FIXED_GTK}),", "showtime GTK introspection",
    )
    for name in ("gstreamer1.0-gl", "gstreamer1.0-plugins-good"):
        depends = replace_once(
            depends, f" {name},", f" {name} (= {build_pins[name]}),",
            f"qualified {name}",
        )
    producer_lines = []
    for name in ("gstreamer1.0-plugins-base", "gstreamer1.0-plugins-bad", "gstreamer1.0-plugins-extra", "gstreamer1.0-libav"):
        if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", depends):
            raise PreparationError(f"unexpected existing producer dependency: {name}")
        producer_lines.append(f" {name} (= {build_pins[name]}),\n")
    depends = replace_once(
        depends, " ${gst-plugins-extra:Depends},",
        "".join(producer_lines) + " ${gst-plugins-extra:Depends},",
        "qualified producer families",
    )
    binary = replace_field(binary, "Depends", depends)
    return source + "\n\n" + binary + "\n"


def changelog(source, version, bullets, original, date="Sun, 08 Nov 2026 00:00:00 +0000"):
    entries = "".join(f"  * {line}\n" for line in bullets)
    return (f"{source} ({version}) unstable; urgency=medium\n\n" + entries +
            f"\n -- ROG HDR contributors <rog-hdr@invalid>  {date}\n\n" + original)


def pinned_inputs():
    manifest = json.loads((INPUT_DIR / "provenance.json").read_text())
    result = {}
    for label in ("gtk", "showtime"):
        result[label] = {}
        for name in INPUT_FILES:
            data = (INPUT_DIR / label / name).read_bytes()
            expected = manifest[label]["files_sha256"][name]
            if hashlib.sha256(data).hexdigest() != expected:
                raise PreparationError(f"modified input fixture: {label}/{name}")
            result[label][name] = data.decode()
    return result


def replay_showtime_source(source, filename, series, input_key, result_key, prepared_sha256=None):
    """Replay the pinned stages of a single Showtime source file in isolation."""
    patches = series["patches"]
    stages = [series[input_key]] + [item[result_key] for item in patches]
    if prepared_sha256:
        stages.append(prepared_sha256)
    current = (source / "showtime" / filename).read_bytes()
    digest = hashlib.sha256(current).hexdigest()
    if digest not in stages:
        raise PreparationError(f"unrecognized Showtime {filename}; use the pinned source or exact recorded patch stage")
    start = stages.index(digest)
    for item in patches:
        patch = Path(__file__).parent / item["file"]
        if hashlib.sha256(patch.read_bytes()).hexdigest() != item["sha256"]:
            raise PreparationError("modified Showtime source patch: " + item["file"])
    with tempfile.TemporaryDirectory(prefix=".showtime-source-", dir=source) as directory:
        staging = Path(directory)
        (staging / "showtime").mkdir()
        target = staging / "showtime" / filename
        target.write_bytes(current)
        for item in patches[start:]:
            result = subprocess.run(["patch", "--batch", "--fuzz=0", "-p1", "-i",
                                     str((Path(__file__).parent / item["file"]).resolve())],
                                    cwd=staging, capture_output=True, text=True)
            if result.returncode or hashlib.sha256(target.read_bytes()).hexdigest() != item[result_key]:
                raise PreparationError("Showtime exact source replay failed: " + item["file"])
        candidate = target.read_bytes()
    return candidate, digest, hashlib.sha256(candidate).hexdigest()


def replay_showtime_files(source, prepared, record, later=None):
    """Replay one recorded patch over several Showtime files.

    `prepared` holds files that earlier stages produced; the rest are read from
    the source tree. `later` maps a file to the digest that the following stage
    gives it, so that a finished tree can be prepared again.
    """
    later = later or {}
    patch = Path(__file__).parent / record["file"]
    if hashlib.sha256(patch.read_bytes()).hexdigest() != record["sha256"]:
        raise PreparationError("modified Showtime source patch: " + record["file"])
    outputs, changed = {}, []
    for name, stage in record["files"].items():
        data = prepared[name] if name in prepared else (source / "showtime" / name).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest == stage["input_sha256"]:
            changed.append(name)
        elif digest not in (stage["result_sha256"], later.get(name)):
            raise PreparationError(f"unrecognized Showtime {name}; use the exact recorded source stage")
        outputs[name] = data
    if changed:
        with tempfile.TemporaryDirectory(prefix=".showtime-files-", dir=source) as directory:
            staging = Path(directory)
            for name in changed:
                target = staging / "showtime" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(outputs[name])
            result = subprocess.run(["git", "apply", *(f"--include=showtime/{name}" for name in changed),
                                     str(patch.resolve())], cwd=staging, capture_output=True, text=True,
                                    env={**os.environ, "GIT_CEILING_DIRECTORIES": str(staging.parent)})
            if result.returncode:
                raise PreparationError("Showtime exact source replay failed: " + record["file"])
            for name in changed:
                data = (staging / "showtime" / name).read_bytes()
                if hashlib.sha256(data).hexdigest() != record["files"][name]["result_sha256"]:
                    raise PreparationError(f"unexpected Showtime replay result: {name}")
                outputs[name] = data
    return outputs


def showtime_source_candidate(source):
    provenance = json.loads((INPUT_DIR / "provenance.json").read_text())["showtime"]
    play = provenance["source_series"]
    mpris = provenance["mpris_series"]
    subtitles = provenance["subtitle_startup"]
    spinner = provenance["invisible_spinner"]
    play_bytes, play_input, _ = replay_showtime_source(
        source, "play.py", play, "upstream_play_sha256", "result_play_sha256",
        subtitles["files"]["play.py"]["result_sha256"])
    mpris_bytes, mpris_input, mpris_output = replay_showtime_source(
        source, "mpris.py", mpris, "upstream_mpris_sha256", "result_mpris_sha256")
    outputs = replay_showtime_files(
        source, {"play.py": play_bytes}, subtitles,
        later={name: stage["result_sha256"] for name, stage in spinner["files"].items()})
    outputs.update(replay_showtime_files(source, outputs, spinner))
    receipt = {
        "input_play_sha256": play_input,
        "output_play_sha256": hashlib.sha256(outputs["play.py"]).hexdigest(),
        "source_version": SHOWTIME_VERSION,
        "patches": play["patches"],
        "upstream_play_sha256": play["upstream_play_sha256"],
        "subtitle_startup": subtitles,
        "invisible_spinner": spinner,
        "mpris": {
            "input_sha256": mpris_input,
            "output_sha256": mpris_output,
            "upstream_sha256": mpris["upstream_mpris_sha256"],
            "patches": mpris["patches"],
        },
    }
    outputs["mpris.py"] = mpris_bytes
    return outputs, receipt


def require_known_current(path, original, generated, *prior):
    if not path.is_file():
        raise PreparationError(f"missing source input: {path}")
    if path.read_text() not in (original, generated, *prior):
        raise PreparationError(
            f"unrecognized edits in {path}; review them, then restore the pinned "
            "original before preparation (including when migrating the old recipe)"
        )


def prepare(workspace, showtime_only=False):
    inputs = pinned_inputs()
    gtk = workspace / "source"
    showtime = workspace / "showtime-50.0"
    backups = workspace / "package-originals"
    showtime_candidate, showtime_receipt = showtime_source_candidate(showtime)
    previous_showtime_changelog = changelog(
        "showtime", "50.0-2+rogdv5.16",
        ["Bind Dolby streams to their native surface target and HDR lease.",
         "Require the matching sink and mapper with paused overlay preservation.",
         "Start the shared producer with an explicit SDR destination.",
         "Preserve overlay composition features through the RGBA precision filter.",
         "Pair with GTK 4.24.1+ds-1+rogdv6 normal image colour.",
         "Require the matching GstPlay paused-subtitle refresh through exact bad/extra dependencies.",
         "Expose the loaded MPRIS track and honor exact absolute seeks for that track."],
        inputs["showtime"]["changelog"], date="Sat, 28 Nov 2026 10:30:00 +0000")
    released_showtime_changelog = changelog(
        "showtime", "50.0-2+rogdv5.18",
        ["Wait for the current GstPlay URI and subtitle stream inventory before\n"
         "    applying the default subtitle selection, including after rapid opens.",
         "Preserve the current selection when a delayed menu rebuild has no tracks."],
        previous_showtime_changelog, date="Sat, 28 Nov 2026 23:13:16 +0000")
    outputs = {
        gtk / "debian/control": gtk_control(inputs["gtk"]["control"]),
        gtk / "debian/rules": GTK_RULES,
        gtk / "debian/changelog": changelog(
            "rust-gst-plugin-gtk4", GTK_VERSION, [
                "Preserve native 16-bit mapped pictures and retarget visible paused frames.",
                "Publish completed pictures to each view's declared HDR or SDR destination.",
                "Build full plugin features offline from the Ubuntu vendored source.",
                "Pair with GTK 4.24.1+ds-1+rogdv6 normal image colour.",
                "Refresh exact GStreamer dependencies after the Ubuntu security rebase.",
            ], inputs["gtk"]["changelog"], date="Fri, 20 Nov 2026 14:00:00 +0000"),
        showtime / "debian/control": showtime_control(inputs["showtime"]["control"]),
        showtime / "debian/rules": inputs["showtime"]["rules"],
        showtime / "debian/changelog": changelog(
            "showtime", SHOWTIME_VERSION,
            ["Unmap the buffering spinner while it is invisible, so that it no longer\n"
             "    keeps the frame clock running during playback."],
            released_showtime_changelog, date="Sat, 02 Jan 2027 18:30:00 +0000"),
    }
    sources = [("showtime", showtime)] if showtime_only else [("gtk", gtk), ("showtime", showtime)]
    if showtime_only:
        outputs = {path: value for path, value in outputs.items() if path.is_relative_to(showtime)}
    # Complete all validation before creating backups or changing source files.
    for label, source in sources:
        for name in INPUT_FILES:
            original = inputs[label][name]
            path = source / "debian" / name
            prior = ((previous_showtime_changelog, released_showtime_changelog)
                     if label == "showtime" and name == "changelog" else ())
            require_known_current(path, original, outputs[path], *prior)
            backup = backups / f"{label}-{name}"
            if backup.exists() and backup.read_text() != original:
                raise PreparationError(f"unrecognized original backup: {backup}")
    if not showtime_only:
        cargo_config = gtk / ".cargo/config.toml"
        if cargo_config.exists() and cargo_config.read_text() != CARGO_CONFIG:
            raise PreparationError(f"unexpected Cargo source configuration: {cargo_config}")
        shlibs = gtk / "debian/shlibs.local"
        shlibs_text = shlibs.read_text() if shlibs.exists() else ""
        core_line = f"libgstgtkdovicore 0 libgstgtk-dovi-core0 (= {CORE_VERSION})"
        existing = [line for line in shlibs_text.splitlines()
                    if re.match(r"^libgstgtkdovicore\s", line)]
        if existing not in ([], [core_line]):
            raise PreparationError(f"unexpected core shlibs declaration: {shlibs}")
        if not existing:
            shlibs_text = shlibs_text.rstrip("\n") + ("\n" if shlibs_text else "") + core_line + "\n"
        outputs[cargo_config] = CARGO_CONFIG
        outputs[shlibs] = shlibs_text

    for filename, data in showtime_candidate.items():
        (showtime / "showtime" / filename).write_bytes(data)
    (workspace / "showtime-source-preparation.json").write_text(json.dumps(showtime_receipt, indent=2) + "\n")
    backups.mkdir(exist_ok=True)
    for label, source in sources:
        for name in INPUT_FILES:
            backup = backups / f"{label}-{name}"
            if not backup.exists():
                # Current input can already equal a generated file on rerun.
                backup.write_text(inputs[label][name])
                shutil.copymode(source / "debian" / name, backup)
    for path, text in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    for _, source in sources:
        (source / "debian/rules").chmod(0o755)
    inventory = {
        "outputs": {label: OUTPUT_INVENTORY[label] for label, _ in sources},
        "showtime_source": showtime_receipt,
        "source_metadata_sha256": {
            str(path.relative_to(workspace)): hashlib.sha256(text.encode()).hexdigest()
            for path, text in outputs.items()
        },
    }
    (workspace / "package-output-inventory.json").write_text(json.dumps(inventory, indent=2) + "\n")
    print("Prepared declared " + ("Showtime" if showtime_only else "GTK plugin and Showtime") + " binary outputs from pinned Ubuntu inputs.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--showtime-only", action="store_true", help="prepare only Showtime source and packaging")
    args = parser.parse_args()
    try:
        prepare(args.workspace.resolve(), showtime_only=args.showtime_only)
    except (PreparationError, OSError, ValueError) as error:
        parser.exit(1, f"package preparation refused: {error}\n")


if __name__ == "__main__":
    main()
