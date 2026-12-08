# Pre-Publication Sweep Tickets, 2026-12-08

Status: **open ticket list, nothing implemented.** Produced by a read-only sweep before
public release of 0.6.x: one pass over the Editing Sessions data path, and three parallel
read-only audits (Metadata Explorer, main app and engine, model catalog). No code changed
in this pass.

How to read an item. **Claim** is what is believed wrong or missing. **Where** is the
starting point, current as of commit `e8f12613`. **Do** is the scope. **Accept** is the
acceptance test. **Validate** is the cheap way to confirm or refute the claim before
starting, the same rule `feature_complete_hardening_review_2026-07-05.md` used. If
validation refutes a claim, close the item with a note.

Evidence grades. `VERIFIED` means the code path was read end to end or the behaviour was
reproduced. `SUSPECTED` means it was seen in code and not traced. Line numbers drift, so
re-check them first.

Priority. `P0` fix before publication. `P1` should land in the publication release.
`P2` first follow-up release. `P3` when convenient.

Every item follows the repo rules: tests in the same change (`CLAUDE.md`, Test-Driven
Development), `docs/INDEX.md` and affected docs in the same commit, deep-tier review for
anything that is not small.

Ticket prefixes are new and do not collide with T0-T14, A-E, P1-P9, S1-S7, F, R or N:
`PV` provenance and editing sessions, `MX` Metadata Explorer, `ML` model catalog,
`AP` macOS app, `EN` engine and CLI, `DC` docs and housekeeping, `DS` disposition of
already-designed pending work.

---

## PV. Provenance and Editing Sessions

The user story. A reviewer opens a document's report and wants to answer three
questions: which text was written together, which text came from another document, and
who put it there. Today the Editing Sessions section answers "how many sessions" and
paints one colour per paragraph. It cannot show the text a session wrote, it colours a
paragraph by the wrong attribute for that question, and it numbers sessions in an order
that carries no time information.

### PV1. Session numbering is a numeric sort of random ids, presented as a time heuristic

- **Type** bug, misleading. **Size** M. **Priority** P0. **Evidence** VERIFIED.
- **Claim.** `word/settings.xml` lists `w:rsid` values sorted ascending by hex value,
  with `w:rsidRoot` written first as a separate element. The order says nothing about
  when a session happened. The probe treats it as a chronology heuristic, and every
  session number the reader sees ("Session 297", "Session 0") is the id's rank by
  numeric value.
- **Reproduced.** All 13 documents under `sample-files/` that carry rsids have a
  value-sorted list, including one with 2,120 ids. The root sits mid-list by value
  (rank 1,134 of 2,120 in `SHA - failing document.docx`), which is what a sort of random
  ids produces.
