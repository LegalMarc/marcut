"""Relationship-id references inside part XML.

One walker for every attribute in the OPC relationships namespace that
carries an ``rId`` (``r:id``, ``r:embed``, ``r:link``, ``r:pict``,
``r:href``, and the chart-specific ``r:dm``/``r:lo``/``r:qs``/``r:cs``), so
dangling-reference detection and reference inventories never have to
re-enumerate that list.

:func:`still_attached` answers the other question every element-removing
pass asks: is this node still in the tree, or inside a subtree an earlier
step already detached?

:func:`rel_ids_targeting` is the other direction -- the ``*.rels`` side --
answering "which part references this one, under which ``rId``" for the
plan phase of a removal (a quarantined image, a deleted embedding).
"""

from __future__ import annotations

from typing import Dict, Iterator, NamedTuple, Set

R_NAMESPACE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

#: Local names of relationship-id attributes, in spec order.
R_ID_ATTRIBUTES = ("id", "embed", "link", "pict", "href", "dm", "lo", "qs", "cs")

_R_ID_QNAMES = tuple(f"{{{R_NAMESPACE}}}{local}" for local in R_ID_ATTRIBUTES)


class RReference(NamedTuple):
    """One ``r:*`` relationship-id reference found in a part."""

    element_tag: str
    attribute: str
    r_id: str


def iter_r_references(root) -> Iterator[RReference]:
    """Yield every ``r:*`` relationship-id reference under ``root``.

    ``root`` is an ``lxml`` element; the walk includes ``root`` itself.
    Empty attribute values are skipped (they reference nothing).
    """
    for element in root.iter():
        attrib = getattr(element, "attrib", None)
        if not attrib:
            continue
        for qname, local in zip(_R_ID_QNAMES, R_ID_ATTRIBUTES):
            value = attrib.get(qname)
            if value:
                yield RReference(str(element.tag), local, str(value))


def rel_ids_targeting(zin, items, targets) -> Dict[str, Set[str]]:
    """``{source part -> relationship ids resolving to one of ``targets``}``.

    Plan-phase resolution, done from the ``*.rels`` parts alone so the
    stream phase never has to look a relationship up: given the set of part
    keys about to be removed, it says which part references them and under
    which ``rId``. ``targets`` holds :func:`~marcut.docx_pkg.opc.names.part_key`
    values; external relationships are skipped, since they resolve to a URL
    rather than to a part.
    """
    from ..xml_utils import _safe_fromstring
    from .names import part_key, rels_source_part, resolve_target

    references: Dict[str, Set[str]] = {}
    if not targets:
        return references
    for item in items:
        name = item.filename
        if not name.endswith(".rels"):
            continue
        try:
            root = _safe_fromstring(zin.read(name))
        except Exception:
            continue
        source = rels_source_part(name)
        if not source:
            continue
        for rel in root:
            rel_id = rel.get("Id") or ""
            target = rel.get("Target") or ""
            if not rel_id or (rel.get("TargetMode") or "") == "External":
                continue
            if part_key(resolve_target(name, target)) in targets:
                references.setdefault(source, set()).add(rel_id)
    return references


def still_attached(element, root) -> bool:
    """Is ``element`` still inside ``root``'s tree?

    A pass that removes elements while iterating a snapshot of the tree will
    routinely revisit a node whose *ancestor* it already detached. Removing
    it again -- or inserting a placeholder next to it -- would write into a
    subtree that is no longer part of the document. Two identical private
    copies of this walk existed (``zip_postprocess`` for OLE placeholders,
    ``probes/media`` for quarantined pictures) before it moved here.
    """
    node = element
    while node is not None:
        if node is root:
            return True
        node = node.getparent()
    return False
