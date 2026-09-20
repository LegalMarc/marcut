# Best-in-class DOCX metadata inventory, scrubbing, and native explorer

## Context

Marcut's metadata layer has three parallel, drifting inventories: `pipeline._read_metadata_values` (what the report shows), `docx_pkg/hardening.py` (object-graph scrub), and `docx_pkg/zip_postprocess.py` (raw ZIP scrub). The report's group table (`pipeline.py:4177-4266`) maps ten fields to settings that have no scrub code, so those rows can only ever read "unchanged". The "metadata explorer" is a Python-rendered HTML page in a `WKWebView`; its Deep Explorer section is gated behind env vars the app never sets, so it never renders in the shipping app. `DocumentItem.metadataReport` is decoded and stored but never read by any view. `docs/METADATA_HARDENING.md` describes a `MetadataCleaningReport` class and 104 fixes that do not exist.

Against the OOXML/OPC spec and Microsoft extension namespaces, coverage has real holes (people.xml AD identities, editor permissions, field caches, `_GoBack`, SmartArt text not even scanned for PII, chart data caches, nested packages, OLE property sets, TIFF/GIF/WebP/SVG/EMF metadata, sensitivity labels, fingerprint surfaces in settings/styles/fonts/theme/numbering), one verified leak in our own output (every ZIP entry stamped with the redaction wall-clock time and a Unix creator flag), and one live bug (`"ink" in r_type` matches `hyperlink`, deleting hyperlink relationships whenever ink cleanup is on and hyperlink cleanup is off).

Goal: one source of truth for inspect + scrub (a probe registry with a parity test), full-spec coverage with fail-closed stdlib parsers, a normalized output container with an integrity validator, a typed inventory JSON (v2), and a native SwiftUI explorer with insight views (identities, timeline, paths, fingerprint, content leakage, editing sessions, package diff, residuals). The HTML report stays as the shareable export.

## Decisions (owner, 2026-09-10)

- D1 Native SwiftUI explorer fed by typed inventory JSON; HTML report retained as export.
- D2 No new dependencies. Hand-rolled stdlib parsers for image/OLE/PDF metadata; nested Office packages reuse our own OPC code.
- D3 Single-document rsid editing-session map in scope. Cross-document correlation deferred; inventory exposes correlation identifiers for it.
- D4 Normalize the output container and add a package-integrity validator.
- D5 (planner) Python `inventory_schema.py` is the authoritative contract; Swift models mirror it. Python setting names are authoritative; Swift mirrors them.
- D6 (planner) `clean_image_exif` keeps its name (user settings, CLI, profiles compatibility) and deepens to all formats. `clean_sensitivity_labels` is off in every preset, opt-in only, with a policy warning.

## Verified gap analysis (current code)

Container / OPC
- F1 Output ZIP reuses input `ZipInfo`; python-docx stamps wall-clock time; `create_system=3` (`zip_postprocess.py:525-541`, `docx_revisions.py:227-232`). Leaks redaction time and OS.
- F2 No integrity validator: dangling `r:id`/`r:embed` after part removal, orphan `Override`, never-pruned `Default` extensions (`zip_postprocess.py:389-399`).
- F3 `[trash]/*`, `_xmlsignatures/*`, `docMetadata/LabelInfo.xml`, case-variant part names (`customXML/` in a fixture) not modeled.
- F4 `clean_vba_macros`/`clean_glossary`/`clean_digital_signatures` delete relationships only; part removal depends on `clean_orphaned_parts` (`hardening.py:640-680`).
- B1 `zip_postprocess.py:366,482`: `"ink" in r_type` also matches the hyperlink relationship type, so `clean_ink_annotations` deleted every hyperlink relationship it saw. `clean_hyperlink_urls` plays no role in that module. In the maximum preset the bug fired but was partly masked because `harden_document` had already deleted hyperlink rels from `word/_rels/document.xml.rels`; hyperlink rels in header, footer, footnote and endnote `.rels` were deleted with nothing masking them, leaving dangling `r:id`s. Fixed in P1 (exact relationship-name match, differential test, validator `R_REF_DANGLING` in P2).

docProps
- F5 Dublin Core extras, `HeadingPairs`/`TitlesOfParts`/`HLinks` reported and attributed to settings but never scrubbed.
- F6 Custom props: no recognition of MSIP sensitivity labels, SharePoint `_dlc_DocId*`, `ContentTypeId`.

