#!/usr/bin/env python3
"""Publish merged project releases without handing out the signing account.

Two accounts on the repository host share the work:

    auto_publish.py intake STATE    as the restricted intake account
    auto_publish.py publish STATE READY   as the aptly account

`intake` can read the project forge and nothing else. For each release channel
with an `automatic` entry it takes the highest-versioned release of each listed
source, checks where it came from, downloads it and leaves it in STATE/ready.

`publish` has no network. It copies each new bundle out of READY, repeats
every package check on its own copy, allows only one of the channel's automatic
sources, and runs the ordinary publisher locally. STATE/handled.json records
one outcome per release tag, starting just before the live snapshot changes, so
a release is never published twice: after a rollback the older snapshot stays
live until a newer release arrives, even if the first run was interrupted.
"""

import argparse
import datetime
import functools
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import delivery  # noqa: E402
import publish  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "forgejo_release", Path(__file__).resolve().parent / "forgejo-release.py")
forgejo_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(forgejo_release)

# publish.Remote runs `<ssh> <host> <command>`; this runs the command here.
LOCAL_SHELL = "sh -c 'exec sh -c \"$1\"'"
MAX_FILE = 1 << 30
MAX_FILES = 64
KEEP_READY = 3


class Waiting(Exception):
    """The release may still become acceptable."""


def automatic_channels(manifest):
    return {project: channel for project, channel in manifest.get("release_channels", {}).items()
            if "automatic" in channel}


def automatic_binaries(manifest, project, source):
    return next(set(entry["binaries"]) for entry in manifest["packages"]
                if entry["source"] == source and entry["project"] == project)


def moment(text):
    value = datetime.datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise ValueError(f"timestamp without a zone: {text!r}")
    return value


def dpkg_newer(left, right):
    result = subprocess.run(["dpkg", "--compare-versions", left, "gt", right], check=False).returncode
    if result not in (0, 1):
        raise RuntimeError("dpkg could not compare the release versions")
    return result == 0


def tag_version(tag, channel):
    """Undo forgejo_release.package_tag's encoding."""
    return re.sub("_([uct])", lambda match: {"u": "_", "c": ":", "t": "~"}[match[1]],
                  tag[len(channel["tag_prefix"]):])


def newest_release(releases, channel, binaries, newer=dpkg_newer):
    """The highest-versioned published release that carries exactly these binaries."""
    candidates = []
    for release in releases:
        names = {asset["name"].split("_", 1)[0] for asset in release["assets"]
                 if asset["name"].endswith(".deb")}
        if not release["draft"] and release["tag_name"].startswith(channel["tag_prefix"]) and names == binaries:
            candidates.append(release)
    version = functools.partial(tag_version, channel=channel)
    return functools.reduce(lambda best, item: item if best is None or newer(
        version(item["tag_name"]), version(best["tag_name"])) else best, candidates, None)


def check_origin(get, channel, source, release):
    """Return the provenance of a release built by CI from a merged pull request."""
    rules, tag = channel["automatic"], release["tag_name"]
    workflow = rules["sources"][source]
    commit = get(f"/tags/{quote(tag, safe='')}")["commit"]["sha"]
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError(f"{tag} does not resolve to a Git commit")
    pull = get(f"/commits/{commit}/pull")
    if (pull.get("merged") is not True or pull["merge_commit_sha"] != commit
            or pull["base"]["ref"] != "main" or pull["base"]["repo"]["full_name"] != channel["repository"]):
        raise ValueError(f"{tag} was not built from a pull request merged into main")
    if get(f"/compare/main...{commit}")["total_commits"] != 0:
        raise ValueError(f"{tag} is not on main")
    if check := rules.get("pull_request_check"):
        states = {item["context"]: item["status"]
                  for item in get(f"/commits/{pull['head']['sha']}/status")["statuses"] or []}
        if states.get(check) != "success":
            raise ValueError(f"{tag}: pull request {pull['number']} did not pass {check!r}")
    runs = [run for run in get(f"/actions/runs?head_sha={commit}&limit=50")["workflow_runs"] or []
            if run["workflow_id"] == workflow and run["commit_sha"] == commit
            and run["prettyref"] == "main" and not run["is_fork_pull_request"]]
    uploads = [moment(asset["created_at"]) for asset in release["assets"]]
    for run in runs:
        # A file attached or replaced by hand falls outside its build.
        if run["status"] == "success" and all(
                moment(run["started"]) <= upload <= moment(run["stopped"]) for upload in uploads):
            return {"source_commit": commit, "pull_request": pull["number"], "run": run["id"]}
    if any(run["status"] in ("running", "waiting", "blocked") for run in runs):
        raise Waiting(f"{tag}: its build is still running")
    raise ValueError(f"{tag}: no successful {workflow} run on main uploaded these files")


