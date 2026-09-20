"""Raw ZIP/XML post-processing pass ("hardening at the package level").

Slice 3 of the docx_io package split (docs/design/docx_io_package_split.md,
Section 4). Extracted from ``DocxMap._rewrite_docx_zip`` in ``docx_io.py``:
relationship-target sanitization,
namespace/element pruning, custom-style renaming, chart-label redaction,
``.rels``/``[Content_Types].xml`` rewriting, and the orphan-detection +
ZIP-rewrite loop.

This module operates only on raw bytes / ``zipfile.ZipFile`` / ``lxml.etree``
-- it must never import ``docx.Document``. ``rewrite_docx_zip()`` takes a
file ``path`` and a ``MetadataCleaningSettings`` and mutates the file on
disk; it has no dependency on any ``DocxMap`` instance state.

The ~20 helper closures the original method nested inside itself are
promoted here to module-level functions taking explicit parameters
(``settings``, ``removed_parts``, the style-rename maps, ...) instead of
closing over method-local state.
"""

import os
import zipfile
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Optional, Tuple

from docx.oxml.ns import qn
from lxml import etree

from .opc.names import part_key, rels_source_dir, resolve_target
from .opc.namespaces import (
    MS_EXTENSION_PREFIXES,
    OOXML_NAMESPACES,
    should_remove_namespace,
)
from .opc.refs import rel_ids_targeting, still_attached
from .opc.reltypes import is_ink_relationship_type
from .opc.targets import is_file_path, is_internal_url, is_unc_path, is_user_path
from .probes._util import HEADER_FOOTER_PART_PREFIXES
from .settings import MetadataCleaningSettings
from .xml_utils import _safe_fromstring

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .probes.base import RemovalPlan, ScrubAction

STANDARD_REL_PREFIXES = (
    "http://schemas.openxmlformats.org/",
    "http://schemas.microsoft.com/office/",
)

# The namespace allow-list and the three-bucket policy now live in
# ``opc/namespaces.py`` -- the single definition shared with
# ``probes/story.py``, so what the inventory *reports* as removable and what
# this module *removes* can no longer drift apart. Re-exported under their
# historical names for any existing importer.
KNOWN_NAMESPACES = OOXML_NAMESPACES
KNOWN_NAMESPACE_PREFIXES = MS_EXTENSION_PREFIXES


# Part-name normalization and relationship-target resolution live in
# ``opc/names.py`` -- the single definition shared with the inventory/probe
# layer. Re-exported under their historical private names so existing call
# sites (and any test importing them from here) keep working.
_rels_source_dir = rels_source_dir
_resolve_target = resolve_target


# F11: the classification predicates themselves now live in
# ``opc/targets.py`` -- the single definition shared with ``probes/
# container.py`` -- and are re-exported here under their historical private
# names so this module's own call sites (and any test importing them from
# here) keep working unchanged.
_is_unc_path = is_unc_path
_is_user_path = is_user_path
_is_file_path = is_file_path
_is_internal_url = is_internal_url


def _sanitize_target(target: str, r_type: str, settings: MetadataCleaningSettings) -> str:
    if settings.clean_ole_sources and "oleObject" in r_type:
        return "urn:marcut:redacted"
    if settings.clean_unc_paths and _is_unc_path(target):
        return "urn:marcut:redacted"
    if settings.clean_user_paths and _is_user_path(target):
        return "urn:marcut:redacted"
    if settings.clean_internal_urls and _is_internal_url(target):
        return "urn:marcut:redacted"
    if settings.clean_external_links and _is_file_path(target):
        return "urn:marcut:redacted"
    return target


def _remove_lang_elements(root: etree._Element) -> bool:
    changed = False
    for el in list(root.iter()):
        if el.tag == qn("w:lang"):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
                changed = True
    return changed


def _strip_form_defaults(root: etree._Element) -> bool:
    changed = False
    for tag in (qn("w:default"), qn("w:result")):
        for el in list(root.iter(tag)):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
                changed = True
    return changed


def _strip_alternate_content(
    root: etree._Element,
    *,
    part_name: str = "",
    ctx: Any = None,
) -> bool:
    """Resolve every ``mc:AlternateContent`` to one branch, in place.

    ``mc:Fallback`` is optional in ECMA-376 Part 3: a producer may emit a
    ``mc:Choice`` alone, and several non-Word producers do. Deleting the
    whole container in that case threw away the only copy of the branch's
    content -- a text box's visible text, most often -- so the ``Choice``
    is promoted instead, and the caller is told via
    ``ALTERNATE_CONTENT_NO_FALLBACK`` that the output kept markup guarded
    by a ``Requires`` a reader may not implement.
    """
    changed = False
    ns = {"mc": "http://schemas.openxmlformats.org/markup-compatibility/2006"}
    for ac in list(root.findall(".//mc:AlternateContent", namespaces=ns)):
        parent = ac.getparent()
        if parent is None:
            continue
        branch = ac.find("mc:Fallback", namespaces=ns)
        if branch is None:
            branch = ac.find("mc:Choice", namespaces=ns)
            if branch is not None and ctx is not None:
                ctx.warn(
                    "ALTERNATE_CONTENT_NO_FALLBACK",
                    (
                        "An alternate-content block had no fallback branch, so its "
                        "primary choice was kept in place rather than discarded."
                    ),
                    f"{part_name}: mc:Choice Requires="
                    f"{branch.get('Requires', '') or '(unset)'}",
                )
        if branch is not None:
            insert_index = parent.index(ac)
            for child in list(branch):
                parent.insert(insert_index, child)
                insert_index += 1
        parent.remove(ac)
        changed = True
    return changed