Story parts
- F7 Never walked by hardening: comments family beyond ids, `people.xml` (email + AD `userId`), `numbering.xml` (`nsid`), `webSettings.xml`, `glossary/*`, `theme/*`, `charts/*` caches, `diagrams/*` (SmartArt text not scanned for PII), `customXml/itemProps*`, `webextensions/*`, `afchunk*.mht`, `intelligence2.xml`, `documentTasks.xml`.
- F8 Not handled: bookmarks (`_GoBack`, `_Hlk*`), `w:permStart @w:ed`, field codes and caches (FILENAME \p, AUTHOR, USERNAME, INCLUDE*/LINK/DDE paths), `w:sdt` alias/tag/id, `w14:paraId`/`textId` (only incidentally), `pic:cNvPr @name` original filenames, `v:imagedata @o:title`, `w:hyperlink @tooltip`, `w:proofErr`, `wp15:webVideoPr`.
- F9 `docx_revisions` misses `cellIns/cellDel/cellMerge`, `customXml*Range*`, `numberingChange`; revision `w:author`/`w:date` never anonymized.
- F10 `clean_document_guid` removes `w14:docId` only (`hardening.py:817-821`).
- F11 settings.xml: `documentProtection` hash/salt, `attachedTemplate` path, view/zoom/locale state, `shapeDefaults` idmap, compat mode, `removePersonalInformation` flag reported or ignored, never scrubbed or set.
- Not a gap (checked): `DocumentIndex` uses `.iter(qn('w:txbxContent'))`, so `mc:Fallback` text-box copies are indexed and redacted. Note only: `_strip_alternate_content` keeps the VML Fallback and discards the DrawingML Choice.

Binary parts
- F12 JPEG strips APP1/APP13 only. PNG strips text/eXIf chunks only (keeps `tIME`, `iCCP`, Apple private chunks). TIFF/GIF/WebP/SVG/EMF/WMF/WDP untouched (`zip_postprocess.py:121-171`).
- F13 OLE `.bin` embeddings (SummaryInformation, `Ole10Native` original path, `CompObj` ProgID) and nested `.docx/.xlsx/.pptx` never inventoried or recursively scrubbed.
- F14 Chart label scrub blanket-replaces every `}v`/`}t` text; ink cleanup matches local-name prefix `ink`.

Reporting / explorer
- F15 Deep Explorer off in the app; `metadataReport` dictionary unread; no CLI inspect subcommand.
- F16 core.xml/app.xml scrub failures print to stdout (`hardening.py:611, 812`).
- F17 No post-scrub residual scan, package diff, identity/timeline/path aggregation, or session analysis.
- F18 `docs/METADATA_HARDENING.md` is aspirational and wrong in places (pattern-based chart labels, namespace-specific ink).

## Architecture (Python)

### OPC package layer: `src/python/marcut/docx_pkg/opc/`
`package.py` (`OpcPackage.open/from_bytes`, lazy `OpcPart` with bounded XML cache, `ContentTypes`, `RelGraph`, `story_parts()`, `nested_candidates()`, `PartKind` enum), `names.py` (part-name normalization, case-insensitive equivalence; absorbs `_rels_source_dir`/`_resolve_target`), `refs.py` (`iter_r_references(root)` over `r:id r:embed r:link r:pict r:href r:dm r:lo r:qs r:cs`), `validate.py`, `finalize.py`, `diff.py`. No python-docx import anywhere in `opc/`. Media bytes are never cached; sha256 is streamed.

### Probe registry: `src/python/marcut/docx_pkg/probes/`
`base.py` defines `ProbeSpec(id, surface, category, default_severity, settings, scope, glossary_key, parts, scanned_by_redaction)`, `Probe` protocol with `inspect(pkg, ctx)`, optional `plan(pkg, settings, ctx)` (part removals/renames/content-type edits) and `apply(editor, settings, ctx)` (per-entry transform on a shared `PartEditor` that parses once and serializes once). `registry.py` provides `REGISTRY`, `by_setting`, `by_scope`, `assert_parity()`, and a transitional `OBJECT_GRAPH_DELEGATES: dict[probe_id, MetadataHardener method]` that must shrink each phase. One module per surface: `docprops`, `container`, `settings_part`, `story`, `revisions`, `comments`, `styles_fonts_theme`, `numbering`, `websettings`, `glossary`, `charts_diagrams`, `embeddings`, `media`, `webextensions`, `fingerprint`, `sessions`.

Parity invariants (tested in `tests/test_probe_registry.py`): every `MetadataCleaningSettings` field is claimed by a probe; every probe with settings has scrub code or a delegate that exists; every `glossary_key` exists in `report_html._FIELD_GLOSSARY`; ids unique; on the kitchen sink, no enabled setting yields `report_only`, and `SCRUB_NO_EFFECT` fires when before == after with the setting on.

### Coexistence with the existing paths
Order is unchanged: accept-revisions -> `harden_document()` -> `scrub_metadata()` -> `DocxMap.save()` -> `_postprocess_zip()` -> `rewrite_docx_zip()` (same gating, so `TestSaveHardeningOrderDependency` stays green) -> new `DocxMap._finalize_container()` (always runs) -> pipeline `validate_package()` after the last write (after the post-save accept-revisions rewrite in `run_redaction`) -> `build_inventory()`.

