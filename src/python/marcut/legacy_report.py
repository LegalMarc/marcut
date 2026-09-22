"""The legacy report's six groups, derived from the v2 inventory (P8).

Before P8 the scrub report's ``groups`` table came from
``pipeline._read_metadata_values``: a second, hand-maintained inventory of
the same surfaces the probe registry already owns, wired to a hardcoded
table of eighty-eight ``(field, setting, before_key)`` rows. Ten of those
rows named a setting with no scrub code behind it, so they could only ever
read "unchanged", and every new surface had to be added in two places or
silently vanish from the report.

This module is the adapter that replaced it. One probe pass produces the
inventory; the six legacy group names, the row shape
(``{field, before, after, status}``) and the ``summary`` totals are all
derived from its observations, so ``report_html`` and every consumer of
the on-disk report keep working unchanged while there is exactly one
inventory underneath.

A row's ``field`` is its probe's ``ProbeSpec.glossary_key``, which is the
name ``report_html._FIELD_GLOSSARY`` is keyed on and which
``registry.assert_parity()`` already requires to exist. Rows appear only
for surfaces the document actually has: the legacy table emitted a row for
every field whether or not the document carried it, which is where most of
its "unchanged" noise came from.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

__all__ = [
    "LEGACY_GROUP_BY_GLOSSARY_KEY",
    "LEGACY_GROUP_ORDER",
    "forensic_inputs_from_inventory",
    "legacy_groups_from_inventory",
    "legacy_summary_totals",
]

#: The six group names, in the order the HTML report renders them.
LEGACY_GROUP_ORDER = (
    "App Properties",
    "Core Properties",
    "Custom Properties",
    "Document Structure",
    "Embedded Content",
    "Advanced Hardening",
)

#: ``ProbeSpec.glossary_key`` -> legacy group, in row order within each
#: group. Insertion order *is* the display order, so this one dict decides
#: both which group a surface lands in and where in it.
#:
#: Every glossary key in the registry must appear here or the surface would
#: silently drop out of the HTML report; ``tests/test_legacy_groups.py``
#: fails the build if one does.
LEGACY_GROUP_BY_GLOSSARY_KEY: Dict[str, str] = {
    # -- App Properties
    'Company': 'App Properties',
    'Manager': 'App Properties',
    'Total Editing Time': 'App Properties',
    'Application': 'App Properties',
    'App Version': 'App Properties',
    'Template': 'App Properties',
    'Hyperlink Base': 'App Properties',
    'Document Statistics': 'App Properties',
    'Document Security': 'App Properties',
    'Thumbnail Settings': 'App Properties',
    'Shared Document Flag': 'App Properties',
    'Links Up-to-Date Flag': 'App Properties',
    'Hyperlinks Changed Flag': 'App Properties',
    # -- Core Properties
    'Author': 'Core Properties',
    'Last Modified By': 'Core Properties',
    'Title': 'Core Properties',
    'Subject': 'Core Properties',
    'Keywords': 'Core Properties',
    'Comments': 'Core Properties',
    'Category': 'Core Properties',
    'Content Status': 'Core Properties',
    'Created Date': 'Core Properties',
    'Modified Date': 'Core Properties',
    'Last Printed': 'Core Properties',
    'Revision Number': 'Core Properties',
    'Identifier': 'Core Properties',
    'Language': 'Core Properties',
    'Version': 'Core Properties',
    'Extended Dublin Core': 'Core Properties',
    # -- Custom Properties
    'Custom Properties & Custom XML': 'Custom Properties',
    'Sensitivity Labels': 'Custom Properties',
    # -- Document Structure
    'Visible Review Comments': 'Document Structure',
    'Hidden/Resolved Review Comments': 'Document Structure',
    'Track Changes': 'Document Structure',
    'RSIDs': 'Document Structure',
    'Document GUID': 'Document Structure',
    'Spell/Grammar State': 'Document Structure',
    'Document Variables': 'Document Structure',
    'Mail Merge Data': 'Document Structure',
    'Data Bindings': 'Document Structure',
    'Document Versions': 'Document Structure',
    'Ink Annotations': 'Document Structure',
    'Hidden Text': 'Document Structure',
    'Invisible Objects': 'Document Structure',
    'Headers & Footers': 'Document Structure',
    'Watermarks': 'Document Structure',
    'Editor State': 'Document Structure',
    'Automatic Bookmarks': 'Document Structure',
    'Identity Field Codes': 'Document Structure',
    'Field Result Caches': 'Document Structure',
    'Editor Permissions': 'Document Structure',
    'Paragraph Identifiers': 'Document Structure',
    'Paste Provenance': 'Document Structure',
    'People & Presence': 'Document Structure',
    'Revision Authors': 'Document Structure',
    # -- Embedded Content
    'Thumbnail Image': 'Embedded Content',
    'Hyperlink URLs': 'Embedded Content',
    'Alt Text on Images': 'Embedded Content',
    'OLE Objects': 'Embedded Content',
    'VBA Macros': 'Embedded Content',
    'Digital Signatures': 'Embedded Content',
    'Printer Settings': 'Embedded Content',
    'Embedded Fonts': 'Embedded Content',
    'Glossary/AutoText': 'Embedded Content',
    'Fast Save Data': 'Embedded Content',
    'Original Image Filenames': 'Embedded Content',
    'Imported Content (altChunk)': 'Embedded Content',
    'Package Encryption': 'Embedded Content',
    'Sub-document Links': 'Embedded Content',
    'Office Add-ins': 'Embedded Content',
    # -- Advanced Hardening
    'External Link Paths': 'Advanced Hardening',
    'Image EXIF Data': 'Advanced Hardening',
    'Custom Style Names': 'Advanced Hardening',
    'Chart Labels': 'Advanced Hardening',
    'Form Field Defaults': 'Advanced Hardening',
    'Language Settings': 'Advanced Hardening',
    'ActiveX Controls': 'Advanced Hardening',
    'Nuclear Option: Custom XML Parts': 'Advanced Hardening',
    'Nuclear Option: Non-Standard XML Namespaces': 'Advanced Hardening',
    'Nuclear Option: Microsoft Extension Namespaces': 'Advanced Hardening',
    'Nuclear Option: Unknown Relationships': 'Advanced Hardening',
    'Nuclear Option: Orphaned Package Parts': 'Advanced Hardening',
    'Nuclear Option: Alternate Content Blocks': 'Advanced Hardening',
    'Container Normalization': 'Advanced Hardening',
    'Style Fingerprint': 'Advanced Hardening',
    'Font Fingerprint': 'Advanced Hardening',
    'Theme Identity': 'Advanced Hardening',
    'Numbering Identifiers': 'Advanced Hardening',
    'Chart Source Data': 'Advanced Hardening',
}


#: Actions that mean the surface actually moved between input and output.
_CHANGED_ACTIONS = frozenset({"removed", "replaced", "anonymized", "introduced"})

#: An action that says the surface is not in the document at all earns no
#: row: the legacy table's "unchanged" row for a field the document never
#: had was noise, not information.
_NO_ROW_ACTIONS = frozenset({"not_present"})

#: Status precedence when several observations share one glossary key --
#: several parts, or two probes covering one surface. The strongest thing
#: that happened to the surface is what the row reports.
_STATUS_PRECEDENCE = ("cleaned", "observed", "unchanged", "preserved")


def _action_value(action: Any) -> str:
    return str(getattr(action, "value", action) or "")


def _row_status(action: Any, setting_enabled: Optional[bool]) -> str:
    """The legacy four-state status, from one observation.

    Same truth table the hardcoded loop applied, with the action standing
    in for the before/after comparison it used to make by hand: a setting
    that was on and moved the surface is ``cleaned`` and otherwise
    ``unchanged``; a setting that was off (or a report-only surface with no
    setting at all) is ``preserved``, or ``observed`` if the surface moved
    anyway -- which is what a scrub attributed to some *other* setting
    looks like from this row.
    """
    changed = _action_value(action) in _CHANGED_ACTIONS
    if setting_enabled:
        return "cleaned" if changed else "unchanged"
    return "observed" if changed else "preserved"


def _merge_status(current: Optional[str], incoming: str) -> str:
    if current is None:
        return incoming
    return min(
        (current, incoming),
        key=lambda status: _STATUS_PRECEDENCE.index(status),
    )


def legacy_groups_from_inventory(
    inventory: Any,
    *,
    serialize: Optional[Callable[[Any, str], Any]] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """The six legacy groups, derived from ``inventory.observations``.

    ``serialize`` is the report's own value serializer (the one that
    applies ``MARCUT_METADATA_REPORT_MAX_*``); it is called as
    ``serialize(value, path)`` and defaults to passing the value through.
    The inventory has already bounded sample counts and excerpt lengths,
    so this is a second belt on values a probe reported in full.
    """
    if serialize is None:
        def serialize(value, path):  # noqa: ARG001 - signature parity
            return value

    rows: Dict[str, Dict[str, Any]] = {}
    for observation in getattr(inventory, "observations", None) or []:
        key = getattr(observation, "glossary_key", None)
        if not key:
            # A report-only or aggregate probe with no glossary entry
            # (story.smartart_text, container.external.*, the legacy ZIP
            # chain). It has no legacy row and never had one; the
            # inventory is where it is reported.
            continue
        group = LEGACY_GROUP_BY_GLOSSARY_KEY.get(key)
        if group is None:
            continue
        if _action_value(observation.action) in _NO_ROW_ACTIONS:
            continue
        status = _row_status(observation.action, observation.setting_enabled)
        row = rows.get(key)
        if row is None:
            rows[key] = {
                "group": group,
                "field": key,
                "before": [observation.before],
                "after": [observation.after],
                "status": status,
            }
            continue
        row["before"].append(observation.before)
        row["after"].append(observation.after)
        row["status"] = _merge_status(row["status"], status)

    groups: Dict[str, List[Dict[str, Any]]] = {name: [] for name in LEGACY_GROUP_ORDER}
    for key, group in LEGACY_GROUP_BY_GLOSSARY_KEY.items():
        row = rows.get(key)
        if row is None:
            continue
        before = row["before"][0] if len(row["before"]) == 1 else row["before"]
        after = row["after"][0] if len(row["after"]) == 1 else row["after"]
        groups[group].append({
            "field": key,
            "before": serialize(before, f"{group}.{key}.before"),
            "after": serialize(after, f"{group}.{key}.after"),
            "status": row["status"],
        })
    return groups


def legacy_summary_totals(
    groups: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, int]:
    """``total_cleaned``/``total_preserved``/``total_unchanged`` over the rows.

    ``observed`` counts as preserved, exactly as the hardcoded loop counted
    it: both mean "this setting was off".
    """
    totals = {"total_cleaned": 0, "total_preserved": 0, "total_unchanged": 0}
    for rows in groups.values():
        for row in rows:
            status = row.get("status")
            if status == "cleaned":
                totals["total_cleaned"] += 1
            elif status == "unchanged":
                totals["total_unchanged"] += 1
            else:
                totals["total_preserved"] += 1
    return totals


# -- forensic heuristics -----------------------------------------------------

#: The docProps values the pipeline's own forensic heuristics read, by the
#: probe that owns each one. The heuristics predate the registry and were
#: written against ``_read_metadata_values``'s flat dict; this rebuilds
#: exactly the keys they ask for, from the inventory instead.
_HEURISTIC_SCALARS = {
    "docprops.core.revision": "revision",
    "docprops.app.total_time": "totaltime",
    "docprops.core.creator": "author",
    "docprops.core.last_modified_by": "last_modified_by",
    "docprops.core.created": "created",
    "docprops.core.modified": "modified",
    "docprops.core.last_printed": "last_printed",
    "docprops.app.application": "application",
    "docprops.app.app_version": "appversion",
}


def forensic_inputs_from_inventory(inventory: Any) -> Dict[str, Any]:
    """The flat before-values ``_perform_forensic_analysis`` expects.

    The scalars come from their owning observation's ``before``. The two
    author lists come from the *timeline*, which is the inventory's own
    ordered record of who touched the document and when -- already sorted
    ascending, already carrying the actor, and built from the same probes
    that used to be read twice.
    """
    values: Dict[str, Any] = {}
    for observation in getattr(inventory, "observations", None) or []:
        key = _HEURISTIC_SCALARS.get(observation.probe_id)
        if key and key not in values and isinstance(observation.before, (str, int, float)):
            values[key] = observation.before

    revisions: List[Dict[str, Any]] = []
    comments: List[Dict[str, Any]] = []
    for event in getattr(inventory, "timeline", None) or []:
        if not event.actor:
            continue
        kind = _action_value(event.kind)
        entry = {"author": event.actor, "date": event.ts_iso or event.ts_raw}
        if kind == "revision":
            revisions.append(entry)
        elif kind == "comment":
            comments.append(entry)
    values["track_changes"] = revisions
    values["review_comments"] = comments
    return values
