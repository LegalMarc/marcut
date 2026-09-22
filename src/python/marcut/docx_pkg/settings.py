"""CLI/settings configuration surface extracted from ``marcut.docx_io``.

Slice 1 of the docx_io package split (docs/design/docx_io_package_split.md,
Section 4). Moved verbatim: no ``python-docx``/``lxml``/``zipfile``
dependency here, pure dataclass + dict logic, importable without touching a
real document. ``marcut.docx_io`` re-exports these names for backward
compatibility with existing ``from .docx_io import ...`` call sites.
"""

import copy
import json
import logging
import os
import time
import warnings
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, fields

logger = logging.getLogger(__name__)


def _log_app_event(message: str) -> None:
    """Write ``message`` to the ``MARCUT_LOG_PATH`` app-log file, if set.

    A deliberate near-duplicate of ``model._log_app_event`` rather than an
    import from ``.model``: that module pulls in ``requests`` and other
    dependencies this module is required to stay free of (see the module
    docstring and ``TestSettingsModuleBoundary``). ``MARCUT_LOG_PATH`` is
    what the shipped in-app log viewer reads, and ``PythonKitBridge.swift``
    does not capture Python's stderr, so this is the only channel that makes
    a diagnostic visible to a user of the packaged app.
    """
    log_path = os.environ.get("MARCUT_LOG_PATH")
    if not log_path:
        return
    try:
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with open(log_path, "a", encoding="utf-8") as handle:
            handle.write(f"[{timestamp}] PythonSettings: {message}\n")
    except Exception:
        pass


def _emit_settings_diagnostic(message: str, *, stacklevel: int) -> None:
    """Emit a settings diagnostic on every occurrence, not just the first.

    ``warnings.warn`` alone is insufficient here: Python's default warning
    filter shows a given (message, category, module, lineno) only once per
    process, and the macOS app runs Python in-process, reusing one
    interpreter across an entire batch job -- so a bad payload that is
    identical across a batch would only be reported for document 1. Routing
    the same message through the module logger (which does not deduplicate)
    and the ``MARCUT_LOG_PATH`` app-log channel ensures every document in
    the batch produces a visible diagnostic, and that it lands somewhere a
    packaged-app user can actually see it.
    """
    warnings.warn(message, RuntimeWarning, stacklevel=stacklevel + 1)
    logger.warning(message)
    _log_app_event(message)


