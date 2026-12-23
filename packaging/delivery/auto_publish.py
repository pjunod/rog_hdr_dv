#!/usr/bin/env python3
"""Publish merged project releases without handing out the signing account.

Two accounts on the repository host share the work:

    auto_publish.py intake STATE    as the restricted intake account
    auto_publish.py publish STATE READY   as the aptly account

`intake` can read the project forge and nothing else. For each release channel
with an `automatic` entry it takes the newest release of that one source,
checks where it came from, downloads it and leaves it in STATE/ready.

`publish` has no network. It copies each new bundle out of READY, repeats
every package check on its own copy, allows only the channel's automatic
source, and runs the ordinary publisher locally. STATE/handled.json records
one final outcome per release tag, so a release is never offered twice: after
a rollback the older snapshot stays live until a newer release arrives.
"""

import argparse
import datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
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
KEEP_READY = 3


class Waiting(Exception):
    """The release may still become acceptable."""


def automatic_channels(manifest):
    return {project: channel for project, channel in manifest.get("release_channels", {}).items()
            if "automatic" in channel}


def automatic_binaries(manifest, project, channel):
    source = channel["automatic"]["source"]
    return next(set(entry["binaries"]) for entry in manifest["packages"]
                if entry["source"] == source and entry["project"] == project)


def moment(text):
    value = datetime.datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise ValueError(f"timestamp without a zone: {text!r}")
    return value


def newest_release(releases, channel, binaries):
    """The newest published release that carries only the automatic source."""
    candidates = []
    for release in releases:
        names = {asset["name"].split("_", 1)[0] for asset in release["assets"]
                 if asset["name"].endswith(".deb")}
        if not release["draft"] and release["tag_name"].startswith(channel["tag_prefix"]) and names == binaries:
            candidates.append(release)
    return max(candidates, key=lambda release: moment(release["created_at"]), default=None)


def check_origin(get, channel, release):
    """Return the provenance of a release built by CI from a merged pull request."""
    rules, tag = channel["automatic"], release["tag_name"]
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
            if run["workflow_id"] == rules["workflow"] and run["commit_sha"] == commit
            and run["prettyref"] == "main" and not run["is_fork_pull_request"]]
    uploads = [moment(asset["created_at"]) for asset in release["assets"]]
    for run in runs:
        # A file attached or replaced by hand falls outside its build.
        if run["status"] == "success" and all(
                moment(run["started"]) <= upload <= moment(run["stopped"]) for upload in uploads):
            return {"source_commit": commit, "pull_request": pull["number"], "run": run["id"]}
    if any(run["status"] in ("running", "waiting", "blocked") for run in runs):
        raise Waiting(f"{tag}: its build is still running")
    raise ValueError(f"{tag}: no successful {rules['workflow']} run on main uploaded these files")


def intake(manifest, state, server, token):
    ready, incoming = state / "ready", state / "incoming"
    ready.mkdir(mode=0o750, exist_ok=True)
    shutil.rmtree(incoming, ignore_errors=True)
    incoming.mkdir(mode=0o700)
    failed = False
    for project, channel in sorted(automatic_channels(manifest).items()):
        try:
            _, api, request, _ = forgejo_release.project_release_api(manifest, project, server, token)

            def get(path):
                with request(api + path) as response:
                    return json.load(response)

            release = newest_release(get("/releases?limit=50"), channel,
                                     automatic_binaries(manifest, project, channel))
            if release is None:
                continue
            target = ready / f"{project}--{release['tag_name']}"
            if target.exists():
                continue
            origin = check_origin(get, channel, release)
            bundle = incoming / project
            forgejo_release.retrieve(manifest, project, release["tag_name"], bundle, server, token,
                                     expected_commit=origin["source_commit"])
            (bundle / "origin.json").write_text(json.dumps(origin, sort_keys=True) + "\n", encoding="utf-8")
            for path in bundle.iterdir():
                path.chmod(0o640)
            bundle.chmod(0o750)
            bundle.rename(target)
            print(f"ready: {target.name}")
            previous = sorted((path for path in ready.glob(f"{project}--*") if path != target),
                              key=lambda path: path.stat().st_mtime, reverse=True)
            for path in previous[KEEP_READY - 1:]:
                shutil.rmtree(path)
        except Waiting as reason:
            print(f"waiting: {reason}")
        except (KeyError, OSError, TypeError, ValueError) as error:
            print(f"{project}: {type(error).__name__}: {error}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


def copy_bundle(source, destination):
    """Copy regular files only, so later changes by the intake account do not matter."""
    destination.mkdir(mode=0o700)
    for name in sorted(os.listdir(source)):
        descriptor = os.open(source / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream, (destination / name).open("xb") as output:
            status = os.fstat(stream.fileno())
            if not stat.S_ISREG(status.st_mode) or status.st_size > MAX_FILE:
                raise ValueError(f"{name} is not an acceptable release file")
            shutil.copyfileobj(stream, output)


def publish_bundle(manifest, project, tag, bundle, remote):
    channel = automatic_channels(manifest)[project]
    paths = sorted(bundle.glob("*.deb"))
    hashes = publish.verify_release_receipt(bundle, paths, manifest, project, required=True)
    receipt = json.loads((bundle / "release.json").read_text(encoding="utf-8"))
    debs = [delivery.Deb(path) for path in paths]
    if {deb.name for deb in debs} != automatic_binaries(manifest, project, channel):
        raise ValueError("only the channel's automatic source may be published this way")
    if receipt["tag"] != tag or forgejo_release.package_tag(manifest, project, channel, debs) != tag:
        raise ValueError("bundle, receipt and package version name different releases")
    return receipt, publish.publish(manifest, project, debs, remote, release_hashes=hashes)


def publish_ready(manifest, state, ready, remote):
    record = state / "handled.json"
    handled = json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}
    failed = False
    for source in sorted(ready.iterdir(), key=lambda path: path.lstat().st_mtime):
        project, separator, tag = source.name.partition("--")
        if not separator or project not in automatic_channels(manifest) or source.name in handled:
            continue
        with tempfile.TemporaryDirectory(prefix="bundle-", dir=state) as temporary:
            try:
                bundle = Path(temporary) / "bundle"
                copy_bundle(source, bundle)
                origin = json.loads((bundle / "origin.json").read_text(encoding="utf-8"))
                receipt, snapshot = publish_bundle(manifest, project, tag, bundle, remote)
                outcome = {"outcome": "served", "snapshot": snapshot, "receipt": receipt, "origin": origin}
            except (publish.Rejected, KeyError, TypeError, ValueError) as error:
                outcome = {"outcome": "refused", "reason": f"{type(error).__name__}: {error}"}
                failed = True
            except (OSError, RuntimeError) as error:
                print(f"{source.name}: will retry: {error}", file=sys.stderr)
                failed = True
                continue
        outcome["time"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        handled[source.name] = outcome
        partial = record.with_suffix(".tmp")
        partial.write_text(json.dumps(handled, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        partial.replace(record)
        print(f"{source.name}: {outcome['outcome']} {outcome.get('snapshot') or outcome['reason']}")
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
