"""Embedded objects, and the documents hiding inside them.

``clean_ole_objects`` has one answer to an embedded object: delete it. That
is right when the user wants it gone and useless when they want to keep the
spreadsheet in their exhibit. This probe owns the other half -- what an
object that *stays* is carrying -- in both directions (ADR 0001):

* a **Compound File** (``word/embeddings/oleObject1.bin``) has OLE property
  sets (author, last author, company, manager, timestamps, application), an
  ``Ole10Native`` packaged file naming the original path on someone's disk,
  and a ``CompObj`` user type;
* a **nested Office package** -- a whole ``.docx``/``.xlsx``/``.pptx``,
  either stored as a package part directly or inside the Compound File's
  ``Package`` stream -- has *everything a document has*, including its own
  ``docProps/core.xml`` author. It is re-entered and run through the **same
  probe registry**, so the nested document gets the outer document's
  treatment rather than a special-cased subset;
* an embedded **PDF** has an ``/Info`` dictionary and XMP packets;
* a **chart** points at its cached workbook through ``c:externalData``,
  which is the same nested package wearing a different hat.

Every observation from inside a nested package carries
``locator.nested_path`` -- ``"word/embeddings/nested.docx!docProps/core.xml"``
-- so a reader can see which document a finding came from.

Bounds are the whole game here, because this is the one probe that can
recurse. Depth is capped by ``MARCUT_NESTED_PACKAGE_MAX_DEPTH`` (2) and size
by ``MARCUT_NESTED_PACKAGE_MAX_BYTES`` (32 MiB); exceeding either emits
``NESTED_PACKAGE_DEPTH_EXCEEDED`` / ``NESTED_PACKAGE_TOO_LARGE`` rather than
failing quietly, and a container that will not parse emits
``EMBEDDING_PARSE_FAILED``.

The one thing a scrub cannot always do is write a nested package back: a
rewritten ``.docx`` is a different length, and the ``Package`` stream inside
a Compound File can only be overwritten at the same length (the container is
never restructured -- ADR 0003). That case is reported ``unsupported`` with
``NESTED_PACKAGE_NOT_REWRITABLE``.
"""

from __future__ import annotations

import os
import struct
import tempfile
import threading
import zipfile
from typing import List, Optional, Tuple

from ..binary import cfb, pdf_info
from ..opc.names import resolve_target
from ..opc.package import OpcPackage, PartKind
from ._util import qn
from .base import (
    Action,
    Category,
    InspectContext,
    LocatorKind,
    ProbeFinding,
    ProbeSpec,
    Scope,
    Severity,
)

__all__ = [
    "DEFAULT_MAX_DEPTH",
    "EmbeddingsProbe",
    "build_probes",
    "max_nested_bytes",
    "max_nested_depth",
]

PROBE_ID = "embeddings.objects"

#: How many packages deep the recursion goes: the outer document is depth 0,
#: an embedded ``.docx`` is depth 1, something embedded in *that* is depth 2.
DEFAULT_MAX_DEPTH = 2
DEFAULT_MAX_BYTES = 32 * 1024 * 1024

#: Cap on findings carried out of one nested package, so a pathological
#: embedding cannot flood the inventory.
MAX_NESTED_FINDINGS = 200

_ZIP_MAGIC = b"PK\x03\x04"
_OPC_MARKER = "[Content_Types].xml"

#: Observation kinds the binary parsers use, mapped onto the inventory's
#: identity / timeline / location aggregates.
_IDENTITY_KINDS = {"identity"}
_TIMELINE_KINDS = {"timestamp"}
_LOCATION_KINDS = {"path"}
#: Observation kinds that name software rather than a person: the
#: ``CompObj`` ProgID and user type, a PDF's ``/Creator``/``/Producer``.
_SOFTWARE_KINDS = {"software"}
#: An identifier that could link this embedding to another document. The
#: observation names its own inventory kind after the colon
#: (``correlation:ole_clsid`` for a storage CLSID, coverage gap B), so a
#: future PDF ``/ID`` or XMP ``DocumentID`` routes under its own name.
_CORRELATION_PREFIX = "correlation"
OLE_CLSID_CORRELATION_KIND = cfb.OLE_CLSID_CORRELATION_KIND

