"""Deterministic container finalization: restore-or-normalize.

Every Marcut output passes through exactly one of two finalizers, always
(``DocxMap._finalize_container``):

- :func:`normalize_container` -- the ``normalize_container`` setting is on.
  The package is rewritten into one canonical shape: a fixed entry order,
  1980-01-01 timestamps, ``create_system=0``, no ZIP extra fields or
  comments, pruned/sorted ``[Content_Types].xml``, and every XML part
  re-serialized through ``lxml`` behind Word's XML declaration. Two runs
  over the same input produce byte-identical files, and every Marcut output
  looks like every other Marcut output (ADR 0002 -- this is *not* an
  attempt to imitate what Word itself writes).
- :func:`restore_entry_metadata` -- the setting is off (including the
  ``none`` preset and a bare ``save()``). Each surviving entry gets its
  *input* ZIP metadata back, and entries with no counterpart in the input
  get the same 1980-01-01/``create_system=0`` defaults.

Either way the redaction wall clock never reaches the output file, which is
gap F1 in ``docs/plans/2026-09-10-metadata-inventory-v2.md``: ``python-docx``
stamps ``datetime.now()`` on every entry it writes, so an unfinalized output
dated the moment of redaction to the second.

Both functions stream: one entry is decompressed, transformed and written
before the next is touched, so peak memory stays O(largest single part) --
the bound ``tests/test_large_docx_performance.py`` pins.
"""

from __future__ import annotations

import os
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..xml_utils import _safe_fromstring
from . import names as part_names

__all__ = [
    "CANONICAL_DATE_TIME",
    "NormalizeResult",
    "SourceEntryMeta",
    "normalize_container",
    "restore_entry_metadata",
    "snapshot_entry_metadata",
]

#: The DOS epoch. The earliest timestamp a ZIP entry can carry, and the one
#: every deterministic-build toolchain uses for exactly that reason.
CANONICAL_DATE_TIME: Tuple[int, int, int, int, int, int] = (1980, 1, 1, 0, 0, 0)

#: ``create_system`` 0 is "MS-DOS / FAT". 3 (Unix) is what CPython writes on
#: macOS and Linux, and it leaks the producer's OS family.
CANONICAL_CREATE_SYSTEM = 0

#: ZIP 2.0 -- what DEFLATE requires and what Word writes.
CANONICAL_VERSION = 20

#: Word's XML declaration, byte for byte, including the CRLF it writes after it.
XML_DECLARATION = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'

#: Media formats that are already compressed; re-DEFLATEing them costs CPU
#: and usually grows the entry, so they are stored.
STORED_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "gif", "webp", "wdp"})

#: Part-name prefixes that never belong in an output package.
DROPPED_PREFIXES = ("[trash]/", "__macosx/")

#: Extensions whose ``Default`` content-type entry is always kept, present or
#: not: ``rels`` and ``xml`` are structural, and a package missing either
#: default is invalid even when no part currently uses the extension.
ALWAYS_KEPT_DEFAULTS = ("rels", "xml")

_CONTENT_TYPES = "[Content_Types].xml"
_ROOT_RELS = "_rels/.rels"
_CT_NAMESPACE = "http://schemas.openxmlformats.org/package/2006/content-types"
_REL_NAMESPACE = "http://schemas.openxmlformats.org/package/2006/relationships"

#: The ``word/`` parts whose order is pinned rather than natural-sorted.
WORD_FAMILY_ORDER: Tuple[str, ...] = (
    "word/styles.xml",
    "word/stylesWithEffects.xml",
    "word/settings.xml",
    "word/webSettings.xml",
    "word/fontTable.xml",
    "word/numbering.xml",
    "word/footnotes.xml",
    "word/endnotes.xml",
    "word/comments.xml",
    "word/commentsExtended.xml",
    "word/commentsIds.xml",
    "word/commentsExtensible.xml",
    "word/people.xml",
)
_WORD_FAMILY_RANK = {
    part_names.part_key(name): index for index, name in enumerate(WORD_FAMILY_ORDER)
}

_DIGITS = re.compile(r"(\d+)")


