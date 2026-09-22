"""Batch-scoped identifier lineage (metadata coverage gap E).

Compares the ``correlation_ids`` of the documents processed together in
one run -- exact ``(kind, value)`` matches, case-folded, nothing fuzzy --
and returns one :class:`~marcut.inventory_schema.Lineage` per document.
Pure by construction: this module imports no I/O, no settings and no
environment, and a test pins that import list. Nothing here outlives the
call; persistence across runs is the deliberately deferred design in
``docs/design/local_rag_cross_document.md``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from ..inventory_schema import (
    FileRef,
    Lineage,
    LineageMeaning,
    LineageShared,
    LineageStrength,
)

__all__ = [
    "LineageEntry",
    "MEANING_BY_KIND",
    "V2_KINDS",
    "compare_correlation_ids",
]


@dataclass
class LineageEntry:
    """What the comparison knows about one document: its identity, its
    correlation ids as ``(kind, value)`` pairs, and whether the inventory
    that produced them was truncated (a possible false negative)."""

    ref: FileRef
    correlation_ids: Sequence[Tuple[str, str]] = field(default_factory=tuple)
    truncated: bool = False


#: The decision table from the design spike, one row per kind. A kind not
#: listed here is compared and reported as ``same_tools`` / ``weak``, the
#: conservative reading, so a new correlation kind never goes missing.
MEANING_BY_KIND: Dict[str, Tuple[LineageMeaning, LineageStrength]] = {
    "document_guid": (LineageMeaning.SAME_ORIGIN, LineageStrength.STRONG),
    "rsid_root": (LineageMeaning.SAME_ORIGIN, LineageStrength.STRONG),
    "sharepoint_document_id": (LineageMeaning.SAME_ORIGIN, LineageStrength.STRONG),
    "comment_durable_id": (LineageMeaning.COPIED_OBJECT, LineageStrength.STRONG),
    "chartex_series_id": (LineageMeaning.COPIED_OBJECT, LineageStrength.STRONG),
    "rsid": (LineageMeaning.SHARED_SESSION, LineageStrength.MODERATE),
    "doc_part_guid": (LineageMeaning.COPIED_OBJECT, LineageStrength.MODERATE),
    "custom_xml_item_id": (LineageMeaning.COPIED_OBJECT, LineageStrength.MODERATE),
    "ole_revision_number": (LineageMeaning.COPIED_OBJECT, LineageStrength.MODERATE),
    "custom_xml_schema": (LineageMeaning.SAME_TOOLS, LineageStrength.WEAK),
    "ole_clsid": (LineageMeaning.SAME_TOOLS, LineageStrength.WEAK),
    "tenant_id": (LineageMeaning.SAME_ORGANIZATION, LineageStrength.ORGANIZATIONAL),
    "sensitivity_label_id": (LineageMeaning.SAME_ORGANIZATION, LineageStrength.ORGANIZATIONAL),
    "sharepoint_content_type": (LineageMeaning.SAME_ORGANIZATION, LineageStrength.ORGANIZATIONAL),
    "sharepoint_activity": (LineageMeaning.SAME_ORGANIZATION, LineageStrength.ORGANIZATIONAL),
}

#: Kinds whose stock values (Word's built-in list gallery, Office's own
#: theme families) countless unrelated documents share, and for which no
#: allowlist exists yet (design spike Q-E8). Not compared in v1.
V2_KINDS = frozenset({"list_nsid", "list_tmpl", "theme_family_id", "theme_family_vid"})


def _same_ref(a: FileRef, b: FileRef) -> bool:
    return a.file_name == b.file_name and a.sha256 == b.sha256


def compare_correlation_ids(entries: Sequence[LineageEntry], batch_id: str) -> List[Lineage]:
    """One :class:`Lineage` per entry, in input order.

    Two entries with the same sha256 are the same file: listed under
    ``same_file`` and never compared with each other. Every other pair is
    compared on every kind outside :data:`V2_KINDS`; a match is reported
    identically to both documents (the symmetry invariant).
    """
    results: List[Lineage] = []
    folded: List[Dict[Tuple[str, str], str]] = []
    #: The one spelling every report shows for a key: the first seen in
    #: input order, so partners carry byte-identical entries.
    display: Dict[Tuple[str, str], str] = {}
    for entry in entries:
        seen: Dict[Tuple[str, str], str] = {}
        for kind, value in entry.correlation_ids:
            kind = (kind or "").strip()
            text = (value or "").strip()
            if not kind or not text or kind in V2_KINDS:
                continue
            key = (kind, text.lower())
            seen.setdefault(key, text)
            display.setdefault(key, text)
        folded.append(seen)

    for index, entry in enumerate(entries):
        compared: List[FileRef] = []
        same_file: List[FileRef] = []
        truncated_elsewhere: List[FileRef] = []
        shared: Dict[Tuple[str, str], LineageShared] = {}
        for other_index, other in enumerate(entries):
            if other_index == index:
                continue
            if entry.ref.sha256 and other.ref.sha256 and entry.ref.sha256 == other.ref.sha256:
                same_file.append(other.ref)
                continue
            compared.append(other.ref)
            if other.truncated:
                truncated_elsewhere.append(other.ref)
            for key in folded[index]:
                if key not in folded[other_index]:
                    continue
                kind = key[0]
                meaning, strength = MEANING_BY_KIND.get(
                    kind, (LineageMeaning.SAME_TOOLS, LineageStrength.WEAK)
                )
                record = shared.get(key)
                if record is None:
                    record = LineageShared(
                        kind=kind, value=display[key], documents=[entry.ref],
                        meaning=meaning, strength=strength,
                    )
                    shared[key] = record
                if not any(_same_ref(other.ref, ref) for ref in record.documents):
                    record.documents.append(other.ref)
        for record in shared.values():
            record.documents.sort(key=lambda ref: (ref.file_name, ref.sha256 or ""))
        results.append(Lineage(
            batch_id=batch_id,
            compared_with=compared,
            same_file=same_file,
            truncated=entry.truncated,
            truncated_elsewhere=truncated_elsewhere,
            shared=sorted(
                shared.values(),
                key=lambda s: (_STRENGTH_ORDER[s.strength], s.kind, s.value.lower()),
            ),
        ))
    return results


_STRENGTH_ORDER = {
    LineageStrength.STRONG: 0,
    LineageStrength.MODERATE: 1,
    LineageStrength.ORGANIZATIONAL: 2,
    LineageStrength.WEAK: 3,
}