#: Per-thread recursion depth, so a nested ``rewrite_docx_zip`` (which
#: builds its own context) still knows how deep it is.
_state = threading.local()


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default
    return max(0, value)


def max_nested_depth() -> int:
    return _env_int("MARCUT_NESTED_PACKAGE_MAX_DEPTH", DEFAULT_MAX_DEPTH)


def max_nested_bytes() -> int:
    return _env_int("MARCUT_NESTED_PACKAGE_MAX_BYTES", DEFAULT_MAX_BYTES) or DEFAULT_MAX_BYTES


def current_depth() -> int:
    return getattr(_state, "depth", 0)


class _Deeper:
    """Context manager: one level further into the nesting, per thread."""

    def __enter__(self):
        _state.depth = current_depth() + 1
        return self

    def __exit__(self, *exc_info):
        _state.depth = max(0, current_depth() - 1)
        return False


# -- candidate detection --------------------------------------------------


def is_opc_package(data: bytes) -> bool:
    """A ZIP that declares OPC content types -- i.e. an Office package."""
    if not data.startswith(_ZIP_MAGIC):
        return False
    try:
        with zipfile.ZipFile(_bytes_io(data)) as zf:
            return any(
                name.lstrip("/").lower() == _OPC_MARKER.lower() for name in zf.namelist()
            )
    except Exception:
        return False


def _bytes_io(data: bytes):
    import io

    return io.BytesIO(data)


def container_kind(head: bytes, data: Optional[bytes] = None) -> Optional[str]:
    """``"cfb"``/``"pdf"``/``"opc"``, or ``None`` for something else."""
    if cfb.is_cfb(head):
        return "cfb"
    if pdf_info.is_pdf(head):
        return "pdf"
    if head.startswith(_ZIP_MAGIC) and (data is None or is_opc_package(data)):
        return "opc"
    return None


def _is_candidate_part(part) -> bool:
    if part.name.lower().endswith((".xml", ".rels")):
        return False
    return part.kind in (
        PartKind.EMBEDDING, PartKind.OTHER, PartKind.MEDIA, PartKind.CUSTOM_XML
    ) or part.name.startswith("word/embeddings/")


# -- inspect --------------------------------------------------------------


def _observation_findings(part_name: str, kind: str, observations) -> List[ProbeFinding]:
    """One finding per embedded object, aggregating what its parser found."""
    if not observations:
        return []
    labels = [o.describe() for o in observations]
    identity_values: List[Tuple[str, str]] = []
    timeline_values: List[Tuple[str, ...]] = []
    location_values: List[str] = []
    software_values: List[Tuple[str, str]] = []
    correlation_values: List[Tuple[str, str]] = []
    for observation in observations:
        value = observation.value
        if not value:
            continue
        if observation.kind in _IDENTITY_KINDS:
            identity_values.append((observation.label, value))
        elif observation.kind in _TIMELINE_KINDS:
            timeline_values.append((observation.label, value))
        elif observation.kind in _LOCATION_KINDS:
            location_values.append(value)
        elif observation.kind in _SOFTWARE_KINDS:
            software_values.append((observation.label, value))
        elif observation.kind.partition(":")[0] == _CORRELATION_PREFIX:
            correlation_values.append(
                (observation.kind.partition(":")[2] or "other", value)
            )
    severity = min(
        (o.severity for o in observations),
        key=lambda s: ("critical", "high", "medium", "low", "info").index(s.value),
    )
    return [ProbeFinding(
        part=part_name,
        locator_kind=LocatorKind.CFB_STREAM if kind == "cfb" else LocatorKind.BYTE_RANGE,
        locator_value=f"{part_name}#{kind}",
        before=labels,
        count=len(labels),
        samples=labels,
        severity=severity,
        evidence=[f"container={kind}"],
        identity_values=identity_values,
        timeline_values=timeline_values,
        location_values=location_values,
        software_values=software_values,
        correlation_values=correlation_values,
    )]


