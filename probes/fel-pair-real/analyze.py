#!/usr/bin/env python3
"""Judge one mpv run from the picture trace and mpv's verbose log."""
import collections, json, re, sys

NOPTS = -(1 << 63)


def analyze(trace, log):
    decoders, live = [], {}
    for line in trace:
        f = line.split()
        s = int(f[1])
        d = live.get(s)
        if d is None:
            d = live[s] = {"send": {}, "wrapped": 0, "segments": [[]], "fmt": set()}
            decoders.append(d)
        if f[0] == "S":
            d["send"][int(f[2])] = (int(f[3]), f[6], int(f[8], 16) if len(f) > 8 else 0)
            d["wrapped"] += int(f[5])
        elif f[0] == "R":
            d["segments"][-1].append((int(f[2]), int(f[3])))
            d["fmt"].add(f[4])
        elif f[0] == "F":
            d["segments"].append([])
        elif f[0] == "X":
            live.pop(s)
    out = collections.Counter()
    base = [d for d in decoders if d["wrapped"]]
    enh = [d for d in decoders if not d["wrapped"] and d["send"]]
    out["base_decoders"], out["enhancement_decoders"] = len(base), len(enh)
    # Every packet of one layer: timestamp -> AU identities ever seen with it.
    seen, player = {}, {"bl": collections.defaultdict(set), "el": collections.defaultdict(set)}
    for name, group in (("bl", base), ("el", enh)):
        ids = collections.defaultdict(set)
        for d in group:
            out[name + "_packets"] += len(d["send"])
            for pts, ident, own in d["send"].values():
                out[name + "_packets_without_player_id"] += not own
                if own:
                    player[name][own].add(ident)
                out[name + "_packets_without_pts"] += pts == NOPTS
                out[name + "_packets_without_identity"] += int(ident, 16) == 0
                ids[pts].add(ident)
            for seg in d["segments"]:
                out[name + "_decoded"] += len(seg)
                for n, pts in seg:
                    if n not in d["send"]:
                        out[name + "_decoded_untraced"] += 1
                    elif pts != d["send"][n][0]:
                        out[name + "_decoded_pts_changed"] += 1
                out[name + "_out_of_order"] += sum(a[1] > b[1] for a, b in zip(seg, seg[1:]))
        seen[name] = ids
        out[name + "_pts_on_two_pictures"] = sum(len(v) > 1 for v in ids.values())
    common = seen["bl"].keys() & seen["el"].keys()
    out["pts_in_both_layers"] = len(common)
    # A wrong pair waiting to happen for a filter that joins equal timestamps.
    out["equal_pts_different_picture"] = sum(seen["bl"][p] != seen["el"][p] for p in common)
    # The same check on the identity the player itself gave each packet.
    both = player["bl"].keys() & player["el"].keys()
    out["player_ids_in_both_layers"] = len(both)
    out["player_id_different_picture"] = sum(
        len(player["bl"][i] | player["el"][i]) != 1 for i in both)
    text = "\n".join(log)
    for why in ("el_eof", "el_newer", "queue_full", "no_identity"):
        out["base_only_" + why] = len(re.findall(r"emitting BL \S+ alone \(" + why, text))
    # A precise seek discards what comes before its target; the rest is shown.
    target = None
    for line in log:
        m = re.search(r"hr-seek, skipping to (\S+)", line)
        if m:
            target = float(m[1])
        elif "queuing seek to" in line:
            target = None
        m = re.search(r"emitting BL (\S+) alone", line)
        if m:
            shown = target is None or float(m[1]) >= target - 0.005
            out["base_only_shown" if shown else "base_only_before_target"] += 1
    out["base_only_warnings"] = text.count("Showing base layer only")
    out["stale_el_dropped"] = text.count("dropping stale EL")
    out["seeks_done"] = max(0, text.count("RESTART ") - 1)
    out["made_up_pts"] = text.count("No video PTS")
    out["split_failures"] = text.count("dovi_split: BSF")
    res = dict(out)
    res["formats"] = sorted({x for d in decoders for x in d["fmt"]})
    res["alone_lines"] = [l for l in log if "emitting BL" in l][:12]
    return res


if __name__ == "__main__":
    with open(sys.argv[1]) as t, open(sys.argv[2], errors="replace") as l:
        print(json.dumps(analyze(t, l.read().splitlines()), sort_keys=True))