def _strip_nonstandard_elements(root: etree._Element, *, remove_unknown: bool, remove_ms: bool) -> bool:
    """Drop elements/attributes whose namespace is a fingerprint.

    ``remove_unknown`` is ``clean_nonstandard_xml``, ``remove_ms`` is
    ``clean_microsoft_extension_xml``. Both are deny policies over
    :func:`~marcut.docx_pkg.opc.namespaces.classify_namespace`: an
    ECMA-376 (or foundation) namespace is never touched, a
    ``schemas.microsoft.com/office`` extension goes with ``remove_ms``,
    and everything left -- a genuinely third-party vocabulary -- goes with
    ``remove_unknown``.
    """
    if not remove_unknown and not remove_ms:
        return False
    changed = False
    for el in list(root.iter()):
        if el.attrib:
            for attr_name in list(el.attrib):
                if "}" not in attr_name:
                    continue
                ns = attr_name.split("}", 1)[0][1:]
                if should_remove_namespace(ns, remove_foreign=remove_unknown, remove_ms=remove_ms):
                    del el.attrib[attr_name]
                    changed = True
        if not isinstance(el.tag, str) or "}" not in el.tag:
            continue
        ns = el.tag.split("}", 1)[0][1:]
        if should_remove_namespace(ns, remove_foreign=remove_unknown, remove_ms=remove_ms):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
                changed = True
    return changed


def _update_style_references(root: etree._Element, style_map: Dict[str, str]) -> bool:
    changed = False
    tags = [qn("w:pStyle"), qn("w:rStyle"), qn("w:tblStyle"), qn("w:basedOn"), qn("w:link"), qn("w:next")]
    for tag in tags:
        for el in root.iter(tag):
            val = el.get(qn("w:val"))
            if val in style_map:
                el.set(qn("w:val"), style_map[val])
                changed = True
    return changed


def _rename_custom_styles(root: etree._Element, style_id_map: Dict[str, str], style_name_map: Dict[str, str]) -> bool:
    """Rename custom styles, and update every reference to them.

    Element lookups go through :func:`qn` (Clark notation) rather than an
    ElementPath resolved against ``root.nsmap``. A part is under no
    obligation to bind the WordprocessingML namespace to the prefix ``w``
    -- python-docx and Word do, but a part re-serialized by a tool that
    does not (``ns0:styles``, say) has no ``w`` in its ``nsmap``, and
    ``findall(".//w:style", namespaces=root.nsmap)`` then raises
    ``SyntaxError: prefix 'w' not found in prefix map`` out of the middle
    of the scrub. Clark notation names the namespace itself, so the prefix
    a document happens to use stops mattering.
    """
    changed = False
    idx = 1
    for style in root.iter(qn("w:style")):
        if style.get(qn("w:customStyle")) != "1":
            continue
        old_style_id = style.get(qn("w:styleId"))
        # The plan phase already assigned this style its new id, by walking
        # the *input*'s styles.xml; every other part's references were
        # rewritten from that map. Re-deriving the number from a running
        # index here silently disagrees with it as soon as anything removes
        # a style from this part first -- which ``clean_style_fingerprint``
        # does -- leaving ``w:pStyle w:val="Style168"`` in the body with no
        # ``Style168`` defined (``STYLE_REF_DANGLING``). One map, populated
        # once, read here.
        planned = style_id_map.get(old_style_id) if old_style_id else None
        number = planned[len("Style"):] if planned and planned.startswith("Style") else str(idx)
        new_name = f"CustomStyle{number}"
        new_id = planned or f"Style{idx}"

        name_el = style.find(qn("w:name"))
        old_name = None
        if name_el is not None:
            old_name = name_el.get(qn("w:val"))
            name_el.set(qn("w:val"), new_name)
            changed = True

        old_id = old_style_id
        style.set(qn("w:styleId"), new_id)
        changed = True

        if old_id:
            style_id_map[old_id] = new_id
        if old_name:
            style_name_map[old_name] = new_name

        aliases = style.find(qn("w:aliases"))
        if aliases is not None:
            style.remove(aliases)
            changed = True
        idx += 1
    if style_id_map:
        changed = _update_style_references(root, style_id_map) or changed
    if style_name_map:
        for lsd in root.iter(qn("w:lsdException")):
            val = lsd.get(qn("w:name"))
            if val in style_name_map:
                lsd.set(qn("w:name"), style_name_map[val])
                changed = True
    return changed


