# Metadata inventory v2

Status: **Phases P1, S1, P2, P3, P4, P5, P6, P7, P8 and P9 implemented; the P4 review
(F1-F14, Q2), the P5 fix pass (A-G, Q1), the P5 review closure
(F1-F15), the P6 review closure (F1-F11, D1, Q1), the P7 review closure
(F1-F11, below), the seven queued follow-ups (Q1-Q7), the two P5
follow-ups (NF1, NF2) and the final Python fix pass (the P7 and P8 review
items P7-N1/N2/N3, P8-F1 through P8-F8, and the P9 review items) and the
closing review (N1-N3) are
closed**. The final pass also fixed one shipped defect of its own, in the
same family as the P5/P6 namespace bugs: `dsp:`, the whole body of
`word/diagrams/drawing*.xml`, was classed as a Microsoft extension, so
`clean_microsoft_extension_xml` deleted the visible half of every SmartArt
graphic from a scrubbed document. The closing review found the third of
that family and closed it the same way: an `mc:AlternateContent` with a
`mc:Choice` and no `mc:Fallback` -- legal MCE, emitted by several non-Word
producers -- had its container deleted by `clean_alternate_content` and its
`wps:`/`wpg:`/`wpc:` subtree deleted by `clean_microsoft_extension_xml`,
losing a text box's visible text under the shipped defaults. The choice is
promoted in place now, with an `ALTERNATE_CONTENT_NO_FALLBACK` warning, and
those three namespaces are content (N1). N2 pinned
`scripts/release_preflight.sh`'s header step list against the `run_step`
sequence it had drifted from; N3 moved `hardening.py`'s two
`word/comments.xml` parses onto the entity-disabled parser. P8 is the last Python phase: the
legacy metadata capture (`pipeline._read_metadata_values` and the
eighty-eight-row report table it fed) is deleted and the scrub report's
groups are derived from the one inventory
(`marcut/legacy_report.py`); `OBJECT_GRAPH_DELEGATES` shrinks 47 -> 10 (13 at P8, three more in the
final fix pass), with
docProps and `word/settings.xml` moving into stream probes byte-identically;
and `docs/METADATA_HARDENING.md`'s probe table is generated from the registry
(`scripts/gen_metadata_inventory_doc.py`). See "P8: the legacy capture, the
delegate map, and the generated doc" below. P9, the stretch phase, is
implemented: SmartArt text is indexed and redacted (see "P9: SmartArt
redaction coverage" below). S7 (the Swift docs) is done:
`docs/design/metadata_explorer_native.md` is the condensed Swift design
record, and `docs/USER_GUIDE.md`, `docs/TECHNICAL_ARCHITECTURE.md`, `CLAUDE.md`
and the INDEX carry the explorer and the settings mirror. Every phase of the
plan has landed. P7 closes the last three empty sections of the
contract: `sessions` (`probes/sessions.py`, the rsid session map with its
run-length-encoded paragraph strip and one excerpt per session),
`correlation_ids` (a new `ProbeFinding.correlation_values` channel wired
through every probe that already reads an identifier, plus
`container.embedded_identifiers` for the two nothing read at all) and
`residuals` (`docx_pkg/residuals.py`, which takes the identity tokens the
*input* revealed and greps the *output* for them, XML and binary, nested
packages included). It also adds six package-level forensic heuristics
(`probes/fingerprint.py`) and the leak-corpus eval (`tests/test_leak_corpus.py`)
that plants twenty-six tokens on every metadata surface and proves,
independently of the scanner, that `maximum` leaves none of them behind.
The P5 fix pass
found one bug that predates this whole branch and shipped:
`zip_postprocess`'s namespace allow-list listed ten namespaces and
everything else was removed, so `clean_nonstandard_xml` (the dataclass
default, and the `maximum` preset) deleted every picture, chart, SmartArt
diagram, equation and VML shape from the document -- the allow-list is now
complete and lives in `opc/namespaces.py`, shared with the probe that
reports what those settings remove, and the predicate is a deny policy
over three namespace buckets. The deep explorer's nested-package walk read
every entry of every nested package before any budget applied (135 MB peak
on a 41 KB file); it is a generator that spends the budgets inside the
recursion now. The differential gate's F1 normalization was narrowed to
the relationships the rewrite actually removed and to the parts F1
rewrites; the object prune reuses `probes/media._replacement_target` so an
`mc:AlternateContent` pair yields one placeholder, and its swallowed
exception is reported as `OLE_REF_PRUNE_FAILED`. P5: the story-part probes
(`probes/story.py`) and the shared field parser (`docx_pkg/fields.py`),
the eight new settings that close the plan's F8 gap list
(`clean_bookmarks_auto`, `clean_identity_fields`, `clean_field_caches`,
`clean_editor_permissions`, `clean_para_ids`, `clean_original_filenames`,
`clean_hidden_paste_provenance`, `clean_alt_chunks`), the deepening of
`clean_hyperlink_urls` and `clean_spell_grammar_state`, the inventory's
`content_leakage` aggregation, and the kitchen-sink v2 fixture with its
two goldens -- see "Deviations from the plan (P5)" below. The P4 review
findings are closed; see the P4 review paragraphs below. P4: the vector and
container parsers (`binary/svg.py`, `binary/emf.py` + `binary/wmf.py`,
`binary/cfb.py`, `binary/pdf_info.py`), the embeddings probe
(`probes/embeddings.py`) with the new `scrub_nested_packages` setting and
its bounded nested-package recursion, and the two inventory fields the
Swift side found permanently empty (`PackagePart.export_path`,
`nested_depth`). P1: the OPC package layer
Status: **Phases P1, S1, P2, S2, S3, S4, S5, S6 and S7 implemented; the S2 review
(F1-F9, O1, O2, O4), its re-review (N1-N6), the S3 review (F1-F10, N4 residual),
the S4 and S5 reviews, the S6 review (F1-F4) and the S7 review (F1-F7: the residual-scan empty state, the explorer scrub's busy bail and settings persistence, the content-leakage empty state, and the doc corrections) are closed, as are the three S6 follow-ups (N1 the suite count, N2 the scrub gate's post-suspension re-check, N3 the snapshot/restore branch test)** -- every finding fixed with its own test, see the S2 and S3 sections
below for what changed. P1: the OPC package layer
(`docx_pkg/opc/`), the frozen v2 contract (`inventory_schema.py`), the probe
registry (`docx_pkg/probes/`) with a spec for all 75
`MetadataCleaningSettings` fields, the plan/stream restructure of
`rewrite_docx_zip()`, the inventory builder (`docx_pkg/inventory.py`), the
`marcut inspect` subcommand, the B1 ink-relationship fix and the F16 docProps
warnings. S1: the Swift data layer -- `MetadataInventory.swift`,
`MetadataInventoryStore.swift`, the bridge rename and typed result, and the
env gates. P2: deterministic container finalization (`opc/finalize.py`,
the `normalize_container` setting and `DocxMap._finalize_container`), the
package-integrity validator (`opc/validate.py`) wired fail-closed into
`run_redaction`/`scrub_metadata_only` against an input baseline, the F9
tracked-revision gaps in `docx_revisions.py`, and the
`anonymize_revision_authors` setting with its own probe
(`probes/revisions.py`) -- see
`docs/adr/0002-deterministic-container-normalization.md`. **The P1
re-review pass (N1-N10 plus the F11/N8, F2/N4, F5, N9 nits) is closed:**
the byte-budget size estimate tracks real content instead of a fixed
per-item guess that could skip shrinking a sample-heavy inventory (N1);
`OpcPackage.xml_of` refuses to decompress a part past a new
`MARCUT_OPC_XML_PARSE_MAX_BYTES` cap, and the software-fingerprint scan
uses `read_head` instead of a full decompress for its bounded byte scan
(N2); the large-DOCX performance gate uses an absolute peak-RSS bound plus
a dedicated XML-heavy-part case instead of a proportional-to-file-size
bound that caught nothing (N3); the B1 byte-identity exception is narrowed
to hyperlink-only `.rels` drift rather than waving through any difference
confined to that one part (N7); `_derive_action`'s dead `setting_enabled`
parameter and its caller's unreachable `Action.NOT_PRESENT` guard are
removed (F11/N8); every `*_CLEAN_FAILED` except-block in `hardening.py`
records a `ScrubAction FAILED` under the setting's owning probe spec(s),
`LegacyZipProbe` attributes its removals/transforms to the same, and
`build_inventory` warns `SCRUB_ACTION_UNMATCHED` when a recorded action
matches no spec (F2/N4); `assert_parity`'s delegate-reference check walks
the AST for a real `settings.<name>` attribute load instead of scanning
raw source text, which could match a docstring or conflate
`clean_language` with `clean_language_settings` (F5); and
`_build_observations` prefers a `FAILED` `ScrubAction` over an earlier
non-`FAILED` one for the same spec/part (N9), alongside the nits (a
duplicated sample payload in `story._count_findings`, locator-qualified
fallback explanations so probes sharing one coarse surface stay
distinguishable, and a corrected `CHANGELOG` combination count). **The P2
review pass (F1-F5, F7, F8/F10, Q2) is closed:** `RevisionWriter` stamps
the canonical `1980-01-01T00:00:00Z` sentinel on Marcut's own
`w:ins`/`w:del` marks when `normalize_container` is on instead of
`datetime.now()` unconditionally, which had falsified ADR 0002's
byte-identity claim on every output (F1); `word/people.xml`'s
`w15:person`/`w15:presenceInfo` (an AAD `w15:userId`) is anonymized by
`anonymize_revision_authors`, a second author-identity surface
`_AUTHORED_QNAMES` never covered (F2); `DocxMap.refinalize_container`
re-runs the restore-or-normalize finalizer after the post-save
accept-revisions rewrite in `_finalize_and_write`, which otherwise
un-canonicalized `external_attr` and reverted re-serialized parts'
declaration (F3); `scrub_metadata_only` validates against the live
`dm.warnings` list instead of a copy that silently dropped
`INPUT_PACKAGE_INVALID`/`PACKAGE_VALIDATION_FAILED`/warn-mode
`OUTPUT_PACKAGE_INVALID` (F4); `docx_revisions.REVISION_PART_PATTERNS`
covers `word/glossary/*`, which `clean_track_changes`'s accept pass had
never selected even though the anonymization probe already did (F5);
`normalize_container` prunes a dangling `Override` (a part a scrub
removed) alongside the `Default` entries it already pruned (F7); the ADR
0002 byte-identity claim is annotated with the F1 fix and its pinning
test, and `restore_entry_metadata`'s docstring now states it drops every
entry's ZIP extra field and why (F8/F10); and a dropped
`w:cellDel`/`w:cellMerge` marker emits `TABLE_REVISION_ACCEPTED_AS_MARKER`
instead of silently diverging from what Word's own accept-all would do
(Q2). F6 (case-variant sibling-part renaming), F9
(`revisions.authorship`/`story.track_changes` row duplication -- an S3
rendering decision) and F11 (`preserve_authors` matching on display name)
are deliberately deferred; see "Deferred from the P2 review" below.
**P3 is landed:** the raster half of `docx_pkg/binary/` (JPEG, PNG, GIF,
TIFF/HD Photo, WebP, ICC, on a bounds-checked reader), `probes/media.py`
rewritten to own image inspection *and* scrubbing for all formats wherever a
picture lives, the `clean_image_exif` deepening (the JPEG/PNG branch is gone
from `LegacyZipProbe`, which is one setting smaller), the new
`replace_unparseable_media` setting and its quarantine path, and
`pipeline._read_metadata_values`'s image sniff replaced by the same parsers
-- see `docs/adr/0003-fail-closed-binary-parsers.md`. **The combined P1-P3
review pass (N1-N11, P3-Q1) is closed:** every raw or parsed read of an
XML-ish part -- `[Content_Types].xml`, every `.rels` part, and
`document.xml` -- is now checked against `ZipInfo.file_size` *before*
`ZipFile.read`/`ZipFile.open` runs, not just the parts `xml_of` already
bounded; a refused part is recorded on `oversized_xml_parts` and
`opc/validate.py` routes its own content-types/rels reads through the same
bounded reader (`OpcPackage.read_part_bounded`) instead of the unbounded
`read_part` (N1). `MARCUT_OPC_XML_PARSE_MAX_BYTES`'s default drops from 64
MiB to 16 MiB (a part's parsed lxml tree costs several times its raw
bytes, so the cap needs more margin against real memory), and a new
cumulative-per-package cap, `MARCUT_OPC_XML_PARSE_TOTAL_MAX_BYTES` (default
64 MiB), bounds the sum of every part decompressed/parsed across one
`OpcPackage`, not just the largest one (N2). `opc/validate.py` reports a
part it refused to parse as too large with its own `XML_PART_TOO_LARGE`
WARNING and skips that part's downstream checks, instead of folding it into
`XML_MALFORMED`/`BODY_MISSING` -- a valid, merely oversized `document.xml`
no longer fails the fail-closed gate (N3). `OpcPackage.pinned_parts()` (a
context manager) plus `memoizable_parts()` (story parts + `settings.xml`/
`styles.xml`) force a part into the XML cache for the duration of one
`build_inventory`/`validate_package` call regardless of the 2 MiB default
part-cache cap, so a large `document.xml` is parsed once per call instead
of once per probe/check that reads it (N4). `_cheap_size_estimate` now
sums `text_excerpt` lengths (previously ignored, and able to carry far more
bytes than the flat 150-bytes/part guess it was estimated alongside), and
`_apply_byte_budget`'s first drop step clears excerpts alongside per-part
ZIP metadata (N5). `_attach_inventory` merges `build_inventory`'s own
warnings (`INVENTORY_PART_TOO_LARGE`, `INVENTORY_OVER_BUDGET`,
`SCRUB_ACTION_UNMATCHED`, every truncation warning) back onto
`report["warnings"]` instead of leaving them only in
`report["inventory"]["warnings"]`, which `marcut inspect` never read;
`run_inspect` now exits `3` (documented in `--help` and
`docs/USER_GUIDE.md`) when any part was skipped as oversized (N6).
`metadata_report_only` skips the legacy, unbounded `DocxMap.load()` +
`_read_metadata_values()` capture -- warning `LEGACY_CAPTURE_SKIPPED_OVERSIZED`
-- when any story part's raw size exceeds the parse cap, and still produces
the v2 inventory either way; a 50 MB `document.xml` had made that capture
alone exceed 300 s (N7). `docs/TECHNICAL_ARCHITECTURE.md` no longer claims
the app "always sets" `MARCUT_INVENTORY_V2`/`MARCUT_ENABLE_DEEP_EXPLORER`;
it now names the two bridge calls that pass them as per-operation
`extraEnv` (`inspectMetadataAsync`, `scrubMetadataOnlyAsync`) and states
that the redact/share paths never carry the deep-explorer flag, since that
would export unredacted source parts beside the output (N8).
`docs/METADATA_HARDENING.md` and `docs/USER_GUIDE.md` now document the
1980-01-01 sentinel's user-visible effect (Marcut's own revision marks show
that date in Word's Review pane; the author is unaffected) alongside the
two P2 settings and `marcut inspect` (N9). Stale counts are corrected:
ADR 0001 and `docs/METADATA_HARDENING.md` now say 74 settings (P3 added
`replace_unparseable_media`) and three transitional maps (including
`EXTERNAL_DELEGATES`), and `CLAUDE.md`'s test count is refreshed (N10).
`pipeline._perform_forensic_analysis`'s eight heuristics each carry a
stable `code` (e.g. `REVISION_TIME_MISMATCH`, `AUTHOR_MISMATCH`), and
`build_inventory` routes the same list into `inventory.forensic_findings`
(previously hardcoded to `[]`) at all three call sites instead of only
`report["forensic_findings"]` at the root (N11). `zip_postprocess.py`'s
`_update_content_types` derives its `Override` tag from the root
`<Types>` element's own namespace instead of an unqualified
`root.findall("Override")`, which never matched a real, namespaced
`[Content_Types].xml` -- every legacy part a `clean_*` setting removed left
its `Override` entry dangling on every real DOCX (P3-Q1). The differential
byte-identity gate (`tests/test_zip_rewrite_differential.py`) is extended,
not the frozen `tests/legacy/zip_postprocess_pre_p1.py` copy it runs
against: a narrow, bytes-driven exception recognizes exactly the case
where the new side correctly pruned a stale `Override` the old side still
carries, verified against the rewritten package's actual part list rather
than trusted on the setting name alone.
**The P3 fix pass (F1-F15) is closed.** Five were correctness bugs in the
raster parsers: `tiff.strip` zero-filled a removed entry's out-of-line
value without checking what else lived there, so a file aiming `Artist` at
the strip data had its pixels destroyed while the strip reported success
-- removals are now checked against the retained IFDs, their kept values
and the extents `StripOffsets`/`TileOffsets`/`JPEGInterchangeFormat` point
at, and TIFF, ICC, PNG and WebP all re-parse what they wrote and compare
the pixel payload before returning it (F1, F7, part of F14). `jpeg._walk`
stopped at the first `FF D9`, so a premature EOI inside entropy data
silently truncated the image; F11 changed it to prefer the last one, while
an appended second image still counted as a trailer. **Superseded by the P3
re-review**: preferring the last EOI shipped whatever sat between the two
markers, which is exactly the appended payload the trailer rule exists to
drop, and no decoder reads past the first EOI either. The image ends at the
*first* EOI again; a later EOI no longer extends it, and the gap is
reported as a trailer (and, when it looks like a truncation rather than an
append, flagged as `cut_short` rather than passed over silently) -- see
`binary/jpeg.py`'s `_classify_trailer`. `MAX_CHUNKS`
counted `IDAT`/`fdAT` against the metadata cap, refusing an ordinary 20 MB
PNG written in 4 KB chunks; pixel-carrying structures have their own
`MAX_PIXEL_CHUNKS` (F6). `is_jpeg` sniffed on the two-byte SOI, reporting
arbitrary bytes as a damaged JPEG rather than an unhandled format (F10).
An already-clean `iCCP` was inflated, scrubbed to the same bytes and
re-deflated, making `changed` lie (F9).

Three were silent skips, which ADR 0003 exists to prevent: a media part
over `MAX_MEDIA_BYTES` was dropped from both the scrub and the report path
without a word (now `MEDIA_TOO_LARGE` plus an `unsupported` observation,
F2), and an embedded ICC profile the scrubber refused was kept -- correctly
-- but unreported (`StripResult.partial`, surfaced as
`MEDIA_ICC_UNSUPPORTED`, F8). `probes/media.py`'s quarantine inserted a
bare `w:t` into the drawing's parent and replaced each `mc:AlternateContent`
branch separately, so one shape became two invalid placeholders; it now
emits one `w:r`-wrapped placeholder per picture (F4).

The rest were test and code hygiene: the differential gate's media
exception iterated only the new side's chunk types, so a *dropped* `PLTE`,
`DQT`, `SOF0`, JFIF `APP0` or Adobe `APP14` passed it -- it now compares
over the union with a per-type allowance read from `binary/`'s own
removable lists (F3); `media._prune_overrides` is deleted, since P3-Q1
fixed the shared pass it duplicated, and the quarantine fixture now
declares a real `Override` so that assertion is no longer vacuous (F5,
F12); `tests/test_large_docx_performance.py` records the measured
per-largest-part RSS constant (~6x the part plus ~15 MB fixed) and adds a
single 30 MB part case with an absolute ceiling, where a per-file bound is
vacuous (F13); four drifted excerpt helpers became one `text_excerpt`, and
`webp._FLAG_ICC`, `InspectFn`/`StripFn` and `tiff._observe`'s unused
argument are gone (F14); and `docs/METADATA_HARDENING.md` now records the
two fields that carry author text and are deliberately kept -- PNG's
`sPLT` palette name and the GIF Plain Text extension (F15).

**The P3 re-review (N1-N6) is closed.** Two were serious: `_replace_drawings`
deduplicated its quarantine targets on `id(target)`, and lxml frees a
detached element's proxy so CPython reuses the address -- 400 pictures
inside `mc:AlternateContent` left 396 drawings in the document with their
media part already gone (N3); and `tiff`'s strip extents were bounded by a
linear scan of every known offset per strip, which is quadratic and let a
32 MB TIFF hang a scrub (N2, now a bisect over the sorted offsets, merged
protected ranges, and a `MAX_PIXEL_EXTENTS` refusal). N1 narrows P3's F11:
extending the scan to the last `EOI` shipped any trailer that happened to
contain `FF D9`, and the gap between two `EOI` markers cannot be told from
a cut-short scan, so the image ends at the first one -- where a decoder
ends it anyway -- and the trailer is dropped with a label saying a later
`EOI` followed, which keeps F11's "never silent" without F11's leak. The
rest close reporting and precision gaps: GIF and WebP now report the
trailing bytes they already dropped (N4), `tiff._verify_pixels` no longer
refuses the bytes the strip itself zeroed when a removed tag stopped
bounding the extent beside it (N5), and `icc.scrub` leaves a text tag whose
data block a retained tag shares, reporting it in `partial` (N6).

**The P4 review (F1-F14, Q2) is closed.** One was serious: `clean_ole_objects`
deleted `word/embeddings/*` and its relationship but left every reference to
it behind -- a chart's `c:externalData r:id`, a story part's
`w:object`/`o:OLEObject r:id` -- so `validate_package` failed the output with
`R_REF_DANGLING` and *every charted document's* scrub aborted with
`OUTPUT_PACKAGE_INVALID` under both the maximum and the balanced preset. The
plan phase now resolves which parts referenced a removed embedding (through a
shared `opc/refs.rel_ids_targeting`, which the media quarantine's own
reference scan uses too) and the stream phase prunes them, replacing a
`w:object` with the same `[REDACTED DATA OBJECT]` run the object-graph
hardening path writes -- in headers, footers, footnotes and glossary, which
that path does not reach (F1).

Three were fail-open or silent: `pdf_info`'s encryption guard required
whitespace after `/Encrypt`, so a trailer writing the dictionary inline
(`/Encrypt<<...>>`, how real producers write it) read as unencrypted and had
its ciphertext strings overwritten (F2); a Flate-encoded `/Type /Metadata`
stream is invisible to the `<?xpacket` scan, so the author inside one
survived a scrub that reported nothing -- now a `partial` reason the
embeddings probe surfaces as a warning (F3); and `cfb._blank` filled a
`VT_LPSTR` with `0x20` bytes under code page 1200, where the value is
UTF-16LE, spelling a run of U+2020 daggers instead of spaces (F9).

The rest: the "recompress at level 9" that decides whether a scrubbed nested
package fits its fixed-length `Package` stream ran at level 6, because
`writestr` takes the method and level from the `ZipInfo`, not the `ZipFile`
(F4); the deep explorer exported one nesting level while the inventory listed
two, leaving depth-2 parts with no `export_path` (F5); `svg.strip` left the
`inkscape`/`sodipodi` namespace *declarations* on the root after removing
their last element, and wrote lxml's single-quoted XML declaration where Word
writes double quotes (F6, F12); `emf._header_description` accepted an
`offDescription` of 72, inside `EmfMetafileHeader`'s 88 fixed bytes, so a
strip could zero eight bytes of device geometry and report success (F8); and
three stale documentation claims are corrected -- the vector formats *are*
this phase's business now, `MARCUT_NESTED_PACKAGE_MAX_DEPTH` does not bound
`binary/cfb.py` (it has no recursion), and `normalize_container`'s "no ZIP
comments" has one deliberate exception, the D3 padding (F10, F11, F13).
Q2's follow-up landed with them: `kind="software"` observations -- a
`CompObj` ProgID, an embedded PDF's `/Producer`, a nested package's
`Application` -- went nowhere, and now reach `software_fingerprint.evidence`
through a new `ProbeFinding.software_values`.

**Deferred from the P4 review, deliberately.** *F7*: the differential gate's
SVG branch compares *element counts only* -- it counts each element name on
both sides and ignores attributes and text entirely -- so a regression that
changed or dropped an attribute, or altered text content, while leaving the
element count intact would pass it. (The earlier wording here, "one of
several identical sibling attributes", understated it: attributes are not
compared at all.) Tightening it means teaching the gate SVG's own identity rules
(order-insensitive, namespace-aware, presentation attributes versus
properties), which is a bigger change than the risk it covers -- `svg.strip`'s
own suite pins every removal individually. *F14*: **superseded -- the claim was wrong and the
test is now written.** The deferral said a nested-package performance test
was worth having but unnecessary, because the bounds
(`MARCUT_NESTED_PACKAGE_MAX_DEPTH`, `_MAX_BYTES`, `MAX_NESTED_FINDINGS`)
were "already pinned by behavioural tests". They were not pinned on the
path that mattered: `pipeline._build_scrub_report`'s `_nested_entries`
read *every* entry of *every* nested package into a list and handed the
whole list to the caller, which only then applied the explorer's
`MAX_PARTS`/`MAX_BYTES`/`MAX_PART_BYTES`. Depth was bounded; size was not.
Because a ZIP compresses zeros to nothing, a 41 KB docx-in-docx-in-docx
with sixteen inner copies peaked 135 MB above baseline on the shipping
Inspect path (and a 4 KB file with eight copies, 608 MB; 1.1 GB at
sixteen). `_nested_entries` is now a generator that spends the explorer's
remaining part count and byte allowance *inside* the recursion and skips
an oversized entry on its declared `file_size` without reading it, and
`tests/test_deep_explorer_nested_memory.py` holds the peak under 64 MB in
a subprocess, `ru_maxrss`-measured like the large-DOCX harness, while
requiring a budget warning to be reported. F7 still belongs with the P7
residual-scan work.

Phases P4-P9 and S2-S7 remain (see the plan,
`docs/adr/0002-deterministic-container-normalization.md`. S2: the native
Metadata Explorer shell -- window, sidebar, Overview, Observations table with
filters and search, Warnings, Residuals & Integrity, the entry points, the
`ReportPathContainment`/`ReportBurner` extraction, and the Burn/Export/Share
actions. S3: the six insight sections -- Identities (bipartite diagram plus
table), Timeline (Swift Charts with the anomaly rules), Locations & Paths,
Software & Device, Correlation IDs and Content Leakage -- with their two pure
analyzers (`Analysis/IdentityLinker`, `Analysis/TimelineAnalyzer`). S4: the Package
section -- the `OutlineGroup` part tree with its diff badges, severity dots and
Before/After rule (`Analysis/PackageTreeBuilder`), the part inspector with its
magic-byte-verified raster preview, text excerpt and hex summary
(`Components/PartPreviewView`), `reveal(part:)` selecting a tree node, and the
Reveal/Re-inspect actions on a scrubbed output. Phases P3-P9
and S7 remain (see the plan,
`docs/plans/2026-09-10-metadata-inventory-v2.md`, for the phasing table). S5:
the Editing Sessions section. S6: the Swift settings mirror -- all 93 fields,
the two registry-built sheet groups, the upgrade-safe decoder, the Python
parity fixture and its CI hook, and the recommended-settings scrub.

Full design, gap analysis and phasing: `docs/plans/2026-09-10-metadata-inventory-v2.md`.
This document is the condensed contract a reader needs to work on the code.

**Deferred surfaces (F14): not inspected in P1.** The probe registry has a
spec for all 75 settings, but several surfaces those settings govern are
scrubbed today by legacy code with no probe giving them an observation yet
-- a reader must not infer "inspected" from "has a setting". Deferred to
P4-P7 per the phasing table: `people.xml`/`presenceInfo` (`clean_people_identities`,
P6), `commentsExtended`/`commentsIds`/`commentsExtensible` beyond the
resolved/hidden-state probes P1 does have (`clean_review_comments_*`, refined
in P5/P7), `word/glossary/*` content (`clean_glossary`, P5), `word/webextensions/*`/
`taskpanes.xml`/`intelligence*.xml` (`clean_web_extensions`, P6),
`docMetadata/LabelInfo.xml` (`clean_sensitivity_labels`, P6), `w:numbering`'s
`nsid`/`tmpl` identity (`clean_numbering_ids`, P6), theme identity beyond the
bare `name` attribute -- `thm15:themeFamily`, theme `extLst`, custom color
names (`clean_theme_identity`, P6) -- and the rest of `binary/` (SVG, EMF/WMF,
CFB/OLE property sets, PDF Info/XMP; P4). Raster image metadata is no longer
deferred: P3 inspects and scrubs it in full. `container.py`'s part-presence
probes report *whether* these parts exist and their gross size today; they
do not yet report the identity-bearing content inside them.

## Why

Three parallel inventories had been drifting: what the report shows
(`pipeline._read_metadata_values`), what the object-graph scrub does
(`docx_pkg/hardening.py`), and what the raw-ZIP scrub does
(`docx_pkg/zip_postprocess.py`). All 75 `MetadataCleaningSettings` fields
are read by *some* scrub code; the actual gap was narrower and easy to
misstate as "settings with no scrub code" (F15 correction): a handful of
specific docProps fields -- `dc:rights` and the other Dublin Core extras,
`HeadingPairs`/`TitlesOfParts`, `HLinks`, `attachedTemplate`,
`documentProtection` -- were reported in the legacy `groups` table and
attributed to a setting whose actual scrub code never touched them, so
toggling that setting could show "cleaned" for a field nothing cleaned. The
fix is structural regardless: one probe per metadata surface, owning both
directions, with a parity test that fails when a setting loses its probe or
a delegate goes stale -- but the motivating defect was misattribution, not
absence, of scrub code.

## Architecture

### OPC layer -- `src/python/marcut/docx_pkg/opc/`

| Module | Owns |
|---|---|
| `names.py` | Part-name normalization, case-insensitive equivalence, relationship-target resolution (`zip_postprocess` imports these rather than defining its own) |
| `reltypes.py` | Relationship-type predicates matched on the URI's last path segment (the B1 fix) |
| `refs.py` | `iter_r_references(root)` over `r:id r:embed r:link r:pict r:href r:dm r:lo r:qs r:cs` |
| `package.py` | `OpcPackage` (parts, content types, `RelGraph`, `story_parts()`, `nested_candidates()`, `PartKind`), lazy `OpcPart` with a bounded XML cache |
| `diff.py` | `diff_packages(pre, post) -> {added, removed, changed}` |
| `finalize.py` (P2) | `normalize_container()` / `restore_entry_metadata()` / `snapshot_entry_metadata()` -- the restore-or-normalize contract of ADR 0002 |
| `validate.py` (P2) | `validate_package() -> IntegrityResult`, its error/warning code tables, and `IntegrityResult.new_errors`/`as_inventory_dict` for baseline comparison |

Two invariants, both tested: **no `python-docx` import anywhere under
`opc/`**, and **media bytes are never cached** (`OpcPart.read()` returns
fresh bytes; `sha256` is streamed; only XML parts under the per-part and
total caps are retained).

### Probe registry -- `src/python/marcut/docx_pkg/probes/`

`base.py` defines the vocabulary (`ProbeSpec`, `ProbeFinding`,
`ScrubAction`, `InspectContext`, `ScrubContext`, `PartEditor`,
`RemovalPlan`) and re-exports `Category`/`Severity`/`Action`/`Scope`/
`LocatorKind` from `inventory_schema` so a probe and the JSON contract
cannot disagree. `registry.py` assembles `REGISTRY` from the per-surface
modules (`docprops`, `settings_part`, `story`, `container`, `styles`,
`media`, `revisions`) plus the transitional `LegacyZipProbe`.

`assert_parity()` enforces, and `tests/test_probe_registry.py` runs:

1. every `MetadataCleaningSettings` field is claimed by at least one probe;
2. every probe naming a setting has scrub code -- its own `apply`/`plan`, an
   `OBJECT_GRAPH_DELEGATES` entry naming a real `MetadataHardener` method,
   an `EXTERNAL_DELEGATES` entry naming an importable callable, or settings
   fully covered by a probe that does;
3. every `glossary_key` exists in `report_html._FIELD_GLOSSARY`;
4. probe ids are unique and every named setting is a real field;
5. no delegate points at a probe that no longer exists.

`OBJECT_GRAPH_DELEGATES` and `LEGACY_ZIP_SETTINGS` are the two transitional
maps. Both must shrink each phase; neither may grow (ADR 0001).

### `rewrite_docx_zip` -- plan then stream

```
rewrite_docx_zip(path, settings, *, actions=None, registry=None)
  plan phase    -> reads only *.rels, [Content_Types].xml, word/styles.xml
                   (never media -- this is the peak-RSS bound pinned by
                   tests/test_large_docx_performance.py)
  stream phase  -> one entry at a time into a PartEditor, through each
                   stream-scope probe's apply(), written and discarded
```

`LegacyZipProbe` wraps the pre-registry chain unchanged, including its exact
sequence of parse/serialize steps, so the committed golden snapshots under
`tests/docx_io_golden/golden/` do not move.

### Inventory builder -- `docx_pkg/inventory.py`

`build_inventory(input, output|None, settings, *, mode, warnings,
forensic_findings, actions)` runs every probe's `inspect` on the input (and
on the output when `mode="scrub"`), pairs before/after by
`probe_id + part + locator`, and derives each observation's `action`:

| before | after | setting | action |
|---|---|---|---|
| present | absent | -- | `removed` |
| present | present, equal | off | `preserved` |
| present | present, equal | on | `preserved` + `SCRUB_NO_EFFECT` warning |
| present | present, different | -- | `replaced` (or `anonymized` from the `ScrubAction` trail) |
| absent | present | -- | `introduced` |
| any | any | -- | `failed` when the trail records a failure |

In `inspect` mode every action is `report_only`: nothing happened.

## Contract

`src/python/marcut/inventory_schema.py`. `inventory_version = 2`, **frozen**:
later phases may only add probe ids, glossary keys, setting names and enum
members. Every model is `extra="forbid"` except `MetadataInventory` and
`PackagePart`, which stay `extra="allow"` so a newer writer does not fail an
older reader.

Sections: `document`, `observations` (+`observations_truncated`),
`identities`, `timeline`, `locations`, `software_fingerprint`, `sessions`,
`content_leakage`, `correlation_ids`, `package{pre, post}`, `diff`,
`integrity`, `residuals`, `residual_scan`, `warnings`, `forensic_findings`,
`budgets`. P7 was the last phase to leave any of them empty. P1 populated
all of them except `sessions` (P7), `residuals`
(P7), `integrity` (P2), `content_leakage` (populated in P5, one phase earlier than the plan
scheduled it -- the story probes are where hidden text, deleted text,
field caches, altChunk content, web-video embeds and SmartArt text are
seen, so aggregating them from anywhere else would mean walking the
story parts twice) and `correlation_ids` (P7),
which are present and empty so the shape is stable from the start. P2 fills
`integrity`: `build_inventory(..., integrity=...)` carries what the
pipeline's validation pass produced, since the pipeline -- not the builder
-- is what knows the input baseline and what to do about a new error.

P7 makes three **additive** changes to the frozen contract, all of which
an older reader tolerates (`extra="forbid"` models gain fields, never lose
them; the Swift mirror already decodes `SessionMap.samples`):

- `SessionSample{paragraph_index, session_index, excerpt}` and
  `SessionMap.samples[]`. The plan's S5 deviation asked for it: the Swift
  Sessions strip paints `paragraph_sessions_rle`, and without a sample per
  session every band in it is an opaque eight-hex rsid. One sample per
  session (its first paragraph), capped in total by
  `MARCUT_INVENTORY_MAX_SAMPLES` and per excerpt by
  `MARCUT_INVENTORY_MAX_EXCERPT_CHARS`, and dropped third in the byte-budget
  order alongside `paragraph_refs`.
- `Residual.count`. Residuals are de-duplicated by `(token, part, encoding)`,
  so a token repeated a thousand times in one part is one entry; the count
  says how often without a thousand rows.
- `ProbeFinding.correlation_values: List[Tuple[str, str]]` -- an internal
  channel beside `identity_values`/`location_values`/`leak_values`, not a
  JSON field. It is what fills `correlation_ids`.

`report_schema.ScrubReport` gains `inventory_version: Optional[int]` and
`inventory: Optional[MetadataInventory]`. Reports written without them --
every report before this feature -- keep validating unchanged.

## Swift data layer (S1)

`src/swift/MarcutApp/Sources/MarcutApp/`.

`MetadataInventory.swift` is the Decodable mirror of `inventory_schema.py`.
Python is authoritative; the mirror never invents a field. Three rules make
it survive a newer Python, which is what the contract freeze promises:

1. every closed vocabulary is a `TolerantStringEnum` (unknown raw value ->
   `.unknown`);
2. every array is `decodeIfPresent ?? []` and every scalar except
   `inventory_version`/`mode` is optional, so a section a later phase fills
   (`sessions`, `integrity`, `residuals`, `content_leakage`,
   `correlation_ids`) decodes as absent rather than as an error;
3. timestamps stay strings (`InventoryTimestamp`) with a lazily parsed
   `Date?`; an unparseable timestamp is data, never a decode failure.

`MetadataInventory.decode(_:)` reads a whole report document and returns its
`inventory`, or `nil` for a pre-v2 report -- every legacy key is ignored.

`MetadataInventoryStore` is the `@MainActor ObservableObject` that owns the
results: a `Record` per `(documentID, kind: inspect|scrub|postScrubInspect)`
with its JSON/HTML/scrubbed-output URLs and a small `InventoryHeader`
(mode, report type, version, severity counts, integrity flag, top severity,
timestamp), plus an `NSCache` LRU of four decoded inventories / 64 MB costed
by JSON byte count. `inventory(for:)` returns the cached body or reloads from
`jsonURL` off the main actor. `clearAll()` runs on the
`marcutMetadataReportCacheCleared` notification that
`FileAccessCoordinator.clearMetadataReportCache()` always posts, so records
and on-disk reports cannot disagree; `evict(documentID:)` drops one document's
records across all kinds.

Bridge: `PythonKitRunner.inspectMetadataAsync` (renamed from
`metadataReportOnlyAsync`; the deprecated forwarding shim has since been
deleted, its one release having passed) and `scrubMetadataOnlyAsync` both
return `MetadataInventoryBridgeResult{success, error, summary,
inventoryVersion, inventory, jsonPath, htmlPath, rawJSON, rawJSONByteCount}`.
The decoding itself lives on the result type as
`MetadataInventoryBridgeResult.decodingMetadataPayload(...)`, off the Python
worker's GIL/watchdog closure (which only marshals the report out as a JSON
string), so it can be unit-tested without a live embedded interpreter. A
payload over 8 MB skips the inline decode (`inventory == nil`) and is left
for the store to load lazily; on that deferred path the inspect call (which
already has a `jsonPath`) drops `rawJSON` and keeps only `rawJSONByteCount`,
rather than holding a second multi-megabyte copy of bytes it never reads. A
decode failure logs `PK_INVENTORY_DECODE_FAILED` and keeps `success` true, so
the HTML report path is unaffected. `MetadataReportBridgePayload` stays the
schema gate and
gains `inventory_version`/`inventory`; the `[String: Any]` flattening
(`asDictionary`) and the write-only `DocumentItem.metadataReport` are gone,
replaced by the typed `LegacySummary` counters and
`DocumentItem.inventoryHeaders`.

