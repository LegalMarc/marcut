# Pre-Publication Sweep Tickets, 2026-12-08

Status: **open ticket list, nothing implemented.** Filed as GitHub issues #114 to #173 and #175 (tracking issue #174). Produced by a read-only sweep before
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

## Order of attack

Ten items are P0. Each is either a wrong statement to the user, a data-loss path, or a
gate that must work before the first public push.

| Ticket | One line |
|---|---|
| CI1 | Pull requests on a public repo target a self-hosted label and no runner exists. The Linux gates move to GitHub-hosted runners. |
| CI2 | The macOS jobs have no runner, and the Linux pool cannot run them. |
| AP1 | Same-named inputs overwrite each other's outputs. |
| MX1 | The part preview can show another document's bytes. |
| EN1 | Rules redact ordinary words such as "case-sensitive" and "Section 4.2.1.3". |
| EN2 | Rules miss "Jan. 15, 2025" and "500 dollars". |
| PV1 | Session numbers are a numeric sort presented as a time heuristic. |
| PV2 | The session-map truncation warning is false. |
| MX5 | The Overview reads as all-clear when it is only filtered. |
| MX2 | Three layout defects in Editing Sessions. |

Then: ML1 before any model or runtime change. PV3 as the quick answer to "what did this
session write", and PV4 (the design spike) before PV5 to PV7. The remaining P1 items in
any order.

Counts: PV 10, ML 7, MX 17, AP 14, EN 7, CI 3, DC 3, DS 10 dispositions. 61 tickets.

## GitHub issues

Filed on 2026-12-08 in `LegalMarc/marcut` as #114 to #173 and #175, one issue per ticket, with
tracking issue #174. Every issue carries the `sweep-2026-12` batch label, a
priority label (`P0` to `P3`) and a type label. The `afk` label marks tickets that are
self-contained enough for an unattended run. The others need an owner decision, a design
approval or a run of the signed app first. The DS dispositions are a table in the tracking
issue, not separate issues. The pool operator's half of CI3 is filed in the private
runner-provisioning repository.

This file stays the source text. The issue bodies were generated from it, so a change to
a ticket here needs the matching edit on its issue.

| Ticket | Issue | Priority | `afk` |
|---|---|---|---|
| PV1 | #114 | P0 | yes |
| PV2 | #115 | P0 | yes |
| PV3 | #116 | P1 | yes |
| PV4 | #117 | P1 | no |
| PV5 | #118 | P1 | no |
| PV6 | #119 | P1 | no |
| PV7 | #120 | P2 | no |
| PV8 | #121 | P1 | yes |
| PV9 | #122 | P2 | yes |
| PV10 | #123 | P1 | yes |
| ML1 | #124 | P1 | yes |
| ML2 | #125 | P1 | no |
| ML3 | #126 | P1 | no |
| ML4 | #127 | P1 | yes |
| ML5 | #128 | P1 | yes |
| ML6 | #129 | P3 | yes |
| ML7 | #130 | P3 | yes |
| MX1 | #131 | P0 | yes |
| MX2 | #132 | P0 | yes |
| MX3 | #133 | P1 | yes |
| MX4 | #134 | P1 | yes |
| MX5 | #135 | P0 | yes |
| MX6 | #136 | P1 | yes |
| MX7 | #137 | P1 | yes |
| MX8 | #138 | P1 | yes |
| MX9 | #139 | P1 | yes |
| MX10 | #140 | P1 | yes |
| MX11 | #141 | P1 | yes |
| MX12 | #142 | P1 | yes |
| MX13 | #143 | P2 | yes |
| MX14 | #144 | P1 | yes |
| MX15 | #145 | P2 | yes |
| MX16 | #146 | P2 | yes |
| MX17 | #147 | P2 | no |
| AP1 | #148 | P0 | yes |
| AP2 | #149 | P1 | yes |
| AP3 | #150 | P1 | yes |
| AP4 | #151 | P1 | yes |
| AP5 | #152 | P1 | yes |
| AP6 | #153 | P1 | yes |
| AP7 | #154 | P1 | yes |
| AP8 | #155 | P1 | yes |
| AP9 | #156 | P1 | no |
| AP10 | #157 | P1 | no |
| AP11 | #158 | P1 | yes |
| AP12 | #159 | P2 | yes |
| AP13 | #160 | P2 | yes |
| AP14 | #161 | P1 | no |
| EN1 | #162 | P0 | yes |
| EN2 | #163 | P0 | yes |
| EN3 | #164 | P2 | yes |
| EN4 | #165 | P1 | yes |
| EN5 | #166 | P2 | yes |
| EN6 | #167 | P2 | yes |
| EN7 | #168 | P3 | yes |
| CI1 | #169 | P0 | no |
| CI2 | #170 | P0 | no |
| CI3 | #175 | P2 | no |
| DC1 | #171 | P1 | yes |
| DC2 | #172 | P1 | yes |
| DC3 | #173 | P1 | no |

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

