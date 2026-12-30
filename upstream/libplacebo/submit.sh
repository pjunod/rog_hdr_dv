#!/bin/sh
# Submit libplacebo units to code.videolan.org/videolan/libplacebo.
# Usage: submit.sh <NN|all> [--dry-run] [--draft]   (details: README.md)
PROJECT_DIR=$(cd "$(dirname "$0")" && pwd)
GL_HOST=code.videolan.org
GL_UPSTREAM=videolan/libplacebo
GL_TARGET=master
GL_BASE=aaafef9d3f42daadb89511a04a83f6355443abae
BRANCH_PREFIX=rog-
LINK_POLICY=none
SIGNOFF=yes
. "$PROJECT_DIR/../lib/gitlab-submit.sh"