@dataclass(frozen=True)
class SourceEntryMeta:
    """The input ZIP metadata :func:`restore_entry_metadata` puts back."""

    date_time: Tuple[int, int, int, int, int, int]
    create_system: int
    external_attr: int


@dataclass
class NormalizeResult:
    """What :func:`normalize_container` did, for the scrub trail/inventory."""

    normalized: bool = False
    entries: List[str] = field(default_factory=list)
    dropped: List[str] = field(default_factory=list)
    renamed: Dict[str, str] = field(default_factory=dict)
    pruned_defaults: List[str] = field(default_factory=list)
    #: ``Override`` entries dropped because their ``PartName`` no longer
    #: exists in the output (F7, docs/design/metadata_inventory_v2.md) --
    #: a part a maximum-preset scrub removed (a media-heavy document's
    #: OVERRIDE_WITHOUT_PART case). Holds the pruned ``PartName`` values.
    pruned_overrides: List[str] = field(default_factory=list)
    reserialized: List[str] = field(default_factory=list)


def snapshot_entry_metadata(path: str) -> Dict[str, SourceEntryMeta]:
    """Read a package's central directory into a name -> metadata map.

    Only the central directory is read -- no entry is decompressed -- so this
    is cheap enough to run on every ``DocxMap.load()``.
    """
    snapshot: Dict[str, SourceEntryMeta] = {}
    try:
        with zipfile.ZipFile(path, "r") as archive:
            for info in archive.infolist():
                snapshot[part_names.part_key(info.filename)] = SourceEntryMeta(
                    date_time=tuple(info.date_time),
                    create_system=info.create_system,
                    external_attr=info.external_attr,
                )
    except (zipfile.BadZipFile, OSError):
        return {}
    return snapshot


# -- shared plumbing ------------------------------------------------------


def _natural_key(name: str) -> Tuple[Any, ...]:
    """Sort key where ``header10`` follows ``header2``."""
    return tuple(
        int(token) if token.isdigit() else token
        for token in _DIGITS.split(name.lower())
    )


def _is_droppable(name: str) -> bool:
    if name.endswith("/"):
        return True
    key = part_names.part_key(name)
    return not key or key.startswith(DROPPED_PREFIXES)


def _zero_external_attr(info: zipfile.ZipInfo) -> None:
    """Force ``external_attr`` to 0 *after* the entry has been written.

    ``ZipFile._open_to_write`` substitutes ``0o600 << 16`` for a zero
    ``external_attr``, so the field cannot be zeroed on the way in. It lives
    only in the central directory, which ``ZipFile.close()`` writes from the
    very ``ZipInfo`` objects handed to ``writestr`` -- so zeroing it
    afterwards is both effective and safe for the local headers.
    """
    info.external_attr = 0


def _canonical_info(name: str, *, compress_type: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=CANONICAL_DATE_TIME)
    info.create_system = CANONICAL_CREATE_SYSTEM
    info.create_version = CANONICAL_VERSION
    info.extract_version = CANONICAL_VERSION
    info.external_attr = 0
    info.compress_type = compress_type
    info.extra = b""
    info.comment = b""
    return info


def _replace_archive(path: str, temp_path: str) -> None:
    os.replace(temp_path, path)


def _discard(temp_path: str) -> None:
    try:
        os.remove(temp_path)
    except OSError:
        pass


# -- restore --------------------------------------------------------------


