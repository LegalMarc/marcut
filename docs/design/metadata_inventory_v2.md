# Metadata inventory v2

Status: **Phases P1, S1, P2 and P3 implemented.** P1: the OPC package layer
(`docx_pkg/opc/`), the frozen v2 contract (`inventory_schema.py`), the probe
registry (`docx_pkg/probes/`) with a spec for all 74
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
silently truncated the image; it now prefers the last one, while an
appended second image still counts as a trailer (F11). `MAX_CHUNKS`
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

Phases P4-P9 and S2-S7 remain (see the plan,
`docs/plans/2026-09-10-metadata-inventory-v2.md`, for the phasing table).

Full design, gap analysis and phasing: `docs/plans/2026-09-10-metadata-inventory-v2.md`.
This document is the condensed contract a reader needs to work on the code.

**Deferred surfaces (F14): not inspected in P1.** The probe registry has a
spec for all 74 settings, but several surfaces those settings govern are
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
(`docx_pkg/zip_postprocess.py`). All 74 `MetadataCleaningSettings` fields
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
`budgets`. P1 populates all of them except `sessions` (P7), `residuals`
(P7), `integrity` (P2), `content_leakage` (P7) and `correlation_ids` (P7),
which are present and empty so the shape is stable from the start. P2 fills
`integrity`: `build_inventory(..., integrity=...)` carries what the
pipeline's validation pass produced, since the pipeline -- not the builder
-- is what knows the input baseline and what to do about a new error.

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
| `MARCUT_INVENTORY_MAX_RESIDUALS` | 500 | Residual cap (P7) |
| `MARCUT_INVENTORY_MAX_TIMELINE` | 2000 | Timeline-event cap |
| `MARCUT_INVENTORY_MAX_PARTS` | 2000 | Package part-list cap |
| `MARCUT_INVENTORY_MAX_EXCERPT_CHARS` | 2000 | Text-excerpt cap; also gates the per-part `text_excerpt` length below `MARCUT_ENABLE_DEEP_EXPLORER` |
| `MARCUT_INVENTORY_MAX_BYTES` | 4 MiB | Total budget. Drop order, resolved by the plan's Q3 (revised from the original single-pass order): (1) per-part `zip` metadata; (2) samples on observations below `medium` severity; (3) session `paragraph_refs` (inert until P7 -- `sessions` is always `None` in P1, but the slot in the order is fixed now); (4) observations below `medium` severity, entirely; (5) every remaining sample, `medium` and above included. Still over budget after all five: a terminal `INVENTORY_OVER_BUDGET` warning (F13) instead of silently shipping an oversized inventory |
| `MARCUT_ENABLE_DEEP_EXPLORER` | unset | `1` populates `PackagePart.text_excerpt` for XML/`.rels`/`.txt` parts (F21), and (pre-existing, legacy) gates the `forensic_explorer/<label>/` export directory `_build_scrub_report` writes beside the report -- independent of `--no-html`/`generate_html`, since that export happens before the HTML-vs-JSON-only branch runs |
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

## Verification

```bash
PYTHONPATH=src/python python3 -m pytest -q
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

The `Metadata inventory v2` section of `MarcutAppTests.swift` decodes both
committed fixtures whole (`Tests/MarcutAppTests/Fixtures/`, generated by
`marcut inspect` and `scrub_metadata_only` over the synthetic kitchen-sink
DOCX -- never over `sample-files/`), and pins the tolerant-enum fallback, the
empty-section and unparseable-timestamp paths, the v1-report `nil` result,
header severity counts, store registration/lazy load/eviction,
`LegacySummary`, both shapes of the four reshaping fields, and a decode-time
bound on a budget-sized (5000-observation) inventory.
