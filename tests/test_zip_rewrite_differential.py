"""F4: a real byte-identity gate for the P1 ZIP-rewrite restructure.

``zip_postprocess.rewrite_docx_zip()`` was restructured into a plan phase
and a stream phase (docs/design/metadata_inventory_v2.md) with the intent
that PR1 stays byte-identical to the pre-restructure implementation except
for one deliberate fix, B1 (see ``opc/reltypes.py``): the old code matched
the ink relationship type with ``"ink" in r_type``, which is also true for
every *hyperlink* relationship (``".../relationships/hyperlink"`` contains
"ink"), so turning on ``clean_ink_annotations`` used to also strip hyperlink
relationships regardless of ``clean_hyperlink_urls`` -- that setting never
governed relationship removal at this layer in either version. The new code
matches the relationship type's exact last path segment, so hyperlink
relationships now survive ink cleanup.

A second exception, F1, was added by the P4 review: ``clean_ole_objects``
deleted ``word/embeddings/*`` and its relationship but left the
``w:object`` / ``c:externalData`` that referenced it behind, pointing at
nothing. That dangling ``r:id`` fails ``opc/validate.py``'s output gate, so
the current code prunes those references in the same pass (see
``_is_expected_f1_difference``).

This runs the frozen pre-P1 copy (``tests/legacy/zip_postprocess_pre_p1.py``)
and the current implementation over the same input across every single
setting toggled alone, all-on, all-off, and a batch of seeded random
subsets, and diffs every resulting ZIP entry's identity-relevant metadata.
Any difference other than the B1 hyperlink-survival case is a byte-identity
regression.
"""
from __future__ import annotations

import hashlib
import random
import shutil
import struct
import zipfile
from collections import Counter
from dataclasses import fields
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

import pytest

from marcut.docx_pkg.binary import emf as emf_parser
from marcut.docx_pkg.binary import jpeg as jpeg_parser
from marcut.docx_pkg.binary import png as png_parser
from marcut.docx_pkg.binary import svg as svg_parser
from marcut.docx_pkg.opc.reltypes import is_hyperlink_relationship_type
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg import zip_postprocess as NEW
from tests import binary_fixtures as bfx
from tests.docx_io_golden import fixtures as fx
from tests.legacy import zip_postprocess_pre_p1 as OLD

#: Settings introduced after the frozen pre-P1 module was taken. The gate
#: below proves the P1 *restructure* changed no output; it cannot compare a
#: setting whose behavior the frozen copy predates and will never implement,
#: so those are pinned off in every combination. Their own behavior is
#: tested by the suites that own them
#: (``tests/test_container_normalization.py``,
#: ``tests/test_docx_revisions_gaps.py``). Note also that
#: ``normalize_container`` never reaches ``rewrite_docx_zip`` at all -- it
#: runs in ``DocxMap._finalize_container``, outside this gate by design.
POST_P1_SETTINGS = frozenset({
    "normalize_container", "anonymize_revision_authors", "replace_unparseable_media",
    # P5 story-part settings (``tests/test_story_probes.py`` owns them).
    # ``clean_hyperlink_urls`` and ``clean_spell_grammar_state`` are
    # deliberately *not* pinned (P5-Q1): P5 *deepened* them (``@w:tooltip``,
    # ``@w:docLocation`` and a HYPERLINK field's own address; ``w:proofErr``)
    # rather than adding them, so unlike the rest of this list they have
    # pre-P1 behavior the frozen copy does implement and this gate should
    # keep exercising. Pinning them off would throw that coverage away; the
    # alternative, adding the deepened surfaces to the fixture, cannot work
    # either -- the frozen copy will never implement them, so it would only
    # buy a fourth permanent exception. What was missing was the trap:
    # nothing said what happens if someone adds one of those surfaces to a
    # fixture later. ``test_no_fixture_carries_a_p5_deepened_surface`` below
    # is that guard, and names this list as the fix.
    "clean_bookmarks_auto", "clean_identity_fields", "clean_field_caches",
    "clean_editor_permissions", "clean_para_ids",
    "clean_original_filenames", "clean_hidden_paste_provenance", "clean_alt_chunks",
    # Post-release coverage gap A (``w:subDoc``), same reasoning.
    "clean_sub_documents",
    # P6 package-part settings (``tests/test_package_part_probes.py`` owns
    # them). Same reasoning as the P5 block above: the frozen copy predates
    # them and will never implement them, so there is nothing to compare.
    # The P6 *deepenings* of pre-existing settings are deliberately not
    # pinned, for the same reason ``clean_hyperlink_urls`` is not: they have
    # pre-P1 behavior the frozen copy does implement, and this gate should
    # keep exercising it. ``clean_headers_footers`` is the one whose
    # deepening the gate cannot absorb silently, and it has its own narrow,
    # composable exception (``_is_expected_p6_difference``)
    # rather than a pin.
    "clean_dublin_core_extended", "clean_editor_state", "clean_style_fingerprint",
    "clean_font_fingerprint", "clean_theme_identity", "clean_numbering_ids",
    "clean_people_identities", "clean_chart_caches", "clean_web_extensions",
    "clean_sensitivity_labels",
    # P8 (plan item 10): the ``docProps/core.xml``, ``docProps/app.xml``
    # and ``word/settings.xml`` surfaces moved out of
    # ``MetadataHardener.scrub_metadata`` into stream probes. The frozen
    # copy is a copy of ``rewrite_docx_zip`` *only* -- it never implemented
    # a single one of these (``grep 'settings.clean_author'`` over it
    # returns nothing, and the same for every other name below), because
    # the object graph did that work. So there is nothing to compare, the
    # same situation as every other name in this list, and the same
    # remedy. What the move preserves is pinned instead by the golden
    # snapshots, which run the whole ``DocxMap`` path, and by
    # ``tests/test_docprops_settings_probes.py``.
    "clean_author", "clean_last_modified_by", "clean_title", "clean_subject",
    "clean_keywords", "clean_comments", "clean_category", "clean_content_status",
    "clean_created_date", "clean_modified_date", "clean_last_printed",
    "clean_revision_number", "clean_identifier", "clean_language", "clean_version",
    "clean_company", "clean_manager", "clean_total_editing_time",
    "clean_application", "clean_app_version", "clean_template",
    "clean_hyperlink_base", "clean_statistics", "clean_doc_security",
    "clean_scale_crop", "clean_links_up_to_date", "clean_shared_doc",
    "clean_hyperlinks_changed",
    "clean_rsids", "clean_document_guid", "clean_document_variables",
    "clean_mail_merge", "clean_fast_save_data",
    # P5-Q1 kept this one unpinned so the gate would keep covering the
    # pre-P1 behavior; P8 gives the rewrite the ``w:proofState``
    # normalization the object graph used to do, which the frozen copy
    # cannot implement either, so it joins the list.
    "clean_spell_grammar_state",
})

FIELDS: Tuple[str, ...] = tuple(
    f.name for f in fields(MetadataCleaningSettings) if f.name not in POST_P1_SETTINGS
)

_CT = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    b'<Default Extension="xml" ContentType="application/xml"/>'
    b'<Override PartName="/word/document.xml" '
    b'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    b'<Override PartName="/word/ink/ink1.xml" ContentType="application/inkml+xml"/>'
    b'</Types>'
)
_ROOT_RELS = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    b'<Relationship Id="rId1" '
    b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    b'Target="word/document.xml"/></Relationships>'
)
_DOC_RELS = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    b'<Relationship Id="rId2" '
    b'Type="http://schemas.microsoft.com/office/2010/relationships/ink" Target="ink/ink1.xml"/>'
    b'<Relationship Id="rId3" '
    b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
    b'Target="https://example.com/x" TargetMode="External"/>'
    b'<Relationship Id="rId4" '
    b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" '
    b'Target="file:///Users/bob/x.xlsx" TargetMode="External"/>'
    b'</Relationships>'
)
_DOC = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    b'<w:body><w:p><w:hyperlink r:id="rId3"><w:r><w:t>link</w:t></w:r></w:hyperlink></w:p></w:body>'
    b'</w:document>'
)
_INK = b'<?xml version="1.0"?><inkml xmlns="http://www.w3.org/2003/InkML"><trace>1 2</trace></inkml>'
_BAD_RELS = b'<?xml version="1.0"?><Relationships><oops'


