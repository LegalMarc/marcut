"""``word/people.xml`` and the rest of the comments family (P6).

``people.xml`` is the roster Word keeps of everyone who left a comment or a
tracked change. Each ``w15:person`` carries a display name, and its
``w15:presenceInfo`` carries a ``w15:userId`` -- an Azure AD object id or a
Windows SID, which is a *directory identity*: it resolves to a real person
in the tenant and is byte-identical in every document that person has
touched. Nothing in Word's UI shows the part, and Document Inspector does
not report it.

Ownership, deliberately split (P6 deviation): this probe owns the
*observation* and the part-level decision (remove the part outright, or
keep it with the presence information stripped).
``probes/revisions.py``'s ``anonymize_revision_authors`` pass also rewrites
a ``w15:person`` it finds, and the two are idempotent with respect to each
other -- whichever runs first makes the change and records it, the other
sees nothing left to do and records nothing. That keeps the F2 fix working
when ``clean_people_identities`` is off, without either probe reporting a
surface twice.
"""

from __future__ import annotations

from typing import Any, List

from ._util import NS, part_xml
from .base import (
    Action,
    Category,
    InspectContext,
    LocatorKind,
    ProbeFinding,
    ProbeSpec,
    Scope,
    Severity,
)
from .revisions import ANONYMOUS_AUTHOR

_W = NS["w"]
_W15 = NS["w15"]
_W16CEX = "http://schemas.microsoft.com/office/word/2018/wordml/cex"

PEOPLE_PART = "word/people.xml"
COMMENTS_EXTENSIBLE_PART = "word/commentsextensible.xml"

_PERSON = f"{{{_W15}}}person"
_PRESENCE = f"{{{_W15}}}presenceInfo"
_W15_AUTHOR = f"{{{_W15}}}author"
_W15_USER_ID = f"{{{_W15}}}userId"
_W15_PROVIDER = f"{{{_W15}}}providerId"
_DATE_UTC = f"{{{_W16CEX}}}dateUtc"
_COMMENT = f"{{{_W}}}comment"
_W_ID = f"{{{_W}}}id"
_COMMENT_MARKER_TAGS = (
    f"{{{_W}}}commentReference",
    f"{{{_W}}}commentRangeStart",
    f"{{{_W}}}commentRangeEnd",
)

#: Largest comments part the plan phase will parse, the same bound and the
#: same reasoning as ``story.MAX_BOOKMARK_SCAN_BYTES``: over it the marker
#: pass does nothing rather than delete a marker whose comment may exist.
MAX_COMMENT_SCAN_BYTES = 4 * 1024 * 1024


def _is_people_part(name: str) -> bool:
    return name.lower() == PEOPLE_PART


def _is_comments_extensible(name: str) -> bool:
    return name.lower() == COMMENTS_EXTENSIBLE_PART


def _is_comments_part(name: str) -> bool:
    """``word/comments.xml`` and the glossary's, where the comments live."""
    lowered = name.lower()
    return lowered in ("word/comments.xml", "word/glossary/comments.xml")


def comment_scope(name: str) -> str:
    """Which comment-id namespace a part belongs to.

    ``word/comments.xml`` numbers its comments from 0 and so does
    ``word/glossary/comments.xml``; the two are unrelated documents that
    happen to share a package. A marker in ``word/document.xml`` resolves
    against the first, a marker in ``word/glossary/document.xml`` against
    the second.
    """
    return "word/glossary" if name.lower().startswith("word/glossary/") else "word"


def _any_comment_removal(settings) -> bool:
    return bool(
        settings.clean_review_comments_visible or settings.clean_review_comments_hidden
    )


def _people_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    root = part_xml(pkg, PEOPLE_PART)
    if root is None:
        return []
    authors: List[str] = []
    user_ids: List[str] = []
    providers: List[str] = []
    for person in root.iter(_PERSON):
        author = person.get(_W15_AUTHOR)
        if author:
            authors.append(author)
        for presence in person.iter(_PRESENCE):
            user_id = presence.get(_W15_USER_ID)
            if user_id:
                user_ids.append(user_id)
            provider = presence.get(_W15_PROVIDER)
            if provider:
                providers.append(provider)
    if not authors and not user_ids:
        return []
    identities: List[Any] = [
        ("email" if "@" in author else "person", author)
        for author in sorted(set(authors))
    ]
    identities.extend(("account_id", value) for value in sorted(set(user_ids)))
    return [ProbeFinding(
        part=PEOPLE_PART,
        locator_kind=LocatorKind.XPATH,
        locator_value="w15:people/w15:person",
        before={
            "authors": sorted(set(authors)),
            "user_ids": sorted(set(user_ids)),
            "providers": sorted(set(providers)),
        },
        count=len(authors) or len(user_ids),
        samples=ctx.sample(sorted(set(authors))),
        severity=Severity.CRITICAL if user_ids else Severity.HIGH,
        category=Category.IDENTITY,
        evidence=[f"{len(user_ids)} directory identity/identities"],
        identity_values=identities,
    )]