def restore_entry_metadata(
    path: str, source_infos: Optional[Dict[str, SourceEntryMeta]] = None
) -> bool:
    """Put the input's per-entry ZIP metadata back on ``path``.

    Entry order, names, compression and bytes are untouched; only
    ``date_time``/``create_system``/``external_attr`` change. An entry with
    no counterpart in ``source_infos`` (a part Marcut or ``python-docx``
    introduced) gets :data:`CANONICAL_DATE_TIME` and
    :data:`CANONICAL_CREATE_SYSTEM`, never the wall clock.

    **Every entry's ZIP extra field is dropped**, restored or not (F8/F10,
    docs/design/metadata_inventory_v2.md). Each entry is rewritten as a
    fresh ``zipfile.ZipInfo(item.filename, ...)``, which starts with
    ``extra=b""`` and is never assigned ``item.extra`` -- unlike
    ``comment``, which is carried over explicitly a few lines below. The
    extra field is where a Zip64 marker, a Unix UID/GID/timestamp block, or
    an NTFS timestamp block would live; ``python-docx``/``zipfile`` do not
    write one on a normal-sized DOCX part, and Marcut's own writer never
    needs one, so a producer-specific extra field surviving into "restored"
    output would itself be a second, un-restored leak this function exists
    to prevent -- the same reasoning ``normalize_container``'s
    :func:`_canonical_info` already applies unconditionally (``info.extra =
    b""``). A source that legitimately relied on its extra field (rare
    outside signed or dual-format archives, neither of which is a DOCX
    part) would lose it here; nothing in this codebase currently produces
    or depends on one.

    Returns ``True`` when the file was rewritten.
    """
    source_infos = source_infos or {}
    temp_path = path + ".tmp_finalize"
    changed = False
    try:
        with zipfile.ZipFile(path, "r") as zin:
            with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    source = source_infos.get(part_names.part_key(item.filename))
                    info = zipfile.ZipInfo(item.filename, date_time=CANONICAL_DATE_TIME)
                    info.create_system = CANONICAL_CREATE_SYSTEM
                    info.external_attr = 0
                    if source is not None:
                        info.date_time = tuple(source.date_time)
                        info.create_system = source.create_system
                        info.external_attr = source.external_attr
                    info.create_version = item.create_version
                    info.extract_version = item.extract_version
                    info.compress_type = item.compress_type
                    info.comment = item.comment or b""
                    if (
                        info.date_time != tuple(item.date_time)
                        or info.create_system != item.create_system
                        or info.external_attr != item.external_attr
                        or (item.extra or b"")
                    ):
                        changed = True
                    zout.writestr(info, zin.read(item.filename))
                    # The input's own value, not CPython's substitute.
                    info.external_attr = (
                        source.external_attr if source is not None else 0
                    )
    except Exception:
        _discard(temp_path)
        raise
    if not changed:
        _discard(temp_path)
        return False
    _replace_archive(path, temp_path)
    return True


# -- normalize ------------------------------------------------------------


def _parse_rels_targets(zin: zipfile.ZipFile, rels_names: List[str]) -> List[str]:
    """Every internal relationship target, resolved to a part name."""
    resolved: List[str] = []
    for rels_name in rels_names:
        try:
            root = _safe_fromstring(zin.read(rels_name))
        except Exception:
            continue
        for element in root:
            tag = element.tag if isinstance(element.tag, str) else ""
            if tag.rpartition("}")[2] != "Relationship":
                continue
            if (element.get("TargetMode") or "") == "External":
                continue
            target = element.get("Target") or ""
            if not target:
                continue
            resolved.append(
                part_names.normalize_part_name(part_names.resolve_target(rels_name, target))
            )
    return resolved


def _reference_spellings(zin: zipfile.ZipFile, names: List[str]) -> Dict[str, str]:
    """``part key -> the spelling the package's own references use``.

    OPC part names are case-insensitive, and real documents ship entries
    whose ZIP spelling differs from the spelling their ``.rels`` target or
    ``[Content_Types].xml`` override uses (``customXML/`` vs ``customXml/``).
    Renaming the entry to the referenced spelling makes the package
    self-consistent for readers that compare case-sensitively.
    """
    spellings: Dict[str, str] = {}
    rels_names = [n for n in names if n.lower().endswith(".rels")]
    for resolved in _parse_rels_targets(zin, rels_names):
        if resolved:
            spellings.setdefault(part_names.part_key(resolved), resolved)
    try:
        root = _safe_fromstring(zin.read(_CONTENT_TYPES))
    except Exception:
        return spellings
    for element in root:
        tag = element.tag if isinstance(element.tag, str) else ""
        if tag.rpartition("}")[2] != "Override":
            continue
        override = part_names.normalize_part_name(element.get("PartName") or "")
        if override:
            spellings.setdefault(part_names.part_key(override), override)
    return spellings