def _build_synthetic_docx(path: Path, *, duplicate_entry: bool, malformed_rels: bool) -> None:
    """A minimal DOCX with a hyperlink rel (the B1 case), a duplicate ZIP
    entry (two ``word/document.xml`` writes), and (optionally) a malformed
    ``.rels`` part -- the awkward-package shapes the plan phase must
    tolerate identically to the old single-pass implementation.
    """
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CT)
        z.writestr("_rels/.rels", _ROOT_RELS)
        z.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        z.writestr("word/document.xml", _DOC)
        if duplicate_entry:
            z.writestr("word/document.xml", _DOC.replace(b"link", b"LINK2"))
        z.writestr("word/ink/ink1.xml", _INK)
        if malformed_rels:
            z.writestr("word/_rels/header9.xml.rels", _BAD_RELS)
        # A real, CRC-valid PNG (P3): the previous stand-in had a deliberately
        # bogus CRC, which the new chunk-walking parser correctly refuses --
        # it would have compared "old stripped a chunk" against "new failed
        # closed and kept it", which is not the media difference this gate is
        # meant to reason about.
        z.writestr("word/media/image1.png", bfx.build_png())


def _zip_identity(path: Path) -> List[Tuple[str, tuple, int, int, int, int, str]]:
    """The identity-relevant metadata for every entry, order-independent."""
    with zipfile.ZipFile(path) as z:
        rows = [
            (
                info.filename,
                info.date_time,
                info.compress_type,
                info.external_attr,
                info.create_system,
                info.flag_bits,
                hashlib.sha256(z.read(info.filename)).hexdigest(),
            )
            for info in z.infolist()
        ]
    return sorted(rows)


def _combos() -> List[Tuple[str, Dict[str, bool]]]:
    """all-on, all-off, each field alone, and 25 seeded random subsets.

    Every combination leaves ``POST_P1_SETTINGS`` at ``False`` by omitting
    them: ``MetadataCleaningSettings(**kw)`` then takes their dataclass
    defaults, so they are set explicitly below instead.
    """
    off = {name: False for name in POST_P1_SETTINGS}
    combos: List[Tuple[str, Dict[str, bool]]] = [
        ("ALL_ON", {**{f: True for f in FIELDS}, **off}),
        ("ALL_OFF", {**{f: False for f in FIELDS}, **off}),
    ]
    combos.extend(
        (f"only_{f}", {**{g: (g == f) for g in FIELDS}, **off}) for f in FIELDS
    )
    rng = random.Random(1729)
    for k in range(25):
        combos.append((f"rand{k}", {**{f: rng.random() < 0.5 for f in FIELDS}, **off}))
    return combos


def _parse_relationships(data: bytes) -> Dict[str, Tuple[str, str, str]]:
    """``{Id: (Type, Target, TargetMode)}`` for every ``<Relationship>`` in
    a ``.rels`` part."""
    root = ET.fromstring(data)
    ns = root.tag.split("}")[0].strip("{") if root.tag.startswith("{") else ""
    tag = f"{{{ns}}}Relationship" if ns else "Relationship"
    return {
        el.get("Id"): (el.get("Type") or "", el.get("Target") or "", el.get("TargetMode") or "")
        for el in root.findall(tag)
    }


def _is_expected_b1_difference(
    kw: Dict[str, bool], old_rows, new_rows, old_path: Path, new_path: Path,
    differing: Optional[List[str]] = None,
) -> bool:
    """The one documented exception. ``clean_hyperlink_urls`` never governs
    relationship removal inside ``zip_postprocess.py`` at all (in either
    version -- verified: the string ``"clean_hyperlink_urls"`` does not
    appear in the frozen pre-P1 module); the only setting that touches a
    hyperlink relationship's *survival in the .rels part* there is
    ``clean_ink_annotations``, because the old code's ``"ink" in r_type``
    substring match is also true for ``.../relationships/hyperlink``. So
    the old code drops the hyperlink relationship whenever ink cleanup is
    on, regardless of the hyperlink setting; the new code's exact match
    never does. ``word/_rels/document.xml.rels`` (and only that entry) is
    allowed to differ whenever ``clean_ink_annotations`` is on.

    N7: it is not enough that only that one entry differs -- the old code
    (before this fix) let *any* difference in that one part through, which
    would also have hidden an unrelated regression that happened to land
    only in that .rels part. Parse both sides' relationships and drop the
    hyperlink-typed ones from *each* side's set before comparing: those are
    exactly the relationships this exception exists for (the old side
    wrongly lacks them, the new side correctly has them), so excluding them
    from both is what "the remaining relationship sets must be equal"
    means. Every relationship that survives that filter must match exactly
    by Id/Type/Target/TargetMode on both sides. Only the .rels part's
    sha256/entry metadata may differ; its non-hyperlink relationship
    content may not.
    """
    if not kw.get("clean_ink_annotations"):
        return False
    old_by_name = {row[0]: row for row in old_rows}
    new_by_name = {row[0]: row for row in new_rows}
    if set(old_by_name) != set(new_by_name):
        return False
    if differing is None:
        differing = [name for name in old_by_name if old_by_name[name] != new_by_name[name]]
    if differing != ["word/_rels/document.xml.rels"]:
        return False

    with zipfile.ZipFile(old_path) as zold, zipfile.ZipFile(new_path) as znew:
        old_rels = _parse_relationships(zold.read("word/_rels/document.xml.rels"))
        new_rels = _parse_relationships(znew.read("word/_rels/document.xml.rels"))

    def _sans_hyperlinks(rels: Dict[str, Tuple[str, str, str]]) -> Dict[str, Tuple[str, str, str]]:
        return {rid: rel for rid, rel in rels.items() if not is_hyperlink_relationship_type(rel[0])}

    return _sans_hyperlinks(old_rels) == _sans_hyperlinks(new_rels)


#: Parts the F1 prune actually rewrites: the story parts (the P5
#: definition, so body/headers/footers/notes/comments/glossary) and the
#: chart parts that carry ``c:externalData``.
def _is_f1_part(name: str) -> bool:
    from marcut.docx_pkg.probes.story import is_story_entry

    lowered = name.lower()
    return is_story_entry(name) or (
        lowered.startswith("word/charts/") and lowered.endswith(".xml")
    )


def _rels_name_for(part_name: str) -> str:
    head, _, tail = part_name.rpartition("/")
    return f"{head}/_rels/{tail}.rels" if head else f"_rels/{tail}.rels"


def _removed_rel_ids(source_path: Path, new_path: Path, part_name: str) -> set:
    """Relationship ids the rewrite dropped for ``part_name``.

    Read off the package rather than assumed: the ids present in the
    input's ``.rels`` for this part and gone from the rewritten one. Those
    -- and only those -- are the references the F1 prune is allowed to
    have removed.
    """
    rels_name = _rels_name_for(part_name)
    def _ids(path: Path) -> set:
        with zipfile.ZipFile(path) as z:
            if rels_name not in z.namelist():
                return set()
            try:
                return set(_parse_relationships(z.read(rels_name)))
            except Exception:
                return set()
    return _ids(source_path) - _ids(new_path)


def _f1_normalized(data: bytes, rel_ids: set, *, wide: bool = False):
    """A part with the references to *removed* embeddings reduced to one shape.

    Both sides of the F1 exception are put through this: a
    ``w:object``/``w:control`` that references one of ``rel_ids`` becomes
    the placeholder run the fix writes, and a ``c:externalData`` that
    references one of them goes. On the new side that is a no-op (the fix
    already did it); on the old side it is exactly the fix.

    Narrowed by the P5 review: it used to normalize *every*
    ``w:object``/``w:control``/``c:externalData`` on both sides, which
    erased the difference between "the fix pruned the dangling reference"
    and "something over-pruned an embedded object that was supposed to
    survive". Only references to relationships the rewrite actually
    removed are normalized now, so an object whose relationship is still
    there must match byte for byte.

    ``wide`` restores the old, indiscriminate behavior, and exists for one
    case: a part where the namespace allow-list fix and F1 both landed. The
    old code stripped the VML inside a ``w:object`` -- which is where the
    ``r:id`` lives -- so on that side the object no longer references
    anything, and which relationship it once pointed at cannot be
    recovered from its bytes. The caller still requires the part to be an
    F1 part, the old side to carry an embedded object, and the rewrite to
    have actually removed a relationship for that part.
    """
    from lxml import etree as _etree

    from marcut.docx_pkg.xml_utils import _safe_fromstring

    root = _safe_fromstring(data)
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
    for tag in (f"{C}externalData",):
        for element in list(root.iter(tag)):
            if not wide and not NEW._references_rel(element, rel_ids):
                continue
            parent = element.getparent()
            if parent is not None:
                parent.remove(element)
    for tag in (f"{W}object", f"{W}control"):
        for element in list(root.iter(tag)):
            if not wide and not NEW._references_rel(element, rel_ids):
                continue
            parent = element.getparent()
            if parent is None:
                continue
            index = parent.index(element)
            parent.remove(element)
            if parent.tag == f"{W}r":
                if len(parent) == 0:
                    text = _etree.SubElement(parent, f"{W}t")
                    text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                    text.text = NEW.PLACEHOLDER_OBJECT_TEXT
            else:
                run = _etree.Element(f"{W}r")
                text = _etree.SubElement(run, f"{W}t")
                text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                text.text = NEW.PLACEHOLDER_OBJECT_TEXT
                parent.insert(index, run)
    return _etree.tostring(root)


