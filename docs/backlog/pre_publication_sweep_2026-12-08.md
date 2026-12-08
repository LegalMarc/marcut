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

