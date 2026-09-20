# ADR 0002: Restore or normalize the output container, and validate it

## Status

Accepted

## Context

Every Marcut output is written by `python-docx`, which stamps
`datetime.now()` on every ZIP entry and leaves CPython's `create_system`
(3 = Unix) in the central directory. A redacted document therefore carried
the minute the redaction ran and the operator's OS family, in a field no
reviewer looks at and no scrub setting touched -- gap F1 of
`docs/plans/2026-09-10-metadata-inventory-v2.md`. The raw-ZIP rewrite made
it worse in one direction and better in none: it reuses the *input's*
`ZipInfo` for entries it does not change, so an output could carry a mix of
the input's timestamps and the redaction's.

The same layer has the opposite problem on the way out. Marcut removes
parts, relationships and elements; each removal can leave a package that
unzips cleanly and opens to Word's repair prompt -- a relationship whose
target is gone, an `r:id` whose relationship is gone, an `Override` for a
part that no longer exists (F2). Nothing checked, and the matrix harness
had its own drifting re-implementation of a subset of those checks.

## Decision

### One of two finalizers runs after every save

`DocxMap._finalize_container()` runs at the end of `save()`, after
`_postprocess_zip()`, unconditionally -- including a bare `save()` with no
settings and the `none` preset, neither of which enters the ZIP rewrite at
all. It does one of two things:

- **`normalize_container`** when the new `normalize_container` setting is on
  (maximum and balanced; off under `none`). The package is rewritten into
  one canonical shape.
- **`restore_entry_metadata`** otherwise. Each surviving entry gets back the
  `date_time`/`create_system`/`external_attr` of the same part in the input,
  snapshotted from the input's central directory at `DocxMap.load()`. An
  entry with no counterpart in the input gets the canonical defaults.

Either way the redaction wall clock never reaches the file. "Off" means
"look like the input", not "leak the clock".

### The canonical shape

Fixed entry order: `[Content_Types].xml`, `_rels/.rels`, `docProps/*`,
`word/_rels/document.xml.rels`, `word/document.xml`, the fixed `word/`
family (styles, settings, fontTable, numbering, notes, the comments
family, ...), the rest of `word/`, then everything else -- natural-sorted
within each group, with every part except the main document immediately
followed by its own `.rels`. `date_time` 1980-01-01, `create_system` 0,
create/extract version 20, `external_attr` 0, no ZIP extra field, no entry
comment, no archive comment. DEFLATE for text, STORED for already-compressed
media (`.jpg/.jpeg/.png/.gif/.webp/.wdp`). `[trash]/**`, `__MACOSX/**` and
directory entries are dropped; a duplicated entry name collapses to its last
occurrence; a part whose ZIP spelling differs only in case from the spelling
its own relationship or `Override` uses is renamed to the referenced
spelling. `[Content_Types].xml` has its `Default` entries sorted and pruned
to extensions still present (`rels` and `xml` always kept, since a package
missing either is invalid whatever its parts use) and its `Override` entries
sorted. Every XML part is re-serialized through `lxml` behind Word's
declaration.

**The goal is "every Marcut output looks identical", not "Marcut imitates
Word".** Byte-identical output for identical input is the testable property,
and it is the one that makes a diff of two redactions mean something. An
attempt to reproduce Word's own byte layout would be unverifiable, would
change with every Office release, and would buy nothing.

Re-serializing XML is what makes that property hold at all: the parts
Marcut edits come back through `lxml` already, so leaving the untouched
parts in their producer's serialization would make a package's bytes depend
on which settings happened to be on. One serializer for every XML part
removes that coupling. A part that does not parse is left exactly as it is
-- a normalizer that mangles what it cannot read is worse than one that
leaves a quirk in place.

`restore_entry_metadata` deliberately does **not** reorder, recompress or
re-serialize. Restore mode's contract is "the input's container, with our
content"; touching anything else would make "off" a second normalization
under another name.

### Validation is fail-closed against a baseline

`opc/validate.py::validate_package()` reports errors (Word would refuse or
repair: missing content types, a dangling relationship target or `r:id`, a
missing body, malformed XML, ...) and warnings (suspicious but openable: a
duplicate ZIP entry, an `Override` for a missing part, an unbalanced
bookmark, a `sectPr` that is not last, ...).

The pipeline validates the **input** for a baseline and the **output after
its last write** -- after the post-save accept-revisions rewrite in
`run_redaction`, after `save()` in `scrub_metadata_only`. Only an error the
input did not already have fails the run: `run_redaction` raises
`RedactionError(error_code="OUTPUT_PACKAGE_INVALID")`, which the existing
transactional-write handler turns into "temp artifacts discarded, the user's
file untouched", and `scrub_metadata_only` returns failure. Pre-existing
errors and every warning are reported in `inventory.integrity` with
`preexisting` flags, never fatal -- a document that arrives damaged must
still be redactable (R5). `MARCUT_PACKAGE_VALIDATION=warn` downgrades new
errors to a warning for debugging a document the validator is wrong about.

Baseline identity is `(code, part)`, deliberately excluding the issue's
detail text: a pre-existing dangling `r:id` whose message shifts because a
different `rId` survived the scrub is the same pre-existing problem, and
calling it new would fail runs over already-damaged inputs.

## Consequences

Easier:

- Two redactions of the same input with the same settings are byte-identical,
  so a diff of two outputs shows content changes and nothing else. (The ZIP
  layer alone was not sufficient for this: `RevisionWriter` stamped
  `datetime.now()` on every `w:ins`/`w:del` it wrote regardless of
  `normalize_container`, which the P2 review caught as F1 --
  `docs/design/metadata_inventory_v2.md` -- and fixed by threading the same
  canonical-vs-real decision into `RevisionWriter` itself. Pinned by
  `tests/test_container_normalization.py::TestRunRedactionOutput::test_two_redactions_are_byte_identical`.)
- The redaction time is not in the document, on any path.
- A scrub that breaks a package fails loudly instead of shipping a file that
  prompts Word to repair it.
- The matrix harness and the pipeline agree about what "valid" means,
  because they call the same function.

Harder:

- Every save now rewrites the ZIP once more. Both finalizers stream one
  entry at a time and the peak-RSS bound in
  `tests/test_large_docx_performance.py` was extended to cover them, but it
  is a second full pass over the archive.
- `external_attr` cannot be zero on the way in: `ZipFile._open_to_write`
  substitutes `0o600 << 16` for a zero value. It is zeroed afterwards on the
  same `ZipInfo` objects, which is where the central directory reads it
  from -- correct, but a stdlib detail a reader has to be told about.
- Normalization runs *outside* `rewrite_docx_zip`, so the P1 byte-identity
  differential gate (`tests/test_zip_rewrite_differential.py`) is untouched
  by it. That is deliberate and must stay true: putting normalization inside
  the rewrite would make that gate compare a canonical package against a
  non-canonical one for every combination it tests.
  `TestSaveHardeningOrderDependency` is likewise unaffected -- `save()`'s
  gating of `_rewrite_docx_zip` on `_metadata_settings` is unchanged; the
  finalizer is simply a separate, always-run step after it.
- Validation is a third full parse of the package on the redaction path
  (input baseline + output), on top of the scrub's own passes.

## Date

2026-09-19
