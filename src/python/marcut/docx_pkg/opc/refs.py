"""Relationship-id references inside part XML.

One walker for every attribute in the OPC relationships namespace that
carries an ``rId`` (``r:id``, ``r:embed``, ``r:link``, ``r:pict``,
``r:href``, and the chart-specific ``r:dm``/``r:lo``/``r:qs``/``r:cs``), so
dangling-reference detection and reference inventories never have to
re-enumerate that list.
"""

from __future__ import annotations

from typing import Iterator, NamedTuple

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
