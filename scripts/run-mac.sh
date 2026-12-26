#!/bin/sh
# Run the board on a Mac for testing, and keep the Mac from idle-sleeping
# while it runs. The display may still sleep; the server keeps answering.
# Stop with Ctrl-C.
cd "$(dirname "$0")/.." || exit 1
exec caffeinate -i -s .venv/bin/python -m board.main "$@"