CLI_ARG_PAIRS: List[Tuple[str, str]] = [
    # App Properties
    ("--no-clean-company", "clean_company"),
    ("--no-clean-manager", "clean_manager"),
    ("--no-clean-editing-time", "clean_total_editing_time"),
    ("--no-clean-application", "clean_application"),
    ("--no-clean-app-version", "clean_app_version"),
    ("--no-clean-template", "clean_template"),
    ("--no-clean-hyperlink-base", "clean_hyperlink_base"),
    ("--no-clean-statistics", "clean_statistics"),
    ("--no-clean-doc-security", "clean_doc_security"),
    ("--no-clean-scale-crop", "clean_scale_crop"),
    ("--no-clean-links-up-to-date", "clean_links_up_to_date"),
    ("--no-clean-shared-doc", "clean_shared_doc"),
    ("--no-clean-hyperlinks-changed", "clean_hyperlinks_changed"),
    # Core Properties
    ("--no-clean-author", "clean_author"),
    ("--no-clean-last-modified-by", "clean_last_modified_by"),
    ("--no-clean-title", "clean_title"),
    ("--no-clean-subject", "clean_subject"),
    ("--no-clean-keywords", "clean_keywords"),
    ("--no-clean-comments", "clean_comments"),
    ("--no-clean-category", "clean_category"),
    ("--no-clean-content-status", "clean_content_status"),
    ("--no-clean-created-date", "clean_created_date"),
    ("--no-clean-modified-date", "clean_modified_date"),
    ("--no-clean-last-printed", "clean_last_printed"),
    ("--no-clean-revision", "clean_revision_number"),
    ("--no-clean-identifier", "clean_identifier"),
    ("--no-clean-language", "clean_language"),
    ("--no-clean-version", "clean_version"),
    # Custom Properties
    ("--no-clean-custom-props", "clean_custom_properties"),
    # Document Structure
    ("--no-clean-review-comments-visible", "clean_review_comments_visible"),
    ("--no-clean-review-comments-hidden", "clean_review_comments_hidden"),
    ("--no-clean-track-changes", "clean_track_changes"),
    ("--no-clean-rsids", "clean_rsids"),
    ("--no-clean-guid", "clean_document_guid"),
    ("--no-clean-spell-grammar", "clean_spell_grammar_state"),
    ("--no-clean-doc-vars", "clean_document_variables"),
    ("--no-clean-mail-merge", "clean_mail_merge"),
    ("--no-clean-data-bindings", "clean_data_bindings"),
    ("--no-clean-doc-versions", "clean_document_versions"),
    ("--no-clean-ink-annotations", "clean_ink_annotations"),
    ("--no-clean-hidden-text", "clean_hidden_text"),
    ("--no-clean-invisible-objects", "clean_invisible_objects"),
    ("--no-clean-headers-footers", "clean_headers_footers"),
    ("--no-clean-watermarks", "clean_watermarks"),
    # Embedded Content
    ("--no-clean-thumbnail", "clean_thumbnail"),
    ("--no-clean-hyperlinks", "clean_hyperlink_urls"),
    ("--no-clean-alt-text", "clean_alt_text"),
    ("--no-clean-ole", "clean_ole_objects"),
    ("--no-clean-macros", "clean_vba_macros"),
    ("--no-clean-signatures", "clean_digital_signatures"),
    ("--no-clean-printer", "clean_printer_settings"),
    ("--no-clean-fonts", "clean_embedded_fonts"),
    ("--no-clean-glossary", "clean_glossary"),
    ("--no-clean-fast-save", "clean_fast_save_data"),
    # Advanced Hardening
    ("--no-clean-ext-links", "clean_external_links"),
    ("--no-clean-unc-paths", "clean_unc_paths"),
    ("--no-clean-user-paths", "clean_user_paths"),
    ("--no-clean-internal-urls", "clean_internal_urls"),
    ("--no-clean-ole-sources", "clean_ole_sources"),
    ("--no-clean-exif", "clean_image_exif"),
    ("--no-clean-style-names", "clean_style_names"),
    ("--no-clean-chart-labels", "clean_chart_labels"),
    ("--no-clean-form-defaults", "clean_form_defaults"),
    ("--no-clean-language-settings", "clean_language_settings"),
    ("--no-clean-activex", "clean_activex"),
    ("--no-clean-custom-xml-parts", "clean_custom_xml_parts"),
    ("--no-clean-nonstandard-xml", "clean_nonstandard_xml"),
    ("--no-clean-microsoft-extensions", "clean_microsoft_extension_xml"),
    ("--no-clean-unknown-rels", "clean_unknown_relationships"),
    ("--no-clean-orphaned-parts", "clean_orphaned_parts"),
    ("--no-clean-alternate-content", "clean_alternate_content"),
    # Container & Revisions (metadata inventory v2, phase P2). These two do
    # not clean a *field*, so they break the "--no-clean-<thing>" naming the
    # rest of the table uses; `positive_flag_for` derives the enabling flag
    # from the disabling one rather than assuming that prefix.
    ("--no-normalize-container", "normalize_container"),
    ("--no-anonymize-revision-authors", "anonymize_revision_authors"),
    # Media (metadata inventory v2, phase P3). Off in every preset: it drops
    # a picture rather than shipping one Marcut could not parse, so it is an
    # opt-in trade of fidelity for certainty. Same naming caveat as the two
    # above -- ``positive_flag_for`` derives ``--replace-unparseable-media``.
    ("--no-replace-unparseable-media", "replace_unparseable_media"),
    # Embedded objects (metadata inventory v2, phase P4). Same naming
    # caveat as the three above: ``positive_flag_for`` derives
    # ``--scrub-nested-packages``.
    ("--no-scrub-nested-packages", "scrub_nested_packages"),
    # Story parts (metadata inventory v2, phase P5).
    ("--no-clean-bookmarks-auto", "clean_bookmarks_auto"),
    ("--no-clean-identity-fields", "clean_identity_fields"),
    ("--no-clean-field-caches", "clean_field_caches"),
    ("--no-clean-editor-permissions", "clean_editor_permissions"),
    ("--no-clean-para-ids", "clean_para_ids"),
    ("--no-clean-original-filenames", "clean_original_filenames"),
    ("--no-clean-hidden-paste-provenance", "clean_hidden_paste_provenance"),
    ("--no-clean-alt-chunks", "clean_alt_chunks"),
    ("--no-clean-sub-documents", "clean_sub_documents"),
    # Package parts (metadata inventory v2, phase P6).
    ("--no-clean-dublin-core-extended", "clean_dublin_core_extended"),
    ("--no-clean-editor-state", "clean_editor_state"),
    ("--no-clean-style-fingerprint", "clean_style_fingerprint"),
    ("--no-clean-font-fingerprint", "clean_font_fingerprint"),
    ("--no-clean-theme-identity", "clean_theme_identity"),
    ("--no-clean-numbering-ids", "clean_numbering_ids"),
    ("--no-clean-people-identities", "clean_people_identities"),
    ("--no-clean-chart-caches", "clean_chart_caches"),
    ("--no-clean-web-extensions", "clean_web_extensions"),
    # Off in every preset, so the flag that matters is the *enabling* one
    # (``--clean-sensitivity-labels``, derived by ``positive_flag_for``):
    # removing a Microsoft Information Protection label strips the
    # document's own classification, which is a policy decision, not a
    # privacy default (R4).
    ("--no-clean-sensitivity-labels", "clean_sensitivity_labels"),
]