def _nested_findings(
    data: bytes,
    nested_path: str,
    outer_part: str,
    ctx: InspectContext,
    depth: int,
) -> List[ProbeFinding]:
    """Run the whole registry over a nested package, as findings of this probe.

    The nested package's observations belong to *other* probes' surfaces, so
    they are carried out as this probe's findings with the originating probe
    named in ``evidence`` -- the inventory keeps one observation per surface
    per probe, and a nested document is not a second instance of the outer
    document's surfaces.
    """
    from .registry import REGISTRY

    if depth > max_nested_depth():
        ctx.warn(
            "NESTED_PACKAGE_DEPTH_EXCEEDED",
            "An embedded package was nested deeper than Marcut will open.",
            f"{nested_path}: depth {depth} > {max_nested_depth()}",
        )
        return []
    if len(data) > max_nested_bytes():
        ctx.warn(
            "NESTED_PACKAGE_TOO_LARGE",
            "An embedded package was too large to open, so its metadata was not inspected.",
            f"{nested_path}: {len(data)} bytes > {max_nested_bytes()} bytes",
        )
        return []

    findings: List[ProbeFinding] = []
    try:
        with OpcPackage.from_bytes(data, source=nested_path) as nested:
            for probe in REGISTRY.inspectable():
                if probe.spec.id == PROBE_ID:
                    continue
                for finding in probe.inspect(nested, ctx):
                    if len(findings) >= MAX_NESTED_FINDINGS:
                        ctx.warn(
                            "NESTED_PACKAGE_TRUNCATED",
                            "An embedded package carried more metadata than the inventory will list.",
                            f"{nested_path}: limit={MAX_NESTED_FINDINGS}",
                        )
                        return findings
                    findings.append(_rehome(finding, probe, nested_path, outer_part))
            findings.extend(
                _nested_container_findings(nested, nested_path, outer_part, ctx, depth)
            )
    except Exception as exc:
        ctx.warn(
            "EMBEDDING_PARSE_FAILED",
            "An embedded package could not be opened, so its metadata was not inspected.",
            f"{nested_path}: {exc}",
        )
    return findings


def _rehome(finding: ProbeFinding, probe, nested_path: str, outer_part: str) -> ProbeFinding:
    inner = finding.part or finding.locator_value or probe.spec.id
    return ProbeFinding(
        part=outer_part,
        locator_kind=LocatorKind.NESTED,
        locator_value=f"{nested_path}!{inner}",
        before=finding.before,
        count=finding.count,
        samples=finding.samples,
        severity=finding.severity or probe.spec.default_severity,
        category=finding.category or probe.spec.category,
        evidence=(finding.evidence or []) + [f"nested probe={probe.spec.id}"],
        explanation=(
            f"Found inside the embedded package {nested_path}: {probe.spec.surface}."
        ),
        identity_values=finding.identity_values,
        timeline_values=finding.timeline_values,
        location_values=finding.location_values,
        software_values=finding.software_values,
        correlation_values=finding.correlation_values,
        nested_path=f"{nested_path}!{inner}",
    )


def _nested_container_findings(
    nested: OpcPackage, nested_path: str, outer_part: str, ctx: InspectContext, depth: int
) -> List[ProbeFinding]:
    """Recurse one more level: an embedding inside the embedded package."""
    findings: List[ProbeFinding] = []
    for part in nested.nested_candidates():
        try:
            data = nested.read_part(part.name)
        except Exception:
            continue
        kind = container_kind(data[:8], data)
        if kind is None:
            continue
        findings.extend(
            _container_findings(data, kind, f"{nested_path}!{part.name}", outer_part, ctx, depth + 1)
        )
    return findings


def _container_findings(
    data: bytes,
    kind: str,
    nested_path: str,
    outer_part: str,
    ctx: InspectContext,
    depth: int,
) -> List[ProbeFinding]:
    """Findings for one container, whatever kind it is."""
    findings: List[ProbeFinding] = []
    if kind == "cfb":
        observations = cfb.inspect(data)
        if not observations:
            ctx.warn(
                "EMBEDDING_PARSE_FAILED",
                "An embedded OLE object could not be parsed, so its metadata was not inspected.",
                nested_path,
            )
        findings.extend(_observation_findings(outer_part, "cfb", observations))
        package = _package_stream(data)
        if package is not None:
            findings.extend(
                _nested_findings(package, f"{nested_path}!Package", outer_part, ctx, depth + 1)
            )
    elif kind == "pdf":
        observations = pdf_info.inspect(data)
        findings.extend(_observation_findings(outer_part, "pdf", observations))
    elif kind == "opc":
        findings.extend(_nested_findings(data, nested_path, outer_part, ctx, depth + 1))
    # A container's *own* findings are not nested -- they are the part
    # itself. Only what was found inside one carries a nested path, and
    # ``_rehome`` has already set it.
    return findings