def _clean_chart_labels(root: etree._Element) -> bool:
    """Blank the cached *label* text of one chart part (F14).

    This used to rewrite the text of every element whose local name was
    ``v`` or ``t``, anywhere in a chart part. In a chart part ``c:v`` is
    also the element holding each cached *number* inside ``c:numCache``,
    so the blanket rule replaced the chart's own data with
    ``[REDACTED]`` -- a scrub that turned every charted document into an
    empty axis, under the shipped default. The decision now lives in
    ``probes/charts_diagrams.is_label_text``, which distinguishes a string
    cache from a numeric one.
    """
    from .probes.charts_diagrams import clean_chart_labels as _clean

    return _clean(root)


def _scrub_rels(
    xml_bytes: bytes,
    rels_path: str,
    settings: MetadataCleaningSettings,
    removed_parts: Iterable[str],
    removed_rel_ids: Iterable[str] = (),
) -> Tuple[bytes, bool]:
    root = _safe_fromstring(xml_bytes)
    changed = False
    dropped_ids = frozenset(removed_rel_ids)
    if rels_path == "_rels/.rels":
        core_type = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
        legacy_core_type = "http://schemas.openxmlformats.org/officedocument/2006/relationships/metadata/core-properties"
        core_rels = [
            rel for rel in list(root)
            if rel.get("Type") in (core_type, legacy_core_type)
        ]
        if core_rels:
            has_correct = any(rel.get("Type") == core_type for rel in core_rels)
            if has_correct:
                for rel in core_rels:
                    if rel.get("Type") == legacy_core_type:
                        root.remove(rel)
                        changed = True
            else:
                primary = core_rels[0]
                primary.set("Type", core_type)
                changed = True
                for rel in core_rels[1:]:
                    root.remove(rel)
                    changed = True
    for rel in list(root):
        r_type = rel.get("Type") or ""
        target = rel.get("Target") or ""
        target_mode = rel.get("TargetMode") or ""
        resolved = _resolve_target(rels_path, target)

        if resolved in removed_parts or (rel.get("Id") or "") in dropped_ids:
            root.remove(rel)
            changed = True
            continue
        if (settings.clean_custom_properties or settings.clean_custom_xml_parts) and "customXml" in r_type:
            root.remove(rel)
            changed = True
            continue
        if settings.clean_unknown_relationships and not r_type.startswith(STANDARD_REL_PREFIXES):
            root.remove(rel)
            changed = True
            continue
        if settings.clean_digital_signatures and "signature" in r_type:
            root.remove(rel)
            changed = True
            continue
        if settings.clean_printer_settings and "printerSettings" in r_type:
            root.remove(rel)
            changed = True
            continue
        if settings.clean_document_versions and "versions" in r_type:
            root.remove(rel)
            changed = True
            continue
        if settings.clean_ink_annotations and is_ink_relationship_type(r_type):
            root.remove(rel)
            changed = True
            continue
        if settings.clean_headers_footers and ("header" in r_type or "footer" in r_type):
            root.remove(rel)
            changed = True
            continue
        if settings.clean_activex and ("control" in r_type or "activeX" in r_type):
            root.remove(rel)
            changed = True
            continue

        if target_mode == "External":
            sanitized = _sanitize_target(target, r_type, settings)
            if sanitized != target:
                rel.set("Target", sanitized)
                changed = True
    if changed:
        return etree.tostring(root, encoding="UTF-8", xml_declaration=True), True
    return xml_bytes, False


def _update_content_types(xml_bytes: bytes, removed: Iterable[str]) -> Tuple[bytes, bool]:
    """Drop ``Override`` entries for parts that no longer exist.

    P3-Q1: a real ``[Content_Types].xml`` declares its default namespace
    (``http://schemas.openxmlformats.org/package/2006/content-types``) on
    the root ``<Types>`` element, which lxml folds into every child
    element's tag (``{ns}Override``). An unqualified ``root.findall("Override")``
    never matches that, so this pruning pass was a silent no-op on every
    real DOCX -- every legacy part removed by a ``clean_*`` setting left its
    ``Override`` entry dangling. The tag is derived from the root element's
    own namespace (rather than hardcoded) so an unnamespaced test fixture
    (``<Types>`` with no ``xmlns``) still matches on the bare local name.
    """
    root = _safe_fromstring(xml_bytes)
    root_tag = root.tag if isinstance(root.tag, str) else ""
    namespace = root_tag[1:].partition("}")[0] if root_tag.startswith("{") else ""
    override_tag = f"{{{namespace}}}Override" if namespace else "Override"
    removed_parts = {f"/{name}" for name in removed}
    changed = False
    for override in list(root.findall(override_tag)):
        if override.get("PartName") in removed_parts:
            root.remove(override)
            changed = True
    if changed:
        return etree.tostring(root, encoding="UTF-8", xml_declaration=True), True
    return xml_bytes, False


