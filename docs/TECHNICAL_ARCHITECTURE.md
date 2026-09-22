# Marcut Technical Architecture Documentation

## System Overview

Marcut is a native macOS redaction application that combines a deterministic rules engine with optional local AI (Ollama) to identify sensitive information in DOCX documents. The macOS app runs in a sandbox, embeds its own Python runtime, and performs all processing on-device. A separate source/CLI distribution is also supported for development and automation.

### Core Architecture Principles

1. **Local-First Processing**: Document content stays on the device; rules-only mode requires no network.
2. **Self-Contained Runtime**: Embedded Python.framework (BeeWare, Python 3.11) and bundled dependencies.
3. **Hybrid Detection**: Deterministic rules for structured PII + optional LLM for names/orgs.
4. **Auditability**: Track Changes output plus JSON redaction and scrub reports.
5. **Sandbox Compliance**: Application Support storage, user-selected file access, minimal entitlements.
6. **Apple Silicon Native**: ARM64-first build and performance profile.

---

## Application Architecture

### Component Overview

```
┌─────────────────────────────────────────────────────────────┐
│                      Marcut.app (SwiftUI)                  │
├─────────────────────────────────────────────────────────────┤
│ SwiftUI App + CLI Entry Points                              │
│ ├── Drag/Drop UI, Settings, Onboarding                       │
│ ├── PythonKitRunner + PythonWorkerThread                     │
│ ├── PythonBridgeService (env + logging + model mgmt)         │
│ └── File access + sandbox coordination                       │
├─────────────────────────────────────────────────────────────┤
│ Embedded Python Runtime (BeeWare, CPython 3.11, ARM64)       │
│ ├── python_stdlib (stdlib overlay)                           │
│ ├── python_site (deps + marcut package)                      │
│ └── marcut pipeline (docx_io, rules, model, report)          │
├─────────────────────────────────────────────────────────────┤
│ Local LLM Service (Ollama)                                  │
│ ├── Embedded ollama binary (Contents/MacOS/ollama)           │
│ ├── Metal runners (Resources/ollama_runners/metal)           │
│ └── Local HTTP API (127.0.0.1:11434)                         │
└─────────────────────────────────────────────────────────────┘
```

### Layer Responsibilities

#### 1. SwiftUI App + PythonKit Layer
- **Purpose**: App lifecycle, UI, CLI entry point, and sandbox-safe orchestration.
- **Key components**:
  - `PythonKitRunner` initializes the embedded interpreter and executes the pipeline in-process.
  - `PythonWorkerThread` serializes CPython calls on a single owner thread (GIL safety).
  - `PythonBridgeService` prepares environment variables, manages Ollama, and centralizes logs.
  - `DocumentRedactionViewModel` controls queueing, progress, and error handling.
  - `MetadataInventory.swift` mirrors the frozen v2 metadata-inventory contract
    (`src/python/marcut/inventory_schema.py`): tolerant string enums so a contract
    addition decodes as `.unknown` rather than failing, every list defaulted to
    empty, and timestamps kept as strings with a lazily parsed `Date?`.
  - `MetadataInventoryStore` holds one header-only record per (document, run kind)
    plus an `NSCache` LRU of four decoded inventories / 64 MB, reloading from the
    report JSON off the main actor and clearing itself whenever
    `FileAccessCoordinator.clearMetadataReportCache()` runs.
  - `MetadataExplorer/` is the native inventory viewer. See
    **Metadata Explorer (Swift)** below for its layout, its reducers and the
    invariants that hold it to read-only.

#### 2. Embedded Python Runtime
- **Purpose**: Self-contained execution environment for all redaction logic.
- **Key components**:
  - BeeWare Python.framework (CPython 3.11) under `Contents/Frameworks/`.
  - `python_site/` contains dependencies and the `marcut` package.
  - `python_stdlib/` is included as a controlled stdlib overlay.
- **Pinned dependencies** (see `requirements-pinned.txt`): python-docx, lxml, regex, requests, numpy, dateparser, pydantic, rapidfuzz, tqdm.

#### Metadata Explorer (Swift)

The native reader for the v2 inventory, under
`src/swift/MarcutApp/Sources/MarcutApp/MetadataExplorer/`. Python produces the
inventory; Swift only reads it. Nothing in the explorer parses a DOCX, and
nothing it shows is computed from anything but the report JSON.

