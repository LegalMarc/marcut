"""Package-level forensic heuristics (P7).

The probe registry answers "what is here"; these answer "what does what is
here *imply*". Each one is a heuristic with a stable code, phrased as an
observation a reader can check rather than a verdict:

``PRESENCE_IDENTITY_SURVIVES_COMMENT_DELETE``
    ``word/people.xml`` still names the reviewers of comments that are no
    longer in the document. Deleting comments in Word does not delete the
    people part, so the names of everyone who ever commented survive a
    cleanup the author believes removed them.
``ZIP_TIMESTAMP_CLUSTER``
    Word writes every entry of a package it saves with the same local
    timestamp. A spread of timestamps means the ZIP was assembled or edited
    by something else -- a script, a repackaging tool, a manual edit.
``TEMPLATE_PROVENANCE``
    The document names a template other than ``Normal``: usually the
    organization's own, often on a share whose path names a department or
    a client.
``ORIGINAL_FILENAME_LEAK``
    A drawing's ``wp:docPr``/``pic:cNvPr`` name still carries the file name
    or path the picture was inserted from -- routinely a screenshot in a
    user's Pictures folder.
``TENANT_LINKED``
    An Azure AD tenant id is present, which ties the document to one
    organization's directory no matter what else is removed.
``SESSION_COUNT_ANOMALY``
    The rsid session count and the saved revision count disagree badly in
    either direction: many more sessions than saves (the ids came in with
    pasted content), or one session on a document saved dozens of times
    (the ids were stripped or rewritten).

None of these is an accusation, and the wording of each says what was seen
rather than what it proves.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from ._util import APP_PART, NS, SETTINGS_PART, local_name, part_xml, story_roots

__all__ = ["FORENSIC_CODES", "forensic_findings"]

_W = NS["w"]
_EP = NS["ep"]
_W15 = NS["w15"]

FORENSIC_CODES = (
    "PRESENCE_IDENTITY_SURVIVES_COMMENT_DELETE",
    "ZIP_TIMESTAMP_CLUSTER",
    "TEMPLATE_PROVENANCE",
    "ORIGINAL_FILENAME_LEAK",
    "TENANT_LINKED",
    "SESSION_COUNT_ANOMALY",
)

PEOPLE_PART = "word/people.xml"
COMMENTS_PART = "word/comments.xml"

#: Template names that say nothing about where the document came from.
_NEUTRAL_TEMPLATES = frozenset({"normal", "normal.dot", "normal.dotm", "normal.dotx", ""})

#: A ``cNvPr``/``docPr`` name that looks like a file rather than a caption.
_FILENAME_LIKE_RE = re.compile(
    r"(?:[\\/]|^)(?:[^\\/]+)\.(?:png|jpe?g|gif|bmp|tiff?|emf|wmf|heic|webp)$"
    r"|^(?:screen\s?shot|screenshot|img[_-]?\d|photo[_-]?\d|capture)",
    re.IGNORECASE,
)

#: Below this many sessions the ratio checks are noise.
_MIN_SESSIONS_FOR_RATIO = 10
#: Sessions-per-save above this is "many more sessions than saves".
_SESSION_RATIO = 3.0
#: Saves above this with a single session is "the ids were rewritten".
_LONG_EDITED_REVISIONS = 20


def _finding(
    code: str, severity: str, title: str, detail: str,
    evidence: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "title": title,
        "detail": detail,
        "evidence": evidence or [],
    }


def _people_survive_comment_delete(pkg) -> Optional[Dict[str, Any]]:
    root = part_xml(pkg, PEOPLE_PART)
    if root is None:
        return None
    names = [
        (element.get(f"{{{_W15}}}author") or "").strip()
        for element in root.iter(f"{{{_W15}}}person")
    ]
    names = [name for name in names if name]
    if not names:
        return None
    if pkg.has_part(COMMENTS_PART):
        root_comments = part_xml(pkg, COMMENTS_PART)
        if root_comments is not None and len(list(root_comments.iter(f"{{{_W}}}comment"))):
            return None
    return _finding(
        "PRESENCE_IDENTITY_SURVIVES_COMMENT_DELETE",
        "high",
        "Reviewer names survive deleted comments",
        (
            f"word/people.xml still names {len(names)} reviewer(s) although the "
            "document carries no comments."
        ),
        [f"person: {name}" for name in sorted(set(names))[:10]],
    )


def _zip_timestamp_cluster(pkg) -> Optional[Dict[str, Any]]:
    stamps = {
        tuple(part.zip_meta.date_time) for part in pkg.parts.values()
        if part.zip_meta is not None
    }
    stamps.discard(())
    if len(stamps) <= 1:
        return None
    ordered = sorted(stamps)
    return _finding(
        "ZIP_TIMESTAMP_CLUSTER",
        "medium",
        "Package entries carry different timestamps",
        (
            f"The {len(pkg.parts)} package entries carry {len(stamps)} distinct ZIP "
            "timestamps. Word writes one timestamp for every entry it saves, so a "
            "spread means the package was assembled or modified outside Word."
        ),
        [
            "earliest: " + "-".join(str(v) for v in ordered[0]),
            "latest: " + "-".join(str(v) for v in ordered[-1]),
        ],
    )


def _template_provenance(pkg) -> Optional[Dict[str, Any]]:
    evidence: List[str] = []
    root = part_xml(pkg, APP_PART)
    template = ""
    if root is not None:
        element = root.find(f"{{{_EP}}}Template")
        template = (element.text or "").strip() if element is not None else ""
        if template.lower() not in _NEUTRAL_TEMPLATES:
            evidence.append(f"docProps/app.xml Template={template}")
    settings_root = part_xml(pkg, SETTINGS_PART)
    if settings_root is not None:
        for element in settings_root.iter(f"{{{_W}}}attachedTemplate"):
            for name, value in (element.attrib or {}).items():
                if value:
                    evidence.append(f"w:attachedTemplate/@{local_name(name)}={value}")
    if not evidence:
        return None
    return _finding(
        "TEMPLATE_PROVENANCE",
        "medium",
        "Document names a template other than Normal",
        (
            "The document records the template it was created from, which usually "
            "identifies the organization -- and, when the template lives on a share, "
            "the team or client it belongs to."
        ),
        evidence[:10],
    )


def _original_filename_leak(pkg) -> Optional[Dict[str, Any]]:
    leaked: List[str] = []
    for _part, root in story_roots(pkg):
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            if local_name(element.tag) not in ("cNvPr", "docPr"):
                continue
            name = (element.get("name") or "").strip()
            if name and _FILENAME_LIKE_RE.search(name) and name not in leaked:
                leaked.append(name)
    if not leaked:
        return None
    return _finding(
        "ORIGINAL_FILENAME_LEAK",
        "medium",
        "Picture names carry original file names",
        (
            f"{len(leaked)} drawing(s) are still named after the file they were "
            "inserted from, which can name a folder, a user or a screenshot."
        ),
        leaked[:10],
    )


def _tenant_linked(identities: Sequence[Any]) -> Optional[Dict[str, Any]]:
    tenants = [
        identity.value for identity in identities
        if getattr(identity.kind, "value", identity.kind) == "tenant" and identity.value
    ]
    if not tenants:
        return None
    return _finding(
        "TENANT_LINKED",
        "high",
        "Document is linked to an Azure AD tenant",
        (
            "A sensitivity label or add-in records the directory tenant this document "
            "belongs to. The id is the same for every document in that organization."
        ),
        [f"tenant: {value}" for value in sorted(set(tenants))[:10]],
    )


def _session_count_anomaly(pkg, session_map) -> Optional[Dict[str, Any]]:
    if session_map is None or not session_map.sessions:
        return None
    sessions = len(session_map.sessions)
    root = part_xml(pkg, APP_PART)
    revision: Optional[int] = None
    if root is not None:
        # ``cp:revision`` lives in core.xml; app.xml's own save count is
        # the one Word maintains as ``Revision`` in extended properties.
        element = root.find(f"{{{_EP}}}Revision")
        if element is not None:
            try:
                revision = int((element.text or "").strip())
            except ValueError:
                revision = None
    if revision is None:
        from ._util import CORE_PART
        core = part_xml(pkg, CORE_PART)
        if core is not None:
            element = core.find("cp:revision", namespaces=NS)
            if element is not None:
                try:
                    revision = int((element.text or "").strip())
                except ValueError:
                    revision = None
    if revision is None or revision <= 0:
        return None
    evidence = [f"sessions={sessions}", f"revision={revision}"]
    if sessions >= _MIN_SESSIONS_FOR_RATIO and sessions >= revision * _SESSION_RATIO:
        return _finding(
            "SESSION_COUNT_ANOMALY",
            "medium",
            "Far more editing sessions than saves",
            (
                f"The document carries {sessions} distinct editing sessions but records "
                f"only {revision} save(s). Heuristic: the extra session ids usually "
                "arrived with content pasted from other documents."
            ),
            evidence,
        )
    if sessions == 1 and revision >= _LONG_EDITED_REVISIONS:
        return _finding(
            "SESSION_COUNT_ANOMALY",
            "medium",
            "One editing session on a long-edited document",
            (
                f"The document records {revision} saves but only one editing session. "
                "Heuristic: the revision-save ids were stripped or rewritten after the "
                "fact."
            ),
            evidence,
        )
    return None


def forensic_findings(
    pkg,
    *,
    session_map: Any = None,
    identities: Sequence[Any] = (),
) -> List[Dict[str, Any]]:
    """Run every package-level heuristic, skipping any that raises.

    A heuristic is an extra, never a gate: one that fails on an unusual
    package must not take the inventory down with it.
    """
    findings: List[Dict[str, Any]] = []
    checks = (
        lambda: _people_survive_comment_delete(pkg),
        lambda: _zip_timestamp_cluster(pkg),
        lambda: _template_provenance(pkg),
        lambda: _original_filename_leak(pkg),
        lambda: _tenant_linked(identities),
        lambda: _session_count_anomaly(pkg, session_map),
    )
    for check in checks:
        try:
            finding = check()
        except Exception:
            continue
        if finding is not None:
            findings.append(finding)
    return findings
