#!/usr/bin/env python3
"""The public part of the TV-led Dolby Vision tunnel, and a capture analyser.

    dv_tunnel.py WIDTH HEIGHT FRAME.rgb [FRAME.rgb ...]

Each FRAME is one raw 8-bit RGB frame (3 bytes a pixel, R G B) captured
bit-exact from a licensed source. The report says what the capture settles of
the parts that no public source gives. docs/DV_HDMI_TUNNEL.md has the layout,
its sources and the open points; this file implements only stated facts:

- a 12-bit 4:2:2 pixel pair becomes R = C[11:4], G = Y[11:4],
  B = C[3:0] << 4 | Y[3:0], with Cb on even pixels and Cr on odd ones;
- bit i of the metadata replaces bit 0 of the chroma sample of pixel i in
  raster order, which is bit 4 of B; bytes go in order, high bit first;
- packets are 128 bytes and each is sent three times in a row.

Nothing here can produce a signal a television accepts: the scrambler, the
CRC parameters and the packet header are unknown, so there is no encoder.
"""
import json
import sys

PACKET = 128
BITS = PACKET * 8
COPIES = 3
SCAN = 64  # groups of three packets searched from the top of each frame
CRC_POLYNOMIAL = 0x04C11DB7


def pack(luma, chroma):
    """12-bit Y and interleaved Cb/Cr samples to tunnelled RGB bytes."""
    out = bytearray()
    for y, c in zip(luma, chroma, strict=True):
        if not (0 <= y < 4096 and 0 <= c < 4096):
            raise ValueError("samples must be 12-bit")
        out += bytes((c >> 4, y >> 4, (c & 15) << 4 | y & 15))
    return out


def unpack(rgb):
    """Tunnelled RGB bytes to 12-bit Y and interleaved Cb/Cr samples."""
    if len(rgb) % 3:
        raise ValueError("not a whole number of RGB pixels")
    luma = [g << 4 | b & 15 for g, b in zip(rgb[1::3], rgb[2::3])]
    chroma = [r << 4 | b >> 4 for r, b in zip(rgb[0::3], rgb[2::3])]
    return luma, chroma


def embed(rgb, packets):
    """Write already scrambled packets, three copies each, from pixel 0."""
    data = b"".join(bytes(p) * COPIES for p in packets)
    if any(len(p) != PACKET for p in packets):
        raise ValueError(f"packets must be {PACKET} bytes")
    if len(data) * 8 * 3 > len(rgb):
        raise ValueError("the packets do not fit in the frame")
    out = bytearray(rgb)
    for i in range(len(data) * 8):
        bit = data[i >> 3] >> (7 - (i & 7)) & 1
        out[3 * i + 2] = out[3 * i + 2] & 0xEF | bit << 4
    return out


def extract(rgb, start, count):
    """`count` metadata bytes from byte position `start`, as transmitted."""
    blue = rgb[3 * 8 * start + 2:3 * 8 * (start + count) + 2:3]
    if len(blue) != 8 * count:
        raise ValueError("the frame ends before the metadata")
    out = bytearray(count)
    for i, b in enumerate(blue):
        out[i >> 3] |= (b >> 4 & 1) << (7 - (i & 7))
    return bytes(out)


def groups(rgb, limit=SCAN):
    """Groups of three packet slots that hold a repeated packet.

    Yields (group index, packet, equal copies, flat). Two equal copies are
    enough, so a capture error in one copy does not hide the packet, and a
    group without a repeat does not hide later ones. Flat content, such as a
    black picture, repeats as well: `flat` marks a packet with few values.
    """
    size = PACKET * COPIES
    for n in range(min(limit, len(rgb) // (3 * 8 * size))):
        group = extract(rgb, n * size, size)
        copies = [group[i:i + PACKET] for i in range(0, size, PACKET)]
        best = max(copies, key=copies.count)
        if copies.count(best) > 1:
            yield n, best, copies.count(best), len(set(best)) < 8


def packets(rgb):
    """The repeated packets of a frame, without flat ones."""
    return [p for _, p, _, flat in groups(rgb) if not flat]


def _reflect(value, width):
    return int(f"{value:0{width}b}"[::-1], 2)


def crc32(data, reflect_in, reflect_out, initial=0):
    """CRC-32 with the common polynomial, without a final XOR."""
    value = initial
    for byte in data:
        value ^= (_reflect(byte, 8) if reflect_in else byte) << 24
        for _ in range(8):
            value = (value << 1 ^ (CRC_POLYNOMIAL if value >> 31 else 0)) & 0xFFFFFFFF
    return _reflect(value, 32) if reflect_out else value


def crc_of_differences(found):
    """Which CRC forms hold for the XOR of every two packets.

    A CRC is affine: for equal lengths, crc(a) ^ crc(b) equals the CRC of
    a ^ b with a zero initial value and no final XOR. So a match names the bit
    and byte order without the initial value or the final XOR. It says one of
    two things about the scrambler: its sequence cancels in a ^ b (a fixed
    XOR, or no scrambler), or the CRC was taken over the scrambled bytes, and
    then nothing is known about the scrambler.
    """
    first, *others = dict.fromkeys(found) or [None]
    if not others:
        return None
    # The CRC of differences is linear, so the pairs with the first packet
    # imply every other pair.
    differences = [bytes(x ^ y for x, y in zip(first, p)) for p in others]
    return [f"input {'reflected' if rin else 'normal'}, "
            f"output {'reflected' if rout else 'normal'}, {order}-endian"
            for rin in (False, True) for rout in (False, True)
            for order in ("big", "little")
            if all(crc32(d[:-4], rin, rout) == int.from_bytes(d[-4:], order)
                   for d in differences)]


def analyse(frames):
    """Report on an iterable of frames, holding one at a time."""
    per_frame, found = [], []
    for rgb in frames:
        seen = list(groups(rgb))
        per_frame.append({
            "groups": [n for n, _, _, flat in seen if not flat],
            "damaged_groups": [n for n, _, c, flat in seen
                               if c < COPIES and not flat],
            "flat_groups": [n for n, _, _, flat in seen if flat],
        })
        found += [p for _, p, _, flat in seen if not flat]
    distinct = list(dict.fromkeys(found))
    changed = [0] * PACKET
    for p in distinct[1:]:
        changed = [c | (x ^ y) for c, x, y in zip(changed, distinct[0], p)]
    return {
        "groups_scanned_per_frame": SCAN,
        "frames": per_frame,
        "distinct_packets": len(distinct),
        "crc_of_differences": crc_of_differences(found),
        "bits_that_change": bytes(changed).hex(),
        "packets": [p.hex() for p in distinct],
    }


def read_frames(names, size):
    for name in names:
        with open(name, "rb") as f:
            data = f.read()
        if len(data) != size:
            raise ValueError(f"{name}: {len(data)} bytes, expected {size} "
                             "for one RGB frame")
        yield data


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        width, height = int(argv[0]), int(argv[1])
        if not argv[2:]:
            raise IndexError
        report = analyse(read_frames(argv[2:], width * height * 3))
    except IndexError:
        print(__doc__.split("\n\n")[1].strip(), file=sys.stderr)
        return 64
    except (ValueError, OSError) as error:
        print(f"dv_tunnel: {error}", file=sys.stderr)
        return 65
    print(json.dumps(report, indent=2))
    return 0 if report["distinct_packets"] else 1


if __name__ == "__main__":
    sys.exit(main())