def _order_rank(name: str) -> Tuple[Any, ...]:
    """Primary sort rank for a non-``.rels`` entry."""
    key = part_names.part_key(name)
    if key == _CONTENT_TYPES.lower():
        return (0,)
    if key.startswith("docprops/"):
        return (1, _natural_key(key))
    if key == "word/document.xml":
        return (2,)
    if key in _WORD_FAMILY_RANK:
        return (3, _WORD_FAMILY_RANK[key])
    if key.startswith("word/"):
        return (4, _natural_key(key))
    return (5, _natural_key(key))


def _ordered_entries(names: List[str]) -> List[str]:
    """The canonical write order (ADR 0002).

    ``[Content_Types].xml``, ``_rels/.rels``, ``docProps/*``,
    ``word/_rels/document.xml.rels``, ``word/document.xml``, the fixed
    ``word/`` family, then the rest of ``word/`` and everything else in
    natural order. Every part except ``word/document.xml`` is immediately
    followed by its own ``.rels``; the main document's relationships come
    *before* it, which is where Word puts them and what a streaming reader
    wants.
    """
    by_key = {part_names.part_key(name): name for name in names}
    rels_owner: Dict[str, str] = {}
    for name in names:
        if not name.lower().endswith(".rels"):
            continue
        owner = part_names.rels_source_part(name)
        if owner:
            rels_owner[part_names.part_key(owner)] = name

    ordered: List[str] = []
    emitted = set()

    def emit(name: Optional[str]) -> None:
        if not name:
            return
        key = part_names.part_key(name)
        if key in emitted:
            return
        emitted.add(key)
        ordered.append(name)

    emit(by_key.get(_CONTENT_TYPES.lower()))
    emit(by_key.get(_ROOT_RELS))

    primaries = [
        name for name in names
        if not name.lower().endswith(".rels")
        and part_names.part_key(name) not in emitted
    ]
    primaries.sort(key=_order_rank)
    for name in primaries:
        key = part_names.part_key(name)
        if key == "word/document.xml":
            emit(rels_owner.get(key))
            emit(name)
            continue
        emit(name)
        emit(rels_owner.get(key))

    # Relationship parts whose owner is not in the package (orphaned .rels)
    # come last, in natural order, rather than being silently dropped.
    leftovers = [name for name in names if part_names.part_key(name) not in emitted]
    leftovers.sort(key=_natural_key)
    for name in leftovers:
        emit(name)
    return ordered


def _serialize_xml(data: bytes) -> Optional[bytes]:
    """Re-serialize an XML part behind Word's declaration, or ``None``.

    ``None`` means "leave the bytes alone": a part that does not parse is
    never rewritten, because a normalizer that mangles content it does not
    understand is worse than one that leaves a quirk in place.
    """
    from lxml import etree

    try:
        root = _safe_fromstring(data)
    except Exception:
        return None
    try:
        body = etree.tostring(root, encoding="UTF-8", xml_declaration=False)
    except Exception:
        return None
    return XML_DECLARATION + body


def _rewrite_content_types(
    data: bytes,
    *,
    present_extensions: set,
    present_parts: set,
    renamed: Dict[str, str],
    prune: bool,
) -> Tuple[Optional[bytes], List[str], List[str]]:
    """Sort (and optionally prune) ``[Content_Types].xml``.

    Returns ``(bytes|None, pruned_extensions, pruned_override_part_names)``;
    ``None`` leaves the part untouched, as :func:`_serialize_xml` does, when
    it will not parse.

    ``present_parts`` is the set of ``part_names.part_key`` values for every
    part staying in the output (after renames). An ``Override`` naming a
    part not in that set (F7, docs/design/metadata_inventory_v2.md) is
    itself dangling -- typically a part a maximum-preset scrub removed --
    and is dropped along with the stale ``Default`` entries, under the same
    ``prune`` flag.
    """
    from lxml import etree

    try:
        root = _safe_fromstring(data)
    except Exception:
        return None, [], []

    defaults: List[Any] = []
    overrides: List[Any] = []
    others: List[Any] = []
    pruned: List[str] = []
    pruned_overrides: List[str] = []
    for element in list(root):
        root.remove(element)
        tag = element.tag if isinstance(element.tag, str) else ""
        local = tag.rpartition("}")[2]
        if local == "Default":
            extension = (element.get("Extension") or "").lower()
            if prune and extension not in ALWAYS_KEPT_DEFAULTS and extension not in present_extensions:
                pruned.append(extension)
                continue
            defaults.append(element)
        elif local == "Override":
            name = part_names.normalize_part_name(element.get("PartName") or "")
            key = part_names.part_key(name)
            replacement = renamed.get(key)
            if replacement:
                name = replacement
                key = part_names.part_key(name)
                element.set("PartName", "/" + name)
            if prune and key not in present_parts:
                pruned_overrides.append(name)
                continue
            overrides.append(element)
        else:
            others.append(element)

    defaults.sort(key=lambda el: (el.get("Extension") or "").lower())
    overrides.sort(key=lambda el: part_names.part_key(el.get("PartName") or ""))
    for element in defaults + overrides + others:
        root.append(element)

    body = etree.tostring(root, encoding="UTF-8", xml_declaration=False)
    return XML_DECLARATION + body, sorted(set(pruned)), sorted(set(pruned_overrides))


