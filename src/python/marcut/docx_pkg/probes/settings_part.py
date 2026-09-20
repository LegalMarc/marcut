"""Probes for ``word/settings.xml``.

Each probe reads one element family out of the settings part: revision-save
ids, the document GUID, proofing state, document variables, mail-merge
configuration and fast-save leftovers.
"""

from __future__ import annotations

from typing import Any, Callable, List, Tuple

from ._util import NS, SETTINGS_PART, local_name, part_xml, story_roots
from .story import is_story_entry
from .base import (
    Action,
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
                correlation_values=[("document_guid", value)],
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
    ] + build_p6_probes()


# =========================================================================
# P6: settings.xml / webSettings.xml surfaces with a real stream-phase scrub
# =========================================================================

WEB_SETTINGS_PART = "word/webSettings.xml"
GLOSSARY_SETTINGS_PART = "word/glossary/settings.xml"
GLOSSARY_WEB_SETTINGS_PART = "word/glossary/webSettings.xml"

_O = "urn:schemas-microsoft-com:office:office"

#: ``word/settings.xml`` children that describe the *machine and session*
#: the document was last open on rather than the document itself. Word
#: recreates every one of them on the next save; none of them changes how
#: the document reads.
EDITOR_STATE_TAGS: Tuple[str, ...] = (
    "view", "zoom", "revisionView", "activeWritingStyle",
    "decimalSymbol", "listSeparator", "themeFontLang",
    "shapeDefaults", "hdrShapeDefaults",
    "schemaLibrary", "attachedSchema", "smartTagType", "doNotEmbedSmartTags",
    "stylePaneFormatFilter", "stylePaneSortMethod",
    "trackRevisions", "doNotTrackMoves", "doNotTrackFormatting",
    "documentType", "linkStyles", "captions",
)

#: ``word/webSettings.xml`` children in the same class.
WEB_EDITOR_STATE_TAGS: Tuple[str, ...] = ("encoding", "targetScreenSz", "frameset")

#: ``w15:chartTrackingRefBased`` lives in the 2012 namespace.
_W15_EDITOR_STATE_TAGS: Tuple[str, ...] = ("chartTrackingRefBased",)

#: Reported by ``inspect`` and left exactly as found: never added, never
#: removed (Q3, superseding P6-F4).
#:
#: Marcut does not *set* them. They read as a privacy win -- they tell
#: Word to stop recording identity on the next save -- and that is the
#: problem: Word honours them by rewriting every existing revision's
#: author to "Author" and dropping every ``w:date`` the next time the
#: reviewer saves, which destroys Marcut's own audit trail, since the
#: ``w:ins``/``w:del`` track changes the redaction writes are the evidence
#: of what was redacted.
#:
#: Marcut does not *remove* them either. A flag already in the document
#: was set by the author, in Word's own Document Inspector or its
#: "Remove personal information from file properties on save" checkbox,
#: and it expresses their standing instruction about their own document.
#: Deleting it silently turns that protection off for every later save --
#: a privacy downgrade, and the one direction a metadata scrubber must
#: never move. The author's choice outranks the audit trail Marcut would
#: prefer to keep, so the flags are reported and left alone.
PRIVACY_FLAG_TAGS: Tuple[str, ...] = ("removePersonalInformation", "removeDateAndTime")

_LAST_RENDERED_PAGE_BREAK = f"{{{_W}}}lastRenderedPageBreak"


def _is_settings_part(name: str) -> bool:
    return name.lower() in (SETTINGS_PART.lower(), GLOSSARY_SETTINGS_PART)


def _is_web_settings_part(name: str) -> bool:
    return name.lower() in (WEB_SETTINGS_PART.lower(), GLOSSARY_WEB_SETTINGS_PART)


def _editor_state_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part_name, tags, namespace in (
        (SETTINGS_PART, EDITOR_STATE_TAGS, _W),
        (GLOSSARY_SETTINGS_PART, EDITOR_STATE_TAGS, _W),
        (WEB_SETTINGS_PART, WEB_EDITOR_STATE_TAGS, _W),
        (GLOSSARY_WEB_SETTINGS_PART, WEB_EDITOR_STATE_TAGS, _W),
    ):
        root = part_xml(pkg, part_name)
        if root is None:
            continue
        present = {}
        for tag in tags:
            for element in root.iter(f"{{{namespace}}}{tag}"):
                present[tag] = element.get(f"{{{_W}}}val") or "present"
        for tag in _W15_EDITOR_STATE_TAGS:
            for element in root.iter(f"{{{_W15}}}{tag}"):
                present[tag] = element.get(f"{{{_W15}}}val") or element.get(f"{{{_W}}}val") or "present"
        idmaps = [
            element.get("data") or ""
            for element in root.iter(f"{{{_O}}}idmap")
            if element.get("data")
        ]
        privacy = {
            tag: (element.get(f"{{{_W}}}val") or "true")
            for tag in PRIVACY_FLAG_TAGS
            for element in root.iter(f"{{{_W}}}{tag}")
        }
        if not present and not idmaps and not privacy:
            continue
        findings.append(ProbeFinding(
            part=part_name,
            locator_kind=LocatorKind.XPATH,
            locator_value="w:settings editor state",
            before={"state": present, "o:idmap": idmaps, "privacy_flags": privacy},
            count=len(present) + len(idmaps),
            samples=ctx.sample(sorted(present)),
            category=Category.SOFTWARE_DEVICE,
            evidence=[f"{len(present)} editor-state element(s)"],
        ))
    breaks = 0
    for _part, root in story_roots(pkg):
        breaks += len(list(root.iter(_LAST_RENDERED_PAGE_BREAK)))
    if breaks:
        findings.append(ProbeFinding(
            part=None,
            locator_kind=LocatorKind.XPATH,
            locator_value="w:lastRenderedPageBreak",
            before=breaks,
            count=breaks,
            severity=Severity.LOW,
            category=Category.SOFTWARE_DEVICE,
            evidence=["where the authoring machine's printer and fonts broke each page"],
        ))
    return findings