**The layers, outermost first.**

| Layer | Files | Responsibility |
|---|---|---|
| Store | `MetadataInventoryStore.swift` | One header-only `Record` per `(documentID, kind)` -- `inspect`, `scrub`, `postScrubInspect` -- with its JSON/HTML/scrubbed-output URLs, plus an `NSCache` LRU (4 inventories / 64 MB) that reloads a body from `jsonURL` off the main actor |
| Contract mirror | `MetadataInventory.swift` | The `Decodable` mirror of `inventory_schema.py`: tolerant string enums, every list `decodeIfPresent ?? []`, timestamps kept as strings with a lazy `Date?` |
| View model | `MetadataExplorer/MetadataExplorerViewModel.swift` | Every piece of UI state (load state, section, filter criteria, Before/After snapshot, selection) and every derivation, memoized on a generation counter bumped per load; the injected `ExplorerActions` struct of closures is its only way out |
| Reducers | `MetadataExplorer/Analysis/*` | Pure value types, no SwiftUI: `InventoryFilter` (search, the four intersecting facets, snapshot semantics, histograms), `InventoryVocabulary` (display order and labels), `IdentityLinker`, `TimelineAnalyzer`, `PackageTreeBuilder`, `SessionMapModel`, `RecommendedSettingsDeriver` |
| Sections | `MetadataExplorer/Sections/*`, `Components/*` | Twelve section views plus the shared badges, the bipartite link canvas, the session strip and the part inspector. They place marks and read the view model; they derive nothing |
| Window / entry | `MetadataExplorerWindow.swift`, `MetadataExplorerLauncher.swift` | `LifecycleUtils.openMetadataExplorerWindow` (deduped on the record's represented URL) and the `DocumentRedactionViewModel` extension that supplies every outward action |
| Security | `MetadataExplorer/Security/*` | `ReportPathContainment` and `ReportBurner`, shared with `ReportViewer` |

Every derivation is pure and memoized on the generation key, so the strip, the
charts and the tables are testable without a view and are not recomputed on a
keystroke or a mouse move.

**Security invariants**, each asserted by a test that greps the sources:

- **No `WKWebView`, no `WebKit` import, no HTML construction anywhere in the
  explorer.** A hostile document's metadata reaches the screen only as a Swift
  `String` in a `Text`. (The HTML report still exists and is still Python's; it
  is opened in `ReportViewer`, not here.)
- **Every filesystem path goes through `ReportPathContainment`**, which resolves
  symlinks before comparing and refuses an absolute path outright rather than
  appending it to the report root. Nothing composes a path from report data by
  hand.
- **`NSWorkspace.shared.open` never appears**; `activateFileViewerSelecting`
  (reveal in Finder) may. A file that came out of an untrusted document is never
  handed to whatever application claims its type.
- **A preview's format is decided by the bytes.** `RasterPreviewFormat` is an
  allow-list matched on magic bytes -- PNG, JPEG, GIF, TIFF, BMP -- and only a
  match reaches `NSImage(data:)`, capped at 25 MB. The part name, the content
  type and the inventory's declared `media_format` are all attacker-chosen and
  none of them is trusted. SVG renders as text and EMF/WMF as a hex summary:
  both are instruction streams.
- **`ReportBurner` never follows a link.** A symlink is unlinked rather than
  opened for writing, and a file whose link count is above one is unlinked
  without being overwritten, because overwriting would destroy data through a
  name the app does not own.

**Which environment each Python call carries.** `MARCUT_INVENTORY_V2`,
`MARCUT_ENABLE_DEEP_EXPLORER` and `MARCUT_METADATA_ONLY` never touch the
process-global environment. `PythonKitRunner.syncEmbeddedEnvToPython(_:extraEnv:)`
applies them inside the worker-thread closure, under the GIL, for one call only,
and the three live in `perOperationEnvKeys` (not `pythonEnvKeys`, which mirrors
from `getenv`), so their absence from a given call means "cleared for this
operation" no matter what another call just set.

| Call | Entry point | Per-operation env |
|---|---|---|
| Inspect | `inspectMetadataAsync` (from `generateMetadataReport`) | `MARCUT_INVENTORY_V2`, `MARCUT_ENABLE_DEEP_EXPLORER` -- always: the subcommand exists to produce the inventory |
| Scrub metadata only | `scrubMetadataOnlyAsync(includeInventoryV2Flags: true)` | both of those plus `MARCUT_METADATA_ONLY` |
| Share final redacted copy | `scrubMetadataOnlyAsync(includeInventoryV2Flags: false)` | none of the three |
| Redact | `runEnhancedOllama` / `runEnhancedOllamaWithProgress` / `runRulesMock` | none of the three (no `extraEnv` at all) |

The redact and share paths must never carry `MARCUT_ENABLE_DEEP_EXPLORER`:
`pipeline.py` answers it by exporting a byte-for-byte copy of every part of the
*unredacted* source next to the user's output. A process-global `setenv` could
have let an inspect leak it into whichever run the shared FIFO worker thread
picked up next, which is the race this design removes rather than narrows.

The `MARCUT_METADATA_*` settings keys are different: they *are* process-global,
because that is the channel Python reads its settings from. A one-run override
(the explorer's recommended scrub, and `DocumentShareService.shareFinalRedactedCopy`)
therefore snapshots them with `ProcessRunner.snapshotMetadataSettingsEnvironment()`
and restores them in a `defer` -- the snapshot stores `.some(nil)` for a key that
was unset, so "was unset" and "was empty" stay distinct and a declined
recommendation cannot outlive its run.

The settings sheet, the registry that connects an observation's `setting` to a
row in it, and the three checks that keep the two `MetadataCleaningSettings` from
drifting are described under **Metadata Settings Parity** below.
`docs/design/metadata_explorer_native.md` is the design record; the contract the
explorer reads is `docs/design/metadata_inventory_v2.md`.

#### Metadata Settings Parity (Python authoritative, Swift mirrors)
- `MetadataCleaningSettings` exists on both sides -- `src/python/marcut/docx_pkg/settings.py` (94 fields, the `maximum`/`balanced`/`none` presets, `CLI_ARG_PAIRS`) and `MetadataCleaningSettings.swift` (the value the app persists, shows in the sheet and sends across the bridge as `MARCUT_METADATA_SETTINGS_JSON`/`MARCUT_METADATA_ARGS`). Python owns the names, the preset values and the flags; Swift mirrors them.
- `MetadataSettingField.swift` is the one Swift-side table tying the two together: for each field, the Python name (`clean_author`), the `CodingKeys` case, a `WritableKeyPath`, the sheet group, the label, the description and the warning. The settings sheet's two newest groups render straight from it, "jump to setting" resolves an inventory's `setting` to a row anchor through it, and `RecommendedSettingsDeriver` maps a finding's `setting` to the toggle that governs it through it.
- Three checks hold the sides together, each looking in a different direction: `tests/test_settings_swift_parity.py` parses the Swift `CodingKeys` enum against the Python dataclass (a field with no mirror, or a mirror with no field); `scripts/dump_metadata_settings_keys.py --write|--check` projects the Python contract -- the 93 names plus every field's value under each preset -- into `Tests/MarcutAppTests/Fixtures/metadata_settings_keys.json`, which `testSettingsRegistryMatchesPythonKeyFixture` reads (a property missing from the registry, or a preset disagreement); and `--check` runs in CI before the Swift build and in `scripts/release_preflight.sh`, so a stale fixture cannot let both suites pass while the two sides disagree.
- Decoding is upgrade-safe: a profile persisted before a field existed has its preset detected on the fields it does carry, and the new ones default from that preset (Balanced when the persisted half is genuinely custom), so a saved Maximum profile does not silently become Custom when the contract grows.

#### Model Catalog
- The recommended-models list and their parameters (temperature, skip-confidence, display metadata) live in a single `models.json`, mirrored byte-identically across three locations that must stay in sync: `assets/models.json`, `src/python/marcut/models.json`, and `src/swift/MarcutApp/Sources/MarcutApp/Resources/models.json` (the same pattern used for `excluded-words.txt`).
- `marcut/model_config.py` (Python) and `ModelCatalog.swift`/`BundleResourceLocator.swift` (Swift) are mirrored loaders that resolve the bundled resource path in both dev and production bundle layouts.

#### 3. Local LLM Service (Ollama)
- **Purpose**: Local inference for entity extraction in enhanced mode.
- **Key components**:
  - Embedded `ollama` binary (ARM64) launched by the app.
  - Metal runner binaries bundled in `ollama_runners/metal` to avoid sandbox extraction issues.
  - Local HTTP API on `127.0.0.1:11434` (loopback enforced; port may vary).

#### 4. Storage + Overrides Layer
- **Purpose**: Stable, sandbox-safe storage for models, logs, and user overrides.
- **Key components**:
  - Application Support container for Ollama models and staging.
  - Overrides folder for excluded words and LLM system prompt.
  - Application Support logs for diagnostics.

---

## Data Flow Architecture

### Document Processing Pipeline

```
┌─────────────┐    ┌──────────────┐    ┌─────────────┐
│   DOCX      │───▶│  DocxMap     │───▶│ Rule Engine │
│   Input     │    │  (XML map)   │    │  (regex)    │
└─────────────┘    └──────────────┘    └──────┬──────┘
                                              │
                           ┌──────────────────┴─────────────────┐
                           │ Optional LLM Extraction (Ollama)     │
                           └──────────────────┬─────────────────┘
                                              │
                                        ┌─────▼─────┐
                                        │ Post-Proc │
                                        │ Merge/ID  │
                                        └─────┬─────┘
                                              │
                           ┌──────────────────┴─────────────────┐
                           │ Track Changes + Reports + Scrub     │
                           └──────────────────┬─────────────────┘
                                              │
                                        ┌─────▼─────┐
                                        │   Output  │
                                        └───────────┘
```

### Processing Stages

#### Stage 1: Document IO
1. **DOCX Load**: `DocxMap.load_accepting_revisions()` parses the DOCX ZIP in memory.
2. **XML Safety**: XML parsing is done with entity resolution disabled (XXE-safe).
3. **Text Mapping**: Runs/paragraphs are mapped back to original XML for precise edits.
4. **Metadata Snapshot**: Existing document properties are captured for scrub reports.
5. **Metadata Inventory (v2)**: `docx_pkg/inventory.py` attaches a typed `inventory`
   to the report when `MARCUT_INVENTORY_V2=1` is set. That flag (alongside
   `MARCUT_ENABLE_DEEP_EXPLORER=1`) is **not** set globally -- it is passed as
   per-operation `extraEnv` by exactly two bridge calls, `PythonKitRunner.inspectMetadataAsync`
   and `scrubMetadataOnlyAsync` (`marcut inspect` and the metadata-only scrub path).
   The redact and share paths (`processDocumentWithPythonKit` and friends) never
   carry `MARCUT_ENABLE_DEEP_EXPLORER`: turning it on there would export unredacted
   source-document parts (`forensic_explorer/pre_scrub/...`) beside the finished
   output, which is exactly the leak redaction exists to prevent. `inspectMetadataAsync` /
   `scrubMetadataOnlyAsync` marshal that report out of the GIL as a JSON string,
   decode it into `MetadataInventory` *outside* the watchdog closure (payloads over
   8 MB are left for `MetadataInventoryStore` to load lazily from disk, and a decode
   failure logs `PK_INVENTORY_DECODE_FAILED` without failing the run), and
   `ProcessRunner` registers the result in the store, mirroring its header onto
   `DocumentItem.inventoryHeaders`.

#### Stage 2: Rules Engine (Always On)
1. **Regex Detection**: Structured PII detection via `rules.py` (email, phone, SSN, money, etc.).
2. **Validators**: Extra checks for cards (Luhn), URLs, IPs, and addresses.
3. **Exclusion Logic**: User and system exclusion lists prevent boilerplate redaction.

#### Stage 3: Local AI (Optional)
1. **Chunking**: `chunker.py` splits text into overlapping segments for long documents.
2. **Ollama Extraction**: `model_enhanced.py` prompts a local model and parses JSON output.
3. **Validation Pass**: Suspicious candidates may be re-validated to reduce false positives.
4. **Backend Options**: Ollama is default; `llama_cpp` GGUF backend is available in CLI/dev.

#### Stage 4: Post-Processing
1. **Boundary Snapping**: Expand spans to full tokens (avoid mid-word redactions).
2. **Consistency Pass**: Re-scan for exact matches to keep redactions consistent.
3. **Overlap Merge**: Combine spans with priority ranking by label.
4. **Entity Clustering**: Stable entity IDs created for NAME/ORG/BRAND tagging.

#### Stage 5: Output + Audit
1. **Track Changes**: Redactions are applied as Word revisions for review; the DOCX output is a review artifact until changes are accepted or otherwise finalized.
2. **JSON Report**: Spans, labels, confidence, and sources are written to report JSON; reports may include original detected text and document metadata.
3. **Metadata Scrub**: Optional removal of hidden document metadata with a scrub report. One probe pass over the package answers both questions -- what the document carries and what the scrub did to it -- and both the report's grouped before/after table (`marcut/legacy_report.py`) and the typed v2 inventory (`docx_pkg/inventory.py`) are derived from it. There is no second metadata capture; `docs/METADATA_HARDENING.md` has the generated surface table and the full pipeline.
4. **Failure Reports**: Pipeline errors emit a minimal JSON report for UI/CLI surfacing.
5. **Metadata Explorer**: the decoded v2 inventory is registered in
   `MetadataInventoryStore` under `(documentID, kind)` and its header mirrored onto
   the row. Opening the explorer reads the body back from that store (cached, else
   reloaded from `jsonURL` off the main actor); every export, share and burn action
   routes back through `OutputArtifactManager`/`ReportBurner` rather than reaching
   disk on its own, and the HTML report stays the shareable artifact.

---

## File System Architecture

### Application Bundle Structure (macOS App)

```
Marcut.app/
└── Contents/
    ├── MacOS/
    │   ├── MarcutApp            # SwiftUI executable
    │   └── ollama               # Embedded Ollama binary
    ├── Frameworks/
    │   └── Python.framework/    # BeeWare CPython 3.11
    └── Resources/
        ├── python_site/         # Bundled deps + marcut package
        ├── python_stdlib/       # Stdlib overlay
        ├── ollama_runners/      # Metal runners for Ollama
        ├── excluded-words.txt   # Default exclusions
        ├── system-prompt.txt    # Default LLM prompt
        └── help.md              # In-app help content
```

### Application Support / User Data (Sandboxed)

```
~/Library/Application Support/MarcutApp/
├── models/                  # Ollama models
├── ollama/
│   ├── ollama-data/         # Ollama internal data
│   └── tmp/                 # Ollama temp files
├── Work/
│   ├── Staging/             # Temp workspace (cleaned after run)
│   └── Output/              # CLI output staging (optional)
├── Input/                   # Optional CLI input staging
├── Overrides/
│   ├── excluded-words.txt   # User overrides
│   └── system-prompt.txt    # User overrides
└── logs/
    ├── marcut.log
    ├── ollama.log
    └── python.log
```

**Output paths**: Redacted documents and reports are written to user-selected locations. The CLI defaults to the input directory when sandbox permissions allow it.

**Log location note**: The primary log path is `~/Library/Application Support/MarcutApp/logs/`. If Application Support is unavailable, logs fall back to a temporary directory; App Group mirroring is only used in custom builds with those entitlements.

### Standalone / CLI Distribution (Source)

```
~/.marcut/
├── config.json                  # CLI config
├── bin/                         # Local helper binaries
├── models/                      # Optional LLM assets
└── logs/                        # CLI logs
```

---

## Network Architecture

### Localhost-Only Inference (Default)
- **Ollama API**: `http://127.0.0.1:11434/api/...` for on-device inference.
- **No document uploads**: Content is only sent to the local service.

### Model Downloads (User-Initiated)
- **Ollama registry**: Model downloads occur over HTTPS when the user requests a model.
- **Caching**: Models are stored in the Application Support container for offline use.

### Loopback Enforcement
- **Host**: `OLLAMA_HOST` / `MARCUT_OLLAMA_HOST` are sanitized to `127.0.0.1`.
- **Port**: The port may vary, but inference remains on the local loopback interface.
- **Public runtime lockdown**: Public app/CLI runs ignore the legacy `MARCUT_ALLOW_REMOTE_OLLAMA` variable entirely. A source-developer-only `MARCUT_DEVELOPER_UNSAFE_ALLOW_REMOTE_OLLAMA=1` override exists for local development against a remote host; it must never be used with confidential documents and is stripped from the environment before any packaged/public build launches Python.

---

## Performance Architecture

### Resource Management
- **Rules-only mode**: Fast and low-memory, no model loading.
- **Enhanced mode**: Dominated by model load time and inference latency.
- **Chunking**: Large documents are processed in overlapping segments for stability.
- **Reuse**: Ollama stays warm between runs for faster subsequent processing.

### Performance Characteristics (Qualitative)
- **Startup**: PythonKit init is a short one-time cost on cold launch.
- **Rules pass**: Typically sub-second for small docs; scales with document length.
- **LLM pass**: Varies with model size, system load, and document length.
- **Output**: Track changes and report generation scale with span count.

### Instrumentation
- `--llm-detail` provides sub-phase timing (load, prompt eval, generation) for Ollama; it wraps the same production extraction path rather than replacing it, so enabling it never changes what gets redacted.
- Phase timings are returned by the pipeline for diagnostics and UI progress.

### Cancellation and Deadlines
- `marcut/cancellation.py` provides a shared deadline primitive (`ProcessingDeadlineExceeded`, `check_processing_deadline()`, `remaining_seconds()`) read from the `MARCUT_PROCESSING_DEADLINE_MONOTONIC` environment variable.
- `PythonKitRunner` sets this deadline marker for each timed processing phase and clears it on completion, cancellation, or before a new run.
- Ollama HTTP requests, the enhanced extraction/validation thread pool, and chunk-processing waits all check the deadline and bound their own timeouts to the remaining time, so a hung request or a user-initiated Stop is bounded rather than left to run to completion.

### Reliability: Transactional Artifact Writes
- Final redaction artifacts (DOCX, audit report JSON/HTML, scrub report JSON/HTML) are staged to same-directory hidden temp files and only renamed into their final names after the full artifact set writes successfully.
- A failure or cancellation after partial staging cleans up the temp files rather than leaving a misleading final DOCX with no matching report.

### Robustness: Watchdogs, Preflight Guards, and Wake Recovery
Several small, focused Swift components harden the app against a wedged interpreter, a full disk, an idle-sleeping Mac, and raw error text leaking into alerts. Each is deliberately decoupled from `DocumentRedactionViewModel`/`PythonBridgeService` and accepts its side-effecting dependency as an injectable parameter so the logic is unit-testable without touching real system state.

- **Watchdogs (`PythonKitBridge.swift` + `DocumentRedactionViewModel`)** — PythonKit cannot safely kill or preempt an embedded CPython call, so two layered watchdogs bound a wedged worker. The *bridge-level* watchdog wraps every `PythonWorkerThread` call in `performWithWatchdog(timeout:operation:)`: if the worker doesn't respond within the timeout, the call throws `PythonBridgeError.workerStalled`, the runner is abandoned, and it rejects further calls (`PythonRunOutcome.stalled`) until the app restarts. The *heartbeat* watchdog in the view model polls each in-flight document every 5s and, after ~120s of total silence (not a per-chunk gap — a slow-but-alive chunk still refreshes `lastHeartbeat` via the streaming keepalive), gives the user a fast, specific "Processing stalled — restart Marcut" message. Per-operation timeouts default sensibly (e.g. `python_init` 60s, `python_warmup` 90s) and are overridable for debugging via `MARCUT_<OPERATION>_WATCHDOG_TIMEOUT`; `MARCUT_DISABLE_WORKER_WATCHDOG_TIMEOUT=1` (or the blanket `MARCUT_DISABLE_PY_TIMEOUTS`) disables the bound entirely for an unbounded wait.
- **`DiskSpaceCheck.swift`** — pure disk-space preflight helpers run before long, disk-heavy operations (redaction output, model downloads) so a shortage surfaces immediately with an actionable message instead of partway through. Queries "important usage" free bytes (excludes purgeable/cache space), parses `models.json`-style size labels (`"9.0 GB"`) into byte estimates, and returns an `insufficientSpaceMessage` only when it is confident both sides of the comparison are known — otherwise it fails open, leaving the paired write-permission check to guard correctness.
- **`PowerAssertionGuard.swift`** — an RAII-style, reference-counted holder for a `PreventUserIdleSystemSleep` IOKit power assertion held while documents process or a model downloads, so an idle Mac doesn't sleep mid-run. Overlapping callers (e.g. a download started mid-batch) share one underlying OS assertion; an unmatched `end()` is clamped at zero rather than underflowing, and a refused `acquire()` fails open (a missed assertion is not a correctness issue). It only prevents *idle* sleep, so B5 pairs it with wake-time Ollama health-checking (`DocumentRedactionViewModel.handleSystemWake()`). Uses plain userspace IOKit power-management API, requiring no new sandbox entitlement.
- **`FailureMessagePresenter.swift`** — the single place that maps a pipeline `error_code` (see `RedactionError.error_code` / `_write_failure_report` in `pipeline.py`) to a short, plain-English user-facing message plus a suggested action, ending in a pointer to the in-app Log Viewer. It keeps raw bridge/traceback text out of the alert headline; the raw code/message/technical details are still logged via `DebugLogger` alongside it, so nothing is lost. Unknown or code-less (bridge-level) failures fall back to a generic message rather than a bare traceback.

---

## Security Architecture

### Data Protection
- **Sandboxed file access**: Only user-selected files are accessed.
- **In-memory DOCX parsing**: No full extraction to disk; ZIP members are read/written in memory.
- **Staging isolation**: Temporary work files live in the Application Support workspace and are cleaned.

### Privacy Model
- **No telemetry**: No analytics or usage tracking in the app.
- **Local processing**: Default processing is on-device only.

### Audit Trail
- **Track Changes output**: Word-native review workflow; not a destructively sanitized final-share file by default.
- **JSON report**: Span-level details, sources, and confidence values.
- **Metadata scrub report**: Before/after values for scrubbed fields.

---

## Integration Architecture

### macOS Integration
- **SwiftUI UI**: Drag/drop, file dialogs, progress tracking.
- **CLI mode**: `MarcutApp --cli ...` uses the same PythonKit pipeline.
- **Sandbox coordination**: File bookmarks and Application Support storage keep access compliant.

### Document Formats
- **DOCX**: Primary format; edits written as Track Changes for auditability and review.
- **JSON**: Redaction and scrub reports for downstream tooling; handle as sensitive because raw detected text and metadata can appear in reports.

---

## Deployment Architecture

### Build Pipeline (macOS)

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│  Source Code    │───▶│  Swift Build    │───▶│  Bundle Assembly│
│  (Swift/Python) │    │  + PythonKit    │    │  + Signing      │
└─────────────────┘    └─────────────────┘    └─────────────────┘
        │                       │                       │
        ▼                       ▼                       ▼
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│ BeeWare Setup   │    │ Ollama Embed    │    │ DMG / App Store │
│ + python_site   │    │ + Runners       │    │ Packaging       │
└─────────────────┘    └─────────────────┘    └─────────────────┘
```

### Key Build Scripts
Canonical entrypoint for humans: `build_tui.py`.
- `scripts/sh/build_swift_only.sh`: Swift build, bundle assembly, and optional DMG creation.
- `setup_beeware_framework.sh`: Creates the embedded Python.framework + python_site.
- `scripts/sh/build_appstore_release.sh`: App Store archive build with signing and entitlements.

### Signing + Notarization
- **Deep signing**: Python.framework, python_site extensions, and Ollama binary.
- **Entitlements**: App Sandbox, local network (Ollama), user-selected file access.
- **DMG notarization**: Mandatory for public direct distribution builds; local/test skips require the explicit `MARCUT_ALLOW_NOTARIZATION_SKIP=1` override and are not releasable artifacts.
- **`scripts/verify_entitlements.sh`**: prints app/helper entitlements from a built bundle and fails on forbidden debug/runtime-bypass entitlements (`disable-library-validation`, `allow-jit`, `get-task-allow`). `build_tui.py` runs it automatically after a Developer ID DMG build or existing-DMG notarization.

### Dependency and SBOM Governance
- `scripts/generate_python_sbom.py` builds a CycloneDX-style SBOM from either the staged repo checkout (default; matches CI's per-PR gate) or `--bundle-root /path/to/MarcutApp.app` (a real built bundle, used for final release verification), including transitive PyPI packages, SwiftPM dependencies from `Package.resolved`, and manual-review entries for the BeeWare `Python.framework` and embedded Ollama binary.
- `scripts/check_dependency_vulnerabilities.py --sbom docs/release/python-sbom.json` scans shipped PyPI components against OSV.
- `scripts/release_preflight.sh` gates a release on tests, SBOM freshness, the vulnerability scan, markdown links, version-sync against the last git tag, and a secrets check, in one command.

---

*Marcut Technical Architecture v0.5.x*
*SwiftUI + PythonKit + BeeWare + Local Ollama*