---

## AP. macOS app

Paths are under `src/swift/MarcutApp/Sources/MarcutApp/`.

### AP1. Outputs from same-named inputs overwrite each other

- **Type** bug, data loss. **Size** S. **Priority** P0. **Evidence** VERIFIED.
- **Claim.** Output names are the input's base name plus a label with a minute-resolution
  timestamp ("M-d-yy hmma"). Nothing makes the name unique and an existing target is
  replaced. Two `NDA.docx` files from different client folders, sent to one destination
  in the same minute, leave one output and one set of reports, and both rows point at
  it. Rules Only finishes a document in 1 to 8 seconds, so the same minute is the normal
  case.
- **Where.** `ProcessRunner.swift:683-691`, and the same pattern at `:151`, `:298`, `:436`.
- **Do.** One shared naming helper for all four sites that checks for an existing file
  and appends a counter.
- **Accept.** A test processes two different inputs with one base name into one folder
  and finds two outputs and two report sets, each row linked to its own.

### AP2. "Retry Failed" starts every retry at once

- **Type** bug. **Size** M. **Priority** P1. **Evidence** VERIFIED by trace.
- **Claim.** The retry loop launches one task per failed document. Each sets
  process-global environment variables such as `MARCUT_SCRUB_REPORT_PATH`, queues on the
  single Python worker, and has its watchdog clock started at enqueue. With three or
  more failures a queued run can read a later document's report path, queue wait counts
  against the watchdog, and a watchdog timeout marks the worker stalled for the session.
- **Where.** `BatchCoordinator.swift:526-607`, `ProcessRunner.swift:985`, `:1072`,
  `PythonKitBridge.swift:485-516`, `:1415-1430`.