def _has_embedded_object(data: bytes) -> bool:
    """``data`` carries a ``w:object``/``w:control``/``c:externalData``."""
    from marcut.docx_pkg.xml_utils import _safe_fromstring

    try:
        root = _safe_fromstring(data)
    except Exception:
        return False
    locals_ = {"object", "control", "externalData"}
    return any(
        isinstance(el.tag, str) and el.tag.rpartition("}")[2] in locals_
        for el in root.iter()
    )


def _is_expected_f1_difference(
    kw: Dict[str, bool], old_path: Path, new_path: Path, differing: List[str],
    source_path: Path,
) -> bool:
    """The second documented exception, F1 (P4 review).

    ``clean_ole_objects`` deletes ``word/embeddings/*`` and its
    relationship. The old code stopped there, so the ``w:object`` /
    ``c:externalData`` that referenced the embedding stayed behind with an
    ``r:id`` pointing at nothing -- a dangling reference
    ``opc/validate.py`` fails the output on (``R_REF_DANGLING``), which
    aborted the scrub of every charted document. The new code prunes those
    references in the same pass, leaving the ``[REDACTED DATA OBJECT]`` run
    the object-graph hardening path already writes.

    Allowed only with ``clean_ole_objects`` on, only in a part the prune
    actually rewrites (a story part or a chart part), and only when the two
    sides agree once *both* are normalized the same way: any difference
    outside the pruned objects is still a regression. The old side is also
    required to actually carry one of those elements, so an unrelated
    difference cannot slip through on an empty transform.

    Narrowed by the P5 review on two axes. The normalization now runs only
    over references to relationships the rewrite genuinely removed, read
    off the input and output ``.rels`` rather than assumed, so an object
    whose relationship survives must match byte for byte on both sides; and
    the exception is refused outright in a part F1 does not touch, so a
    difference in ``word/settings.xml`` can no longer be waved through as
    an object prune.
    """
    if not kw.get("clean_ole_objects"):
        return False
    with zipfile.ZipFile(old_path) as zold, zipfile.ZipFile(new_path) as znew:
        for name in differing:
            if not name.endswith(".xml") or not _is_f1_part(name):
                return False
            old_bytes = zold.read(name)
            if not _has_embedded_object(old_bytes):
                return False
            rel_ids = _removed_rel_ids(source_path, new_path, name)
            if not rel_ids:
                return False
            old_bytes, new_bytes = _compose_p6(kw, old_bytes, znew.read(name), rel_ids)
            try:
                if _f1_normalized(old_bytes, rel_ids) != _f1_normalized(
                    new_bytes, rel_ids
                ):
                    return False
            except Exception:
                return False
    return True


_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
_W15_NS = "http://schemas.microsoft.com/office/word/2012/wordml"
_DS_NS = "http://schemas.openxmlformats.org/officeDocument/2006/customXml"
_SECTPR_REF_TAGS = (f"{{{_W_NS}}}headerReference", f"{{{_W_NS}}}footerReference")
_DOC_ID_TAGS = (f"{{{_W14_NS}}}docId", f"{{{_W15_NS}}}docId")
_PROTECTION_TAGS = (f"{{{_W_NS}}}documentProtection", f"{{{_W_NS}}}writeProtection")
_DS_ITEM_ID = f"{{{_DS_NS}}}itemID"

#: Byte markers that say a part *might* carry a P6-deepened surface, so the
#: normalization below can never be applied to a part that carries none of
#: them (which would let an unrelated difference through on a no-op).
_P6_MARKERS = (
    b"headerReference", b"footerReference", b"docId",
    b"documentProtection", b"writeProtection", b"itemID",
    b"commentReference", b"commentRangeStart", b"commentRangeEnd",
)

_COMMENT_MARKER_TAGS = tuple(
    f"{{{_W_NS}}}{local}" for local in
    ("commentReference", "commentRangeStart", "commentRangeEnd")
)


def _p6_normalized(data: bytes, kw: Dict[str, bool], rel_ids: set):
    """One part with every P6-deepened surface removed.

    A no-op on the new side (the deepening already did it); on the old
    side it is exactly the deepening. Each removal is gated on the setting
    that performs it, so a part is never normalized for a setting that was
    off.
    """
    from marcut.docx_pkg.xml_utils import _safe_fromstring

    root = _safe_fromstring(data)
    if kw.get("clean_headers_footers") and rel_ids:
        for tag in _SECTPR_REF_TAGS:
            for element in list(root.iter(tag)):
                if element.get(f"{{{_R_NS}}}id") in rel_ids:
                    parent = element.getparent()
                    if parent is not None:
                        parent.remove(element)
    if kw.get("clean_document_guid"):
        for tag in _DOC_ID_TAGS:
            for element in list(root.iter(tag)):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
        if _DS_ITEM_ID in root.attrib:
            del root.attrib[_DS_ITEM_ID]
    if kw.get("clean_doc_security"):
        for tag in _PROTECTION_TAGS:
            for element in list(root.iter(tag)):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
    if kw.get("clean_review_comments_visible") and kw.get("clean_review_comments_hidden"):
        # Both on removes word/comments* outright, so no comment survives
        # and every marker naming one is dangling. The frozen copy left
        # them in the story part (it only ever removed them on the object
        # graph); the stream pass now prunes them (P6-F9).
        for tag in _COMMENT_MARKER_TAGS:
            for element in list(root.iter(tag)):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
    return _canonical(root)


def _compose_p6(
    kw: Dict[str, bool], old_bytes: bytes, new_bytes: bytes, rel_ids: set,
) -> Tuple[bytes, bytes]:
    """Apply the P6 normalizations to both sides when they can apply at all.

    The P6 deepenings are independent of the allow-list fix and of F1, so
    all of them can land in the same part -- a charted, multi-section,
    protected document with an OLE embedding. Each exception composes the
    others' normalizations rather than failing the one that happened to
    run second. A no-op when none of the settings is on and when the part
    carries none of the surfaces, so composing it can never *widen*
    another exception.
    """
    if not any(kw.get(name) for name in (
        "clean_headers_footers", "clean_document_guid", "clean_doc_security",
    )) and not (
        kw.get("clean_review_comments_visible") and kw.get("clean_review_comments_hidden")
    ):
        return old_bytes, new_bytes
    if not any(marker in old_bytes for marker in _P6_MARKERS):
        return old_bytes, new_bytes
    try:
        return (
            _p6_normalized(old_bytes, kw, rel_ids),
            _p6_normalized(new_bytes, kw, rel_ids),
        )
    except Exception:
        return old_bytes, new_bytes




def _is_expected_p6_difference(
    kw: Dict[str, bool], old_path: Path, new_path: Path, differing: List[str],
    source_path: Path,
) -> bool:
    """The fourth documented exception, P6 (plan items 3 and 10).

    Three deepenings of settings the frozen copy *does* implement, each
    closing a surface that stayed behind:

    * ``clean_headers_footers`` deleted ``word/header*``/``word/footer*``
      and their relationships and left every
      ``w:headerReference``/``w:footerReference`` that named one pointing
      at nothing -- the same dangling-reference failure as F1, reported by
      ``opc/validate.py`` as ``SECTPR_HEADER_REF_DANGLING`` and reachable
      under the default settings.
    * ``clean_document_guid`` removed ``w14:docId`` only, leaving
      ``w15:docId`` (the same identifier in the 2012 namespace, which Word
      writes alongside it) and the ``ds:itemID`` GUID on a custom-XML data
      store.
    * ``clean_doc_security`` cleaned the ``DocSecurity`` *flag* in
      ``docProps/app.xml`` and left ``w:documentProtection``'s password
      hash and salt in ``word/settings.xml`` (R3).

    Narrow on the same axes as F1: only with the governing setting on,
    only in a part that actually carries the surface, only for
    relationship ids the rewrite genuinely removed, and only when both
    sides agree once both are normalized the same way -- so any difference
    *outside* those surfaces is still a regression. The old side is also
    required to actually change under the normalization, so an unrelated
    difference cannot slip through on a no-op.
    """
    with zipfile.ZipFile(old_path) as zold, zipfile.ZipFile(new_path) as znew:
        for name in differing:
            if not name.endswith(".xml") or name.endswith(".rels"):
                return False
            old_bytes = zold.read(name)
            if not any(marker in old_bytes for marker in _P6_MARKERS):
                return False
            rel_ids = _removed_rel_ids(source_path, new_path, name)
            normalized_old, normalized_new = _compose_p6(
                kw, old_bytes, znew.read(name), rel_ids
            )
            if normalized_old == old_bytes or normalized_old != normalized_new:
                return False
    return True


