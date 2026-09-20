"""Office add-in state stored inside the document (P6).

Four part families, none of them visible in Word and none reported by
Document Inspector:

* ``word/webextensions/webextension*.xml`` -- one per Office add-in the
  document is bound to. ``we:reference`` names the add-in's store id and
  version, and ``we:property`` is an arbitrary JSON payload the add-in
  wrote into the file: in practice a CRM record id, a matter number, a
  signed session token.
* ``word/webextensions/taskpanes.xml`` -- which of those add-ins opens in
  a task pane, and how wide.
* ``word/documentTasks*.xml`` -- tasks assigned inside the document, each
  naming an assignee and the person who assigned it.
* ``word/intelligence*.xml`` -- the cache of Editor's writing suggestions,
  which includes the text each suggestion was made against.

All four are removed outright: the document renders identically without
them, and there is no part of them that is not add-in state.
"""

from __future__ import annotations

from typing import Any, List, Tuple

from ._util import local_name
from .base import (
    Category,
    InspectContext,
    LocatorKind,
    ProbeFinding,
    ProbeSpec,
    Scope,
    Severity,
)

#: Part-name prefixes this probe removes, lower-cased.
WEB_EXTENSION_PREFIXES: Tuple[str, ...] = (
    "word/webextensions/",
    "word/documenttasks",
    "word/intelligence",
)


def is_web_extension_part(name: str) -> bool:
    return name.lower().startswith(WEB_EXTENSION_PREFIXES)


def _web_extensions_inspect(pkg, ctx: InspectContext) -> List[ProbeFinding]:
    names = sorted(
        part.name for part in pkg.parts.values() if is_web_extension_part(part.name)
    )
    if not names:
        return []
    store_ids: List[str] = []
    properties: List[str] = []
    for name in names:
        root = pkg.xml_of(name)
        if root is None:
            continue
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            local = local_name(element.tag)
            if local == "reference":
                store = element.get("id") or ""
                version = element.get("version") or ""
                if store:
                    store_ids.append(f"{store}@{version}" if version else store)
            elif local == "property":
                key = element.get("name") or ""
                value = element.get("value") or ""
                if key:
                    properties.append(f"{key}={value}" if value else key)
    return [ProbeFinding(
        locator_kind=LocatorKind.ZIP_ENTRY,
        locator_value=WEB_EXTENSION_PREFIXES[0],
        before={
            "parts": names,
            "store_ids": sorted(set(store_ids)),
            "properties": sorted(set(properties)),
        },
        count=len(names),
        samples=ctx.sample(names),
        severity=Severity.HIGH if properties else Severity.MEDIUM,
        category=Category.CONTENT_LEAKAGE if properties else Category.SOFTWARE_DEVICE,
        evidence=[f"{len(store_ids)} add-in reference(s), {len(properties)} stored property/properties"],
        # An add-in property payload is text that ships in the document and
        # that the redaction pipeline never walked -- it is not a run.
        leak_values=[
            ("webextension_property", ctx.bounded(entry)[: ctx.max_excerpt_chars], False)
            for entry in sorted(set(properties))[: ctx.max_samples]
        ],
        software_values=[("office_add_in", value) for value in sorted(set(store_ids))[:5]],
    )]


class WebExtensionsProbe:
    """``clean_web_extensions``: add-in bindings, tasks and Editor caches."""

    id = "webextensions.parts"

    spec = ProbeSpec(
        id=id,
        surface="word/webextensions/*, word/documentTasks*, word/intelligence*",
        category=Category.CONTENT_LEAKAGE,
        default_severity=Severity.MEDIUM,
        settings=("clean_web_extensions",),
        scope=Scope.PACKAGE_PLAN,
        glossary_key="Office Add-ins",
        parts=WEB_EXTENSION_PREFIXES,
        scanned_by_redaction=False,
        explanation=(
            "An add-in binding names the add-in and carries whatever payload it wrote "
            "into the document; documentTasks names assignees."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _web_extensions_inspect(pkg, ctx)

    def plan(self, zin, items, settings):
        from .base import RemovalPlan

        plan = RemovalPlan()
        if not settings.clean_web_extensions:
            return plan
        for item in items:
            if is_web_extension_part(item.filename):
                plan.removed_parts.add(item.filename)
        return plan


def build_probes() -> List[Any]:
    return [WebExtensionsProbe()]


__all__ = [
    "WEB_EXTENSION_PREFIXES",
    "WebExtensionsProbe",
    "build_probes",
    "is_web_extension_part",
]
