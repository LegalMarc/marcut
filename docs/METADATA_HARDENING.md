# Metadata Hardening Implementation Guide

> **Status:** current as of phase P8 (2026-09-20). The probe table below is
> generated from the registry; the prose around it is not.

## Overview

Marcut inspects and scrubs document metadata through a single **probe
registry**. One probe owns one surface -- what it is, how to find it, what
it reveals, and what removing it costs -- and answers both questions about
it: *what does this document carry* (inspect) and *what did the scrub do to
it* (apply). There is no second inventory anywhere, and
`registry.assert_parity()` fails the build if one appears: every
`MetadataCleaningSettings` field must be claimed by a probe, every probe
with a setting must have scrub code or a delegate that provably references
that setting, and every probe's glossary key must exist in the report.

The scrub report's groups and the JSON metadata inventory are both derived
from the same probe pass (`marcut/legacy_report.py`,
`docx_pkg/inventory.py`).

## Architecture

```
  input.docx
      |
      v
  [ accept revisions ]            docx_revisions.py      (clean_track_changes)
      |
      v
  [ object graph ]                docx_pkg/hardening.py  (harden_document,
      |                                                    scrub_metadata)
      |   the ten delegated surfaces that need the redaction index or the
      |   live relationship collection: hidden text, invisible objects,
      |   data bindings, watermarks, ink, comment visibility and state,
      |   hyperlink relationships, VBA/glossary relationship removal --
      |   plus the in-document half of four settings whose part-level half
      |   is a stream probe: the MERGEFIELD conversion (clean_mail_merge),
      |   header/footer removal (clean_headers_footers), story rsid
      |   attributes (clean_rsids) and the OLE/ActiveX placeholder
      v
  [ save ]                        docx_pkg/document.py   (DocxMap.save)
      |
      v
  [ plan phase ]                  docx_pkg/probes/plan_scan.py
      |   ONE pass over the package's XML parts, bounded per part by
      |   MAX_PLAN_SCAN_BYTES, answering every question the stream phase
      |   needs up front: which bookmarks, styles and fonts anything still
      |   references, which comment ids survive (per story scope), which
      |   parts are removed outright, which relationships go with them
      v
  [ stream phase ]                docx_pkg/zip_postprocess.py
      |   one ZIP entry at a time through a PartEditor -- parsed once,
      |   serialized once, handed to every probe that claims it. Peak
      |   memory is one part, not one document.
      v
  [ finalize ]                    docx_pkg/opc/finalize.py
      |   restore-or-normalize; ALWAYS runs, including a bare save() and
      |   the `none` preset, so the redaction wall clock never ships
      |   (ADR 0002)
      v
  [ validate ]                    docx_pkg/opc/validate.py
      |   fail-closed against the INPUT's baseline: only a *new* error
      |   discards the output (MARCUT_PACKAGE_VALIDATION=warn to downgrade)
      v
  [ inventory ]                   docx_pkg/inventory.py
      |   one more probe pass over input and output, paired by probe id and
      |   locator, plus identities / timeline / locations / fingerprint /
      |   sessions / package diff / content leakage / correlation ids
      v
  [ residual scan ]               docx_pkg/residuals.py
          the check that trusts none of the above: greps the OUTPUT for the
          identity tokens the INPUT revealed
```

Supporting layers:

- **`docx_pkg/opc/`** -- the read-only OPC package layer (`zipfile` + `lxml`,
  no `python-docx`, no cached media bytes): part-name normalization,
  relationship types and graph, `r:`-reference iteration, streamed sha256,
  a bounded XML cache, package diff, finalize and validate.
- **`docx_pkg/binary/`** -- dependency-free, fail-closed parsers for the
  binary parts a DOCX embeds (JPEG, PNG, GIF, TIFF/WDP, WebP, ICC, SVG,
  EMF/WMF, CFB, PDF). Any parse, CRC, bounds or inflate failure returns the
  input untouched with a reason (ADR 0003).
- **`docx_pkg/probes/`** -- the registry itself, one module per surface
  family.
- **`docx_pkg/fields.py`** -- the shared Word field-code parser both field
  shapes and nesting go through.

See `docs/adr/0001-metadata-probe-registry.md` for why the registry exists
and `docs/design/metadata_inventory_v2.md` for the phase-by-phase record.

## Probe Registry

One row per probe. `M`/`B`/`N` are the `maximum`, `balanced` and `none`
presets; `part` means a probe governed by several settings of which only
some are on in that preset.