def _namespaces_newly_allowed() -> frozenset:
    """Namespaces the fixed allow-list keeps that the frozen copy dropped."""
    return frozenset(NEW.KNOWN_NAMESPACES) - frozenset(OLD.KNOWN_NAMESPACES)


def _canonical(root) -> bytes:
    from lxml import etree as _etree

    return _etree.tostring(root)


def _is_expected_namespace_allowlist_difference(
    kw: Dict[str, bool], old_path: Path, new_path: Path, differing: List[str],
    source_path: Path,
) -> bool:
    """The third documented exception: the ECMA-376 allow-list fix.

    ``KNOWN_NAMESPACES`` used to list ten namespaces, and
    ``_strip_nonstandard_elements`` removed every element and attribute in
    any other namespace. That set had no ``pic:`` (pictures), ``c:``
    (charts), ``dgm:`` (SmartArt), ``m:`` (equations) or Part 4 VML/Office
    urns, so with ``clean_nonstandard_xml`` on the old code deleted all of
    them from the document. ``opc/namespaces.py`` now carries the complete
    list, and this is the one place where the new code is deliberately
    *not* byte-identical to the frozen copy.

    Accepted only when the difference is exactly that: re-apply the frozen
    copy's own narrow predicate to the new side and require the two sides
    to then agree element for element, and require the new side to
    actually carry content in a newly-allowed namespace -- so an
    unrelated regression in the same part cannot ride along on a no-op.

    Scope, deliberately: this proves everything *outside* the newly-allowed
    namespaces is still byte-identical to the frozen copy. It cannot prove
    anything about content *inside* them, because the normalization it
    applies is exactly what erases that content on both sides -- the old
    code removed it, so there is nothing on the old side to compare
    against. That the newly-allowed constructs survive a scrub is pinned
    by ``tests/test_namespace_allowlist.py``, which compares against the
    input instead of against the frozen copy.
    """
    if not (kw.get("clean_nonstandard_xml") or kw.get("clean_microsoft_extension_xml")):
        return False
    newly_allowed = _namespaces_newly_allowed()
    from marcut.docx_pkg.xml_utils import _safe_fromstring

    with zipfile.ZipFile(old_path) as zold, zipfile.ZipFile(new_path) as znew:
        for name in differing:
            if not name.endswith(".xml") or name.endswith(".rels"):
                return False
            try:
                old_root = _safe_fromstring(zold.read(name))
                new_root = _safe_fromstring(znew.read(name))
            except Exception:
                return False
            kept = {
                element.tag.split("}", 1)[0][1:]
                for element in new_root.iter()
                if isinstance(element.tag, str) and element.tag.startswith("{")
            }
            if not (kept & newly_allowed):
                return False
            OLD._strip_nonstandard_elements(
                new_root,
                remove_unknown=bool(kw.get("clean_nonstandard_xml")),
                remove_ms=bool(kw.get("clean_microsoft_extension_xml")),
            )
            old_bytes, new_bytes = _canonical(old_root), _canonical(new_root)
            if old_bytes == new_bytes:
                continue
            old_bytes, new_bytes = _compose_p6(
                kw, old_bytes, new_bytes, _removed_rel_ids(source_path, new_path, name)
            )
            if old_bytes == new_bytes:
                continue
            # The allow-list fix and F1 can land in the same part (a
            # charted document with an OLE embedding), so compose the two
            # normalizations rather than failing the one that ran second.
            if not kw.get("clean_ole_objects") or not _has_embedded_object(old_bytes):
                return False
            rel_ids = _removed_rel_ids(source_path, new_path, name)
            if not rel_ids or not _is_f1_part(name):
                return False
            try:
                if _f1_normalized(old_bytes, rel_ids, wide=True) != _f1_normalized(
                    new_bytes, rel_ids, wide=True
                ):
                    return False
            except Exception:
                return False
    return True


def _parse_content_types(data: bytes) -> Tuple[Dict[str, str], Dict[str, str]]:
    """``({PartName: ContentType}, {Extension: ContentType})`` for a
    ``[Content_Types].xml`` blob, namespace-agnostic like the production
    fix (P3-Q1)."""
    root = ET.fromstring(data)
    ns = root.tag.split("}")[0].strip("{") if root.tag.startswith("{") else ""
    override_tag = f"{{{ns}}}Override" if ns else "Override"
    default_tag = f"{{{ns}}}Default" if ns else "Default"
    overrides = {el.get("PartName"): el.get("ContentType") for el in root.findall(override_tag)}
    defaults = {el.get("Extension"): el.get("ContentType") for el in root.findall(default_tag)}
    return overrides, defaults


def _is_expected_content_types_prune_difference(
    old_bytes: bytes, new_bytes: bytes, new_part_names: List[str],
) -> bool:
    """P3-Q1: ``_update_content_types``'s ``root.findall("Override")`` was
    unqualified and so never matched a real, namespaced ``[Content_Types].xml``
    -- pruning a removed legacy part's stale ``Override`` was a no-op on the
    frozen pre-P1 code (and on the new code before this fix). The fix makes
    the new side correctly prune those entries, which the old side still
    carries dangling; that is the one difference this gate is meant to let
    through in ``[Content_Types].xml``, and only when: ``Default`` entries
    are untouched, every ``Override`` the new side keeps matches the old
    side exactly (same ``ContentType``, nothing added), and every entry the
    new side dropped names a part that is genuinely gone from the rewritten
    package (not an unrelated content-loss regression).
    """
    old_overrides, old_defaults = _parse_content_types(old_bytes)
    new_overrides, new_defaults = _parse_content_types(new_bytes)
    if old_defaults != new_defaults:
        return False
    if not set(new_overrides).issubset(set(old_overrides)):
        return False
    if any(new_overrides[key] != old_overrides[key] for key in new_overrides):
        return False
    dropped = set(old_overrides) - set(new_overrides)
    if not dropped:
        return False
    present = {f"/{name}" for name in new_part_names}
    return all(name not in present for name in dropped)


_MEDIA_PREFIXES = ("word/media/", "docProps/thumbnail")


def _png_chunk_types(data: bytes) -> Counter:
    """Chunk types in a PNG, counted. A deliberately independent walker: the
    gate must not be validated by the parser it is gating."""
    counts: Counter = Counter()
    index = 8
    while index + 12 <= len(data):
        length = int.from_bytes(data[index:index + 4], "big")
        counts[data[index + 4:index + 8]] += 1
        index += 12 + length
    return counts


def _png_idat(data: bytes) -> bytes:
    payloads = []
    index = 8
    while index + 12 <= len(data):
        length = int.from_bytes(data[index:index + 4], "big")
        if data[index + 4:index + 8] == b"IDAT":
            payloads.append(data[index + 8:index + 8 + length])
        index += 12 + length
    return b"".join(payloads)


def _jpeg_segments(data: bytes) -> Tuple[Counter, bytes, List[Tuple[int, bytes]]]:
    """``(marker counts, scan bytes, [(marker, payload)])`` -- own walker."""
    counts: Counter = Counter()
    segments: List[Tuple[int, bytes]] = []
    scan = b""
    index = 2
    while index + 1 < len(data):
        if data[index] != 0xFF:
            break
        marker = data[index + 1]
        index += 2
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
            counts[marker] += 1
            segments.append((marker, b""))
            if marker == 0xD9:
                break
            continue
        length = int.from_bytes(data[index:index + 2], "big")
        counts[marker] += 1
        segments.append((marker, data[index + 2:index + length]))
        index += length
        if marker == 0xDA:
            end = data.find(b"\xff\xd9", index)
            end = len(data) if end < 0 else end
            scan = data[index:end]
            index = end
    return counts, scan, segments


