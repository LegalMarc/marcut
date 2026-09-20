"""OPC part-name normalization and relationship-target resolution.

The single home for "what does this part name mean" in the metadata layer
(docs/design/metadata_inventory_v2.md). ``zip_postprocess.py`` imports
``rels_source_dir``/``resolve_target`` from here rather than keeping its own
copies, so relationship resolution can never drift between the raw-ZIP pass
and the inventory/probe layer.

Part names are compared case-insensitively (``part_key``) because the OPC
spec treats them so and real documents ship case variants (``customXML/``
vs ``customXml/``); the *original* spelling is always preserved for output.
"""

from __future__ import annotations

import posixpath


def normalize_part_name(name: str) -> str:
    """Return ``name`` as a package-relative, ``/``-separated part name.

    Strips a leading ``/`` (``[Content_Types].xml`` spells overrides with
    one, ZIP entries do not) and collapses ``.``/``..`` segments. Casing is
    preserved -- use :func:`part_key` for comparisons.
    """
    if not name:
        return ""
    cleaned = name.replace("\\", "/").lstrip("/")
    if not cleaned:
        return ""
    normalized = posixpath.normpath(cleaned)
    if normalized in (".", "/"):
        return ""
    return normalized.lstrip("/")


def part_key(name: str) -> str:
    """Case-insensitive equivalence key for a part name."""
    return normalize_part_name(name).lower()


def same_part(left: str, right: str) -> bool:
    """True when two part names denote the same OPC part."""
    return part_key(left) == part_key(right)


def rels_source_dir(rels_path: str) -> str:
    """Directory that relationship targets in ``rels_path`` resolve against."""
    if rels_path == "_rels/.rels":
        return ""
    if "/_rels/" not in rels_path:
        return posixpath.dirname(rels_path)
    source_path = rels_path.replace("/_rels/", "/")
    if source_path.endswith(".rels"):
        source_path = source_path[:-5]
    return posixpath.dirname(source_path)


def rels_source_part(rels_path: str) -> str:
    """Part whose relationships ``rels_path`` holds (``""`` for the package)."""
    if rels_path == "_rels/.rels":
        return ""
    if "/_rels/" not in rels_path:
        return ""
    source_path = rels_path.replace("/_rels/", "/")
    if source_path.endswith(".rels"):
        source_path = source_path[:-5]
    return normalize_part_name(source_path)


def rels_path_for(part_name: str) -> str:
    """Path of the ``.rels`` part holding ``part_name``'s relationships."""
    normalized = normalize_part_name(part_name)
    if not normalized:
        return "_rels/.rels"
    directory = posixpath.dirname(normalized)
    base = posixpath.basename(normalized)
    prefix = f"{directory}/" if directory else ""
    return f"{prefix}_rels/{base}.rels"


def resolve_target(rels_path: str, target: str) -> str:
    """Resolve a relationship ``Target`` against the ``.rels`` part it is in.

    Kept byte-compatible with the pre-split ``zip_postprocess._resolve_target``
    (``posixpath.normpath`` on the joined path, leading ``/`` preserved) --
    callers that need a ZIP-entry name strip the leading ``/`` themselves,
    exactly as they did before.
    """
    base_dir = rels_source_dir(rels_path)
    return posixpath.normpath(posixpath.join(base_dir, target))


def extension_of(name: str) -> str:
    """Lower-cased extension of a part name, without the dot."""
    base = posixpath.basename(normalize_part_name(name))
    _, _, ext = base.rpartition(".")
    return ext.lower() if ext and ext != base else ""