**Per-operation env mechanism (N1, superseding the original process-env design below).**
`MARCUT_INVENTORY_V2`, `MARCUT_ENABLE_DEEP_EXPLORER` and `MARCUT_METADATA_ONLY` never touch the
process-global environment at all. `PythonKitRunner.syncEmbeddedEnvToPython(_:extraEnv:)` takes
an `extraEnv: [String: String]` applied inside the worker-thread closure, under the GIL, for that
one call only; the three keys live in a separate `perOperationEnvKeys` list (not
`pythonEnvKeys`, which still mirrors from `getenv` for keys like `MARCUT_METADATA_ARGS`) whose
absence from a given call's `extraEnv` means "clear for this operation" regardless of what any
other call just set or is still running. `inspectMetadataAsync` always supplies
`MARCUT_INVENTORY_V2`/`MARCUT_ENABLE_DEEP_EXPLORER` (it has exactly one caller,
`generateMetadataReport`, which always wants them); `scrubMetadataOnlyAsync` takes an explicit
`includeInventoryV2Flags: Bool` parameter instead of hardcoding them, because it has two callers
with different needs -- `scrubDocumentMetadataOnly` passes `true` (all three keys, including
`MARCUT_METADATA_ONLY`) and the share path (`DocumentShareService.shareFinalRedactedCopy`)
passes `false`. `runEnhancedOllama`/`runRulesMock` pass no `extraEnv`, so the redact path never
carries any of the three regardless of what another operation is concurrently doing.

**The redact-path guarantee this replaces a race with.** The prior process-env design (`setenv`/
`unsetenv` wrapping the Python call, cleared in a `defer`) worked for the common case but had a
real hazard: `PythonWorkerThread` is a single FIFO queue, and the `defer` that cleared the
process-global env ran on the caller's (`MainActor`) thread, unordered relative to when the
worker thread actually picked up the *next* queued task. A redaction queued immediately behind an
in-flight inspect or scrub-only call could have its worker-thread task start (and therefore call
`syncEmbeddedEnvToPython`) before the inspect/scrub-only call's `defer` ran, and would then see
its flags -- `MARCUT_ENABLE_DEEP_EXPLORER` making `pipeline.py` export the unredacted source next
to the redacted output; `MARCUT_METADATA_ONLY` making it skip redaction entirely. Because the new
mechanism resolves each call's complete env (`pythonEnvKeys` from `getenv`, plus that call's own
`extraEnv`) fresh, inside the worker-thread closure that is about to run, there is no window in
which one operation's `extraEnv` can be visible to another: the redact/share paths' calls, having
no `extraEnv` (or `includeInventoryV2Flags: false`) for these three keys, cannot see them no
matter what else is queued before or after. `PythonKitRunner.resolvedEmbeddedEnv` is this
computation pulled out as a pure function (independent of `PythonObject`/the GIL) specifically so
it is unit-testable without a live embedded interpreter.

Both keys, plus `MARCUT_DEEP_EXPLORER_MAX_BYTES`, are in `PythonKitRunner.pythonEnvKeys`/
`perOperationEnvKeys` and `PythonBridge`'s mirror list, so they reach the embedded interpreter
either way it is entered.

## Environment variables