class EditorStateProbe:
    """``clean_editor_state``: the machine the document was last open on."""

    id = "settings.editor_state"

    spec = ProbeSpec(
        id=id,
        surface="word/settings.xml and webSettings.xml editing/view state",
        category=Category.SOFTWARE_DEVICE,
        default_severity=Severity.MEDIUM,
        settings=("clean_editor_state",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Editor State",
        parts=(SETTINGS_PART, WEB_SETTINGS_PART),
        explanation=(
            "View, zoom, proofing locale, shape-id allocation and page-break "
            "positions describe the machine that last had the file open."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _editor_state_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_editor_state:
            return False
        if _is_settings_part(editor.name):
            return self._apply_settings(editor, ctx)
        if _is_web_settings_part(editor.name):
            return self._apply_tags(editor, ctx, WEB_EDITOR_STATE_TAGS, _W, "webSettings state")
        if is_story_entry(editor.name):
            return self._apply_page_breaks(editor, ctx)
        return False

    def _apply_tags(self, editor, ctx, tags, namespace, label) -> bool:
        root = editor.parse()
        if root is None:
            return False
        removed = 0
        for tag in tags:
            for element in list(root.iter(f"{{{namespace}}}{tag}")):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    removed += 1
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id, Action.REMOVED, part=editor.name,
            detail=f"{removed} {label} element(s)", locator_value=label,
        )
        return True

    def _apply_settings(self, editor, ctx) -> bool:
        """``EDITOR_STATE_TAGS`` only: ``PRIVACY_FLAG_TAGS`` is not in it,
        and this pass never adds or removes those two (Q3)."""
        root = editor.parse()
        if root is None:
            return False
        removed = 0
        for tag in EDITOR_STATE_TAGS:
            for element in list(root.iter(f"{{{_W}}}{tag}")):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    removed += 1
        for tag in _W15_EDITOR_STATE_TAGS:
            for element in list(root.iter(f"{{{_W15}}}{tag}")):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    removed += 1
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id, Action.REMOVED, part=editor.name,
            detail=f"{removed} editor-state element(s)",
            locator_value="w:settings editor state",
        )
        return True

    def _apply_page_breaks(self, editor, ctx) -> bool:
        root = editor.parse()
        if root is None:
            return False
        removed = 0
        for element in list(root.iter(_LAST_RENDERED_PAGE_BREAK)):
            parent = element.getparent()
            if parent is not None:
                parent.remove(element)
                removed += 1
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id, Action.REMOVED, part=editor.name,
            detail=f"{removed} rendered page-break marker(s)",
            locator_value="w:lastRenderedPageBreak",
        )
        return True


#: ``w:documentProtection`` carries ``w:hash``/``w:salt``, the verifier for
#: the password that locks a document's editing restrictions.
_PROTECTION_TAGS: Tuple[str, ...] = ("documentProtection", "writeProtection")


def _document_protection_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    for part_name in (SETTINGS_PART, GLOSSARY_SETTINGS_PART):
        root = part_xml(pkg, part_name)
        if root is None:
            continue
        for tag in _PROTECTION_TAGS:
            for element in root.iter(f"{{{_W}}}{tag}"):
                attrs = {local_name(k): v for k, v in element.attrib.items()}
                findings.append(ProbeFinding(
                    part=part_name,
                    locator_kind=LocatorKind.XPATH,
                    locator_value=f"w:settings/w:{tag}",
                    before={k: v for k, v in attrs.items() if k not in ("hash", "salt")},
                    count=1,
                    severity=Severity.MEDIUM,
                    category=Category.SOFTWARE_DEVICE,
                    evidence=[
                        f"{k} present" for k in ("hash", "salt", "algorithmName", "spinCount")
                        if k in attrs
                    ],
                ))
    return findings