#: JPEG ``APP0``/``APP2`` payload prefixes the new pass may drop. Every
#: other ``APP0``/``APP2`` is kept (JFIF is trimmed, ICC is scrubbed), so a
#: *missing* one is a real loss rather than the P3 deepening.
_JPEG_DROPPABLE_PREFIXES = {0xE0: b"JFXX\x00", 0xE2: b"MPF\x00"}


def _jpeg_droppable(segments: List[Tuple[int, bytes]]) -> Counter:
    """How many of each marker ``binary/jpeg.py`` is allowed to remove."""
    droppable: Counter = Counter()
    for marker, payload in segments:
        prefix = _JPEG_DROPPABLE_PREFIXES.get(marker)
        if marker in jpeg_parser.DROPPED_MARKERS or (prefix and payload.startswith(prefix)):
            droppable[marker] += 1
    return droppable


#: PNG chunks the new pass may remove: the documented metadata chunks, plus
#: ``iCCP`` (rewritten from the scrubbed profile, and dropped outright if
#: the profile will not scrub).
_PNG_REMOVABLE = frozenset(png_parser.DROPPED_CHUNKS) | {b"iCCP"}


def _png_droppable(types: Counter) -> Counter:
    """How many of each chunk ``binary/png.py`` is allowed to remove.

    An unknown *ancillary* chunk (lower-case first letter) is droppable too;
    an unknown *critical* chunk is not -- it makes the whole part
    ``unsupported`` rather than something to rewrite around.
    """
    droppable: Counter = Counter()
    for chunk_type, count in types.items():
        unknown_ancillary = (
            chunk_type not in png_parser.KEPT_CHUNKS
            and chunk_type not in _PNG_REMOVABLE
            and len(chunk_type) == 4
            and bool(chunk_type[0] & 0x20)
        )
        if chunk_type in _PNG_REMOVABLE or unknown_ancillary:
            droppable[chunk_type] = count
    return droppable


def _counts_within_removable_budget(old: Counter, new: Counter, droppable: Counter) -> bool:
    """Every type survives in the same number, minus what may be removed.

    Iterating the *new* side alone was the hole: a chunk or marker the new
    pass dropped entirely simply never came up, so losing ``PLTE``,
    ``tRNS``, ``DQT``, ``SOF0``, ``APP0`` JFIF or ``APP14`` Adobe passed the
    gate silently. The union is what makes a disappearance visible.
    """
    for key in set(old) | set(new):
        old_count, new_count = old[key], new[key]
        if not (old_count - droppable[key] <= new_count <= old_count):
            return False
    return True


#: SVG element local names and namespaces ``binary/svg.py`` documents as
#: removable. Anything else that vanished from a picture is a loss.
_SVG_REMOVABLE_TAGS = frozenset(svg_parser.REMOVED_TAGS)


def _svg_tag_counts(data: bytes) -> Counter:
    """``{local name: count}`` for one SVG, walked independently of the parser."""
    counts: Counter = Counter()
    root = ET.fromstring(data)
    for element in root.iter():
        tag = element.tag
        if not isinstance(tag, str):
            continue
        namespace = tag[1:].partition("}")[0] if tag.startswith("{") else ""
        if any(namespace.startswith(prefix) for prefix in svg_parser.METADATA_NAMESPACES):
            continue
        counts[tag.rpartition("}")[2]] += 1
    return counts


def _svg_difference_explained(old_bytes: bytes, new_bytes: bytes) -> bool:
    """An SVG may lose only its documented metadata elements."""
    try:
        old_counts, new_counts = _svg_tag_counts(old_bytes), _svg_tag_counts(new_bytes)
    except ET.ParseError:
        return False
    droppable = Counter({
        tag: count for tag, count in old_counts.items() if tag in _SVG_REMOVABLE_TAGS
    })
    return _counts_within_removable_budget(old_counts, new_counts, droppable)


def _emf_records(data: bytes) -> List[Tuple[int, bytes]]:
    """``[(type, record)]`` -- this file's own EMF walker, not the parser's."""
    records: List[Tuple[int, bytes]] = []
    index = 0
    while index + 8 <= len(data):
        record_type, size = struct.unpack_from("<II", data, index)
        if size < 8 or index + size > len(data):
            break
        records.append((record_type, data[index:index + size]))
        index += size
    return records


def _emf_difference_explained(old_bytes: bytes, new_bytes: bytes) -> bool:
    """An EMF may lose comment records and its header description, nothing else.

    Every non-comment record has to survive byte for byte, in order. The
    header is the one exception -- its description is zeroed and its totals
    recomputed in place -- so it is compared by length.
    """
    old_records, new_records = _emf_records(old_bytes), _emf_records(new_bytes)
    if not old_records or not new_records:
        return False
    old_kept = [r for t, r in old_records if t != 70]
    new_kept = [r for t, r in new_records if t != 70]
    if old_kept[1:] != new_kept[1:] or len(old_kept[0]) != len(new_kept[0]):
        return False
    old_comments = sum(1 for t, _r in old_records if t == 70)
    new_comments = sum(1 for t, _r in new_records if t == 70)
    return new_comments <= old_comments


def _wmf_records(data: bytes) -> List[Tuple[int, bytes]]:
    base = 22 if struct.unpack_from("<I", data, 0)[0] == 0x9AC6CDD7 else 0
    index = base + 18
    records: List[Tuple[int, bytes]] = []
    while index + 6 <= len(data):
        size_words, function = struct.unpack_from("<IH", data, index)
        size = size_words * 2
        if size < 6 or index + size > len(data):
            break
        records.append((function, data[index:index + size]))
        index += size
        if function == 0:
            break
    return records


def _wmf_difference_explained(old_bytes: bytes, new_bytes: bytes) -> bool:
    """A WMF may lose only ``META_ESCAPE``/``MFCOMMENT`` records."""
    old_records, new_records = _wmf_records(old_bytes), _wmf_records(new_bytes)
    if not old_records or not new_records:
        return False

    def _drawing(records):
        return [
            record for function, record in records
            if not (function == 0x0626 and struct.unpack_from("<H", record, 6)[0] == 0x000F)
        ]

    return _drawing(old_records) == _drawing(new_records)


def _media_difference_explained(old_bytes: bytes, new_bytes: bytes) -> bool:
    """One media entry's difference is the P3 deepening and nothing else.

    ``clean_image_exif`` no longer means "JPEG APP1/APP13 and four PNG text
    chunks in ``word/media/``"; it means every raster format, everywhere a
    picture lives, with the ICC profile scrubbed in place
    (``docx_pkg/binary/``, ADR 0003). The new pass therefore removes a strict
    superset of what the frozen pre-P1 code removed. That is allowed here
    only when the new side's segment/chunk types are a **subset** of the old
    side's -- nothing new may appear -- and the pixel payload is byte
    identical. Any other media difference, and any difference in a non-media
    part, still fails the gate.

    "Subset" is counted over the **union** of both sides' types, not the new
    side's alone, and each type's allowance is what ``binary/`` documents as
    removable. A chunk or marker that simply vanished -- ``PLTE``, ``DQT``,
    ``SOF0``, the JFIF ``APP0``, the Adobe ``APP14`` -- is a loss, not a
    strip, and has to fail here.
    """
    if old_bytes.startswith(b"\x89PNG") and new_bytes.startswith(b"\x89PNG"):
        old_types, new_types = _png_chunk_types(old_bytes), _png_chunk_types(new_bytes)
        return (
            _counts_within_removable_budget(old_types, new_types, _png_droppable(old_types))
            and _png_idat(old_bytes) == _png_idat(new_bytes)
        )
    if old_bytes.startswith(b"\xff\xd8") and new_bytes.startswith(b"\xff\xd8"):
        old_markers, old_scan, old_segments = _jpeg_segments(old_bytes)
        new_markers, new_scan, _new_segments = _jpeg_segments(new_bytes)
        return (
            _counts_within_removable_budget(
                old_markers, new_markers, _jpeg_droppable(old_segments)
            )
            and old_scan == new_scan
        )
    # P4: the vector formats. The old pass never touched an SVG, EMF or WMF
    # at all, so every difference in one is new work, and each format has
    # its own documented removable set.
    if old_bytes.startswith(b"\x01\x00\x00\x00") and new_bytes.startswith(b"\x01\x00\x00\x00"):
        return _emf_difference_explained(old_bytes, new_bytes)
    if _looks_like_wmf(old_bytes) and _looks_like_wmf(new_bytes):
        return _wmf_difference_explained(old_bytes, new_bytes)
    if b"<svg" in old_bytes[:4096] and b"<svg" in new_bytes[:4096]:
        return _svg_difference_explained(old_bytes, new_bytes)
    return False


