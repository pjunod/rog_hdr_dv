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
import itertools
import json
import sys

PACKET = 128
BITS = PACKET * 8
COPIES = 3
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


def packets(rgb):
    """Leading packets that arrive as three equal copies."""
    found = []
    size = PACKET * COPIES
    for n in range(len(rgb) // (3 * 8 * size)):
        group = extract(rgb, n * size, size)
        copies = {group[i:i + PACKET] for i in range(0, size, PACKET)}
        # Flat picture content also repeats; a scrambled packet is not flat.
        if len(copies) != 1 or len(set(group)) < 8:
            break
        found.append(group[:PACKET])
    return found


def _reflect(value, width):
    return int(f"{value:0{width}b}"[::-1], 2)


def crc32(data, reflected, initial=0):
    """CRC-32 with the common polynomial, without a final XOR."""
    value = initial
    for byte in data:
        value ^= (_reflect(byte, 8) if reflected else byte) << 24
        for _ in range(8):
            value = (value << 1 ^ (CRC_POLYNOMIAL if value >> 31 else 0)) & 0xFFFFFFFF
    return _reflect(value, 32) if reflected else value


def crc_of_differences(found):
    """Which CRC form holds for the XOR of two packets, if any.

    A CRC is affine: for equal lengths, crc(a) ^ crc(b) equals the CRC of
    a ^ b with a zero initial value and no final XOR. A scrambler that XORs a
    fixed sequence cancels in a ^ b as well. So a match over the difference
    names the bit and byte order, and shows the scrambler is a fixed XOR,
    without knowing the scrambler, the initial value or the final XOR.
    """
    pairs = [bytes(x ^ y for x, y in zip(a, b))
             for a, b in itertools.combinations(dict.fromkeys(found), 2)][:64]
    if not pairs:
        return None
    return [f"{'reflected' if reflected else 'normal'}, {order}-endian"
            for reflected in (False, True) for order in ("big", "little")
            if all(crc32(d[:-4], reflected) == int.from_bytes(d[-4:], order)
                   for d in pairs)]


def analyse(frames):
    per_frame = [packets(f) for f in frames]
    found = [p for frame in per_frame for p in frame]
    distinct = list(dict.fromkeys(found))
    changed = [0] * PACKET
    for p in distinct[1:]:
        changed = [c | x ^ y for c, x, y in zip(changed, distinct[0], p)]
    return {
        "packets_per_frame": [len(f) for f in per_frame],
        "distinct_packets": len(distinct),
        "crc_of_differences": crc_of_differences(found),
        "bits_that_change": bytes(changed).hex(),
        "packets": [p.hex() for p in distinct],
    }


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        width, height = int(argv[0]), int(argv[1])
        if not argv[2:]:
            raise IndexError
        frames = []
        for name in argv[2:]:
            with open(name, "rb") as f:
                data = f.read()
            if len(data) != width * height * 3:
                raise ValueError(f"{name}: {len(data)} bytes, expected "
                                 f"{width * height * 3} for one RGB frame")
            frames.append(data)
    except IndexError:
        print(__doc__.split("\n\n")[1].strip(), file=sys.stderr)
        return 64
    except (ValueError, OSError) as error:
        print(f"dv_tunnel: {error}", file=sys.stderr)
        return 65
    report = analyse(frames)
    print(json.dumps(report, indent=2))
    return 0 if report["distinct_packets"] else 1


if __name__ == "__main__":
    sys.exit(main())