def _compress_type_for(name: str) -> int:
    extension = part_names.extension_of(name)
    if extension in STORED_EXTENSIONS:
        return zipfile.ZIP_STORED
    return zipfile.ZIP_DEFLATED


def _is_xml_part(name: str) -> bool:
    return name.lower().endswith((".xml", ".rels"))


def normalize_container(path: str, *, content_types_prune: bool = True) -> NormalizeResult:
    """Rewrite ``path`` into Marcut's canonical package shape.

    See the module docstring and ADR 0002. Idempotent by construction:
    normalizing an already-normalized package produces the same bytes.
    """
    result = NormalizeResult()
    temp_path = path + ".tmp_normalize"

    try:
        with zipfile.ZipFile(path, "r") as zin:
            infos = zin.infolist()
            # Last occurrence wins for a duplicated name, matching
            # ``rewrite_docx_zip`` and ``OpcPackage``.
            kept: Dict[str, str] = {}
            source_order: List[str] = []
            for info in infos:
                if _is_droppable(info.filename):
                    result.dropped.append(info.filename)
                    continue
                key = part_names.part_key(info.filename)
                if key in kept:
                    result.dropped.append(info.filename)
                kept[key] = info.filename
                if key not in source_order:
                    source_order.append(key)

            spellings = _reference_spellings(zin, list(kept.values()))
            names: List[str] = []
            for key in source_order:
                original = kept[key]
                referenced = spellings.get(key)
                if referenced and referenced != original:
                    result.renamed[key] = referenced
                    names.append(referenced)
                else:
                    names.append(original)

            ordered = _ordered_entries(names)
            present_extensions = {
                part_names.extension_of(name) for name in ordered
            }
            present_extensions.discard("")
            present_parts = {part_names.part_key(name) for name in ordered}

            read_name = {part_names.part_key(name): kept[part_names.part_key(name)] for name in ordered}

            with zipfile.ZipFile(temp_path, "w") as zout:
                for name in ordered:
                    data = zin.read(read_name[part_names.part_key(name)])
                    if part_names.part_key(name) == _CONTENT_TYPES.lower():
                        rewritten, pruned, pruned_overrides = _rewrite_content_types(
                            data,
                            present_extensions=present_extensions,
                            present_parts=present_parts,
                            renamed=result.renamed,
                            prune=content_types_prune,
                        )
                        result.pruned_defaults = pruned
                        result.pruned_overrides = pruned_overrides
                        if rewritten is not None:
                            data = rewritten
                            result.reserialized.append(name)
                    elif _is_xml_part(name):
                        rewritten = _serialize_xml(data)
                        if rewritten is not None:
                            data = rewritten
                            result.reserialized.append(name)
                    info = _canonical_info(name, compress_type=_compress_type_for(name))
                    zout.writestr(info, data)
                    _zero_external_attr(info)
                    result.entries.append(name)
    except Exception:
        _discard(temp_path)
        raise

    _replace_archive(path, temp_path)
    result.normalized = True
    return result