def _looks_like_wmf(data: bytes) -> bool:
    if len(data) < 18:
        return False
    if struct.unpack_from("<I", data, 0)[0] == 0x9AC6CDD7:
        return True
    metafile_type, header_size = struct.unpack_from("<HH", data, 0)
    return metafile_type in (1, 2) and header_size == 9


def _media_differences_explained(
    kw: Dict[str, bool], names: List[str], old_path: Path, new_path: Path
) -> bool:
    if not names:
        return True
    if not kw.get("clean_image_exif"):
        return False
    with zipfile.ZipFile(old_path) as zold, zipfile.ZipFile(new_path) as znew:
        return all(
            _media_difference_explained(zold.read(name), znew.read(name))
            for name in names
        )


def _run_both(src: Path, tmp_path: Path, kw: Dict[str, bool]):
    a = tmp_path / "a.docx"
    b = tmp_path / "b.docx"
    shutil.copy(src, a)
    shutil.copy(src, b)
    old_error = new_error = None
    try:
        OLD.rewrite_docx_zip(str(a), MetadataCleaningSettings(**kw))
    except Exception as exc:  # noqa: BLE001 - comparing exception occurrence, not type
        old_error = repr(exc)
    try:
        NEW.rewrite_docx_zip(str(b), MetadataCleaningSettings(**kw))
    except Exception as exc:  # noqa: BLE001
        new_error = repr(exc)
    return a, b, old_error, new_error


def _assert_matches(label: str, name: str, kw: Dict[str, bool], src: Path, tmp_path: Path) -> None:
    a, b, old_error, new_error = _run_both(src, tmp_path, kw)
    assert (old_error is None) == (new_error is None), (
        f"[{label}/{name}] exception mismatch: old={old_error!r} new={new_error!r}"
    )
    if old_error is not None:
        return
    old_rows, new_rows = _zip_identity(a), _zip_identity(b)
    if old_rows == new_rows:
        return
    old_by_name = {row[0]: row for row in old_rows}
    new_by_name = {row[0]: row for row in new_rows}
    differing = (
        sorted(n for n in old_by_name if old_by_name[n] != new_by_name.get(n))
        if set(old_by_name) == set(new_by_name) else None
    )
    if differing is not None:
        media = [n for n in differing if n.startswith(_MEDIA_PREFIXES)]
        rest = [n for n in differing if n not in media]
        if "[Content_Types].xml" in rest:
            with zipfile.ZipFile(a) as zold, zipfile.ZipFile(b) as znew:
                ct_pruned = _is_expected_content_types_prune_difference(
                    zold.read("[Content_Types].xml"),
                    znew.read("[Content_Types].xml"),
                    list(new_by_name.keys()),
                )
            if ct_pruned:
                rest = [n for n in rest if n != "[Content_Types].xml"]
        # B1 and F1 can land in the same run (ink cleanup and OLE removal
        # are independent settings), so each documented exception clears
        # only the entries it explains rather than the whole difference.
        b1_entry = "word/_rels/document.xml.rels"
        if b1_entry in rest and _is_expected_b1_difference(
            kw, old_rows, new_rows, a, b, [b1_entry]
        ):
            rest = [n for n in rest if n != b1_entry]
        if rest:
            explained = [
                n for n in rest
                if _is_expected_namespace_allowlist_difference(kw, a, b, [n], src)
            ]
            rest = [n for n in rest if n not in explained]
        if rest:
            explained = [
                n for n in rest
                if _is_expected_p6_difference(kw, a, b, [n], src)
            ]
            rest = [n for n in rest if n not in explained]

        if _media_differences_explained(kw, media, a, b) and (
            not rest or _is_expected_f1_difference(kw, a, b, rest, src)
        ):
            return
    raise AssertionError(
        f"[{label}/{name}] byte-identity regression with settings {kw}: "
        f"old={old_rows} new={new_rows}"
    )


@pytest.fixture(scope="module")
def kitchen_sink_docx(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("zipdiff") / "kitchen_sink.docx"
    fx.build_kitchen_sink_docx(str(path))
    return path


@pytest.fixture(scope="module")
def synthetic_docx(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("zipdiff") / "synthetic.docx"
    _build_synthetic_docx(path, duplicate_entry=True, malformed_rels=True)
    return path


@pytest.mark.parametrize("name,kw", _combos(), ids=[c[0] for c in _combos()])
def test_kitchen_sink_byte_identical_except_b1(name, kw, kitchen_sink_docx, tmp_path):
    _assert_matches("kitchen_sink", name, kw, kitchen_sink_docx, tmp_path)


@pytest.mark.parametrize("name,kw", _combos(), ids=[c[0] for c in _combos()])
def test_synthetic_byte_identical_except_b1(name, kw, synthetic_docx, tmp_path):
    _assert_matches("synthetic(dup+badrels+hyperlink)", name, kw, synthetic_docx, tmp_path)


def test_b1_difference_is_real_and_only_there_when_expected(tmp_path):
    """Sanity check on the exception helper itself: the documented B1 gap
    actually reproduces (old code drops the hyperlink rel, new code keeps
    it) when ink cleanup is on, and does NOT appear for any other
    combination in this module's random sample. Uses a clean synthetic
    package (no malformed ``.rels``, unlike the ``synthetic_docx`` fixture
    used elsewhere in this module) so the only thing that can make either
    side raise is this test's own settings.
    """
    clean_synthetic = tmp_path / "clean_synthetic.docx"
    _build_synthetic_docx(clean_synthetic, duplicate_entry=False, malformed_rels=False)
    kw = {f: False for f in FIELDS}
    kw["clean_ink_annotations"] = True
    a, b, old_error, new_error = _run_both(clean_synthetic, tmp_path, kw)
    assert old_error is None and new_error is None
    old_rows, new_rows = _zip_identity(a), _zip_identity(b)
    assert old_rows != new_rows

    # P3-Q1: with the ``[Content_Types].xml`` pruning fix, this fixture's
    # ``word/ink/ink1.xml`` Override (present in ``_CT``) is now also
    # correctly dropped by the new code (and stays dangling on the old,
    # frozen side) -- a second, independently-explained difference on top
    # of the documented B1 hyperlink gap. Filter it the same way
    # ``_assert_matches`` does before checking the B1 exception on what
    # remains.
    old_by_name = {row[0]: row for row in old_rows}
    new_by_name = {row[0]: row for row in new_rows}
    differing = sorted(n for n in old_by_name if old_by_name[n] != new_by_name.get(n))
    if "[Content_Types].xml" in differing:
        with zipfile.ZipFile(a) as zold, zipfile.ZipFile(b) as znew:
            ct_pruned = _is_expected_content_types_prune_difference(
                zold.read("[Content_Types].xml"),
                znew.read("[Content_Types].xml"),
                list(new_by_name.keys()),
            )
        assert ct_pruned, "the Content_Types diff must be exactly the ink1.xml Override prune"
        differing = [n for n in differing if n != "[Content_Types].xml"]
    assert _is_expected_b1_difference(kw, old_rows, new_rows, a, b, differing)

    with zipfile.ZipFile(b) as z:
        new_doc_rels = z.read("word/_rels/document.xml.rels")
    assert b"hyperlink" in new_doc_rels, "the new code must keep the hyperlink relationship"
    with zipfile.ZipFile(a) as z:
        old_doc_rels = z.read("word/_rels/document.xml.rels")
    assert b"hyperlink" not in old_doc_rels, "reproduces the pre-fix bug: old code drops it"


def test_b1_exception_does_not_hide_an_unrelated_rels_regression(tmp_path):
    """N7: before the narrowing fix, any difference confined to
    ``word/_rels/document.xml.rels`` was accepted whenever ink cleanup was
    on, which would also have hidden an unrelated regression that happened
    to land in that same part (e.g. a relationship's Target silently
    changing). Simulate that by tampering with the new side's non-hyperlink
    relationship content after a real run and confirm the helper now
    rejects it.
    """
    clean_synthetic = tmp_path / "clean_synthetic_regression.docx"
    _build_synthetic_docx(clean_synthetic, duplicate_entry=False, malformed_rels=False)
    kw = {f: False for f in FIELDS}
    kw["clean_ink_annotations"] = True
    a, b, old_error, new_error = _run_both(clean_synthetic, tmp_path, kw)
    assert old_error is None and new_error is None

    # Tamper with an unrelated (non-hyperlink) relationship's Target in the
    # new side's .rels part -- the kind of regression the old, coarse check
    # would have let through since the only differing entry name was still
    # "word/_rels/document.xml.rels".
    with zipfile.ZipFile(b) as z:
        rels_data = z.read("word/_rels/document.xml.rels")
    tampered = rels_data.replace(b"file:///Users/bob/x.xlsx", b"file:///Users/bob/tampered.xlsx")
    assert tampered != rels_data, "fixture must actually contain an oleObject relationship to tamper"

    tampered_path = tmp_path / "b_tampered.docx"
    shutil.copy(b, tampered_path)
    _replace_zip_entry(tampered_path, "word/_rels/document.xml.rels", tampered)

    old_rows = _zip_identity(a)
    new_rows = _zip_identity(tampered_path)
    assert not _is_expected_b1_difference(kw, old_rows, new_rows, a, tampered_path), (
        "an unrelated relationship-target regression in the same .rels part "
        "must not be waved through as the documented B1 exception"
    )


def _replace_zip_entry(path: Path, name: str, data: bytes) -> None:
    temp_path = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(temp_path, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item, data if item.filename == name else zin.read(item.filename))
    temp_path.replace(path)


# -- the media gate's own gate --------------------------------------------


def _gate_png(*, plte=True, trns=True, text=True, idat=None) -> bytes:
    out = bytearray(bfx.PNG_MAGIC)
    out += bfx.png_chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 3, 0, 0, 0))
    if plte:
        out += bfx.png_chunk(b"PLTE", b"\xff\x00\x00\x00\xff\x00\x00\x00\xff")
    if trns:
        out += bfx.png_chunk(b"tRNS", b"\x00\xff\xff")
    if text:
        out += bfx.png_chunk(b"tEXt", b"Author\x00Jane")
    out += bfx.png_chunk(b"IDAT", bfx.png_idat_payload() if idat is None else idat)
    out += bfx.png_chunk(b"IEND", b"")
    return bytes(out)


