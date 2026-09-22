# Metadata Explorer (Swift)

Status: **shipped** -- phases S1-S7 and their review closures, plus the S6
follow-ups (N1-N3) and the S7 review closure (F1-F7: the residual empty state,
the explorer scrub's busy bail and settings persistence, and the doc fixes).
This is the Swift half of the metadata inventory v2 work; the contract it reads,
the Python phases and the full phase status block live in
`docs/design/metadata_inventory_v2.md`, which stays the authority on both. This
document is the condensed record of the Swift side: what the files are, how data
moves, which decisions differ from the plan and why, and what is left open.

## What it is

A native SwiftUI window that reads the typed `inventory` object Python writes
into a metadata report, and nothing else. It parses no DOCX, computes no finding,
and reaches the disk only through `ReportPathContainment`. The HTML report
remains the shareable artifact and is still rendered by Python and opened in
`ReportViewer`; the explorer is the app's own reader.

## File layout

All paths under `src/swift/MarcutApp/Sources/MarcutApp/`.

| File | Owns |
|---|---|
| `MetadataInventory.swift` | The `Decodable` mirror of `inventory_schema.py`: `TolerantStringEnum` for every closed vocabulary, `decodeIfPresent ?? []` for every list, timestamps as strings with a lazy `Date?`, `MetadataInventory.decode(_:)` returning `nil` for a pre-v2 report |
| `MetadataInventoryStore.swift` | `@MainActor ObservableObject`: one header-only `Record` per `(documentID, kind)`, the `NSCache` LRU (4 inventories / 64 MB, costed by JSON bytes), off-main reload from `jsonURL`, `evict`/`clearAll` wired to `FileAccessCoordinator.clearMetadataReportCache()`'s notification |
| `MetadataExplorer/MetadataExplorerViewModel.swift` | All UI state and every derivation, memoized on a generation counter; `reveal(observationID:)`/`reveal(part:)`/`reveal(identityID:)`/`reveal(category:)`; the injected `ExplorerActions` closures |
| `MetadataExplorer/ExplorerSection.swift` | The thirteen sections and their five sidebar groups (Summary, Who/When/Where, How, What Leaks, Container) |
| `MetadataExplorer/Sections/LineageSectionView.swift` | The Lineage section (coverage gap E) and `LineageModel`, the pure grouping by strength |
| `MetadataExplorer/MetadataExplorerView.swift` | The `NavigationSplitView`, the toolbar (search, four facet menus, Before/After, Actions) |
| `MetadataExplorer/MetadataExplorerWindow.swift` | `LifecycleUtils.openMetadataExplorerWindow`, deduped on `RecordID.representedURL` |
| `MetadataExplorer/MetadataExplorerLauncher.swift` | The `DocumentRedactionViewModel` extension: every outward action, the auto-open rule, `startMetadataScrub(for:overridingSettings:)`, `jumpToSetting` |
| `MetadataExplorer/Analysis/InventoryFilter.swift` | Search, the four intersecting facets, snapshot semantics, facet availability, histograms |
| `MetadataExplorer/Analysis/InventoryVocabulary.swift` | Display order and labels for category/action/severity, kept out of the decode mirror |
| `MetadataExplorer/Analysis/IdentityLinker.swift` | The bipartite identity -> observation -> part graph, and the one Swift-side inference (username == an email's local part) |
| `MetadataExplorer/Analysis/TimelineAnalyzer.swift` | Point building, the six anomaly rules, the 1980-01-01 normalization sentinel, the padded x domain, the merge with Python `forensic_findings` by `code` |
| `MetadataExplorer/Analysis/PackageTreeBuilder.swift` | Flat part names -> tree (on `/`, and on `!` for a nested package), the diff join, the per-part severity join, the Before/After visibility rule |
| `MetadataExplorer/Analysis/SessionMapModel.swift` | `paragraph_sessions_rle` -> runs, part ticks, the palette, the largest-session share, the narrow-run merge, `SessionMetric` |
| `MetadataExplorer/Analysis/RecommendedSettingsDeriver.swift` | Findings -> toggles: `preserved`/`report_only`, severity >= medium, resolvable in the registry, never clearing, labels held back |
| `MetadataExplorer/Sections/*` | Overview, Observations, Identities, Timeline, Locations, Software, Sessions, ContentLeakage, Correlation, ResidualsIntegrity, Package, Warnings |
| `MetadataExplorer/Components/*` | `SeverityBadge`, `ActionBadge`, `KeyValueGrid`, `BipartiteLinkView`, `SessionStripRenderer`/`SessionStripFocus`/`SessionStripView`, `PartPreviewView`, `RecommendedScrubSheet` |
| `MetadataExplorer/Security/ReportPathContainment.swift` | The single definition of "inside the report folder": symlinks resolved before comparison, an absolute path refused rather than appended |
| `MetadataExplorer/Security/ReportBurner.swift` | The single definition of how a report is destroyed, including `collectBinaryExportURLs`; shared with `ReportViewer` so the two burns erase the same set |
| `MetadataCleaningSettings.swift`, `MetadataSettingField.swift`, `MetadataCleaningSheet.swift` | The 94 mirrored settings (93 at S6), the registry that ties each to its Python key and sheet row, and the eight-group sheet |
| `ProcessRunner.swift`, `PythonKitBridge.swift` | The bridge boundary: per-operation env, the typed `MetadataInventoryBridgeResult`, the settings-env snapshot/restore pair |

## Data flow

1. A run finishes. `PythonKitRunner.inspectMetadataAsync` or
   `scrubMetadataOnlyAsync` returns `MetadataInventoryBridgeResult`
   (`success`, `error`, `summary`, `inventoryVersion`, `inventory`, `jsonPath`,
   `htmlPath`, `rawJSON`, `rawJSONByteCount`). Decoding lives on the result type,
   outside the GIL/watchdog closure, so it is unit-testable without a live
   interpreter. A payload over 8 MB is not decoded inline; the store loads it
   lazily from `jsonPath`. A decode failure logs `PK_INVENTORY_DECODE_FAILED` and
   leaves `success` true, so the HTML path is unaffected.
2. `ProcessRunner` files a `Record` in `MetadataInventoryStore` and refreshes
   `DocumentItem.inventoryHeaders` (what the row's severity pill and Explore
   button read).
3. The launcher opens the window for one `(item, kind)`, preferring
   `postScrubInspect` over `scrub` over `inspect`.
4. `MetadataExplorerViewModel` loads the body through the store, bumps its
   generation counter, and every derivation is a pure `Analysis/*` call memoized
   on that counter (plus, for the strip, the canvas width).
5. Outward actions are closures on `ExplorerActions`, supplied by the launcher:
   open/save/share the HTML, export the JSON, burn, jump to a setting, scrub with
   recommended settings, reveal a part or the scrubbed output, re-inspect.

## Security invariants

Each is asserted by a test that greps the sources, so a future edit that breaks
one fails the suite rather than the reader's trust.

- No `WKWebView`, no `WebKit` import, no HTML construction. Untrusted metadata
  reaches the screen only as a Swift `String` in a `Text` (plan risk R10).
- Every path resolves through `ReportPathContainment`; none is composed by hand.
  Symlinks are resolved before the comparison, and an absolute path is refused,
  because `URL.appendingPathComponent` would otherwise make `/etc/passwd` into a
  contained path that is not the file the report named.
- `NSWorkspace.shared.open` never appears. `activateFileViewerSelecting` may:
  reveal, never open.
- A preview's format comes from the bytes. `RasterPreviewFormat` is a magic-byte
  allow-list (PNG, JPEG, GIF, TIFF, BMP) and only a match reaches
  `NSImage(data:)`, capped at 25 MB; SVG is text and EMF/WMF a hex summary. Part
  name, content type and declared `media_format` are all attacker-chosen.
- `ReportBurner` never follows a link: a symlink is unlinked rather than opened
  for writing, and a file with more than one link is unlinked without being
  overwritten, because the overwrite would destroy data under a name the app does
  not own. The residual limits (that hard-linked case, and the check-then-open
  window on an app-owned directory) are documented at the method rather than
  papered over.
- The three inventory/metadata-only env flags are per-operation, never
  process-global, so an inspect cannot leak `MARCUT_ENABLE_DEEP_EXPLORER` into a
  redact or share run queued behind it on the single FIFO worker thread. The
  `MARCUT_METADATA_*` settings keys, which must be process-global, are
  snapshotted and restored around any one-run override.

## Decisions and deviations, S1-S6

The full list, with the review closures that produced several of them, is in
`docs/design/metadata_inventory_v2.md` ("Deviations from the plan (S1..S6)" and
the S2-S6 review-closure sections). The ones that shape the whole explorer:

- **S1 -- the mirror never invents a field, and never fails on a newer engine.**
  Tolerant enums, defaulted lists, string timestamps. A section a later Python
  phase fills decodes as absent, not as an error. This is what the frozen
  `inventory_version=2` contract buys.
- **S1 -- decoding moved out of the worker closure**, and a payload over 8 MB is
  deferred to the store rather than held twice in memory.
- **S2 -- snapshot semantics come from the action vocabulary**, not from the
  before/after value pair: `before` excludes `introduced`/`not_present`, `after`
  excludes `removed`/`not_present`. A null `before` cannot distinguish "absent"
  from "not captured"; an action can.
- **S2 -- `jumpToSetting` returns `Bool`.** Python's phases run ahead of Swift's,
  so an inventory can name a setting this build has no mirror for. Saying so
  beats opening an unfocused sheet.
- **S3 -- search reaches the insight sections; the observation facets do not.**
  Severity/category/action/part are properties of an observation, and an identity
  is not an observation; a severity facet silently emptying the Identities list
  would be a bug.
- **S3 -- the timeline analyzer is never run over a search subset.** Its rules
  compare events against each other, so a filtered input would invent anomalies.
  The section filters the visible points instead.
- **S4 -- Before is the package Marcut read; After is what it wrote plus the
  removed parts**, dimmed and struck through by the view rather than dropped by
  the builder. A deleted part is a finding.
- **S4 -- "Open scrubbed output" reveals in Finder and never opens**, which
  follows from the invariant above rather than from a UI preference.
- **S4 -- `!` is a nesting boundary only when the text to its left is itself a
  part**, or the part is flagged `nested_depth > 0`. It is a legal character in a
  ZIP entry name.
- **S5 -- an rsid identifies a save, not a person, and the ordering is a
  heuristic.** The section states both rather than letting "Session 1" read as
  "first". The map describes the input document and is shown unchanged on both
  sides of Before/After, because a scrub does not rewrite rsids.
- **S5 -- hover and pin are two registers.** A popover takes key focus, which
  ends the hover that opened it; hover writes an inline caption, a click pins the
  paragraph and opens the popover anchored to its column.
- **S5 -- clipping is a layer, never a second `clip` call.**
  `GraphicsContext.clip` accumulates, which blanked most of the strip after any
  unattributed run. `SessionStripSurface`'s only clipping verb is a layer, so the
  broken form cannot be written.
- **S6 -- the upgrade rule (plan risk R2).** A profile persisted before the 22
  new fields existed is matched against the presets *on its legacy fields alone*,
  and the new fields default from whichever preset that was (Balanced when the
  legacy half is genuinely custom), so a saved Maximum profile does not silently
  become Custom.
- **S6 -- a recommendation only ever turns settings on**, holds
  `clean_sensitivity_labels` behind its own checkbox (plan risk R4), counts
  unmapped findings rather than dropping them, and does not write UserDefaults
  unless the sheet's third checkbox asked it to.
- **N2 -- the explorer scrub's busy gate is re-checked after the output-directory
  resolution**, which suspends; otherwise two overlapping scrubs could both pass
  their entry check and queue on the one Python worker thread.

## Parity with Python

Three checks, each looking a different way, described in full under **Metadata
Settings Parity** in `docs/TECHNICAL_ARCHITECTURE.md`:
`tests/test_settings_swift_parity.py` (the Swift `CodingKeys` against the Python
dataclass), `scripts/dump_metadata_settings_keys.py --write|--check` projecting
the 94 names and every preset value into
`Tests/MarcutAppTests/Fixtures/metadata_settings_keys.json` for
`testSettingsRegistryMatchesPythonKeyFixture`, and `--check` running in CI and in
`scripts/release_preflight.sh` so a stale fixture cannot let both suites pass
while the sides disagree.

## Open follow-ups

Nothing here blocks the shipped explorer; each is recorded so it is not
rediscovered.

- **Session excerpts.** The contract has no `samples[]` on `SessionMap`. The
  mirror declares `InventorySessionSample` and decodes `samples` already, so a
  Python addition (`paragraph_index`, `session_index`, `excerpt`, budgeted like
  every other sample list) lights the paragraph popover up with no Swift change.
- **Forensic-finding codes.** `TimelineAnalyzer` merges Python
  `forensic_findings` by `code`, but `pipeline._perform_forensic_analysis` writes
  findings with no `code` and `inventory.py` passes an empty list, so every
  anomaly a user sees today is a Swift rule. Stable codes routed into the
  inventory would make the merge live, again with no Swift change.
- **An EXIF capture timeline kind.** `TimelineAnalyzer.isImageCapture` matches on
  a source containing `exif`/`datetimeoriginal` because `TimelineKind` has no
  `capture` member. A contract addition replaces that predicate's body, not its
  callers.
- **Cross-document correlation, beyond one run.** The Lineage section (coverage
  gap E, 2026-09-22) compares identifiers across the documents of one batch;
  anything that outlives a run stays the deferred design in
  `local_rag_cross_document.md`.
- **A record picker.** One window shows one record kind (its subtitle names it).
  Switching kinds inside a window, rather than reopening, is unbuilt.
- **A stale docstring in `src/python/marcut/docx_pkg/inventory.py:10`** still
  calls sessions, residuals, content leakage and correlation ids "later phases".
  P7 shipped all four. Python-side fix, recorded here because the S7 Swift pass
  could not touch Python (F4, S7 review).
- **The six legacy settings groups are still hand-built.** Their labels come from
  the registry (S6 review F2), but their rows and bindings do not; rendering them
  from the registry the way groups 7 and 8 are rendered is a mechanical change
  nobody has needed yet.