| Variable | Default | Effect |
|---|---|---|
| `MARCUT_INVENTORY_V2` | unset | `1` emits the `inventory` key into reports. `inventory_version` is stamped either way. `marcut inspect` sets it for the caller. |
| `MARCUT_INVENTORY_MAX_OBSERVATIONS` | 5000 | Observation cap; truncation sets `observations_truncated` and warns |
| `MARCUT_INVENTORY_MAX_SAMPLES` | 20 | Per-observation sample cap |
| `MARCUT_INVENTORY_MAX_RESIDUALS` | 500 | Residual cap (P7); over it, `INVENTORY_RESIDUALS_TRUNCATED` |
| `MARCUT_INVENTORY_MAX_CORRELATION_IDS` (P7) | 500 | Cap on `correlation_ids`. It has to exist and it has to be low: a real document carries one rsid per editing session, and `sample-files/SHA - failing document.docx` carries 2 123 of them. Over it, `INVENTORY_CORRELATION_IDS_TRUNCATED`. Session correlations are collected **last** and take at most half the cap (`rsidRoot` always kept), so the rsids of a heavily edited document cannot starve every other kind of identifier (F5) |
| `MARCUT_INVENTORY_MAX_SESSIONS` (P7 review, F6) | 500 | Cap on `sessions[]`, which was 78% of the JSON on `sample-files/SHA - failing document.docx`. Sessions with coverage (`paragraph_count`/`char_count` > 0) are kept first, then the rest in index order; indices are never renumbered, so `paragraph_sessions_rle` stays valid. Over it, `truncated = true` and `INVENTORY_SESSIONS_TRUNCATED` |
| `MARCUT_RESIDUAL_SCAN_MAX_PART_BYTES` (P7) | 8 MiB | Largest single part the residual scan will read. Over it the part is skipped with `RESIDUAL_SCAN_PART_SKIPPED` and named in `residual_scan.parts_skipped` -- never silently unscanned |
| `MARCUT_RESIDUAL_SCAN_MAX_BYTES` (P7) | 64 MiB | Total bytes one scan will read across every part, nested packages included. Reaching it emits `RESIDUAL_SCAN_BUDGET_EXHAUSTED` once and sets `residual_scan.budget_exhausted` |
| `MARCUT_INVENTORY_MAX_TIMELINE` | 2000 | Timeline-event cap |
| `MARCUT_INVENTORY_MAX_PARTS` | 2000 | Package part-list cap |
| `MARCUT_INVENTORY_MAX_LEAKS` (P5) | 500 | Cap on `content_leakage` entries; over it, `INVENTORY_LEAKS_TRUNCATED` |
| `MARCUT_INVENTORY_MAX_EXCERPT_CHARS` | 2000 | Text-excerpt cap; also gates the per-part `text_excerpt` length below `MARCUT_ENABLE_DEEP_EXPLORER` |
| `MARCUT_INVENTORY_MAX_BYTES` | 4 MiB | Total budget. Drop order, resolved by the plan's Q3 (revised from the original single-pass order): (1) per-part `zip` metadata; (2) samples on observations below `medium` severity; (3) session `samples` and `paragraph_refs` (live since P7; the run-length-encoded strip, which is what the explorer actually paints and is orders of magnitude smaller, survives both); (4) sessions that wrote nothing -- no paragraph and no character coverage, which the strip never points at, so this step alone can never leave an undescribed index behind (F6; the later steps and the session cap can, and the explorer renders that state explicitly -- S5 F4); (5) observations below `medium` severity, entirely; (6) every remaining sample, `medium` and above included. Still over budget after all six: a terminal `INVENTORY_OVER_BUDGET` warning (F13) instead of silently shipping an oversized inventory |
| `MARCUT_ENABLE_DEEP_EXPLORER` | unset | `1` populates `PackagePart.text_excerpt` for XML/`.rels`/`.txt` parts (F21), and (pre-existing, legacy) gates the `forensic_explorer/<label>/` export directory `_build_scrub_report` writes beside the report -- independent of `--no-html`/`generate_html`, since that export happens before the HTML-vs-JSON-only branch runs |
| `MARCUT_NESTED_PACKAGE_MAX_DEPTH` (P4) | 2 | How many packages deep `probes/embeddings.py` will open and scrub: the document is depth 0, an embedded `.docx` depth 1. Exceeding it emits `NESTED_PACKAGE_DEPTH_EXCEEDED` and the nested package is left alone, never silently skipped. Also bounds the inventory's nested `PackagePart` listing and the deep explorer's nested export. It does *not* bound `binary/cfb.py`, which has no recursion to bound: a Compound File's `Package` stream is read once and handed back to the probe, and it is the probe's own descent that this cap governs (F11) |
| `MARCUT_NESTED_PACKAGE_MAX_BYTES` (P4) | 32 MiB | Largest embedded object or Compound File stream that is read at all, for inspection or for scrubbing. Over it: `NESTED_PACKAGE_TOO_LARGE`, and for an OLE stream a `BinaryParseError` that fails the strip closed |
| `MARCUT_METADATA_REPORT_MAX_STRING_CHARS` | 20000 | Shared with the legacy report budget |
| `MARCUT_METADATA_REPORT_MAX_LIST_ITEMS` | 200 | Shared with the legacy report budget |
| `MARCUT_OPC_XML_PARSE_MAX_BYTES` (N2) | 16 MiB (lowered from 64 MiB in the N2 review -- a parsed lxml tree costs several times a part's raw bytes, so the cap needs more margin against real memory) | `OpcPackage.xml_of`, `_read_optional` (N1: `[Content_Types].xml`, every `.rels` part) and `read_part_bounded` all refuse to decompress/parse a part whose uncompressed size (`ZipInfo.file_size`, read from the central directory -- never by inflating it) exceeds this. A part over the cap parses as `None`, exactly like an unparseable part, and its name is recorded on `oversized_xml_parts`; `build_inventory` surfaces every such part as an `INVENTORY_PART_TOO_LARGE` warning and `opc/validate.py` as an `XML_PART_TOO_LARGE` WARNING (N3), rather than every probe/check silently reading it as empty or (pre-N3) failing closed on it. Guards the decompression-amplification case a small, highly-compressible XML part can trigger (a 162 KB docx part inflating to ~492 MB was the motivating case) |
| `MARCUT_OPC_XML_PARSE_TOTAL_MAX_BYTES` (N2) | 64 MiB | The cumulative uncompressed bytes one `OpcPackage` will decompress/parse across *all* of its parts combined -- several parts each individually under the per-part cap can still add up to an unbounded total. Checked and reserved by `_reserve_parse_budget` before every read; a part that would push the running total over this cap is refused exactly like an over-the-per-part-cap part, even though it would have fit the per-part cap alone |

Every truncation emits a warning, so a short inventory is never silently
short.

`marcut inspect` setting `MARCUT_INVENTORY_V2=1` for its own run is correct
and unchanged (Q4): the subcommand exists specifically to surface the v2
inventory, so there is no reason for it to require the caller to also set
the flag.

## CLI

```
marcut inspect --in FILE --report OUT.json [--no-html] [metadata flags]
```

Writes the report without touching the document, prints observation counts
by severity, and exits 0 on success or 2 on failure. It shares every
metadata flag with `redact` through `cli._add_metadata_flags(parser)`, so
`CLI_ARG_PAIRS` is turned into argparse flags in exactly one place.

## Deviations from the plan (P1)

- **`rewrite_docx_zip(..., registry=None)` rather than `registry=REGISTRY`.**
  A module-level default would make `zip_postprocess` import
  `probes.registry`, which imports `zip_postprocess` for `LegacyZipProbe`.
  `None` resolves to `REGISTRY` at call time, keeping the module graph
  acyclic with identical behavior for every caller.
- **Ink relationships are matched on the URI's last path segment**
  (`relationship_name(r_type) == "ink"`) rather than against a fixed list of
  full URIs. A list would miss future Microsoft namespace revisions; the
  segment match is exact where it matters -- it never matches `hyperlink`.
- **`EXTERNAL_DELEGATES` was added alongside `OBJECT_GRAPH_DELEGATES`.**
  `clean_track_changes` is scrubbed by `docx_revisions.accept_revisions_in_docx_bytes`
  from the pipeline, not by `MetadataHardener`; recording that honestly beats
  mislabelling it as an object-graph delegate.
- **`metadata_report_only` gained a keyword-only `generate_html: bool = True`.**
  `marcut inspect --no-html` needs it. The return arity is unchanged, as the
  plan requires; only the parameter list grew, backward-compatibly.
- **Comment probes are split by part, not by visibility.** The
  visible/hidden distinction needs anchor analysis on the object graph, which
  the package layer does not have. `container.comments_visible` inspects
  `word/comments.xml`; `container.comments_state` inspects
  `commentsExtended`/`commentsIds`/`commentsExtensible`. Both still map to
  their original settings, so parity holds; a later phase can refine them.
- **The `report_only`/`SCRUB_NO_EFFECT` kitchen-sink parity assertions from
  the plan's probe-registry list are covered in `tests/test_inventory_build.py`
  instead of `tests/test_probe_registry.py`, since they test the inventory
  builder's action derivation rather than the registry's static shape.

## Deviations from the plan (P3)

- **Image parts are found by magic bytes, not by directory.** The plan's
  settings table says media "outside `word/media/`" must also be handled;
  rather than enumerate `word/embeddings`, `word/charts/media`, glossary and
  diagram media and hope the list is complete, the stream phase sniffs every
  entry it is handed and scrubs whatever turns out to be an image. The
  inspect side still uses content types and part kinds, which it has.
- **`clean_image_exif` keeps its severity model but gains a second
  observation.** GPS is emitted as its own `critical`, `locations_paths`
  observation alongside the per-part metadata list, because "this document
  knows where the photo was taken" is a different finding from "this image
  has metadata" and would otherwise be one line inside a sample list.
- **`inspect` costs a strip attempt.** `binary.examine()` runs the strip and
  drops its output purely to learn whether the part is parseable. Without it
  an `unsupported` observation would mean "inspection found nothing", which
  is indistinguishable from a clean image; with it, `unsupported` means the
  scrub really would refuse this part. The extra pass is bounded by the same
  per-part media cap.
- **Quarantine reads media in the plan phase**, which the P1 memory rule
  otherwise forbids. It is unavoidable -- the story parts that reference an
  unparseable image must be rewritten in the same stream pass that would
  otherwise have already flown past them -- so it is gated on
  `replace_unparseable_media`, which is off in every preset, and it reads one
  part at a time and keeps nothing, so the peak-RSS bound still holds.
- **`_derive_action` gained an `UNSUPPORTED` branch.** A part a parser
  refused is byte-identical before and after by design, which the existing
  rules read as `preserved` and then flagged with a misleading
  `SCRUB_NO_EFFECT` warning.
- **The P1 differential gate gained a media exception.** `clean_image_exif`
  now removes a strict superset of what the frozen pre-P1 module removed, so
  byte identity is no longer the right assertion for a media part. The
  exception is narrow: only `word/media/`/`docProps/thumbnail` entries, only
  with the setting on, only when the new side's chunk or marker types are a
  subset of the old side's, and only when the pixel payload is identical.
  Everything else still has to be byte for byte, and the two exceptions
  compose rather than shadow each other.
- **The large-DOCX memory fixture was building unparseable JPEGs.** Its
  filler was raw `os.urandom`, which contains an `FF xx` sequence roughly
  every 256 bytes; a real marker walk reads that as the end of the scan, so
  the new parser failed closed on every image and the RSS bound was
  measuring a code path that did no work. The filler now maps `0xFF` away,
  the APP1 is a real Exif segment, and a companion test pins that every
  image is genuinely stripped.

## Deviations from the plan (P4)

- **`cfb` and `pdf_info` are not behind the media `sniff` facade.** Every
  other format in `binary/` is reachable through `sniff`/`strip_media`,
  which `probes/media.py` calls on every non-XML entry under
  `clean_image_exif`. Registering a Compound File or a PDF there would have
  made the *image* setting scrub *embedded objects*, which is
  `scrub_nested_packages`'s job and a different consent. The two modules
  expose `is_cfb`/`is_pdf` instead, and `probes/embeddings.py` is their only
  caller. SVG, EMF and WMF *are* in the facade: they are pictures.
- **The `CompObj` ProgID is reported, not scrubbed.** It names the
  application class Word needs to activate the embedding
  (`Excel.Sheet.8`), so blanking it breaks the object for a string that
  identifies software rather than a person. The user type next to it *is*
  scrubbed, and `clean_ole_objects` remains the setting that removes the
  object outright.
- **A nested package is fitted into a fixed-length `Package` stream with a
  ZIP comment.** ADR 0003 forbids restructuring a Compound File, so a
  rewritten nested package can only go back at exactly the original length.
  A scrubbed package is usually shorter, and the difference goes into the
  archive's end-of-central-directory comment (padding a ZIP already
  allows); if it is *longer*, the archive is recompressed at level 9 --
  per entry, with any stored entry deflated, because `writestr` takes the
  method and level from the `ZipInfo` rather than from the `ZipFile` (F4)
  -- and retried. Only when that still will not fit is
  `NESTED_PACKAGE_NOT_REWRITABLE` reported and the original kept.
- **A nested package's `docProps` are scrubbed by a small pass driven by
  `probes/docprops.py`'s own tables**, not by `MetadataHardener`. The
  hardener is python-docx and WordprocessingML specific, and a nested
  package is as often an `.xlsx`. Driving the pass from `CORE_PROPERTIES`
  and `APP_PROPERTIES` means a property added there is covered in both
  places; when P5/P6 move docProps into a stream-scope probe, this pass
  goes away with the duplication.
- **Nested findings are carried as the embeddings probe's own findings.**
  A nested package's observations belong to other probes' surfaces, and the
  inventory keeps one observation per surface per probe -- a nested document
  is not a second instance of the outer document's surfaces. Each nested
  finding names its originating probe in `evidence` and carries
  `locator.nested_path`, so nothing is lost and nothing collides.
- **The observation offsets in an SVG are always 0.** Every other format
  reports a real byte range; SVG is XML, so the strip works on a tree and a
  byte offset would be a guess. The locator is the part, not a range in it.
- **ADR 0003's EMF/SVG quarantine carve-out is retired**, not extended: the
  three vector formats now parse, so `replace_unparseable_media` treats a
  broken one like a broken JPEG. The P1 differential gate gained one
  documented removable set per format (EMF: comment records and the header
  description; WMF: `META_ESCAPE`/`MFCOMMENT`; SVG: the metadata elements),
  so a lost drawing record still fails it.
- **The deep explorer exports nested parts to the same depth the inventory
  lists them** (F5). `pipeline._nested_entries` walked one level and
  stamped `nested_depth: 1`, while `inventory._nested_parts` recursed to
  `MARCUT_NESTED_PACKAGE_MAX_DEPTH` (2): a depth-2 row therefore reached
  the Swift package tree with `export_path` null and nothing to open. Both
  now follow `max_nested_depth()`, and the export still counts every nested
  part against the same `MARCUT_DEEP_EXPLORER_MAX_PARTS` / `_MAX_BYTES` /
  `_MAX_PART_BYTES` budgets as a top-level one, so a pathological embedding
  cannot blow the export budget by being deep instead of wide.

## Deviations from the plan (S1)

- **`MetadataInventoryBridgeResult` carries `rawJSON` and `inventoryVersion`
  beyond the plan's field list.** `scrub_metadata_only` returns its report
  without writing a file -- the Swift side writes it -- so with `asDictionary`
  deleted there would be nothing left to write. `rawJSON` is the bytes exactly
  as Python serialized them, which is also strictly more faithful than the
  dictionary round-trip it replaces (that round-trip silently dropped every key
  the payload type did not model). `inventoryVersion` lets a deferred-decode
  record be registered as v2 without decoding the body. Python serializes it
  with `json.dumps(pyReport, indent: 2, sort_keys: true)`, matching
  `report.write_json_file`'s own formatting, so the file
  `scrubDocumentMetadataOnly` writes from these bytes is human-readable and
  key-ordered rather than one unbroken compact line.
- **`software_fingerprint.confidence` stays a `String?`**, not a tolerant enum:
  the contract types it `Optional[str]` and has carried two different
  vocabularies there, neither worth losing to an `.unknown` case.
- **`document.input`/`output` and `compat_mode` decode two shapes each.** A
  Python review pass is reshaping `input`/`output` from a path string to an
  object with `file_name`/`sha256`, and `compat_mode` from a string to an
  integer. `InventoryDocumentRef` accepts either form and exposes both views;
  `compat_mode` accepts either and normalizes to a string. `timeline[].count`
  defaults to 1 where absent. The Swift side therefore does not have to land in
  lockstep with Python.
- **`MetadataInventoryStore.clearAll()` is wired by notification.** The plan
  said "wired where `FileAccessCoordinator.clearMetadataReportCache()` is
  called"; those two call sites are in `AppDelegate`, which has no handle on the
  view model that owns the store. `clearMetadataReportCache()` now always posts
  `marcutMetadataReportCacheCleared` (including on its early-return paths) and
  the store observes it, which is one hook instead of two and cannot be missed
  by a third future caller.