def _gate_jpeg(*, app0=True, app14=True, dqt=True, sof=True, scan=b"\x01\x02\x03") -> bytes:
    def seg(marker: int, payload: bytes) -> bytes:
        return b"\xff" + bytes([marker]) + (len(payload) + 2).to_bytes(2, "big") + payload

    out = bytearray(b"\xff\xd8")
    if app0:
        out += seg(0xE0, b"JFIF\x00\x01\x02\x00\x00\x01\x00\x01\x00\x00")
    out += seg(0xE1, b"Exif\x00\x00" + b"\x00" * 20)
    if dqt:
        out += seg(0xDB, b"\x00" + b"\x10" * 64)
    if app14:
        out += seg(0xEE, b"Adobe\x00\x64\x00\x00\x00\x00\x00")
    if sof:
        out += seg(0xC0, b"\x08\x00\x08\x00\x08\x01\x01\x11\x00")
    out += seg(0xDA, b"\x01\x01\x00\x00\x3f\x00") + scan + b"\xff\xd9"
    return bytes(out)


#: Losses the gate used to wave through, because it only iterated the new
#: side's types: a chunk or marker that disappeared entirely never came up.
_UNEXPLAINED_MEDIA_DIFFERENCES = {
    "png drops PLTE": (_gate_png(), _gate_png(plte=False, text=False)),
    "png drops tRNS": (_gate_png(), _gate_png(trns=False, text=False)),
    "png corrupts IDAT": (
        _gate_png(),
        _gate_png(text=False, idat=bfx.png_idat_payload(8, 8)),
    ),
    "png keeps only IHDR/IDAT/IEND": (
        _gate_png(),
        _gate_png(plte=False, trns=False, text=False),
    ),
    "jpeg drops the JFIF APP0": (_gate_jpeg(), _gate_jpeg(app0=False)),
    "jpeg drops the Adobe APP14": (_gate_jpeg(), _gate_jpeg(app14=False)),
    "jpeg drops the DQT table": (_gate_jpeg(), _gate_jpeg(dqt=False)),
    "jpeg drops SOF0": (_gate_jpeg(), _gate_jpeg(sof=False)),
    "jpeg alters the entropy scan": (_gate_jpeg(), _gate_jpeg(scan=b"\x09\x09\x09")),
}


class TestMediaDifferenceGate:
    """The gate has to reject losses, or it is not gating anything."""

    @pytest.mark.parametrize("label", sorted(_UNEXPLAINED_MEDIA_DIFFERENCES))
    def test_a_lost_chunk_or_marker_is_not_explained(self, label):
        old_bytes, new_bytes = _UNEXPLAINED_MEDIA_DIFFERENCES[label]
        assert old_bytes != new_bytes, "the fixture must actually differ"
        assert _media_difference_explained(old_bytes, new_bytes) is False

    @pytest.mark.parametrize(
        "builder, stripper",
        [
            (bfx.build_png, png_parser.strip),
            (bfx.build_jpeg, jpeg_parser.strip),
        ],
    )
    def test_a_real_strip_still_passes(self, builder, stripper):
        original = builder()
        result = stripper(original)
        assert result.changed and result.unsupported is None
        assert _media_difference_explained(original, result.data) is True

    def test_an_identical_part_passes(self):
        assert _media_difference_explained(_gate_png(), _gate_png()) is True


class TestVectorMediaException:
    """P4: the narrow, per-format allowance for SVG, EMF and WMF.

    The gate's job is to catch a *loss*, so each case is asserted twice:
    the real strip is explained, and a deliberate loss of drawing content is
    not.
    """

    def test_svg_strip_is_explained_but_a_lost_rect_is_not(self):
        original = bfx.build_svg()
        stripped = svg_parser.strip(original).data
        assert _media_difference_explained(original, stripped)
        without_rect = stripped.replace(b'<rect x="1" y="1" width="62" height="62" fill="#336699"/>', b"")
        assert not _media_difference_explained(original, without_rect)

    def test_emf_strip_is_explained_but_a_lost_drawing_record_is_not(self):
        original = bfx.build_emf()
        stripped = emf_parser.strip(original).data
        assert _media_difference_explained(original, stripped)
        mangled = stripped.replace(struct.pack("<ii", 64, 64), struct.pack("<ii", 32, 32))
        assert not _media_difference_explained(original, mangled)

    def test_wmf_strip_is_explained_but_a_lost_record_is_not(self):
        original = bfx.build_wmf()
        stripped = emf_parser.strip_wmf(original).data
        assert _media_difference_explained(original, stripped)
        without_drawing = stripped.replace(struct.pack("<IHhh", 5, 0x020C, 64, 64), b"")
        assert not _media_difference_explained(original, without_drawing)


class TestNamespaceAllowlistException:
    """The allow-list exception's own gate.

    It exists to explain content the fixed code *keeps*; it must not
    explain content the new code loses, nor an unrelated edit that happens
    to land in the same part.
    """

    def _run(self, tmp_path: Path) -> Tuple[Dict[str, bool], Path, Path, List[str], Path]:
        source = tmp_path / "ks.docx"
        fx.build_kitchen_sink_docx(str(source))
        kw = {f: False for f in FIELDS}
        kw.update({name: False for name in POST_P1_SETTINGS})
        kw["clean_nonstandard_xml"] = True
        a, b, old_error, new_error = _run_both(source, tmp_path, kw)
        assert old_error is None and new_error is None
        old_by_name = {row[0]: row for row in _zip_identity(a)}
        new_by_name = {row[0]: row for row in _zip_identity(b)}
        differing = sorted(n for n in old_by_name if old_by_name[n] != new_by_name.get(n))
        return kw, a, b, differing, source

    def test_the_fix_really_changes_bytes_and_is_explained(self, tmp_path):
        kw, a, b, differing, source = self._run(tmp_path)
        assert differing, "the allow-list fix must actually change this fixture"
        assert _is_expected_namespace_allowlist_difference(kw, a, b, differing, source)

    def test_an_unrelated_loss_in_the_same_part_is_not_explained(self, tmp_path):
        """Delete a ``w:`` element from the new side: that is outside the
        newly-allowed namespaces, so the normalization cannot hide it and
        the helper must stop explaining the part."""
        from lxml import etree as _etree

        from marcut.docx_pkg.xml_utils import _safe_fromstring

        W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        kw, a, b, differing, source = self._run(tmp_path)
        tampered_name = None
        for name in differing:
            with zipfile.ZipFile(b) as z:
                root = _safe_fromstring(z.read(name))
            victim = next(
                (
                    el for el in root.iter()
                    if isinstance(el.tag, str) and el.tag.startswith(f"{{{W}}}")
                    and el.getparent() is not None and len(el) == 0
                ),
                None,
            )
            if victim is None:
                continue
            victim.getparent().remove(victim)
            tampered = tmp_path / "b_tampered.docx"
            shutil.copy(b, tampered)
            _replace_zip_entry(tampered, name, _etree.tostring(root))
            tampered_name = name
            break
        assert tampered_name is not None, "the fixture must carry a w: element to remove"
        assert not _is_expected_namespace_allowlist_difference(
            kw, a, tampered, [tampered_name], source
        ), "an unrelated loss in the same part must not be waved through"

    def test_it_never_applies_when_neither_setting_is_on(self, tmp_path):
        kw, a, b, differing, source = self._run(tmp_path)
        off = dict(kw)
        off["clean_nonstandard_xml"] = False
        assert not _is_expected_namespace_allowlist_difference(off, a, b, differing, source)