def positive_flag_for(disabling_flag: str) -> str:
    """The enabling counterpart of a ``--no-...`` metadata flag.

    ``--no-clean-company`` -> ``--clean-company``,
    ``--no-normalize-container`` -> ``--normalize-container``. One
    definition, used by ``CLI_CLEAN_ARG_PAIRS`` below and by
    ``cli._add_metadata_flags``, so a flag that does not start with
    ``--no-clean-`` cannot silently register its positive form as a
    duplicate of its negative one.
    """
    if disabling_flag.startswith("--no-"):
        return "--" + disabling_flag[len("--no-"):]
    return disabling_flag


CLI_ARG_MAP = dict(CLI_ARG_PAIRS)
CLI_CLEAN_ARG_PAIRS: List[Tuple[str, str]] = [
    (positive_flag_for(flag), field) for flag, field in CLI_ARG_PAIRS
]
CLI_CLEAN_ARG_MAP = dict(CLI_CLEAN_ARG_PAIRS)
FIELD_TO_CLI = {field: flag for flag, field in CLI_ARG_PAIRS}

# Sentinels accepted in MARCUT_METADATA_ARGS that are not field-toggling
# flags: "--preset-none" is read directly by pipeline.py as an early-return
# marker (never applied through from_cli_args' setattr loop), and the two
# review-comments flags are handled by their own explicit checks in
# from_cli_args below, before the per-flag loop runs. None of these should
# be reported as an unrecognised argument.
_KNOWN_METADATA_ARG_SENTINELS = {
    "--preset-none",
    "--no-clean-review-comments",
    "--clean-review-comments",
}


_metadata_settings_payload_cls: Optional[type] = None


