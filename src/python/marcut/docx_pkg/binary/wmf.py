"""WMF, as the media facade sees it.

The parser itself lives in :mod:`.emf`, because an EMF can embed a WMF
inside a GDI comment and the two walks have to agree byte for byte about
what a WMF is. This module is the thin format-module face of it, so
``binary/__init__.py`` can dispatch on ``Format.WMF`` the same way it
dispatches on every other format.
"""

from __future__ import annotations

from ._types import Format
from .emf import inspect_wmf as inspect
from .emf import is_wmf, strip_wmf as strip

__all__ = ["inspect", "is_wmf", "strip"]

FORMAT = Format.WMF