def part_is_removed_by_settings(name: str, settings: MetadataCleaningSettings) -> bool:
    """Would these settings delete this part outright?

    The single definition of the plan phase's per-part removal rules.
    ``probes/story.py`` asks it too: a bookmark referenced only from a
    header that this scrub is about to delete is not referenced at all,
    and counting that reference kept the bookmark and warned about it.
    """
    clean_comments_all = (
        settings.clean_review_comments_visible and settings.clean_review_comments_hidden
    )
    remove_custom_xml = settings.clean_custom_properties or settings.clean_custom_xml_parts
    return bool(
        (settings.clean_thumbnail and name.startswith("docProps/thumbnail"))
        or (settings.clean_custom_properties and name == "docProps/custom.xml")
        or (remove_custom_xml and name.startswith("customXml/"))
        or (clean_comments_all and name.startswith("word/comments"))
        or (settings.clean_ole_objects and name.startswith("word/embeddings/"))
        or (settings.clean_activex and (
            name.startswith("word/activeX/") or name.startswith("word/controls/")))
        or (settings.clean_embedded_fonts and name.startswith("word/fonts/"))
        or (settings.clean_headers_footers
            and name.startswith(HEADER_FOOTER_PART_PREFIXES))
        or (settings.clean_document_versions and name.startswith("word/versions"))
        or (settings.clean_ink_annotations and name.startswith("word/ink"))
    )


def _plan_removals(
    zin: zipfile.ZipFile,
    items,
    settings: MetadataCleaningSettings,
) -> "RemovalPlan":
    """Plan phase: decide which parts go and pre-scan style ids.

    MEMORY BOUND: this phase reads only small package-internal XML
    (``*.rels``, ``word/styles.xml``) -- never media -- so its footprint is
    independent of document size. ``tests/test_large_docx_performance.py``
    pins that bound; do not read a media part here.
    """
    from .probes.base import RemovalPlan

    plan = RemovalPlan()
    removed_parts = plan.removed_parts
    for item in items:
        if part_is_removed_by_settings(item.filename, settings):
            removed_parts.add(item.filename)

    if settings.clean_orphaned_parts:
        referenced_parts = set()
        for item in items:
            name = item.filename
            if not name.endswith(".rels"):
                continue
            try:
                data = zin.read(name)
            except Exception:
                continue
            try:
                rel_root = _safe_fromstring(data)
            except Exception:
                continue
            for rel in list(rel_root):
                r_type = rel.get("Type") or ""
                target = rel.get("Target") or ""
                target_mode = rel.get("TargetMode") or ""
                if settings.clean_unknown_relationships and not r_type.startswith(STANDARD_REL_PREFIXES):
                    continue
                if (settings.clean_custom_properties or settings.clean_custom_xml_parts) and "customXml" in r_type:
                    continue
                if settings.clean_digital_signatures and "signature" in r_type:
                    continue
                if settings.clean_printer_settings and "printerSettings" in r_type:
                    continue
                if settings.clean_document_versions and "versions" in r_type:
                    continue
                if settings.clean_ink_annotations and is_ink_relationship_type(r_type):
                    continue
                if settings.clean_headers_footers and ("header" in r_type or "footer" in r_type):
                    continue
                if settings.clean_activex and ("control" in r_type or "activeX" in r_type):
                    continue
                if target_mode == "External" or not target:
                    continue
                resolved = _resolve_target(name, target).lstrip("/")
                if resolved in removed_parts:
                    continue
                referenced_parts.add(resolved)
        for item in items:
            name = item.filename
            if name == "[Content_Types].xml" or name.endswith(".rels"):
                continue
            if name in removed_parts:
                continue
            if name not in referenced_parts:
                plan.orphaned_parts.add(name)
        removed_parts.update(plan.orphaned_parts)

    # An embedding is never referenced only by its relationship: a chart
    # points at its cached workbook through ``c:externalData r:id`` and a
    # story part embeds an object through ``w:object``/``o:OLEObject r:id``.
    # Dropping the part and its relationship while leaving those behind is a
    # dangling ``r:id``, which ``validate_package`` fails the output on
    # (``R_REF_DANGLING``, F1) -- so resolve the referencing parts here, in
    # the same plan pass, and let the stream phase prune them.
    if settings.clean_ole_objects:
        embeddings = {
            part_key(name) for name in removed_parts
            if part_key(name).startswith("word/embeddings/")
        }
        for source, rel_ids in rel_ids_targeting(zin, items, embeddings).items():
            plan.removed_object_refs.setdefault(source, set()).update(rel_ids)

    # PRE-SCAN Styles to build ID mapping before general file processing
    if settings.clean_style_names:
        try:
            for item in items:
                if item.filename == "word/styles.xml":
                    data = zin.read(item.filename)
                    root = _safe_fromstring(data)
                    idx = 1
                    # Clark notation, not an ElementPath against
                    # ``root.nsmap`` -- see ``_rename_custom_styles``.
                    for style in root.iter(qn("w:style")):
                        if style.get(qn("w:customStyle")) == "1":
                            old_id = style.get(qn("w:styleId"))
                            if old_id:
                                plan.style_id_map[old_id] = f"Style{idx}"
                            idx += 1
                    break
        except Exception:
            pass

    return plan


#: The run Word shows where an embedded object used to be. Shared with
#: ``hardening.py``'s object-graph path, which replaces a ``w:object`` the
#: same way when ``clean_ole_objects`` is on, so the two paths cannot drift
#: apart on what the reader sees.
PLACEHOLDER_OBJECT_TEXT = "[REDACTED DATA OBJECT]"