def _get_metadata_settings_payload_cls() -> type:
    """Build (once) and return the ``_MetadataSettingsPayload`` pydantic
    model used to shape-validate ``MARCUT_METADATA_SETTINGS_JSON``.

    ``pydantic`` is imported lazily, inside this function, rather than at
    module level: docs/design/docx_io_package_split.md Section 2 requires
    ``marcut.docx_pkg.settings`` to import without pulling in ``zipfile``
    (enforced by
    ``tests/test_docx_io.py::TestSettingsModuleBoundary``), and constructing
    a pydantic ``BaseModel`` transitively imports ``zipfile`` as part of its
    schema-building machinery. Deferring the import to first actual use (a
    non-empty ``MARCUT_METADATA_SETTINGS_JSON``) keeps that invariant intact
    while still validating the payload with a real pydantic model, as the
    issue requires.
    """
    global _metadata_settings_payload_cls
    if _metadata_settings_payload_cls is None:
        from pydantic import BaseModel, ConfigDict

        class _MetadataSettingsPayload(BaseModel):
            """Shape of the decoded ``MARCUT_METADATA_SETTINGS_JSON`` payload
            (issue #94, docs/design/bridge_schema_migration.md step 5).

            The payload is either a flat mapping of field name -> value, or
            a mapping with the actual overrides nested under a
            ``"settings"`` key (``from_environment()`` picks whichever shape
            applies, matching the pre-existing behavior). ``apply_mapping()``
            already tolerates unknown field names and non-bool-like values
            on a per-key basis by design (it is the forward-compatible
            boundary for fields Swift may send that this Python version does
            not yet know about), so this model only enforces the one shape
            invariant that was previously silently dropped: the payload
            itself must be a JSON object, not a scalar or array, and a
            present ``"settings"`` key must itself be an object. Matches
            ``report_schema.py``'s style: ``extra="allow"`` because unknown
            top-level keys are informational, not an error.
            """

            model_config = ConfigDict(extra="allow")

            settings: Optional[Dict[str, Any]] = None

        _metadata_settings_payload_cls = _MetadataSettingsPayload
    return _metadata_settings_payload_cls


def _decode_metadata_settings_json(raw_json: str) -> Optional[Dict[str, Any]]:
    """Decode and shape-validate ``MARCUT_METADATA_SETTINGS_JSON``.

    Returns the resolved settings mapping (already unwrapped from a
    ``"settings"`` key when present) on success. On malformed JSON or a
    well-formed payload of the wrong shape, emits a diagnostic naming the
    variable and returns ``None`` so the caller falls back to defaults
    instead of raising: this class is constructed on the redaction path,
    and the macOS app runs Python in-process and reuses one interpreter
    across an entire batch job, so an exception here would fail every
    remaining document in the batch rather than just the one with the bad
    payload. The requirement is that the failure becomes visible, not that
    it becomes fatal (issue #94).
    """
    try:
        decoded = json.loads(raw_json)
    except (json.JSONDecodeError, ValueError) as exc:
        _emit_settings_diagnostic(
            f"MARCUT_METADATA_SETTINGS_JSON is not valid JSON ({exc}); "
            "ignoring it and using default metadata cleaning settings.",
            stacklevel=3,
        )
        return None

    from pydantic import ValidationError

    try:
        payload = _get_metadata_settings_payload_cls().model_validate(decoded)
    except ValidationError as exc:
        _emit_settings_diagnostic(
            f"MARCUT_METADATA_SETTINGS_JSON has an unexpected shape ({exc}); "
            "ignoring it and using default metadata cleaning settings.",
            stacklevel=3,
        )
        return None

    if payload.settings is not None:
        return payload.settings
    return decoded


def _normalize_metadata_field_key(name: str) -> str:
    return "".join(ch for ch in (name or "") if ch.isalnum()).lower()