def _comments_retained(settings) -> bool:
    """Does any comment survive this scrub?"""
    return not (
        settings.clean_review_comments_visible and settings.clean_review_comments_hidden
    )


def _revisions_retained(settings) -> bool:
    """Do tracked changes survive this scrub?

    ``clean_track_changes`` accepts every revision, which leaves no
    ``w:ins``/``w:del`` for a ``people.xml`` entry to be the author of.
    """
    return not settings.clean_track_changes


class PeopleIdentitiesProbe:
    """``clean_people_identities``: the comment/revision author roster."""

    id = "comments.people"

    spec = ProbeSpec(
        id=id,
        surface="word/people.xml authors and their directory identities",
        category=Category.IDENTITY,
        default_severity=Severity.CRITICAL,
        settings=("clean_people_identities",),
        scope=Scope.ZIP_STREAM,
        glossary_key="People & Presence",
        parts=(PEOPLE_PART,),
        scanned_by_redaction=False,
        explanation=(
            "w15:presenceInfo carries an Azure AD user id, a directory identity "
            "identical in every document that person touched."
        ),
    )

    def plan(self, zin, items, settings):
        """Remove the whole part when nothing can reference it any more.

        A ``people.xml`` with no comment and no tracked change left to be
        the author of is pure residue, and Word neither needs nor misses
        it. Anything short of that keeps the part (with the presence
        information stripped) so Word's review pane still resolves each
        comment to an author.
        """
        from .base import RemovalPlan

        plan = RemovalPlan()
        if not settings.clean_people_identities:
            return plan
        if _comments_retained(settings) or _revisions_retained(settings):
            return plan
        for item in items:
            if _is_people_part(item.filename):
                plan.removed_parts.add(item.filename)
        return plan

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _people_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_people_identities or not _is_people_part(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        preserved = ctx.state.get("revisions.preserve_authors") or frozenset()
        anonymized = 0
        presence_removed = 0
        for person in root.iter(_PERSON):
            if person.get(_W15_AUTHOR) in preserved:
                continue
            for presence in list(person.findall(_PRESENCE)):
                person.remove(presence)
                presence_removed += 1
            if person.get(_W15_AUTHOR) not in (None, ANONYMOUS_AUTHOR):
                person.set(_W15_AUTHOR, ANONYMOUS_AUTHOR)
                anonymized += 1
        if not anonymized and not presence_removed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.ANONYMIZED,
            part=editor.name,
            detail=(
                f"{anonymized} author name(s) anonymized, "
                f"{presence_removed} presence record(s) removed"
            ),
            locator_value="w15:people/w15:person",
        )
        return True


