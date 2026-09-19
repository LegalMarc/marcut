"""Relationship-type predicates.

A relationship ``Type`` is a URI, and substring tests against it are a
footgun: ``"ink" in r_type`` is also true for every *hyperlink*
relationship, which is exactly the bug (B1) that deleted hyperlink
relationships whenever ink cleanup was on and hyperlink cleanup was off.
Match on the URI's last path segment instead -- that segment is the
relationship's actual name, and it is stable across the Microsoft
namespace revisions (``/office/2010/relationships/ink``,
``/office/2016/...``) that a hard-coded URI list would miss.
"""

from __future__ import annotations

#: Last path segment of the ink relationship type, in every namespace revision.
INK_RELATIONSHIP_NAME = "ink"


def relationship_name(reltype: str) -> str:
    """Last path segment of a relationship type URI, lower-cased."""
    return (reltype or "").rstrip("/").rpartition("/")[2].lower()


def is_ink_relationship_type(reltype: str) -> bool:
    """True only for the ink relationship type -- never for ``hyperlink``."""
    return relationship_name(reltype) == INK_RELATIONSHIP_NAME


def is_hyperlink_relationship_type(reltype: str) -> bool:
    return relationship_name(reltype) == "hyperlink"