def _package_stream(data: bytes) -> Optional[bytes]:
    """The ``Package`` stream of a Compound File, when it holds one."""
    try:
        parsed = cfb.CfbFile(data)
        if not parsed.has_stream("Package"):
            return None
        return parsed.read_stream("Package")
    except Exception:
        return None


def _chart_external_data(pkg: OpcPackage, ctx: InspectContext) -> List[ProbeFinding]:
    """``c:externalData`` -- the workbook a chart caches its numbers from."""
    findings: List[ProbeFinding] = []
    for part in pkg.parts_of_kind(PartKind.CHART):
        root = pkg.xml_of(part.name)
        if root is None:
            continue
        for element in root.iter():
            if not isinstance(element.tag, str) or not element.tag.endswith("}externalData"):
                continue
            r_id = element.get(qn("r", "id"))
            if not r_id:
                continue
            relationship = pkg.rels.by_id(part.name, r_id)
            target = (
                resolve_target(f"{_rels_name(part.name)}", relationship.target)
                if relationship is not None else ""
            )
            findings.append(ProbeFinding(
                part=part.name,
                locator_kind=LocatorKind.REL,
                locator_value=f"{part.name}#{r_id}",
                before=target or r_id,
                severity=Severity.MEDIUM,
                category=Category.CONTENT_LEAKAGE,
                evidence=[f"rel={r_id}"],
                explanation=(
                    "This chart caches its numbers in an embedded workbook, which is "
                    "a whole spreadsheet -- rows the chart does not draw included."
                ),
                nested_path=f"{part.name}!{target}" if target else None,
            ))
    return findings


def _rels_name(part_name: str) -> str:
    head, _, tail = part_name.rpartition("/")
    return f"{head}/_rels/{tail}.rels" if head else f"_rels/{tail}.rels"


def _inspect(pkg: OpcPackage, ctx: InspectContext) -> List[ProbeFinding]:
    findings: List[ProbeFinding] = []
    budget = max_nested_bytes()
    for part in sorted(pkg.parts.values(), key=lambda p: p.name):
        if not _is_candidate_part(part):
            continue
        try:
            head = pkg.read_head(part.name, 8)
        except Exception:
            continue
        if container_kind(head) is None:
            continue
        if part.size > budget:
            ctx.warn(
                "NESTED_PACKAGE_TOO_LARGE",
                "An embedded object was too large to inspect.",
                f"{part.name}: {part.size} bytes > {budget} bytes",
            )
            findings.append(ProbeFinding(
                part=part.name,
                locator_kind=LocatorKind.BYTE_RANGE,
                locator_value=f"{part.name}#oversized",
                before="(not inspected: exceeds the nested-package budget)",
                severity=Severity.MEDIUM,
                evidence=[f"{part.size} bytes"],
            ))
            continue
        try:
            data = pkg.read_part(part.name)
        except Exception as exc:
            ctx.warn(
                "EMBEDDING_PARSE_FAILED",
                "An embedded object could not be read.",
                f"{part.name}: {exc}",
            )
            continue
        kind = container_kind(data[:8], data)
        if kind is None:
            continue
        findings.extend(_container_findings(data, kind, part.name, part.name, ctx, 0))
    findings.extend(_chart_external_data(pkg, ctx))
    return findings


# -- scrub ----------------------------------------------------------------