`rewrite_docx_zip(path, settings, *, actions=None, registry=REGISTRY)` keeps its positional signature and is restructured into a plan phase (reads only `.rels`, `[Content_Types].xml`, styles/settings/numbering/fontTable within the XML cache cap) and a stream phase (one entry at a time through `PartEditor` -> probes). A `LegacyZipProbe` wraps today's per-entry chain until each helper moves into its probe, so PR1 is byte-identical (golden harness proves it). This preserves the peak-RSS bound in `tests/test_large_docx_performance.py:208`.

`_read_metadata_values`/`_build_scrub_report` become adapters (`legacy_groups_from_inventory()`) and are deleted in the last Python phase. `scrub_metadata_only`, `metadata_report_only`, `run_redaction` keep their tuple arities; reports gain `inventory_version: 2` and `inventory`. New CLI subcommand `marcut inspect --in FILE --report OUT.json [--no-html] [metadata flags]` sharing `_add_metadata_flags(parser)` with `redact`.

`MetadataHardener` blocks append `ScrubAction`s; the two stdout prints become `CORE_PROPS_CLEAN_FAILED`/`APP_PROPS_CLEAN_FAILED` warnings (F16).

## JSON inventory contract v2: `src/python/marcut/inventory_schema.py`

Pydantic, `extra="forbid"` except `MetadataInventory` and `PackagePart` (`extra="allow"`). `report_schema.ScrubReport` gains `inventory_version: Optional[int]` and `inventory: Optional[MetadataInventory]`; `summary`/`groups` remain for the HTML renderer.

- `MetadataInventory`: `inventory_version=2`, `mode: inspect|scrub`, `document{input, output|null, preset, settings, generated_at, marcut_version}`, `observations[]` (+`observations_truncated`), `identities[]`, `timeline[]`, `locations[]`, `software_fingerprint`, `sessions|null`, `content_leakage[]`, `correlation_ids[]`, `package{pre{parts[], part_count, total_bytes, nested_packages}, post|null}`, `diff|null`, `integrity|null`, `residuals[]`, `residual_scan{}`, `warnings[]`, `forensic_findings[]`, `budgets{}`.
- `Observation`: `id "obs_000123"` (stable, unique, sorted severity desc then part), `probe_id`, `surface`, `category` (identity|timestamps|locations_paths|organization|software_device|content_leakage|correlation_ids|container), `severity` (critical|high|medium|low|info), `part`, `locator{kind: zip_entry|xpath|attribute|byte_range|cfb_stream|nested|field|rel, value, nested_path}`, `before`, `after`, `count`, `samples[]`, `action` (removed|replaced|anonymized|preserved|report_only|unsupported|failed|introduced|not_present), `setting` (exact Python field name or null), `setting_enabled`, `evidence[]`, `glossary_key`, `explanation`, `identity_refs[]`, `timeline_refs[]`, `location_refs[]`.
- `Identity{id, kind: person|email|username|org|tenant|device|account_id, value, normalized, roles[], sources[], confidence: exact|derived}`.
- `TimelineEvent{id, ts_raw, ts_iso|null, tz_known, precision, kind, actor|null, source}`; sorted by `ts_iso` asc; unparseable keep `ts_raw`.
- `Location{id, value, kind, derived_username, derived_host, sources[]}`.
- `SoftwareFingerprint{application, app_version, compat_mode, mc_ignorable{part: prefixes}, zip_producer{}, xml_declarations{}, theme_family, latent_styles_count, font_table_size, embedded_fonts, os_guess, producer_guess, confidence, evidence[]}`.
- `SessionMap{ordering: settings_rsids_order_heuristic|document_order, rsid_root, sessions[]{index, rsid, is_root, listed_in_settings, char_count, deleted_char_count, paragraph_count, run_count, rpr_change_count, paragraph_refs[], change_refs[], authors[], date_hint}, paragraph_sessions_rle[[session_or_-1, run_length]], paragraph_parts[[part, first_index, count]], unlisted_rsids, truncated}`.
- `ContentLeak{id, kind, part, excerpt, chars, scanned_by_redaction, action, source}`, `CorrelationId{id, kind, value, sources[]}`, `PackagePart{name, content_type, size, sha256, kind, nested_depth, media_format, zip{}, text_excerpt|null, export_path|null}` (nested names `outer.bin!inner/path`), `PackageDiff{added[], removed[], changed[]{name, size_before, size_after, xml{}}}`, `Integrity{ok, issues[]{code, severity, part, detail, preexisting}, checked[]}`, `Residual{id, token_class, token, part, locator, encoding, severity, identity_ref}`.

