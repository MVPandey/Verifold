"""Verifold package metadata."""

from importlib.metadata import version
from typing import Final

__all__ = ('DISTRIBUTION', '__version__')

DISTRIBUTION: Final = 'verifold-ai'
__version__: Final = version(DISTRIBUTION)