class TestF1NormalizationIsNarrow:
    """The F1 normalizer must not erase an over-prune.

    It used to reduce *every* ``w:object``/``w:control``/``c:externalData``
    on both sides to the same placeholder, so "the fix pruned the dangling
    reference" and "something deleted an embedded object that was supposed
    to survive" normalized to the same bytes and the gate waved both
    through. It now only normalizes references to relationships the rewrite
    actually removed.
    """

    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    O = "urn:schemas-microsoft-com:office:office"  # noqa: E741

    def _document(self, objects: Tuple[str, ...]) -> bytes:
        body = "".join(
            f'<w:r><w:object><o:OLEObject r:id="{rid}" ProgID="Excel.Sheet"/>'
            f"</w:object></w:r>"
            for rid in objects
        )
        return (
            f'<?xml version="1.0"?><w:document xmlns:w="{self.W}" '
            f'xmlns:r="{self.R}" xmlns:o="{self.O}">'
            f"<w:body><w:p>{body}</w:p></w:body></w:document>"
        ).encode("utf-8")

    def _pruned(self, surviving: Tuple[str, ...], placeholders: int = 1) -> bytes:
        """What the fix writes: the removed object becomes a placeholder
        run, the surviving one is untouched."""
        kept = "".join(
            f'<w:r><w:object><o:OLEObject r:id="{rid}" ProgID="Excel.Sheet"/>'
            f"</w:object></w:r>"
            for rid in surviving
        )
        placeholder = (
            f'<w:r><w:t xml:space="preserve">{NEW.PLACEHOLDER_OBJECT_TEXT}</w:t></w:r>'
        ) * placeholders
        return (
            f'<?xml version="1.0"?><w:document xmlns:w="{self.W}" '
            f'xmlns:r="{self.R}" xmlns:o="{self.O}">'
            f"<w:body><w:p>{placeholder}{kept}</w:p></w:body></w:document>"
        ).encode("utf-8")

    def test_the_real_prune_still_normalizes_to_the_same_shape(self):
        old_side = self._document(("rIdGone", "rIdKept"))
        new_side = self._pruned(("rIdKept",))
        assert _f1_normalized(old_side, {"rIdGone"}) == _f1_normalized(
            new_side, {"rIdGone"}
        )

    def test_an_over_prune_of_a_surviving_object_is_not_normalized_away(self):
        """The new side also deleted the object whose relationship is still
        there. The narrowed normalizer must keep the two sides apart."""
        old_side = self._document(("rIdGone", "rIdKept"))
        over_pruned = self._pruned((), placeholders=2)
        assert _f1_normalized(old_side, {"rIdGone"}) != _f1_normalized(
            over_pruned, {"rIdGone"}
        )
        # ... and the old, wide normalization is exactly what hid it.
        assert _f1_normalized(old_side, {"rIdGone"}, wide=True) == _f1_normalized(
            over_pruned, {"rIdGone"}, wide=True
        )

    def test_the_exception_is_refused_in_a_part_f1_never_touches(self):
        assert _is_f1_part("word/document.xml")
        assert _is_f1_part("word/header2.xml")
        assert _is_f1_part("word/glossary/document.xml")
        assert _is_f1_part("word/charts/chart1.xml")
        assert not _is_f1_part("word/settings.xml")
        assert not _is_f1_part("word/styles.xml")
        assert not _is_f1_part("customXml/itemProps1.xml")

    def test_removed_rel_ids_reads_the_package(self, tmp_path):
        source = tmp_path / "src.docx"
        fx.build_kitchen_sink_docx(str(source))
        kw = {f: False for f in FIELDS}
        kw.update({name: False for name in POST_P1_SETTINGS})
        kw["clean_ole_objects"] = True
        _a, b, old_error, new_error = _run_both(source, tmp_path, kw)
        assert old_error is None and new_error is None
        removed = _removed_rel_ids(source, b, "word/document.xml")
        assert "rIdOle" in removed, "the embedded object's relationship must be gone"
        with zipfile.ZipFile(source) as z:
            before = set(_parse_relationships(z.read("word/_rels/document.xml.rels")))
        assert before - removed, "unrelated relationships must survive"


#: The surfaces P5 deepened ``clean_hyperlink_urls`` and
#: ``clean_spell_grammar_state`` onto. The frozen pre-P1 copy does not
#: implement any of them, so a fixture in this module carrying one would
#: make those two settings diverge and the gate fail with no explanation.
_P5_DEEPENED_SURFACES = {
    "clean_hyperlink_urls": (
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tooltip",
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}docLocation",
    ),
    "clean_spell_grammar_state": (
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}proofErr",
    ),
}


def _carries_hyperlink_field(root) -> bool:
    """A ``HYPERLINK`` field instruction, in either field shape."""
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if element.tag == f"{W}fldSimple":
            if "HYPERLINK" in (element.get(f"{W}instr") or ""):
                return True
        if element.tag == f"{W}instrText" and "HYPERLINK" in (element.text or ""):
            return True
    return False


@pytest.mark.parametrize("builder", ["kitchen_sink", "synthetic"])
def test_no_fixture_carries_a_p5_deepened_surface(builder, tmp_path):
    """P5-Q1's guard: keep the deepened settings honestly unpinned.

    ``clean_hyperlink_urls`` stays in ``FIELDS`` so this gate keeps
    covering the pre-P1 behavior the frozen copy does implement.
    (``clean_spell_grammar_state`` joined ``POST_P1_SETTINGS`` in P8, when
    the ``w:proofState`` normalization moved into the rewrite; the guard
    below still covers its surface, harmlessly.) That is only safe while no fixture here carries a
    surface P5 added to them -- the frozen copy will never scrub a
    ``@w:tooltip``, a ``@w:docLocation``, a ``HYPERLINK`` field's address
    or a ``w:proofErr``, so one appearing in a fixture would make the two
    sides diverge and fail this module with no hint as to why.

    If this test fails because a fixture grew one of those surfaces, the
    fix is to add that setting to ``POST_P1_SETTINGS``, not to remove the
    surface: its own behavior is owned by ``tests/test_story_probes.py``.
    """
    from marcut.docx_pkg.xml_utils import _safe_fromstring

    path = tmp_path / f"{builder}.docx"
    if builder == "kitchen_sink":
        fx.build_kitchen_sink_docx(str(path))
    else:
        _build_synthetic_docx(path, duplicate_entry=True, malformed_rels=True)

    found: List[str] = []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if not name.endswith(".xml"):
                continue
            try:
                root = _safe_fromstring(z.read(name))
            except Exception:
                continue
            names = set()
            for element in root.iter():
                if isinstance(element.tag, str):
                    names.add(element.tag)
                names.update(element.attrib)
            for setting, surfaces in _P5_DEEPENED_SURFACES.items():
                for surface in surfaces:
                    if surface in names:
                        found.append(f"{name}: {surface} ({setting})")
            if _carries_hyperlink_field(root):
                found.append(f"{name}: HYPERLINK field (clean_hyperlink_urls)")

    assert not found, (
        "a fixture grew a P5-deepened surface; pin the named setting in "
        f"POST_P1_SETTINGS: {found}"
    )