def _scrub_nested_doc_props(data: bytes, settings) -> bytes:
    """Apply the ``docProps`` rows to a nested package's property parts.

    Driven by ``probes/docprops.py``'s own ``CORE_PROPERTIES`` /
    ``APP_PROPERTIES`` tables -- the same rows the outer document's report
    and scrub are built from -- so a property added there is covered here
    without anyone remembering to add it twice. This exists at all because
    the outer document's docProps scrub still lives on ``MetadataHardener``
    (``OBJECT_GRAPH_DELEGATES``), which is python-docx and WordprocessingML
    specific, and a nested package is as often an ``.xlsx``.
    """
    from lxml import etree

    from ..xml_utils import _safe_fromstring
    from ._util import APP_PART, CORE_PART, CUSTOM_PART, NS
    from .docprops import APP_PROPERTIES, CORE_PROPERTIES

    def _blank_core(root) -> bool:
        changed = False
        for setting, _probe_id, path, *_rest in CORE_PROPERTIES:
            if not getattr(settings, setting, False):
                continue
            for element in root.findall(path, namespaces=NS):
                if (element.text or "").strip():
                    element.text = ""
                    changed = True
        return changed

    def _blank_app(root) -> bool:
        changed = False
        wanted = {
            name
            for setting, _probe_id, names, *_rest in APP_PROPERTIES
            if getattr(settings, setting, False)
            for name in names
        }
        for element in list(root.iter()):
            if not isinstance(element.tag, str):
                continue
            if element.tag.rpartition("}")[2] in wanted and (element.text or "").strip():
                element.text = ""
                changed = True
        return changed

    def _clear_custom(root) -> bool:
        if not getattr(settings, "clean_custom_properties", False) or not len(root):
            return False
        for child in list(root):
            root.remove(child)
        return True

    handlers = {CORE_PART: _blank_core, APP_PART: _blank_app, CUSTOM_PART: _clear_custom}
    entries: List[Tuple[zipfile.ZipInfo, bytes]] = []
    changed = False
    with zipfile.ZipFile(_bytes_io(data)) as archive:
        for info in archive.infolist():
            payload = archive.read(info.filename)
            handler = handlers.get(info.filename)
            if handler is not None:
                try:
                    root = _safe_fromstring(payload)
                except Exception:
                    root = None
                if root is not None and handler(root):
                    payload = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
                    changed = True
            entries.append((info, payload))
    if not changed:
        return data
    buffer = _bytes_io(b"")
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
        for info, payload in entries:
            out.writestr(info, payload)
    return buffer.getvalue()


def _scrub_nested_bytes(data: bytes, settings, warn) -> Optional[bytes]:
    """Run a nested package through the same rewrite the outer one gets.

    Written to a temp file because ``rewrite_docx_zip`` and
    ``normalize_container`` are path-based, which is also what gives the
    nested package the container normalizer's 1980 timestamps and canonical
    entry order rather than whatever the embedder stamped into it.
    """
    from ..opc.finalize import normalize_container
    from ..zip_postprocess import rewrite_docx_zip

    if current_depth() >= max_nested_depth():
        warn(
            "NESTED_PACKAGE_DEPTH_EXCEEDED",
            "An embedded package was nested deeper than Marcut will scrub.",
            f"depth {current_depth() + 1} > {max_nested_depth()}",
        )
        return None
    if len(data) > max_nested_bytes():
        warn(
            "NESTED_PACKAGE_TOO_LARGE",
            "An embedded package was too large to scrub, so its metadata was left in place.",
            f"{len(data)} bytes > {max_nested_bytes()} bytes",
        )
        return None

    with tempfile.TemporaryDirectory(prefix="marcut_nested_") as directory:
        path = os.path.join(directory, "nested.zip")
        with open(path, "wb") as handle:
            handle.write(_scrub_nested_doc_props(data, settings))
        try:
            with _Deeper():
                rewrite_docx_zip(path, settings)
                if settings.normalize_container:
                    normalize_container(path)
        except Exception as exc:
            warn(
                "EMBEDDING_PARSE_FAILED",
                "An embedded package could not be scrubbed, so its metadata was left in place.",
                str(exc),
            )
            return None
        with open(path, "rb") as handle:
            return handle.read()


_EOCD_SIGNATURE = b"PK\x05\x06"
_EOCD_SIZE = 22
_MAX_ZIP_COMMENT = 0xFFFF


