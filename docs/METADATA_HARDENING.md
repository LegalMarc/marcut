# Metadata Hardening Implementation Guide

> **Version:** 1.1  
> **Date:** July 2026  
> **Status:** Complete (104 fixes implemented); size-budget hardening added under the T9 remediation ticket

## Overview

This document describes the comprehensive metadata redaction and hardening system implemented in Marcut. The system provides 104 distinct metadata cleaning operations to protect document privacy and prevent information leakage.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    scrub_metadata()                          │
│  ┌─────────────────────────────────────────────────────┐    │
│  │           MetadataCleaningSettings                   │    │
│  │  (104 boolean flags controlling each operation)      │    │
│  └─────────────────────────────────────────────────────┘    │
│                          │                                   │
│                          ▼                                   │
│  ┌─────────────────────────────────────────────────────┐    │
│  │             104 Helper Methods                       │    │
│  │  _clean_author(), _clean_exif(), _clean_paths()...  │    │
│  └─────────────────────────────────────────────────────┘    │
│                          │                                   │
│                          ▼                                   │
│  ┌─────────────────────────────────────────────────────┐    │
│  │           MetadataCleaningReport                     │    │
│  │  - items_cleaned, items_remaining                    │    │
│  │  - embedded_docs_found, warnings                     │    │
│  └─────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────┘
```

## Cleaning Categories

### Tier 1: Core Metadata (Fixes 1-8)
| Fix | Target | Description |
|-----|--------|-------------|
| 1 | Footnotes/Endnotes | Extend hyperlink flattening to footnotes |
| 2 | Header/Footer rels | Clean relationships in headers/footers |
| 3 | Alt Text | Remove descriptive text from images |
| 4 | Comment refs | Remove comment reference elements |
| 5 | Doc Variables/GUID | Clean document variables and unique ID |
| 6 | Proof State | Deduplicate spell/grammar state elements |
| 7 | OLE rels | Collect and remove OLE object relationships |
| 8 | Track Changes | Make track change acceptance configurable |

### Tier 2: Advanced (Fixes 9-16)
- Image relationship removal
- Footnote hyperlink flattening
- Alt text in footnotes/endnotes
- Custom XML extension cleanup
- Template attachment removal
- Embedded fonts removal
- Printer settings cleanup
- Fast save data handling

### Tier 3: Expert (Fixes 17-24)
- Field codes (AUTHOR, FILENAME, etc.)
- People.xml removal
- WebSettings cleanup
- Document protection hash removal
- Extended properties cleanup
- Bookmark name anonymization
- Form field cleanup
- Custom style handling

### Tier 4: Deep (Fixes 25-32)
- Numbering definitions
- Comments Extended/IDs
- Chart data cleanup
- Compatibility settings
- Data bindings
- Mail merge cleanup
- Theme names
- Latent styles

### Tier 5: Forensic (Fixes 33-40)
- Section properties
- Document grid
- Font table
- Footnote/Endnote properties
- Settings RSIDs
- Active writing style
- Zoom/view settings
- Default tab stops

### Tier 6: ID Fingerprint (Fixes 41-48)
- Paragraph IDs
- Text IDs
- SDT IDs
- Drawing IDs
- Annotation IDs
- Custom XML item props
- Footnote separators
- Move tracking

### Tier 7: Content Cache (Fixes 49-56)
- SEQ fields
- TOC cached data
- Cross-reference cached text
- Bibliography sources
- Document defaults
- Style hierarchy references
- Alternate content fallbacks
- Math equation IDs

### Tier 8: Document Structure (Fixes 57-64)
- Glossary document entries
- Subdocument references
- Frame properties
- Table properties
- List override IDs
- Smart tag data
- Document background
- VBA project references

### Tier 9: High-Risk Path Leakage (Fixes 65-72)
| Fix | Target | Risk Level |
|-----|--------|------------|
| 65 | External link paths | 🔴 High |
| 66 | UNC network paths | 🔴 High |
| 67 | User profile paths | 🔴 High |
| 68 | Internal URLs | 🔴 High |
| 69 | OLE source paths | 🔴 High |
| 70 | Data connection files | 🟠 Medium |
| 71 | Custom XML schema URIs | 🟠 Medium |
| 72 | Recent files tracking | 🟠 Medium |

### Tier 10: Security & Classification (Fixes 73-76)
- Digital signature remnants
- Encryption properties
- Document classification labels (MSIP)
- Rights management data (IRM/DRM)

### Tier 11: Document Origin (Fixes 77-80)
- Source URL (HyperlinkBase)
- Original filename tracking
- Creation location metadata
- Version/revision history

### Tier 12: Embedded Content (Fixes 81-84)
- Embedded spreadsheet metadata
- Embedded presentation metadata
- Embedded diagram attributes
- Ink annotation data

### Tier 13: Formatting (Fixes 85-88)
- Conditional formatting rules
- Data validation formulas
- Named range definitions
- Pivot cache data

### Tier 14: Miscellaneous (Fixes 89-96)
- Document thumbnail
- Custom ribbon/UI extensions
- Keyboard customizations
- Macro button bindings
- Content type normalization
- Relationship ordering
- XML declaration cleanup
- Zip file comments

### Tier 15: Critical Risk (Fixes 97-104)
| Fix | Target | Implementation |
|-----|--------|----------------|
| 97 | **Image metadata** | Strips Exif/XMP/IPTC/GPS/comments and ICC identity from JPEG, PNG, GIF, TIFF, HD Photo and WebP |
| 98 | Revision authors | Anonymizes w:author attributes |
| 99 | Style names | Renames identifying style names |
| 100 | Hyperlink tooltips | Removes tooltip attributes |
| 101 | Chart labels | Cleans identifying patterns only |
| 102 | Language settings | Removes locale fingerprints |
| 103 | Form defaults | Clears pre-filled values |
| 104 | ActiveX | Removes control elements |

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
All 104 cleaning operations enabled. Use for documents requiring complete metadata removal.

### Balanced (Recommended)
Cleans identifying metadata while preserving document formatting and functionality.

**Cleaned (ON):**
- Author, company, manager, last modified by
- Comments, keywords, subject, title
- Custom properties, document GUID, RSIDs
- Track changes, review comments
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
| `scrub_nested_packages` | ON | ON | OFF | Cleans *inside* an embedded object that stays in the document: an OLE Compound File's property sets (author, last author, company, manager, timestamps, application), its `Ole10Native` original and temporary file paths and its `CompObj` user type, all overwritten in place at the same length; an embedded PDF's `/Info` dictionary and XMP packets, likewise; and a nested Office package (a `.docx`/`.xlsx`/`.pptx` stored as a part, or inside the Compound File's `Package` stream), which is re-entered and run through the same scrub and container normalizer as the outer document. Depth and size are bounded by `MARCUT_NESTED_PACKAGE_MAX_DEPTH` (2) and `MARCUT_NESTED_PACKAGE_MAX_BYTES` (32 MiB); each cap emits its own warning. Complements `clean_ole_objects`, which removes the object outright -- this one is about what an object you keep is carrying. See `docs/adr/0003-fail-closed-binary-parsers.md`. | `--no-scrub-nested-packages` / `--scrub-nested-packages` |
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
| `clean_chart_caches` | ON | **OFF** | OFF | Removes a chart's *source*: the `c:f` formulas naming the worksheet and range each series came from, `c:externalData` together with the cached workbook part and its relationship, and `c:userShapes` external references -- plus the `cx:f`/`cx:externalData` of a modern chartEx part. `c:numCache` is deliberately kept: it holds the plotted values, and a chart without it renders empty. Distinct from `clean_chart_labels`, which is about the cached label *text*. | `--no-clean-chart-caches` / `--clean-chart-caches` |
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
SmartArt text in `word/diagrams/data*.xml`, which the redaction pipeline
does not scan at all -- it is flagged `SMARTART_NOT_SCANNED` and listed in
the inventory's `content_leakage`, alongside hidden text, deleted text,
field caches, altChunk content and web-video embeds. That list is capped
by `MARCUT_INVENTORY_MAX_LEAKS` (500).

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

## Metadata Cleaning Report

The `scrub_metadata()` function returns a `MetadataCleaningReport` object:

```python
@dataclass
class MetadataCleaningReport:
    items_cleaned: List[str]        # What was cleaned
    items_remaining: List[str]      # What couldn't be cleaned
    embedded_docs_found: List[str]  # Docs needing recursive cleaning
    warnings: List[str]             # Issues encountered
