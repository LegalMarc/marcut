"""Relationship-target classification predicates.

Shared by ``zip_postprocess.py`` (which sanitizes external relationship
targets during the ZIP rewrite) and ``probes/container.py`` (which reports
on the same targets for the inventory) -- previously duplicated by having
the probes module import these from ``zip_postprocess``, which is meant to
own the ZIP-rewrite machinery, not be the canonical home for pure
classification helpers the OPC layer also needs (F11,
docs/design/metadata_inventory_v2.md).
"""

from __future__ import annotations

import re

__all__ = [
    "is_file_path",
    "is_internal_url",
    "is_unc_path",
    "is_user_path",
]


def is_unc_path(target: str) -> bool:
    return target.startswith("\\\\") or (target.startswith("//") and not target.startswith("http"))


def is_user_path(target: str) -> bool:
    for sep in ("\\", "/"):
        if f"{sep}Users{sep}" in target or f"{sep}home{sep}" in target:
            return True
    return "%USERPROFILE%" in target


def is_file_path(target: str) -> bool:
    if target.startswith("file:"):
        return True
    if re.match(r"^[A-Za-z]:[\\\\/]", target):
        return True
    return target.startswith("/") or target.startswith("./") or target.startswith("../")


def is_internal_url(target: str) -> bool:
    if not target.startswith(("http://", "https://")):
        return False
    try:
        host = target.split("//", 1)[1].split("/", 1)[0]
    except Exception:
        return False
    if host.startswith(("127.", "10.", "192.168.", "169.254.")):
        return True
    if host.endswith(".local") or host.endswith(".lan"):
        return True
    return "." not in host