- **Do.** Retry sequentially in one task. Pass per-run paths as call arguments and not
  through the process environment. The golden characterization harness (#100) must
  still diff to zero for the single-retry cases.

### AP3. A failed model download strands the setup sheet, and closing it switches to Rules Only

- **Type** bug. **Size** S. **Priority** P1. **Evidence** VERIFIED by trace.
- **Claim.** On failure the sheet stays in the downloading step with every navigation
  button hidden. The only control is the close button, which in onboarding sets the mode
  to Rules Only and marks first run complete. A new user whose download failed is then
  redacting without name and organisation detection and has not chosen that.
- **Where.** `FirstRunSetupView.swift:96-118`, `:331-348`, `:367-377`.
- **Do.** Return to model selection on failure with the error and a Retry button. Make
  Rules Only an explicit choice with a sentence on what it misses.

### AP4. Model download shows a bare percentage, has no Cancel, and offers models the Mac cannot run

- **Type** QoL. **Size** M. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** The download view shows a percentage and the sentence "Servers are slow".
  It shows no bytes, speed or time remaining and has no Cancel. No code reads installed
  memory, though the catalog offers a 22 GB model that needs 24 GB or more.
- **Where.** `FirstRunSetupView.swift:235-268`, `PythonBridge.swift:3222-3228` (the
  progress event already carries completed and total bytes).
- **Do.** Show bytes, rate and time remaining. Add Cancel. Warn on or disable a model
  larger than installed memory. Test resume after an interrupted download.

### AP5. Failure messages point to a log that is empty by default

- **Type** bug. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** Every failure ends with "See App Log in Settings for technical details".
  Logging is off unless the debug toggle is on, so the log has nothing about the
  failure. The fallback message is chosen by substring-matching the whole cumulative log
  for words like "timeout", so an old line can mislabel a new failure. The log has no
  size cap.
- **Where.** `FailureMessagePresenter.swift:20`, `DocumentModels.swift:1139`, `:1225`,
  `:1256-1275`, `DocumentRedactionViewModel.swift:1054-1085`.
- **Do.** Always log failures, with the existing launch-argument and path redaction (T5).
  Match only lines from the current attempt. Cap and rotate the log.

### AP6. Quitting or clearing the list mid-batch gives no warning

- **Type** QoL. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- **Where.** `MarcutApp.swift:120-154`, `ContentView.swift:271-295`.
- **Do.** Confirm both actions while documents are processing.

### AP7. Unsupported drops create dead rows

- **Type** QoL. **Size** M. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** Dropping a folder, a `.doc`, a `.docm` or a `.dotx` adds a row that can only
  fail with "Only DOCX files are supported". Folders are not expanded. The drop target
  is a 160 pt box and not the window.
- **Where.** `DocumentRedactionViewModel.swift:492-579`, `ContentView.swift:538-541`.
- **Do.** Expand folders. Reject unsupported types at the drop with one summary that
  says to open the file in Word and save as .docx. Accept drops anywhere in the window.

### AP8. Rows hide the outcome a user needs

- **Type** QoL. **Size** M. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** A failed row shows its reason only in an alert after a click. A completed
  row shows no redaction count, so a document where nothing was found looks like any
  other. After a batch the main button becomes a static "Finished Processing" label.
- **Where.** `ContentView.swift:741-758`, `:1371-1400`.
- **Do.** One-line reason under a failed row. "N redactions" on a completed row, with a
  warning style at zero. Replace the dead label with "Show in Finder" and "Add more".

### AP9. Menus, shortcuts and the product name

- **Type** QoL. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- **Claim.** The File menu is empty. The only shortcuts are Cmd+Q, Cmd+Shift+E and
  Cmd+?. Menus and the setup sheet say "MarcutApp" while the window and the docs say
  "Marcut".
- **Where.** `MarcutApp.swift:670-729`, `FirstRunSetupView.swift:181`, `:282`.
- **Do.** File menu with Open (Cmd+O), Redact, Stop, Clear and Retry Failed. One product
  name everywhere a user reads it.

### AP10. Developer wording and a personal LinkedIn profile as the support channel

- **Type** copy. **Size** S. **Priority** P1. **Evidence** VERIFIED. This is
  customer-facing copy, so the owner approves the final wording.
- **Where.** `ContentView.swift:448`, `:1815-1820` (support link), `:1838-1871`
  ("Framework ready", "Ollama offline"), `:2138-2158` ("Awaiting heartbeat", "Chunk
  3/12"), and `ProcessRunner.swift` strings that say to restart the app for a missing
  model.
- **Do.** Plain wording. A support address or the issue tracker, as a clickable link. A
  "Download model" action where the text says restart.

### AP11. Accessibility in the main window

- **Type** accessibility. **Size** M. **Priority** P1. **Evidence** VERIFIED by grep,
  contrast figure estimated.
- **Claim.** No `accessibilityLabel`, value or hint exists in any Swift file outside the
  explorer. Icon-only buttons rely on tooltips. Fonts are fixed point sizes in about 125
  places, and Clear List and Retry Failed are 9 pt. White text on the orange and green
  buttons is roughly 2.2 to 1 against a 4.5 to 1 guideline.
- **Where.** `ContentView.swift:277-303`, `:599-637`, `:753-757`, `:1423-1433`,
  `:1995-2000`, `:2256-2270`, `FirstRunSetupView.swift:157-170`.
- **Do.** Labels on every icon-only control and a value on row status and progress. Text
  styles in place of fixed sizes. Button fills that meet contrast.

### AP12. Importing a settings profile saves half of it before Save

- **Type** bug. **Size** S. **Priority** P2. **Evidence** VERIFIED.
- **Where.** `SettingsView.swift:294`, `:1052-1054`, `:1103-1108`. Metadata settings are
  saved on import, redaction settings wait for Save, and Cancel keeps the first and
  drops the second.
- **Do.** Apply both on Save, or both at once with an alert that says so.

### AP13. Small defects

- **Type** bug. **Size** S each. **Priority** P2. **Evidence** VERIFIED.
- The scrub-complete notification counts every completed row in the list and not this
  run's (`BatchCoordinator.swift:405`).
- Elapsed time shows "60m 00s" at one hour, in three copies of the formatter
  (`ContentView.swift:2022`, `:2057`, `:2120`).

### AP14. Three behaviours to confirm on a signed build

- **Type** bug, SUSPECTED. **Priority** P1 for the first, P2 for the others.
- **Resume pending documents** stores plain paths and no security-scoped bookmarks
  (`PendingBatchJobStore.swift:14-17`, `DocumentRedactionViewModel.swift:816`), so in
  the sandboxed app every resumed row may read "File is not readable". Size M.
- **Environment alert and setup sheet** are requested in the same tick in four places
  (`ContentView.swift:936-941`, `:976-981`, `:1101-1106`, `:1178-1183`). SwiftUI usually
  drops one of two simultaneous presentations. Size S.
- **A DOCX with a dangling relationship to an optional part** (a missing thumbnail)
  fails with `DOC_LOAD_FAILED`. Confirm whether Word opens such a file, and if it does,
  tolerate the missing part. Size S.

---

## EN. Engine and CLI

Paths are under `src/python/marcut/`. Dates, money, accounts, document ids and URLs are
rule-only in every mode, because the system prompt limits the model to NAME, ORG and
LOC. So the rule defects below apply to Rules + AI as well. Every rule change adds its
strings to the CI-gated eval corpus (`tests/pii_eval/`) as positive or counter-example
cases.

### EN1. Rules redact ordinary legal prose

- **Type** accuracy, false positives. **Size** M. **Priority** P0. **Evidence**
  VERIFIED, reproduced through `run_rules`.
- **Reproduced.**
  - "case-sensitive", "file-based" and "deal-related" each become `[DOCID]`.
  - "this Agreement: Licensee shall pay" becomes "this `[DOCID]` shall pay".
  - "the 2023-2024 fiscal year" becomes `[ACCOUNT]`.
  - "Section 4.2.1.3" becomes "Section `[IP]`".
  - "located in the County of Los Angeles" redacts "located in the County" and leaves
    "Los Angeles" visible.
  - "document.docx" and "Company.The" (a missing space after a period) become `[URL]`.
- **Where.** `rules.py:415-426` (DOCID, compiled case-insensitive with no digit
  required), `:366` (ACCOUNT), `:391` (IPv4), `:792-804` (county, where the
  case-insensitive flag makes `[A-Z]` match lowercase), `:384` (bare-domain URL).
- **Do.** Require a digit in a document id and drop the case-insensitive flag from the
  prefix alternatives. Exclude year ranges from ACCOUNT. Skip IPv4 after Section,
  Clause, Article, § or Exhibit. Scope case-insensitivity to the word "county" and
  handle "County of X". Require a known TLD for a bare domain and exclude file
  extensions.
- **Accept.** Each string above is a counter-example in the eval corpus and comes back
  unredacted, with the county case redacting the place name. Per-entity precision and
  recall floors still hold. The pipeline goldens are regenerated only where a false
  positive disappears, and each such diff is reviewed.

### EN2. Rules miss common date and money forms

- **Type** accuracy, under-redaction. **Size** M. **Priority** P0. **Evidence**
  VERIFIED, reproduced.
- **Reproduced.** "Jan. 15, 2025" and "Sept. 30, 2024" return nothing. So do
  "31-Dec-2024" and "12/2024". "500 dollars", "1,000 USD", "5,000 euros", "Rs. 5,000"
  and "₹5,000" return nothing. "$5M" comes back as "$`[MONEY]`".
- **Where.** `rules.py:440-465` (month alternatives are followed by whitespace with no
  optional period), `:328-346` (money), `pipeline.py:292-293` (boundary snapping trims
  the currency symbol).
- **Do.** Allow a period after an abbreviated month. Add day-month-year with a month
  name and ordinal forms. Add number plus currency word and trailing ISO code. Keep the
  leading symbol inside a MONEY span.
- **Accept.** Each string is a positive case in the eval corpus and is redacted in full.

### EN3. Rule-layer gaps that decide Rules Only quality

- **Type** accuracy. **Size** M. **Priority** P2. **Evidence** VERIFIED, reproduced.
- **Claim.** The ORG rule misses names that do not start with a capital letter followed
  by word characters: "3M Company", "7-Eleven, Inc.", "eBay Inc.", "X Corp."
  (`rules.py:492-527`). The signature rule misses "Name: JOHN SMITH", "Mary O'Brien",
  "Jean-Luc Picard" and "John Smith Jr." (`:750-752`). The address rule misses "1600
  Pennsylvania Avenue NW, Washington, DC 20500" and "One Liberty Plaza, New York, NY
  10006" (`:702-712`). An IBAN is half-redacted: "GB82 WEST" stays and the digits become
  `[ACCOUNT]`. The user guide says IBANs are unsupported, and a partial tag looks
  finished.
- **Do.** Widen the three patterns. Add an IBAN rule with the mod-97 check.

### EN4. CLI hides failure reasons and prints tracebacks for ordinary mistakes

- **Type** bug. **Size** S. **Priority** P1. **Evidence** VERIFIED, reproduced.
- **Claim.** A failed redaction prints "Redaction pipeline failed with exit code 2" and
  exits 1. The cause is only in the JSON failure report (`unified_redactor.py:311`,
  `:319`). Three mistakes print a raw traceback: a `--format-schema` file that is not
  JSON (`cli.py:235-237`), `--backend llama_cpp` with no GGUF
  (`unified_redactor.py:218`), and `--debug` with a model path, which builds a log path
  under `/tmp` from the model name (`cli.py:299`).
- **Do.** Carry the pipeline's error code and message to stderr and to the exit status,
  and document the codes in `--help` as `marcut inspect` does. Validate arguments with
  `parser.error`. Put the debug log under `~/.marcut/logs/` with a sanitised name.

### EN5. CLI flag inconsistencies

- **Type** debt. **Size** S. **Priority** P2. **Evidence** VERIFIED.
- **Claim.** `--backend mock` with the default model fails
  (`unified_redactor.py:137`). `--no-qa` is accepted and ignored (`cli.py:202`).
  `marcut redact` and `python unified_redactor.py` disagree on the temperature flag
  name, the chunk defaults and the default mode.
- **Do.** Default the model to mock for the mock backend. Deprecate `--no-qa` with a
  warning. One shared argument definition.

### EN6. Retained review comments are not scanned for PII

- **Type** accuracy, known gap. **Size** M. **Priority** P2. **Evidence** VERIFIED,
  already documented in `docs/METADATA_HARDENING.md` under Known gaps.
- **Claim.** When a user keeps comments (`--no-clean-comments`), their text ships as
  written and the run warns `REVIEW_COMMENTS_NOT_SCANNED` (`docx_pkg/hardening.py:675`).
  Comments are removed by default, so this affects only users who opt to keep them, who
  are also the users most likely to assume the redaction covered them.
- **Do.** Index comment text in `DocumentIndex` as SmartArt was added in P9, or state in
  the app at the moment the setting is turned off that kept comments are not redacted.
  The same decision applies to `w:altChunk` content (`ALTCHUNK_NOT_SCANNED`).

### EN7. Dead modules and a coverage hole

- **Type** debt. **Size** M. **Priority** P3. **Evidence** VERIFIED.
- **Claim.** Five Tkinter modules (`gui.py`, `setup_wizard.py`, `progress_widgets.py`,
  `native_setup.py`, `bootstrapper.py`) are deleted from the app bundle by the release
  scripts and reach only pip installs. `pipeline.py:2688-2720` keeps a deprecated
  wrapper. Three of the seven skipped tests skip because a gitignored sample is absent
  (`tests/test_failure_scenarios.py:180`, `:356`, `:566`), so the regression test for a
  known failing document never runs in CI. One skips because the fixture has no docVars
  (`tests/test_docprops_settings_probes.py:99`).
- **Do.** Remove the modules and the prune rules together, after confirming nothing
  imports them. `CLAUDE.md` lists `gui.py` and `bootstrapper.py` as components, so update
  it in the same change. Commit a synthetic fixture for the failing-document case and
  add docVars to the kitchen-sink fixture.

---

## CI. Continuous integration

### CI1. Close the fork pull-request path and move the Linux gates to GitHub-hosted runners

- **Type** security and infrastructure. **Size** M. **Priority** P0. **Evidence**
  VERIFIED from the workflow files, the GitHub API and the runner pool's own
  documentation on 2026-12-08.
- **Owner decisions, 2026-12-08, in order.** Use the private runner VMs for this repo's
  CI. Then: register them against a private staging repository, not the public one.
  Then: the software will be public, so use the public repository wherever that is the
  better choice. This ticket is the result. The public repository on GitHub-hosted
  runners is the CI of record. The private pool becomes an optional second lane, CI3.
- **Claim, four parts.**
  1. `LegalMarc/marcut` is public. `ci.yml` and `macos-build-verify.yml` trigger on
     `pull_request` and target `[self-hosted, marcut-local]`. Fork pull-request approval
     is set to `first_time_contributors`, so anyone with one merged pull request could
     start a job on that label without approval. PR #34 introduced this and merged
     2026-09-12. `docs/BACKLOG.md` section 5 still records it as open and deferred.
  2. No runner is registered on the repository
     (`gh api repos/LegalMarc/marcut/actions/runners` returns 0). Every self-hosted job
     queues. The nightly end-to-end run has been cancelled every day since at least
     2026-11-30 and today's is queued. The "CI-gated" claims in the docs are not being
     enforced by CI.
  3. A workflow edit cannot protect a self-hosted runner on a public repo. A
     `pull_request` run uses the workflow files from the pull request, so a fork can add
     `runs-on: [self-hosted, <label>]` itself. This is why the runner pool's own rules
     say a local runner is never attached to a public repo, and why the public repo must
     end with no self-hosted label and no registered runner.
  4. The Python gates need nothing a hosted Linux runner lacks. The macOS jobs are CI2.
- **Why hosted runners on the public repo are the gates of record.**
  - A contributor's pull request gets the full suite. A gate that lives only on a
    private staging repository cannot run a fork's pull request at all, so outside
    contributions would be checked by the light jobs alone until the owner mirrored
    them by hand.
  - The result is visible where the code is. A public project's green check has to be
    on the public commit.
  - Standard hosted runners are free for public repositories. Confirm that against the
    current billing page before relying on it.
  - No registration credential to expire, no second remote, no per-job repository
    condition. A self-hosted lane stops silently when its credential lapses.
  - A fork's code runs on GitHub's disposable machine, with no secrets and a read-only
    token. Nothing of the owner's is exposed.
- **Do.**
  1. **Workflows.** Remove `[self-hosted, marcut-local]` from `ci.yml`. Split `smoke`
     into its Python half and its Swift half (the Swift half is CI2). The Python half
     becomes one job on `ubuntu-latest`, on `pull_request` and on `push` to main: the
     full `pytest -q`, the dependency audit, the SBOM check, the link check and the
     settings parity fixture. Use `actions/setup-python` for Python 3.11 and
     `actions/cache` for pip. Keep `permissions: contents: read`. Do not use
     `pull_request_target`.
  2. **Linux portability.** The Python suite has only ever run on macOS. Run `pytest -q`
     once in a Linux Python 3.11 container before the workflow change. Fix what fails,
     or mark what is truly macOS-only with `skipif(sys.platform != "darwin")` and list
     each skip in the pull request. `scripts/release_preflight.sh` runs `swift test`,
     so the Linux job calls the Python gates one by one and not the preflight script.
  3. **Runtime.** Record the suite's wall time on the hosted runner. If it passes
     fifteen minutes, split it across a matrix before it becomes the reason people skip
     CI.
  4. **Stale runs.** Cancel the runs that have been queued since the label lost its
     runner: `gh run list --status queued` then `gh run cancel`.
  5. **Docs.** Correct `docs/BACKLOG.md` section 5. State in `docs/DEVELOPER_GUIDE.md`
     which gates run where.
- **Out of scope.** The fork pull-request approval setting stays as it is. It gates
  self-hosted hardware, and after this ticket there is none.
- **Accept.** No workflow names a self-hosted label. The repository has no registered
  runner. A pull request from a fork runs the full Python suite on a hosted runner with
  no secrets. A push to main runs the same job. No run sits queued for more than an
  hour.
- **Validate.** `grep -rn "self-hosted" .github/` returns nothing.
  `gh api repos/LegalMarc/marcut/actions/runners -q .total_count` returns 0.
  `gh run list --limit 10` shows completed runs, and a finished job's runner name is a
  GitHub-hosted one.
- **Note.** Local `main` is 362 commits ahead of `origin/main`, by the standing no-push
  rule. The first public push is then the first CI run. Step 2 is the rehearsal for the
  Python half. CI3 is the option if a full private rehearsal is wanted first.

### CI2. The macOS jobs have no runner, and the Linux pool cannot run them

- **Type** infrastructure. **Size** M. **Priority** P0. **Evidence** VERIFIED from the
  workflow files. **Depends on** CI1 step 1.
- **Claim.** `macos-build-verify.yml` (Swift tests, the release preflight, a debug DMG,
  `verify_bundle.sh`), `macos-full-e2e.yml` (signing, DMG, an Ollama redaction from the
  mounted and installed app, notarization on tags) and the Swift half of `ci.yml`'s
  `smoke` job all need macOS. The private pool is Linux. The pool's operator decided on
  2026-10-21 that there is no self-hosted macOS runner. So these jobs queue until
  GitHub cancels them, and the Swift suite (398 tests) and the bundle checks are gated
  only by a local run of `scripts/release_preflight.sh`.
- **Where.** `.github/workflows/macos-build-verify.yml:6`, `:11`,
  `macos-full-e2e.yml:6-11`, `ci.yml:59`, `:96-113`.
- **Options.**
  - **O1, recommended.** GitHub-hosted macOS runners on the public repo. Standard
    hosted runners are free for public repositories. Confirm that against the current
    billing page before relying on it. `macos-build-verify.yml` uses no secrets and
    builds an unsigned debug DMG, so it is safe on `pull_request`. Replace the Homebrew
    `python3.11` venv step with `actions/setup-python`. Check that the hosted image's
    Xcode satisfies `Package.swift` and the deployment target.
  - **O2.** Make both workflows `workflow_dispatch` only, and state in the developer
    guide that the macOS gate is the local preflight plus `build_devid_release.sh`. No
    check then sits pending forever, and no macOS CI exists.
- **Do.** Under O1: move `macos-build-verify.yml` and the Swift half of `smoke`
  (compile and SwiftFormat lint) to a hosted macOS label. Move `macos-full-e2e.yml` to
  the same label, keep it on tags and `workflow_dispatch`, and keep the nightly schedule
  only if the job fits the hosted runner's memory with `llama3.2:1b`. The signing and
  notarization secrets stay limited to tag events, which fork pull requests cannot
  trigger. If the private lane of CI3 is built, these jobs gain its repository
  condition, so a push to the staging repository starts no billed macOS minutes.
- **Accept.** No workflow names `marcut-local`. A macOS job has completed, green or
  red, on the current main. The nightly run is no longer cancelled. The docs' "CI-gated"
  statements name the job that enforces each one.
- **Validate.** `grep -rn "marcut-local" .github/` returns nothing after the change.
  `gh run list --workflow "macOS Build + Verify" --limit 3` shows completed runs.

### CI3. Optional private lane: a staging repository on the private runner pool

- **Type** infrastructure. **Size** M. **Priority** P2. **Evidence** VERIFIED from the
  runner pool's own documentation on 2026-12-08. **Depends on** CI1 and CI2.
- **Claim.** The owner has private runner VMs and asked for them to be used. They are
  Linux x64: ephemeral rootless containers, one job per instance, wiped between jobs,
  with LAN destinations dropped at the host firewall. The pool's rules forbid attaching
  them to a public repository, and CI1 explains why no workflow edit changes that. A
  private staging repository that receives the same history can carry them safely. It
  is not needed for publication, because CI1 and CI2 gate the public repo on hosted
  runners.
- **What the lane is for.**
  - A full Python run on work that must not be public yet. For a redaction tool that
    means an embargoed security fix.
  - A private rehearsal of the 362 unpushed commits before the first public push.
  - Jobs that outgrow a hosted runner's time or memory.
  If none of these is wanted, close this ticket and the operator issue with it.
- **Design.**
  - **Two remotes, one history.** `<staging>` is private, under the same account, with
    Actions enabled and no signing or notarization secrets. Its name is in the operator
    issue.
  - **The security control is the registration scope.** A repo-scoped runner serves one
    repository. None is registered against the public repo, so a fork pull request there
    can name any label and still reach nothing. A private repository can be forked only
    by its collaborators, so `<staging>` receives no outside pull requests.
  - **A repository condition on every job.** The workflow files are identical in both
    repositories. The hosted jobs of CI1 and CI2 gain
    `if: github.repository == 'LegalMarc/marcut'`, so a push to `<staging>` starts no
    billed hosted minutes. Hosted macOS minutes on a private repository are billed at a
    multiple. The pool job carries `if: github.repository != 'LegalMarc/marcut'`. This
    is housekeeping and not a control. The condition names only the public repo, so the
    staging name stays out of the public workflow files. A public fork that enables
    Actions would see the pool job queue with no runner. If that matters, also require
    a private repository in the pool job's condition, after checking that the field
    exists under the `schedule` event.
- **Do.**
  1. **Staging repository.** Create `<staging>` as a private repository and add it as a
     second remote. Enable Actions. Copy no secrets. Each push to either remote still
     needs the owner's explicit instruction, under the standing no-push rule.
  2. **Workflows.** Add a pool workflow with `runs-on: [self-hosted, marcut]`,
     triggered by `push`, a nightly schedule and `workflow_dispatch`. It runs the same
     Python job as CI1. Add the repository conditions from the design. Hardcode the
     label. Do not route it through a repository variable with a hosted fallback,
     because an unset variable would send the job to hosted capacity with a green check.
  3. **Unblock the runners.** The steps below are the consumer's half. The pool
     operator's half (pool definition, labels, instance placement, the registration
     credential) is filed in the private runner-provisioning repository, which is where
     that change lives. `<staging>` must exist before the operator starts, because the
     credential is validated against it.
     - Pool label: `marcut`. Repo-scoped registration against `<staging>`, never the
       shared organisation pool, which a personal-account repository cannot use.
     - One instance on each runner VM, so the loss of one host reduces parallelism and
       does not stop the lane.
     - The job must fit the pool's rules: one job per instance and nothing persisted on
       the runner, no `container:` jobs and no `docker://` actions, `services:` only
       through the sibling pattern, and no destination on the LAN.
     - Peak memory must stay under the instance ceiling of 8 GiB. Measure the suite once.
     - Confirm with `gh api repos/<staging>/actions/runners` (two runners online
       carrying `marcut`), then check `runner_name` on a finished job. A pool job
       reports a `vm-marcut-*` name and a `*-generic` kernel. A hosted job reports
       `*-azure`.
  4. **Docs.** Add the private lane to `docs/DEVELOPER_GUIDE.md`, and say that the
     public repo's hosted jobs remain the gates of record.
- **Accept.** The public repo still has no registered runner. A push to `<staging>`
  runs the full Python suite on a `vm-marcut-*` runner and starts no hosted job. On the
  public repo the pool job shows as skipped. No run sits queued for more than an hour
  in either repository.
- **Validate.** `gh api repos/LegalMarc/marcut/actions/runners -q .total_count` returns
  0. `gh api repos/<staging>/actions/runners -q .total_count` returns 2.
  `gh run list --repo <staging> --limit 10`.

---

## DC. Docs and housekeeping

### DC1. The user guide's examples do not run, and it names controls the app does not have

- **Type** docs. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- **Where.** `docs/USER_GUIDE.md:65`, `:96`, `:111` and `docs/README.md:47`, `:61` use
  sample files that do not exist, one with unquoted spaces. `sample-files/` is gitignored
  with no tracked files. `USER_GUIDE.md:16-17` and `assets/help.md:339` name buttons
  "Edit Excluded Terms..." and "Edit System Prompt" while the app says "Customize…" and
  "Customize Prompt…". `USER_GUIDE.md:18` is an internal design note.
- **Do.** Ship one small synthetic sample under a tracked path and quote it. Align the
  labels. Delete the note.

### DC2. Backlog, agent notes and design docs state things the tree contradicts

- **Type** docs. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- `docs/BACKLOG.md` section 5 calls PR #34 open and deferred. It merged (see CI1).
  Section 2 says progress consolidation is "now tracked as #96". It closed 2026-09-12.
- `CLAUDE.md` gives test counts "at the 0.5.99 release" under a 0.6.0 heading, and calls
  `setup.py` a py2app configuration when it is a two-line stub.
- `docs/METADATA_HARDENING.md` Known gaps says nothing compares two documents. Lineage
  shipped 2026-09-22.
- `docs/design/metadata_explorer_native.md` Open follow-ups: "Session excerpts" is done
  on the Python side (PV3), the stale docstring at `inventory.py:10` is fixed, and
  "Forensic-finding codes" may be done, since `inventory.py` now passes forensic
  findings. Validate and strike.
- `docs/design/metadata_inventory_v2.md` S4 and S5 deviations still say `export_path`
  and `samples[]` are never populated.
- `docs/design/multi_model_orchestration.md` and
  `incremental_track_changes_redaction.md` cite streaming progress as deferred work. It
  shipped.
- The docs-sync audit reports one finding that predates this sweep:
  `tools/docs_guard.py` differs from the canonical `scripts/docs_guard.py` in the
  docs-sync skill (`F-GUARD-STALE`). Refresh the copy.

### DC3. GitHub tracker hygiene before publicity

- **Type** housekeeping. **Size** S. **Priority** P1. **Evidence** VERIFIED.
- Issue #111 is open and its work shipped. Close it.
- Issue #81 "AFK run log" is an agent journal in a public tracker. Close or move it.
- PR #113 has been idle since 2026-10-12. Merge or close it.
- These are outward-facing actions on a public repository, so the owner decides each.

---

## DS. Already-designed pending work

A review of every designed and unbuilt item against the current tree, so the backlog
says what is still true. None is recommended for the publication release.

| Item | Design doc | Disposition | Reason |
|---|---|---|---|
| DS1 Interactive redaction | `interactive_redaction_mode.md` | Keep. Steps 1 and 2 (an ambiguities sidecar, then a read-only section in the HTML report) are smaller than written. P2. | Rationale reporting and suppressed spans shipped since, and both feed it. The reviewer screen still needs a request and response bridge that does not exist. |
| DS2 Cross-document entity linking | `local_rag_cross_document.md` | Keep deferred. | Batch lineage shipped and persists nothing. The entity graph still needs the retention sign-off the doc asks for. |
| DS3 WebAssembly build | `wasm_browser_deployment.md` | Close as not pursued. | The doc recommends against it. The case is stronger now: `rules.py` depends on the `regex` module's atomic groups, and EN1 to EN3 show what rules-only output looks like. |
| DS4 Multi-model escalation | `multi_model_orchestration.md` | Keep, unblock after ML1 and ML3. P2. | The doc demands a benchmark first. ML1 builds the tool for it. Update the stale streaming premise (DC2). |
| DS5 Incremental redaction | `incremental_track_changes_redaction.md` | Keep deferred. | The under-redaction risk is unchanged. Streaming progress shipped, which narrows the speed gap it was meant to close. |
| DS6 Lineage v2 | `docs/BACKLOG.md` section 4, Q-E8 | Keep. P2. | Stock-id allowlists before `list_nsid`, `list_tmpl` and theme ids take part, and `marcut inspect --batch`. PV8 consumes lineage and should land first. |
| DS7 EXIF capture timeline kind | `metadata_explorer_native.md` | Keep. P3. Fold into MX9. | The timeline work touches the same code. |
| DS8 Record picker inside one window | `metadata_explorer_native.md` | Keep. P3. | MX7 fixes the confusion it would otherwise cause. |
| DS9 Legacy settings groups rendered from the registry | `metadata_explorer_native.md` | Keep. P3. | Mechanical, nobody has needed it. |
| DS10 Self-hosted runner | `docs/BACKLOG.md` section 5 | Superseded by CI1, CI2 and CI3. | It merged, and it is now a defect. |

