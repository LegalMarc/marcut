"""Probes for ``word/settings.xml``.

Each probe reads one element family out of the settings part: revision-save
ids, the document GUID, proofing state, document variables, mail-merge
configuration and fast-save leftovers.
"""

from __future__ import annotations

from typing import Any, Callable, List, Tuple

from ._util import NS, SETTINGS_PART, local_name, part_xml
from .base import (
    Category,
    FunctionProbe,
    InspectContext,
    LocatorKind,
    ProbeFinding,
    ProbeSpec,
    Scope,
    Severity,
)

_W = NS["w"]
_W14 = NS["w14"]
_W15 = NS["w15"]


def _rsids_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    root = part_xml(pkg, SETTINGS_PART)
    if root is None:
        return []
    rsids_element = root.find(f"{{{_W}}}rsids")
    if rsids_element is None:
        return []
    values: List[str] = []
    root_rsid = None
    for child in rsids_element:
        value = child.get(f"{{{_W}}}val")
        if not value:
            continue
        values.append(value)
        if local_name(child.tag) == "rsidRoot":
            root_rsid = value
    if not values:
        return []
    evidence = [f"rsidRoot={root_rsid}"] if root_rsid else []
    return [ProbeFinding(
        part=SETTINGS_PART,
        locator_kind=LocatorKind.XPATH,
        locator_value="w:settings/w:rsids",
        before=values,
        count=len(values),
        samples=ctx.sample(values),
        evidence=evidence,
    )]


def _document_guid_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    root = part_xml(pkg, SETTINGS_PART)
    if root is None:
        return []
    findings: List[ProbeFinding] = []
    for namespace, prefix in ((_W14, "w14"), (_W15, "w15")):
        for element in root.iter(f"{{{namespace}}}docId"):
            value = element.get(f"{{{namespace}}}val") or element.get(f"{{{_W}}}val") or ""
            if not value:
                continue
            findings.append(ProbeFinding(
                part=SETTINGS_PART,
                locator_kind=LocatorKind.ATTRIBUTE,
                locator_value=f"w:settings/{prefix}:docId/@{prefix}:val",
                before=value,
                count=1,
            ))
    return findings


def _proof_state_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    root = part_xml(pkg, SETTINGS_PART)
    if root is None:
        return []
    findings: List[ProbeFinding] = []
    for element in root.findall(f"{{{_W}}}proofState"):
        attrs = {local_name(k): v for k, v in element.attrib.items()}
        findings.append(ProbeFinding(
            part=SETTINGS_PART,
            locator_kind=LocatorKind.XPATH,
            locator_value="w:settings/w:proofState",
            before=attrs,
            count=1,
        ))
    return findings


def _doc_vars_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    root = part_xml(pkg, SETTINGS_PART)
    if root is None:
        return []
    doc_vars = root.find(f"{{{_W}}}docVars")
    if doc_vars is None:
        return []
    entries = []
    for var in doc_vars:
        name = var.get(f"{{{_W}}}name") or ""
        value = var.get(f"{{{_W}}}val") or ""
        entries.append(f"{name}={value}" if name else value)
    if not entries:
        return []
    return [ProbeFinding(
        part=SETTINGS_PART,
        locator_kind=LocatorKind.XPATH,
        locator_value="w:settings/w:docVars",
        before=ctx.sample(entries),
        count=len(entries),
        samples=ctx.sample(entries),
    )]


def _mail_merge_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    root = part_xml(pkg, SETTINGS_PART)
    if root is None:
        return []
    mail_merge = root.find(f"{{{_W}}}mailMerge")
    if mail_merge is None:
        return []
    values = {}
    locations = []
    for child in mail_merge.iter():
        if child is mail_merge:
            continue
        value = child.get(f"{{{_W}}}val")
        if value:
            values[local_name(child.tag)] = value
            if local_name(child.tag) in ("dataSource", "headerSource", "query"):
                locations.append(value)
    return [ProbeFinding(
        part=SETTINGS_PART,
        locator_kind=LocatorKind.XPATH,
        locator_value="w:settings/w:mailMerge",
        before=values or "present",
        count=1,
        location_values=locations,
    )]


def _fast_save_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    root = part_xml(pkg, SETTINGS_PART)
    if root is None:
        return []
    findings: List[ProbeFinding] = []
    for tag in ("savePreviewPicture", "saveThroughXslt", "saveSubsetFonts", "saveFormsData"):
        for element in root.findall(f"{{{_W}}}{tag}"):
            findings.append(ProbeFinding(
                part=SETTINGS_PART,
                locator_kind=LocatorKind.XPATH,
                locator_value=f"w:settings/w:{tag}",
                before=element.get(f"{{{_W}}}val") or "present",
                count=1,
            ))
    return findings


#: ``(probe id, setting, surface, glossary, category, severity, inspect)``
_SETTINGS_PROBES: Tuple[Tuple[str, str, str, str, Category, Severity, Callable], ...] = (
    ("settings.rsids", "clean_rsids", "w:settings/w:rsids", "RSIDs",
     Category.CORRELATION_IDS, Severity.HIGH, _rsids_inspect),
    ("settings.doc_id", "clean_document_guid", "w:settings/w14:docId", "Document GUID",
     Category.CORRELATION_IDS, Severity.HIGH, _document_guid_inspect),
    ("settings.proof_state", "clean_spell_grammar_state", "w:settings/w:proofState",
     "Spell/Grammar State", Category.SOFTWARE_DEVICE, Severity.INFO, _proof_state_inspect),
    ("settings.doc_vars", "clean_document_variables", "w:settings/w:docVars",
     "Document Variables", Category.CONTENT_LEAKAGE, Severity.MEDIUM, _doc_vars_inspect),
    ("settings.mail_merge", "clean_mail_merge", "w:settings/w:mailMerge", "Mail Merge Data",
     Category.LOCATIONS_PATHS, Severity.HIGH, _mail_merge_inspect),
    ("settings.fast_save", "clean_fast_save_data", "w:settings fast-save flags",
     "Fast Save Data", Category.CONTAINER, Severity.LOW, _fast_save_inspect),
)


def build_probes() -> List[FunctionProbe]:
    return [
        FunctionProbe(
            ProbeSpec(
                id=probe_id,
                surface=surface,
                category=category,
                default_severity=severity,
                settings=(setting,),
                scope=Scope.OBJECT_GRAPH,
                glossary_key=glossary,
                parts=(SETTINGS_PART,),
            ),
            inspect,
        )
        for probe_id, setting, surface, glossary, category, severity, inspect in _SETTINGS_PROBES
    ]
