# TV-led Dolby Vision over HDMI: what public sources specify

Companion to [Dolby Vision over HDMI](DV_HDMI.md) (the staged plan). This is stage S4, *what the television expects inside the pixels when it runs display management itself, what is still unknown, and how one capture would settle it*.

**Status, 2026-12-30:** the pixel layout and the place of the metadata are public and implemented as an offline reference. The scrambler, the CRC parameters, the packet header and the metadata layout are not public, so there is **no encoder**, and nothing here can make a television switch to TV-led Dolby Vision. The missing parts need a capture of a licensed source's HDMI output.

## Sources

Two Dolby patent documents, read on 2026-12-30. No driver or player source code was read, and no test vectors were taken from anyone.

- **[A]** US9906765B2, "Transmitting display management metadata over HDMI": description, claims, and FIG. 7 viewed as an image.
- **[B]** US20180278963A1, "Layered representation and delivery of high dynamic range video": section "Definition of the Dolby Vision HDMI Interface", paragraphs 0147–0162 and Table 3.

Patents describe embodiments. A shipping source may differ, so each fact below still needs one confirmation on a capture.

## Stated

| Fact | Source |
|---|---|
| The signal is 12-bit YCbCr 4:2:2. Even pixels carry Cb, odd pixels Cr | [B] 0147, 0158 |
| Tunnel: the same samples travel as 8-bit RGB 4:4:4. R = chroma bits 11–4, G = luma bits 11–4, B bits 7–4 = chroma bits 3–0, B bits 3–0 = luma bits 3–0 | [A] FIG. 7 |
| Metadata is sent in packets of 1024 bits (128 bytes), each with a packet type, metadata and a 32-bit CRC | [B] 0152 |
| Packet types: 0 single, 1 first, 2 intermediate, 3 last. The parts of a split structure share an identifier and stay in one frame | [B] 0152, 0161 |
| Bit *i* of the packet sequence replaces bit 0 of the chroma sample of pixel *i* in raster order. Bytes go in order, highest bit first | [B] 0157–0159 |
| Each packet is sent three times in a row. The sink keeps the first copy whose CRC is valid | [B] 0161 |
| The metadata bits are scrambled before they are embedded | [A], [B] 0160 |
| Example: a CRC-32 over the first 992 bits, stored in the last four bytes | [A] |
| In the described embodiment the CRC is computed before scrambling: the sink compares it with descrambled data | [A] |
| The header can hold: metadata version, metadata type, packet type, the identifier of the set in the packet, the identifier of the set to use for this frame, and whether metadata for this frame is present | [A] |
| Metadata is sent for each frame and may be shared between frames; a sink buffers up to 16 sets | [B] 0151 |
| The sink recognises the signal by a valid CRC, and may leave the mode after a run of bad frames (examples: 12 to 30) | [A], [B] 0149–0150 |

**Derived:** in the tunnel, the metadata bit is bit 4 of blue. The first packet starts at the top left pixel, and its three copies cover pixels 0–3071.

## Not public

| Open point | Why it blocks an encoder | What settles it |
|---|---|---|
| Scrambling method and sequence | Without it the sink's CRC never passes | A capture. If it is a fixed XOR, packets with known content give the sequence |
| CRC polynomial, bit order, initial value, final XOR | Same | Polynomial and order: two different captured packets (below). The other two need the scrambler |
| Packet header: field widths, order and codes | The sink cannot read the metadata | Captures with known metadata |
| Metadata layout in the packet. [B] Annex A defines the *bitstream* syntax and does not say HDMI uses it | Same | Captures of a clip whose metadata we wrote |
| Colour space and range of the 12-bit samples as sent. [B] says YCbCr and allows IPT in the bitstream | Wrong colours | A captured test pattern |
| AVI InfoFrame range and colorimetry in tunnel mode | The sink may convert the pixels | The captured InfoFrames |

## Reading a capture

[`tools/dv_hdmi/dv_tunnel.py`](../tools/dv_hdmi/dv_tunnel.py) implements the stated layout and looks for packets in raw captured frames:

```sh
python3 tools/dv_hdmi/dv_tunnel.py 3840 2160 frame1.rgb frame2.rgb
```

Each file is one frame of 8-bit R, G, B bytes. The capture must be bit-exact: RGB 4:4:4 in full range, with no scaling, dither or colour conversion. The report lists the packets that arrive as three equal copies, with the frame's group numbers. Two equal copies of three are enough and are listed as damaged. Finding packets supports three of the facts above: the position of the metadata bit, the 128-byte period and the start. It says nothing about the red and green layout, which needs the captured test pattern. Finding none does not refute the layout: a capture error, another start position, pixels that are not contiguous ([A] allows that), or a different scrambling of each copy look the same. The first 64 groups of a frame are searched.

A picture can repeat by itself. Groups with fewer than eight different byte values are listed as flat and left out, so an almost empty unscrambled packet would be listed there too. A periodic pattern can still pass as packets; the CRC below is the real evidence.

`crc_of_differences` needs two different packets. A CRC is affine, so the XOR of two packets satisfies the same CRC with a zero initial value and no final XOR. A match therefore names the bit and byte order before anything else is known. It leaves two explanations for the scrambler. Either its sequence cancels in the XOR (a fixed sequence, or no scrambler), or the CRC was computed over the scrambled bytes, and then the match says nothing about the scrambler. [A] describes the first order, so a fixed sequence is the likely reading, not a proven one. An empty list means another polynomial, a CRC over other bytes, or a CRC over plain bytes with a scrambler that changes from packet to packet. Only the common CRC-32 polynomial, 0x04C11DB7, over the first 124 bytes is tried, with normal and reflected input and output and both byte orders.

`bits_that_change` marks the bits that differ between packets, which outlines the header, counters and metadata fields.

Keep raw captures and their packets out of Git.

**Capture to ask for.** A licensed source that sends TV-led Dolby Vision, into a capture device that keeps RGB 4:4:4 unchanged and presents an EDID offering the standard (TV-led) interface. Record a few seconds each of: a still title, a title with changing metadata, a test pattern of known colours, and all InfoFrames.

Test: `python3 -m unittest tests.test_dv_hdmi_tunnel`. It uses synthetic packets and pictures only.
