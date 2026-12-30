#!/bin/sh
# Submit GStreamer units to gitlab.freedesktop.org/gstreamer/gstreamer.
# Usage: submit.sh <NN|all> [--dry-run] [--draft]   (details: README.md)
PROJECT_DIR=$(cd "$(dirname "$0")" && pwd)
GL_HOST=gitlab.freedesktop.org
GL_UPSTREAM=gstreamer/gstreamer
GL_TARGET=main
GL_BASE=68789e4df6fa1461f6f90a4fce1f603ad0b3fdc2
BRANCH_PREFIX=rog-
LINK_POLICY=none
SIGNOFF=no
. "$PROJECT_DIR/../lib/gitlab-submit.sh"
