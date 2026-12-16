# Marcut-2 Backlog

This document tracks upcoming features, Quality of Life (QoL) improvements, technical debt, and new architecture directions discovered during system audits.

## 1. Quality of Life (QoL) Improvements

All items originally listed here have shipped. See `docs/CHANGELOG.md` for details.

- ~~Settings Search Bar~~ — shipped (`.searchable()` in `SettingsView.swift`).
- ~~Settings Profiles/Export~~ — shipped as `RedactionProfile` export/import (`DocumentModels.swift`, `SettingsView.swift`).
- ~~Estimated Time Remaining (ETA)~~ — shipped (`BatchETACalculator.swift`).
- ~~Pause/Resume Batch Jobs~~ — shipped as pending-batch persistence/resume (`PendingBatchJobStore.swift`).
- ~~Native System Notifications on Model Download~~ — shipped (`modelDownloadCompletionNotifier` in `PythonBridge.swift`).
- ~~Interactive Excluded Word Sandbox~~ — shipped as a live match preview in the excluded-words editor (`ExcludedWordMatcher.swift`).
- ~~Failed File Retry Action~~ — shipped ("Retry Failed" button, `DocumentRedactionViewModel.swift`).
- ~~Log Viewer UI~~ — shipped (`LogViewerSheet.swift`).
- ~~Granular Progress Indications~~ — shipped as intra-chunk progress via Ollama token streaming plus a word-count-weighted batch ETA (`DocumentRedactionViewModel.swift`, `BatchETACalculator.swift`; Python side in `model.py`, `model_enhanced.py`, `llm_timing.py`). See `docs/design/streaming_progress.md`.

## 2. Maintainability & Technical Debt