def _recompress_zip(data: bytes) -> Optional[bytes]:
    """The same archive, deflated as hard as possible.

    A scrubbed package is usually smaller than the one it replaces, but not
    always: removing an author can make an entry compress *worse*. Squeezing
    the whole archive at level 9 buys back the few bytes needed to fit it
    into a Compound File's fixed-length ``Package`` stream, without touching
    any entry's content, name, order or timestamp.

    The level has to be passed per entry (F4): ``writestr`` with a
    ``ZipInfo`` takes the method and the level from *that* object, not from
    the ``ZipFile``, so the archive-wide ``compresslevel=9`` was ignored and
    this ran at the default level 6 -- and an entry the embedder had stored
    uncompressed stayed stored, which is the one entry with the most to
    give back. Each entry is written deflated at level 9 instead.
    """
    try:
        with zipfile.ZipFile(_bytes_io(data)) as archive:
            entries = [(info, archive.read(info.filename)) for info in archive.infolist()]
        buffer = _bytes_io(b"")
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
            for info, payload in entries:
                info.compress_type = zipfile.ZIP_DEFLATED
                out.writestr(info, payload, compresslevel=9)
        return buffer.getvalue()
    except Exception:  # pragma: no cover - defensive
        return None


def _fit_zip_to(data: bytes, target: int) -> Optional[bytes]:
    """``data`` as a valid ZIP of exactly ``target`` bytes, or ``None``."""
    padded = _pad_zip_to(data, target)
    if padded is not None:
        return padded
    squeezed = _recompress_zip(data)
    if squeezed is None or len(squeezed) > target:
        return None
    return _pad_zip_to(squeezed, target)


def _pad_zip_to(data: bytes, target: int) -> Optional[bytes]:
    """The same ZIP, padded to exactly ``target`` bytes, or ``None``.

    A scrubbed package is almost always *shorter* than the one it replaces,
    and a Compound File's ``Package`` stream can only be overwritten at the
    same length. A ZIP carries an end-of-central-directory comment of up to
    64 KiB whose content nothing reads, so the difference goes there: the
    result is a byte-for-byte valid archive of exactly the right size,
    which is what lets the nested scrub actually land instead of being
    reported ``NESTED_PACKAGE_NOT_REWRITABLE``.

    ``None`` when it cannot be done honestly: the package grew, the gap is
    larger than a comment can be, the archive already has a comment, or the
    padded result does not open as a ZIP.
    """
    padding = target - len(data)
    if padding == 0:
        return data
    if padding < 0 or padding > _MAX_ZIP_COMMENT:
        return None
    if len(data) < _EOCD_SIZE or data[-_EOCD_SIZE:-_EOCD_SIZE + 4] != _EOCD_SIGNATURE:
        return None
    out = bytearray(data)
    struct.pack_into("<H", out, len(out) - 2, padding)
    out.extend(b"\x20" * padding)
    padded = bytes(out)
    try:
        with zipfile.ZipFile(_bytes_io(padded)) as archive:
            if archive.testzip() is not None:  # pragma: no cover - defensive
                return None
    except Exception:  # pragma: no cover - defensive
        return None
    return padded