class DocumentProtectionProbe:
    """``clean_doc_security`` deepening (R3): the protection verifier.

    ``DocSecurity`` in ``docProps/app.xml`` is only the *flag* saying the
    document is protected; the protection itself lives in
    ``word/settings.xml`` as ``w:documentProtection`` with a ``w:hash``,
    ``w:salt``, ``w:algorithmName`` and ``w:spinCount``. That is a password
    verifier -- an offline-crackable artifact, and a fingerprint of the
    Office version that produced it.

    Removing it unlocks the document's editing restrictions, which is a
    real behavioural change and is why the run warns
    ``DOCUMENT_PROTECTION_REMOVED`` (R3): a form whose fields were the only
    editable regions becomes fully editable.
    """

    id = "settings.document_protection"

    spec = ProbeSpec(
        id=id,
        surface="word/settings.xml w:documentProtection and w:writeProtection",
        category=Category.SOFTWARE_DEVICE,
        default_severity=Severity.MEDIUM,
        settings=("clean_doc_security",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Document Security",
        parts=(SETTINGS_PART,),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _document_protection_inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_doc_security or not _is_settings_part(editor.name):
            return False
        root = editor.parse()
        if root is None:
            return False
        removed = []
        for tag in _PROTECTION_TAGS:
            for element in list(root.iter(f"{{{_W}}}{tag}")):
                parent = element.getparent()
                if parent is not None:
                    parent.remove(element)
                    removed.append(tag)
        if not removed:
            return False
        editor.write(root)
        ctx.record(
            self.id, Action.REMOVED, part=editor.name,
            detail=", ".join(f"w:{tag}" for tag in removed),
            locator_value="w:settings/w:documentProtection",
        )
        ctx.warnings.append({
            "code": "DOCUMENT_PROTECTION_REMOVED",
            "message": (
                "Editing restrictions were removed with their password verifier, so "
                "the output document is fully editable."
            ),
            "details": f"{editor.name}: {', '.join(sorted(set(removed)))}",
        })
        return True


_DS = "http://schemas.openxmlformats.org/officeDocument/2006/customXml"
_DS_ITEM_ID = f"{{{_DS}}}itemID"


def _is_custom_xml_props_part(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith("customxml/itemprops") and lowered.endswith(".xml")


class DocumentGuidDeepProbe:
    """``clean_document_guid`` deepening: ``w15:docId`` and ``ds:itemID``.

    The object-graph pass removes ``w14:docId`` only. ``w15:docId`` is the
    same identifier in the 2012 namespace (Word writes both), and
    ``ds:itemID`` on a ``customXml/itemProps*.xml`` is a GUID that is
    stable across every copy of the document the data store survives in --
    which, when ``clean_custom_xml_parts`` is off, is every copy.
    """

    id = "settings.doc_id_deep"

    spec = ProbeSpec(
        id=id,
        surface="w15:docId and customXml/itemProps*.xml ds:itemID",
        category=Category.CORRELATION_IDS,
        default_severity=Severity.HIGH,
        settings=("clean_document_guid",),
        scope=Scope.ZIP_STREAM,
        glossary_key="Document GUID",
        parts=(SETTINGS_PART, "customXml/itemProps"),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        findings: List[ProbeFinding] = []
        for part in sorted(pkg.parts.values(), key=lambda p: p.name):
            if not _is_custom_xml_props_part(part.name):
                continue
            root = pkg.xml_of(part.name)
            if root is None:
                continue
            value = root.get(_DS_ITEM_ID)
            if not value:
                continue
            findings.append(ProbeFinding(
                part=part.name,
                locator_kind=LocatorKind.ATTRIBUTE,
                locator_value="ds:datastoreItem/@ds:itemID",
                before=value,
                count=1,
                correlation_values=[("custom_xml_item_id", value)],
            ))
        return findings

    def apply(self, editor, settings, plan, ctx) -> bool:
        del plan
        if not settings.clean_document_guid:
            return False
        if _is_settings_part(editor.name):
            root = editor.parse()
            if root is None:
                return False
            removed = 0
            for namespace in (_W14, _W15):
                for element in list(root.iter(f"{{{namespace}}}docId")):
                    parent = element.getparent()
                    if parent is not None:
                        parent.remove(element)
                        removed += 1
            if not removed:
                return False
            editor.write(root)
            ctx.record(
                self.id, Action.REMOVED, part=editor.name,
                detail=f"{removed} document GUID element(s)",
                locator_value="w14:docId | w15:docId",
            )
            return True
        if _is_custom_xml_props_part(editor.name):
            root = editor.parse()
            if root is None or not root.get(_DS_ITEM_ID):
                return False
            del root.attrib[_DS_ITEM_ID]
            editor.write(root)
            ctx.record(
                self.id, Action.REMOVED, part=editor.name,
                detail="custom XML data-store item GUID",
                locator_value="ds:datastoreItem/@ds:itemID",
            )
            return True
        return False


def build_p6_probes() -> List[Any]:
    return [EditorStateProbe(), DocumentProtectionProbe(), DocumentGuidDeepProbe()]