_R_NAMESPACE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_C_NAMESPACE = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_EXTERNAL_DATA_TAG = f"{{{_C_NAMESPACE}}}externalData"
_OBJECT_TAGS = (qn("w:object"), qn("w:control"))


def _references_rel(element, rel_ids: Iterable[str]) -> bool:
    """``element`` or one of its descendants carries an ``r:*`` id in ``rel_ids``."""
    from .opc.refs import iter_r_references

    wanted = set(rel_ids)
    return any(ref.r_id in wanted for ref in iter_r_references(element))




def _object_placeholder_run():
    run = etree.Element(qn("w:r"))
    text = etree.SubElement(run, qn("w:t"))
    text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    text.text = PLACEHOLDER_OBJECT_TEXT
    return run


def _prune_removed_object_refs(root, rel_ids) -> bool:
    """Drop what referenced an embedding ``clean_ole_objects`` removed.

    Two shapes, one pass (F1):

    * ``c:externalData`` -- a chart's link to its cached workbook. The whole
      element goes, ``c:autoUpdate`` child included; a chart with no
      external data still parses and still draws its cached numbers.
    * ``w:object``/``w:control`` -- an embedded object in a story part
      (body, header, footer, footnotes, endnotes, glossary). Replaced by a
      ``[REDACTED DATA OBJECT]`` run, the same shape ``hardening.py``
      produces on the object-graph path, so the zip path leaves no
      stragglers in the story parts that path does not walk.
    """
    changed = False
    for element in list(root.iter(_EXTERNAL_DATA_TAG)):
        if not _references_rel(element, rel_ids):
            continue
        parent = element.getparent()
        if parent is not None:
            parent.remove(element)
            changed = True
    # One object becomes one placeholder. Word wraps an embedded object in
    # ``mc:AlternateContent`` with a ``mc:Choice`` and a ``mc:Fallback``
    # that present *the same* object two ways, so pruning each branch left
    # two ``[REDACTED DATA OBJECT]`` runs for one object inside a container
    # whose branches carried no alternative content any more.
    # ``probes/media._replacement_target`` already answers exactly this
    # question for pictures -- climb to the ``mc:AlternateContent``
    # ancestor, stopping at the enclosing ``w:p`` -- so it is reused rather
    # than re-derived here.
    from .probes.media import _replacement_target

    targets: Dict[int, Any] = {}
    for tag in _OBJECT_TAGS:
        for element in root.iter(tag):
            if not _references_rel(element, rel_ids):
                continue
            target = _replacement_target(element)
            targets.setdefault(id(target), target)

    for target in targets.values():
        parent = target.getparent()
        if parent is None or not still_attached(target, root):
            continue
        index = parent.index(target)
        parent.remove(target)
        if parent.tag == qn("w:r"):
            if len(parent) == 0:
                text = etree.SubElement(parent, qn("w:t"))
                text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                text.text = PLACEHOLDER_OBJECT_TEXT
        else:
            parent.insert(index, _object_placeholder_run())
        changed = True
    return changed