- **`DocumentItem.metadataReport`'s "two logging readers" were one and a half.**
  The reader in `ProcessRunner`'s scrub path also read
  `report["embedded_docs_found"]`, a key `MetadataReportBridgePayload` never
  decoded, so that branch had been silently dead since the payload type landed
  (#91). It is deleted rather than re-typed; the log line now reports
  cleaned/preserved/unchanged from `LegacySummary`.

## Deviations from the plan (P2)

- **`anonymize_revision_authors` exempts Marcut's own redaction author.**
  The plan says every retained revision's author becomes "Author". Applied
  literally, that also anonymizes the `w:ins`/`w:del` marks Marcut writes
  for the redactions themselves, which is what tells a reviewer in Word
  which changes are redactions and which are the document author's own
  edits. `rewrite_docx_zip` gained `preserve_authors=`, threaded from
  `DocxMap.author_name`, and the probe skips those elements.
- **Table-cell revisions are accepted as markers, not structurally.**
  `w:cellDel` means "this cell was deleted"; Word's own accept-all removes
  the cell and rebuilds the row's grid. `accept_revisions_in_xml_bytes`
  drops the marker element and leaves the cell, because rewriting a table
  grid from outside the object graph risks a package Word refuses to open
  and the privacy goal (no surviving author or date) is met without it. The
  same applies to `w:del` inside `w:pPr/w:rPr`: the deleted paragraph mark's
  authorship goes, the paragraph merge Word would perform does not happen.
- **`external_attr` is zeroed after `writestr`, not before.**
  `ZipFile._open_to_write` substitutes `0o600 << 16` for a zero value, so
  the plan's `external_attr=0` is unreachable on the way in. The field lives
  only in the central directory, which `ZipFile.close()` writes from the
  very `ZipInfo` objects passed to `writestr`, so zeroing it afterwards
  produces exactly the intended output.
- **`docProps/*` precedes `word/_rels/document.xml.rels`.** The plan's order
  list reads "...docProps/*, word/_rels/document.xml.rels,
  word/document.xml...", which is what `_ordered_entries` implements;
  spelled out here because the main document is the one part whose `.rels`
  comes *before* it while every other part's comes after.
- **`validate_package(path, baseline=...)` ignores `baseline`.** The plan
  gives it that parameter, but comparison is the caller's decision -- the
  pipeline raises on a new error, the inventory flags pre-existing ones, and
  the matrix harness wants everything. The parameter is kept so every call
  site reads the same; `IntegrityResult.new_errors(baseline)` and
  `.as_inventory_dict(baseline)` do the comparing.
- **Baseline identity excludes an issue's detail text**, so a pre-existing
  dangling reference whose message shifts across the scrub stays
  pre-existing rather than failing the run.
- **`tests/test_settings_swift_parity.py` gained `PENDING_SWIFT_MIRROR`.**
  Python's phases run ahead of Swift's, so a Python-only setting is expected
  -- but it must be declared, and it must be a window: each entry names the
  phase that closes it (S6 for both P2 settings), and a companion test fails
  once the Swift key exists, so the entry cannot outlive its purpose.
- **The P1 byte-identity differential gate pins the two P2 settings off.**
  The frozen pre-P1 module predates them and will never implement them, so
  there is nothing to compare; `normalize_container` additionally never
  enters `rewrite_docx_zip` at all.
- **`tests/scripts/run_metadata_matrix.py::validate_docx` now delegates**
  to `validate_package` rather than being replaced by it, so the harness's
  CSV column keeps its string-per-issue shape.

## Deviations from the plan (P7)

1. **The residual scan runs inside `build_inventory`, not in the pipeline.**
   The plan says "wire into `scrub_metadata_only` and `run_redaction`'s
   scrub-report path (pre inventory -> tokens -> scan post package)". That
   is exactly the data flow, but the pre inventory and the post package
   are both already open inside `build_inventory` at the moment the tokens
   can first be built -- right after `_build_observations` has populated
   the identities, locations and correlation ids the tokens come from.
   Running it there costs one pass instead of three package opens, and
   both pipeline entry points get it through the `_attach_inventory` call
   they already make. A scan that raises degrades to
   `residual_scan.performed = false` with a `RESIDUAL_SCAN_FAILED`
   warning: verification never fails a document that otherwise scrubbed
   cleanly.

2. **Visible story text is excluded from the scan** -- for names.
   A person, organization or username token found in a `w:t`/`w:delText`
   of a story part is not reported. A
   metadata scrub deliberately never edits visible document content --
   removing a name from a sentence is the redaction pipeline's job -- so
   reporting one there would mean every document whose author's name also
   appears in its text is "not cleaned". Narrowed by the P7 review (F2):
   a path, URL, email address or guid in that same text was written by
   Word rather than typed, and `w:instrText`/`w:delInstrText` are field
   *instructions*, not content, so all of those stay in scope. Attributes on those same elements
   are still scanned (`w:author` on the `w:ins` around a run is metadata
   even when the run's text is not), as is every non-story part and every
   other element's text. The leak-corpus eval's independent grep covers
   what this excludes.

3. **`expected_preserved` is a property of the token, not of where it was
   found.** A token is classified by the setting of the probe that
   *reported* it in the input. That is right almost everywhere and wrong
   in one visible case: an address that appears both on the
   editing-permission surface (cleaned under `balanced`) and inside an
   `altChunk` (`clean_alt_chunks`, off under `balanced`) is reported at
   high severity, because the address genuinely is still in the output.
   The alternative -- reclassifying by the part a hit landed in -- would
   need a part-to-settings map that does not exist and would quietly
   downgrade real leaks. The honest report wins; the eval documents the
   case.

4. **One exception to (3) is hard-coded: Microsoft Information Protection
   labels.** `docprops.custom.typed` reports the label's properties under
   `clean_custom_properties`, but that setting deliberately *keeps* them
   (R4) -- only the opt-in `clean_sensitivity_labels` removes a label.
   Attributing a surviving label guid to `clean_custom_properties` would
   report a documented retention as a scrub failure, so
   `residuals.LABEL_SETTING` overrides it. The P7 review (F1) found the
   override was applied in the observation loop only, while the identity
   and correlation loops -- which run first and win, the builder keeping
   the first insertion -- had already claimed the same guids: every
   label-governed value is now collected before any loop runs.

5. **OLE CLSIDs are not emitted as correlation ids.** *(Closed by coverage
   gap B, 2026-09-22; see "Coverage gap B" below.)* The plan lists them.
   No probe reads one today: `binary/cfb.py` walks the directory for
   streams and property sets but never the per-entry class id, and adding
   that is a change to a fail-closed binary parser under ADR 0003 rather
   than an aggregation change. The identifier it would carry -- which
   application owns the embedding -- is already reported: the `CompObj`
   ProgID reaches `software_fingerprint.evidence` through
   `software_values`. Recorded as open.

6. **SmartArt text was a documented open leak surface.** *(Closed by P9.)*
   At P7 the leak corpus planted no token in `dgm:pt//a:t`, because
   nothing removed it: SmartArt redaction was plan item P9, an explicit
   stretch goal, and planting a token there would have made the eval
   assert a failure the phase never promised to fix. P9 closed it, and
   the corpus now plants an email and a person's name in both the
   diagram data and its cached drawing -- asserted by
   `TestSmartArtRedaction`, which runs the redaction path rather than the
   scrub path, since no metadata setting removes visible text.

7. **An arbitrary custom property's value does not become a residual
   token.** `Matter Partner = <a name>` is reported as content leakage,
   not as an identity, so its words are not tokenized. Under `balanced`
   (where `clean_glossary` is off) the leak corpus's partner name survives
   in the glossary building block and the independent grep catches it, but
   the residual scanner does not. Tokenizing every custom property value
   would mean tokenizing every string a user ever typed into a property,
   which is precisely the R7 false-positive class the stoplist exists to
   avoid. Recorded as a known limit of the scan, not of the eval.

8. **`story.alt_chunks` reports `SCRUB_NO_EFFECT` on the leak corpus under
   `maximum`, correctly.** *(Superseded by coverage gap A, below: `w:subDoc`
   now has its own probe and setting, and `story.alt_chunks` left
   `KNOWN_NO_EFFECT_PROBES`.)* The probe owns two locators; the `altChunk`
   one is removed, and the second -- a `w:subDoc` master-document
   reference -- is not, because `clean_alt_chunks` does not claim to
   remove it. The eval allows it by name rather than hiding it. A
   surviving `w:subDoc` is a real, separate gap worth its own setting;
   filing it is out of P7's scope.

9. **The leak corpus rewrites the fixture's shared "Acme" strings.** The
   kitchen-sink fixture uses "Acme" for both metadata values (a theme
   name, `dc:rights`, `cp:contentType`) and for names a user typed (a
   style, a font, a bookmark, a list). Left alone, "Acme" is an identity
   token and every one of those names is a residual -- which says nothing
   about whether metadata was cleaned. The leak corpus replaces the
   *metadata* occurrences with leak tokens so the eval's signal is the
   planted tokens and nothing else. The original fixture and its goldens
   are untouched.

10. **The matrix harness's residual column needs `MARCUT_INVENTORY_V2`.**
    `run_metadata_matrix.py` sets it for itself (`os.environ.setdefault`),
    the same reasoning as `marcut inspect` (Q4). It also gains
    `--leak-corpus`, which builds the corpus and runs every single-setting
    toggle against it, so the matrix exercises a package that carries a
    known token on every surface rather than whatever a sample file
    happens to contain.

## P7 review closure (F1-F11)

Nine code fixes and one documentation pass, each landed on its own commit
with a behaviour test that fails without it.

- **F1 (high) -- a retained sensitivity label reported as a scrub
  failure.** Deviation 4's label exception was applied in the observation
  loop only; the identity and correlation loops run first, claimed the
  same guids under `clean_custom_properties` (on in both shipping
  presets), and `_TokenBuilder.add` keeps the first insertion. Any
  document carrying an MSIP label raised `RESIDUAL_AFTER_SCRUB` under
  `maximum` and `balanced`. `residuals._label_governed_texts` now collects
  every label-governed value -- the `MSIP_Label_<guid>` guid, the
  `SiteId`/`ActionId` values, the `sensitivity_label_id`/`tenant_id`
  correlations sourced from a label property -- before any loop, and
  `add()` forces `LABEL_SETTING` for those texts whatever the order.
- **F2 -- field codes are not visible content.** `w:instrText` and
  `w:delInstrText` left `_VISIBLE_TEXT_TAGS`, and the remaining
  `w:t`/`w:delText` exclusion was scoped to the `person`/`org`/`username`
  classes. A surviving `FILENAME` cache or `INCLUDETEXT` UNC is reported
  now; a name in a sentence still is not.
- **F3/F11 -- the binary scan.** UTF-16LE is decoded at both parities of
  every window with the shift carried into the byte range, the range's end
  uses `2 * len(text)`, and a window records only the hits starting in its
  own non-overlap region (the final window keeps everything), so a token
  in the overlap is not counted twice. The leak corpus's OLE payload puts
  its UTF-16 copy at an odd offset deliberately.
- **F4 -- nested text boxes double-counted.** `probes/sessions.py`
  attributes runs, characters and excerpts to their nearest `w:p`/`w:r`
  ancestor, so a text box's inner paragraph is counted once, by itself.
- **F5 -- rsids starved the correlation cap.** Session correlations are
  collected after the observation pass and take at most half
  `MARCUT_INVENTORY_MAX_CORRELATION_IDS`, `rsidRoot` first and always
  kept.
- **F6 -- `sessions[]` is capped.** `MARCUT_INVENTORY_MAX_SESSIONS`
  (500), coverage first, indices never renumbered,
  `INVENTORY_SESSIONS_TRUNCATED` on truncation; coverage-less sessions are
  step 4 of the byte-budget drop order, ahead of any observation.
  Dropping a session never invalidates `paragraph_sessions_rle`, because
  indices are never renumbered -- but it can leave the strip pointing at
  an index `sessions[]` no longer describes. That is not a defect to fix
  here; it is the case the explorer renders explicitly (S5 F4: those runs
  are hatched, the caption and popover say the index is not described by
  the report, and the summary carries a notice row). Step 4 is ordered
  first precisely because a coverage-less session is the one the strip
  never points at, so dropping it cannot produce that state; the cap and
  the later steps can, and the reader is told when they do.
- **F7 -- text collisions.** `TokenSet._by_text` keeps the most
  conservative token for a shared text: setting-on over
  expected-preserved, then higher severity.
- **F8 -- the matrix harness.** `tests/scripts/run_metadata_matrix.py`
  puts the repository root on `sys.path` as well as `tests/`, so
  `--leak-corpus` can import its fixtures on the documented invocation.
- **F9 -- the leak corpus covers the container's external targets.** The
  `attachedTemplate` UNC, an external file-path target and a hyperlink
  relationship each carry their own token; all three are closed by
  `maximum`, and `balanced` keeps the hyperlink (`clean_hyperlink_urls` is
  off), which is recorded as a fifth documented survivor.
- **F10 -- documentation.** The token count (twenty-six, not twenty-one),
  the straddle/parity claim in `docs/METADATA_HARDENING.md`, and the
  Python test count in `CLAUDE.md`.

## Deviations from the plan (P6)

P6 landed the ten package-part settings
(`clean_dublin_core_extended`, `clean_sensitivity_labels`,
`clean_editor_state`, `clean_style_fingerprint`,
`clean_font_fingerprint`, `clean_theme_identity`, `clean_numbering_ids`,
`clean_people_identities`, `clean_chart_caches`, `clean_web_extensions`),
six deepenings of pre-existing settings, and three package defects that
were reachable under the shipped defaults. The probes live in
`probes/styles_fonts_theme.py`, `probes/numbering.py`,
`probes/comments.py`, `probes/charts_diagrams.py`,
`probes/webextensions.py` and in additions to `probes/docprops.py`,
`probes/settings_part.py` and `probes/container.py`.

**Three defects fixed, each reachable with a default preset.**

1. `clean_headers_footers` removed `word/header*`/`word/footer*` and their
   relationships and left every `w:headerReference`/`w:footerReference`
   that named one pointing at nothing. The object-graph hardener removed
   them from the main document only, so a path that skips it -- a bare
   `rewrite_docx_zip()` -- and the glossary document's own sections kept
   theirs. That is a dangling `r:id`, which `validate_package` fails an
   output on (`SECTPR_HEADER_REF_DANGLING`), so the scrub could produce a
   package its own gate rejects. `container.HeadersFootersProbe` now owns
   the surface in both directions, resolving the relationship ids in the
   plan phase from the `.rels` parts alone.
2. `clean_microsoft_extension_xml` -- on by default and in `maximum` --
   classified the chartex namespace as a Microsoft *extension* and reduced
   `word/charts/chartEx*.xml`, the whole body of a modern chart, to an
   empty `cx:chartSpace`. `MS_CONTENT_PREFIXES` in `opc/namespaces.py`
   now classifies chartex and the chart-style vocabularies as content.
   `urn:schemas-microsoft-com:mac:vml` moved the other way, alongside the
   other Mac namespaces as an extension, so the two scrubbing settings
   stop disagreeing about one machine's markup.
3. `clean_chart_labels` rewrote the text of every element whose local name
   was `v` or `t` anywhere in a chart part (the plan's F14). In a chart
   part `c:v` is also each cached *number* in `c:numCache`, so the shipped
   default replaced a chart's own data with `[REDACTED]`. The decision now
   lives in `probes/charts_diagrams.is_label_text`, which distinguishes a
   string cache from a numeric one.

**Deviations.**

- *`STYLE_REF_DANGLING` was a validator false positive, not a scrub bug.*
  The plan asked which setting drops the `FootnoteReference` style on
  `sample-files/MSA Proposal 2MB.docx` under `balanced`. None does: the
  input references a built-in style its `styles.xml` never defines, which
  Word resolves from its own table and opens without complaint, and
  `validate_package` reported it on the *input* before any scrub ran. The
  fix is in the validator -- `_style_ids` now also counts the latent
  styles `w:lsdException` declares by name. (The `BUILT_IN_STYLE_IDS`
  hand list this first shipped with is gone; see D1 in the review closure
  below.)
- *`word/people.xml` has two writers, deliberately.* The plan asked for
  one owner. `comments.PeopleIdentitiesProbe` owns the observation and the
  part-level decision (remove outright, or keep with the presence
  information stripped); `revisions.anonymize_revision_authors` also
  rewrites a `w15:person` it finds, which is the P2 F2 fix and must keep
  working when `clean_people_identities` is off. The two are idempotent
  with respect to each other and `comments` is registered first, so
  whichever runs makes the change and records it once. No surface is
  reported twice: `revisions`' inspect only reports `w:`-namespace
  authorship attributes, which `people.xml` does not carry.
- *`clean_sensitivity_labels` stays off at `maximum`.* The plan's preset
  table says F/F; `maximum` is not an exception to it. Removing a
  Microsoft Information Protection label strips the document's own
  classification, which downstream DLP may be enforcing, so it is a
  policy decision an operator makes rather than a privacy default (R4).
  `tests/test_package_part_probes.py::TestPresets::test_maximum_keeps_the_sensitivity_label`
  pins that.
- *`RemovalPlan.retained_parts`.* The R4 retention needed to withdraw a
  part removal another rule had already planned, which the plan did not
  anticipate. A probe adds to `retained_parts`, and `rewrite_docx_zip`
  subtracts that from `removed_parts` once every plan has merged -- so
  the decision does not depend on probe registration order.
- *Style renaming reads the planned id map.* `_rename_custom_styles`
  derived each new id from a running index over the styles it found.
  `clean_style_fingerprint` removes unreferenced custom styles from the
  same part first, so the index no longer agreed with the map the plan
  phase had already used to rewrite every *other* part's references --
  which produced a real `STYLE_REF_DANGLING` on two sample documents
  under `maximum`. It now reads `plan.style_id_map`, the map that was
  populated once.
- *Prefix-independent element lookups.* Four places resolved an
  ElementPath against `root.nsmap` (`".//w:style"`), which raises
  `SyntaxError: prefix 'w' not found in prefix map` on a part that binds
  WordprocessingML to any other prefix. They use Clark notation now.
- *Glossary coverage is by part-name matching, not a separate pass.* The
  plan proposed making the probes "iterate the glossary parts as story
  parts". In practice each probe that has a glossary counterpart
  (`settings`, `numbering`, `webSettings`) matches
  `word/glossary/<name>.xml` alongside `word/<name>.xml`, which is
  smaller and keeps each probe's part predicate readable.
- *Not done in P6:* the glossary's own `w:docPartPr` guid/description
  scrub. The fixture carries the surface
  (`fixtures.V2_P6_VALUES["doc_part_guid"]`) and `container.glossary`
  removes the whole glossary when `clean_glossary` is on, which is the
  default and `maximum`; scrubbing a *retained* glossary's building-block
  metadata is the remaining slice. Likewise `clean_glossary` /
  `clean_vba_macros` / `clean_digital_signatures` still remove their
  *relationship* through the object graph and their *part* through
  `clean_orphaned_parts` rather than directly (the plan's F4); the
  plan-phase removal they need is the same shape as
  `webextensions.WebExtensionsProbe.plan`.

**Open question, now closed (Q1).** `w:commentReference` was removed on
the object graph, not in the stream pass, so a raw `rewrite_docx_zip()`
that removes the comments parts left the references behind
(`COMMENT_REF_DANGLING`). It has moved, for the same reason
`clean_headers_footers`' did; see the review closure below.

**Differential gate.** The ten new settings are pinned off in
`POST_P1_SETTINGS`, like the P5 ones: the frozen pre-P1 copy predates them
and will never implement them. The three deepenings of settings the frozen
copy *does* implement (`clean_headers_footers`, `clean_document_guid`,
`clean_doc_security`) are not pinned -- they keep their pre-P1 coverage --
and are handled by one narrowly-scoped, composable exception,
`_is_expected_p6_difference`, which requires the governing setting to be
on, the part to actually carry the surface, the old side to actually
change under the normalization, and both sides to agree once normalized.

## Deviations from the plan (P5)

- **The field parser is a new module, not a generalization of
  `hardening._convert_mail_merge_fields`.** The plan says to generalize
  that scanner into a shared helper. Its output is pinned byte for byte by
  the committed golden snapshots, and its job -- rebuilding a
  `<<MergeField>>` placeholder run with the original run's formatting -- is
  a different one from parsing a field's instruction and cache. So
  `docx_pkg/fields.py` is the general parser (document order, stack based,
  nesting, paragraph-spanning fields, a missing `separate`) and the
  hardener keeps its narrower paragraph-local scanner. One thing did have
  to change there, and it is recorded as a fix rather than a deviation: the
  scanner's display-text fallback fired for *any* complex field with a
  cached result, so an `AUTHOR` field became a literal `<<Jane Partner>>`
  run before `clean_identity_fields` could see it at all. It now requires
  the cache to be wrapped in merge delimiters.
- **Bookmark references are resolved in the plan phase, over raw story
  parts, bounded at 4 MiB each.** A `_Toc` bookmark in `document.xml` is
  routinely referenced from a header, so the decision cannot be made from
  one streamed entry; the plan phase's "small package-internal XML only"
  rule is therefore widened to include story parts, under an explicit size
  cap (`plan_scan.MAX_PLAN_SCAN_BYTES`, Q5). A part over the cap makes the pass
  conservative -- every `_Toc` is kept, and the run says so -- rather than
  deleting a bookmark something may still reference. Peak memory is
  unchanged in kind: one part at a time, which is what the stream phase
  already does.
- **User-named bookmarks, `w:lastRenderedPageBreak` and SmartArt text are
  report-only probes with no setting.** A probe that reports a surface its
  setting will never change would fire `SCRUB_NO_EFFECT` on every scrub
  (the builder warns whenever a `PRESERVED` observation's setting is on).
  Giving each its own setting-less probe keeps the report honest.
- **`story.hyperlinks` left `OBJECT_GRAPH_DELEGATES`.** It owns a real
  stream-phase `apply` now (tooltip, `docLocation`, the `HYPERLINK` field's
  address). `MetadataHardener` still unlinks the hyperlink *relationship*
  under the same setting; the delegate map records surfaces scrubbed
  *only* by the hardener, so the entry would have been misleading.
- **`rewrite_docx_zip` gained a `warnings` parameter.** Not in the plan,
  but P5's probes emit warnings a reader has to see
  (`CONTENT_REMOVED_ALTCHUNK`, `BOOKMARK_REFERENCED_TOC_RETAINED`), and the
  stream phase had no way to return one: every probe warning since P1 went
  into a `ScrubContext` nothing read, including the media probe's
  `MEDIA_TOO_LARGE`/`MEDIA_PARSE_FAILED`. `DocxMap` now passes its own
  warning list.
- **`clean_field_caches` and `clean_alt_chunks` are off in `balanced`, as
  the plan's table says, and both for the same reason:** they change what
  the reader sees on the page. An emptied field cache shows blank until
  Word recomputes it, and a removed altChunk removes visible text.
- **Content leakage marks what the redaction *did* scan, too.** The
  `ContentLeak` model's `scanned_by_redaction` is false for altChunk,
  SmartArt, deleted text and web-video HTML, and true for hidden text and
  field caches -- `DocumentIndex` walks a `w:vanish` run and a field's
  result runs, but never a `w:del`. Recording both is what makes the list
  usable as a coverage statement rather than a list of suspicions.

- **P5-Q1: `clean_hyperlink_urls` and `clean_spell_grammar_state` stay
  unpinned in the differential gate, with a guard.** Every other setting
  the frozen pre-P1 copy predates is pinned off in `POST_P1_SETTINGS`,
  because the copy will never implement it and the comparison is
  meaningless. These two are different: P5 *deepened* them onto new
  surfaces (`@w:tooltip`, `@w:docLocation`, a `HYPERLINK` field's own
  address; `w:proofErr`) rather than adding them, so they have pre-P1
  behavior the frozen copy does implement and the gate should keep
  covering. Pinning them would discard that coverage for nothing, and the
  other option -- adding the deepened surfaces to the gate fixture -- only
  buys a fourth permanent exception, since the frozen side can never match
  it. What was actually missing was the trap: nothing said what happens
  when a fixture later grows one of those surfaces. It now does:
  `test_no_fixture_carries_a_p5_deepened_surface` fails with the surface,
  the part and the setting to pin.

## P5 review closure (F1-F15)

A second review of the P5 story-part work. Every item is fixed with its
own behavior test and its own commit; the numbering is the review's.

- **F1 (namespace allow-list)** was already fixed when the pass began. Its
  gate grew assertions for the SmartArt anchor (`dgm:relIds`) surviving
  both `balanced` and `maximum`, and for the `dgm:`/`m:`/`ds:`/`w10:`
  classifications.
- **F2 `w16cid:paraId` in `commentsIds.xml` was never renumbered.**
  `ParagraphIdsProbe` covered `document.xml` and `commentsExtended.xml`
  only, while `probes/revisions.py` already renumbered that part's
  `durableId` -- so the part was half-rewritten and the paragraph
  correlation id survived. The part predicate and the attribute tuple are
  now one definition each, keyed into the shared `w14:paraId` map.
- **F3 `_unwrap` promoted the wrapper's property child.** Unwrapping
  `w:smartTag`/`w:customXml` moved `w:smartTagPr`/`w:customXmlPr` into the
  paragraph, which `w:p`'s content model does not allow. The property
  child is dropped with its wrapper.
- **F4 an identity field's cache was judged by its value alone.** `FILENAME`
  without `\p`, `TEMPLATE`, and `DOCPROPERTY Author`/`LastAuthor`/
  `Manager`/`Company`/`LastSavedBy`/`HyperlinkBase` wrote their cache back
  as plain text: the field code went and the secret stayed. Those keywords
  are now sensitive by keyword; `Title`, `Subject`, `Status` and the counts
  are content and still survive as text.
- **F5 the External image relationship outlived the blip link.** Dropping
  `a:blip @r:link` left the address in `document.xml.rels`.
  `OriginalFilenamesProbe` gained a plan phase that resolves those
  relationships from the `.rels` parts (a `.rels` entry can be written
  before the story part that references it is streamed, so this cannot be
  discovered in `apply`), a new `RemovalPlan.removed_relationship_ids`
  carries them, and `_scrub_rels` deletes them. Any other `r:` attribute
  naming a dropped id goes too, so nothing dangles.
- **F6 a `HYPERLINK`'s bookmark comes from `\l`, not from its first
  token.** Reading the first non-switch token took the tooltip or the URL,
  so the `\l` anchor was never seen and a referenced `_Toc` was deleted as
  unreferenced. A switch is consumed with its argument and the scan
  continues.
- **F7 a field inside a tracked deletion had no keyword.** Word writes its
  instruction as `w:delInstrText`, which the parser did not read, so no
  probe matched it and the cached identity shipped under every preset that
  retains track changes. A replacement run inserted into a `w:del` now
  carries `w:delText`.
- **F8 altChunk parts were found by filename.** `"afchunk" in name` is a
  guess about what Word called the file; a chunk named anything else
  produced no finding, no excerpt and no `ALTCHUNK_NOT_SCANNED` warning.
  The part is resolved through its `aFChunk` relationship, as `plan()`
  already did.
- **F9 `kitchen_sink_v2_balanced`** joins the v2 goldens. It is the only
  preset that reaches the paragraph-id *renumber* branch, the retained
  field cache and the retained altChunk.
- **F10 `\p` is not `\* MERGEFORMAT`.** `FieldInstance.arguments` skipped
  two tokens for every switch, so a flag swallowed the token after it --
  the path in `INCLUDEPICTURE \p "C:\..."` vanished from the reported
  locations. `fields.SWITCHES_WITH_ARGUMENT` names the switches whose next
  token is theirs.
- **F11 a too-deep field's `end` closed an outer field.** Past
  `MAX_FIELD_DEPTH` the `begin` was dropped but the `end` still popped the
  stack, truncating every enclosing field's extent (112 of 120 runs on a
  40-deep input). A suppressed-depth counter swallows those ends.
- **F12 `strip_hyperlink_target` dropped an unknown switch's argument.**
  The switch was re-emitted alone and its argument fell through to the
  address branch, so `\@ "d MMMM yyyy"` came back as a bare `\@`.
- **F13 a reference from a part the scrub deletes is not a reference.**
  `_bookmark_scan` counted references from headers `clean_headers_footers`
  was about to remove, keeping the bookmark and emitting a warning naming
  a part that is not in the output. The plan phase's per-part removal
  rules are now one predicate, `zip_postprocess.part_is_removed_by_settings`,
  shared by `_plan_removals` and the bookmark scan.
- **F14 anchor-only hyperlinks are kept, as this document always said they
  were.** `hardening._unlink_hyperlinks` unwrapped every `w:hyperlink`;
  one with no `r:id` carries no address at all and points at a bookmark in
  the same file, so `clean_hyperlink_urls` was breaking every
  table-of-contents entry and cross-reference. The claim in the probe
  docstring, here, and in the glossary is now true. The v1 goldens do not
  move (that fixture has no anchor-only hyperlink); the two v2 goldens do,
  by exactly the retained hyperlink, its bookmark, and the
  `BOOKMARK_REFERENCED_TOC_RETAINED` warning that follows.
- **F15 one parse per part per stream pass.** `PartEditor.parse()`
  reparsed the current bytes on every call, so ten story probes meant ten
  full parses of `word/document.xml` per document (measured). The tree is
  cached on the editor; a probe that mutates it publishes through the new
  `editor.write(root)`, which keeps the cache valid, while a raw
  `editor.data` assignment still drops it. Goldens and the differential
  gate are unchanged.

## P6 review closure (F1-F11, D1, Q1)

Twelve findings from the re-review of P6, each shipped with a behavior
test. Two of them (F5 and the one renumbered here as D1) changed a
decision rather than a line of scrub code.

- **F1 fonts referenced only from the style table.** The plan-phase
  reference scan skipped `word/styles.xml` entirely, so a font named only
  by `w:docDefaults/w:rPr/w:rFonts` or by a style's own `w:rPr` counted as
  unreferenced and `clean_font_fingerprint` pruned it out of the font
  table. The scan now reads the style-definition parts for *fonts* while
  still discarding their style-id contribution -- a style table defines
  styles, and counting its own `w:pStyle` would make every style its own
  referrer and prune nothing. `word/stylesWithEffects.xml` is treated the
  same way, and is why the scrub was not a fixed point: it was scanned
  for font references and then deleted, so a second pass lost the only
  reference to `Courier` and pruned it. The `default` scrub of the v2
  fixture is now byte-identical on a second run.
- **F2 `w:numStyleLink`/`w:styleLink`.** An `w:abstractNum` in
  `word/numbering.xml` points at the list style that owns its numbering,
  and that is routinely the *only* reference the style has. Both tags now
  count as style references, and `validate_package` checks them too --
  including in `word/numbering.xml`, which is not a story part and so was
  never reached by `_check_style_refs`.
- **F3 chartEx category labels.** `is_label_text` knew `c:v` in a string
  cache and `a:t`, but not `cx:pt`, the element a modern chartEx part
  spells its category labels with -- so a chart axis reading a person's
  name shipped through `clean_chart_labels`. A `cx:pt` under a
  `cx:strDim` is label text; under a `cx:numDim` it stays a plotted
  number. Golden delta: `kitchen_sink_v2_default` and `_maximum` now carry
  empty `cx:pt` elements where they pinned `London` and `New York`; the
  balanced golden is unchanged (`clean_chart_labels` is off there).
- **F4 the two Word privacy flags are removed, not set.** `clean_editor_state`
  set `w:removePersonalInformation` and `w:removeDateAndTime` to true.
  Word honours them by rewriting every revision's author to "Author" and
  dropping every `w:date` on the reviewer's next save -- which is exactly
  Marcut's own audit trail, since the redaction is written as
  `w:ins`/`w:del` track changes. Trading that for a flag Word would apply
  on a save the reviewer may never make is not a trade Marcut gets to
  make, so the flags go out with the rest of the editor state.
  `METADATA_HARDENING.md` and the report glossary say so, and say what
  removing `w:trackRevisions` means: the reviewer's own later edits are no
  longer tracked automatically until they turn track changes back on.
  **Superseded by Q3 (below): the flags are now left exactly as found.**
- **F6 `pid` renumbering.** The R4 retention deletes every custom property
  that is not an MSIP label and kept the survivors' original `pid`
  values, so a label that had been at `pid` 7 stayed there with nothing at
  2..6 -- a gap Word repairs. The survivors are renumbered from 2.
- **F7 the glossary's own headers and footers.** `clean_headers_footers`
  was documented as covering `word/glossary/header*`, but every prefix
  test matched `word/header*` only. The prefixes are one constant
  (`probes/_util.HEADER_FOOTER_PART_PREFIXES`) that the probe, the
  part-removal rule and the settings-attribution helper share, and the
  glossary parts are in it -- which brings their `w:headerReference` into
  the `w:sectPr` pruning as well, since the plan resolves the
  relationship ids from the `.rels` parts.
- **F8 custom theme colour names.** `clean_theme_identity` deleted `@name`
  from `a:srgbClr`, which never carries one. A custom palette's colour
  names live on `a:custClr` inside `a:custClrLst`, and those are what name
  a firm's brand guide. The inspect side reports them too.
- **F9/Q1 comment markers move to the stream pass.**
  `comments.CommentMarkersProbe` resolves the surviving comment ids in the
  plan phase and the stream pass prunes every
  `w:commentReference`/`w:commentRangeStart`/`w:commentRangeEnd` naming
  one that is gone, so a bare `rewrite_docx_zip()` no longer produces
  `COMMENT_REF_DANGLING`. `MetadataHardener` keeps its object-graph pass
  (it still runs first in the pipeline) and the two are idempotent
  together. The `_OBJECT_GRAPH_OWNED_CODES` exclusion is gone from
  `tests/test_package_part_probes.py`, and the differential gate carries
  the deepening as a fourth composable P6 exception.
- **F10 glossary styles.** `clean_style_fingerprint` matched
  `word/styles.xml` exactly, so a glossary that survives `clean_glossary`
  kept its own latent-style table, style rsids, personal-mail flags and
  leftover template styles. `word/glossary/styles.xml` is scrubbed the
  same way now.
- **F11 one plan-phase pass.** The bookmark scan and the style/font
  reference scan each made a full pass over the package's XML parts, so
  `word/document.xml` -- routinely the largest XML part -- was read and
  parsed twice before a single entry was streamed. `probes/plan_scan.py`
  is that single pass, shared through a cache keyed on the *identity* of
  the settings object it was computed for, because a probe's
  `plan(zin, items, settings)` signature gives it nowhere else to put a
  value another probe wants. Both old entry points stay as one-line
  delegations, and the memory bound is unchanged. A parse counter pins it.
- **D1 the built-in style list is gone.** `BUILT_IN_STYLE_IDS` was a
  transcribed ~150 of the ~370 ECMA-376 built-ins and globally
  permissive: it accepted `Heading1` in a document with no headings and
  no latent-style table, which is the dangling reference the check exists
  to find. A reference now resolves against the document's *own*
  `w:style` definitions, its own `w:lsdException` names, and the linked
  `<id>Char` half of each -- the `FootnoteTextChar` shape Word writes
  without declaring. An issue the *input* already had is suppressed where
  it belongs, in the baseline diff every caller computes
  (`scrub_metadata_only`, `_baseline_issues`). On the sample corpus that
  is the one `MSA Proposal 2MB.docx` `FootnoteReference` (the file
  declares no `w:latentStyles` at all) and four `SPA_ov*` `w:styleLink`
  ids their own `styles.xml` never defines.

## P5 follow-ups (NF1, NF2)

Two lower-severity findings from the same re-review, on the P5 field
parser:

- **NF1 a wrapper field's cache.** `{ IF { DOCPROPERTY Author } = "x" "a"
  "b" }` computes its result *from* the field nested in its instruction.
  `clean_identity_fields` replaced the nested `DOCPROPERTY` and left the
  `IF`'s own cached result -- the same author's name, still the visible
  document text. A wrapper (`IF`, `QUOTE`, `COMPARE`, `=`) holding a
  nested identity field whose cache is a secret now has its cache emptied
  and marked `w:dirty`, so Word recomputes it from the scrubbed
  instruction on open. Containment is resolved *before* any replacement,
  since replacing detaches the runs it reads.
- **NF2 `w:moveFrom`.** `fields.replace_field_with_text` tested only for
  `w:del` when deciding whether the replacement run carries `w:delText`
  or `w:t`. The source half of a tracked move is a deletion as far as run
  content goes, so scrubbing an identity field inside a `w:moveFrom`
  emitted `w:t` there -- markup Word rejects.

## Deferred from the P2 review (do not implement without re-scoping)

The P2 re-review (F1-F5, F7, F8/F10, Q2 above) closed every finding except
these three, deliberately deferred rather than folded into that pass:

- **F6: case-variant rename of sibling parts.** `normalize_container`
  renames a part whose ZIP spelling differs only in case from the spelling
  its own relationship or `Override` uses (see "The canonical shape"
  above), but does not also rename that part's `_rels/<name>.rels` sibling
  or any `itemProps*.xml` companion a custom XML part carries -- those keep
  their original spelling even after the part they describe is renamed.
  Narrow in practice (a case-variant part name is already a producer
  anomaly `normalize_container` is compensating for, and a case-insensitive
  filesystem masks the mismatch on macOS, which is why it has not surfaced
  as a real-document bug), but doing it correctly means resolving every
  sibling-naming convention (`.rels`, `itemProps`, and whatever a future
  part kind introduces) rather than special-casing the two known today.
- **F9: `revisions.authorship` and `story.track_changes` report the same
  underlying revisions as two separate rows.** `revisions.authorship`
  reports *attributes* (who/when) per revision-bearing part;
  `story.track_changes` reports *revisions* (what changed) -- deliberately
  split by the docstring in `docx_pkg/probes/revisions.py` so the same
  author is not collected twice into `identities`, but a reader of the raw
  `observations` list still sees two entries for what is, structurally,
  one tracked change. S3 (the inventory explorer UI, per the phasing table
  in `docs/plans/2026-09-10-metadata-inventory-v2.md`) is where this
  becomes a rendering decision -- surfacing the pair as one row with two
  facets -- rather than a P2 data-layer change that would have to guess at
  a UI it cannot yet see.
- **F11: `preserve_authors` matches on display name.** `DocxMap.author_name`
  ("Marcut" by default) is compared against `w:author`/`w15:author` as a
  literal string, both in `rewrite_docx_zip`'s stream-phase exemption and
  `probes/revisions.py`'s `_anonymize_element`/`_anonymize_person_element`.
  A document whose *editor* happens to be named "Marcut" (or whatever
  `author_name` is configured to) would be spuriously exempted from
  anonymization -- the match has no way to distinguish "this is Marcut's
  own redaction mark" from "a person named Marcut edited this document." A
  stabler identity (a reserved GUID-style author string, or a dedicated
  marker attribute Marcut's own `w:ins`/`w:del` elements carry and no real
  editor would) closes this properly, but changes the on-disk shape of
  every redaction mark Marcut has ever written and is a coordinated
  Python+Swift change, not a one-file fix.
## Swift explorer (S2)

`src/swift/MarcutApp/Sources/MarcutApp/MetadataExplorer/`. The condensed Swift
design record -- file layout, data flow, the S1-S6 decisions and the open
follow-ups -- is `docs/design/metadata_explorer_native.md`; this document stays
the contract and the phase status for both sides.

| File | Owns |
|---|---|
| `MetadataExplorerViewModel.swift` | Every piece of UI state (`LoadState`, section, criteria, snapshot, selection) and every derivation, memoized on a generation counter bumped per load; `reveal(observationID:)`/`reveal(part:)`/`reveal(category:)`; the injected `ExplorerActions` struct of closures |
| `ExplorerSection.swift` | The complete sidebar, grouped Summary / Who-When-Where / How / What Leaks / Container. Sections implemented in S3-S5 are selectable from S2 and name their phase |
| `Analysis/InventoryFilter.swift` | The pure reducer: query, the four intersecting facet sets, snapshot semantics, facet availability, histograms |
| `Analysis/InventoryVocabulary.swift` | Display order and labels for category/action/severity, kept out of the decode mirror |
| `MetadataExplorerWindow.swift` | `LifecycleUtils.openMetadataExplorerWindow`, deduping on `representedURL = record.jsonURL` exactly as `openReportWindow` does |
| `MetadataExplorerView.swift` | `NavigationSplitView`, toolbar search/filters/snapshot/actions |
| `Sections/*` | Overview, Observations (+ `.inspector`), Warnings, Residuals & Integrity, and the placeholder |
| `Components/*` | `SeverityBadge`, `ActionBadge`, `KeyValueGrid` |
| `Security/*` | `ReportPathContainment` and `ReportBurner`, extracted from `ReportViewer` and shared with it -- including `ReportBurner.collectBinaryExportURLs`, moved there in the S2 review so the explorer's burn and `ReportViewer.burnReport` erase the exact same set of files (the `binary_exports`/`large_exports` paths a report JSON names, not just its HTML/JSON pair and `forensic_explorer/`); the two burns are byte-for-byte identical now, which was not true before that fix |
| `MetadataExplorerLauncher.swift` | The `DocumentRedactionViewModel` extension that opens the window and supplies every outward action |

`MetadataSettingField`/`MetadataCleaningSettings.fieldRegistry` (71 entries:
`pythonKey`, `codingKey`, `keyPath`, `group`, `label`, and the `anchorID` that is
the accessibility identifier `MetadataGroupView` already assigns) is what
connects an observation's `setting` to a row in the settings sheet.

**Security invariants, all tested against the sources.** No `WKWebView` and no
`WebKit` import; no HTML construction; no filesystem path composed outside
`ReportPathContainment`; no `NSWorkspace.open` of anything in the report
directory. Untrusted document metadata reaches the screen only as a Swift
`String` in a `Text` (plan risk R10).

## Deviations from the plan (S2)

- **`ReportPathContainment.resolve` refuses an absolute path** rather than
  appending it to the report root. `URL.appendingPathComponent` treats a leading
  `/` as an ordinary component, so the pre-extraction code turned
  `/etc/passwd` into `<report dir>/etc/passwd` -- contained, but not the file the
  report named. `report_html.py` writes `data-file-path` from a relative
  `safe_path`, so no real report reaches that branch.
- **Snapshot semantics come from the action vocabulary, not the before/after
  value pair.** `before` excludes `introduced` and `not_present`; `after`
  excludes `removed` and `not_present`. An action is what states whether the
  thing existed on each side; a null `before` can equally mean "absent" or
  "not captured".
- ~~**`reveal(part:)` scopes the Observations table** rather than selecting a
  node in the Package tree, which lands in S4.~~ **Retired in S4:**
  `reveal(part:)` selects the part in the Package tree and expands the folders
  above it. The old behaviour survives as `revealObservations(forPart:)`, which
  the tree's own context menu calls.
- **The Overview shows `package.pre.total_bytes`, not a file size.** The
  contract's `FileRef` deliberately carries only `file_name`/`sha256` (F1: the
  inventory travels with the report and must not leak a local path), and carries
  no size at all, so the only size the inventory measures is the package side's.
- **`ExplorerActions.jumpToSetting` returns `Bool`.** Python's phases run ahead
  of Swift's, so an inventory can name a setting this build has no mirror for
  (`normalize_container`/`anonymize_revision_authors`, S6). The explorer reports
  that instead of opening an unfocused sheet.
- **The explorer's Share runs its own `NSAlert` disclosure** with `ReportViewer`'s
  exact copy, rather than reusing that view's SwiftUI `.alert`: the two live in
  different window hierarchies and only the text is worth sharing.
- **`LifecycleUtils.openSettingsWindow` uses the AppKit selector.** SwiftUI's
  `openSettings` environment action is only usable from inside a SwiftUI view,
  and the explorer opens Settings from an `NSWindow` it hosts itself. Both the
  Ventura and pre-Ventura selector spellings are tried.
- **The committed Swift fixtures were regenerated.** They predated the P1 review
  reshape and P2, so they carried `document.input` as a local path, the old
  `confidence` vocabulary, no `timeline[].count` and no `integrity` section.
  Regeneration commands are recorded in this document's Verification section.
- **`fieldRegistry` has 71 entries against 72 `CodingKeys` cases.**
  `cleanReviewComments` is a decode-only Swift legacy convenience flag with no
  Python field and no sheet row; it is never encoded, which is what the coverage
  test asserts.

## S2 review closure (2026-09-19)

Every finding from the S2 code review fixed, each with its own test:

- **F1** the explorer's burn now erases `binary_exports`/`large_exports` paths too
  (`ReportBurner.collectBinaryExportURLs`, moved from `ReportViewer`).
- **F2** `ReportBurner.secureEraseFile`/`secureEraseDirectory` unlink a symlink
  instead of following/descending into it; `ReportPathContainment.isContained`
  resolves symlinks before comparing paths.
- **F3** `severityRank` on both `InventoryObservation` and `InventoryResidual`
  was negating an already-descending-severity order, sorting least-severe
  first; both now pass `severity.order` through unchanged.
- **F4** the four facet menus follow the current snapshot, not every
  observation in the inventory; `reveal(observationID:)` is a no-op returning
  `false` for an observation no snapshot can show.
- **F5** the facets and the Observations table's sorted rows are memoized on
  `MetadataExplorerViewModel`'s existing generation-keyed cache instead of
  recomputing on every SwiftUI body evaluation.
- **F6** the explorer window's dedupe/close key is a synthetic
  `MetadataInventoryStore.RecordID.representedURL`, not the record's
  (sometimes-`nil`-until-loaded) `jsonURL`.
- **F7** the source-grep security-invariant tests now also scan the explorer's
  entry points in `ContentView.swift`/`MarcutApp.swift` (via marker comments),
  and assert the precise invariant: `NSWorkspace.shared.open` never appears,
  `activateFileViewerSelecting` may.
- **F8** (this document) `groups` is emptied to `{}`, not stripped; the
  Verification section now carries the current `swift test` count.
- **F9** a second "Jump to setting" while the metadata sheet is open now
  re-focuses: `MetadataCleaningSheet` observes `initialFocusKey` with
  `.onChange`, not only `.onAppear`.
- **O1** `MetadataInventoryStore.generations` entries are pruned on
  `evict`/`clearAll`, backed by a single monotonic counter so pruning cannot
  reintroduce the N2 race it looks similar to.
- **O2** `PythonKitBridge`'s two `extraEnv` literals build their inventory-v2
  keys from `ProcessRunner.inventoryV2EnvironmentKeys` instead of duplicating
  the strings.
- **O4** the `clearAll` race test asserts the specific `StoreError.unknownRecord`
  case instead of catching any error.

## Swift explorer (S3)

Six placeholder sections became real views. Every derivation is a pure type
under `MetadataExplorer/Analysis/`, memoized on the view model's existing
generation key; the views place marks and nothing else.

| File | Owns |
|---|---|
| `Analysis/IdentityLinker.swift` | The bipartite graph: identity -> observation -> part joins (through the contract's `identity_refs`, the only authoritative join), per-kind grouping, and the one Swift-side inference -- a `username` identity and an `email` identity whose local parts match |
| `Analysis/TimelineAnalyzer.swift` | Point building (severity from the most severe observation in `timeline_refs`, `count` for the ×N label), the unplaceable-timestamp list, the six anomaly rules, the 1980-01-01 normalization sentinel, the padded x domain and the five-year scroll threshold, and the merge with Python `forensic_findings` by `code` |
| `Sections/IdentitiesSectionView.swift` + `Components/BipartiteLinkView.swift` | Two columns joined by Canvas-drawn cubic Beziers whose endpoints come from `Anchor<CGRect>` preferences; hover/selection lights both sides; a `Table` underneath carries Copy/Reveal and is the accessibility path (the diagram is `accessibilityHidden`) |
| `Sections/TimelineSectionView.swift` | `PointMark` per event (symbol by kind, color by severity), `RuleMark`s for created/modified, `RectangleMark` bands with annotations for interval anomalies, a `chartOverlay` + `onContinuousHover` popover, the anomaly list and the "Could not place on axis" table |
| `Sections/LocationsSectionView.swift` | Distinct hosts/usernames summary plus the sortable table (value, kind, derived username/host, source count, Copy, Reveal) |
| `Sections/SoftwareSectionView.swift` | Producer facts grid, evidence, `zip_producer`, XML declarations, and `mc_ignorable` per part in a disclosure |
| `Sections/CorrelationSectionView.swift` | The identifier table, with the deferred cross-document comparison stated in the header |
| `Sections/ContentLeakageSectionView.swift` | The leak table with an `scanned_by_redaction == false` warning icon, and an inspector whose excerpt is plain `Text` and nothing else |

## Deviations from the plan (S3)

- **EXIF capture events are recognized by `source`, not by kind.** The frozen
  contract's `TimelineKind` has no `capture` member, and P3 (the media probes
  that will emit these) has not shipped, so `TimelineAnalyzer.isImageCapture`
  matches a source containing `exif`/`datetimeoriginal`. One predicate, so the
  rule and its test cannot disagree; a contract addition later replaces its
  body, not its callers.
- **The anomaly merge finds nothing to merge today.** The plan says to merge
  Python `forensic_findings` by `code`, and the merge is implemented and tested
  that way. But `pipeline._perform_forensic_analysis` writes findings with
  `severity`/`title`/`detail`/`evidence` and **no `code`**, onto the report root
  (`report["forensic_findings"] = {count, findings}`), while
  `docx_pkg/inventory.py` currently passes `forensic_findings=[]` into the
  inventory. So `inventory.forensic_findings` is empty in real output and every
  timeline anomaly a user sees today is a Swift rule. Python giving those
  findings stable codes and routing them into the inventory would make the merge
  live with no Swift change.
- **The timeline analyzer is not filtered by the search box.** Its rules compare
  events against each other (created vs modified, a revision against the
  document's lifetime), so running them over a search subset would invent
  anomalies that do not exist. The section filters its *visible* points instead
  (`filteredTimelinePoints`), and the anomaly list always reflects the whole
  timeline.
- **Search reaches the insight sections; the observation facets do not.**
  Severity/Category/Action/Part are properties of an observation, and an
  identity is not an observation -- a severity facet silently emptying the
  Identities list would be a bug. Identities and locations match on value and
  kind, the timeline on kind and actor.
- **The Software section's sidebar count is a fact count, not a list length.**
  The fingerprint is one object; S2 badged it with `evidence.count`, which is a
  count of provenance strings rather than of anything the section shows.
  `MetadataExplorerViewModel.softwareFactCount` counts the determined scalars
  plus the `zip_producer` keys plus the two per-part dictionaries.
- **`reveal(identityID:)` reveals the identity, not a filtered observation
  list.** There is no identity facet on the Observations table, so the table's
  Reveal action selects that identity's observations and lands there, while the
  Overview/identity reveal lands on the Identities section with the identity
  selected.
- **Content Leakage ships empty.** Nothing in the current engine populates
  `content_leakage` (P7 does), so the section renders an empty state that states
  what will be checked rather than reading as "this document is clean".

## Swift explorer (S4)

The Package section, the part inspector, and the two scrubbed-output actions.

| File | Owns |
|---|---|
| `Analysis/PackageTreeBuilder.swift` | The pure reducer: flat contract part names -> tree (splitting on `/`, and on `!` for a nested package's own parts), the `diff` join, the per-part severity join, and the Before/After visibility rule |
| `Sections/PackageSectionView.swift` | The `List` + `OutlineGroup` tree: icon by `PartKind`, size, diff badge, severity dot, strike-through and dimming for a removed part in After, and the "Scrubbed Output" toolbar menu |
| `Components/PartPreviewView.swift` | The trailing inspector: the part's facts and ZIP entry table, plus the preview -- text excerpt with "Load full text", raster image with its ImageIO properties, or a hex summary. `PartPreviewDecider` is the pure decision and `RasterPreviewFormat` the allow-list |

Snapshot semantics, the reason the builder takes one: **Before** is the package
Marcut read, so a part the scrub removed is present and ordinary and a part it
added does not exist yet; **After** is the package Marcut wrote plus the removed
parts, which the view dims and strikes through rather than the builder dropping.
"The scrub deleted this whole part" is a finding.

The preview rule, which is the security-relevant one: **the format is decided by
the bytes**. Only PNG/JPEG/GIF/TIFF/BMP verified by magic bytes reach `NSImage`,
capped at 25 MB; the part name, the content type and the contract's declared
`media_format` are all chosen by whoever wrote the document and none of them is
trusted. SVG is shown as text and EMF/WMF as a hex summary: both are instruction
streams the document controls.

## Deviations from the plan (S4)

- **"Open scrubbed output" reveals in Finder; it never opens.** The plan lists
  Reveal as the fallback. It is the only path: the explorer's own security
  invariant forbids `NSWorkspace.shared.open`, and handing a document that came
  out of an untrusted file to whatever application claims its type is exactly
  what that invariant exists to prevent. The menu item is labelled "Reveal
  Scrubbed Output in Finder" so it does not promise what it will not do.
- **The nested-package subtree is built from the `!` naming alone.**
  `docx_pkg/inventory.py` writes every part at `nested_depth=0` and lists nested
  packages only by name (`PackageSide.nested_packages`), so no real inventory
  carries a part inside a nested package today. The builder reads `nested_depth`
  from the part when it is there and derives the subtree from the contract's
  `outer!inner/path` spelling, which is what P3/P4 will populate; the tests
  cover it with contract JSON.
- **`export_path` is never populated by the current engine.** The contract
  declares it and the inspector implements the whole path -- containment
  resolution, the 2 MB text cap, the 25 MB image cap, Reveal in Finder -- but
  `inventory.py` sets it on no part, so today the text preview shows the
  inventory's `text_excerpt` (which the engine does write, gated on
  `MARCUT_ENABLE_DEEP_EXPLORER`) and the image/hex previews have no bytes to
  read. The inspector says so in place rather than showing an empty box.
- **The Package tree does not follow the search box.** A container listing with
  its middle nodes filtered out is not a container listing; searching belongs to
  the Observations table, which the tree's context menu reaches.
- **There is no record picker yet.** The explorer window is opened for one
  record kind, and `MetadataInventoryStore.Kind.title` ("Inspection", "Scrub",
  "Verification") is shown as the window's navigation subtitle. A picker that
  switches kinds inside one window is a later phase; the launcher already
  prefers `postScrubInspect` over `scrub` over `inspect`.
- **`generateMetadataReport(forFileAt:item:kind:runner:)` is a second method,
  not a parameterization of the existing one.** The existing inspect path owns
  the item's `metadataReportOutputURL`/`metadataReportHTMLOutputURL` and its
  error presentation, and its exact bridge-call sequence is pinned by the
  characterization goldens. A verification pass must leave both alone: what it
  produces is a store record and nothing else.

## S4 review closure (2026-09-19)

Every finding from the S4 code review fixed, each in its own commit with its own
test:

- **F1 -- the package tree's expansion was write-only.** The section rendered a
  bare `OutlineGroup`, which keeps expansion privately, so `reveal(part:)`
  filled `expandedPackageNodeIDs` and the tree never opened: a reveal from an
  observation or an Overview card selected a part inside a collapsed folder.
  Rows are `DisclosureGroup`s bound to that same set through
  `packageExpansionBinding(forNodeID:)`, and the list sits in a
  `ScrollViewReader` keyed on `selectedPartName`. The recursion lives in a named
  `PackageNodeRow` struct (a recursive `@ViewBuilder` method cannot infer an
  opaque return type in terms of itself).
- **F2 -- re-inspect succeeded silently.** Its Verification record was reachable
  only by returning to the document row and pressing Explore again. The launcher
  closure opens (or re-fronts) the explorer for `(item, .postScrubInspect)` on
  success, through a new injectable `presentInventoryWindow` seam so the
  decision is testable without an `NSApplication`.
- **F3 -- re-inspect ignored the app's busy state.** Every Python call goes
  through one FIFO worker thread, so a re-inspection queued behind a batch sat
  there until the 120 s bridge watchdog reported a failure that was really a
  queue. The shared half of `ContentView`'s Extract Metadata predicate moved onto
  `DocumentRedactionViewModel.isBusyForPythonWork`; `ContentView` reads it and
  keeps its view-local `isPreparing`/`isStopping`/`currentProcessingTask` on top,
  and the explorer reaches it through `ExplorerActions.isAppBusy`. Re-checked at
  the click, since a batch can start between the menu opening and the click.
- **F4 / F6 -- both reads asked for exactly the cap.** `loadExportedBytes` read
  `upToCount: maximumImageBytes`, so the decider's oversize guard could never
  fire and a 40 MB PNG came back as 25 MB of truncated PNG reported as
  "could not be decoded as an image"; `loadExportedText` called a file of exactly
  2 MB truncated with nothing left behind. Both read `cap + 1`.
  `loadExportedBytes` returns `BytesLoadResult` (`.bytes`/`.oversize`/
  `.unavailable`) and the inspector renders oversize as its own state.
- **F5 -- `!` was treated as a nesting separator on sight.** It is a legal
  character in a ZIP entry name, so `word/media/image!1.png` became a folder
  `image` holding a part `1.png`. It is a boundary only when the text to its left
  is itself a part of the package, or the part is already flagged
  `nested_depth > 0`.
- **F7 -- image properties showed key names, not values.** A nested `{Exif}` /
  `{GPS}` dictionary was flattened to its keys, so the camera, the capture date
  and the coordinates never reached the screen. One level of values is flattened
  instead (`Exif.Make`, `GPS.Latitude`), sorted by displayed label; deeper
  dictionaries are summarized rather than recursed so the table stays bounded.
- **F8 -- a repeated re-inspection orphaned its predecessor.** The previous run's
  temporary report JSON and HTML were left in the temp directory with nothing
  pointing at them. `ReportBurner.removeSupersededReport` is a plain delete, not
  the secure erase: a burn is the user saying destroy this, this is housekeeping
  of a file the app wrote seconds ago and replaced.
- **F9 / F10 -- whitespace debris and a doc comment that lied.** Double blank
  lines from the S4 commit, a statement split across a line break in
  `ProcessRunnerCompletionTaskTests`, and `sizeSummary(forPart:)` promising
  grouped digits while printing raw ones. Grouping uses a fixed comma, not a
  locale-aware formatter: every other value the inspector shows is byte-exact and
  locale-independent.
- Plus a dedicated test that an `export_path` symlink inside the report
  directory pointing outside it is refused -- an escape needs no `..`.

## Swift explorer (S5)

The Editing Sessions section, replacing the last placeholder.

| File | Owns |
|---|---|
| `Analysis/SessionMapModel.swift` | The pure reducer: `paragraph_sessions_rle` -> runs, `paragraph_parts` -> tick boundaries and placed part labels, the 12-hue cycling palette, the largest-session share, the narrow-run merge, the bar-chart label definition, and `SessionMetric` (what the bar chart plots) |
| `Components/SessionStripRenderer.swift` | The strip's drawing routine as a pure value, painting through `SessionStripSurface` -- a protocol whose only clipping verb is a layer, so a test can record every rectangle the strip paints |
| `Components/SessionStripFocus.swift` | What hover and pin mean together: the outlined paragraph, whether the popover is open, and the one-line hover caption |
| `Components/SessionStripView.swift` | The `Canvas` strip: one column per paragraph, hover -> caption, click -> pinned popover anchored to that column, hatched grey for unattributed text, part ticks and their labels |
| `Sections/SessionsSectionView.swift` | The summary (count, root rsid, largest share, sessions with tracked changes, ordering caveat, truncation/unlisted notices), the strip, the Swift Charts `BarMark` legend with its metric toggle, and the ten-column session `Table` |

What the section is careful about, throughout: an rsid identifies **a save, not a
person**. Two people editing the same copy share sessions, one person's two
sittings do not, and text pasted from another document keeps that document's
ids. `settings_rsids_order_heuristic` means the numbering comes from the order
`settings.xml` happens to list the rsids in, which Word does not promise is
chronological -- so the section labels the ordering and states the caveat rather
than letting session 1 read as "first".

The session map describes the **input document**: rsids are written by the
producing application and Marcut's scrub does not rewrite them, so the map is
built once and shown in both snapshots, labelled "(input document)".

Three rules the strip follows, each of which was a review finding:

- **Clipping is a layer, never a second `clip` call.** `GraphicsContext.clip`
  *accumulates* -- a second clip intersects with the first rather than replacing
  it, so the hatch's "reset" clip confined every later run to the unattributed
  run's rectangle. The renderer paints through `SessionStripSurface`, whose only
  clipping verb is `clipped(to:)` (a `drawLayer`), so the broken form cannot be
  written.
- **Ties in the narrow-run merge go to the session.** A merged block takes the
  session owning the most paragraphs in it; between two sessions the lower index
  wins, and unattributed text wins a block only when it *outweighs* every session
  in it. A tie going to "no session" would claim less than the data supports.
- **An index `sessions[]` does not describe is not a session.** A report can
  attribute a paragraph to session 7 and never describe session 7. Those runs are
  hatched like unattributed text, the caption and popover say the index is not
  described rather than printing "Session 7" over five blank fields, and the
  section summary carries a notice row.

Hover and pin are two registers, not one (F3): hovering writes a one-line caption
under the strip -- cheap, no window, no focus change -- and a click *pins* a
paragraph, which is what opens the popover, anchored to that paragraph's own
column. A popover presented on hover takes key focus, which ends the hover that
opened it, so the old form flickered. Clicking the pinned column again unpins it.
Bars in the chart are selectable the way the caption says they are: a
`chartOverlay` tap maps y back to the bar's label through the one
`SessionMapModel.barLabel` definition and calls `toggleSession`.

Two things are cached rather than recomputed per frame: the session map itself is
keyed on the view model's generation alone (it describes the input document in
both snapshots, and the search box filters only the table), and the width-merged
runs the canvas paints are cached on (generation, width) -- `onContinuousHover`
re-draws on every mouse move, and merging thousands of runs per frame is the kind
of cost that only shows up on a real document.

## Deviations from the plan (S5)

- **The contract has no `samples[]`.** `inventory_schema.SessionMap` carries
  `ordering`, `rsid_root`, `sessions[]`, `paragraph_sessions_rle`,
  `paragraph_parts`, `unlisted_rsids` and `truncated` -- and no per-paragraph
  excerpts. The plan's paragraph popover calls for one. The Swift mirror declares
  `InventorySessionSample` and decodes `samples` with the same
  `decodeIfPresent ?? []` every other list uses, so the popover lights up the day
  P7 emits it; until then it says "no sample" and explains why. **P7 should add
  `samples: List[SessionSample]` (`paragraph_index`, `session_index`, `excerpt`)
  to `SessionMap`**, budgeted like every other sample list.
- **Part labels are placed at their ticks, and dropped when crowded.** The plan
  shows a row of part names under the strip. Evenly spaced names sit under parts
  they do not name, which is worse than no label, so each label sits at its own
  tick (clamped inside the strip) and a label closer than 56 points to the last
  one placed is dropped rather than overprinted.
- **Hover state lives in `SessionStripView`, not on the view model.** The plan
  names `vm.hoveredParagraphIndex`. `onContinuousHover` fires on every mouse
  move, and hover state on the section would re-evaluate the bar chart and the
  session table on every pixel of movement -- the S3 F8 finding, one section
  later. Only the *pinned* paragraph (a deliberate click, which must survive a
  re-render) and the selected session reach the view model.
- **Ten table columns for twelve contract fields.** SwiftUI's `Table` tops out at
  ten. `is_root`/`listed_in_settings` are badges on the rsid they describe and
  `rpr_change_count` is a secondary value in the Runs column, so nothing is
  dropped; the paragraph popover and the summary carry the same facts again.
  The table is its own `SessionTable` view because ten columns in the section's
  own body do not type-check in reasonable time.
- **The narrow-run merge is a drawing concern, not a data one.** `Model.runs` is
  always the full RLE; `drawableRuns(width:)` merges only for painting, so a
  hover still resolves to the true session for that paragraph even where the
  strip drew a merged block.
- **`largest-session share` is measured in characters.** A session that touched
  one character in each of forty paragraphs did not write the document. Falls
  back to paragraph coverage only when every `char_count` is zero, and the label
  says which basis it used.
- **`PlaceholderSectionView` is deleted.** Every sidebar destination now renders
  a real view. `ExplorerSection.isImplemented`/`plannedPhase` survive (returning
  `true`/`nil` for every case) as the hook a future section would use to say it
  has no view yet.
- **Sessions do not follow the Before/After picker.** There is no After side to
  measure: the scrub does not rewrite rsids. The search box does filter the
  table (by rsid and author) the way it filters every other insight section.

## S5 review closure (2026-09-19)

Every finding from the S5 code review fixed, each in its own commit with its own
test:

- **F1 -- the strip rendered mostly blank after any unattributed text.**
  `GraphicsContext.clip` accumulates, so the hatch's "reset" clip intersected
  with the run's rectangle and confined every later fill to it. The drawing
  routine moved to a pure `SessionStripRenderer` painting through
  `SessionStripSurface`, whose only clipping verb is a layer; a recording surface
  asserts that every run after an unattributed one still paints and that the
  hatch is the only thing drawn clipped.
- **F2 -- the strip re-merged its runs on every frame.** `onContinuousHover`
  re-draws on every mouse move. The merge moved onto the view model, cached on
  (generation, width), with a counter the test asserts against.
- **F3 -- the popover was presented on hover.** A popover takes key focus, which
  ends the hover that opened it. Hover now writes an inline caption under the
  strip; the popover belongs to a pinned paragraph and is anchored to that
  paragraph's column. `SessionStripFocus` holds the meaning of the two registers
  together and is what the test drives.
- **F4 -- an RLE index with no `sessions[]` entry painted a real colour** and
  captioned itself "Session 7" over five blank fields. Those runs are hatched,
  the caption and popover say the index is not described by the report, and the
  summary carries a notice row.
- **F5 -- the merge tie-break contradicted its own doc comment.** It seeded the
  contest with the unattributed weight and compared with a strict `>`, so an
  unattributed tie beat every session. Sessions now compete among themselves
  (lower index wins) and unattributed wins only outright.
- **F6 -- `ExplorerSection.isImplemented`/`plannedPhase` were dead** once S5
  landed the last section, and the tests covering them asserted `true == true`.
  Both deleted; the sidebar coverage test asserts the sessions badge against real
  rows instead.
- **F7 -- the bar chart was not selectable** though its caption said the bars
  were the control and `toggleSession` had no caller at all. A `chartOverlay` tap
  maps y back to the bar's label through `SessionMapModel.barLabel` and calls it.
- **F8 -- `isBusyForPythonWork` mixed `@Published` terms with a plain property**
  on `BatchCoordinator`, so a run starting or finishing changed the gate without
  telling SwiftUI. The coordinator mirrors `processingTasks` into a `@Published`
  property from that dictionary's own `didSet`.
- **F9 -- the session map was keyed on (generation, criteria, snapshot)** though
  it depends on the generation alone, so every keystroke in the search box
  rebuilt the whole strip.
- **F10 -- part labels were evenly spaced regardless of their ticks**, so a label
  could sit under a part it did not name. Each label sits at its tick, clamped
  inside the strip, and crowded labels are dropped rather than overprinted.

Swift suite after the closure: 363 tests, 4 skipped, 0 failures.

## S3 review closure (2026-09-19)

Every finding from the S3 code review fixed, each with its own test:

- **F1** the Before/After snapshot picker was observation-only: Identities,
  Locations and Content Leakage kept showing an entry that only ever existed
  through a `removed` (or not-yet-`introduced`) observation even after
  switching to After -- a removed author still showed linked to `core.xml`.
  `IdentityLinker.build` and `InventoryFilter.locations`/`contentLeaks` now
  take the current snapshot: an identity or location backed only by an
  out-of-snapshot observation, or a content leak whose own `action` says the
  same, is dropped in the snapshot that does not contain it (join through
  `identity_refs`/`location_refs`; a content leak carries its own `action`
  directly). `TimelineAnalyzer.build` keeps running every anomaly rule over
  the whole timeline regardless of snapshot -- filtering the rules' input
  would invent or hide anomalies that do not exist -- but now marks an
  anomaly whose every cited event is backed solely by out-of-snapshot
  observations (`Anomaly.isOutOfSnapshot`), surfaced as a small badge in
  `TimelineSectionView`. Correlation IDs are left unfiltered: the frozen
  contract has no `correlation_refs` join from an observation to a
  correlation id, so there is no data path to scope them to a snapshot --
  the same limitation the "deferred cross-document comparison" deviation
  above already lives with.
- **F2** `IdentityLinker.Graph.parts(forIdentity:)`/`identityIDs(forPart:)`
  were an O(links) scan each, called once per link while
  `IdentitiesSectionView` drew the bipartite diagram -- an O(links²) cost
  paid on every hover. Both are now O(1) dictionary reads
  (`partsByIdentity`/`identitiesByPart`) precomputed once in `build`.
- **F3** `IdentitiesSectionView`/`LocationsSectionView`/
  `CorrelationSectionView`/`ContentLeakageSectionView` each sorted their
  table's rows inline in `body` on every SwiftUI render. All four now go
  through a dedicated (derivedKey, sortOrder) memoized cache on
  `MetadataExplorerViewModel` (`sortedIdentityNodes`/`sortedLocations`/
  `sortedCorrelationIDs`/`sortedContentLeaks`), the same pattern
  `sortedObservations`/`sortedResiduals` already use;
  `filteredTimelinePoints`/`filteredUnplacedTimelineEvents` are computed once
  per `recomputeIfNeeded()` cycle instead of re-filtering the whole timeline
  by the search box on every access.
- **F4** `pipeline._perform_forensic_analysis` writes no `code` today (see
  the deviation above), and the merge's old id formula (`[code] +
  eventIDs`, `eventIDs` always `[]` for a Python finding) collapsed every
  codeless finding onto the literal `"FORENSIC_FINDING"` id, so only one
  such finding ever rendered, with a blank title (the old title fallback was
  `finding.code`, itself empty). `TimelineAnalyzer.Anomaly.id` is now a
  stored field instead of computed from `code`/`eventIDs`: the real code
  when present, else the finding's position plus a hash of its detail text.
  A blank title falls back to the finding's own detail text before the code
  label.
- **F5** `IdentityLinker.Node.isUnlinked` read `parts.isEmpty`, but `parts`
  drops observations the contract left partless, so an identity linked only
  through a partless observation badged "no observation" in the diagram
  while a real link (through the `""` source group) was drawn for it. It now
  reads `observationIDs.isEmpty`.
- **F6** `MetadataExplorerViewModel.softwareFactCount` omitted `confidence`
  and `evidence`, both of which `SoftwareSectionView` renders (`confidence`
  as a `softwareFacts` row, `evidence` as its own block when non-empty, like
  `mcIgnorable`/`xmlDeclarations`). A fingerprint whose only fact was one of
  those two counted 0, so the sidebar badge and the "No software
  fingerprint" empty state (gated on `count > 0`) disagreed with the section
  actually rendering content.
- **F7** `makeSectionCounts` used unfiltered inventory totals for
  identities/timeline/locations/correlation/leaks while the section bodies
  render the filtered lists. It now takes the already snapshot- and
  search-filtered counts, computed after those caches exist in
  `recomputeIfNeeded()`.
- **F8** `hoveredPointID` was `@State` on the whole `TimelineSectionView`, so
  `onContinuousHover` firing on every mouse move over the plot re-evaluated
  the section's entire `body` -- recomputing the anomaly list and the
  "Could not place on axis" table on every pixel of movement, though neither
  reads it. The chart, its hover handling and its popover are split into a
  private `TimelineChartView` child that owns the hover state alone.
- **F9** `IdentityLinker.heuristicLinks` was O(usernames x emails) with a
  per-pair local-part derivation and lowercase; it now builds one
  local-part-to-emails dictionary once.
- **F10** the user guide said timeline points are "sized by" how many
  identical events were folded together; they are annotated with an ×N
  label above the mark, not sized.
- **N4 residual** the entry-point marker-region invariant's host-file list
  (`explorerEntryPointHostFiles` in `MarcutAppTests.swift`) is itself a
  hand-maintained list of the files outside `MetadataExplorer/` that may
  host an entry point, with nothing checking that the list is exhaustive. A
  new test (`testExplorerEntryPointHostFileListIsExhaustive`) greps every
  other Swift source under `Sources/MarcutApp` for the same two entry-point
  tokens (`openMetadataExplorer`/`MetadataExplorerLauncher`) and fails if a
  hit lands in a file not already on the list, rather than deriving the list
  itself (which would require the test and the production list to share one
  source of truth) -- an unlisted host is now a loud test failure instead of
  a silent gap.

## S2 re-review closure (2026-09-19)

Six leftovers from the second S2 review, each with its own test:

- **N1** `SettingsView.consumePendingMetadataFocus()` reloaded
  `MetadataCleaningSettings.load()` unconditionally, so a second "Jump to
  setting" while the sheet was open replaced the binding it was editing and
  discarded unsaved toggles. The decision moved into the pure
  `MetadataFocusPresenter`, which reloads only when the sheet is closed.
- **N2** a repeat jump to the *same* setting never re-focused, because
  `.onChange(of: initialFocusKey)` does not fire on an unchanged value. The key
  travels in a `MetadataFocusRequest` with a monotonically bumped `sequence`.
- **N3** `ReportBurner.secureEraseFile` now `fstat`s the opened descriptor and,
  when the link count is above one, unlinks without overwriting -- the shared
  inode is reachable under a name this burn does not own. The doc comment states
  both that hard-link residual and the check-then-open TOCTOU window.
- **N4** the F7 marker regions were evadable: a new test asserts every
  `openMetadataExplorer`/`MetadataExplorerLauncher` occurrence in
  `ContentView.swift`, `MarcutApp.swift` and `DocumentRedactionViewModel.swift`
  lies inside a marked region.
- **N5** `load(from:)` entered `.loading` without bumping the generation, so a
  reload kept serving the previous inventory's derived values; it now goes
  through `beginLoading()`.
- **N6** the residuals table sorted inline in its `body`; it now uses
  `sortedResiduals(order:)`, the same memoized cache the observations table uses.

## Swift settings mirror (S6)

The last 22 Python settings reach Swift, and with them the two mechanisms that
keep the two `MetadataCleaningSettings` from drifting again.

| File | Owns |
|---|---|
| `MetadataCleaningSettings.swift` | The 94 mirrored fields (93 at S6), the three presets, `settings(for:)`/`legacyPreset(of:)`, the upgrade-safe `init(from:)`, and the CLI flags |
| `MetadataSettingField.swift` | The registry: Python key, coding key, keyPath, sheet group, label, description, warning, anchor id -- 94 entries (93 at S6) |
| `MetadataCleaningSheet.swift` | Groups 7 ("Fingerprints & Identifiers", 16 rows) and 8 ("Container & Nested Content", 6), rendered from the registry; the six legacy groups stay hand-built |
| `scripts/dump_metadata_settings_keys.py` | `--write`/`--check` for `Tests/MarcutAppTests/Fixtures/metadata_settings_keys.json` (names + every field's value under each preset) |
| `MetadataExplorer/Analysis/RecommendedSettingsDeriver.swift` | The pure rule turning findings into toggles |
| `MetadataExplorer/Components/RecommendedScrubSheet.swift` | The confirmation: what it would enable, the label opt-in, the persist checkbox |

**The R2 upgrade rule.** A profile persisted before these fields existed carries
71 keys. Defaulting the missing 22 to the struct's own defaults would turn a
saved Maximum profile into Custom (Maximum and the defaults disagree about the
created/modified dates) and a saved Balanced one into Custom too (Balanced turns
six of the new fields off). `init(from:)` therefore decodes the legacy half
first, matches it against the presets **on the legacy fields alone**
(`legacyPreset(of:)`, which reads the registry's non-inventory-v2 groups), and
defaults the new fields from whichever preset that was -- Balanced when the
legacy half is genuinely custom, which is what `.default` already is.

**The recommendation rule**, in full: an observation contributes a toggle only
when its action is `preserved` or `report_only` (not `unsupported`/`failed`,
which describe a parser outcome no setting changes), its severity is `medium` or
above, and its `setting` resolves in the registry. It never clears a setting, so
accepting a recommendation cannot re-open something the user closed.
`clean_sensitivity_labels` is held back behind its own checkbox (R4), and a
setting this build does not mirror is counted as `unmapped` rather than dropped.
The run goes through `DocumentRedactionViewModel.startMetadataScrub(for:overridingSettings:)`
-- the same `MARCUT_METADATA_SETTINGS_JSON` path as any other settings value,
for one document, without writing UserDefaults unless the sheet's third checkbox
asked for it.

## Deviations from the plan (S6)

- **The CLI flags are mirrored too.** The plan only asked for fields, presets and
  the Swift property. `toCLIArguments()` now also emits the 22 `--no-...` flags,
  so `MARCUT_METADATA_ARGS` is a complete second expression of the same choice
  rather than a 71-field subset of the JSON's 93. Nothing depended on the subset
  -- the JSON is applied first and the args after -- but a partial channel is a
  trap for whoever next debugs a settings mismatch from a log line.
- **The registry, not the sheet, is what the fixture test checks.** The plan
  named `testSettingsRegistryMatchesPythonKeyFixture` as a key-and-preset check.
  It also asserts distinct coding keys per entry and that the encoded payload has
  as many keys as the fixture, because the failure that actually matters is a
  *property that exists but is missing from the registry*: the Python-side parity
  test sees the `CodingKeys` enum and would pass, while the sheet would have no
  row for the field and "jump to setting" would refuse a key Python emits.
- **`MetadataSettingField.description` is spelled `fieldDescription`.**
  `description` on a type that also conforms to `Hashable` collides with
  `CustomStringConvertible`'s in a way that reads as a bug at the use site.
- **The six legacy groups were not migrated** in S6 itself. The plan allowed for
  it ("migrate opportunistically"); doing it would have rewritten ~470 lines of
  sheet for no behaviour change, in the same PR as the mirror. The S6 review
  (F2) took the half that mattered: their **labels** now come from the registry
  through `legacyItem(_:description:warning:binding:)`, so nothing spells a label
  twice, while their descriptions and bindings stay hand-written.
- **The explorer's scrub gate is re-checked after the output-directory resolution
  (N2).** `startMetadataScrub` checked `isBusyForPythonWork` and then awaited
  `OutputArtifactManager.resolveOutputDirectory`, which suspends -- under the Downloads
  preference it awaits a real file-access grant, which takes as long as the user takes.
  A batch, or a second explorer scrub, starting inside that window passed its own entry
  check while this run sat suspended past its own, and both then queued on the single
  FIFO Python worker thread, where the second waits out the 120 s bridge watchdog and is
  reported as a failure that is really a queue (S4's F3, one method along). The predicate
  is re-checked on the near side of the call and the run bails rather than queueing. The
  suspension is made to happen on demand by `metadataScrubResolutionHook`, a seam
  production never installs, in the same spirit as `presentInventoryWindow`.
- **"Setting not available in this version" is kept, not deleted.** It is now
  unreachable for any key this Python version emits (a test walks all 93), but an
  inventory written by a newer engine can still name one, and silently opening an
  unfocused sheet would be worse than saying so.

## S6 review closure (2026-09-20)

Every finding from the S6 code review fixed, each in its own commit with its own
test:

- **F1 -- a declined recommendation outlived its run.** `ProcessRunner`'s
  `scrubDocumentMetadataOnly(_:destination:overridingSettings:)` applied the
  override through `applyMetadataSettingsEnvironment`, which is `setenv`, and
  never put the previous values back. The Python side builds its settings from
  `MARCUT_METADATA_*` on the process environment (`_metadata_settings_from_env`)
  and the inspect path applies nothing of its own, so the next inspect or
  re-inspect was evaluated against settings the user had explicitly declined to
  save, reporting `document.preset` as `custom`. The three keys are now
  snapshotted before the override and restored in a `defer`; the
  snapshot/restore pair moved from `DocumentShareService` onto `ProcessRunner`
  beside the key list, so both one-shot-override call sites share one
  implementation. The test drives an overridden scrub followed by an inspect and
  asserts on the two recorded bridge calls: the scrub carries the override, the
  inspect carries the saved settings and the saved preset again.
- **F2 -- 71 labels spelled twice.** The legacy sheet rows wrote their labels
  inline while the registry carried the same strings to build anchor ids from, so
  a label edited at the row would have left "jump to setting" scrolling to an
  identifier no row carries. Legacy rows go through `legacyItem(_:...)`, which
  reads the label from the registry by coding key; the six legacy groups' item
  arrays moved out of `body` into properties so a test can read what the sheet
  renders. The test holds every rendered `(group, label)` pair across all eight
  groups against the registry, in order, and asserts all 93 anchor ids are
  unique.
- **F3 -- an unknown severity was dropped silently.** A severity string this
  build does not recognize decodes as `.unknown`, which sorts below `.info` and
  so failed `RecommendedSettingsDeriver`'s `>= .medium` gate -- the one case
  where the gate discards a finding because the app is older than the engine that
  wrote the report. Those observations are now reported as `unmapped`, the same
  as a setting with no Swift mirror, and the recommended-scrub sheet's line is
  reworded to cover both. An unknown severity still never turns a setting on.
- **F4 -- groups 7 and 8 had no dividers.** Groups 1-6 are separated by
  `Divider()`; the two registry-built groups ran into group 6 and into each
  other. The test counts the dividers in the sheet body's static view-tree type.

## Queued follow-ups landed before P8 (Q1-Q7)

Seven small items raised in review after P7 and landed ahead of the P8
slice, each with its own commit and behavior test
(`tests/test_queued_metadata_followups.py` unless named otherwise).

- **Q1 comment ids are scoped to their story.** A comment id is unique
  only inside its own document, and `word/comments.xml` and
  `word/glossary/comments.xml` both number from zero. The part-removal
  prefix a comment scrub uses matches `word/comments*` only, so the
  glossary's comments part routinely survives a scrub that removes the
  main document's -- and with one global `RemovalPlan.surviving_comment_ids`
  set, a surviving glossary comment 2 shielded the main document's marker
  2 and a bare `rewrite_docx_zip()` left a dangling reference
  (`COMMENT_REF_DANGLING`). The set is a dict keyed by story scope
  (`word`, `word/glossary`) now, and the stream pass resolves each marker
  against its own scope.
- **Q2** the `clean_editor_state` field docstring still described the
  pre-P6-F4 behavior (that it *sets* the two Word privacy flags).
- **Q3 the two Word privacy flags are left exactly as found** -- neither
  set nor removed, superseding P6-F4's decision to remove them. Marcut
  still never *sets* `w:removePersonalInformation`/`w:removeDateAndTime`,
  for F4's reason: Word honours them by rewriting every revision's author
  to "Author" and dropping every `w:date` on the reviewer's next save,
  which is the `w:ins`/`w:del` audit trail the redaction itself writes.
  But removing one the author already set is a privacy *downgrade*: the
  flag is their standing instruction about their own document, set in
  Word's own Document Inspector or its save-time checkbox, and deleting it
  silently turns that protection off for every later save. A scrubber does
  not get to move in that direction, and the author's choice outranks the
  audit trail Marcut would prefer to keep. The flags left
  `EDITOR_STATE_TAGS`; `PRIVACY_FLAG_TAGS` is now report-only, and
  `inspect` reports a document that carries nothing but the flags.
- **Q4 the matrix reports only what a toggle introduced.** Every matrix
  row re-listed the integrity issues the *input* already had (the sample
  corpus's dangling `w:styleLink`s and undeclared latent styles), which
  buried the one row that actually broke something. The script computes
  an input baseline once and applies the same key diff the pipeline does;
  an issue the input already had is counted in a separate
  `preexisting_issues` column instead of listed. An unreadable input
  never fails the run.
- **Q5 one bound for every plan-phase scan.** `story.MAX_BOOKMARK_SCAN_BYTES`
  and `styles_fonts_theme.MAX_REFERENCE_SCAN_BYTES` were dead the moment
  F11's shared pass landed, and `comments.MAX_COMMENT_SCAN_BYTES` was a
  third copy of the same 4 MiB number. `plan_scan.MAX_PLAN_SCAN_BYTES` is
  the single bound now, and the comments scan reads it.
- **Q6 the comment-id scan joins the one plan pass.**
  `CommentMarkersProbe.plan` parsed `word/comments.xml` itself, a part the
  shared pass had already read for bookmark and style references. The walk
  moved into `plan_scan` (`collect_surviving_comment_ids`) and the probe
  reads the result, so there is no second reader to disagree with the
  first. The parse counter covers the comments part now.
- **Q7 golden cover for four P6 review fixes.** Each of P6-F7 (the
  glossary's own headers and footers), P6-F8 (custom theme colour names on
  `a:custClr`), the comment-marker stream pass and the nested-field parser
  shipped with a unit test, but none of them was reachable from the
  kitchen-sink v2 fixture -- so the goldens, which are what catch a
  regression nobody wrote a test for, looked straight past them.
  `build_kitchen_sink_v2_docx` now also injects
  `word/glossary/header1.xml`/`footer1.xml` with the `w:sectPr` that
  references them, an `a:custClr` carrying a brand-guide colour name, a
  comment (`w:id="4"`) anchored two levels down inside a table cell, and
  an `IF` field whose instruction contains a `MERGEFIELD`
  (`inject_q7_surfaces`, `V2_Q7_VALUES`).

  Two fixture details are deliberate. The colour name is *not* "Acme":
  a custom colour name is reported as an organization identity, and
  reusing the fixture's own pervasive firm name made the leak corpus flag
  its own scenery (the `Acme_Matter_2024` bookmark, the "Acme schedule
  list" numbering name) as residuals. And comment 4 is spliced into
  `word/comments.xml` as bytes rather than re-serialized, because the leak
  corpus substitutes on the literal `w:author="Tester"` and an
  ElementTree round-trip would rebind the prefix to `ns0`.

  **The v2 goldens were re-baselined.** The delta, per variant:

  - `default` and `maximum`: `word/document.xml` (the table and the `IF`
    field) and `word/theme/theme1.xml` (the `a:custClrLst`, whose `@name`
    the scrub removes and whose `a:srgbClr` value it keeps -- exactly what
    P6-F8 fixed). The glossary and the comments are removed wholesale by
    both presets, so the new glossary parts and comment 4 leave no trace.
  - `balanced`: the same two parts, plus
    `word/glossary/header1.xml`/`footer1.xml` as new retained parts, the
    `w:headerReference`/`w:footerReference` in
    `word/glossary/document.xml`, the new `.rels` entries and content-type
    overrides, comment 4 in `word/comments.xml`, and
    `REVIEW_COMMENTS_NOT_SCANNED` counting two retained comments instead
    of one.

  No shipped preset combines a *retained* glossary with header/footer
  cleaning (`balanced` turns both off, `default`/`maximum` turn both on),
  so the goldens pin the glossary header/footer as parts rather than
  pinning F7's `w:headerReference` pruning; that stays covered by its unit
  test in `tests/test_p6_review_followups.py`.

## P8: the legacy capture, the delegate map, and the generated doc

Three things, one theme: there is one inventory now, and the registry is
the only place a metadata surface is described.

### The legacy capture is gone

`pipeline._read_metadata_values` (1,120 lines of `python-docx` capture)
and the hardcoded eighty-eight-row `(field, setting, before_key)` table in
`_build_scrub_report` are deleted. `legacy_report.legacy_groups_from_inventory`
derives the same six groups, the same `{field, before, after, status}` row
shape and the same `summary` totals from the observations of one probe
pass, keyed on each `ProbeSpec.glossary_key` -- which
`registry.assert_parity()` already required to exist in
`report_html._FIELD_GLOSSARY`. `ScrubReport` still requires
`summary`/`groups`; `report_html` is untouched.

`_build_scrub_report` builds the inventory itself and returns
`(report, inventory)`; `_attach_inventory` only serializes it (and still
only when `MARCUT_INVENTORY_V2` is set -- the groups need the inventory
either way, so it is built either way). The pipeline's own forensic
heuristics read the inventory (the `docProps` observations plus the
timeline's ordered actors) and `inventory.merge_forensic_findings` puts
their findings back into it, in the same position ahead of the
package-level probe heuristics. The inventory's own warnings now reach
`report["warnings"]` whether or not the payload is emitted, which is what
the capture's truncation warnings used to do.

Also deleted: `_legacy_capture_oversized` and
`LEGACY_CAPTURE_SKIPPED_OVERSIZED` (the bounded OPC reader is the only
thing that opens a package now, so N7's guard has nothing left to guard --
an oversized part is reported by `INVENTORY_PART_TOO_LARGE`), and
`_detect_encryption` with its "Package Encryption" row. `metadata_report_only`
checks its input explicitly, because the `python-docx` load that used to
fail a missing or corrupt file went with the capture.

**Rows that disappeared.** The legacy table emitted a row for every field
whether or not the document carried the surface, so most of its
"unchanged" rows said only that the document had no VBA project. A row now
appears only for a surface the document has. On the kitchen sink the six
groups go 88 rows -> 58, and twenty glossary keys the table never had
(`Editor State`, `Automatic Bookmarks`, `People & Presence`, `Style
Fingerprint`, `Theme Identity`, `Chart Source Data`, `Office Add-ins`, ...)
appear for the first time. Of the legacy field names that no longer appear
anywhere, each was checked against the fixture:

- Most (`VBA Macros`, `Digital Signatures`, `Printer Settings`,
  `Ink Annotations`, `Document Versions`, `Watermarks`, `Data Bindings`,
  `Document Variables`, the four `Nuclear Option:` rows) name surfaces the
  document does not have. They come back the moment it does;
  `tests/test_metadata_scrubbing.py` covers each against a document that
  has it. (P8-F2: this list said `Embedded Files` too, which was wrong --
  see the collapses below. The audit is corrected here rather than
  rewritten in place, because the wrong entry is the interesting part: a
  collapse and an absence look identical from the row table alone, and
  only the registry says which one happened.)
- `Hyperlink List (HLinks)`, `Heading Pairs`, `Titles of Parts`,
  `Content Type`, the nine `Rights (Copyright)`/`Publisher`/`Type (DC)`/...
  rows, `Digital Signature Details` and `Printer Settings Details` were
  *second* rows on a surface another row already reported. They collapsed
  into the row whose probe owns the scrub (`Extended Dublin Core`,
  `Document Statistics`, `Digital Signatures`, `Printer Settings`).
- `Embedded Files` is a collapse too, not an absence. It listed
  `/word/embeddings/*` parts under `clean_ole_objects` -- which is exactly
  what `container.embeddings` reports and scrubs under the `OLE Objects`
  row. One surface, two rows, the same setting: the second row said
  nothing the first did not.
- `Document Protection` collapsed into `Document Security`.
  `w:documentProtection` (`settings.document_protection`) and
  `docProps/app.xml`'s `DocSecurity` (`docprops.app.doc_security`) are two
  spellings of one surface governed by one setting, `clean_doc_security`,
  and both probes carry the `Document Security` glossary key, so the row
  reports whichever the document has.
- `Audio/Video Media` named a setting that never removed it. It listed
  `/word/media/*` parts with an audio or video extension under
  `clean_ole_objects`, and `clean_ole_objects` removes `word/embeddings/`,
  not `word/media/`: the row could only ever read "unchanged". An
  unreferenced one is removed by `clean_orphaned_parts` and reported under
  `Nuclear Option: Orphaned Package Parts`; a referenced one ships, and
  ships in the package inventory (`package.parts`), where it is visible as
  the part it is. Redacting the *contents* of an embedded audio or video
  track is out of scope and always was.
- `Attached Template Path` is the interesting one. `w:attachedTemplate`
  carries only an `r:id`; the path itself is the relationship target, and
  it is `clean_external_links` (`container.external.file_paths`, the
  `External Link Paths` row) that removes it -- not `clean_template`, which
  the legacy row named and which never touched it. The surface is still
  reported and still scrubbed, under the row that actually does the work.
  That mismatch is the drift this phase exists to remove.
- `Nuclear Option: Non-Standard XML Namespaces` and its Microsoft twin
  keep their rows, but their *before* values are counted differently, and
  the old count was inflated. The capture appended one entry per element
  occurrence, each carrying that element's serialized XML -- which already
  contains its descendants -- so a three-deep block in a foreign
  vocabulary produced three entries quoting overlapping XML of the same
  thing, and the row's list grew with nesting depth rather than with what
  was found. (Its ten-namespace allow-list also classed most of ECMA-376
  as non-standard, the P5 defect.) `story.nonstandard_namespaces` reports
  one observation naming the distinct namespaces with an occurrence count
  per namespace, which is the number a reader can act on.
- `Package Encryption` is the one genuine loss: no probe reports package
  encryption. It is a backlog item; an unopenable package is reported by
  `validate_package` (`ZIP_UNREADABLE`) in the meantime. *(Closed by
  coverage gap C, below: `container.encryption` owns the row again.)*

### `OBJECT_GRAPH_DELEGATES`: 47 -> 10

The twenty-eight `docprops.core.*`/`docprops.app.*` entries and the six
`settings.*` entries left the map: they own a stream-phase `apply` now
(`probes/docprops.py`, `probes/settings_part.py`, both table-driven off
the rows they already used for `inspect`). `FunctionProbe` takes an
optional `apply_fn` so a family of one-row-per-setting probes does not
need a class apiece.

The move is byte-identical end to end on any package that has the parts --
the golden snapshots, which run the whole `DocxMap` path, did not move.
One case is *not* byte-identical, and is a deliberate accepted difference
(P8-F4): the hardener reached `word/settings.xml` through python-docx's
`doc.settings.element`, which materializes a default settings part in a
package that has none, so a settings-less document used to come out of a
scrub carrying a freshly minted `word/settings.xml` with a normalized
`w:proofState` in it. The stream phase only visits entries the package
already has, so such a document now keeps no settings part at all. That is
the better outcome -- the scrub was adding a part the input did not have,
and an added part is itself a tell -- but it is a real output change on
that one input shape, and "byte-identical" does not cover it.

Two further details made the rest true and are deliberate: `cp:revision` is reset to "1" rather than removed (Word
expects the element), and `HeadingPairs`/`TitlesOfParts` are reported by
`clean_statistics` but not scrubbed by it, exactly as before -- each is a
`vt:vector` of part titles Word rebuilds on its next save, and removing
one is a structural edit the object-graph pass never made.

The differential gate cannot compare the move: the frozen pre-P1 copy is a
copy of `rewrite_docx_zip` *only*, and it implements none of these
settings (the object graph did that work), so the thirty-four setting
names join `POST_P1_SETTINGS` for the same reason every other name there
did. `clean_spell_grammar_state` joins them too, reversing P5-Q1's
decision to leave it unpinned: the `w:proofState` normalization is in the
rewrite now.

**What still delegates, and why.** Ten entries, each of which needs
something the stream phase does not have -- the live object graph, the
redaction index built over it, or the package's relationship collection.
`tests/test_docprops_settings_probes.py` pins the list.

Three more left in the final fix pass (P8-F3), because the reason given
for each was wrong: alt text, form defaults and language tags are
attributes and elements *around* the indexed text, never the text itself,
so none of them can invalidate the index. `story.alt_text` owns a
stream-phase `apply` now (`story._alt_text_apply`, blanking
`wp:docPr/@descr` and `@title` on every story part, as the hardener did).
`story.form_defaults` and `story.language_settings` needed no new code at
all: `LegacyZipProbe` already strips `w:lang` and the `w:default`/
`w:result` values out of every `word/**.xml`, so the object-graph pass was
a second, narrower copy of work the ZIP pass had already done -- deleting
it removes a duplicate pass, not a scrub. The goldens did not move.

| Probe | Why it cannot move yet |
|---|---|
| `story.hidden_text` | Removes runs from the story tree the redaction index is built over; moving it would invalidate the index mid-pass. |
| `story.invisible_objects` | Same: deletes drawing/shape elements inside the indexed tree. |
| `story.data_bindings` | Rewrites `w:dataBinding` on content controls the index walks. |
| `story.watermarks` | Removes the VML/header shapes the index and `_remove_headers_footers` share. |
| `story.ink_elements` | Deletes `w:ink` from the story tree and the relationship that names it. |
| `container.vba` | Deletes the relationship from the live `part.rels`, not the ZIP entry. |
| `container.glossary` | Same, for the glossary document relationship. |
| `container.hyperlink_rels` | Runs in `harden_document`, before the index is built, and unlinks the relationship the index's hyperlink runs point at. |
| `container.comments_visible` | Needs the comment *visibility* map, which is computed from the indexed story tree. |
| `container.comments_state` | Same map, for the hidden/resolved classification. |

`assert_parity()` still requires the AST reference check for every one of
them: the delegate named must be a real `MetadataHardener` method whose
source (or a private method it calls) actually loads the setting the probe
claims.

## P9: SmartArt redaction coverage

SmartArt was the last surface the inventory reported as content the
redaction never scanned. A name typed into an org chart shipped intact
through a full run. P9 closes it.

**What is indexed.** `DocumentIndex` gained one pass, `_scan_diagram_parts`,
over every `word/diagrams/*.xml` part in the package: `dgm:pt//a:t` in a
data part (the diagram's own model) and `dsp:txBody//a:t` in a drawing
part (Word's cached rendering). Per-`a:t` granularity, one paragraph
terminator per `a:p`, so offsets map back to the exact node they came
from. `a:br` is indexed alongside `a:t`, in document order, as a newline
plus a `("break", None, None)` index entry -- the same shape the
WordprocessingML scan writes for a paragraph, and what python-docx renders
`w:br` as inside `Run.text`. Without it a two-line node ("John", break,
"Smith" -- how Word stores a name and a title in one org-chart box)
indexed as `JohnSmith`: no name or address rule can match that, and a rule
that does match has matched across a break that is not on screen. The v2
goldens did not move, because the kitchen sink's diagram has no `a:br`;
any document that does gains exactly the new break entries in its
text/index snapshot. Rules and LLM detection see the text like any other, and the
consistency pass -- which runs over `dm.text` -- covers diagram parts for
free.

**How parts are found.** Off the package's own part list, sorted by part
name, not off the document part's relationships: `drawing1.xml` is
related to `data1.xml` rather than to `document.xml`, and a diagram
anchored in a header hangs off the header part. Sorting keeps the
character offsets independent of how a diagram happens to be anchored.

The match is the literal `word/diagrams/` prefix (case-insensitively),
not the diagram relationship types or content types. That is a deliberate
trade: it is the name Word writes and the name every other pass in the
codebase uses for these parts, and it cannot be fooled by a missing or
wrong content-type override -- but a tool that puts a diagram somewhere
else entirely would not be scanned. The backstop is the residual scan,
which reads *every* part of the output as bytes: an identity the input
revealed and a misplaced diagram still carries is reported as a residual
rather than shipped silently.

**`a:fld` cached text is indexed.** The walk is `para.iter(a:t)`, which
reaches an `a:t` wherever it sits in the paragraph -- including inside an
`a:fld`, the cached result of a DrawingML field. That is what should
happen: the cache is what a reader sees, so it is text to scan, and a
replacement into it is a replacement into the visible string.

**How replacement works.** DrawingML has no `w:ins`/`w:del`. There is no
revision markup in the vocabulary at all, so a diagram span cannot be a
tracked change. `RevisionWriter` replaces it in place instead, splitting
the `a:t` exactly as the WordprocessingML path splits a `w:r`, and every
run that touches a diagram emits one
`SMARTART_REDACTED_WITHOUT_TRACKING` warning naming the parts it edited.
The handling is per bucket, not per span, so the (pathological) span that
straddles a diagram and a story part still gets real tracked changes on
its WordprocessingML half. One consequence is deliberate and is worth
saying out loud: such a span is replaced *once*, where it starts, so the
diagram half is emptied with no placeholder of its own -- the reader sees
the replacement in the body and a shortened box in the diagram. Writing
the placeholder into both halves would make one detection read as two
redactions, which is worse in the report; leaving the diagram half intact
would ship the leak. The span can only run body-to-diagram, never the
reverse, because the diagram slice is appended after every story part
(`RevisionWriter`'s `isinstance(run0, DiagramTextRun)` guard on the
untracked path is unreachable for that reason, and is commented as such).

**R17, the data/drawing duplicate.** Word stores the same string twice:
once in the data model, once in the cached drawing. A replacement in one
that missed the other would leave the *visible* copy standing. Two
approaches were possible -- index both parts and let the detector hit
each copy, or index the data part only and propagate each replacement to
the matching drawing text by `modelId`. **Indexing both** was chosen. It
is exact rather than heuristic: `modelId` matching assumes the cached
drawing's shapes correspond one-to-one to data points, which holds for
diagrams Word wrote and not for ones it has re-laid-out or a third-party
tool produced, and it would silently do nothing when the assumption
fails. Indexing both has no such failure mode -- each copy is found by
the same detector on its own merits -- and it is visible in the audit
report, where each copy is a span naming its own part
(`tests/test_docx_part_coverage.py::test_smartart_data_and_drawing_are_both_redacted`).
The cost is one extra span per duplicated string in the report, which is
the honest count of what was edited.

**Blast radius.** A diagram part is re-serialized only when a replacement
actually landed in it (`DiagramPart.dirty`), so a scrub-only run ships
`word/diagrams/*.xml` byte for byte and the kitchen-sink v2 goldens moved
only in the text/index snapshot, where the fixture's SmartArt string is
now indexed. Diagram roots are deliberately *not* fed to
`MetadataHardener`: hardening is WordprocessingML-specific and has
nothing to say about DrawingML.

**Reporting.** `story.smartart_text` keeps its `content_leakage` entry --
the text ships in the output and a reader should look at it -- but now
with `scanned_by_redaction: true`, and `SMARTART_NOT_SCANNED` is gone. A
span inside a diagram carries a `part` key in the audit report; a span
anywhere else does not, so a document without SmartArt has
byte-identical audit entries.

### Deviations from the plan (P9)

1. **The diagram slice is appended after the body, not after the
   endnotes.** The plan row says "appended after endnotes in the fixed
   part order". The body is scanned *after* the endnotes today, so
   "after the endnotes" literally would have inserted diagram text in the
   middle of the index and moved every body offset in any document with a
   diagram. Scanning diagrams last preserves the intent (a fixed position
   at the end of the order) and leaves every pre-existing offset
   untouched.

2. **The leak corpus's SmartArt tokens are their own dict.** Every token
   in `LEAK_TOKENS` is a metadata surface a *scrub* owns, and the
   `maximum`/`balanced` evals assert the scrub removes them. SmartArt is
   visible text: no setting removes it, and the redaction does. Putting a
   SmartArt token in `LEAK_TOKENS` would have made those two evals fail
   for the right behavior. `SMARTART_LEAK_TOKENS` and
   `smartart_leak_tokens_present()` keep the same independent-grep
   discipline on the redaction path instead.

3. **The person-name case is proved through `DocxMap`, not the
   pipeline.** The plan's note assumed a mock LLM backend the pipeline
   exercises. There is none: `backend="mock"` is not dispatched anywhere
   in `pipeline.py`, and the existing "mock" tests are rules-only runs. A
   name is an LLM detection, so the name span is handed to
   `apply_replacements` directly -- the same call the pipeline makes
   after detection -- and the assertion is still the independent grep of
   the output bytes. The email token covers the full pipeline path.

4. **`dsp:` was classed as a Microsoft extension namespace, so
   `clean_microsoft_extension_xml` (on by default and under `maximum`)
   pruned the drawing part's content at the ZIP layer.** P9 recorded that
   as an open question for the scrub side, and it is now closed: `dsp:`
   is the whole body of `word/diagrams/drawing*.xml`, the same class of
   whole-part vocabulary as `cx:`/`cs:`, and it has joined
   `MS_CONTENT_PREFIXES`. The defect was safe in the leak direction --
   the cached copy was emptied rather than shipped -- but it deleted the
   visible half of every SmartArt graphic from a scrubbed document, and
   it made "both copies are redacted" true only because the second copy
   was gone. `tests/test_namespace_allowlist.py` pins the drawing part's
   survival under `balanced` and `maximum`; P9's own tests still isolate
   the redaction with the `none` preset, the way the rest of the
   part-coverage suite does.

## Coverage gap A: sub-document links (`clean_sub_documents`)

Landed 2026-09-22, the first of the `docs/BACKLOG.md` §4 metadata coverage
gaps. `w:subDoc` left `story.alt_chunks` (which reported it under a setting
that never claimed to remove it, deviation P7-8) for a probe of its own,
`story.sub_documents`, category `locations_paths`, severity medium, with a
new setting `clean_sub_documents` -- on in `maximum`, off in `balanced` (owner
decision, below) and `none`. The link is an address, usually a UNC or `file://` path on the
author's file server, and the sub-document's text never travelled with the
master, so there is nothing a redaction could have scanned; that is why it
belongs with `balanced`'s other address removals rather than with
`clean_alt_chunks`, which deletes text a reader can see.

- **Inspect** resolves each `w:subDoc`'s `r:id` through the package's
  relationship graph and reports the target as a location; evidence
  records `external`, `internal:<part>` or `unresolved`.
- **Plan** marks every `subDocument` relationship for removal, External or
  internal (`RemovalPlan.removed_relationship_ids`, the same channel
  `story.original_filenames` uses for an external image link). An internal
  target that resolves to a part in the package is added to
  `removed_parts` only when no relationship that is *not* a sub-document
  link resolves to it -- a chapter file that is also an embedded package
  stays.
- **Apply** removes the elements from every story part and strips any
  other `r:` attribute naming a dropped id, then warns
  `CONTENT_REMOVED_SUBDOC` once per part.
- The kitchen-sink v2 fixture carries both shapes (an External link and an
  internal `word/subdoc1.docx` nothing else references); the leak corpus
  plants `LEAK_TOKENS["sub_doc"]` as the *text* of that internal part --
  an External target would be sanitized by `clean_external_links` in both
  presets and prove nothing -- and the independent grep proves it gone
  under both presets.
- **Preset (owner decision, Q1 in the handoff).** *Resolved 2026-09-22:
  off in `balanced`, on in `maximum`.* The first landing had it on in
  `balanced` as the handoff specified. Flipping it exposed a real gap:
  the retained internal sub-document part is a nested package, and the
  nested scrub (a bare stream rewrite) had never stripped body rsid
  attributes -- only the object-graph hardener did, on the outer document.
  `story.rsid_attributes` (stream, under `clean_rsids`) now does, for
  every streamed story part, idempotently with the hardener.
  The first review had argued that `balanced`'s contract avoids
  deleting anything a reader sees and that an External target is already
  neutered there by `clean_external_links`, leaving only the internal
  target as a gain; the counter-argument is that an internal sub-document
  part carries the chapter's own author, dates and rsids, which is what
  `balanced` exists to remove. Documented under "Balanced" in
  `docs/METADATA_HARDENING.md`; flipping it is a one-line change in
  `settings.py`, the Swift preset, `test_presets` and the two tables. `story.alt_chunks`
  left `KNOWN_NO_EFFECT_PROBES`. The differential gate pins the setting off
  (`POST_P1_SETTINGS`). The Swift mirror gains `cleanSubDocuments` in the
  Container & Nested Content group (94 settings).

## Coverage gap B: OLE CLSIDs (`binary/cfb.py`)

Landed 2026-09-22, second of the `docs/BACKLOG.md` §4 gaps, under the
existing `scrub_nested_packages` setting -- no new field. `CfbFile` now
reads each directory entry's 16-byte CLSID (bytes 80-96) and tree links
(left/right/child), and records the entry's absolute offset.

- **Inspect.** Every storage (the root and any nested one) with a non-zero
  CLSID yields a `correlation` observation whose value is the braced GUID
  text (`clsid_text`, first three fields little-endian as on disk); the
  embeddings probe routes it into `correlation_ids` as kind `ole_clsid`,
  and `_rehome` now carries `correlation_values` through a nested package
  (it dropped them before). A class in `WELL_KNOWN_CLSIDS` (Word, Excel,
  PowerPoint, Packager, Equation, Visio, Acrobat, Outlook, PBrush) adds a
  `software` observation naming it, which reaches
  `software_fingerprint.evidence` next to the `CompObj` ProgID.
- **Strip.** The CLSID is zeroed **only** on a storage whose `CompObj`
  user type the same strip blanked -- the storages this module already
  edits -- by a same-length overwrite at the entry's absolute offset
  (`_Patch` with `stream=None`). A storage whose `CompObj` was not touched
  keeps its class id: it is how a reader activates the object, the same
  reason the ProgID is reported and kept. Ownership comes from walking the
  directory's red-black tree (`CfbFile.parent_of`), bounded by the
  directory size and a visited set; if that walk fails (a cycle, a link to
  a slot that does not exist, or a `CompObj` the tree never reaches, which
  is what the old test fixture looked like) no CLSID is zeroed and the
  reason is reported as `unsupported`, reaching `StripResult.partial` --
  the strip of everything else still lands (ADR 0003: a parse doubt makes
  the doubtful surface unsupported, never a guess).
- **Tests.** `tests/test_binary_parsers.py::TestCfb` covers reporting,
  the known-class name, a private class, no class, round-tripping the
  GUID layout, zeroing with and without a blanked `CompObj`, the unlinked
  and the cyclic tree, and `parent_of`, plus a 4,000-deep storage chain
  walked without recursion and an inspect that carries no scrub-only
  note; the hypothesis suite's `cfb_files` strategy (with/without a
  package, three CLSID states, linked or unlinked tree -- the one
  definition, the older narrower one having been removed) drives a
  property that the strip keeps length, re-parses with every stream the
  same length, is a fixed point, and keeps a CLSID exactly when it could
  not name the owner. The binary fixture builder links its directory into
  a tree using both `left` and `right` and carries `Word.Document.8` on
  the root by default. An inventory-level test proves the id and the class
  name reach `correlation_ids` and `software_fingerprint.evidence`.
- **Review closure (round 1).** F1 the dead duplicate strategy (removed;
  the property then found that a file with no CLSID and an unwalkable tree
  still produced a "CLSID kept" note -- fixed by returning before the walk
  when no storage carries one), F2 recursion in the tree walk (now one
  explicit stack; `RecursionError` is also caught), F3 the scrub-only
  note reaching `inspect` (`_collect(for_strip=...)`), F4 the correlation
  kind hardcoded at the probe (the observation carries
  `correlation:<kind>`), F5 no aggregate-level test (added), F6 no `left`
  link in the fixture (added). Re-review follow-ups: F7 the property-set
  revision number (pid 9) had ridden along as `ole_clsid` and would have
  fallen to `other`; it is now `correlation:ole_revision_number` with a
  test; F8 `inspect` no longer collects the blanked-CompObj list it never
  uses.

## Coverage gap C: package encryption (`container.encryption`)

Landed 2026-09-22, third of the `docs/BACKLOG.md` §4 gaps; report-only, no
setting. A password-protected Office document is not a ZIP: Word wraps
the real package in a Compound File carrying `EncryptionInfo` (the
key-derivation and cipher parameters), `EncryptedPackage` (the plaintext
size, then ciphertext) and a `\x06DataSpaces` storage. Until now that
file reached `marcut inspect` as `ZIP_UNREADABLE` and nothing else, and
the scrub paths as `DOC_LOAD_FAILED` -- "corrupt", which it is not.

- **Detection** (`docx_pkg/encryption.py`, `detect_encryption`): eight
  bytes decide the container. A Compound File is parsed by the bounded
  `cfb.CfbFile`; the two streams and the storage are looked up by name;
  `EncryptionInfo`'s version selects the descriptor -- 4.4 is *agile* (an
  XML descriptor read through the entity-disabled parser: cipher, chaining
  mode, hash, key bits), 2.2/3.2 *standard* and 4.2 *extensible* (a binary
  header: AlgID, hash id, key size). Anything else is still encryption, of
  `unknown` kind with a note. A plain ZIP is checked for entries carrying
  the ZIP encryption flag, which `zipfile` lists but refuses to read. No
  password is ever tried and no key material is reported: the observation
  carries algorithm names, the version, the plaintext size and the part
  names.
- **Probe**: `container.encryption`, category `container`, severity high,
  glossary key `Package Encryption` (the legacy row P8 deleted with
  `_detect_encryption`, back in the Embedded Content group). Its own
  `inspect` covers the flagged-ZIP shape on an open package; the OLE shape
  never opens, so `build_inventory` runs `detect_encryption` first and,
  for either shape, returns an inventory of exactly one observation
  (`report_only`), the `PACKAGE_ENCRYPTED` warning, an empty part list
  with the file's byte count, the caller's integrity result
  (`ZIP_UNREADABLE`, pre-existing) and no residual scan.
- **`marcut inspect`** writes the JSON and HTML report as usual and exits
  3 (partial), the same code an oversized part produces, with the warning
  on stderr. `metadata_report_only` no longer pre-flights the package
  open when the detector has spoken.
- **Fail closed**: `run_redaction` raises
  `RedactionError(error_code="PACKAGE_ENCRYPTED")` before any load, so the
  failure report names the real cause and no artifact is staged;
  `scrub_metadata_only` returns `(False, "[PACKAGE_ENCRYPTED] ...", {})`
  -- its tuple carries no structured code, so the code leads the message
  the app shows. `FailureMessagePresenter` maps the code to a plain
  sentence.
- **Tests** (`tests/test_package_encryption.py`): agile and standard
  fixtures built by `binary_fixtures.build_encrypted_ooxml` (the CFB
  builder gained empty storages for `\x06DataSpaces`), a flagged-ZIP
  fixture patched at the byte level, unknown version, truncated
  descriptor, non-encryption OLE, detection/inventory/report-only/CLI/
  scrub-only/redaction paths, and the failure report's code and details.
- **Review closure (round 1).** F1 the version table misread
  [MS-OFFCRYPTO]: 4.2 is *standard* (vMajor 2/3/4 with vMinor 2) and
  extensible is vMinor 3 (vMajor 3/4), named and not parsed; tests cover
  every pair. F2 the OLE wrapper was read whole, unbounded -- a stat gate
  (`MARCUT_ENCRYPTION_MAX_WRAPPER_BYTES`, 256 MiB) now reports an
  oversized wrapper as encryption of unknown kind without reading it. F3
  a flagged-ZIP inspect reported `XML_MALFORMED`/`BODY_MISSING` on the
  ciphertext entry as if the document were corrupt; `metadata_report_only`
  drops integrity issues on encrypted entries. F4 the `[PACKAGE_ENCRYPTED]`
  prefix never reached the user: `FailureMessagePresenter.code(fromPrefixedMessage:)`
  reads a leading `[CODE]` and the scrub-only failure path selects that
  code's message (Swift test). F5 the probe's own `inspect` duplicated the
  detector and could never run; it now returns nothing and the class owns
  the spec. F6 the module states that ZIP detection is central-directory
  based; an `EncryptionInfo`-only wrapper has a test. F7 the "no
  leftovers" assertion proved nothing; the test now asserts the document
  loader is never called. F8 `USER_GUIDE.md`'s exit-code text; F9 the P8
  paragraph that said no probe reports encryption; F10 `AlgIDHash`
  labelling and AlgID 0 read from the header flags. F11 the tests named
  above. Re-review nits: the module docstring's version sentence, the
  `ok` rule now mirrors `as_inventory_dict`'s severities, a dead AlgID 0
  table entry, sorted flagged entries.

## Coverage gap D: chartEx label text (`clean_chart_labels`)

Landed 2026-09-22, fourth of the `docs/BACKLOG.md` §4 gaps. P6-F3 taught
`is_label_text` that a `cx:pt` under a `cx:strDim` is a category label
and under a `cx:numDim` a plotted number; every other text-bearing shape
of the 2014 chartex schema (`http://schemas.microsoft.com/office/drawing/2014/chartex`)
was audited for this item. The decision table:

| Shape | Carries | Under `clean_chart_labels` |
|---|---|---|
| `cx:strDim/cx:lvl/cx:pt` | category label text | blanked (P6-F3) |
| `cx:numDim/cx:lvl/cx:pt` | a plotted number | kept |
| `cx:pt` with no dimension ancestor | unknown | kept (conservative) |
| `cx:lvl/@name`, either dimension | the level's heading ("Department") | blanked -- a new *attribute* rule, `label_attributes` |
| `cx:strDim/cx:f`, `cx:numDim/cx:f`, `cx:tx/cx:txData/cx:f` | source formulas | `clean_chart_caches`' surface, untouched here |
| `cx:series/cx:tx/cx:txData/cx:v` | series name (literal) | blanked -- the existing "`v` under `tx`" rule already fired |
| `cx:chart/cx:title/cx:tx/cx:txData/cx:v`, `.../cx:rich//a:t` | chart title | blanked -- same two rules |
| `cx:axis/cx:title/...` | axis title | blanked -- same |
| `cx:dataLabels/cx:dataLabel/cx:tx/...` | a custom data label | blanked -- same |
| `cx:dataLabels/cx:numFmt/@formatCode`, `cx:lvl/@formatCode` | number format | kept (formatting) -- a named residual limit: a format code can quote a literal (`"Acme "#,##0`), in the classic part too, and that literal stays |
| `cx:lvl/@ptCount` | a count | kept |
| `cx:txPr`, `cx:legend`, `cx:plotArea` structure | formatting / layout, no text of its own | kept |
| `cx:printSettings/cx:headerFooter/cx:*Header`, `cx:*Footer` | print header/footer prose | blanked -- new rule, only inside `headerFooter`; the classic `c:` part has the same shape and is covered by the same rule |
| `cx:data/@id`, `cx:series/@dataId` | local ids | kept |
| `cx:series/@uniqueId` | a GUID that survives copy/paste between documents | reported by `charts.chartex` as a `chartex_series_id` correlation id; under `clean_chart_caches` renumbered deterministically in first-encounter order through one shared map keyed on the original (`{00000000-0000-0000-0000-00000000000N}`, the `w:nsid` treatment; a fixed per-tool GUID was rejected as a "scrubbed by Marcut" signature, review D-F7), so the leak corpus's guid scan is clean under `maximum` and the id is `expected_preserved` under `balanced` |
| `cx:externalData` | workbook link | `clean_chart_caches`' surface |

The kitchen-sink v2 fixture's chartEx part now carries one value per row
(`fixtures.V2_D_VALUES`) and `tests/test_chartex_labels.py` pins each
decision, plus the classifier unit by unit, idempotence and package
validity. The three v2 goldens moved for the richer fixture only.

## Verification

```bash
PYTHONPATH=src/python python3 -m pytest -q
```

Regenerating the two committed Swift fixtures (from the repo root, with the
project venv; the synthetic kitchen sink only, never `sample-files/`, and with
`MARCUT_ENABLE_DEEP_EXPLORER` unset, so `deep_explorer` is stripped and the
legacy `groups` table is emptied to `{}` rather than stripped -- `pipeline.py`
always writes the key, just with no entries when the explorer that populates
it did not run):

```
tests.docx_io_golden.fixtures.build_kitchen_sink_docx -> ks.docx
marcut inspect --in ks.docx --report inspect.json --no-html
MARCUT_INVENTORY_V2=1 MARCUT_METADATA_PRESET=maximum \
  pipeline.scrub_metadata_only(ks.docx, ks-scrubbed.docx) -> scrub.json
```

Suites added in P2: `tests/test_container_normalization.py`,
`tests/test_package_validator.py`, `tests/test_docx_revisions_gaps.py`, and
`test_large_docx_performance.py::test_container_finalization_peak_memory_bounded`.

Suites added in P1: `tests/test_opc_package.py`,
`tests/test_inventory_schema.py`, `tests/test_probe_registry.py`,
`tests/test_inventory_build.py`, `tests/test_cli_inspect.py`,
`tests/test_settings_swift_parity.py`, `tests/test_zip_ink_relationship.py`,
`tests/test_hardening_warnings.py`. The golden harness
(`tests/test_docx_io_golden.py`) and the peak-RSS bound
(`tests/test_large_docx_performance.py`) are the two gates that prove the
rewrite restructure changed no output and no memory profile.

S1:

```bash
swift test --package-path src/swift/MarcutApp
```

393 tests, 4 skipped, 0 failures at the 0.5.98 release (392 at the S7 review closure, 389 after the S6
follow-ups, 387 at the S6 review closure, 382 at S6), up from 363 at the S5
review closure and 309 at the S3 review closure (2026-09-19).

S7's review closure adds: the residual empty state across scan performed /
not performed / failed and the truncated-scan qualification, and the explorer
scrub action persisting only on a run that started plus the reported busy
bail.

S6 adds: the inventory-v2 preset values and the three legacy-profile upgrade
cases (Maximum, Balanced, None) plus the custom one, the profile export/import
round-trip over the new fields, the CLI-flag coverage, the registry-vs-Python
fixture check (names, count, distinct keyPaths and all three presets), the
sheet's group coverage, all 93 keys resolving to an anchor, the four
`RecommendedSettingsDeriver` rules, the confirmation model, the busy gate, and
the non-persisting `startMetadataScrub(for:overridingSettings:)` asserted on the
settings JSON the fake runner recorded at the moment of the bridge call.

The `Metadata inventory v2` section of `MarcutAppTests.swift` decodes both
committed fixtures whole (`Tests/MarcutAppTests/Fixtures/`, generated by
`marcut inspect` and `scrub_metadata_only` over the synthetic kitchen-sink
DOCX -- never over `sample-files/`), and pins the tolerant-enum fallback, the
empty-section and unparseable-timestamp paths, the v1-report `nil` result,
header severity counts, store registration/lazy load/eviction,
`LegacySummary`, both shapes of the four reshaping fields, and a decode-time
bound on a budget-sized (5000-observation) inventory.

S2 adds, in the same file: the `InventoryFilter` reducer (facet intersection,
every searchable field, snapshot semantics), section counts following the
filter, view-model transitions and reveals, the Overview derivation, the
`fieldRegistry` coverage/keyPath-distinctness/anchor-id tests, jump-to-setting
for a known and an unknown key, the auto-open default, the burn's eviction of
the store record and the row's headers, and the four security invariants read
off the explorer's own sources.

The S3 review closure adds: snapshot scoping for identities/timeline/
locations/content-leakage (a removed-only identity/location/leak present in
Before and absent in After, an out-of-snapshot anomaly flag), O(1) identity
graph lookups and heuristic-link matching at scale, memoized sorts for all
four insight-section tables and the timeline's search-filtered points, a
unique id/title per codeless forensic finding, `isUnlinked` reading
`observationIDs`, `softwareFactCount` including `confidence`/`evidence`,
section counts following the filter, the timeline hover state's isolation
into `TimelineChartView` (asserted by reading the source, since this suite
hosts no live SwiftUI hierarchy to hover over), and the entry-point
host-file list's own exhaustiveness check.
