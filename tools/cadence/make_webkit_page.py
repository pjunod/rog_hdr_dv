#!/usr/bin/env python3
"""Write the WebKitGTK cadence pages: fixtures/page-RATE.html.

usage: make_webkit_page.py FIXTURES_DIR [--video-dir hdr10-standard]
                           [--resolution 1920x1080] [--rates R ...]

Each page holds one muted, autoplaying, looping <video> of the fixture that
fills the viewport. Once a second it reads the playback-quality API and
writes the counts to document.title, so a WAYLAND_DEBUG log of the UI
process shows xdg_toplevel.set_title requests with the dropped and total
frame counts. summarise_runs.py reads them to decide whether the video
played at all. The video source is relative to the page.
"""

import argparse
import sys
from pathlib import Path

RATES = ("24000-1001", "24", "25", "30")
TITLE_PREFIX = "cadence"

TEMPLATE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>cadence loading</title>
<style>
html, body {{ margin: 0; height: 100%; background: #000; overflow: hidden; cursor: none; }}
video {{ position: fixed; inset: 0; width: 100vw; height: 100vh; object-fit: contain; }}
</style>
</head>
<body>
<video id="v" src="{src}" muted autoplay loop playsinline></video>
<script>
const v = document.getElementById("v");
function report() {{
  const q = v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality() : null;
  const dropped = q ? q.droppedVideoFrames : -1;
  const total = q ? q.totalVideoFrames : -1;
  document.title = "{prefix} dropped=" + dropped + " total=" + total + " t=" + v.currentTime.toFixed(2);
}}
v.play().catch(() => {{}});
setInterval(report, 1000);
report();
</script>
</body>
</html>
"""


def page_html(src):
    return TEMPLATE.format(src=src, prefix=TITLE_PREFIX)


def fixture_name(rate, resolution="1920x1080"):
    return f"cadence-hdr10-{rate}-{resolution}-660s.mp4"


def write_pages(fixtures, video_dir="hdr10-standard", resolution="1920x1080", rates=RATES):
    fixtures = Path(fixtures)
    written = []
    for rate in rates:
        src = f"{video_dir}/{fixture_name(rate, resolution)}"
        target = fixtures / f"page-{rate}.html"
        target.write_text(page_html(src))
        written.append(target)
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixtures", help="the fixtures directory; pages go beside the video directory")
    parser.add_argument("--video-dir", default="hdr10-standard")
    parser.add_argument("--resolution", default="1920x1080")
    parser.add_argument("--rates", nargs="+", default=list(RATES))
    args = parser.parse_args(argv)
    for path in write_pages(args.fixtures, args.video_dir, args.resolution, args.rates):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