def _transform_entry(
    name: str,
    data: bytes,
    settings: MetadataCleaningSettings,
    plan: "RemovalPlan",
    ctx: Any = None,
) -> Tuple[bytes, bool]:
    """Stream phase: the legacy per-entry transform chain, unchanged.

    Returns ``(bytes, changed)``. The sequence of parse/serialize steps here
    is load-bearing: the committed golden snapshots
    (``tests/docx_io_golden/golden/``) pin this output byte for byte, so this
    body must keep re-parsing between concerns exactly as it always has.
    """
    style_id_map = plan.style_id_map
    style_name_map = plan.style_name_map
    any_change = False

    if name.endswith(".rels"):
        updated, changed = _scrub_rels(
            data, name, settings, plan.removed_parts,
            plan.removed_relationship_ids.get(name, ()),
        )
        return (updated if changed else data), changed

    if name == "[Content_Types].xml":
        updated, changed = _update_content_types(data, plan.removed_parts)
        return (updated if changed else data), changed

    object_refs = plan.removed_object_refs.get(name)
    if object_refs and name.endswith(".xml"):
        try:
            root = _safe_fromstring(data)
            if _prune_removed_object_refs(root, object_refs):
                data = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
                any_change = True
        except Exception as exc:  # noqa: BLE001 - reported, not swallowed
            # This part keeps an ``r:id`` pointing at an embedding that is
            # gone, which ``opc/validate.py`` fails the output on
            # (``R_REF_DANGLING``). Silently passing here is how that
            # arrived at the validation gate with no explanation of which
            # part failed to be pruned or why.
            if ctx is not None:
                ctx.warn(
                    "OLE_REF_PRUNE_FAILED",
                    (
                        "References to a removed embedded object could not be pruned "
                        "from a package part, so the part may still point at it."
                    ),
                    f"{name}: {type(exc).__name__}: {exc}",
                )

    if settings.clean_embedded_fonts and name == "word/fontTable.xml":
        root = _safe_fromstring(data)
        changed = False
        for tag in ("embedRegular", "embedBold", "embedItalic", "embedBoldItalic"):
            # Clark notation, not an ElementPath against ``root.nsmap``: see
            # the note on ``_rename_custom_styles``. A fontTable.xml that
            # does not bind the ``w`` prefix used to raise a SyntaxError
            # out of the middle of the scrub.
            for el in list(root.iter(qn(f"w:{tag}"))):
                parent = el.getparent()
                if parent is not None:
                    parent.remove(el)
                    changed = True
        if changed:
            data = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
            any_change = True
        return data, any_change

    if name == "word/styles.xml" and (settings.clean_style_names or settings.clean_language_settings):
        root = _safe_fromstring(data)
        changed = False
        if settings.clean_style_names:
            changed = _rename_custom_styles(root, style_id_map, style_name_map) or changed
        if settings.clean_language_settings:
            changed = _remove_lang_elements(root) or changed
        if changed:
            data = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
            any_change = True
        return data, any_change

    if settings.clean_chart_labels and name.startswith("word/charts/") and name.endswith(".xml"):
        root = _safe_fromstring(data)
        if _clean_chart_labels(root):
            data = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
            any_change = True
        return data, any_change

    if settings.clean_style_names and name.startswith("word/") and name.endswith(".xml") and name != "word/styles.xml":
        # Update references in all document parts
        try:
            root = _safe_fromstring(data)
            if _update_style_references(root, style_id_map):
                data = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
                any_change = True
                # Update data reference so subsequent lang/form cleaners use the new XML
        except Exception:
            pass

    if settings.clean_language_settings and name.startswith("word/") and name.endswith(".xml"):
        try:
            root = _safe_fromstring(data)
            if _remove_lang_elements(root):
                data = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
                any_change = True
        except Exception:
            pass

    if settings.clean_form_defaults and name.startswith("word/") and name.endswith(".xml"):
        try:
            root = _safe_fromstring(data)
            if _strip_form_defaults(root):
                data = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
                any_change = True
        except Exception:
            pass

    if (settings.clean_nonstandard_xml or settings.clean_microsoft_extension_xml or settings.clean_alternate_content) and name.endswith(".xml"):
        try:
            root = _safe_fromstring(data)
            changed = False
            if settings.clean_alternate_content:
                changed = _strip_alternate_content(root, part_name=name, ctx=ctx) or changed
            if settings.clean_nonstandard_xml or settings.clean_microsoft_extension_xml:
                changed = _strip_nonstandard_elements(
                    root,
                    remove_unknown=settings.clean_nonstandard_xml,
                    remove_ms=settings.clean_microsoft_extension_xml,
                ) or changed
            if changed:
                data = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
                any_change = True
        except Exception:
            pass

    return data, any_change


#: Every ``MetadataCleaningSettings`` field the legacy ZIP pass implements.
#: ``LegacyZipProbe`` claims these so the registry's parity check can see that
#: they have scrub code; each moves to its own probe's ``apply`` in a later
#: phase, shrinking this tuple.
LEGACY_ZIP_SETTINGS: Tuple[str, ...] = (
    "clean_review_comments_visible",
    "clean_review_comments_hidden",
    "clean_thumbnail",
    "clean_custom_properties",
    "clean_custom_xml_parts",
    "clean_ole_objects",
    "clean_activex",
    "clean_embedded_fonts",
    "clean_headers_footers",
    "clean_document_versions",
    "clean_ink_annotations",
    "clean_orphaned_parts",
    "clean_digital_signatures",
    "clean_printer_settings",
    "clean_unknown_relationships",
    "clean_ole_sources",
    "clean_unc_paths",
    "clean_user_paths",
    "clean_internal_urls",
    "clean_external_links",
    "clean_style_names",
    "clean_language_settings",
    "clean_chart_labels",
    "clean_form_defaults",
    "clean_nonstandard_xml",
    "clean_microsoft_extension_xml",
    "clean_alternate_content",
)


def _legacy_setting_attribution(
    name: str, plan: "RemovalPlan", settings: MetadataCleaningSettings
) -> List[str]:
    """N4(b): best-effort mapping from a ZIP entry ``LegacyZipProbe``
    changed or removed to the specific ``MetadataCleaningSettings`` field(s)
    whose condition explains it, mirroring the same name/content checks
    ``_plan_removals``/``_transform_entry`` use. Not exhaustive -- a
    transform this cannot attribute still records only under the
    transitional ``legacy.zip_rewrite`` id, same as before this function
    existed; this only ever adds more specific records alongside it.
    """
    hits: List[str] = []
    lname = name.lower()
    if settings.clean_thumbnail and lname.startswith("docprops/thumbnail"):
        hits.append("clean_thumbnail")
    if settings.clean_custom_properties and lname == "docprops/custom.xml":
        hits.append("clean_custom_properties")
    if lname.startswith("customxml/"):
        if settings.clean_custom_xml_parts:
            hits.append("clean_custom_xml_parts")
        if settings.clean_custom_properties:
            hits.append("clean_custom_properties")
    if (
        settings.clean_review_comments_visible
        and settings.clean_review_comments_hidden
        and lname.startswith("word/comments")
    ):
        hits.append("clean_review_comments_visible")
        hits.append("clean_review_comments_hidden")
    if settings.clean_ole_objects and lname.startswith("word/embeddings/"):
        hits.append("clean_ole_objects")
    if settings.clean_activex and (lname.startswith("word/activex/") or lname.startswith("word/controls/")):
        hits.append("clean_activex")
    if settings.clean_embedded_fonts and lname.startswith("word/fonts/"):
        hits.append("clean_embedded_fonts")
    if settings.clean_headers_footers and lname.startswith(HEADER_FOOTER_PART_PREFIXES):
        hits.append("clean_headers_footers")
    if settings.clean_document_versions and lname.startswith("word/versions"):
        hits.append("clean_document_versions")
    if settings.clean_ink_annotations and lname.startswith("word/ink"):
        hits.append("clean_ink_annotations")
    if settings.clean_orphaned_parts and name in plan.orphaned_parts:
        hits.append("clean_orphaned_parts")
    if settings.clean_style_names and name == "word/styles.xml":
        hits.append("clean_style_names")
    if settings.clean_chart_labels and "chart" in lname:
        hits.append("clean_chart_labels")
    if settings.clean_external_links and name.endswith(".rels"):
        hits.append("clean_external_links")
    return hits