@dataclass
class MetadataCleaningSettings:
    """Settings for granular control of which metadata fields are cleaned during redaction."""

    # App Properties (docProps/app.xml)
    clean_company: bool = True
    clean_manager: bool = True
    clean_total_editing_time: bool = True
    clean_application: bool = True
    clean_app_version: bool = True
    clean_template: bool = True
    clean_hyperlink_base: bool = True
    clean_statistics: bool = True  # chars, words, lines, paragraphs, pages
    clean_doc_security: bool = True
    clean_scale_crop: bool = True
    clean_links_up_to_date: bool = True
    clean_shared_doc: bool = True
    clean_hyperlinks_changed: bool = True

    # Core Properties (docProps/core.xml)
    clean_author: bool = True
    clean_last_modified_by: bool = True
    clean_title: bool = True
    clean_subject: bool = True
    clean_keywords: bool = True
    clean_comments: bool = True
    clean_category: bool = True
    clean_content_status: bool = True
    clean_created_date: bool = False  # Default OFF
    clean_modified_date: bool = False  # Default OFF
    clean_last_printed: bool = True
    clean_revision_number: bool = True
    clean_identifier: bool = True
    clean_language: bool = True
    clean_version: bool = True

    # Custom Properties
    clean_custom_properties: bool = True

    # Document Structure
    clean_review_comments_visible: bool = True
    clean_review_comments_hidden: bool = True
    clean_track_changes: bool = True
    clean_rsids: bool = True
    clean_document_guid: bool = True
    clean_spell_grammar_state: bool = True
    clean_document_variables: bool = True
    clean_mail_merge: bool = True
    clean_data_bindings: bool = True
    clean_document_versions: bool = True
    clean_ink_annotations: bool = True
    clean_hidden_text: bool = True
    clean_invisible_objects: bool = True
    clean_headers_footers: bool = True
    clean_watermarks: bool = True

    # Embedded Content
    clean_thumbnail: bool = True
    clean_hyperlink_urls: bool = True
    clean_alt_text: bool = True
    clean_ole_objects: bool = True
    clean_vba_macros: bool = True
    clean_digital_signatures: bool = True
    clean_printer_settings: bool = True
    clean_embedded_fonts: bool = True
    clean_glossary: bool = True
    clean_fast_save_data: bool = True

    # Advanced Hardening
    clean_external_links: bool = True
    clean_unc_paths: bool = True
    clean_user_paths: bool = True
    clean_internal_urls: bool = True
    clean_ole_sources: bool = True
    clean_image_exif: bool = True
    clean_style_names: bool = True
    clean_chart_labels: bool = True
    clean_form_defaults: bool = True
    clean_language_settings: bool = True
    clean_activex: bool = True
    clean_custom_xml_parts: bool = True
    clean_nonstandard_xml: bool = True
    clean_microsoft_extension_xml: bool = True
    clean_unknown_relationships: bool = True
    clean_orphaned_parts: bool = True
    clean_alternate_content: bool = True

    # Container & Revisions (metadata inventory v2, phase P2)
    #: Rewrite the output package into Marcut's canonical shape (fixed entry
    #: order, 1980 timestamps, sorted/pruned content types, re-serialized
    #: XML). Off leaves the input's per-entry ZIP metadata restored instead
    #: -- either way the redaction wall clock never reaches the file.
    #: See docs/adr/0002-deterministic-container-normalization.md.
    normalize_container: bool = True
    #: Anonymize the author/initials/date of every tracked change and
    #: comment that survives a scrub (``clean_track_changes`` off, or
    #: comments retained).
    anonymize_revision_authors: bool = True

    # Media (metadata inventory v2, phase P3)
    #: Replace an image Marcut recognized but could not parse with a
    #: ``[REDACTED IMAGE]`` run: the part, its relationship and its
    #: ``Override`` are removed. Off in every preset -- a fail-closed parser
    #: leaves such an image untouched by default, which keeps the document
    #: intact at the cost of shipping that one image's metadata.
    replace_unparseable_media: bool = False

    # Embedded objects (metadata inventory v2, phase P4)
    #: Scrub *inside* a retained embedded object: the OLE property sets,
    #: packaged-file paths and user type of a Compound File, an embedded
    #: PDF's /Info dictionary and XMP packets, and a nested Office package
    #: (a .docx/.xlsx/.pptx embedded whole), which is re-entered and run
    #: through the same probe registry as the outer document. On in
    #: ``maximum`` and ``balanced``: an embedded object that stays in the
    #: document carries its own author, company and file paths, and
    #: ``clean_ole_objects`` -- which removes the object outright -- is the
    #: only thing that has ever addressed them.
    scrub_nested_packages: bool = True

    # Story parts (metadata inventory v2, phase P5)
    #: Remove Word's own automatic bookmarks -- ``_GoBack`` (where the
    #: cursor was when the document was last saved), ``_Hlk*`` (left behind
    #: by an autoformatted hyperlink) and any ``_Toc*`` no field or
    #: hyperlink in the package still points at. A user-named bookmark is
    #: never touched, and a referenced ``_Toc*`` is kept so the table of
    #: contents keeps working.
    clean_bookmarks_auto: bool = True
    #: Replace field codes that name a user, template, path or external
    #: source (FILENAME, AUTHOR, USERNAME, INCLUDETEXT, LINK, DDE, ...) with
    #: a plain run. The cached text survives only when it is not itself a
    #: path or an identity.
    clean_identity_fields: bool = True
    #: Empty the cached result of a DATE/SAVEDATE/EDITTIME/REVNUM/NUM* field
    #: and mark it dirty so Word recomputes it. Off in ``balanced``: the
    #: cache is visible document text, and blanking it until the reader
    #: refreshes is a visible change to the page.
    clean_field_caches: bool = True
    #: Drop the named editor from every ``w:permStart`` editing range and
    #: reopen the range to "everyone": the range survives, the account name
    #: (often a domain email address) does not.
    clean_editor_permissions: bool = True
    #: Renumber ``w14:paraId``/``w14:textId`` sequentially when comments are
    #: retained (``commentsExtended.xml`` joins to them), or remove them
    #: outright when they are not. Either way the cross-copy correlation
    #: they provide is gone.
    clean_para_ids: bool = True
    #: Blank the original filename a picture carries (``pic:cNvPr @name``,
    #: ``wp:docPr @name``, ``v:imagedata @o:title``) and drop an external
    #: image link (``a:blip @r:link``).
    clean_original_filenames: bool = True
    #: Remove what a paste left behind: ``webSettings.xml``'s HTML ``w:divs``
    #: tree, inline ``w:smartTag``/``w:customXml`` wrappers (the runs are
    #: kept), a content control's alias/tag/id when it is not data-bound,
    #: and a web video's embedded ``<iframe>`` HTML.
    clean_hidden_paste_provenance: bool = True
    #: Remove ``w:altChunk`` imported content -- the element, the
    #: ``afchunk`` part, its relationship and its content-type override.
    #: Off in ``balanced``: this deletes text the reader can see, which no
    #: other metadata setting does. Off, the content is reported as a leak
    #: the redaction never scanned.
    clean_alt_chunks: bool = True
    #: Remove ``w:subDoc`` master-document links -- the element, its
    #: ``subDocument`` relationship (External or internal) and, when the
    #: target is a part inside the package that nothing else references,
    #: the part. Off in ``balanced`` (owner decision, 2026-09-22): the master
    #: stops showing that chapter in Word, which is reader-visible content,
    #: and ``clean_external_links`` already sanitizes an External address.
    clean_sub_documents: bool = True

    # Package parts (metadata inventory v2, phase P6)
    #: The Dublin Core properties beyond creator/title/subject that
    #: ``docProps/core.xml`` may carry -- ``dc:rights``, ``dc:publisher``,
    #: ``dc:type``, ``dc:format``, ``dc:source``, ``dc:relation``,
    #: ``dc:coverage``, ``dcterms:issued``/``available``/``valid`` and
    #: ``cp:contentType``. A document-management system writes the firm,
    #: the record class and the retention dates here.
    clean_dublin_core_extended: bool = True
    #: The editing state ``word/settings.xml`` and ``word/webSettings.xml``
    #: carry about the machine the document was last open on: the view and
    #: zoom, the revision view, the active writing style and proofing
    #: locale, the ``o:idmap`` shape-id allocation, schema libraries and
    #: smart-tag types, the style-pane filter, the document type and
    #: whether track changes was on. Also drops
    #: ``w:lastRenderedPageBreak`` (where the authoring machine's printer
    #: and fonts broke the page). It neither sets nor removes
    #: ``w:removePersonalInformation``/``w:removeDateAndTime``: setting
    #: them would make Word destroy the redaction's own track-changes
    #: audit trail on the reviewer's next save, and removing one the
    #: author set would turn their own protection off (Q3). Off in
    #: ``balanced``: the view and zoom are how the document opens for the
    #: reader.
    clean_editor_state: bool = True
    #: The style table's fingerprint rather than its names: ``w:latentStyles``
    #: (Word's own per-version latent-style table), the ``w:rsid`` on each
    #: style definition, the ``w:personal``/``personalCompose``/``personalReply``
    #: mail styles, ``word/stylesWithEffects.xml``, and custom styles no
    #: story part references. A referenced or default style is never
    #: removed. Off in ``balanced``: pruning a style table is a formatting
    #: change.
    clean_style_fingerprint: bool = True
    #: The font table's fingerprint: ``w:sig`` (the Unicode/codepage
    #: signature Word copied from the installed font file), ``w:panose1``,
    #: and ``w:font`` entries nothing in the document references -- the
    #: list of fonts *installed on the authoring machine*. Embedded font
    #: parts stay with ``clean_embedded_fonts``. Off in ``balanced``.
    clean_font_fingerprint: bool = True
    #: The theme part's identity: the ``a:theme``/``a:clrScheme``/
    #: ``a:fontScheme``/``a:fmtScheme`` ``@name`` values, ``thm15:themeFamily``
    #: (which names the firm template a theme came from), the theme's
    #: ``a:extLst`` and any custom colour names. The names are replaced
    #: with Word's own defaults rather than removed, because a theme with
    #: no name is not a theme Word will load.
    clean_theme_identity: bool = True
    #: ``w:nsid`` and ``w:tmpl`` on every ``w:abstractNum`` in
    #: ``word/numbering.xml``. Word generates an nsid once per list and
    #: copies it wherever the list is pasted, so a shared nsid ties two
    #: documents to one original; they are renumbered to deterministic
    #: sequential values rather than removed, because Word uses them to
    #: join restarts. ``w:numIdMacAtCleanup`` goes outright.
    clean_numbering_ids: bool = True
    #: ``word/people.xml`` -- the comment/revision author roster, whose
    #: ``w15:presenceInfo`` carries an Azure AD ``w15:userId``, a real
    #: cross-tenant identity rather than a display name. Removed outright
    #: when no comment and no tracked change survives the scrub; otherwise
    #: the ``presenceInfo`` goes and the author names are anonymized in
    #: step with ``anonymize_revision_authors``.
    clean_people_identities: bool = True
    #: A chart's *source*, as opposed to its labels: the ``c:f`` formulas
    #: naming the worksheet and range each series came from,
    #: ``c:externalData`` (the link to the cached workbook part) and
    #: ``c:userShapes`` external references. ``c:numCache`` is deliberately
    #: kept so the chart still renders. Off in ``balanced``.
    clean_chart_caches: bool = True
    #: Office add-in state: ``word/webextensions/*`` (the store id, add-in
    #: version and whatever ``we:property`` payload the add-in wrote),
    #: ``word/webextensions/taskpanes.xml``, and the
    #: ``word/intelligence*.xml`` / ``word/documentTasks*.xml`` parts that
    #: record Editor suggestions and assigned tasks, with their
    #: relationships and ``Override`` entries.
    clean_web_extensions: bool = True
    #: ``docMetadata/LabelInfo.xml`` and the ``MSIP_Label_*`` custom
    #: properties: a Microsoft Information Protection sensitivity label,
    #: which names the tenant, the labelling account and the moment the
    #: label was applied. **Off in every preset** and opt-in through
    #: ``--clean-sensitivity-labels`` (R4): removing a label strips the
    #: document's own classification, which downstream DLP may be
    #: enforcing, so it is a policy decision rather than a privacy
    #: default. While it is off, ``clean_custom_properties`` preserves the
    #: ``MSIP_Label_*`` properties instead of deleting the part, and the
    #: run warns ``SENSITIVITY_LABEL_RETAINED``.
    clean_sensitivity_labels: bool = False

    @classmethod
    def from_preset(cls, preset: str) -> "MetadataCleaningSettings":
        normalized = (preset or "").strip().lower()
        settings = cls()
        if normalized == "maximum":
            settings.clean_created_date = True
            settings.clean_modified_date = True
            # Deliberately *not* clean_sensitivity_labels: removing a
            # Microsoft Information Protection label is a policy decision
            # the operator has to make, so it stays opt-in even at maximum
            # (R4, docs/plans/2026-09-10-metadata-inventory-v2.md).
            return settings
        if normalized == "balanced":
            settings.clean_statistics = False
            settings.clean_created_date = False
            settings.clean_modified_date = False
            settings.clean_hyperlinks_changed = False
            settings.clean_embedded_fonts = False
            settings.clean_style_names = False
            settings.clean_chart_labels = False
            settings.clean_form_defaults = False
            settings.clean_language_settings = False
            settings.clean_hyperlink_urls = False
            settings.clean_language = False
            settings.clean_glossary = False
            settings.clean_scale_crop = False
            settings.clean_spell_grammar_state = False
            settings.clean_document_variables = False
            settings.clean_mail_merge = False
            settings.clean_headers_footers = False
            settings.clean_watermarks = False
            settings.clean_ink_annotations = False
            settings.clean_custom_xml_parts = False
            settings.clean_nonstandard_xml = False
            settings.clean_microsoft_extension_xml = False
            settings.clean_unknown_relationships = False
            settings.clean_orphaned_parts = False
            settings.clean_alternate_content = False
            settings.clean_field_caches = False
            settings.clean_alt_chunks = False
            settings.clean_sub_documents = False
            settings.clean_editor_state = False
            settings.clean_style_fingerprint = False
            settings.clean_font_fingerprint = False
            settings.clean_chart_caches = False
            settings.clean_review_comments_visible = False
            settings.clean_review_comments_hidden = True
            settings.clean_track_changes = False
            return settings
        if normalized == "none":
            for f in fields(settings):
                setattr(settings, f.name, False)
            return settings
        return settings

    @classmethod
    def _field_lookup(cls) -> Dict[str, str]:
        return {
            _normalize_metadata_field_key(f.name): f.name
            for f in fields(cls)
        }

    def apply_mapping(self, values: Dict[str, Any]) -> None:
        lookup = self._field_lookup()
        for key, value in values.items():
            field_name = lookup.get(_normalize_metadata_field_key(str(key)))
            if not field_name:
                continue
            if isinstance(value, bool):
                setattr(self, field_name, value)
                continue
            if isinstance(value, (int, float)):
                setattr(self, field_name, bool(value))
                continue
            if isinstance(value, str):
                normalized = value.strip().lower()
                if normalized in {"1", "true", "yes", "on"}:
                    setattr(self, field_name, True)
                elif normalized in {"0", "false", "no", "off"}:
                    setattr(self, field_name, False)

    @classmethod
    def from_cli_args(
        cls,
        args: List[str],
        base: Optional["MetadataCleaningSettings"] = None
    ) -> "MetadataCleaningSettings":
        """Apply CLI metadata overrides to an optional base settings object."""
        settings = copy.deepcopy(base) if base is not None else cls()
        if "--no-clean-review-comments" in args:
            settings.clean_review_comments_visible = False
            settings.clean_review_comments_hidden = False
        if "--clean-review-comments" in args:
            settings.clean_review_comments_visible = True
            settings.clean_review_comments_hidden = True
        for arg in args:
            if arg in CLI_ARG_MAP:
                setattr(settings, CLI_ARG_MAP[arg], False)
            elif arg in CLI_CLEAN_ARG_MAP:
                setattr(settings, CLI_CLEAN_ARG_MAP[arg], True)
            elif arg not in _KNOWN_METADATA_ARG_SENTINELS:
                _emit_settings_diagnostic(
                    f"Unrecognised MARCUT_METADATA_ARGS argument {arg!r}; ignoring it.",
                    stacklevel=2,
                )
        return settings

    @classmethod
    def from_environment(cls, args: Optional[List[str]] = None) -> "MetadataCleaningSettings":
        """Resolve metadata settings from preset, full-settings JSON, then CLI args."""
        parsed_args = args or []
        preset = os.environ.get("MARCUT_METADATA_PRESET", "")
        settings = cls.from_preset(preset)

        raw_json = os.environ.get("MARCUT_METADATA_SETTINGS_JSON", "").strip()
        if raw_json:
            payload = _decode_metadata_settings_json(raw_json)
            if payload is not None:
                settings.apply_mapping(payload)

        return cls.from_cli_args(parsed_args, base=settings)

    def to_cli_args(self) -> List[str]:
        """Generate CLI arguments that disable any settings set to False."""
        args: List[str] = []
        if all(not getattr(self, f.name) for f in fields(self)):
            args.append("--preset-none")
        for field_name, flag in FIELD_TO_CLI.items():
            if hasattr(self, field_name) and not getattr(self, field_name):
                args.append(flag)
        return args
