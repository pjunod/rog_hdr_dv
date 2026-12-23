#!/usr/bin/env python3
"""Dolby Vision vendor InfoFrame payloads for mpv's --drm-vsif-metadata.

    dv-vsif lldv            # player-led low latency
    dv-vsif standard        # TV-led
    dv-vsif capture HEX     # a payload captured from a licensed source

The payload runs from PB1 to PB27 of a CTA-861 vendor-specific InfoFrame
(type 0x81). NVIDIA's driver writes the header (type, version, length = the
payload size) and the checksum, so the payload is 27 bytes to give the length
0x1B that Dolby sources send.

Only what public sources show is filled in (docs/DV_HDMI.md, S1):
- PB1-PB3: the IEEE OUI 00-D0-46, least significant byte first: 46 D0 00.
- PB4: 0x03 for low latency, 0x02 for TV-led, from published captures. Read
  as bit 1 = Dolby Vision signal and bit 0 = low latency.
- PB5-PB27: zero. Public captures of low-latency sources show zero here, but
  the fields Dolby defines in them (backlight metadata, effective maximum
  luminance, auxiliary run mode) have no public layout. A capture of a
  licensed source replaces this payload with `capture`.
"""
import re
import sys

LENGTH = 27
OUI = bytes([0x46, 0xD0, 0x00])
SIGNAL = 0x02
LOW_LATENCY = 0x01


def payload(low_latency):
    flags = SIGNAL | (LOW_LATENCY if low_latency else 0)
    return OUI + bytes([flags]) + bytes(LENGTH - 4)


def captured(text):
    """Validate a captured payload: hex, PB1..PB27, Dolby OUI, signal bit."""
    hexdigits = re.sub(r"[\s:,-]", "", text)
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2})+", hexdigits or "x"):
        raise ValueError("not hexadecimal bytes")
    data = bytes.fromhex(hexdigits)
    if len(data) == LENGTH + 4 and data[0] == 0x81:
        # A whole InfoFrame: type, version, length, checksum, then PB1...
        if data[2] != LENGTH:
            raise ValueError(f"InfoFrame length {data[2]}, expected {LENGTH}")
        if sum(data) % 256:
            raise ValueError("InfoFrame checksum does not match")
        data = data[4:]
    if len(data) != LENGTH:
        raise ValueError(f"{len(data)} payload bytes, expected {LENGTH}")
    if data[:3] != OUI:
        raise ValueError("not the Dolby OUI 46 D0 00")
    if not data[3] & SIGNAL:
        raise ValueError("the Dolby Vision signal bit is clear")
    return data


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv == ["lldv"]:
            data = payload(True)
        elif argv == ["standard"]:
            data = payload(False)
        elif len(argv) == 2 and argv[0] == "capture":
            data = captured(argv[1])
        else:
            print(__doc__.split("\n\n")[1], file=sys.stderr)
            return 64
    except ValueError as exc:
        print(f"dv-vsif: {exc}", file=sys.stderr)
        return 65
    print(data.hex())
    return 0


if __name__ == "__main__":
    sys.exit(main())