- **Where.** `src/python/marcut/docx_pkg/probes/sessions.py:19-22` ("Word writes them in
  creation order in practice"), `:345-357` (ordering), `inventory_schema.py:168`
  (`SETTINGS_RSIDS_ORDER_HEURISTIC`), Swift `Analysis/SessionMapModel.swift:201-206`
  (the caveat text), `Sections/SessionsSectionView.swift:71` (the "settings order
  (heuristic)" capsule).
- **Do.** Stop implying order. Rename the ordering to what it is (an additive enum
  member such as `rsid_value_order`, the old member kept so old reports decode). Rewrite
  the caveat to say the numbering is an arbitrary label. Default the table and chart to
  a meaningful sort (characters written, descending) rather than index. Show the root as
  "root" and not as "Session 0". Fix the module docstring. Chronology, where any exists,
  comes from PV9.
- **Accept.** No UI string or doc sentence suggests the list order is chronological. A
  test pins that a fixture with a known value-sorted list reports the new ordering
  member. The default sort puts the session with the most text first.
- **Validate.** Re-run the sorted-list check on a wider corpus, including files last
  saved by Word for Mac, Word Online and LibreOffice, and record any producer that does
  not sort.

### PV2. The truncation notice is wrong and fires on almost every real document

- **Type** bug. **Size** S. **Priority** P0. **Evidence** VERIFIED.
- **Claim.** `SessionMap.truncated` is set when the excerpt list reaches
  `MARCUT_INVENTORY_MAX_SAMPLES`, default 20. Any document with more than 20 sessions
  that own a paragraph trips it. The explorer then says "some paragraph attributions are
  missing from the strip below". They are not: `paragraph_sessions_rle` is never
  truncated.
- **Where.** `sessions.py:386-391` (the cap sets the flag), `inventory.py:112` (default
  20), `inventory.py:1244-1269` and `:1727-1745` (the other two causes, neither touches
  the strip), `SessionsSectionView.swift:92-98` (the message).
- **Also.** The cap test at `sessions.py:389` runs before the `first is None` test, so
  the flag is set even when the next session owns no paragraph and nothing was dropped.
- **Do.** Replace the single flag with reasons the reader can act on, as additive
  optional fields: excerpts capped, paragraph references capped, session list capped.
  One accurate sentence per reason in the explorer. Keep `truncated` for old readers.
- **Accept.** A 423-session, 142-paragraph fixture with a complete strip shows no
  warning about the strip. Each of the three caps has a test that produces its own
  message and no other.

### PV3. Most sessions have no excerpt, and the popover blames an engine gap that was closed

- **Type** QoL plus stale copy. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** The engine emits one excerpt per session for the first 20 sessions in list
  order, taken from the first paragraph each owns. Clicking any other band shows "No
  sample. ... the metadata engine does not emit them yet". The engine does emit them.
  The budget is shared with every other sample list and is too small for this use.
- **Where.** `sessions.py:204-206`, `:256-259`, `:385-400`,
  `Components/SessionStripView.swift:233-235`, the stale comment at
  `Analysis/SessionMapModel.swift:85-88`, and the stale "Session excerpts" entry under
  Open follow-ups in `docs/design/metadata_explorer_native.md`.
- **Do.** Give session excerpts their own budget (`MARCUT_INVENTORY_MAX_SESSION_SAMPLES`,
  a shorter per-excerpt cap so the total stays small) so every session that owns text
  has one. Prefer the session's longest paragraph over its first. Correct the popover
  text for the remaining no-excerpt case (a session that owns no paragraph). Remove the
  stale comment and close the follow-up entry.
- **Accept.** On the 423-session fixture every band's popover shows text or says the
  session owns no paragraph. The inventory stays inside `MARCUT_INVENTORY_MAX_BYTES`,
  and the shrink order in `inventory.py` still drops excerpts before sessions.
- **Note.** This is the interim answer to "which text did this session write". PV4-PV7
  are the full one.

### PV4. Design spike: run-level provenance view

- **Type** design spike, document only. **Size** M. **Priority** P1. **Evidence** n/a.
- **Why a spike.** The feature shows the whole text of a confidential document inside a
  metadata tool, and its output may be relied on in a dispute. `docs/BACKLOG.md` section
  3 already requires a design doc for work with privacy or correctness risk.
- **Do.** Write `docs/design/document_provenance_view.md` and decide the following.
  1. **Where the text lives.** Options: (a) embedded in the inventory report, (b) built
     on demand from the source file and held in memory, (c) a sidecar file beside the
     report. Starting recommendation: (b), with the source matched to the report by
     sha256, and an explicit export action for anything that persists. Reasons: the
     report stays a metadata report, the 4 MB inventory budget is untouched, and
     `ReportBurner` has nothing new to destroy. The spike must settle sandbox access to
     the source after relaunch (security-scoped bookmark or re-pick).
  2. **Granularity and attribution rules.** Run level. A run belongs to its own
     `w:rsidR`, else the paragraph's `w:rsidRDefault`, else the paragraph's `w:rsidR`.
     Rules for deleted and moved text, fields, text boxes (the F4 nesting rule in
     `sessions.py:143-157`), footnotes, endnotes, headers, footers, tables, SmartArt.
  3. **What "origin" means.** Root session, declared session (listed in settings.xml),
     undeclared id (text that arrived from another file), no id (non-Word producer or
     stripped). When the run's batch lineage matches an undeclared id to another
     document of the same run, name it (PV8).
  4. **What "who" means, by strength.** Direct: a tracked change's `w:author` and
     `w:date` on that run, or a comment anchored on it. Inferred: the run shares a
     session with a tracked change by that author. Document level: creator and
     last-modified-by. Each strength gets its own wording and is never merged with a
     stronger one. An rsid identifies a save and never a person.
  5. **Colour modes.** By session, by origin, by author, and by inferred order (PV9).
     How 400 sessions stay distinguishable: grouping, selection, patterns, and a
     non-colour encoding for accessibility.
  6. **Contract.** A separate validated schema (`provenance_schema.py`) or additive
     fields on the v2 inventory. The v2 contract is frozen with additive changes only
     (`docs/design/metadata_inventory_v2.md`, P7 precedent).
  7. **Export.** What a reviewer can hand to someone else: an annotated DOCX (PV7), a
     printable legend, a CSV of segments. No `WKWebView` and no HTML construction in
     the explorer, by the tested invariant in `metadata_explorer_native.md`.
  8. **Wording review.** Every sentence a reviewer could quote must say what the
     evidence supports and no more.
- **Accept.** The doc exists, is listed in `docs/INDEX.md`, records each decision with
  the rejected alternatives, and names the fixtures PV5 needs. `docs/CONTEXT.md` gains
  the terms session, origin and provenance segment.

### PV5. Engine: run-level provenance extraction

- **Type** feature. **Size** L. **Priority** P1. **Depends on** PV4. **Evidence** n/a.
- **Do.** New `src/python/marcut/docx_pkg/provenance.py` on the bounded OPC reader only,
  no `python-docx` on the path, as `marcut inspect` already guarantees. Output is an
  ordered list of segments: part, paragraph index, text, session id and index, origin
  class, deleted or moved flag, tracked-change kind with author and date, comment
  anchor ids. Bounded by per-part and total caps with a warning on every truncation.
  Expose it as `marcut provenance --in FILE --json OUT`, sharing flags through the
  existing helper in `cli.py`.
- **Accept.** Fixtures cover: a paragraph whose mark and runs belong to different
  sessions, a pasted block with undeclared ids, tracked insert and delete with authors,
  a text box nested in a paragraph, a footnote, a table, a field with a cached result,
  and a document with no rsids. Concatenating segment text per part equals the part's
  text from `DocumentIndex`. Output validates against the schema before it is written.
  Reports are owner-only, like every other report (T3).

### PV6. Explorer: provenance reader

- **Type** feature. **Size** L. **Priority** P1. **Depends on** PV4, PV5.
- **Do.** A reading view of the document inside the explorer. Text is laid out in
  document order and tinted by the chosen mode (session, origin, author). A legend
  lists what each colour means with counts. Selecting a session in the table, the
  chart or the strip highlights exactly its text and dims the rest. Clicking text shows
  the attribution with its strength wording from PV4. Filters: one session, one author,
  undeclared text only, deleted text only. Search within the text. Copy selection.
- **Accept.** Plain `Text` or `AttributedString` only, and the existing source-grep
  invariant tests still pass. Paragraphs render lazily, and a 500-page fixture scrolls
  without main-thread stalls. VoiceOver reads each run's attribution. Colour is never
  the only encoding. Swift tests cover the reducers under `Analysis/`.

### PV7. Annotated copy: the document rebuilt with colour coding

- **Type** feature. **Size** M. **Priority** P2. **Depends on** PV5.
- **Do.** `marcut provenance --annotated-docx OUT` and a matching explorer action. The
  output is a copy of the input with each run shaded by session, origin or author, and
  a legend page at the front. It is an analysis artifact. It is named as one, it keeps
  the original text, and it is never accepted as a redaction input without a warning.
- **Accept.** The copy opens in Word with no repair prompt, passes `validate_package`,
  and its visible text equals the input's. The legend lists every colour used. A test
  pins that the file is written owner-only and that its name carries an analysis suffix.

### PV8. Origin groups, and naming the source document when the batch knows it

- **Type** feature. **Size** M. **Priority** P1. **Evidence** VERIFIED (gap).
- **Claim.** Undeclared ids are the strongest in-document sign of text from another
  file. Today they appear as a six-id notice and an "unlisted" badge per row. The
  Lineage section already compares rsids across the documents of a run
  (`lineage.py:53`, `SHARED_SESSION`), and nothing connects the two.
- **Where.** `SessionsSectionView.swift:108-117` and `:370-374`,
  `src/python/marcut/docx_pkg/lineage.py:47-68`, `inventory.py:1272-1298`.
- **Do.** Add an origin class per session and an origin mode for the strip. List the
  paragraphs that carry undeclared ids. When lineage matched one of those ids to
  another document of the same run, say which document and link to it. Note that
  session rsids enter lineage through a 500-id cap, and decide whether undeclared ids
  should be admitted first.
- **Accept.** With the two `Preservation Letter` samples in one run, the explorer names
  the sibling document for the shared sessions. A single-document run shows origin
  classes and no cross-document claim.

### PV9. Evidence-based session order

- **Type** feature. **Size** M. **Priority** P2. **Depends on** PV1.
- **Claim.** With list order ruled out (PV1), order can still be inferred from the
  document. A session that carries a tracked-change date is anchored. A run inserted
  into a paragraph happened at or after the session that created the paragraph. A
  deletion or a formatting change (`rsidDel`, `rsidRPr`) happened at or after the run
  it touches. These give a partial order.
- **Do.** Build the partial order, report an "earliest possible" rank and the dated
  anchors, and show "between A and B, inferred" where two anchors bracket a session.
  Report contradictions as a finding and do not resolve them silently. Split and
  merged paragraphs copy ids, so the spike in PV4 must list the known false edges.
- **Accept.** A fixture built in a known order reproduces that order where the
  evidence allows and reports "unordered" elsewhere. No estimate is shown without the
  word inferred.

### PV10. The paragraph strip colours by the paragraph mark, not by who wrote the text

- **Type** bug, misleading. **Size** M. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** A paragraph's band is the session of the `w:p` element's own `rsidR`, which
  records when the paragraph mark was created. The text inside belongs to its runs,
  which can come from any number of later sessions. Character counts are run-level, so
  the strip and the chart can disagree about the same document, and the section tells
  the reader the strip shows "the editing session that wrote each one".
- **Where.** `sessions.py:243-261` (paragraph owner), `:263-276` (run-level counts),
  `SessionsSectionView.swift:30-32`, `SessionStripView.swift` popover.
- **Do.** Emit, as additive fields, the dominant session by characters per paragraph and
  a mixed flag. Paint the dominant session and mark mixed paragraphs. In the popover
  list every session that contributed text to the paragraph with its share. Correct the
  copy.
- **Accept.** A fixture paragraph created in one session and rewritten in another is
  painted with the second and marked mixed. The strip's totals reconcile with the
  Characters chart.

---

## ML. Model catalog currency

Scope set by the owner: stay inside the model families already chosen, and move to a
newer version only where it is understood to be more accurate. The research pass found
no successor that public evidence supports today, and found that the tooling cannot yet
prove one either way. The tickets below fix that order of work.

State on 2026-12-08, from the Ollama library and vendor model cards (read through a
summarising fetcher, so re-check before relying on any number):

| Catalog entry | Finding | Candidate to test, not to adopt |
|---|---|---|
| `qwen3.5:35b` Ultra, 22 GB | Tag still current. Qwen 3.6, 3.8 and 4 exist. | `qwen3.6:35b-a3b-q4_K_M` (24 GB, same architecture, Apache-2.0). `qwen3.8:27b-q4_K_M` (18 GB, dense, slower). Qwen 4 35B is 36-37 GB and leaves the RAM class. |
| `qwen2.5:14b` default, 9.0 GB | No Qwen 3.6, 3.8 or 4 model exists at or below 14B. | `qwen3.5:9b` (6.6 GB at q4, 10 GB at q8), fallback `qwen3:14b` (9.3 GB). |
| `qwen2.5:7b` Balanced, 4.7 GB | Same. | `qwen3.5:4b` (3.3 GB at q4, 5.2 GB at q8), fallback `qwen3:8b`. |
| `phi4-mini:3.8b` Fast, 2.5 GB | Already latest. No Phi-5 on Ollama or in Microsoft's model list. | None. |

Two facts argue against a blind bump. No primary source compares any candidate with its
predecessor on extraction. The repo's own May 2026 runs
(`docs/model-benchmarks/`) show `qwen3.5:9b` and `qwen3.5:4b` doing badly on the
embedded runtime: zero entities on the framework agreement for 9b, precision 0.08 for
4b.

### ML1. The eval harness cannot gate a model change

- **Type** test infrastructure. **Size** M. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** The CI gate is rules-only. `run_eval.py --mode llm` scores against gold
  labels derived from the rules, so a correct LLM detection the rules miss counts as a
  false positive. "Jane Doe" at `tests/pii_eval/corpus.py:53` is unlabelled. The
  LLM-relevant gold is 3 NAME, 2 ORG and 1 LOC, so one miss moves a metric by 33 to 100
  points. There is no seed flag and no machine-readable output.
- **Where.** `tests/pii_eval/corpus.py`, `labels.json`, `run_eval.py:19-43`,
  `scoring.py`, `tests/test_pii_eval_harness.py`, `.github/workflows/ci.yml:87`.
- **Do.** Add hand-labelled NAME, ORG and LOC gold, at least 40 of each, across body,
  tables, headers, footnotes and text boxes, in legal-document register. Add `--seed`,
  `--json-out` and a two-run comparison mode. Record the hardware and the Ollama
  version in the output. Keep the CI gate rules-only and unchanged.
- **Accept.** Running the current default twice with one seed gives identical scores.
  The comparison mode prints per-label deltas and exits non-zero on the ML3 gate.

### ML2. Embedded Ollama is 0.23.2, and upstream has fixed the exact call the app makes

- **Type** dependency upgrade. **Size** L. **Priority** P1. **Evidence** pin VERIFIED,
  upstream notes reported by the research pass.
- **Claim.** `scripts/sh/build_appstore_release.sh:89` pins Ollama 0.23.2 (May 2026).
  The current stable is reported as 0.40.21 (2026-12-04). Release notes in between
  describe fixes to structured output on thinking models with thinking disabled
  (0.31.2, 0.34.4) and to how a disabled-thinking request is honoured (0.40.17). The
  app sends `think: false` with a JSON schema `format` to `/api/generate`
  (`model.py:802`), which is that case. `qwen3.5:35b` ships in the catalog today.
- **Risks to settle in the ticket.** From 0.40 Ollama runs Qwen 3.5 and later on MLX by
  default on Apple Silicon, and default tags resolve to a size range. The build deletes
  the MLX backend (`build_appstore_release.sh:602-633`). So either pin explicit GGUF
  tags (`-q4_K_M`) in the catalog or revisit MLX inside the sandboxed helper. Also
  re-check: manifest layout detection (`PythonBridge.swift:353-358`), helper
  entitlements (`scripts/verify_entitlements.sh`), the SBOM entry (currently
  "manual-review-required" with no version), `THIRD_PARTY_LICENSES.md`.
- **Do.** Bump the pin and SHA. Run the old models on both runtimes so a runtime effect
  is separable from a model effect. Add a minimum-version check for the system-Ollama
  path the CLI uses, since none exists.
- **Accept.** ML1's harness shows the four catalog models no worse on the new runtime.
  `scripts/verify_bundle.sh` passes on the built DMG. The Developer ID and App Store
  builds both pass entitlement verification.
- **Validate.** One run of `qwen3.5:35b` and `qwen3.5:9b` on a current Ollama against
  the May results answers whether the old failures were the runtime's.

### ML3. Evaluate the same-family successors, adopt only on evidence

- **Type** evaluation, then a catalog change if it passes. **Size** M. **Priority** P1.
  **Depends on** ML1, ML2.
- **Do.** Test each candidate in the table against its predecessor on the runtime that
  will ship. Write the result as a dated file under `docs/model-benchmarks/` whether it
  passes or fails.
- **Gate.** Over three seeds: recall for NAME, ORG, LOC and overall at least equal to
  the predecessor. Precision no more than 0.02 lower. The 0.85 floors hold. Zero
  `LLM_CHUNK_FAILED` and `LLM_BATCH_PARSE_FAILED` warnings and zero empty-response
  retries. Wall time at most 1.25 times the predecessor. Peak memory inside the
  advertised RAM class. Recall outranks precision because a miss is a leak.
- **If a candidate passes.** Add it beside the old entry, do not replace the id. An id
  that leaves the catalog shows existing users "No supported models"
  (`EnvironmentDiagnosticsService.swift:79-83`) and forces a 3 to 24 GB download. Decide
  the default separately and note it in the changelog.
- **Touch points for any catalog change.** Three byte-identical catalog copies
  (`assets/models.json`, `src/python/marcut/models.json`,
  `src/swift/.../Resources/models.json`), pinned by `tests/test_model_config.py:34-259`
  and `MarcutAppTests.swift:130-244`. Hard-coded ids in `model_enhanced.py:1213`,
  `preflight.py:97-238`, `ModelCatalog.swift:73-82`, `PythonBridge.swift:513`,
  `MarcutApp.swift:631-632`, `SettingsView.swift:104`. Ten golden fixtures under
  `Tests/MarcutAppTests/Golden/`. Docs: `CLAUDE.md`, `docs/README.md`,
  `docs/USER_GUIDE.md`, `docs/DEVELOPER_GUIDE.md`, `docs/PERFORMANCE_OPTIMIZATION.md`,
  `assets/help.md` and its bundle mirror, `THIRD_PARTY_LICENSES.md`.
- **Accept.** A benchmark file exists with the numbers. The catalog changes only for
  candidates that met the gate. Both suites and `scripts/release_preflight.sh` pass.

### ML4. Request handling is tuned for Phi-3 and fragile on thinking models

- **Type** bug and robustness. **Size** M. **Priority** P1. **Evidence** VERIFIED in
  code, effect on accuracy not measured.
- **Claim, four parts.**
  1. When `response` is empty the reader falls back to the `thinking` field
     (`model.py:821`, `:856`, `model_enhanced.py:724`, `:1030`), so reasoning text can
     be parsed as the answer.
  2. `build_extraction_prompt` wraps every model's prompt in Phi-3 chat tokens
     (`model.py:588-596`) on an endpoint that applies the model's own template.
  3. Validation calls set no `num_ctx` (`model_enhanced.py:634-650`, `:993-1003`) while
     extraction sets 12,288, so validation runs at whatever the runtime defaults to.
  4. Only temperature and `top_p` are sent. Qwen 3.x tags are reported to default to
     `presence_penalty 1.5`, which nobody has measured against JSON extraction.
  Also: the shipped system prompt asks for a fenced JSON block while the request
  enforces a schema.
- **Do.** Decide each part with ML1's harness and keep only changes that hold or raise
  recall. Never treat `thinking` text as a response: fail the chunk closed, as A4
  already does for partial chunks.
- **Accept.** A test feeds a payload with an empty `response` and a populated `thinking`
  and gets a chunk failure, not parsed entities. Each kept change has a before and
  after number in the benchmark file.

### ML5. Model facts in the docs and code disagree with the catalog

- **Type** docs and small code. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- **Where.** `docs/PERFORMANCE_OPTIMIZATION.md:146` gives `qwen2.5:14b` as 4.9 GB
  (catalog: 9.0 GB), `:144-145` recommends llama3.2 models that are not in the catalog,
  and the file cites `num_predict: 512` (code: 2,048). `src/python/marcut/preflight.py:97`,
  `:146`, `:160` default to `phi4:mini-instruct`, which is not a catalog id.
  `assets/help.md:316` lists three models and omits `qwen3.5:35b`. `assets/help.md:165`
  and `:893` say the app's skip-confidence default is 0.99 while the catalog says 0.95.
- **Do.** Make each statement match the code, and resolve which skip-confidence default
  the app really applies. Read the preflight default from the catalog.
- **Accept.** A test asserts every model id named in `assets/help.md` exists in the
  catalog. The help mirror in the bundle stays byte-identical.

### ML6. Catalog fields that nothing consumes, and three hand-synced copies

- **Type** debt. **Size** S. **Priority** P3. **Evidence** VERIFIED by the research pass.
- **Claim.** `temperature` and `skipConfidence` are identical for all four models and
  are read only as CLI fallbacks. The run temperature comes from settings
  (`ProcessRunner.swift:1001`). The three checked-in catalog copies have a
  byte-identity test and no sync step.
- **Do.** Either consume the per-model values where a request is built or remove them.
  Add a sync script with a `--check` mode to `scripts/release_preflight.sh`, the pattern
  the settings-parity fixture already uses.

### ML7. The llama.cpp path stops at the first blank line

- **Type** bug in an optional path. **Size** S. **Priority** P3. **Evidence** VERIFIED by
  the research pass.
- **Claim.** `model.py:272-295` and `model_enhanced.py:1757-1781` use
  `stop=["<|end|>", "<|user|>", "\n\n"]`, `max_tokens=1024` and `n_ctx=8192`. A Qwen GGUF
  thinks by default and stops at its first blank line. `llama-cpp-python` is an optional
  extra and is not in `requirements-pinned.txt`, so the shipped app is not affected.
- **Do.** Either make the stop tokens and limits per-family, or state in the user guide
  which GGUF families the path supports and reject the others with a clear error.

---

## MX. Metadata Explorer

Paths below are under `src/swift/MarcutApp/Sources/MarcutApp/MetadataExplorer/` unless
they start elsewhere. All items were found by reading code. The app was not run, so each
ticket's first step is to reproduce it.

### MX1. The part preview can show bytes from a different document

- **Type** bug, evidence integrity. **Size** M. **Priority** P0. **Evidence** VERIFIED
  by reading, not reproduced.
- **Claim.** The engine exports package parts to `<report dir>/forensic_explorer/<label>/`
  where the label is only `pre_scrub` or `post_scrub`. Every inspection and every
  verification run in the app writes its report into one shared cache directory. A
  second document's export overwrites the first one's files, and the explorer resolves
  a part's `export_path` beside the report with no hash check. A batch scrub into one
  output folder collides the same way. Burning one report erases the whole shared
  `forensic_explorer` folder.
- **Where.** `src/python/marcut/pipeline.py:3659`, `:3762-3768`,
  `OutputArtifactManager.swift:113-133`, `ProcessRunner.swift:157`, `:289`,
  `MetadataExplorerViewModel.swift:784-790`, `MetadataExplorerLauncher.swift:275`,
  `Security/ReportBurner.swift:192`.
- **Do.** Namespace the export tree per report (for example by report stem). Verify the
  loaded bytes against the part's `sha256` before showing them, and show a clear "this
  preview is not available" state on mismatch. Scope the burn to that report's subtree.
  Correct the S4 deviation in `docs/design/metadata_inventory_v2.md`, which still says
  `export_path` is never populated.
- **Accept.** A test inspects two different documents into one report directory and
  loads each document's `word/document.xml` preview: each shows its own bytes. A hash
  mismatch never renders. Burning one report leaves the other's exports in place.

### MX2. Editing Sessions layout defects seen in the owner's screenshot

- **Type** bug, layout. **Size** S. **Priority** P0. **Evidence** VERIFIED, measured.
- **Claim, three parts.**
  1. "By session" renders as "By sessi". The four-segment picker needs 372 pt and is
     forced into a 320 pt frame, so it overflows 26 pt each side and covers the heading
     (`Sections/SessionsSectionView.swift:181-190`).
  2. Part labels under the strip overprint ("endnotes.xmlfootnotes.xml"). The collision
     threshold is 56 pt and the labels are 67 to 72 pt wide. Each label is bounded by
     the strip's right edge and not by the next label
     (`Analysis/SessionMapModel.swift:338-347`, `Components/SessionStripView.swift:153-155`).
  3. Sidebar titles truncate ("Editing Sessio...", "Software & Devi..."). The column is
     190 to 210 pt, and the longest title plus a three-digit badge does not fit
     (`MetadataExplorerView.swift:99-117`).
- **Do.** Let the picker take its natural width. Bound each part label by its neighbour
  and right-align the last. Size the sidebar for the longest title plus a four-digit
  badge and add a tooltip with the full title.
- **Accept.** A fixture with three story parts and 400 sessions shows the heading, every
  label and every sidebar title in full at the default window size and at the minimum
  window size.

### MX3. The session chart lists every session, including hundreds of empty rows

- **Type** QoL. **Size** M. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** `Chart(model.sessions)` with a height of 24 pt per session draws a
  10,192 pt chart for 423 sessions in index order. Most rows are zero for any one
  metric. The table below it sits inside the same scroll view with a minimum height of
  180 pt.
- **Where.** `Sections/SessionsSectionView.swift:193-207`, `:357`.
- **Do.** Sort by the selected metric. Show the top 25 with "Show all". Fold zero rows
  into one "N sessions with none" line. Give the table a real height.
- **Accept.** With 423 sessions the chart fits one screen by default and the largest
  session is the first bar. Selection still syncs between chart, strip and table.

### MX4. "(s)" plurals in 17 places, and sessions numbered from 0 against copy that says 1

- **Type** copy. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- **Where.** `SessionsSectionView.swift:63`, `:101`, `:110`, `:131`, `:249`,
  `SessionMapModel.swift:135`, `:205`, and "(s)" strings in the Overview, Identities,
  Lineage, Software, Locations, Correlation and Package sections and in
  `Components/RecommendedScrubSheet.swift:62`, `:103`.
- **Do.** One pluralising helper and one display-number helper used by the label, the
  caption, the summary and the table. Coordinate with PV1, which changes what the
  number means.
- **Accept.** A source-grep test fails on a literal "(s)" in the explorer.

### MX5. Overview can read as all-clear when it is only filtered

- **Type** misleading. **Size** S. **Priority** P0. **Evidence** VERIFIED.
- **Claim, three parts.**
  1. The Overview headline is built from the filtered set, so any search or filter with
     no match shows a green "Nothing observed" for a document with critical findings
     (`Sections/OverviewSectionView.swift:53-57`, view model `:1359-1407`).
  2. The residual card shows "0 residual token(s)" when no residual scan ran (`:216`).
     The Residuals section already tells not-run and failed apart.
  3. "Show all N in Observations" clears every filter and shows every observation
     (`:249-253`).
- **Do.** Build the headline from the unfiltered inventory and show "Filtered: N of M"
  when criteria are active. Reuse the Residuals empty-state logic on the card. Carry
  the card's filter into Observations.
- **Accept.** With a query that matches nothing, the Overview still states the
  document's top severity. A report with no residual scan says so on the card.

### MX6. "Reveal" from a session lands on an empty table and leaves a search behind

- **Type** bug. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** Reveal writes the rsid into the global search and switches to Correlation
  IDs. The engine keeps at most 250 rsids there (`inventory.py:1283-1294`), so on a
  423-session document 173 Reveal buttons lead to "No matches". The query then stays
  active in every other section, which triggers MX5.
- **Where.** `MetadataExplorerViewModel.swift:674-678`.
- **Do.** Disable Reveal when the id is not in the list, and select the row without
  writing the global query.

### MX7. Report actions act on the wrong report

- **Type** bug. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- **Claim, two parts.**
  1. "Open HTML Report" and "Save HTML + JSON" ignore the window's record kind. A
     Verification window opens the inspection or scrub report, and an Inspection window
     opens the scrub report after a later scrub (`MetadataExplorerLauncher.swift:66-73`,
     `OutputArtifactManager.swift:388-391`). Share and export already pass the kind.
  2. Burning any record clears the row's report links, including links to another
     report that still exists (`MetadataExplorerLauncher.swift:281-282`).
- **Do.** Resolve report URLs from the store record for the window's kind. Clear only
  the links that point at the burned files.

### MX8. The After snapshot still lists identities the scrub replaced or anonymized

- **Type** misleading. **Size** M. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** Identities, timeline events, locations and correlation ids are collected
  from each observation's before value only (`inventory.py:1546-1562`). The snapshot
  filter hides them on After only when the action is `removed`
  (`Analysis/InventoryFilter.swift:168-179`, `Analysis/IdentityLinker.swift:155`). After
  a scrub that anonymized the author, After still shows the original author linked to
  `core.xml`. The tool then appears to have failed at its main job.
- **Do.** Either treat a before-derived entity as Before-only when its observation was
  replaced or anonymized, or collect from the after value as well. The S5 review fix F1
  covered `removed` only, so extend its tests.
- **Accept.** After an anonymizing scrub, the After snapshot lists the anonymized value
  and not the original. The verification pass agrees with it.

### MX9. Timeline: no time zones, no event list

- **Type** misleading and QoL. **Size** M. **Priority** P1. **Evidence** labelling gap
  VERIFIED, false-anomaly rate SUSPECTED.
- **Claim.** Zone-less timestamps are parsed as UTC (`MetadataInventory.swift:371-384`).
  The decoded `tzKnown` and `precision` fields are never read. Word's `w:date` and ZIP
  entry times are local and zone-less, and the anomaly rules compare with zero
  tolerance (`Analysis/TimelineAnalyzer.swift:242-299`). The section has a chart and no
  list, so hovering is the only way to read a timestamp
  (`Sections/TimelineSectionView.swift:284-291`).
- **Do.** Show "UTC" or "zone unknown" on every event and on the axis. Downgrade an
  anomaly when one side is zone-less and the gap is under 14 hours. Add a sortable
  event table with time, zone, kind, actor, source, Reveal and Copy. Pin the popover on
  click.
- **Accept.** A fixture with a zone-less tracked-change date nine hours "before" a UTC
  creation date raises no anomaly, or raises one marked as zone-dependent.

### MX10. Caps are not shown where they apply, and one badge disagrees with its section

- **Type** misleading. **Size** M. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** `observationsTruncated` and `partsTruncated` are decoded and never shown. A
  truncated residual scan with results shows no notice. The Package sidebar badge uses
  the pre-scrub part count in both snapshots while the section header counts the tree
  it shows (view model `:1467`, `Sections/PackageSectionView.swift:112`).
- **Do.** One shared "showing N of M, capped" row per section. Make the badge follow the
  snapshot.

### MX11. Reveal into Observations neither scopes nor scrolls

- **Type** QoL, and the user guide says otherwise. **Size** M. **Priority** P1.
  **Evidence** code VERIFIED, scroll behaviour SUSPECTED.
- **Claim.** Reveal selects rows only (view model `:1217-1243`). A multi-row reveal
  leaves the inspector on "Select one observation"
  (`Sections/IdentitiesSectionView.swift:330-334`). `docs/USER_GUIDE.md` says Reveal
  arrives "with the table scoped to that row's findings".
- **Do.** Scope the table with a removable "Showing 3 findings for X" chip and scroll to
  the first row. This is also the cross-navigation a reviewer needs from an identity or
  a timeline event to its evidence.

### MX12. No way to copy or export a table

- **Type** QoL. **Size** M. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** The Actions menu offers the HTML report and the whole-inventory JSON only
  (`MetadataExplorerView.swift:258-277`). Cmd+C on a row does nothing, since there is no
  `onCopyCommand` in the explorer. Residuals, Correlation IDs, Lineage and Integrity
  have no context menu. A reviewer writing a memo retypes what the tool shows.
- **Do.** One generic "Copy rows" and "Export CSV" helper over every table, wired to
  Cmd+C, with the same disclosure the share action already shows.
- **Accept.** Every table in the explorer copies its selected rows as tab-separated text
  and exports CSV. Exports are owner-only.

### MX13. Search is partial and silent about where it does not apply

- **Type** QoL. **Size** M. **Priority** P2. **Evidence** VERIFIED.
- **Claim.** The query skips setting key, probe id, evidence and samples
  (`Analysis/InventoryFilter.swift`, `matchesQuery`). Residuals, Integrity, Warnings,
  Lineage and Software ignore it. There is no Cmd+F and no clear button
  (`MetadataExplorerView.swift:181`). The filter menu shows in every section though its
  facets apply to two.
- **Do.** Add the focus shortcut and a clear button. Search the missing fields. In a
  section the query does not reach, say so or apply it.

### MX14. Accessibility: colour-only and canvas-only information

- **Type** accessibility. **Size** M. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** Package severity is a coloured dot with a tooltip only
  (`Sections/PackageSectionView.swift:183-188`). The session strip is hidden from
  VoiceOver with no alternative (`Components/SessionStripView.swift:87`). The identity
  link canvas is hidden and the table carries only a part count. There are 36 session
  colours, so with 423 sessions about 12 sessions share each one
  (`Analysis/SessionMapModel.swift:114-129`).
- **Do.** Accessibility labels on every status mark. A text alternative for the strip
  and the link view. Colour only the largest sessions distinctly and render the rest in
  a neutral tone until selected. PV6 must follow the same rule.

### MX15. Smaller reading and citation gaps

- **Type** QoL. **Size** M in total. **Priority** P2. **Evidence** VERIFIED unless noted.
- **Residuals** hide where a token was found. `locator`, `encoding` and `identityRef` are
  decoded and not shown, and there is no Reveal Part
  (`Sections/ResidualsIntegritySectionView.swift:41-61`).
- **Observations** put Before and After in the last two columns of a table whose minimum
  widths exceed the default window, show the Python setting key and not its label, and
  cut values at four lines with no expand (`Components/KeyValueGrid.swift:34`).
  Rendering SUSPECTED.
- **Overview** omits facts a reviewer cites: generation time, output SHA-256 on After,
  engine version. It shows the input hash and size on the After side.
- **Correlation IDs** header still says cross-document comparison "is a later phase"
  (`Sections/CorrelationSectionView.swift:45-46`). Lineage shipped.
- **Lineage, Correlation, Warnings, Locations** show raw engine kinds and codes, cannot
  tell same-named files apart, and clip long lists at two lines with no expand.
- **Recommended-scrub sheet** runs a scrub when there is nothing to change
  (`Components/RecommendedScrubSheet.swift:130-134`).

### MX16. Main-thread work in the part preview and Locations

- **Type** performance. **Size** M. **Priority** P2. **Evidence** VERIFIED by reading,
  not profiled.
- **Claim.** `NSImage(data:)` and the image-properties read run inside `body` on every
  render, for images up to 25 MB (`Components/PartPreviewView.swift:326-333`). Part
  bytes are read synchronously (view model `:830-874`). Locations scans every
  observation per row per render (`Sections/LocationsSectionView.swift:136-138`).
- **Do.** Decode once into state keyed by part, load off the main actor, and precompute
  the location lookup in the view model.

### MX17. Three behaviours to confirm by running the app

- **Type** bug, SUSPECTED. **Size** S each. **Priority** P2.
- The loaded part text may not be selectable or copyable, since it is a disabled
  `TextEditor` (`Components/PartPreviewView.swift:280-283`).
- Export failures raised from the explorer are routed to the main window's error state
  (`MetadataExplorerLauncher.swift:215-240`), so the explorer window may show nothing.
- The image-capture anomaly rule emits one band per image from the same start date, so
  labels may stack on the chart.