```

### Output Formats

**JSON (for API integration):**
```python
report.to_dict()
```

**Human-readable text:**
```python
report.to_text()
```

Example output:
```
=== Metadata Cleaning Report ===

✅ CLEANED (14 items):
   • Author info
   • Company
   • Manager
   • Image EXIF data

📎 EMBEDDED DOCUMENTS (need recursive cleaning):
   • Embedded Excel Spreadsheet at document body

Summary: 14 cleaned, 0 remaining, 1 embedded docs
```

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

Under the hood, `cli.py` collects `--metadata-args`, `--metadata-preset`, and `--metadata-settings-json`, plus any of the individual `--no-clean-*` / `--clean-*` override flags passed directly (these are hidden/`argparse.SUPPRESS`'d convenience flags, not documented top-level switches), joins them, and exports the result as the `MARCUT_METADATA_ARGS` (and `MARCUT_METADATA_PRESET` / `MARCUT_METADATA_SETTINGS_JSON`) environment variable(s) before invoking the redaction pipeline. The pipeline and `docx_pkg/settings.py` (re-exported by `docx_io.py`, now a thin backward-compatibility shim over the `docx_pkg` package) read those environment variables, not command-line flags directly.

Available `--no-clean-*` / `--clean-*` override flags include:
- `--no-clean-company`, `--no-clean-author`
- `--no-clean-exif`, `--no-clean-thumbnails`
- `--no-clean-ext-links`, `--no-clean-unc-paths`
- `--no-clean-style-names`, `--no-clean-chart-labels`
- `--no-normalize-container`, `--no-anonymize-revision-authors` (the two settings that do not clean a field; note the flag name is `--no-<verb>-...`, not `--no-clean-...`)
- And more, one pair per entry in `docx_pkg/settings.py`'s `CLI_ARG_PAIRS` (re-exported by `docx_io.py`; backs all 93 settings)

The enabling counterpart of any disabling flag is that flag with `no-`
removed, derived once by `docx_pkg/settings.py::positive_flag_for` so a flag
outside the `--no-clean-` convention cannot register its positive form as a
duplicate of its negative one.

## Metadata & Report Size Budgets (T9 Remediation)

To prevent pathologically large or adversarial documents (e.g. huge embedded binaries, enormous XML text runs, or thousands of custom properties) from producing unbounded memory usage or multi-hundred-MB JSON/HTML reports, `src/python/marcut/pipeline.py` enforces a set of size budgets during metadata capture and report generation. All limits are configurable via environment variables and default to sane, generous values; a limit of `0` disables that particular cap.

| Env Var | Default | Effect |
|---------|---------|--------|
| `MARCUT_METADATA_CAPTURE_MAX_STRING_CHARS` | 20,000 chars | Caps the length of any single metadata text/XML value captured for before/after forensic comparison. Longer values are stored as a truncated `{preview, truncated, original_chars, limit_chars}` object instead, and a `METADATA_CAPTURE_TEXT_TRUNCATED` warning is recorded. |
| `MARCUT_METADATA_REPORT_MAX_STRING_CHARS` | 20,000 chars | Same truncation behavior, applied when serializing values into the final JSON/HTML report (`_serialize_value`), recorded as `METADATA_REPORT_VALUE_TRUNCATED`. |
| `MARCUT_METADATA_REPORT_MAX_LIST_ITEMS` | 200 items | Caps how many items from a list-valued metadata field are serialized into the report. |
| `MARCUT_METADATA_REPORT_MAX_DICT_ITEMS` | 200 items | Caps how many key/value pairs from a dict-valued metadata field are serialized into the report. |
| `MARCUT_REPORT_EXPORT_MAX_PART_BYTES` | 2 MiB (2 * 1024 * 1024) | Skips exporting/capturing any single embedded binary part (image, font, OLE object, etc.) larger than this, recording a `FORENSIC_BINARY_EXPORT_PART_LIMIT` warning. |
| `MARCUT_REPORT_EXPORT_MAX_BYTES` | 10 MiB (10 * 1024 * 1024) | Caps the total bytes of embedded binaries exported to the report's `binaries/` directory across the whole document; export stops once the running total would exceed this, recording `FORENSIC_BINARY_EXPORT_TOTAL_LIMIT`. |

Binary/forensic exports are opt-in and gated separately from the size budgets above:

| Env Var | Default | Effect |
|---------|---------|--------|
| `MARCUT_ENABLE_FORENSIC_EXPORTS` | disabled | Enables writing embedded binary parts (images, fonts, OLE objects, etc.) and the forensic "deep explorer" view to disk under the report directory. |
| `MARCUT_ENABLE_BINARY_EXPORTS` | disabled | Alias/equivalent trigger for binary export - either variable being truthy enables binary export (`_metadata_env_enabled("MARCUT_ENABLE_FORENSIC_EXPORTS") or _metadata_env_enabled("MARCUT_ENABLE_BINARY_EXPORTS")`). |

When binary parts exist but forensic/binary exports are **not** enabled, the report records a `FORENSIC_BINARY_EXPORTS_DISABLED` informational warning instead of silently dropping the data, so it's clear from the report itself that binaries were present but not written to disk.

Related, less commonly needed knobs also gated by the same forensic-export flags: `MARCUT_REPORT_EXPORT_MAX_COUNT` (default 50 - max number of exported binary parts) and the deep-explorer-specific `MARCUT_ENABLE_DEEP_EXPLORER`, `MARCUT_DEEP_EXPLORER_MAX_PARTS` (100), `MARCUT_DEEP_EXPLORER_MAX_BYTES` (10 MiB), `MARCUT_DEEP_EXPLORER_MAX_PART_BYTES` (512 KiB), and `MARCUT_DEEP_EXPLORER_MAX_TEXT_CHARS` (20,000).

## Safety Measures

### Corruption Prevention
1. **PNG color profiles preserved** - sRGB, gAMA, iCCP chunks kept
2. **Chart labels pattern-based** - Only identifying text replaced
3. **Ink annotations namespace-specific** - Uses proper MS Ink namespace
4. **Style names preserve styleId** - Only display name changed
5. **All operations wrapped in try/except** - Failures don't crash

### Word Compatibility Safeguards (2025-12)
1. **Core properties normalized** - cleaned core fields are removed from `docProps/core.xml` instead of leaving empty nodes that trigger repair prompts.
2. **App properties removed, not blanked** - `Template`, `Application`, `AppVersion`, `Company`, and `Manager` are deleted when cleaned to avoid invalid extended-property states.
3. **Root relationships normalized** - `_rels/.rels` now enforces the canonical core-properties relationship and removes legacy duplicates.
4. **Duplicate ZIP parts removed** - the post-save rewrite keeps only the last entry for each part name (fixes duplicate `docProps/core.xml` entries seen in LibreOffice-origin files).

### Validation
- Embedded document detection (XLSX, PPTX, DOCX)
- Remaining metadata detection
- Warning collection for issues

## Files Modified

| File | Changes |
|------|---------|
| `docx_pkg/settings.py` (re-exported by `docx_io.py`, now a thin backward-compatibility shim) | 93 settings, one `ProbeSpec` per field in `docx_pkg/probes/registry.py`, report class |
| `MetadataCleaningSettings.swift` | Swift settings mirror, CLI mappings, presets |

## Future Considerations

### Not Yet Implemented
- BMP (carries no metadata block of its own) and any raster format not listed in the table above: reported, never rewritten
- `w:commentReference` removal is still performed on the object graph rather than in the stream pass, so a raw `rewrite_docx_zip()` that removes the comments parts leaves the references behind. The full pipeline runs the object-graph pass first, so shipped output is unaffected; moving it is the same change `clean_headers_footers` received in P6.

Retired in P6 (these entries described work that has since shipped): the
chart-label scrub is no longer pattern-based across every `}v`/`}t`, ink
cleanup is no longer a namespace-prefix match, and the settings/style/font/
theme/numbering fingerprint surfaces listed as future work now have
settings of their own in the table above.

### Recommended Testing
1. Run on various real-world documents
2. Verify visual appearance unchanged
3. Check Word can open without repair prompts
4. Validate with Office file validators
