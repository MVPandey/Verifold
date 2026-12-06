"""Command-line interface for Verifold."""

import argparse
from collections.abc import Sequence

from verifold import __version__


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog='verifold',
        description='Run coding agents as a collaborative society.',
    )
    parser.add_argument(
        '--version',
        action='version',
        version=f'%(prog)s {__version__}',
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments and run the requested command."""
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0