Budgets via the existing `_metadata_env_int` helper: reuse `MARCUT_METADATA_REPORT_MAX_STRING_CHARS` (20 000) and `..._MAX_LIST_ITEMS` (200); new `MARCUT_INVENTORY_MAX_OBSERVATIONS` 5000, `_MAX_SAMPLES` 20, `_MAX_RESIDUALS` 500, `_MAX_TIMELINE` 2000, `_MAX_PARTS` 2000, `_MAX_EXCERPT_CHARS` 2000, `MARCUT_INVENTORY_MAX_BYTES` 4 MiB (drop order: `parts[].zip`, `samples`, `paragraph_refs`, then observations below medium, setting `observations_truncated`), `MARCUT_RESIDUAL_SCAN_MAX_PART_BYTES` 8 MiB, `MARCUT_RESIDUAL_SCAN_MAX_BYTES` 64 MiB, `MARCUT_NESTED_PACKAGE_MAX_DEPTH` 2, `MARCUT_NESTED_PACKAGE_MAX_BYTES` 32 MiB. Every truncation emits a warning. Gating: `MARCUT_INVENTORY_V2=1` emits the inventory; `MARCUT_ENABLE_DEEP_EXPLORER=1` keeps gating part exports/text excerpts (Swift sets both).

## Settings (Python authoritative; Swift mirrors 1:1; each needs field + preset + `CLI_ARG_PAIRS` + Swift property/label + glossary + generated doc row)

New fields, presets maximum/balanced/none:

| Field | M/B | Surfaces |
|---|---|---|
| `clean_dublin_core_extended` | T/T | dc:rights/publisher/type/format/source/relation/coverage, dcterms:issued/available/valid, cp:contentType |
| `clean_bookmarks_auto` | T/T | `_GoBack`, `_Hlk*`, unreferenced `_Toc*`; user bookmarks report_only |
| `clean_identity_fields` | T/T | FILENAME/AUTHOR/USERNAME/USERINITIALS/USERADDRESS/LASTSAVEDBY/TEMPLATE/DOCPROPERTY/INCLUDE*/LINK/DDE/IMPORT/MACROBUTTON/GOTOBUTTON code + cache removed |
| `clean_field_caches` | T/F | DATE/TIME/SAVEDATE/PRINTDATE/CREATEDATE/EDITTIME/REVNUM/NUM* caches emptied, `w:dirty` set; TOC/REF/SEQ/PAGE untouched |
| `clean_editor_permissions` | T/T | `w:permStart @w:ed` removed, `@w:edGrp` -> everyone |
| `clean_people_identities` | T/T | `people.xml` removed when no comments/changes remain, else authors anonymized and `presenceInfo` removed |
| `anonymize_revision_authors` | T/T | retained changes/comments: author -> "Author", initials -> "A", dates removed, `durableId` renumbered, all `*Change`/cell*/numberingChange |
| `clean_editor_state` | T/F | settings.xml view/zoom/revisionView/activeWritingStyle/locale/shapeDefaults idmap/schemaLibrary/smartTagType/trackRevisions/documentType etc.; sets `removePersonalInformation` and `removeDateAndTime` true; `w:lastRenderedPageBreak`; webSettings encoding/frameset |
| `clean_style_fingerprint` | T/F | `w:latentStyles`, `w:style/w:rsid`, `w:personal*`, unreferenced custom styles, `stylesWithEffects.xml` |
| `clean_font_fingerprint` | T/F | unreferenced fonts, `w:sig`, `w:panose1` |
| `clean_theme_identity` | T/T | theme/scheme names -> defaults, `thm15:themeFamily`, theme `extLst`, custom color names |
| `clean_numbering_ids` | T/T | `w:nsid`/`w:tmpl` sequential, `numIdMacAtCleanup` removed |
| `clean_para_ids` | T/T | `w14:paraId`/`textId`; deterministic renumber keeping `commentsExtended` consistent when comments retained |
| `clean_sensitivity_labels` | **F/F**, opt-in `--clean-sensitivity-labels` | `docMetadata/LabelInfo.xml`, `MSIP_Label_*` props; when present and off: `SENSITIVITY_LABEL_RETAINED` warning + preserved observation |
| `clean_web_extensions` | T/T | `word/webextensions/*`, `taskpanes.xml`, `intelligence*.xml`, `documentTasks*.xml` |
| `normalize_container` | T/T | see Container section |
| `clean_chart_caches` | T/F | `c:f`, `c:externalData` (+rel), `c:userShapes` externals; `numCache` kept so charts render |
| `scrub_nested_packages` | T/T | CFB property sets/Ole10Native/CompObj in place; nested docx/xlsx/pptx via recursive registry; PDF Info/XMP same-length overwrite |
| `clean_original_filenames` | T/T | `pic:cNvPr @name`, `wp:docPr @name`, `v:imagedata @o:title`, `a:blip @r:link`, docPart media names |
| `clean_hidden_paste_provenance` | T/T | webSettings `w:divs`, inline `w:smartTag`/`w:customXml` unwrapped, `w:sdtPr` alias/tag/id when no dataBinding |
| `clean_alt_chunks` | T/F | `w:altChunk` + `afchunk*` removed with warning; off -> content_leakage with `scanned_by_redaction=false` |
| `replace_unparseable_media` | F/F | unparseable image -> `[REDACTED IMAGE]` run, part removed |