def asset_identity(release):
    return sorted((asset["id"], asset["name"], asset["size"], asset["created_at"]) for asset in release["assets"])


def intake(manifest, state, server, token):
    ready, incoming = state / "ready", state / "incoming"
    ready.mkdir(mode=0o750, exist_ok=True)
    shutil.rmtree(incoming, ignore_errors=True)
    incoming.mkdir(mode=0o700)
    failed = False
    current = set()
    # Sources are fetched, and so published, in the order the manifest lists them.
    for project, channel, source in [(project, channel, source)
                                     for project, channel in sorted(automatic_channels(manifest).items())
                                     for source in channel["automatic"]["sources"]]:
        try:
            _, api, request, _ = forgejo_release.project_release_api(manifest, project, server, token)

            def get(path):
                with request(api + path) as response:
                    return json.load(response)

            release = newest_release(get("/releases?limit=50"), channel,
                                     automatic_binaries(manifest, project, source))
            if release is None:
                continue
            target = ready / f"{project}--{release['tag_name']}"
            current.add(target)
            if target.exists():
                continue
            origin = check_origin(get, channel, source, release)
            bundle = incoming / source
            forgejo_release.retrieve(manifest, project, release["tag_name"], bundle, server, token,
                                     expected_commit=origin["source_commit"])
            if asset_identity(get(f"/releases/tags/{quote(release['tag_name'], safe='')}")) != asset_identity(release):
                raise ValueError(f"{release['tag_name']}: its files changed during the download")
            (bundle / "origin.json").write_text(json.dumps(origin, sort_keys=True) + "\n", encoding="utf-8")
            for path in bundle.iterdir():
                path.chmod(0o640)
            bundle.chmod(0o750)
            bundle.rename(target)
            print(f"ready: {target.name}")
        except Waiting as reason:
            print(f"waiting: {reason}")
        except Exception as error:  # one bad release must not stop the others
            print(f"{project} {source}: {type(error).__name__}: {error}", file=sys.stderr)
            failed = True
    # Old bundles go; a source's newest one stays however old it is.
    for project in automatic_channels(manifest):
        previous = sorted((path for path in ready.glob(f"{project}--*") if path not in current),
                          key=lambda path: path.stat().st_mtime, reverse=True)
        for path in previous[KEEP_READY - 1:]:
            shutil.rmtree(path)
    return 1 if failed else 0


def copy_bundle(source, destination):
    """Copy regular files only, so later changes by the intake account do not matter."""
    destination.mkdir(mode=0o700)
    directory = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        names = sorted(os.listdir(directory))
        if len(names) > MAX_FILES:
            raise ValueError("the bundle has too many files")
        for name in names:
            if not stat.S_ISREG(os.stat(name, dir_fd=directory, follow_symlinks=False).st_mode):
                raise ValueError(f"{name} is not an ordinary file")
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(descriptor, "rb") as stream, (destination / name).open("xb") as output:
                remaining = MAX_FILE
                while block := stream.read(1 << 20):
                    remaining -= len(block)
                    if remaining < 0:
                        raise ValueError(f"{name} is too large")
                    output.write(block)
    finally:
        os.close(directory)