class CommentsExtensibleProbe:
    """``clean_review_comments_hidden`` deepening: ``commentsExtensible``.

    ``word/commentsExtensible.xml`` is the part Word 2019 and later write
    alongside the comments themselves, and it carries a ``w16cex:dateUtc``
    per comment -- a UTC timestamp to the second, independent of the
    ``w:date`` on the comment, and one the hidden-comment setting never
    reached. Removing the timestamp rather than the entry keeps the part's
    join to the comment intact.
    """

    id = "comments.extensible"

    spec = ProbeSpec(
        id=id,
        surface="word/commentsExtensible.xml UTC comment timestamps",
        category=Category.TIMESTAMPS,
        default_severity=Severity.MEDIUM,
        settings=("clean_review_comments_hidden",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Hidden/Resolved Review Comments",
        parts=("word/commentsExtensible.xml",),
        scanned_by_redaction=False,
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        root = part_xml(pkg, "word/commentsExtensible.xml")
        if root is None:
            return []
        dates = [
            element.get(_DATE_UTC)
            for element in root.iter()
            if element.get(_DATE_UTC)
        ]
        if not dates:
            return []
        return [ProbeFinding(
            part="word/commentsExtensible.xml",
            locator_kind=LocatorKind.ATTRIBUTE,
            locator_value="@w16cex:dateUtc",
            before=sorted(set(dates)),
            count=len(dates),
            samples=ctx.sample(sorted(set(dates))),
            timeline_values=[("comment", value) for value in sorted(set(dates))[: ctx.max_samples]],
        )]

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_review_comments_hidden:
            return False
        if not _is_comments_extensible(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        removed = 0
        for element in root.iter():
            if _DATE_UTC in getattr(element, "attrib", {}):
                del element.attrib[_DATE_UTC]
                removed += 1
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=f"{removed} UTC comment timestamp(s)",
            locator_value="@w16cex:dateUtc",
        )
        return True


class CommentMarkersProbe:
    """The ``w:commentReference`` family, in the stream pass.

    A comment lives in ``word/comments.xml``; what points at it is a
    ``w:commentRangeStart``/``w:commentRangeEnd`` pair and a
    ``w:commentReference``, all three in the story part, all three naming
    the comment by ``w:id``. Remove the comment and leave the markers and
    the ``w:id`` dangles, which ``validate_package`` reports as
    ``COMMENT_REF_DANGLING``.

    ``MetadataHardener`` has always stripped them on the object graph, and
    the shipped pipeline runs that pass first -- so no released output was
    affected. But a bare ``rewrite_docx_zip()`` skips the hardener, and the
    stream pass is where every other reference-to-a-removed-part decision
    now lives (``container.HeadersFootersProbe``, for exactly the same
    defect). Both passes are idempotent with respect to each other:
    whichever runs first removes the markers and the other finds none.
    """

    id = "comments.markers"

    spec = ProbeSpec(
        id=id,
        surface="w:commentReference/w:commentRangeStart/w:commentRangeEnd markers",
        category=Category.IDENTITY,
        default_severity=Severity.LOW,
        settings=("clean_review_comments_visible", "clean_review_comments_hidden"),
        scope=Scope.ZIP_STREAM,
        glossary_key="Visible Review Comments",
        parts=("word/document.xml",),
        scanned_by_redaction=False,
        explanation=(
            "A comment marker that names a comment this scrub removed is a "
            "dangling reference, and Word offers to repair the document."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        del pkg, ctx
        # The comments themselves are reported by ``container.comments_*``;
        # a marker is the pointer, not a surface of its own.
        return []

    def plan(self, zin, items, settings):
        """Resolve which comment ids survive, from the comments parts alone."""
        from ..zip_postprocess import part_is_removed_by_settings
        from ..xml_utils import _safe_fromstring
        from .base import RemovalPlan

        plan = RemovalPlan()
        if not _any_comment_removal(settings):
            return plan
        for item in items:
            if not _is_comments_part(item.filename):
                continue
            if part_is_removed_by_settings(item.filename, settings):
                continue
            if item.file_size > MAX_COMMENT_SCAN_BYTES:
                plan.comment_scan_complete = False
                continue
            try:
                root = _safe_fromstring(zin.read(item.filename))
            except Exception:
                plan.comment_scan_complete = False
                continue
            scope = plan.surviving_comment_ids.setdefault(
                comment_scope(item.filename), set()
            )
            for comment in root.iter(_COMMENT):
                value = comment.get(_W_ID)
                if value is not None:
                    scope.add(value)
        return plan

    def apply(self, editor, settings, plan, ctx) -> bool:
        from .story import is_story_entry

        if not _any_comment_removal(settings) or not plan.comment_scan_complete:
            return False
        if not is_story_entry(editor.name) or _is_comments_part(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        surviving = plan.surviving_comment_ids.get(
            comment_scope(editor.name), frozenset()
        )
        removed = 0
        for tag in _COMMENT_MARKER_TAGS:
            for element in list(root.iter(tag)):
                if element.get(_W_ID) in surviving:
                    continue
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    removed += 1
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id,
            Action.REMOVED,
            part=editor.name,
            detail=f"{removed} marker(s) naming a removed comment",
            locator_value="w:commentReference | w:commentRangeStart | w:commentRangeEnd",
        )
        return True


def build_probes() -> List[Any]:
    return [PeopleIdentitiesProbe(), CommentsExtensibleProbe(), CommentMarkersProbe()]


__all__ = [
    "COMMENTS_EXTENSIBLE_PART",
    "comment_scope",
    "CommentMarkersProbe",
    "CommentsExtensibleProbe",
    "PEOPLE_PART",
    "PeopleIdentitiesProbe",
    "build_probes",
]