Deepened existing fields: `clean_image_exif` (all formats, ICC scrubbed in place), `clean_document_guid` (+`w15:docId`, `ds:itemID`), `clean_doc_security` (+`documentProtection`/`writeProtection`, R3), `clean_template` (+`attachedTemplate` and its External rel), `clean_hyperlink_urls` (+`HLinks`, `@tooltip`, `@docLocation`), `clean_statistics` (+`HeadingPairs`/`TitlesOfParts`), `clean_spell_grammar_state` (+`w:proofErr`), `clean_vba_macros`/`clean_glossary`/`clean_digital_signatures` (remove parts and Overrides directly, F4), `clean_ink_annotations` (exact rel/content-type match, B1; InkML timestamp/inkSource when retained), `clean_chart_labels` (text labels only, F14), `clean_custom_properties` (preserves `MSIP_Label_*` when labels setting is off, R4), `clean_review_comments_*` (+`people.xml` refs, `commentsExtensible`), `clean_thumbnail` (any extension + package rel), `clean_track_changes` (F9 gaps).

Swift `init(from:)` upgrade rule: decode the 71 legacy fields, detect the legacy preset, default the new fields from that preset (balanced when custom), so a persisted Maximum profile does not silently become Custom (R2).

## Binary parsers: `src/python/marcut/docx_pkg/binary/`
`_reader.py` (`BoundedReader`, every read bounds-checked), `_types.py` (`BinaryObservation`, `StripResult`), and per format `jpeg.py` (drop APP1/APP2 MPF/APP3-11/APP12/APP13/APP15/COM/post-EOI trailer; keep JFIF header trimmed, APP14; ICC scrubbed), `png.py` (chunk whitelist with CRC verify; `iCCP` inflate -> icc scrub -> deflate; unknown critical chunk -> unsupported), `gif.py` (drop Comment and non-NETSCAPE Application extensions), `tiff.py` (IFD walker, shared by WDP and Exif; in-place entry removal with zero-fill so offsets stay valid; BigTIFF -> unsupported), `webp.py`, `svg.py` (lxml via `_safe_fromstring`; remove metadata/title/desc/script/comments/PIs and inkscape/sodipodi/rdf/dc/xmp namespaces), `emf.py` (EMR_COMMENT handling incl. EMF+ and GDIC; WMF MFCOMMENT), `icc.py` (zero header dates/ids, overwrite desc/cprt/dmnd/dmdd/meta in place), `cfb.py` (FAT/miniFAT/directory, property sets PIDs, `Ole10Native`, `CompObj`, `Package` stream -> nested OPC), `pdf_info.py` (Info dict + XMP, same-length overwrite; encrypted -> unsupported). Uniform `inspect(bytes)`/`strip(bytes) -> StripResult`; any exception -> `unsupported`, bytes unchanged, observation `action=unsupported` (high severity for Exif-bearing formats). Hypothesis properties: re-parses, idempotent, pixel payload byte-identical, no exception on arbitrary bytes, same length for offset-based formats.

## Container normalization and validator
`opc/finalize.py`: `DocxMap.load` records `_source_zip_infos`; `_finalize_container(path)` either runs `normalize_container` (setting on) or `restore_entry_metadata` (restores original per-entry `date_time`/`create_system`/`external_attr`; new entries get 1980-01-01, `create_system=0`). The wall clock never reaches the file (F1), including bare `save()` and the none preset. Normalized output: fixed deterministic order (`[Content_Types].xml`, `_rels/.rels`, docProps, `word/_rels/document.xml.rels`, `word/document.xml`, fixed `word/` family order with each part followed by its own `.rels`, natural sort, remaining parts after), `date_time=(1980,1,1,0,0,0)`, `create_system=0`, versions 20, `external_attr=0`, no extra, no comment, DEFLATE for text parts, STORED for already-compressed media, `[trash]`/`__MACOSX`/directory entries dropped, case-variant names renamed to the referenced spelling, `[Content_Types].xml` sorted and Defaults pruned (always keep `rels`, `xml`), all XML re-serialized with Word's declaration style. Documented as "every Marcut output looks identical", not "imitates Word".

`opc/validate.py::validate_package(path, baseline=None) -> IntegrityResult`: errors `ZIP_UNREADABLE`, `CONTENT_TYPES_MISSING/_MALFORMED`, `PART_WITHOUT_CONTENT_TYPE`, `ROOT_RELS_MISSING`, `OFFICEDOCUMENT_MISSING/_DANGLING`, `RELS_MALFORMED`, `REL_TARGET_MISSING`, `XML_MALFORMED`, `R_REF_DANGLING`, `HYPERLINK_NO_TARGET`, `FOOTNOTE/ENDNOTE/COMMENT_REF_DANGLING`, `SECTPR_HEADER_REF_DANGLING`, `BODY_MISSING`; warnings `DUPLICATE_ENTRY`, `OVERRIDE_WITHOUT_PART`, `BOOKMARK_UNBALANCED`, `NUMID_DANGLING`, `STYLE_REF_DANGLING`, `SECTPR_NOT_LAST`, `NESTED_PACKAGE_INVALID`. Runs on input (baseline) and final output. A new error raises `RedactionError("OUTPUT_PACKAGE_INVALID")` in `run_redaction` (temp files discarded) and fails `scrub_metadata_only`; pre-existing issues are reported with `preexisting=True`. `MARCUT_PACKAGE_VALIDATION=warn` downgrades for debugging. `tests/scripts/run_metadata_matrix.py::validate_docx` is replaced by this.