def _legacy_spec_ids_for_settings(setting_names: List[str]) -> List[str]:
    """Setting names -> the owning probe spec id(s), from ``REGISTRY.by_setting``
    (never hardcoded, so this cannot drift as settings move between probes).
    Excludes ``LegacyZipProbe`` itself (recording under its own id twice is
    pointless) -- and, once a setting's real probe exists, that probe's own
    ``apply`` records the accurate action anyway; this only helps for the
    settings still solely owned by ``LegacyZipProbe``.
    """
    registry = _default_registry()
    seen: List[str] = []
    for setting in setting_names:
        for probe in registry.by_setting(setting):
            if probe.spec.id == LegacyZipProbe.id or probe.spec.id in seen:
                continue
            seen.append(probe.spec.id)
    return seen


class LegacyZipProbe:
    """The pre-registry ZIP pass, wrapped as one probe.

    It owns the whole legacy chain -- plan phase and per-entry transform --
    so that restructuring ``rewrite_docx_zip`` into plan/stream phases is
    provably output-neutral (the golden snapshots do not move). Later phases
    peel settings off this probe one at a time into their own ``apply``
    implementations; ``LEGACY_ZIP_SETTINGS`` shrinks as they do.

    ``inspect`` is intentionally empty: inspection is owned by the
    per-surface probes, never by this transitional wrapper.
    """

    id = "legacy.zip_rewrite"

    def __init__(self):
        from .probes.base import Category, ProbeSpec, Scope, Severity

        self.spec = ProbeSpec(
            id=self.id,
            surface="Legacy raw-ZIP rewrite pass",
            category=Category.CONTAINER,
            default_severity=Severity.INFO,
            settings=LEGACY_ZIP_SETTINGS,
            scope=Scope.ZIP_STREAM,
            explanation=(
                "Transitional probe wrapping the pre-registry ZIP rewrite so that "
                "its output stays byte-identical while surfaces move to their own probes."
            ),
        )

    def inspect(self, pkg, ctx) -> list:
        return []

    def plan(self, zin, items, settings: MetadataCleaningSettings):
        return _plan_removals(zin, items, settings)

    def apply(self, editor, settings: MetadataCleaningSettings, plan, ctx) -> bool:
        from .probes.base import Action

        # N4(b): also record under the spec id(s) of the setting(s) that
        # actually explain this part's removal/transform, so the inventory's
        # before/after pairing (which matches on a probe's own id and its
        # dotted prefixes) can reach these observations -- ``legacy.zip_rewrite``
        # prefixes no real spec id, so it alone was never enough.
        spec_ids = _legacy_spec_ids_for_settings(
            _legacy_setting_attribution(editor.name, plan, settings)
        )

        if editor.name in plan.removed_parts:
            editor.drop()
            detail = "orphaned part" if editor.name in plan.orphaned_parts else "removed by settings"
            ctx.record(self.id, Action.REMOVED, part=editor.name, detail=detail, locator_value=editor.name)
            for spec_id in spec_ids:
                ctx.record(spec_id, Action.REMOVED, part=editor.name, detail=detail, locator_value=editor.name)
            return True
        data, changed = _transform_entry(editor.name, editor.data, settings, plan, ctx)
        if changed:
            editor.data = data
            editor.changed = True
            ctx.record(
                self.id,
                Action.REPLACED,
                part=editor.name,
                detail="raw-ZIP transform",
                locator_value=editor.name,
            )
            for spec_id in spec_ids:
                ctx.record(
                    spec_id, Action.REPLACED, part=editor.name,
                    detail="raw-ZIP transform", locator_value=editor.name,
                )
        return changed


def _default_registry():
    """Resolve the probe registry lazily.

    Imported inside the call rather than at module scope so the module graph
    stays acyclic: ``probes.registry`` imports this module for
    ``LegacyZipProbe``, and several probe modules import this module's
    relationship/target predicates.
    """
    from .probes.registry import REGISTRY

    return REGISTRY