<!-- probe-table:begin -->
| Probe | Surface | Category | Severity | Setting(s) | M | B | N | Scope | Parts |
|---|---|---|---|---|:-:|:-:|:-:|---|---|
| `charts.caches` | word/charts/*.xml c:f formulas, c:externalData and c:userShapes links | content_leakage | medium | `clean_chart_caches` | ON | off | off | `zip_stream` | `word/charts/` |
| `charts.chartex` | word/charts/chartEx*.xml source metadata | content_leakage | low | `clean_chart_caches` | ON | off | off | `zip_stream` | `word/charts/` |
| `comments.extensible` | word/commentsExtensible.xml UTC comment timestamps | timestamps | medium | `clean_review_comments_hidden` | ON | ON | off | `zip_stream` | `word/commentsExtensible.xml` |
| `comments.markers` | w:commentReference/w:commentRangeStart/w:commentRangeEnd markers | identity | low | `clean_review_comments_visible`, `clean_review_comments_hidden` | ON | part | off | `zip_stream` | `word/document.xml` |
| `comments.people` | word/people.xml authors and their directory identities | identity | critical | `clean_people_identities` | ON | ON | off | `zip_stream` | `word/people.xml` |
| `container.activex` | word/activeX/*, word/controls/* | container | medium | `clean_activex` | ON | ON | off | `package_plan` | `word/activex/`, `word/controls/` |
| `container.comments_state` | commentsExtended/commentsIds resolved-comment state | identity | medium | `clean_review_comments_hidden` | ON | ON | off | `object_graph` | `word/commentsExtended.xml` |
| `container.comments_visible` | word/comments.xml comment bodies | identity | high | `clean_review_comments_visible` | ON | off | off | `object_graph` | `word/comments.xml` |
| `container.custom_xml_parts` | customXml/* | correlation_ids | medium | `clean_custom_xml_parts` | ON | off | off | `package_plan` | `customxml/` |
| `container.embedded_fonts` | word/fonts/* | software_device | low | `clean_embedded_fonts` | ON | off | off | `package_plan` | `word/fonts/` |
| `container.embedded_identifiers` | glossary docPart guids and custom-XML schema URIs | correlation_ids | medium | -- | -- | -- | -- | `report_only` | -- |
| `container.embeddings` | word/embeddings/* | content_leakage | high | `clean_ole_objects` | ON | ON | off | `package_plan` | `word/embeddings/` |
| `container.encryption` | Package encryption (EncryptionInfo / EncryptedPackage, ZIP encryption flags) | container | high | -- | -- | -- | -- | `report_only` | `EncryptionInfo`, `EncryptedPackage` |
| `container.external.file_paths` | External relationship targets that are file paths | locations_paths | high | `clean_external_links` | ON | ON | off | `zip_stream` | `*.rels` |
| `container.external.internal_urls` | External targets on internal/private hosts | locations_paths | high | `clean_internal_urls` | ON | ON | off | `zip_stream` | `*.rels` |
| `container.external.ole_sources` | External OLE object sources | locations_paths | high | `clean_ole_sources` | ON | ON | off | `zip_stream` | `*.rels` |
| `container.external.unc` | External UNC targets | locations_paths | high | `clean_unc_paths` | ON | ON | off | `zip_stream` | `*.rels` |
| `container.external.user_paths` | External targets naming a user home directory | locations_paths | critical | `clean_user_paths` | ON | ON | off | `zip_stream` | `*.rels` |
| `container.glossary` | word/glossary/* | content_leakage | medium | `clean_glossary` | ON | off | off | `package_plan` | `word/glossary/` |
| `container.headers_footers` | word/header*, word/footer* and their w:sectPr references | content_leakage | medium | `clean_headers_footers` | ON | off | off | `package_plan` | `word/header`, `word/footer`, `word/glossary/header`, `word/glossary/footer` |
| `container.hyperlink_rels` | Hyperlink relationship targets | locations_paths | medium | `clean_hyperlink_urls` | ON | off | off | `object_graph` | `*.rels` |
| `container.ink` | Ink annotation parts and relationships | identity | medium | `clean_ink_annotations` | ON | off | off | `package_plan` | `word/ink` |
| `container.orphaned_parts` | Parts no relationship references | container | low | `clean_orphaned_parts` | ON | off | off | `package_plan` | -- |
| `container.printer_settings` | word/printerSettings/* | software_device | medium | `clean_printer_settings` | ON | ON | off | `package_plan` | `word/printersettings` |
| `container.sensitivity_labels` | docMetadata/LabelInfo.xml and MSIP_Label_* custom properties | identity | high | `clean_sensitivity_labels` | off | off | off | `zip_stream` | `docmetadata/`, `docProps/custom.xml` |
| `container.signatures` | _xmlsignatures/* | identity | high | `clean_digital_signatures` | ON | ON | off | `package_plan` | `_xmlsignatures/` |
| `container.thumbnail` | docProps/thumbnail* | content_leakage | high | `clean_thumbnail` | ON | ON | off | `package_plan` | `docprops/thumbnail` |
| `container.unknown_relationships` | Relationships with non-standard types | container | medium | `clean_unknown_relationships` | ON | off | off | `zip_stream` | `*.rels` |
| `container.vba` | word/vbaProject.bin | container | high | `clean_vba_macros` | ON | ON | off | `package_plan` | `word/vbaproject` |
| `container.versions` | word/versions* | timestamps | high | `clean_document_versions` | ON | ON | off | `package_plan` | `word/versions` |
| `container.zip_entry_metadata` | ZIP entry metadata (timestamps, creator OS, order) | container | medium | `normalize_container` | ON | ON | off | `package_plan` | `(zip central directory)` |
| `docprops.app.app_version` | docProps/app.xml AppVersion | software_device | low | `clean_app_version` | ON | ON | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.application` | docProps/app.xml Application | software_device | medium | `clean_application` | ON | ON | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.company` | docProps/app.xml Company | organization | high | `clean_company` | ON | ON | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.doc_security` | docProps/app.xml DocSecurity | container | low | `clean_doc_security` | ON | ON | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.hyperlink_base` | docProps/app.xml HyperlinkBase | locations_paths | high | `clean_hyperlink_base` | ON | ON | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.hyperlinks_changed` | docProps/app.xml HyperlinksChanged | software_device | info | `clean_hyperlinks_changed` | ON | off | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.links_up_to_date` | docProps/app.xml LinksUpToDate | software_device | info | `clean_links_up_to_date` | ON | ON | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.manager` | docProps/app.xml Manager | identity | high | `clean_manager` | ON | ON | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.scale_crop` | docProps/app.xml ScaleCrop | software_device | info | `clean_scale_crop` | ON | off | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.shared_doc` | docProps/app.xml SharedDoc | software_device | info | `clean_shared_doc` | ON | ON | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.statistics` | docProps/app.xml document statistics | content_leakage | low | `clean_statistics` | ON | off | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.template` | docProps/app.xml Template | locations_paths | high | `clean_template` | ON | ON | off | `zip_stream` | `docProps/app.xml` |
| `docprops.app.total_time` | docProps/app.xml TotalTime | timestamps | low | `clean_total_editing_time` | ON | ON | off | `zip_stream` | `docProps/app.xml` |
| `docprops.core.category` | docProps/core.xml cp:category | content_leakage | low | `clean_category` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.content_status` | docProps/core.xml cp:contentStatus | content_leakage | low | `clean_content_status` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.created` | docProps/core.xml dcterms:created | timestamps | high | `clean_created_date` | ON | off | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.creator` | docProps/core.xml dc:creator | identity | critical | `clean_author` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.description` | docProps/core.xml dc:description | content_leakage | medium | `clean_comments` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.dublin_core_extended` | docProps/core.xml dc:rights/publisher/type/source/relation and dcterms dates | organization | medium | `clean_dublin_core_extended` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.identifier` | docProps/core.xml dc:identifier | correlation_ids | medium | `clean_identifier` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.keywords` | docProps/core.xml cp:keywords | content_leakage | medium | `clean_keywords` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.language` | docProps/core.xml dc:language | software_device | low | `clean_language` | ON | off | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.last_modified_by` | docProps/core.xml cp:lastModifiedBy | identity | critical | `clean_last_modified_by` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.last_printed` | docProps/core.xml cp:lastPrinted | timestamps | medium | `clean_last_printed` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.modified` | docProps/core.xml dcterms:modified | timestamps | high | `clean_modified_date` | ON | off | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.revision` | docProps/core.xml cp:revision | software_device | low | `clean_revision_number` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.subject` | docProps/core.xml dc:subject | content_leakage | medium | `clean_subject` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.title` | docProps/core.xml dc:title | content_leakage | medium | `clean_title` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.core.version` | docProps/core.xml cp:version | software_device | low | `clean_version` | ON | ON | off | `zip_stream` | `docProps/core.xml` |
| `docprops.custom` | docProps/custom.xml and customXml/ data store | correlation_ids | medium | `clean_custom_properties` | ON | ON | off | `package_plan` | `docProps/custom.xml`, `customXml/` |
| `docprops.custom.label_retention` | docProps/custom.xml MSIP label properties kept through a custom-property scrub | container | info | -- | -- | -- | -- | `zip_stream` | `docProps/custom.xml` |
| `docprops.custom.typed` | docProps/custom.xml recognized typed property families | correlation_ids | medium | `clean_custom_properties` | ON | ON | off | `report_only` | `docProps/custom.xml` |
| `embeddings.objects` | Embedded objects: OLE property sets, packaged-file paths, nested Office packages and embedded PDFs | identity | high | `scrub_nested_packages` | ON | ON | off | `zip_stream` | `word/embeddings/`, `word/charts/` |
| `legacy.zip_rewrite` | Legacy raw-ZIP rewrite pass | container | info | `clean_review_comments_visible`, `clean_review_comments_hidden`, `clean_thumbnail`, `clean_custom_properties`, `clean_custom_xml_parts`, `clean_ole_objects`, `clean_activex`, `clean_embedded_fonts`, `clean_headers_footers`, `clean_document_versions`, `clean_ink_annotations`, `clean_orphaned_parts`, `clean_digital_signatures`, `clean_printer_settings`, `clean_unknown_relationships`, `clean_ole_sources`, `clean_unc_paths`, `clean_user_paths`, `clean_internal_urls`, `clean_external_links`, `clean_style_names`, `clean_language_settings`, `clean_chart_labels`, `clean_form_defaults`, `clean_nonstandard_xml`, `clean_microsoft_extension_xml`, `clean_alternate_content` | ON | part | off | `zip_stream` | -- |
| `media.image_metadata` | Embedded image metadata (Exif, XMP, IPTC, ICC, comments, GPS) | software_device | high | `clean_image_exif`, `replace_unparseable_media` | part | part | off | `zip_stream` | `word/media/`, `word/embeddings/`, `word/charts/media/`, `docProps/thumbnail` |
| `numbering.ids` | word/numbering.xml w:nsid, w:tmpl and w:numIdMacAtCleanup | correlation_ids | medium | `clean_numbering_ids` | ON | ON | off | `zip_stream` | `word/numbering.xml` |
| `revisions.authorship` | Tracked-change and comment author, initials, date and durable id | identity | high | `anonymize_revision_authors` | ON | ON | off | `zip_stream` | `word/document.xml`, `word/comments*.xml` |
| `sessions.rsid_map` | rsid editing sessions | correlation_ids | high | `clean_rsids` | ON | ON | off | `report_only` | `word/settings.xml` |
| `settings.doc_id` | w:settings/w14:docId | correlation_ids | high | `clean_document_guid` | ON | ON | off | `zip_stream` | `word/settings.xml` |
| `settings.doc_id_deep` | w15:docId and customXml/itemProps*.xml ds:itemID | correlation_ids | high | `clean_document_guid` | ON | ON | off | `zip_stream` | `word/settings.xml`, `customXml/itemProps` |
| `settings.doc_vars` | w:settings/w:docVars | content_leakage | medium | `clean_document_variables` | ON | off | off | `zip_stream` | `word/settings.xml` |
| `settings.document_protection` | word/settings.xml w:documentProtection and w:writeProtection | software_device | medium | `clean_doc_security` | ON | ON | off | `zip_stream` | `word/settings.xml` |
| `settings.editor_state` | word/settings.xml and webSettings.xml editing/view state | software_device | medium | `clean_editor_state` | ON | off | off | `zip_stream` | `word/settings.xml`, `word/webSettings.xml` |
| `settings.fast_save` | w:settings fast-save flags | container | low | `clean_fast_save_data` | ON | ON | off | `zip_stream` | `word/settings.xml` |
| `settings.mail_merge` | w:settings/w:mailMerge | locations_paths | high | `clean_mail_merge` | ON | off | off | `zip_stream` | `word/settings.xml` |
| `settings.proof_state` | w:settings/w:proofState | software_device | info | `clean_spell_grammar_state` | ON | off | off | `zip_stream` | `word/settings.xml` |
| `settings.rsids` | w:settings/w:rsids | correlation_ids | high | `clean_rsids` | ON | ON | off | `zip_stream` | `word/settings.xml` |
| `story.alt_chunks` | Imported content parts (w:altChunk / afchunk.mht) | content_leakage | high | `clean_alt_chunks` | ON | off | off | `zip_stream` | `word/document.xml`, `word/afchunk*.mht` |
| `story.alt_text` | Drawing alt text and names | content_leakage | medium | `clean_alt_text` | ON | ON | off | `zip_stream` | `word/document.xml` |
| `story.alternate_content` | mc:AlternateContent blocks (resolved to Fallback, else to Choice) | container | low | `clean_alternate_content` | ON | off | off | `object_graph` | `word/document.xml` |
| `story.bookmarks_auto` | Word's automatic bookmarks (_GoBack, _Hlk*, unreferenced _Toc*) | correlation_ids | low | `clean_bookmarks_auto` | ON | ON | off | `zip_stream` | `word/document.xml`, `word/header*.xml`, `word/footer*.xml` |
| `story.bookmarks_user` | User-named bookmarks | correlation_ids | info | -- | -- | -- | -- | `report_only` | `word/document.xml` |
| `story.data_bindings` | Content-control data bindings | correlation_ids | medium | `clean_data_bindings` | ON | ON | off | `object_graph` | `word/document.xml` |
| `story.editor_permissions` | Editing-permission ranges and the editors they name | identity | high | `clean_editor_permissions` | ON | ON | off | `zip_stream` | `word/document.xml` |
| `story.field_caches` | Cached results of date, time, count and revision fields | timestamps | medium | `clean_field_caches` | ON | off | off | `zip_stream` | `word/document.xml`, `word/header*.xml`, `word/footer*.xml` |
| `story.form_defaults` | Form-field default/result values | content_leakage | low | `clean_form_defaults` | ON | off | off | `zip_stream` | `word/document.xml` |
| `story.hidden_text` | Runs marked hidden | content_leakage | high | `clean_hidden_text` | ON | ON | off | `object_graph` | `word/document.xml` |
| `story.hyperlinks` | w:hyperlink anchors, tooltips and document locations | locations_paths | low | `clean_hyperlink_urls` | ON | off | off | `zip_stream` | `word/document.xml` |
| `story.identity_fields` | Field codes naming a user, template, path or external source | identity | high | `clean_identity_fields` | ON | ON | off | `zip_stream` | `word/document.xml`, `word/header*.xml`, `word/footer*.xml` |
| `story.ink_elements` | Inline ink elements | identity | medium | `clean_ink_annotations` | ON | off | off | `object_graph` | `word/document.xml` |
| `story.invisible_objects` | Shapes hidden by style | content_leakage | medium | `clean_invisible_objects` | ON | ON | off | `object_graph` | `word/document.xml` |
| `story.language_settings` | Run/paragraph language tags | software_device | low | `clean_language_settings` | ON | off | off | `zip_stream` | `word/document.xml` |
| `story.microsoft_namespaces` | Elements in Microsoft extension namespaces | software_device | low | `clean_microsoft_extension_xml` | ON | off | off | `zip_stream` | -- |
| `story.nonstandard_namespaces` | Elements in namespaces outside the OOXML core | container | low | `clean_nonstandard_xml` | ON | off | off | `zip_stream` | -- |
| `story.original_filenames` | Original image filenames in drawing and VML names | content_leakage | medium | `clean_original_filenames` | ON | ON | off | `zip_stream` | `word/document.xml`, `word/header*.xml` |
| `story.para_ids` | Paragraph and text identifiers (w14:paraId / w14:textId) | correlation_ids | medium | `clean_para_ids` | ON | ON | off | `zip_stream` | `word/document.xml`, `word/commentsExtended.xml`, `word/commentsIds.xml` |
| `story.paste_provenance` | Paste provenance: HTML divs, smart tags, custom XML wrappers, content-control tags, web-video embeds | content_leakage | medium | `clean_hidden_paste_provenance` | ON | ON | off | `zip_stream` | `word/document.xml`, `word/webSettings.xml` |
| `story.proof_errors` | Spelling/grammar proofing marks in the text | software_device | low | `clean_spell_grammar_state` | ON | off | off | `zip_stream` | `word/document.xml` |
| `story.rendered_page_breaks` | Rendered page breaks from the authoring machine's layout | software_device | info | -- | -- | -- | -- | `report_only` | `word/document.xml` |
| `story.rsid_attributes` | Revision-session (rsid) attributes on story elements | correlation_ids | low | `clean_rsids` | ON | ON | off | `zip_stream` | `word/document.xml`, `word/header*.xml`, `word/footer*.xml`, `word/footnotes.xml`, `word/endnotes.xml`, `word/comments.xml`, `word/glossary/*.xml` |
| `story.smartart_text` | Text inside SmartArt diagrams | content_leakage | high | -- | -- | -- | -- | `report_only` | `word/diagrams/data1.xml` |
| `story.sub_documents` | Master-document sub-document links (w:subDoc) | locations_paths | medium | `clean_sub_documents` | ON | off | off | `zip_stream` | `word/document.xml`, `word/header*.xml`, `word/footer*.xml` |
| `story.track_changes` | Tracked revisions and their authors/dates | identity | critical | `clean_track_changes` | ON | off | off | `object_graph` | `word/document.xml` |
| `story.watermarks` | Watermark shapes | content_leakage | low | `clean_watermarks` | ON | off | off | `object_graph` | `word/document.xml` |
| `styles.chart_labels` | word/charts/*.xml cached label text | content_leakage | medium | `clean_chart_labels` | ON | off | off | `zip_stream` | `word/charts/` |
| `styles.custom_names` | word/styles.xml custom style ids and names | organization | medium | `clean_style_names` | ON | off | off | `zip_stream` | `word/styles.xml` |
| `styles.embedded_fonts` | word/fontTable.xml embedded-font references | software_device | low | `clean_embedded_fonts` | ON | off | off | `zip_stream` | `word/fontTable.xml` |
| `styles.fingerprint` | word/styles.xml latent styles, style rsids and unreferenced custom styles | software_device | medium | `clean_style_fingerprint` | ON | off | off | `zip_stream` | `word/styles.xml`, `word/glossary/styles.xml`, `word/stylesWithEffects.xml` |
| `styles.font_fingerprint` | word/fontTable.xml signatures, panose metrics and unreferenced fonts | software_device | medium | `clean_font_fingerprint` | ON | off | off | `zip_stream` | `word/fontTable.xml` |
| `styles.theme_identity` | word/theme/*.xml theme, scheme and theme-family names | organization | medium | `clean_theme_identity` | ON | ON | off | `zip_stream` | `word/theme/` |
| `webextensions.parts` | word/webextensions/*, word/documentTasks*, word/intelligence* | content_leakage | medium | `clean_web_extensions` | ON | ON | off | `package_plan` | `word/webextensions/`, `word/documenttasks`, `word/intelligence` |

112 probes covering 94 settings. **Generated** by `scripts/gen_metadata_inventory_doc.py`; edit the `ProbeSpec`, not this table.
<!-- probe-table:end -->

The per-setting prose below says what each surface *is* and what removing
it costs; the table above says where it lives and which preset touches it.

## Cleaning policy

This section is about the decisions the table above cannot express: the
policies that apply across surfaces, and the settings whose *effect* needs
a paragraph rather than a row.

(The fifteen "tier" tables that used to live here enumerated 104 numbered
"fixes" -- a taxonomy that stopped matching the code several phases ago and
could not be kept current by hand. The generated probe table above replaces
it: it is derived from the registry, so it cannot drift.)

### XML Namespace Policy

`clean_nonstandard_xml` ("Nuclear Option: Non-Standard XML Namespaces") and
`clean_microsoft_extension_xml` remove elements and attributes by the
namespace they are in. The allow-list they judge against is
`src/python/marcut/docx_pkg/opc/namespaces.py`, which is also what
`probes/story.py` reports as removable -- one definition, so the report
cannot promise a removal the scrub does not make, or stay silent about one
it does.

Three buckets, and every namespace falls in exactly one:

| Bucket | What is in it | Removed by |
|---|---|---|
| ECMA-376 | Part 1 markup (WordprocessingML, DrawingML including `pic:`/`c:`/`cdr:`/`dgm:`/`lc:`/`xdr:`, OMML `m:`, the package and `officeDocument` vocabularies, `mc:`), Part 4 transitional VML and the `urn:schemas-microsoft-com:office:*` urns, plus the foundation vocabularies a package embeds (XML, XML Schema, XLink, SVG, Dublin Core, XML-DSig) | Neither. This is document content. |
| Microsoft extension | Any `http://schemas.microsoft.com/office/...` namespace (`w14`, `w15`, `a14`, `wp14`, ...) and the `urn:schemas-microsoft-com:mac:*` urns, which are the Mac build's equivalents | `clean_microsoft_extension_xml` |
| Foreign | Everything else -- a third-party or bespoke vocabulary, which is the actual fingerprint | `clean_nonstandard_xml` |

This is a deny policy: content is dropped only when its namespace is
positively identified as a fingerprint, never merely because it was
missing from a list. One class of namespace served from a Microsoft host
is nonetheless *content*, and is listed in `MS_CONTENT_PREFIXES` as
ECMA-376 above: chartex (`cx:`, the whole body of a modern waterfall,
funnel, treemap, histogram or sunburst chart) and the chart-style
vocabularies. Classifying those as extensions reduced
`word/charts/chartEx*.xml` to an empty `cx:chartSpace` whenever
`clean_microsoft_extension_xml` was on -- the dataclass default and the
`maximum` preset. Fixed in P6. Before 2026-09-20 it was the reverse -- an allow-list
of ten namespaces, with everything else removed -- which destroyed every
picture, chart, SmartArt diagram, equation, VML textbox and watermark in a
document scrubbed with `clean_nonstandard_xml` on (the dataclass default,
and the `maximum` preset). See the CHANGELOG entry for 2026-09-20.

## Presets

### Maximum Privacy
Every setting on except `clean_sensitivity_labels` and
`replace_unparseable_media`, both of which stay off even here and are
opt-in: removing a Microsoft Information Protection label strips a
classification downstream DLP may be enforcing, and replacing an
unparseable image trades document fidelity for certainty. Both are the
user's call, not a privacy default. Use for documents requiring complete
metadata removal.

### Balanced (Recommended)
Cleans identifying metadata while preserving document formatting and functionality.

**Cleaned (ON):**
- Author, company, manager, last modified by
- Comments, keywords, subject, title
- Custom properties, document GUID, RSIDs
- Review comments (track changes themselves are preserved in `balanced`;
  `maximum` accepts them)
- Digital signatures, VBA macros
- Image metadata, all formats (Exif, XMP, IPTC, GPS, ICC identity)
- External paths, UNC paths, user paths

**Preserved (OFF):**
- Statistics (word/page counts)
- Created/modified dates
- Alt text (accessibility)
- Embedded fonts (appearance)
- Style names (formatting hierarchy)
- Chart labels (readability)
- Form defaults (functionality)
- Hyperlink URLs (navigation)
- Language settings (spell-check)
- Glossary (building blocks)
- Sub-document links (`w:subDoc`): the master keeps showing its chapters;
  an External address is still sanitized by the path rules, and `maximum`
  removes the link and any internal chapter part

### None
No metadata cleaning. Document preserved as-is. Note that the output
container is still finalized -- see the table below -- so a `none`-preset
save never stamps the redaction wall clock on its ZIP entries either; it
puts the *input's* entry metadata back instead.

### Container, Revisions & Media

Four settings do not clean a document *field*, so they sit outside the
tiers above.

| Setting | Maximum | Balanced | None | Effect | CLI |
|---|---|---|---|---|---|
| `normalize_container` | ON | ON | OFF | Rewrites the output package into one canonical shape: fixed entry order, 1980-01-01 timestamps, `create_system` 0, no ZIP extra fields or comments (one exception: a nested package written back into a Compound File's fixed-length `Package` stream keeps an end-of-central-directory comment, which is the padding that makes it fit -- see the D3 note in `docs/design/metadata_inventory_v2.md`), sorted and pruned `[Content_Types].xml`, XML re-serialized behind Word's declaration, `[trash]`/`__MACOSX`/directory entries dropped, case-variant part names renamed to the spelling their own relationship uses. Off restores the input's per-entry ZIP metadata instead. Either way the redaction wall clock never reaches the file -- the 1980-01-01 ZIP-entry sentinel is user-visible: it is also the date Word's own review pane shows for Marcut's own track-changes revisions (the redaction's `w:ins`/`w:del` timestamps), while the revision's `w:author` is kept as Marcut wrote it (unaffected by `anonymize_revision_authors`, which only touches *retained pre-existing* revisions), so redlines stay attributable even though the date reads as 1 January 1980. See `docs/adr/0002-deterministic-container-normalization.md`. | `--no-normalize-container` / `--normalize-container` |
| `scrub_nested_packages` | ON | ON | OFF | Cleans *inside* an embedded object that stays in the document: an OLE Compound File's property sets (author, last author, company, manager, timestamps, application), its `Ole10Native` original and temporary file paths, its `CompObj` user type and -- for a storage whose `CompObj` was just blanked -- its CLSID, all overwritten in place at the same length (a CLSID is also reported as an `ole_clsid` correlation id, and a well-known class as software evidence); an embedded PDF's `/Info` dictionary and XMP packets, likewise; and a nested Office package (a `.docx`/`.xlsx`/`.pptx` stored as a part, or inside the Compound File's `Package` stream), which is re-entered and run through the same scrub and container normalizer as the outer document. Depth and size are bounded by `MARCUT_NESTED_PACKAGE_MAX_DEPTH` (2) and `MARCUT_NESTED_PACKAGE_MAX_BYTES` (32 MiB); each cap emits its own warning. Complements `clean_ole_objects`, which removes the object outright -- this one is about what an object you keep is carrying. See `docs/adr/0003-fail-closed-binary-parsers.md`. | `--no-scrub-nested-packages` / `--scrub-nested-packages` |
| `replace_unparseable_media` | OFF | OFF | OFF | An image in a recognized raster format that the fail-closed parser refused is removed along with its relationship and `Override`, and the `w:drawing`/`w:pict` that referenced it becomes a `[REDACTED IMAGE]` run. Off everywhere: it trades fidelity for certainty. See `docs/adr/0003-fail-closed-binary-parsers.md`. | `--no-replace-unparseable-media` / `--replace-unparseable-media` |
| `anonymize_revision_authors` | ON | ON | OFF | For tracked changes and comments that are *retained*: `w:author` becomes "Author", `w:initials` becomes "A", `w:date` and `w16cex:dateUtc` are removed, and `w16cid:durableId` is renumbered consistently across the whole comments family. Marcut's own redaction revisions keep their author so redlines stay attributable in Word's review pane. | `--no-anonymize-revision-authors` / `--anonymize-revision-authors` |

### Story Parts (phase P5)

Eight settings own surfaces that live inside the story parts -- the body,
headers, footers, footnotes, endnotes, comments and the glossary document.
Each is inspected and scrubbed by one probe in
`src/python/marcut/docx_pkg/probes/story.py`.

| Setting | Maximum | Balanced | None | Effect | CLI |
|---|---|---|---|---|---|
| `clean_bookmarks_auto` | ON | ON | OFF | Removes Word's own bookmarks: `_GoBack` (where the cursor sat at the last save), `_Hlk*` (left behind wherever a hyperlink was autoformatted) and any `_Toc*` that no hyperlink anchor or `REF`/`PAGEREF`/`NOTEREF` field anywhere in the package still points at. The matching `bookmarkEnd` goes with each start, so the package stays balanced; a referenced `_Toc` is kept and the run says so. Bookmarks a person named are reported, never removed -- their names leak matters and clients, but removing one would break every cross-reference pointing at it. | `--no-clean-bookmarks-auto` / `--clean-bookmarks-auto` |
| `clean_identity_fields` | ON | ON | OFF | Replaces a field code that names a person, a machine or a file -- `FILENAME`, `AUTHOR`, `USERNAME`, `USERINITIALS`, `USERADDRESS`, `LASTSAVEDBY`, `TEMPLATE`, `DOCPROPERTY`, `INCLUDEPICTURE`, `INCLUDETEXT`, `LINK`, `DDE`, `DDEAUTO`, `IMPORT`, `MACROBUTTON`, `GOTOBUTTON` -- with one plain run, code and cache both. The cached text survives only when it is not itself a path, an address or an identity, so `DOCPROPERTY Status` reading "Final" stays "Final" while `FILENAME \p` reading a local path becomes an empty run. | `--no-clean-identity-fields` / `--clean-identity-fields` |
| `clean_field_caches` | ON | **OFF** | OFF | Empties the cached result of a `DATE`, `TIME`, `SAVEDATE`, `PRINTDATE`, `CREATEDATE`, `EDITTIME`, `REVNUM`, `NUMCHARS`, `NUMWORDS` or `NUMPAGES` field and sets `w:dirty` so Word recomputes it on open. `TOC`, `REF`, `SEQ` and `PAGE` are left alone: their caches are the document's own structure. Off in balanced because a field cache is visible text on the page. | `--no-clean-field-caches` / `--clean-field-caches` |
| `clean_editor_permissions` | ON | ON | OFF | Drops `w:permStart/@w:ed` -- the account name, in a domain environment an email address, of whoever an editable range of a protected document is open to -- and sets `@w:edGrp` to `everyone`. The range itself is kept, so what the document permits does not change. | `--no-clean-editor-permissions` / `--clean-editor-permissions` |
| `clean_para_ids` | ON | ON | OFF | Handles `w14:paraId`/`w14:textId`, which Word assigns once and preserves across saves, so the same paragraph is recognizable in every copy descended from one original. With comments retained they are renumbered sequentially through one map shared by every part, which keeps `commentsExtended.xml`'s comment-to-paragraph join (`w15:paraId`/`w15:paraIdParent`) intact; with comments removed they go outright. | `--no-clean-para-ids` / `--clean-para-ids` |
| `clean_original_filenames` | ON | ON | OFF | Renames `pic:cNvPr/@name` and `wp:docPr/@name` to "Picture N", removes `v:imagedata/@o:title`, and removes `a:blip/@r:link`. A picture otherwise carries the file it came from ("Screenshot 2025-01-02 at 3.42 PM.png" dates a screenshot to the minute), and an `@r:link` image is not embedded at all: the document fetches it from that address every time it opens. | `--no-clean-original-filenames` / `--clean-original-filenames` |
| `clean_hidden_paste_provenance` | ON | ON | OFF | Removes what a paste left behind: `webSettings.xml`'s `w:divs` HTML tree, inline `w:smartTag` and `w:customXml` wrappers (unwrapped, so the runs stay), a content control's `w:alias`/`w:tag`/`w:id` when it is not data-bound, and a web video's embedded `<iframe>` HTML. A data-bound control is left to `clean_data_bindings`. | `--no-clean-hidden-paste-provenance` / `--clean-hidden-paste-provenance` |
| `clean_alt_chunks` | ON | **OFF** | OFF | Removes `w:altChunk` imported content -- the element, the `word/afchunk*` part, its relationship and its content-type `Override` -- and announces the removal with `CONTENT_REMOVED_ALTCHUNK`, because this deletes text a reader can see. An altChunk is an HTML/MHT/RTF file Word splices into the body on open, and Marcut's redaction never scanned a word of it. With the setting off the chunk is reported as content leakage with `ALTCHUNK_NOT_SCANNED` rather than passing silently. | `--no-clean-alt-chunks` / `--clean-alt-chunks` |
| `clean_sub_documents` | ON | **OFF** | OFF | Removes `w:subDoc` master-document links -- the element, its `subDocument` relationship whether External or internal, and an internal target part that nothing else references -- and announces it with `CONTENT_REMOVED_SUBDOC`, because the master no longer includes that file's content when opened. A `maximum` behaviour: `balanced` keeps the chapter visible and leaves the External address to the path rules. | `--no-clean-sub-documents` / `--clean-sub-documents` |

### Package Parts (phase P6)

Ten settings own surfaces that live outside the story parts -- the
property parts, `settings.xml`, the style/font/theme tables, numbering,
the comments family, charts and the add-in parts. Each is inspected and
scrubbed by one probe under `src/python/marcut/docx_pkg/probes/`.

| Setting | Maximum | Balanced | None | Effect | CLI |
|---|---|---|---|---|---|
| `clean_dublin_core_extended` | ON | ON | OFF | Removes the `docProps/core.xml` properties Word itself almost never writes: `dc:rights`, `dc:publisher`, `dc:type`, `dc:format`, `dc:source`, `dc:relation`, `dc:coverage`, `dcterms:issued`/`available`/`valid` and `cp:contentType`. A value in one is the fingerprint of the document-management system that wrote it, and those systems put the owning firm, the record class and the retention dates there; `dc:source` and `dc:relation` routinely carry a full matter path. | `--no-clean-dublin-core-extended` / `--clean-dublin-core-extended` |
| `clean_editor_state` | ON | **OFF** | OFF | Removes the editing state `word/settings.xml` and `word/webSettings.xml` carry about the machine the document was last open on -- `w:view`, `w:zoom`, `w:revisionView`, `w:activeWritingStyle`, `w:decimalSymbol`, `w:listSeparator`, `w:themeFontLang`, `w:shapeDefaults`/`w:hdrShapeDefaults` (the `o:idmap` shape-id allocation), `w:schemaLibrary`, `w:attachedSchema`, `w:smartTagType`, `w:stylePaneFormatFilter`, `w:trackRevisions`, `w:documentType`, `w:linkStyles`, `w15:chartTrackingRefBased`, `w:captions`, the webSettings encoding/target-screen/frameset, and every `w:lastRenderedPageBreak` (where the authoring machine's printer and fonts broke each page) -- and **leaves `w:removePersonalInformation`/`w:removeDateAndTime` exactly as it found them**, neither setting nor removing them: setting them would make Word rewrite every revision's author to "Author" and drop every `w:date` on the reviewer's next save, destroying the `w:ins`/`w:del` audit trail Marcut's own redaction writes, while removing one the author set would turn their own standing protection off for every later save. Removing `w:trackRevisions` with the rest of the editor state also means the reviewer's own later edits are no longer tracked automatically; they can turn track changes back on in Word. Off in balanced: the view and zoom are how the document opens for the reader. | `--no-clean-editor-state` / `--clean-editor-state` |
| `clean_style_fingerprint` | ON | **OFF** | OFF | Removes `w:latentStyles` (the per-Word-build latent-style table, which pins the version that saved the file), the `w:rsid` on each style definition, the `w:personal`/`personalCompose`/`personalReply` mail-style flags, `word/stylesWithEffects.xml`, and custom styles no surviving part references. A referenced or default style is never removed, and when a part is too large to scan for references nothing is pruned at all (`STYLE_PRUNE_INCOMPLETE`). Distinct from `clean_style_names`, which renames what a style is *called*. | `--no-clean-style-fingerprint` / `--clean-style-fingerprint` |
| `clean_font_fingerprint` | ON | **OFF** | OFF | Removes `w:sig` (the Unicode/codepage signature Word copied out of the installed font file) and `w:panose1` from every `w:font`, and drops font-table entries nothing references -- the list of fonts installed on the authoring machine. An entry carrying an `w:embed*` child is left to `clean_embedded_fonts`, which owns the part it points at. | `--no-clean-font-fingerprint` / `--clean-font-fingerprint` |
| `clean_theme_identity` | ON | ON | OFF | Resets `a:theme/@name` to "Office Theme" and each `a:clrScheme`/`a:fontScheme`/`a:fmtScheme` `@name` to "Office", and removes `thm15:themeFamily` (a GUID plus a family name shared by every document built from the same template), the theme's `a:extLst` and custom colour names. Reset rather than removed: a theme with no name is not a theme Word will load. | `--no-clean-theme-identity` / `--clean-theme-identity` |
| `clean_numbering_ids` | ON | ON | OFF | Renumbers `w:nsid` and `w:tmpl` in `word/numbering.xml` to deterministic sequential values and removes `w:numIdMacAtCleanup`. Word generates an nsid once when a list is created and copies it wherever the list is pasted, so two documents sharing one share a list definition and usually an ancestor. Renumbered rather than removed, because Word joins a list to its restarts through the nsid. A list's own `w:name` is reported, never changed. | `--no-clean-numbering-ids` / `--clean-numbering-ids` |
| `clean_people_identities` | ON | ON | OFF | Handles `word/people.xml`, the comment/revision author roster, whose `w15:presenceInfo` carries an Azure AD `w15:userId` -- a directory identity, identical in every document that person touched. The part is removed outright when no comment and no tracked change survives the scrub; otherwise every `presenceInfo` goes and the author names are anonymized in step with `anonymize_revision_authors`, so Word's review pane still resolves each comment to an author. | `--no-clean-people-identities` / `--clean-people-identities` |
| `clean_chart_caches` | ON | **OFF** | OFF | Removes a chart's *source*: the `c:f` formulas naming the worksheet and range each series came from, `c:externalData` together with the cached workbook part and its relationship, and `c:userShapes` external references -- plus the `cx:f`/`cx:externalData` of a modern chartEx part. `c:numCache` is deliberately kept: it holds the plotted values, and a chart without it renders empty. Distinct from `clean_chart_labels`, which is about the cached label *text*. It also renumbers each `cx:series/@uniqueId` deterministically, so the copy/paste GUID does not link two documents. | `--no-clean-chart-caches` / `--clean-chart-caches` |
| `clean_web_extensions` | ON | ON | OFF | Removes `word/webextensions/*` (each add-in's `we:reference` store id and version and the arbitrary `we:property` payload it wrote into the document -- in practice a CRM record id, a matter number or a signed token), `word/webextensions/taskpanes.xml`, and the `word/documentTasks*.xml` (tasks and their assignees) and `word/intelligence*.xml` (Editor's cached suggestions, including the text they were made against) parts, with their relationships and `Override` entries. | `--no-clean-web-extensions` / `--clean-web-extensions` |
| `clean_sensitivity_labels` | **OFF** | **OFF** | OFF | Removes `docMetadata/LabelInfo.xml` and the `MSIP_Label_<guid>_*` custom properties of a Microsoft Information Protection label: the `SiteId` is the Azure AD tenant, `SetDate` the moment it was applied, `ActionId` the labelling action. **Off in every preset, including maximum**, and opt-in through `--clean-sensitivity-labels` (R4): removing a label strips the document's own classification, which downstream DLP and mail gateways may be enforcing, so it is a policy decision rather than a privacy default. While it is off the run reports the label as preserved and warns `SENSITIVITY_LABEL_RETAINED`, and `clean_custom_properties` writes a reduced `docProps/custom.xml` keeping the label properties instead of deleting the part. | `--clean-sensitivity-labels` / `--no-clean-sensitivity-labels` |

Six pre-existing settings were deepened in the same phase.
`clean_doc_security` now also removes `w:documentProtection` and
`w:writeProtection` from `word/settings.xml` -- the password hash, salt,
algorithm and spin count that lock a document's editing restrictions --
and warns `DOCUMENT_PROTECTION_REMOVED`, because the output is then fully
editable (R3). `clean_document_guid` now also removes `w15:docId` (the
same identifier in the 2012 namespace, which Word writes alongside
`w14:docId`) and the `ds:itemID` GUID on a retained `customXml/itemProps*.xml`.
`clean_headers_footers` now removes the `w:headerReference`/`w:footerReference`
that named a removed part, from every `w:sectPr` location including a
paragraph-level one and the glossary document's own sections -- without
which the output carried a dangling `r:id`. `clean_custom_properties` now
preserves the `MSIP_Label_*` properties when `clean_sensitivity_labels` is
off, writing a reduced part instead of deleting it (R4).
`clean_review_comments_hidden` now also removes `w16cex:dateUtc`, the UTC
comment timestamp in `word/commentsExtensible.xml`. And `clean_chart_labels`
is narrowed to *text* labels (`c:tx`, `c:title`, and the `c:pt/c:v` values
inside a string cache): it used to rewrite every element whose local name
was `v` or `t` anywhere in a chart part, which in a chart part includes
each cached *number* in `c:numCache` -- so the shipped default replaced a
chart's own data with `[REDACTED]` and left an empty axis.

Two pre-existing settings were deepened in the same phase.
`clean_hyperlink_urls` now also drops `w:hyperlink/@w:tooltip` and
`@w:docLocation` and strips a `HYPERLINK` field code's address while
keeping its `\l` anchor, none of which the object-graph unlink ever
covered. `clean_spell_grammar_state` now also removes `w:proofErr`, the
spelling/grammar marks that record which words the authoring machine's
dictionary did not know.

Two story surfaces are reported and never removed:
`w:lastRenderedPageBreak` (removal belongs to `clean_editor_state`) and
SmartArt text in `word/diagrams/data*.xml`. The SmartArt entry is a
reporting surface, not a gap: since phase P9 the redaction pipeline
indexes and replaces that text (see "SmartArt" below), so its
`content_leakage` entry carries `scanned_by_redaction: true` and the old
`SMARTART_NOT_SCANNED` warning is gone. It is listed alongside hidden
text, deleted text, field caches, altChunk content and web-video embeds.
That list is capped by `MARCUT_INVENTORY_MAX_LEAKS` (500).

### SmartArt (phase P9)

`word/diagrams/data*.xml` (the diagram's own model, `dgm:pt//a:t`) and
`word/diagrams/drawing*.xml` (Word's cached rendering of it,
`dsp:txBody//a:t`) are both in the redaction index. Word keeps the same
string in both parts, so both are scanned and both are replaced -- the
audit report carries one span per part, each naming the part it came
from.

The replacement is written straight into the `a:t`: DrawingML has no
`w:ins`/`w:del`, so a diagram edit cannot be a tracked change and is not
reviewable in Word's review pane. Every run that edits a diagram says so
once, through `SMARTART_REDACTED_WITHOUT_TRACKING`, whose details name
the parts that were touched. A diagram part is rewritten only when a
replacement actually landed in it; a scrub-only run ships it byte for
byte.

Both copies really do survive a scrub to be read. `dsp:` (the drawing
part's whole vocabulary) was classed as a Microsoft *extension*
namespace, so `clean_microsoft_extension_xml` -- on by default and under
`maximum` -- emptied `word/diagrams/drawing*.xml` to `<dsp:drawing/>`
before anyone could look at it, which made "both copies are redacted"
true only in the sense that the second copy had been deleted. It is
content now (`opc/namespaces.py`), and the drawing part keeps its text
under the default settings, `balanced` and `maximum` alike.

## Residual Scan (phase P7)

Every setting above describes a surface and the code that cleans it. The
residual scan is the check that does not trust any of them: it takes the
identity values the **input** revealed and looks for them, as raw bytes, in
the **output**.

It runs automatically on every scrub (`scrub_metadata_only`, and
`run_redaction`'s scrub report) whenever the v2 inventory is enabled, and
its result is `inventory.residuals` plus the `inventory.residual_scan`
statistics. `docx_pkg/residuals.py` owns it.

**What becomes a token.** Names split into words, email addresses along
with their local part and their domain's first label, usernames derived
from `\Users\`, `/Users/`, `/home/`, `%USERPROFILE%` and UNC host/share
segments, organization strings, every 36-character GUID, and paths and URLs
of eight characters or more. A token must be at least four characters and
must not appear in the stoplist -- `assets/excluded-words.txt`, a built-in
English list, the probe registry's own vocabulary, and Office's
(`microsoft`, `office`, `word`, `normal`, `default`, `author`, `user`,
`admin`, `document`). A bare number is never a name. These limits exist
because a false positive here reads as "Marcut failed to clean your
document" and costs far more trust than it buys.

**Where it looks.** Every XML part, element by element: text, tail and
every attribute value, each hit located by xpath. Every binary part,
decoded as Latin-1 and as UTF-16LE from **both** the even and the odd
offset of each window (nothing aligns the strings inside a CFB stream),
each hit located by byte range. Successive windows overlap by 64 KiB so a
token straddling a boundary is still found whole; a window records only
the hits that start in its own non-overlap region, so the overlap is never
counted twice, and the final window keeps everything to the end. Nested packages are re-entered within the same caps. Reads are
bounded by `MARCUT_RESIDUAL_SCAN_MAX_PART_BYTES` (8 MiB per part; over it,
the part is named in `parts_skipped` and warned about, never silently
passed) and `MARCUT_RESIDUAL_SCAN_MAX_BYTES` (64 MiB in total).

**Where it deliberately does not look.** Person, organization and username
tokens in the visible text of a story part (`w:t`, `w:delText`). Metadata
cleaning never edits a sentence -- removing a name from the body is the
redaction pipeline's job -- so a name found there is content, not a
residual. Everything else in that same text is still in scope: a path, a
URL, an email address or a GUID sitting in body text was written by Word,
not typed into a sentence. Field codes (`w:instrText`, `w:delInstrText`)
are instructions rather than content and are always scanned, so an
`INCLUDETEXT` share or a `FILENAME` cache is reported like any other
surface.

A value a Microsoft Information Protection label is the reason for (the
label GUID, its `SiteId`/`ActionId`, the tenant id derived from them) is
attributed to `clean_sensitivity_labels`, the opt-in that actually removes
a label, no matter which surface reports it first -- otherwise a
deliberately retained label would read as a scrub failure. Where two
tokens share a text, the most conservative of them decides: a token whose
setting is on outranks one that is expected to survive.

**What a hit means.** A token whose controlling setting was **on** and
which is still present is a failure: high severity, a
`RESIDUAL_IDENTITY_TOKENS_FOUND` warning, and a `RESIDUAL_AFTER_SCRUB`
forensic finding. A token whose setting was **off** is reported at info
severity and flagged `expected_preserved`: the user asked for that value to
stay. A surviving `w:rsid*` attribute is a residual of its own kind when
`clean_rsids` is on -- structural rather than token-based, because the
scrub removes those ids rather than rewriting them.

Residuals are de-duplicated by `(token, part, encoding)` with a `count`,
and the list is capped by `MARCUT_INVENTORY_MAX_RESIDUALS` (500).

**What proves it works.** `tests/test_leak_corpus.py` plants twenty-six
distinctive tokens on every identity-bearing metadata surface of the
kitchen-sink fixture -- the container's own external relationship targets
(the `attachedTemplate` UNC, an external file path, a hyperlink) included,
and with the OLE payload's UTF-16 copy at a deliberately odd offset -- and then greps the output ZIP for them -- nested
packages decompressed, both encodings -- without going through the scanner
at all. Under `maximum` with `--clean-sensitivity-labels`, none survives.

## Image Metadata Stripping

`clean_image_exif` covers **every raster format Marcut can parse, wherever
the picture lives** -- `word/media/`, a header's own image relationship, an
embedding, chart or diagram media, the `docProps` thumbnail. Parts are
identified by magic bytes, not by directory. The parsers are dependency-free
and fail closed: any bounds, checksum, structure or inflate failure returns
the original bytes untouched and the part is reported `unsupported` rather
than half-rewritten. Pixel data is never re-encoded. See
`docs/adr/0003-fail-closed-binary-parsers.md`.

| Format | Removed | Kept |
|---|---|---|
| **JPEG** | `APP1` (Exif, XMP, ExtendedXMP), `APP2` MPF, `APP3`-`APP13`, `APP15`, `COM` comments, the JFIF thumbnail, any trailer after `EOI` | `APP0` JFIF header (thumbnail trimmed off), `APP14` Adobe, `APP2` ICC (scrubbed), quantization/Huffman/frame tables, and the entropy-coded scan byte for byte |
| **PNG** | `tEXt`, `iTXt`, `zTXt`, `eXIf`, `tIME`, `dSIG`, Apple/editor private chunks (`iDOT`, `caNv`, `mkBF`, `mkBS`, `mkBT`, `mkTS`, `orNT`), unrecognized ancillary chunks, anything after `IEND` | `IHDR`, `PLTE`, `IDAT`, `IEND`, `tRNS`, `gAMA`, `cHRM`, `sRGB`, `sBIT`, `bKGD`, `pHYs`, `hIST`, `sPLT`, the APNG chunks, and `iCCP` (inflated, scrubbed, and recompressed only if the scrub changed it). Every chunk's CRC is verified; an unknown *critical* chunk makes the whole part `unsupported`. **`sPLT` keeps its palette name**, a free-text field an editor can fill -- see "Known gaps" below. |
| **GIF** | Comment extensions (`21 FE`), every Application extension (`21 FF`) except the two loop blocks -- XMP and editor watermarks ship this way | The `NETSCAPE2.0` and `ANIMEXTS1.0` Application extensions (they carry the animation loop count, so dropping them changes playback), Graphic Control extensions (`21 F9`: delay, transparency index, disposal), **Plain Text extensions (`21 01`)**, the logical screen descriptor and global/local colour tables, every image data block, and the trailer. The Plain Text extension is a known gap -- see below. |
| **TIFF / HD Photo (WDP)** | Tags 270, 271, 272, 305, 306, 315, 316, 700 (XMP), 33432, 33723 (IPTC), 34377 (Photoshop), 34665 (Exif IFD), 34853 (GPS IFD), 40965 (Interop), plus the sub-IFDs those pointers orphan | Everything else, at the **same file length** -- entries are shifted within their IFD and the vacated bytes zero-filled, because TIFF offsets would otherwise all break. Tag 34675 (ICC) is scrubbed in place. BigTIFF is reported `unsupported`. |
| **WebP** | `EXIF` and `XMP ` chunks, with the matching `VP8X` feature flags cleared and the `RIFF` size recomputed | `VP8 `/`VP8L`/`ALPH`/`ANIM`/`ANMF` image data, `ICCP` (scrubbed) |
| **ICC** (standalone, and inside JPEG/PNG/TIFF/WebP) | Creation date/time, primary platform, device manufacturer and model, profile creator, profile ID; the `desc`, `cprt`, `dmnd`, `dmdd`, `targ` and `meta` tag payloads | The colour transform itself. Rewritten in place at the same length, each text tag keeping its type signature so it reads back as empty rather than malformed. |

GPS is reported as its own **critical** observation in the metadata
inventory, separate from the image's other metadata.

### Known gaps

Two fields are kept today that can carry author-supplied text. Both are
recorded here rather than silently accepted:

- **PNG `sPLT` palette name.** An `sPLT` chunk opens with a
  null-terminated, free-text palette name. The chunk is kept because it is
  a rendering hint (a suggested palette for a reduced-colour display), and
  the name is how a viewer identifies which suggested palette to use.
  Real encoders write generic names; an editor can write anything.
- **GIF Plain Text extension (`21 01`).** This block renders literal text
  over the image. It is kept because it is displayed content rather than
  metadata -- dropping it would remove something a reader sees, which is a
  redaction decision, not a hardening one. Note that almost no decoder
  implements it, so the text may be present in the file and invisible on
  screen.

Neither is removed by `clean_image_exif`. Turning on
`replace_unparseable_media` does not affect them either: both live in
files that parse perfectly well.

### Unparseable images

`replace_unparseable_media` (**OFF in every preset**, `--replace-unparseable-media`)
decides what happens to an image in a recognized format that the parser
refused. Off, the part survives untouched, carrying its metadata, and the
report says so. On, the part is quarantined: it is removed along with its
relationship and its `[Content_Types].xml` `Override`, and every
`w:drawing`/`w:pict` that referenced it -- in any story part, headers and
footers included -- is replaced by a `[REDACTED IMAGE]` run. It is off by
default because it trades document fidelity for certainty, which is the
user's call, not ours. Since P4 it covers the vector
formats too: a broken SVG, EMF or WMF is quarantined like a broken JPEG.

## Reports

`scrub_metadata()` returns nothing; there is no `MetadataCleaningReport`
class (there has not been one for a long time -- this section used to
document one). A scrub produces two artifacts, both built by
`pipeline._build_scrub_report`:

- **The scrub report** (`report_schema.ScrubReport`, validated immediately
  before every on-disk write): `summary`, six `groups` of
  `{field, before, after, status}` rows, `file_info`, `warnings`,
  `forensic_findings`, and -- when forensic exports are enabled --
  `binary_exports` and `deep_explorer`. After a batch of two or more
  documents the app hands every report of the run to
  `pipeline.apply_batch_lineage`, which rewrites each one (validated,
  owner-only, atomic, HTML twin regenerated) with an `inventory.lineage`
  section: the identifiers the documents of that run share (coverage gap E). The groups and totals are derived
  from the inventory's observations (`marcut/legacy_report.py`), so a row
  appears only for a surface the document actually has.
- **The v2 metadata inventory** (`inventory_schema.MetadataInventory`,
  `inventory_version: 2`), emitted under `MARCUT_INVENTORY_V2`: typed
  observations with a locator, an action and a severity each, plus
  identities, timeline, locations, software fingerprint, editing sessions,
  content leakage, correlation ids, the package part list and diff, the
  integrity result and the residual scan. This is what the native explorer
  reads; the HTML report is the shareable export.

`marcut inspect --in FILE --report OUT.json [--no-html]` produces the same
pair without writing a document.

## CLI Arguments

Metadata cleaning is **not** a standalone top-level CLI command - there is no `marcut --scrub-metadata` flag. Metadata cleaning always runs as part of `marcut redact`, and is controlled by one of three mutually-reinforcing options on that subcommand (see `src/python/marcut/cli.py`):

```bash
# Use a named preset (maximum / balanced / none / custom)
marcut redact --in input.docx --out output.docx --report report.json \
  --mode rules \
  --metadata-preset balanced

# Pass exact per-field checkbox state as JSON (field name -> bool)
marcut redact --in input.docx --out output.docx --report report.json \
  --mode rules \
  --metadata-settings-json '{"clean_author": true, "clean_exif": false}'

# Pass raw override flags as a single string (parsed with shlex)
marcut redact --in input.docx --out output.docx --report report.json \
  --mode rules \
  --metadata-args "--no-clean-exif --no-clean-style-names"
```

Under the hood, `cli.py` collects `--metadata-args`, `--metadata-preset`, and `--metadata-settings-json`, plus any of the individual `--no-clean-*` / `--clean-*` override flags passed directly (these are hidden/`argparse.SUPPRESS`'d convenience flags, not documented top-level switches), joins them, and exports the result as the `MARCUT_METADATA_ARGS` (and `MARCUT_METADATA_PRESET` / `MARCUT_METADATA_SETTINGS_JSON`) environment variable(s) before invoking the redaction pipeline. The pipeline and `docx_pkg/settings.py` read those environment variables, not command-line flags directly.

Available `--no-clean-*` / `--clean-*` override flags include:
- `--no-clean-company`, `--no-clean-author`
- `--no-clean-exif`, `--no-clean-thumbnails`
- `--no-clean-ext-links`, `--no-clean-unc-paths`
- `--no-clean-style-names`, `--no-clean-chart-labels`
- `--no-normalize-container`, `--no-anonymize-revision-authors` (the two settings that do not clean a field; note the flag name is `--no-<verb>-...`, not `--no-clean-...`)
- And more, one pair per entry in `docx_pkg/settings.py`'s `CLI_ARG_PAIRS`, which backs all 94 settings

The enabling counterpart of any disabling flag is that flag with `no-`
removed, derived once by `docx_pkg/settings.py::positive_flag_for` so a flag
outside the `--no-clean-` convention cannot register its positive form as a
duplicate of its negative one.

## Budgets and environment variables

Every bound Marcut applies is an environment variable with a generous
default. A value of `0` disables that cap where a cap makes sense to
disable. Every truncation emits its own warning, so a bounded run is never
a silently partial one.

### Gates

| Env var | Default | Effect |
|---|---|---|
| `MARCUT_INVENTORY_V2` | off | Emit the v2 metadata inventory on the report. The inventory is *built* either way (the report's groups come from it); this controls whether the payload ships. |
| `MARCUT_ENABLE_DEEP_EXPLORER` | off | Copy package parts and raw text indexes into the report directory, and populate `PackagePart.text_excerpt`/`export_path`. |
| `MARCUT_ENABLE_FORENSIC_EXPORTS` | off | Both of the above plus embedded-binary export. `MARCUT_ENABLE_BINARY_EXPORTS` is an equivalent trigger for the binary half. |
| `MARCUT_PACKAGE_VALIDATION` | fail | `warn` downgrades a *new* package-integrity error from discarding the output to a warning. |
| `MARCUT_GENERATE_RATIONALE` | off | Unrelated to metadata; listed because it also gates report content. |

### Report values

| Env var | Default | Effect |
|---|---|---|
| `MARCUT_METADATA_REPORT_MAX_STRING_CHARS` | 20,000 chars | Caps any single reported string. Over it the value becomes `{preview, truncated, original_chars, limit_chars}` and the run warns `METADATA_REPORT_VALUE_TRUNCATED`. The inventory applies the same bound to an observation's value. |
| `MARCUT_METADATA_REPORT_MAX_LIST_ITEMS` | 200 items | Caps a list-valued report field (`METADATA_REPORT_LIST_TRUNCATED`). |
| `MARCUT_METADATA_REPORT_MAX_DICT_ITEMS` | 200 items | Caps a dict-valued report field (`METADATA_REPORT_DICT_TRUNCATED`). |

### Inventory

| Env var | Default | Effect |
|---|---|---|
| `MARCUT_INVENTORY_MAX_OBSERVATIONS` | 5,000 | Observations kept; the rest are dropped severity-ascending and `observations_truncated` is set. |
| `MARCUT_INVENTORY_MAX_SAMPLES` | 20 | Sample values per observation. |
| `MARCUT_INVENTORY_MAX_RESIDUALS` | 500 | Residual hits reported. |
| `MARCUT_INVENTORY_MAX_TIMELINE` | 2,000 | Timeline events. |
| `MARCUT_INVENTORY_MAX_PARTS` | 2,000 | Package parts listed. |
| `MARCUT_INVENTORY_MAX_LEAKS` | 500 | `content_leakage` entries (`INVENTORY_LEAKS_TRUNCATED`). |
| `MARCUT_INVENTORY_MAX_EXCERPT_CHARS` | 2,000 | Part text excerpts and leak excerpts. |
| `MARCUT_INVENTORY_MAX_BYTES` | 4 MiB | Total serialized inventory. Over it, content is dropped in a fixed order (`parts[].zip`, `samples`, `paragraph_refs`, then observations below medium) and `INVENTORY_OVER_BUDGET` is raised. |

### Scans

| Env var | Default | Effect |
|---|---|---|
| `MARCUT_OPC_XML_PARSE_MAX_BYTES` | 16 MiB | Largest XML part the OPC layer will decompress and parse; over it the part is reported as `INVENTORY_PART_TOO_LARGE` rather than read. |
| `MARCUT_RESIDUAL_SCAN_MAX_PART_BYTES` | 8 MiB | Largest part the residual scan reads. |
| `MARCUT_RESIDUAL_SCAN_MAX_BYTES` | 64 MiB | Total bytes the residual scan reads. |
| `MARCUT_NESTED_PACKAGE_MAX_DEPTH` | 2 | How deep `scrub_nested_packages` and the package walk recurse. |
| `MARCUT_NESTED_PACKAGE_MAX_BYTES` | 32 MiB | Largest nested package either will open. |

The plan phase's per-part bound (`plan_scan.MAX_PLAN_SCAN_BYTES`, 4 MiB) and
the media-inspection bound (`probes/media.MAX_MEDIA_BYTES`) are constants
rather than environment variables: over either one the pass turns
*conservative* (nothing is pruned, the image is reported as unexamined with
`IMAGE_METADATA_SNIFF_SKIPPED`) rather than partial, so there is no
correctness reason to raise them at run time.

### Forensic exports

| Env var | Default | Effect |
|---|---|---|
| `MARCUT_REPORT_EXPORT_MAX_COUNT` | 50 | Embedded binary parts exported (`FORENSIC_BINARY_EXPORT_COUNT_LIMIT`). |
| `MARCUT_REPORT_EXPORT_MAX_PART_BYTES` | 2 MiB | Largest single binary exported (`FORENSIC_BINARY_EXPORT_PART_LIMIT`). |
| `MARCUT_REPORT_EXPORT_MAX_BYTES` | 10 MiB | Total binary bytes exported (`FORENSIC_BINARY_EXPORT_TOTAL_LIMIT`). |
| `MARCUT_DEEP_EXPLORER_MAX_PARTS` | 100 | Package parts copied out. |
| `MARCUT_DEEP_EXPLORER_MAX_BYTES` | 10 MiB | Total bytes copied out. |
| `MARCUT_DEEP_EXPLORER_MAX_PART_BYTES` | 512 KiB | Largest single part copied out. |
| `MARCUT_DEEP_EXPLORER_MAX_TEXT_CHARS` | 20,000 | Raw text index length per part. |

When a document carries embedded binaries and exports are off, the report
says so (`FORENSIC_BINARY_EXPORTS_DISABLED`) rather than dropping them
silently; the same goes for the explorer (`DEEP_EXPLORER_DISABLED`).

## Safety Measures

### Corruption prevention
1. **Pixel data is never re-encoded** - every raster scrub is a metadata-block edit; the entropy-coded payload is copied byte for byte.
2. **Offset-based formats are rewritten in place at the same length** - TIFF/WDP, ICC, CFB and PDF are never restructured, so an offset elsewhere in the file cannot go stale.
3. **Chart labels are resolved structurally** - `c:v` inside a string cache, `a:t`, `cx:pt` under a `cx:strDim`, a `cx:lvl/@name` level heading, and `printSettings/headerFooter` print prose in either namespace; plotted numbers are never touched (P6-F3 fixed the chartEx case, coverage gap D audited the rest).
4. **Ink is matched on the relationship type's last path segment** - not `"ink" in r_type`, which also matched every *hyperlink* (B1).
5. **Style names preserve the styleId** - only the display name changes, and a reference resolves against the document's own style definitions and latent-style exceptions rather than a transcribed built-in list (P6-D1).
6. **Every removal that leaves a reference behind prunes the reference too** - header/footer references, comment markers (scoped to their own story, Q1), OLE object references.
7. **Every scrub is wrapped** - a failure is a `FAILED` action and a named warning, never a crash and never a silent no-op.

### Word compatibility safeguards
1. **Core properties are removed, not blanked** - an empty `dc:creator` triggers a repair prompt. `cp:revision` is the exception: it is reset to `1`, because Word expects the element to exist.
2. **App properties removed, not blanked** - `Template`, `Application`, `AppVersion`, `Company`, and `Manager` are deleted when cleaned to avoid invalid extended-property states.
3. **Root relationships normalized** - `_rels/.rels` now enforces the canonical core-properties relationship and removes legacy duplicates.
4. **Duplicate ZIP parts removed** - the post-save rewrite keeps only the last entry for each part name (fixes duplicate `docProps/core.xml` entries seen in LibreOffice-origin files).

### Validation
- `docx_pkg/opc/validate.py` runs on the input for a baseline and on the output after its last write. Only an error the input did not already have discards the output.
- The residual scan greps the output for the identity tokens the input revealed, independently of every probe.
- `registry.assert_parity()` fails the build when a setting loses its probe, a delegate goes stale, or a glossary key disappears.

## Where the code lives

| Path | What it owns |
|---|---|
| `docx_pkg/settings.py` | `MetadataCleaningSettings` (94 fields), the presets and `CLI_ARG_PAIRS` |
| `docx_pkg/probes/` | The registry and one module per surface family; `registry.assert_parity()` |
| `docx_pkg/opc/` | The read-only package layer, finalize and validate |
| `docx_pkg/binary/` | The fail-closed binary parsers |
| `docx_pkg/hardening.py` | The ten delegated object-graph surfaces, plus the in-document half of mail merge, headers/footers, rsids and OLE/ActiveX placeholders |
| `docx_pkg/zip_postprocess.py` | The plan/stream rewrite the probes are dispatched from |
| `docx_pkg/inventory.py`, `inventory_schema.py` | The v2 inventory and its frozen contract |
| `docx_pkg/residuals.py` | The residual scan |
| `marcut/legacy_report.py` | The scrub report's six groups, derived from the inventory |
| `MetadataCleaningSettings.swift` | The Swift mirror, checked against Python by `scripts/dump_metadata_settings_keys.py --check` |

## Known gaps

Each of these is a surface Marcut *reports* and does not clean, or a
capability it does not have yet. None of them is silent: where a gap can
leak, the run raises the warning named.

- **Imported content (`w:altChunk`) is not scanned** when
  `clean_alt_chunks` is off: the chunk is a whole foreign document
  (HTML/MHT/RTF) that the rules and LLM passes never see. Warned as
  `ALTCHUNK_NOT_SCANNED`.
- **Review comment text is not scanned.** When a comment is retained, its
  text ships as written. Warned as `REVIEW_COMMENTS_NOT_SCANNED` with the
  count.
- **Raster formats with no metadata block** (BMP, and any format not in
  `docx_pkg/binary/`) are reported, never rewritten.
- **Cross-document correlation** -- telling the user that two documents
  share an rsid root, a tenant id or a theme GUID -- is deliberately out of
  scope: the inventory carries the correlation ids, but nothing compares
  two documents.

### Recommended testing for a change here
1. `PYTHONPATH=src/python python3 -m pytest -q` (the golden snapshots are
   the byte-identity gate; a deliberate change means re-baselining them
   with `MARCUT_GOLDEN_UPDATE=1` and explaining the delta)
2. `python3 tests/scripts/run_metadata_matrix.py --leak-corpus --out runs/matrix`
   -- every single-setting toggle must produce a valid package
3. Open the output in Word: no repair prompt, no lost content
4. `python3 scripts/gen_metadata_inventory_doc.py --check`