class EmbeddingsProbe:
    """Inspect and scrub what lives *inside* an embedded object."""

    spec = ProbeSpec(
        id=PROBE_ID,
        surface=(
            "Embedded objects: OLE property sets, packaged-file paths, nested "
            "Office packages and embedded PDFs"
        ),
        category=Category.IDENTITY,
        default_severity=Severity.HIGH,
        settings=("scrub_nested_packages",),
        scope=Scope.ZIP_STREAM,
        parts=("word/embeddings/", "word/charts/"),
        explanation=(
            "An embedded spreadsheet, presentation, PDF or OLE object is a second "
            "document with its own author, company, timestamps and file paths. "
            "Removing the object is one answer; cleaning what stays is this one."
        ),
    )

    def inspect(self, pkg, ctx: InspectContext) -> List[ProbeFinding]:
        return _inspect(pkg, ctx)

    def apply(self, editor, settings, plan, ctx) -> bool:
        if not getattr(settings, "scrub_nested_packages", False):
            return False
        name = editor.name
        if name.lower().endswith((".xml", ".rels")):
            return False
        data = editor.data
        kind = container_kind(data[:8], data)
        if kind is None:
            return False

        def warn(code: str, message: str, details: str = "") -> None:
            """``ScrubContext.warn`` with this part's name folded in."""
            ctx.warn(code, message, f"{name}: {details}" if details else "")

        if len(data) > max_nested_bytes():
            warn(
                "NESTED_PACKAGE_TOO_LARGE",
                "An embedded object was too large to scrub, so its metadata was left in place.",
                f"{len(data)} bytes > {max_nested_bytes()} bytes",
            )
            ctx.record(
                self.spec.id, Action.UNSUPPORTED, part=name,
                detail="exceeds the nested-package budget", locator_value=f"{name}#{kind}",
            )
            return False

        if kind == "cfb":
            return self._apply_cfb(editor, settings, ctx, warn)
        if kind == "pdf":
            return self._apply_pdf(editor, ctx, warn)
        return self._apply_opc(editor, settings, ctx, warn)

    # -- per container ----------------------------------------------------

    def _apply_cfb(self, editor, settings, ctx, warn) -> bool:
        name = editor.name
        result = cfb.strip(editor.data)
        if result.unsupported is not None:
            warn(
                "EMBEDDING_PARSE_FAILED",
                "An embedded OLE object could not be parsed, so its metadata was left in place.",
                result.unsupported,
            )
            ctx.record(
                self.spec.id, Action.UNSUPPORTED, part=name,
                detail=result.unsupported, locator_value=f"{name}#cfb",
            )
            return False
        data = result.data
        changed = result.changed
        if result.partial:
            warn(
                "EMBEDDING_PARSE_FAILED",
                "Part of an embedded OLE object could not be parsed, so it was left in place.",
                "; ".join(result.partial[:4]),
            )
        package = _package_stream(data)
        if package is not None:
            scrubbed = _scrub_nested_bytes(package, settings, warn)
            if scrubbed is not None and scrubbed != package:
                fitted = _fit_zip_to(scrubbed, len(package))
                replaced = (
                    cfb.replace_stream(data, "Package", fitted)
                    if fitted is not None else None
                )
                if replaced is None:
                    warn(
                        "NESTED_PACKAGE_NOT_REWRITABLE",
                        "A nested package was scrubbed but could not be written back into "
                        "its OLE container, so the original was kept.",
                        f"{len(scrubbed)} bytes cannot be fitted into {len(package)} bytes",
                    )
                    ctx.record(
                        self.spec.id, Action.UNSUPPORTED, part=name,
                        detail="nested package not rewritable in place",
                        locator_value=f"{name}!Package",
                    )
                else:
                    data = replaced
                    changed = True
                    ctx.record(
                        self.spec.id, Action.REPLACED, part=name,
                        detail="nested package scrubbed in place",
                        locator_value=f"{name}!Package",
                    )
        if not changed:
            return False
        editor.data = data
        ctx.record(
            self.spec.id, Action.ANONYMIZED, part=name,
            detail=", ".join(result.removed[:8]) or "nested package scrubbed",
            locator_value=f"{name}#cfb",
        )
        return True

    def _apply_pdf(self, editor, ctx, warn) -> bool:
        name = editor.name
        result = pdf_info.strip(editor.data)
        if result.unsupported is not None:
            warn(
                "EMBEDDING_PARSE_FAILED",
                "An embedded PDF could not be scrubbed, so its metadata was left in place.",
                result.unsupported,
            )
            ctx.record(
                self.spec.id, Action.UNSUPPORTED, part=name,
                detail=result.unsupported, locator_value=f"{name}#pdf",
            )
            return False
        if result.partial:
            warn(
                "EMBEDDING_PARSE_FAILED",
                "An embedded PDF was scrubbed, but part of it was out of reach.",
                "; ".join(result.partial[:4]),
            )
        if not result.changed:
            return False
        editor.data = result.data
        ctx.record(
            self.spec.id, Action.ANONYMIZED, part=name,
            detail=", ".join(result.removed[:8]), locator_value=f"{name}#pdf",
        )
        return True

    def _apply_opc(self, editor, settings, ctx, warn) -> bool:
        name = editor.name
        scrubbed = _scrub_nested_bytes(editor.data, settings, warn)
        if scrubbed is None or scrubbed == editor.data:
            return False
        editor.data = scrubbed
        ctx.record(
            self.spec.id, Action.REPLACED, part=name,
            detail="nested package re-entered and scrubbed",
            locator_value=f"{name}#opc",
        )
        return True


def build_probes() -> List[EmbeddingsProbe]:
    return [EmbeddingsProbe()]
