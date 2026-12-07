"""Module entrypoint supporting `python -m verifold`."""

import sys

from verifold.cli import main

if __name__ == '__main__':
    sys.exit(main())
