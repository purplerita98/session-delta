"""Einstiegspunkt der CLI-Exe."""

import sys

from sessiondelta.cli import _pause, main

if __name__ == "__main__":
    status = main()
    _pause(status)
    sys.exit(status)