## Session map (`probes/sessions.py`)
Order = `rsidRoot` then `w:rsids` file order (labeled heuristic), fallback document order. Walk story parts assigning global paragraph indices; per run attribute chars to `@w:rsidR` (or paragraph `rsidRDefault`), deleted chars to `@w:rsidDel`, `rsidRPr` changes; join `w:ins/w:del/w:move*` ids and authors/dates to sessions. Emit `paragraph_sessions_rle`, one aggregate observation (`setting="clean_rsids"`), one `CorrelationId` per rsid, timeline `session` events with `date_hint`. O(paragraphs + runs).

## Residual scan (`docx_pkg/residuals.py`)
Tokens from pre-scrub identities/locations/correlation ids and identity-category `before` values: names (tokens >= 4 chars, stoplist = `excluded-words.txt` + built-in English + OOXML local names), emails and local parts, usernames from `\Users\`, `/Users/`, `/home/`, `%USERPROFILE%`, UNC hosts, org strings and email domain labels, GUIDs, full paths/URLs >= 8 chars; surviving `rsid*` attributes are a structural residual when `clean_rsids` is on. Scan XML text/tail/attributes (xpath locator) and binary parts as ASCII + UTF-16LE with a 64 KiB overlap window, recursing into nested packages within caps. Tokens for disabled settings produce `info` residuals flagged `expected_preserved`. High-severity residuals for enabled settings also emit `RESIDUAL_IDENTITY_TOKENS_FOUND` and forensic finding `RESIDUAL_AFTER_SCRUB`.

## Architecture (Swift), macOS 14 floor confirmed in `Package.swift`

Files under `src/swift/MarcutApp/Sources/MarcutApp/`: `MetadataInventory.swift` (Codable mirror of `inventory_schema.py`; `TolerantStringEnum` protocol so unknown raw values decode to `.unknown`; all lists `decodeIfPresent ?? []`; timestamps kept as strings with lazy `Date?`), `MetadataInventoryStore.swift` (`@MainActor ObservableObject`; `Record{id: (documentID, kind: inspect|scrub|postScrubInspect), jsonURL, htmlURL, scrubbedOutputURL, header}`; `NSCache` LRU of 4 decoded inventories / 64 MB; reload from `jsonURL` off-main; `evict`/`clearAll` wired to the same places `FileAccessCoordinator.clearMetadataReportCache()` runs), and `MetadataExplorer/` with `MetadataExplorerViewModel` (pure `Analysis/*` reducers: `InventoryFilter`, `TimelineAnalyzer`, `RecommendedSettingsDeriver`, part-tree and session-strip builders), `MetadataExplorerWindow` (via a new `LifecycleUtils.openMetadataExplorerWindow`, same pattern as `openReportWindow` at `MarcutApp.swift:790-805`), `MetadataExplorerView` (`NavigationSplitView`), `Sections/*` (Overview, Identities, Timeline, Locations, Software, ContentLeakage, Sessions, Correlation, Package, Observations, ResidualsIntegrity, Warnings), `Components/*` (`SeverityBadge`, `SessionStripView` Canvas, `BipartiteLinkView` Canvas, `PartPreviewView`), `Security/ReportPathContainment.swift` and `ReportBurner` extracted from `ReportViewer.swift:214-237, 311-323, 344-398` and shared by both viewers.

Bridge: `PythonKitBridge.inspectMetadataAsync` (renamed `metadataReportOnlyAsync`, one-release forwarding shim) and `scrubMetadataOnlyAsync` return `MetadataInventoryBridgeResult{success, error, summary, inventory?, jsonPath, htmlPath}`; JSON decode moves outside the watchdog/GIL closure; payloads over 8 MB are loaded lazily from `jsonPath`; decode failure degrades to the HTML path with a `PK_INVENTORY_DECODE_FAILED` log (R3). Swift sets `MARCUT_INVENTORY_V2=1` and `MARCUT_ENABLE_DEEP_EXPLORER=1` in `applyMetadataSettingsEnvironment` (`DocumentRedactionViewModel.swift:1308`); both added to `pythonEnvKeys` (`PythonKitBridge.swift:985-995`) and `PythonBridge.swift:1082`. Delete `DocumentItem.metadataReport: [String: Any]` and `asDictionary`; row UI gets `inventoryHeaders` (severity pill, enables Explore).

Views: Overview (risk headline, integrity badge, severity stacked bar, eight category cards, action `SectorMark` ring for scrub, "what remains" list); Observations/Identities/Locations/Correlation/Residuals as sortable `Table`s with context menus; Timeline as Swift Charts `PointMark` per kind with created/modified `RuleMark`s, hover popover, Swift-side anomaly rules merged with Python `forensic_findings`; Sessions as a Canvas paragraph strip painted from `paragraph_sessions_rle` with per-session `BarMark` legend and excerpt popovers; Identities as bipartite Canvas links plus table fallback; Package as `OutlineGroup` tree with diff badges, Before/After toggle, `.inspector` with text preview or raster image + ImageIO property table (raster allow-list by magic bytes; SVG/EMF shown as text, never rendered).

Actions: Scrub with recommended settings (derive toggles from `preserved`/`report_only` observations >= medium via a `MetadataCleaningSettings.fieldRegistry` mapping `setting` -> keyPath; never turns anything off; sensitivity labels excluded unless explicitly checked; runs via a non-persisting `startMetadataScrub(overridingSettings:)`), Jump to setting (`MetadataCleaningSheet(initialFocusKey:)` switching to Custom, expanding the group, scrolling to the anchor id), Copy, Reveal part text (containment-checked), Export HTML (existing), Export JSON (byte copy), Burn (shared `ReportBurner` + store evict), Open scrubbed output (through `FileAccessCoordinator` scope), Re-inspect scrubbed output (third record kind shown as "Verification").

Settings sheet: two new groups "Fingerprints & Identifiers" and "Container & Nested Content" built from `fieldRegistry` (`pythonKey`, `codingKey`, `keyPath`, `group`, `label`, `anchorID`); legacy six groups migrate opportunistically. Parity: `scripts/dump_metadata_settings_keys.py --write|--check` produces `Tests/MarcutAppTests/Fixtures/metadata_settings_keys.json` (add `resources:` to the test target), Python `tests/test_settings_swift_parity.py` parses the Swift `CodingKeys`, Swift `testSettingsRegistryMatchesPythonKeyFixture`; `--check` runs in `.github/workflows/ci.yml` and `scripts/release_preflight.sh`.

## Phasing (each PR independently reviewed, full suites green)

| PR | Side | Content | Depends |
|---|---|---|---|
| P1 | Py | `opc/` core, `inventory_schema.py`, `ScrubReport.inventory`, `probes/base,registry` + specs for all 71 settings with `OBJECT_GRAPH_DELEGATES`, `LegacyZipProbe`, plan/stream restructure of `rewrite_docx_zip` (byte-identical, golden unchanged), `build_inventory()` (observations, identities, timeline, locations, fingerprint, package, diff from existing data), `marcut inspect`, B1 fix, F16 warnings, Swift parity test, ADR 0001, `docs/design/metadata_inventory_v2.md` | -- |
| S1 | Swift | `MetadataInventory.swift`, `MetadataInventoryStore`, bridge rename + env keys, delete `[String: Any]` flattening, decode fixtures (real P1 output), tests | P1 |
| P2 | Py | `opc/finalize.py`, `opc/validate.py`, `normalize_container`, `_finalize_container` + `_source_zip_infos`, pipeline validation fail-on-new-errors, `docx_revisions` gaps + `anonymize_revision_authors`, `probes/revisions.py`, matrix harness on validator, ADR 0002, golden re-baseline (order/declaration only) | P1 |
| S2 | Swift | Explorer window shell, sidebar, Overview, Observations table, filters/search, Warnings, Residuals & Integrity, entry points (row button, Extract auto-open, `⌘⇧E`), `ReportPathContainment`/`ReportBurner` extraction, Burn/Export | S1 |
| P3 | Py | `binary/` raster: reader, jpeg, png, gif, tiff/wdp, webp, icc; `probes/media.py`; `clean_image_exif` deepening; `replace_unparseable_media`; hypothesis suite; ADR 0003; perf test extension | P1 |
| S3 | Swift | Identities, Timeline (Charts + analyzer), Locations, Software, Correlation, Content Leakage sections | S2, P1 |
| P4 | Py | `binary/` svg, emf/wmf, cfb, pdf_info; `probes/embeddings.py`; `scrub_nested_packages`; nested inventory recursion; explicit OLE part removal | P3 |
| P5 | Py | `probes/story.py` + settings `clean_bookmarks_auto, clean_identity_fields, clean_field_caches, clean_editor_permissions, clean_para_ids, clean_original_filenames, clean_hidden_paste_provenance, clean_alt_chunks`; kitchen sink v2 + goldens | P2 |
| S4 | Swift | Package tree, diff badges, Before/After, inspector previews, Reveal part, Open scrubbed output, Re-inspect | S2, P2 |
| P6 | Py | `probes/settings_part, styles_fonts_theme, numbering, websettings, comments, glossary, charts_diagrams, webextensions, container, docprops` + settings `clean_dublin_core_extended, clean_people_identities, clean_editor_state, clean_style_fingerprint, clean_font_fingerprint, clean_theme_identity, clean_numbering_ids, clean_sensitivity_labels, clean_web_extensions, clean_chart_caches`; deepened existing fields | P2 |
| P7 | Py | `probes/sessions.py`, `residuals.py`, content_leakage aggregation (SmartArt/altChunk gap flags), new forensic findings, leak-corpus eval, matrix residual column | P5, P6 |
| S5 | Swift | Sessions section (strip, bars, excerpts) | S2, P7 |
| S6 | Swift | 22 new fields, groups 7/8, `fieldRegistry`, upgrade-safe `init(from:)`, Recommended settings, Jump to setting, parity fixture + CI hook | P5, P6 |
| P8 | Py | `legacy_groups_from_inventory()`, delete `_read_metadata_values` capture and the groups table, `report_html` reads the inventory, shrink `OBJECT_GRAPH_DELEGATES`, generated `docs/METADATA_HARDENING.md`, INDEX/CHANGELOG/CLAUDE.md/USER_GUIDE | P7 |
| S7 | Swift | USER_GUIDE explorer section, TECHNICAL_ARCHITECTURE, INDEX, CHANGELOG, `docs/design/metadata_explorer_native.md` | S6 |
| P9 (stretch) | Py | SmartArt redaction coverage in `DocumentIndex` (`dgm:pt//a:t`, `dsp:txBody//a:t`, plain replace with `SMARTART_REDACTED_WITHOUT_TRACKING` warning) | P7 |

Contract freeze: `inventory_version=2` is frozen at P1. Later Python PRs only add probe ids, glossary keys, setting names, and enum members, recorded as additive in the design doc's status block; Swift tolerant enums absorb them.

## Risks
- R1 Registry restructure changes output bytes. Golden harness + `test_metadata_scrubbing.py` gate P1 to byte-identical.
- R2 Persisted Maximum preset decodes as Custom after new fields. Legacy-preset-first defaulting with a fixture test.
- R3 `clean_doc_security` deepening removes document protection (unlocks forms/restrictions). Default on; documented, warning emitted, observation shows the action.
- R4 `clean_custom_properties` now preserves `MSIP_Label_*` unless labels are opted in. Documented; warning `SENSITIVITY_LABEL_RETAINED`.
- R5 Fail-closed validation could block outputs Word would open. Baseline comparison, only new errors fail, `MARCUT_PACKAGE_VALIDATION=warn` escape hatch.
- R6 In-place binary scrubs (TIFF/ICC/CFB/PDF) corrupting files. Property tests (re-parse, same length, payload identical); any doubt -> `unsupported`, bytes untouched.
- R7 Residual false positives from short names. Stoplist, min length 4, `expected_preserved` labeling.
- R8 Inventory size and scan time on media-heavy batches. Byte/count budgets, header-only Swift records, LRU, perf tests extended.
- R9 Deep explorer exports up to 10 MB per report into the container. Existing budget, Burn, and open/close clearing cover cleanup.
- R10 Untrusted bytes rendered in the explorer. No WebView, raster allow-list by magic bytes, `NSImage(data:)` only, containment on every path.

## Verification
- Python: `PYTHONPATH=src/python python3 -m pytest -q` green per PR; new suites `test_opc_package`, `test_package_validator`, `test_container_normalization` (asserts no entry carries the current year on a `run_redaction` output), `test_probe_registry` (parity), `test_inventory_schema`, `test_settings_swift_parity`, `test_binary_parsers(_property)`, per-probe suites, `test_session_map`, `test_residual_scan`, `test_docx_revisions_gaps`, `test_leak_corpus` (maximum + labels opt-in -> zero residuals, integrity ok, python-docx reopens output; balanced -> only `expected_preserved` residuals), `test_cli_inspect`, `test_metadata_hardening_doc` (generated table matches registry), `test_large_docx_performance::test_inspect_peak_memory_bounded`.
- Matrix: `tests/scripts/run_metadata_matrix.py` over `sample-files/` with validator + residual column; every single-setting toggle produces a valid package.
- Swift: `swift test --package-path src/swift/MarcutApp` with decode fixtures (incl. unknown enum cases), store, filter/analyzer reducers, recommended-settings derivation, containment, settings-parity fixture; `scripts/dump_metadata_settings_keys.py --check` in CI and `release_preflight.sh`.
- Manual: build the app, run Extract Metadata on `sample-files/Preservation Letter track changes.docx` (people.xml + revisions) and `SOW 4MB.docx` (custom props, embedded fonts); open the explorer, verify Identities/Timeline/Sessions populate, run Scrub with recommended settings, Re-inspect shows zero residuals, output opens in Word.
- Docs sync: `/docs-sync update --staged` before each commit; INDEX lines for the design doc, three ADRs, and regenerated `METADATA_HARDENING.md`.
