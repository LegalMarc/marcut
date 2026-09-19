# ADR 0001: One probe registry for metadata inspection and scrubbing

## Status

Accepted

## Context

Marcut's metadata layer carried three parallel inventories of what a DOCX
can leak, each maintained by hand:

- `pipeline._read_metadata_values` plus the group table in
  `_build_scrub_report` -- what the report displays.
- `docx_pkg/hardening.py` -- what the object-graph scrub removes.
- `docx_pkg/zip_postprocess.py` -- what the raw-ZIP pass removes.

Nothing tied them together, and they had drifted. Every one of the 71
`MetadataCleaningSettings` fields at the time (now 74 -- P3 added
`replace_unparseable_media`) is in fact read by some scrub code
somewhere -- "settings with no scrub code anywhere" overstated the gap
(F15 correction). What actually drifted was narrower and more insidious: a
handful of specific docProps fields the report's group table displayed --
`dc:rights` and the other Dublin Core extras, `HeadingPairs`/
`TitlesOfParts`, `HLinks`, `attachedTemplate`, `documentProtection` -- were
attributed to a setting whose real scrub code never touched them. Those
rows could only ever report "unchanged" no matter what the user toggled --
a silent lie in a forensic report, just a misattribution rather than an
absence. Adding a setting meant remembering four places (field, preset, CLI
pair, report row) and two scrub paths, with no test that noticed when one
was missed or wired to the wrong code.

The 2026-09-10 plan (`docs/plans/2026-09-10-metadata-inventory-v2.md`) adds
22 settings, a typed inventory contract and a native explorer on top of this
layer. Doing that on three drifting lists would multiply the drift.

## Decision

One **probe** owns each metadata surface, for both directions: `inspect`
reports what is there, and `plan`/`apply` (or a recorded delegate) performs
the scrub. `REGISTRY` in `docx_pkg/probes/registry.py` is the single list,
and `assert_parity()` -- run by `tests/test_probe_registry.py` -- fails the
build when:

1. a `MetadataCleaningSettings` field has no probe;
2. a probe names a setting but has neither scrub code nor a delegate that
   exists;
3. a `glossary_key` is missing from `report_html._FIELD_GLOSSARY`;
4. a probe id is duplicated or names a setting that is not a real field;
5. a delegate points at a probe that no longer exists.

Three transitional maps record the code that has not moved yet:
`OBJECT_GRAPH_DELEGATES` (probe id -> `MetadataHardener` method),
`LEGACY_ZIP_SETTINGS` (the settings `LegacyZipProbe` still implements as one
wrapped block), and `EXTERNAL_DELEGATES` (probe id -> a dotted path to an
importable callable elsewhere in the codebase, e.g. `story.track_changes` ->
`docx_revisions.accept_revisions_in_docx_bytes`, and P2's
`container.zip_entry_metadata` -> `opc/finalize.py`'s `normalize_container`,
which must run outside the per-entry ZIP stream on every save). All three
are expected to shrink with each phase and must never grow; they are
visible in the registry rather than implicit in the code, which is the
point.

The probe vocabulary re-exports its enums from `inventory_schema.py` instead
of redefining them, so a probe's severity or category cannot diverge from
what the JSON contract accepts.

## Consequences

Easier:

- Adding a metadata surface is one probe, and the parity test says
  immediately if it is half-wired.
- The report can no longer claim "unchanged" for a surface nothing scrubs:
  either a probe has scrub code, or the parity test fails.
- The inventory and the scrub are computed from the same registry, so the
  explorer's "what remains" list is derived, not maintained.
- The transitional debt is measurable: three maps, all shrinking, all in one
  file.

Harder:

- A restructure of `rewrite_docx_zip` had to be proven output-neutral rather
  than merely reviewed. `LegacyZipProbe` wraps the old chain verbatim and
  the committed golden snapshots gate it.
- Probes must not read media in their plan phase, or the peak-RSS bound in
  `tests/test_large_docx_performance.py` breaks. That constraint is now a
  documented rule rather than an accident of the old code's shape.
- Two dispatch mechanisms coexist until the delegates are gone: the registry
  for stream-scope probes and `MetadataHardener` for object-graph surfaces.
  That is deliberate and temporary, but it is real complexity in the
  meantime.

## Date

2026-09-19