- ~~Stringly-Typed Defaults~~ — shipped (centralized `DefaultsKey` enum, `DefaultsKey.swift`).
- ~~Mixed Subprocess Logics~~ — shipped (unified model-name-parsing between `gui.py` and `PythonBridge.swift`).
- ~~Hardcoded Model Data~~ — shipped (`models.json` catalog, `model_config.py`/`ModelCatalog.swift`/`BundleResourceLocator.swift`).
- ~~God Module in Python~~ — shipped. `docx_io.py` is now a thin re-export shim over the `docx_pkg/` package (`settings.py`, `xml_utils.py`, `zip_postprocess.py`, `scan.py`, `hardening.py`, `revision_writer.py`, `document.py`), landed across #72-#76 against the behavior-parity plan in `docs/design/docx_io_package_split.md`.
- ~~Fragile Swift-to-Python Bridge~~ — shipped. All five steps of `docs/design/bridge_schema_migration.md` are done: pydantic models for the three on-disk report shapes (#67), typed Swift `Decodable` readers for the failure report and the report-viewer export manifest (#89, #90), validated payloads for the two metadata return tuples (#91), a validated `ProgressUpdate` plus a closed model set for progress events with a two-way producer/consumer parity pin (#92, #93), and validation of the metadata settings decoded from the environment (#94). The spike deferred one follow-up it deliberately would not attempt -- collapsing the three overlapping progress channels into one -- now tracked as #96.
- ~~Massive View Controllers~~ — shipped. All nine extraction slices in `docs/design/view_controller_decomposition.md` are done (#103-#111): `SettingsView.swift` split into `AppTheme`/`OverrideEditorSheet`/`ExcludedWordMatchPreview`/`ScrollableTextEditor`/`ModelSelectionRow`/`FeatureRow`/`FirstRunSetupView`/`SettingsProfileIO`/`SettingsOverridesController`/`AdvancedModeDefaultsMigrator`, and `DocumentRedactionViewModel.swift` split into `ProgressMonitor`, `EnvironmentDiagnosticsService`, `DocumentShareService`, `OutputArtifactManager`, `ProcessRunner`, and `BatchCoordinator` collaborators. See the design doc's "Status: implemented" note for what landed.

## 3. Major New Directions (Innovation)

Each of these has a design-spike doc under `docs/design/` — read the linked doc before implementing; several carry meaningful correctness or privacy risk if built without the analysis there.

- **On-the-fly "Interactive Redaction" Mode**: Offer an interactive diff viewer where the LLM flags ambiguous spans for user approval. Tracked as #176. See `docs/design/interactive_redaction_mode.md`.
- **Local RAG across Document Sets**: Cross-document entity graph so redacting an entity in one document pre-redacts it elsewhere. Tracked as #177. See `docs/design/local_rag_cross_document.md` (covers cross-matter/cross-client privacy isolation, the central risk of this idea).
- **WebAssembly / Browser Deployment**: Compile the deterministic rules engine to WASM for an in-browser fallback. See `docs/design/wasm_browser_deployment.md` (concludes this would be rules-only and changes the threat model — read before pursuing).
- **Multi-Model Orchestration Workflow**: Fast first-pass model with escalation to a larger model for low-confidence chunks. Tracked as #178. See `docs/design/multi_model_orchestration.md`.
- **Incremental Track-Changes Support**: Diff-only redaction of newly-added paragraphs in a revised document. Tracked as #179. See `docs/design/incremental_track_changes_redaction.md` — flags a real under-redaction risk that needs a mitigation plan before implementation.
- **Automated "Redaction Rationale" Reporting**: LLM-generated plain-English explanations in the audit log. The data layer landed under #68 (`MARCUT_GENERATE_RATIONALE`, off by default; `rationale.py`, `SpanRationale` in `report_schema.py`, `pipeline._annotate_missing_rationale`/`_canonicalize_cluster_rationale`/`_sanitize_cross_referenced_rationale`), and HTML report rendering (origin-appropriate badges, the persistent "AI-inferred, not verified" caveat) landed under #69 — see `docs/design/redaction_rationale_reporting.md` for the mitigation design. Both directions are now closed; no further work is planned here.

## 4. Metadata coverage gaps (open, from phase P8)

Each is a surface Marcut reports and does not clean, or a capability it
does not have. The generated table and the "Known gaps" section of
`docs/METADATA_HARDENING.md` are the authority; these are the ones worth
scheduling. None of them is silent in a run.

- **Cross-document correlation beyond one run** stays deferred
  (`docs/design/local_rag_cross_document.md`). The batch-scoped lineage
  comparison shipped 2026-09-22 (always on for runs of two or more, nothing
  stored); v2 of it needs stock-id allowlists before `list_nsid`/`list_tmpl`
  and the theme family ids can take part (Q-E8), and a CLI `--batch` form
  of `marcut inspect` if parity is wanted. Tracked as #177 and #180.

## 5. CI / Infrastructure

- **Self-Hosted GitHub Actions Runner** ([PR #34](https://github.com/LegalMarc/Marcut/pull/34), open, deferred): Points `ci.yml`, `macos-build-verify.yml`, and `macos-full-e2e.yml` at a local `[self-hosted, marcut-local]` runner instead of GitHub-hosted `macos-14`. Deferred during the 2026-07-15 release-readiness pass: the nightly/tag E2E red streak that motivated looking at this again turned out to have a deterministic root cause unrelated to runner choice (a `//`-comment-stripping regex in `parse_llm_response()` corrupting any LLM-extracted entity containing a URL — fixed on `fix/json-comment-strip-url-corruption`), so switching runners isn't needed to restore green CI. Revisit only if GitHub-hosted runner cost/queue-time/resource limits become a concrete problem — the security tradeoff noted in the PR (self-hosted runners execute arbitrary code from workflow-triggering events on the host machine) means it shouldn't be merged just because it's sitting there.

## 6. Pre-publication sweep (open, 2026-12-08)

A read-only sweep before public release produced 60 tickets and a disposition for every
designed and unbuilt item above. Nothing in it is implemented. The tickets, their
evidence and their acceptance tests are in
`docs/backlog/pre_publication_sweep_2026-12-08.md`. Read its "Order of attack" first.
The tickets are filed as GitHub issues #114 to #173 under the `sweep-2026-12` label, with
tracking issue #174. Other planned work is #176 to #188 (`future-work`) and the release is
#189. #190 is a P0 found at the close: the shipped `certifi` has a published advisory, so
the release preflight fails its audit step. To pick this up, start from `docs/plans/2026-12-15-pre-publication-handoff.md`.

- **PV, provenance and Editing Sessions (10).** Session numbering carries no time order,
  the truncation warning is false, and the explorer cannot show the text a session
  wrote. PV4 is a design spike for a run-level provenance view and must precede PV5 to
  PV7.
- **ML, model catalog (7).** No same-family successor is supported by evidence today.
  The eval harness cannot gate a model change (ML1), and the embedded Ollama is 0.23.2
  (ML2).
- **MX, Metadata Explorer (17).** MX1: the part preview can show another document's
  bytes.
- **AP, macOS app (14).** AP1: same-named inputs overwrite each other's outputs.
- **EN, engine and CLI (7).** EN1 and EN2: rule false positives on ordinary prose and
  missed date and money forms.
- **CI (2).** CI1 corrects section 5: PR #34 merged on 2026-09-12, pull requests now
  target a self-hosted label on a public repo, and no runner is registered. The Linux
  gates move to GitHub-hosted runners on the public repo. CI2: the macOS jobs move to
  GitHub-hosted macOS runners. No self-hosted runner remains, by owner decision.
- **DC, docs and housekeeping (3).** Includes stale statements in this file (sections 2
  and 5).
- **DS, dispositions (10).** Section 3's spikes reviewed against the current tree. The
  WebAssembly direction is recommended for closure.

