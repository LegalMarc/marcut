# Metadata inventory v2

Status: **Phase P1 implemented.** The OPC package layer (`docx_pkg/opc/`),
the frozen v2 contract (`inventory_schema.py`), the probe registry
(`docx_pkg/probes/`) with a spec for all 71 `MetadataCleaningSettings`
fields, the plan/stream restructure of `rewrite_docx_zip()`, the inventory
builder (`docx_pkg/inventory.py`), the `marcut inspect` subcommand, the B1
ink-relationship fix and the F16 docProps warnings are landed. Phases S1,
P2-P9 and S2-S7 remain (see the plan,
`docs/plans/2026-09-10-metadata-inventory-v2.md`, for the phasing table).

Full design, gap analysis and phasing: `docs/plans/2026-09-10-metadata-inventory-v2.md`.
This document is the condensed contract a reader needs to work on the code.

## Why

Three parallel inventories had been drifting: what the report shows
(`pipeline._read_metadata_values`), what the object-graph scrub does
(`docx_pkg/hardening.py`), and what the raw-ZIP scrub does
(`docx_pkg/zip_postprocess.py`). Ten report rows mapped to settings with no
scrub code at all, so they could only ever read "unchanged". The fix is
structural: one probe per metadata surface, owning both directions, with a
parity test that fails when a setting loses its probe or a delegate goes
stale.

## Architecture

### OPC layer -- `src/python/marcut/docx_pkg/opc/`

| Module | Owns |
|---|---|
| `names.py` | Part-name normalization, case-insensitive equivalence, relationship-target resolution (`zip_postprocess` imports these rather than defining its own) |
| `reltypes.py` | Relationship-type predicates matched on the URI's last path segment (the B1 fix) |
| `refs.py` | `iter_r_references(root)` over `r:id r:embed r:link r:pict r:href r:dm r:lo r:qs r:cs` |
| `package.py` | `OpcPackage` (parts, content types, `RelGraph`, `story_parts()`, `nested_candidates()`, `PartKind`), lazy `OpcPart` with a bounded XML cache |
| `diff.py` | `diff_packages(pre, post) -> {added, removed, changed}` |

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
`media`) plus the transitional `LegacyZipProbe`.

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
which are present and empty so the shape is stable from the start.

`report_schema.ScrubReport` gains `inventory_version: Optional[int]` and
`inventory: Optional[MetadataInventory]`. Reports written without them --
every report before this feature -- keep validating unchanged.

## Environment variables

| Variable | Default | Effect |
|---|---|---|
| `MARCUT_INVENTORY_V2` | unset | `1` emits the `inventory` key into reports. `inventory_version` is stamped either way. `marcut inspect` sets it for the caller. |
| `MARCUT_INVENTORY_MAX_OBSERVATIONS` | 5000 | Observation cap; truncation sets `observations_truncated` and warns |
| `MARCUT_INVENTORY_MAX_SAMPLES` | 20 | Per-observation sample cap |
| `MARCUT_INVENTORY_MAX_RESIDUALS` | 500 | Residual cap (P7) |
| `MARCUT_INVENTORY_MAX_TIMELINE` | 2000 | Timeline-event cap |
| `MARCUT_INVENTORY_MAX_PARTS` | 2000 | Package part-list cap |
| `MARCUT_INVENTORY_MAX_EXCERPT_CHARS` | 2000 | Text-excerpt cap |
| `MARCUT_INVENTORY_MAX_BYTES` | 4 MiB | Total budget. Drop order: per-part `zip` metadata, then samples, then observations below `medium` |
| `MARCUT_METADATA_REPORT_MAX_STRING_CHARS` | 20000 | Shared with the legacy report budget |
| `MARCUT_METADATA_REPORT_MAX_LIST_ITEMS` | 200 | Shared with the legacy report budget |

Every truncation emits a warning, so a short inventory is never silently
short.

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

## Verification

```bash
PYTHONPATH=src/python python3 -m pytest -q
```

Suites added in P1: `tests/test_opc_package.py`,
`tests/test_inventory_schema.py`, `tests/test_probe_registry.py`,
`tests/test_inventory_build.py`, `tests/test_cli_inspect.py`,
`tests/test_settings_swift_parity.py`, `tests/test_zip_ink_relationship.py`,
`tests/test_hardening_warnings.py`. The golden harness
(`tests/test_docx_io_golden.py`) and the peak-RSS bound
(`tests/test_large_docx_performance.py`) are the two gates that prove the
rewrite restructure changed no output and no memory profile.
