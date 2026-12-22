#!/usr/bin/env python3
"""Walk a Matroska file's video blocks without reading the pictures.

mkv_blocks.py scan FILE            timestamp facts for the whole title (JSON)
mkv_blocks.py same-time IN OUT N   copy with block N+1 given block N's time
mkv_blocks.py no-el IN OUT N       copy with block N's enhancement NALs hidden
"""
import collections, json, os, sys, time

MASTER = {0x18538067, 0x1F43B675, 0xA0, 0x1654AE6B, 0xAE, 0x1549A966}


class Reader:
    def __init__(self, path, window=65536):
        self.fd = os.open(path, os.O_RDONLY)
        self.size = os.fstat(self.fd).st_size
        if hasattr(os, "posix_fadvise"):
            os.posix_fadvise(self.fd, 0, 0, os.POSIX_FADV_RANDOM)
        self.window, self.at, self.buf, self.read = window, 0, b"", 0

    def get(self, pos, n):
        if not (self.at <= pos and pos + n <= self.at + len(self.buf)):
            self.at, self.buf = pos, os.pread(self.fd, max(n, self.window), pos)
            self.read += len(self.buf)
        return self.buf[pos - self.at:pos - self.at + n]


def vint(b, i, keep):
    n = 1
    while not b[i] & (0x80 >> (n - 1)):
        n += 1
    v = int.from_bytes(b[i:i + n], "big")
    return (v if keep else v & ((1 << 7 * n) - 1)), n


def blocks(r):
    """Yield (time, position of the 16-bit relative time, data start, data end)."""
    pos, cluster, video, entry = 0, 0, None, {}
    while pos < r.size:
        h = r.get(pos, 12)
        if len(h) < 2:
            break
        ident, a = vint(h, 0, True)
        size, b = vint(h, a, False)
        body = pos + a + b
        unknown = size == (1 << 7 * b) - 1
        if ident in MASTER:
            if ident == 0xAE:
                entry = {}
            pos = body
            continue
        if unknown:
            raise ValueError("unknown size at %d" % pos)
        if ident == 0xE7:
            cluster = int.from_bytes(r.get(body, size), "big")
        elif ident == 0xD7:
            entry["n"] = int.from_bytes(r.get(body, size), "big")
        elif ident == 0x83:
            entry["type"] = r.get(body, 1)[0]
        elif ident == 0x86:
            entry["codec"] = r.get(body, size)
        elif ident in (0xA3, 0xA1):
            track, t = vint(r.get(body, 8), 0, False)
            if track == video:
                rel = int.from_bytes(r.get(body + t, 2), "big", signed=True)
                yield cluster + rel, body + t, body + t + 3, body + size
        if video is None and entry.get("type") == 1 and entry.get("codec", b"").startswith(b"V_MPEGH"):
            video = entry.get("n")
        pos = body + size


def scan(path):
    r, start = Reader(path), time.time()
    times = [b[0] for b in blocks(r)]
    order = sorted(times)
    gaps = collections.Counter(b - a for a, b in zip(order, order[1:]))
    return {"file": os.path.basename(path), "video_blocks": len(times),
            "distinct_times": len(set(times)), "repeated_times": len(times) - len(set(times)),
            "smallest_gap": min(gaps), "largest_gap": max(gaps), "gaps": gaps.most_common(6),
            "first": order[0], "last": order[-1], "bytes_read": r.read, "file_bytes": r.size,
            "seconds": round(time.time() - start, 1)}


def edit(kind, src, dst, n):
    data = bytearray(open(src, "rb").read())
    found = list(blocks(Reader(src)))
    if kind == "same-time":
        delta = found[n][0] - found[n + 1][0]
        at = found[n + 1][1]
        rel = int.from_bytes(data[at:at + 2], "big", signed=True) + delta
        data[at:at + 2] = rel.to_bytes(2, "big", signed=True)
    else:
        _, _, p, end = found[n]
        while p < end:
            size = int.from_bytes(data[p:p + 4], "big")
            if data[p + 4] >> 1 & 63 == 63:
                data[p + 4] = data[p + 4] & 0x81 | 41 << 1   # reserved type: ignored
            p += 4 + size
    open(dst, "wb").write(data)


if __name__ == "__main__":
    if sys.argv[1] == "scan":
        print(json.dumps(scan(sys.argv[2])))
    else:
        edit(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]))