def publish_bundle(manifest, project, tag, bundle, remote, note_switch):
    channel = automatic_channels(manifest)[project]
    paths = sorted(bundle.glob("*.deb"))
    hashes = publish.verify_release_receipt(bundle, paths, manifest, project, required=True)
    receipt = json.loads((bundle / "release.json").read_text(encoding="utf-8"))
    debs = [delivery.Deb(path) for path in paths]
    if {deb.name for deb in debs} not in [automatic_binaries(manifest, project, source)
                                          for source in channel["automatic"]["sources"]]:
        raise ValueError("only one of the channel's automatic sources may be published this way")
    if receipt["tag"] != tag or forgejo_release.package_tag(manifest, project, channel, debs) != tag:
        raise ValueError("bundle, receipt and package version name different releases")
    return receipt, publish.publish(manifest, project, debs, remote, release_hashes=hashes,
                                    note_switch=note_switch)


def timestamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def publish_ready(manifest, state, ready, remote):
    record = state / "handled.json"
    handled = json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}
    failed = False

    def save():
        partial = record.with_suffix(".tmp")
        with partial.open("w", encoding="utf-8") as stream:
            stream.write(json.dumps(handled, indent=2, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        partial.replace(record)

    # An interrupted run may have been rolled back since, so it is settled here
    # and never repeated.
    for name, entry in handled.items():
        if entry["outcome"] == "switching":
            repository = manifest["repository"]
            active = publish.published_snapshot(remote, repository["distribution"], repository["component"])
            entry["outcome"] = "served" if active == entry["snapshot"] else "held"
            save()
            print(f"{name}: an earlier run was interrupted; {entry['outcome']}", file=sys.stderr)
            failed = True

    held_up = set()
    for source in sorted(ready.iterdir(), key=lambda path: path.lstat().st_mtime):
        name = source.name
        project, separator, tag = name.partition("--")
        if not separator or project not in automatic_channels(manifest) or name in handled:
            continue
        if project in held_up:  # a later source may depend on the one that will be retried
            continue

        def note_switch(snapshot):
            if snapshot is None:
                del handled[name]
            else:
                handled[name] = {"outcome": "switching", "snapshot": snapshot, "time": timestamp()}
            try:
                save()
            except OSError:
                handled.pop(name, None)  # nothing was switched, so the release can be retried
                raise

        with tempfile.TemporaryDirectory(prefix="bundle-", dir=state) as temporary:
            try:
                bundle = Path(temporary) / "bundle"
                copy_bundle(source, bundle)
                origin = json.loads((bundle / "origin.json").read_text(encoding="utf-8"))
                receipt, snapshot = publish_bundle(manifest, project, tag, bundle, remote, note_switch)
                outcome = {"outcome": "served", "snapshot": snapshot, "receipt": receipt, "origin": origin}
            except (OSError, RuntimeError) as error:
                failed = True
                if not isinstance(error, (publish.Rejected, RecursionError)):
                    action = "interrupted during the switch" if name in handled else "will retry"
                    print(f"{name}: {action}: {error}", file=sys.stderr)
                    held_up.add(project)
                    continue
                outcome = {"outcome": "refused", "reason": f"{type(error).__name__}: {error}"}
            except Exception as error:  # a malformed bundle is final and must not block the next one
                failed = True
                outcome = {"outcome": "refused", "reason": f"{type(error).__name__}: {error}"}
        handled[name] = {**outcome, "time": timestamp()}
        save()
        print(f"{name}: {outcome['outcome']} {outcome.get('snapshot') or outcome['reason']}")
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", default=str(delivery.MANIFEST))
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("intake").add_argument("state", type=Path)
    signer = modes.add_parser("publish")
    signer.add_argument("state", type=Path)
    signer.add_argument("ready", type=Path)
    args = parser.parse_args()
    manifest = delivery.load_manifest(args.manifest)
    if errors := delivery.validate(manifest):
        sys.exit("manifest is invalid:\n" + "\n".join(errors))
    if args.mode == "intake":
        token = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "forgejo-token").read_text(encoding="ascii").strip()
        return intake(manifest, args.state, os.environ["ROG_APT_FORGEJO_URL"], token)
    return publish_ready(manifest, args.state, args.ready,
                         publish.Remote("local", ssh=os.environ.get("ROG_APT_SSH", LOCAL_SHELL)))


if __name__ == "__main__":
    raise SystemExit(main())
