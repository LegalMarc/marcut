"""Package-level before/after diff.

Compares two :class:`~marcut.docx_pkg.opc.package.OpcPackage` views by part
name (case-insensitively, since OPC part names are case-insensitive) and
content digest, producing the ``PackageDiff`` the inventory carries. Digests
are streamed by ``OpcPart.sha256``; no part bytes are held here.
"""

from __future__ import annotations

from typing import Any, Dict, List

from . import names as part_names
from .package import OpcPackage


def _part_index(package: OpcPackage) -> Dict[str, Any]:
    return {part_names.part_key(part.name): part for part in package.parts.values()}


def diff_packages(pre: OpcPackage, post: OpcPackage) -> Dict[str, Any]:
    """Return ``{"added": [...], "removed": [...], "changed": [...]}``.

    ``added``/``removed`` hold part names; ``changed`` holds one entry per
    part whose digest differs, with its before/after sizes. The shape matches
    ``inventory_schema.PackageDiff``.
    """
    pre_parts = _part_index(pre)
    post_parts = _part_index(post)

    added = sorted(post_parts[key].name for key in post_parts.keys() - pre_parts.keys())
    removed = sorted(pre_parts[key].name for key in pre_parts.keys() - post_parts.keys())

    changed: List[Dict[str, Any]] = []
    for key in sorted(pre_parts.keys() & post_parts.keys()):
        before = pre_parts[key]
        after = post_parts[key]
        if before.size == after.size and before.zip_meta.crc == after.zip_meta.crc:
            continue
        if before.sha256 == after.sha256:
            continue
        changed.append({
            "name": after.name,
            "size_before": before.size,
            "size_after": after.size,
            "xml": {
                "is_xml": bool(before.is_xml and after.is_xml),
                "size_delta": after.size - before.size,
            },
        })

    return {"added": added, "removed": removed, "changed": changed}
