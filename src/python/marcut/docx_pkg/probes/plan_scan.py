"""The plan phase's one pass over the package's XML parts (P6-F11).

Three probes need to know something about every surviving part before the
stream phase starts: ``story.AutomaticBookmarksProbe`` needs the bookmark
names any part still references, ``styles_fonts_theme`` needs the style
ids and font names any part still references, and
``comments.CommentMarkersProbe`` needs the ids of the comments that
survive. All three questions are answered from the same parse, and each
used to run its own full pass -- so ``word/document.xml``, routinely the
largest XML part in the package, was read and parsed twice before a
single entry was streamed, and the comments parts a third time (Q6).

This module is that one pass. It is shared through a cache on the
``ZipFile`` itself, because a probe's ``plan(zin, items, settings)``
signature gives it nowhere else to put a value another probe will want:
the entry is keyed on the *identity* of the settings object it was
computed for, so a second rewrite (a new ``ZipFile`` and a new settings
object) can never read a stale answer.

MEMORY BOUND: unchanged from the two passes it replaces. Only XML parts
under ``word/`` are read, never media, and a part over
``MAX_PLAN_SCAN_BYTES`` is skipped with the matching completeness flag
cleared -- which makes the pruning conservative rather than wrong
(``tests/test_large_docx_performance.py``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Set

from ..xml_utils import _safe_fromstring

__all__ = ["MAX_PLAN_SCAN_BYTES", "PlanScan", "plan_scan"]

#: Largest part any plan-phase scan will parse -- the single bound for all
#: of them (Q5). The bookmark scan, the style/font reference scan and the
#: comments probe's surviving-id scan each carried their own copy of the
#: same 4 MiB constant, two of which no code read any more. Over the bound
#: a part is skipped and the matching completeness flag is cleared, which
#: makes every pruning decision conservative rather than wrong and keeps
#: the plan phase independent of document size
#: (``tests/test_large_docx_performance.py``).
MAX_PLAN_SCAN_BYTES = 4 * 1024 * 1024

_CACHE_ATTR = "_marcut_plan_scan"


@dataclass
class PlanScan:
    """What one pass over the surviving parts found."""

    referenced_bookmarks: Set[str] = field(default_factory=set)
    #: False when a *story* part was too large or unparseable.
    bookmark_scan_complete: bool = True
    referenced_style_ids: Set[str] = field(default_factory=set)
    referenced_font_names: Set[str] = field(default_factory=set)
    #: False when *any* scannable part was too large or unparseable.
    reference_scan_complete: bool = True
    #: Surviving comment ids, keyed by story scope (``word``,
    #: ``word/glossary``) -- the two number their comments independently
    #: (Q1). Populated only when the scrub removes comments at all.
    surviving_comment_ids: Dict[str, Set[str]] = field(default_factory=dict)
    #: False when a *comments* part was too large or unparseable.
    comment_scan_complete: bool = True


def plan_scan(zin, items, settings) -> PlanScan:
    """The shared scan, computed once per ``(ZipFile, settings)`` pair."""
    cached = getattr(zin, _CACHE_ATTR, None)
    if cached is not None and cached[0] is settings:
        return cached[1]
    result = _scan(zin, items, settings)
    try:
        setattr(zin, _CACHE_ATTR, (settings, result))
    except AttributeError:  # pragma: no cover - ZipFile always accepts one
        pass
    return result


def _scan(zin, items, settings) -> PlanScan:
    from ..zip_postprocess import part_is_removed_by_settings
    from .comments import (
        _any_comment_removal,
        _is_comments_part,
        collect_surviving_comment_ids,
        comment_scope,
    )
    from .story import _referenced_bookmark_names, is_story_entry
    from .styles_fonts_theme import (
        _collect_references,
        _is_scannable_part,
        _is_style_definition_part,
    )

    wants_comments = _any_comment_removal(settings)
    result = PlanScan()
    for item in items:
        name = item.filename
        wants_references = _is_scannable_part(name)
        wants_bookmarks = is_story_entry(name)
        wants_comment_ids = wants_comments and _is_comments_part(name)
        if not (wants_references or wants_bookmarks or wants_comment_ids):
            continue
        # A part this scrub deletes cannot reference anything, and its
        # comments do not survive it either.
        if part_is_removed_by_settings(name, settings):
            continue
        if item.file_size > MAX_PLAN_SCAN_BYTES:
            result.reference_scan_complete &= not wants_references
            result.bookmark_scan_complete &= not wants_bookmarks
            result.comment_scan_complete &= not wants_comment_ids
            continue
        try:
            root = _safe_fromstring(zin.read(name))
        except Exception:
            result.reference_scan_complete &= not wants_references
            result.bookmark_scan_complete &= not wants_bookmarks
            result.comment_scan_complete &= not wants_comment_ids
            continue
        if wants_comment_ids:
            result.surviving_comment_ids.setdefault(
                comment_scope(name), set()
            ).update(collect_surviving_comment_ids(root))
        if wants_bookmarks:
            result.referenced_bookmarks.update(_referenced_bookmark_names(root))
        if not wants_references:
            continue
        styles, fonts = _collect_references(root)
        result.referenced_font_names.update(fonts)
        if not _is_style_definition_part(name):
            result.referenced_style_ids.update(styles)
    return result
