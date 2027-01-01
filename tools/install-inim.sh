#!/bin/sh
# Install the "inim" command, .im/.inim associations and verse:// handler.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$here/inim.py" install-shell --platform linux "$@"