def rewrite_docx_zip(
    path: str,
    settings: MetadataCleaningSettings,
    *,
    actions: Optional[List["ScrubAction"]] = None,
    registry=None,
    preserve_authors: Iterable[str] = (),
    warnings: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """Rewrite the DOCX ZIP package at ``path`` in place per ``settings``.

    Two phases (docs/design/metadata_inventory_v2.md):

    1. **Plan** -- read only ``*.rels``, ``[Content_Types].xml`` and
       ``word/styles.xml`` to decide removals, orphans and style renames.
       Never reads media, which is what keeps peak memory flat.
    2. **Stream** -- one entry at a time through a ``PartEditor``, handed to
       each stream-scope probe's ``apply``, written immediately and dropped.

    ``actions`` collects a :class:`~marcut.docx_pkg.probes.base.ScrubAction`
    per part changed or removed, for the inventory's before/after pairing.
    ``registry`` defaults to the shared ``REGISTRY``.

    ``warnings`` collects the stream phase's own warnings (a media part too
    large to scrub, an altChunk removed with its content, a table-of-contents
    bookmark kept because something still references it). Without it a probe's
    warning is recorded into a ``ScrubContext`` nobody reads, which is how
    every stream-phase warning up to P5 was silently dropped.

    ``preserve_authors`` names revision authors that
    ``anonymize_revision_authors`` must leave alone -- in practice Marcut's
    own redaction author, whose ``w:ins``/``w:del`` marks *are* the audit
    trail the reviewer reads (``probes/revisions.py``).

    The positional signature ``(path, settings)`` is part of the contract:
    tests call it unbound as ``DocxMap._rewrite_docx_zip(None, path, settings)``.
    """
    from .probes.base import PartEditor, ScrubContext

    registry = registry if registry is not None else _default_registry()
    ctx = ScrubContext(
        settings=settings,
        actions=actions if actions is not None else [],
        warnings=warnings if warnings is not None else [],
    )
    ctx.state["revisions.preserve_authors"] = frozenset(preserve_authors)
    stream_probes = registry.stream_probes()

    temp_path = path + ".tmp_harden"
    any_change = False
    with zipfile.ZipFile(path, "r") as zin:
        items = zin.infolist()
        last_index = {item.filename: idx for idx, item in enumerate(items)}

        plan = None
        for probe in stream_probes:
            probe_plan = getattr(probe, "plan", None)
            if probe_plan is None:
                continue
            produced = probe_plan(zin, items, settings)
            if plan is None:
                plan = produced
            else:
                plan.removed_parts.update(produced.removed_parts)
                plan.retained_parts.update(produced.retained_parts)
                plan.orphaned_parts.update(produced.orphaned_parts)
                plan.style_id_map.update(produced.style_id_map)
                plan.style_name_map.update(produced.style_name_map)
                plan.quarantined_media.update(produced.quarantined_media)
                plan.referenced_bookmarks.update(produced.referenced_bookmarks)
                plan.bookmark_scan_complete = (
                    plan.bookmark_scan_complete and produced.bookmark_scan_complete
                )
                plan.referenced_style_ids.update(produced.referenced_style_ids)
                plan.referenced_font_names.update(produced.referenced_font_names)
                plan.reference_scan_complete = (
                    plan.reference_scan_complete and produced.reference_scan_complete
                )
                for scope, ids in produced.surviving_comment_ids.items():
                    plan.surviving_comment_ids.setdefault(scope, set()).update(ids)
                plan.comment_scan_complete = (
                    plan.comment_scan_complete and produced.comment_scan_complete
                )
                for part_name, rel_ids in produced.quarantine_refs.items():
                    plan.quarantine_refs.setdefault(part_name, set()).update(rel_ids)
                for part_name, rel_ids in produced.removed_header_refs.items():
                    plan.removed_header_refs.setdefault(part_name, set()).update(rel_ids)
                for part_name, rel_ids in produced.removed_object_refs.items():
                    plan.removed_object_refs.setdefault(part_name, set()).update(rel_ids)
                for rels_name, rel_ids in produced.removed_relationship_ids.items():
                    plan.removed_relationship_ids.setdefault(rels_name, set()).update(rel_ids)
        if plan is None:
            from .probes.base import RemovalPlan

            plan = RemovalPlan()

        # A probe that insists on keeping a part wins over the rule that
        # would remove it, whatever order the two plans were produced in
        # (``RemovalPlan.retained_parts``).
        if plan.retained_parts:
            plan.removed_parts -= plan.retained_parts
            plan.orphaned_parts -= plan.retained_parts

        if plan.removed_parts:
            any_change = True

        with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for idx, item in enumerate(items):
                name = item.filename
                if idx != last_index.get(name, idx):
                    # Earlier occurrence of a duplicate entry name; only the
                    # last occurrence is kept, so skip reading/writing this one.
                    continue
                if name in plan.removed_parts:
                    continue

                editor = PartEditor(name, zin.read(name))
                for probe in stream_probes:
                    apply_fn = getattr(probe, "apply", None)
                    if apply_fn is None:
                        continue
                    if apply_fn(editor, settings, plan, ctx):
                        any_change = True
                    if editor.removed:
                        break
                if editor.removed:
                    continue
                zout.writestr(item, editor.data)

    if not any_change:
        os.remove(temp_path)
        return

    os.replace(temp_path, path)
