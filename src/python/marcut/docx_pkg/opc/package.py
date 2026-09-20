"""A read-only OPC package view over a DOCX ZIP.

The inspection-side counterpart to ``zip_postprocess.py``'s write path:
everything the probe registry and the inventory builder need to know about a
package -- part names, content types, the relationship graph, part kinds,
story parts, nested-package candidates -- without ever loading the file into
a ``python-docx`` object graph.

Two hard invariants (see docs/design/metadata_inventory_v2.md):

- **No ``python-docx`` import anywhere under ``opc/``.** This layer is pure
  ``zipfile``/``lxml``, so it can be used on an output file while a
  ``DocxMap`` still holds the input, and so importing it costs nothing.
- **Media bytes are never cached.** ``OpcPart.read()`` returns fresh bytes
  each call and only XML parts under the cache cap are retained, so peak
  memory stays O(largest single part) -- the bound
  ``tests/test_large_docx_performance.py`` pins for the rewrite path.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import zipfile
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Iterable, Iterator, List, NamedTuple, Optional, Set, Tuple

from ..xml_utils import _safe_fromstring
from . import names as part_names
from .refs import iter_r_references


def _env_int(name: str, default: int) -> int:
    """Small local mirror of ``inventory._env_int`` -- ``opc`` must not
    import ``docx_pkg.inventory`` (that would invert the module graph)."""
    try:
        return max(0, int(os.environ.get(name, str(default))))
    except (TypeError, ValueError):
        return default

#: Total bytes of parsed XML retained by one package's part cache.
DEFAULT_XML_CACHE_BYTES = 8 * 1024 * 1024
#: Largest single part that may enter the XML cache.
DEFAULT_XML_PART_MAX_BYTES = 2 * 1024 * 1024
#: Largest single part ``xml_of`` will decompress and parse at all (N2):
#: a decompression-bomb bound checked against ``ZipInfo.file_size`` --
#: which ``zipfile`` reads from the central directory, so this check never
#: inflates the entry -- before ``ZipFile.read`` is ever called. A part
#: over this cap parses as ``None`` and its name is recorded on
#: ``oversized_xml_parts`` rather than being decompressed. Overridable via
#: ``MARCUT_OPC_XML_PARSE_MAX_BYTES``. Lowered from 64 MiB to 16 MiB (N2
#: review): the cap bounds compressed-part *bytes*, not the memory an lxml
#: tree built from them costs, which runs several times the raw byte count
#: (a 50 MB part costs ~350 MB parsed) -- 16 MiB keeps one part's worst case
#: in the tens of MB rather than hundreds.
DEFAULT_XML_PARSE_MAX_BYTES = 16 * 1024 * 1024
#: Cumulative uncompressed bytes one ``OpcPackage`` will decompress and
#: parse (or raw-read via ``_read_optional``) across *all* of its parts put
#: together (N2): the per-part cap alone still lets many parts just under
#: it add up to an unbounded total. Checked and reserved by
#: ``_reserve_parse_budget`` before any read; a part that would push the
#: running total over this cap is refused exactly like an over-the-per-part-
#: cap part -- ``None``/skipped and recorded on ``oversized_xml_parts`` --
#: even though it would have fit the per-part cap alone. Overridable via
#: ``MARCUT_OPC_XML_PARSE_TOTAL_MAX_BYTES``.
DEFAULT_XML_PARSE_TOTAL_MAX_BYTES = 64 * 1024 * 1024

CONTENT_TYPES_PART = "[Content_Types].xml"
ROOT_RELS_PART = "_rels/.rels"

_CT_NAMESPACE = "http://schemas.openxmlformats.org/package/2006/content-types"
_REL_NAMESPACE = "http://schemas.openxmlformats.org/package/2006/relationships"

#: Content types of the parts the redaction pipeline treats as "story" text.
STORY_CONTENT_TYPE_SUFFIXES = (
    "wordprocessingml.document.main+xml",
    "wordprocessingml.template.main+xml",
    "wordprocessingml.header+xml",
    "wordprocessingml.footer+xml",
    "wordprocessingml.footnotes+xml",
    "wordprocessingml.endnotes+xml",
    "wordprocessingml.comments+xml",
)

#: Extensions of parts that may themselves be OPC or CFB containers.
NESTED_PACKAGE_EXTENSIONS = ("bin", "docx", "dotx", "xlsx", "xlsm", "pptx", "emf", "wmf")


class PartKind(str, Enum):
    """Coarse classification of a package part, by role rather than format."""

    CONTENT_TYPES = "content_types"
    RELATIONSHIPS = "relationships"
    DOC_PROPS = "doc_props"
    THUMBNAIL = "thumbnail"
    DOCUMENT = "document"
    STORY = "story"
    SETTINGS = "settings"
    STYLES = "styles"
    NUMBERING = "numbering"
    FONT_TABLE = "font_table"
    WEB_SETTINGS = "web_settings"
    THEME = "theme"
    COMMENTS = "comments"
    PEOPLE = "people"
    GLOSSARY = "glossary"
    CHART = "chart"
    DIAGRAM = "diagram"
    CUSTOM_XML = "custom_xml"
    MEDIA = "media"
    EMBEDDING = "embedding"
    EMBEDDED_FONT = "embedded_font"
    VBA = "vba"
    ACTIVEX = "activex"
    PRINTER_SETTINGS = "printer_settings"
    SIGNATURE = "signature"
    INK = "ink"
    VERSIONS = "versions"
    WEB_EXTENSION = "web_extension"
    LABEL_INFO = "label_info"
    TRASH = "trash"
    OTHER = "other"


def classify_part(name: str) -> PartKind:
    """Classify a part by its (normalized, lower-cased) name."""
    key = part_names.part_key(name)
    if not key:
        return PartKind.OTHER
    if key == CONTENT_TYPES_PART.lower():
        return PartKind.CONTENT_TYPES
    if key.endswith(".rels"):
        return PartKind.RELATIONSHIPS
    if key.startswith("[trash]/") or key.startswith("__macosx/"):
        return PartKind.TRASH
    if key.startswith("docprops/thumbnail"):
        return PartKind.THUMBNAIL
    if key.startswith("docprops/"):
        return PartKind.DOC_PROPS
    if key.startswith("docmetadata/labelinfo"):
        return PartKind.LABEL_INFO
    if key.startswith("customxml/"):
        return PartKind.CUSTOM_XML
    if key.startswith("_xmlsignatures/"):
        return PartKind.SIGNATURE
    if key.startswith("word/media/"):
        return PartKind.MEDIA
    if key.startswith("word/embeddings/"):
        return PartKind.EMBEDDING
    if key.startswith("word/fonts/"):
        return PartKind.EMBEDDED_FONT
    if key.startswith("word/charts/"):
        return PartKind.CHART
    if key.startswith("word/diagrams/"):
        return PartKind.DIAGRAM
    if key.startswith("word/theme/"):
        return PartKind.THEME
    if key.startswith("word/glossary/"):
        return PartKind.GLOSSARY
    if key.startswith("word/webextensions/") or key.startswith("word/taskpanes"):
        return PartKind.WEB_EXTENSION
    if key.startswith("word/activex/") or key.startswith("word/controls/"):
        return PartKind.ACTIVEX
    if key.startswith("word/printersettings"):
        return PartKind.PRINTER_SETTINGS
    if key.startswith("word/ink"):
        return PartKind.INK
    if key.startswith("word/versions"):
        return PartKind.VERSIONS
    if key.startswith("word/people"):
        return PartKind.PEOPLE
    if key.startswith("word/comments"):
        return PartKind.COMMENTS
    if key.startswith("word/vbaproject") or key.endswith(".bin") and "vba" in key:
        return PartKind.VBA
    if key == "word/document.xml":
        return PartKind.DOCUMENT
    if key == "word/settings.xml":
        return PartKind.SETTINGS
    if key in ("word/styles.xml", "word/styleswitheffects.xml"):
        return PartKind.STYLES
    if key == "word/numbering.xml":
        return PartKind.NUMBERING
    if key == "word/fonttable.xml":
        return PartKind.FONT_TABLE
    if key == "word/websettings.xml":
        return PartKind.WEB_SETTINGS
    if key.startswith(("word/header", "word/footer", "word/footnotes", "word/endnotes")):
        return PartKind.STORY
    return PartKind.OTHER


@dataclass(frozen=True)
class ZipMeta:
    """The ZIP-entry metadata of a part (a fingerprint surface of its own)."""

    date_time: Tuple[int, int, int, int, int, int]
    create_system: int
    create_version: int
    extract_version: int
    compress_type: int
    compress_size: int
    file_size: int
    crc: int
    external_attr: int
    extra_bytes: int
    comment_bytes: int
    flag_bits: int

    def as_dict(self) -> Dict[str, Any]:
        return {
            "date_time": list(self.date_time),
            "create_system": self.create_system,
            "create_version": self.create_version,
            "extract_version": self.extract_version,
            "compress_type": self.compress_type,
            "compress_size": self.compress_size,
            "file_size": self.file_size,
            "crc": self.crc,
            "external_attr": self.external_attr,
            "extra_bytes": self.extra_bytes,
            "comment_bytes": self.comment_bytes,
            "flag_bits": self.flag_bits,
        }


def _zip_meta(info: zipfile.ZipInfo) -> ZipMeta:
    return ZipMeta(
        date_time=tuple(info.date_time),
        create_system=info.create_system,
        create_version=info.create_version,
        extract_version=info.extract_version,
        compress_type=info.compress_type,
        compress_size=info.compress_size,
        file_size=info.file_size,
        crc=info.CRC,
        external_attr=info.external_attr,
        extra_bytes=len(info.extra or b""),
        comment_bytes=len(info.comment or b""),
        flag_bits=info.flag_bits,
    )


class Relationship(NamedTuple):
    """One relationship, with its source part and resolved internal target."""

    source_part: str
    rels_path: str
    r_id: str
    reltype: str
    target: str
    target_mode: str
    resolved: Optional[str]

    @property
    def is_external(self) -> bool:
        return self.target_mode == "External"


class ContentTypes:
    """``[Content_Types].xml``: extension defaults plus per-part overrides."""

    def __init__(self, defaults: Dict[str, str], overrides: Dict[str, str]):
        self.defaults = defaults
        self.overrides = overrides

    @classmethod
    def parse(cls, xml_bytes: Optional[bytes]) -> "ContentTypes":
        defaults: Dict[str, str] = {}
        overrides: Dict[str, str] = {}
        if not xml_bytes:
            return cls(defaults, overrides)
        try:
            root = _safe_fromstring(xml_bytes)
        except Exception:
            return cls(defaults, overrides)
        for element in root:
            tag = element.tag if isinstance(element.tag, str) else ""
            local = tag.rpartition("}")[2]
            if local == "Default":
                extension = (element.get("Extension") or "").lower()
                if extension:
                    defaults[extension] = element.get("ContentType") or ""
            elif local == "Override":
                name = part_names.part_key(element.get("PartName") or "")
                if name:
                    overrides[name] = element.get("ContentType") or ""
        return cls(defaults, overrides)

    def content_type_for(self, part_name: str) -> str:
        key = part_names.part_key(part_name)
        if key in self.overrides:
            return self.overrides[key]
        return self.defaults.get(part_names.extension_of(part_name), "")

    def has_override(self, part_name: str) -> bool:
        return part_names.part_key(part_name) in self.overrides


class RelGraph:
    """Every relationship in the package, indexed by source part and id."""

    def __init__(self, relationships: Iterable[Relationship]):
        self._relationships: List[Relationship] = list(relationships)
        self._by_source: Dict[str, List[Relationship]] = {}
        for rel in self._relationships:
            self._by_source.setdefault(part_names.part_key(rel.source_part), []).append(rel)

    def __iter__(self) -> Iterator[Relationship]:
        return iter(self._relationships)

    def __len__(self) -> int:
        return len(self._relationships)

    def for_source(self, part_name: str) -> List[Relationship]:
        return list(self._by_source.get(part_names.part_key(part_name), []))

    def by_id(self, part_name: str, r_id: str) -> Optional[Relationship]:
        for rel in self._by_source.get(part_names.part_key(part_name), []):
            if rel.r_id == r_id:
                return rel
        return None

    def external(self) -> List[Relationship]:
        return [rel for rel in self._relationships if rel.is_external]

    def of_type(self, *type_substrings: str) -> List[Relationship]:
        return [
            rel for rel in self._relationships
            if any(token in rel.reltype for token in type_substrings)
        ]

    def referenced_parts(self) -> set:
        return {
            part_names.part_key(rel.resolved)
            for rel in self._relationships
            if rel.resolved
        }


class OpcPart:
    """A single package part. Bytes are read on demand, never held."""

    __slots__ = ("name", "content_type", "kind", "zip_meta", "_package", "_sha256")

    def __init__(self, name: str, content_type: str, kind: PartKind, zip_meta: ZipMeta, package: "OpcPackage"):
        self.name = name
        self.content_type = content_type
        self.kind = kind
        self.zip_meta = zip_meta
        self._package = package
        self._sha256: Optional[str] = None

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<OpcPart {self.name} kind={self.kind.value} size={self.size}>"

    @property
    def size(self) -> int:
        return self.zip_meta.file_size

    @property
    def is_xml(self) -> bool:
        name = self.name.lower()
        return name.endswith((".xml", ".rels")) or self.content_type.endswith("+xml")

    @property
    def is_media(self) -> bool:
        return self.kind in (PartKind.MEDIA, PartKind.THUMBNAIL, PartKind.EMBEDDED_FONT)

    def read(self) -> bytes:
        """Return the part's bytes. Never cached -- call sparingly on media."""
        return self._package.read_part(self.name)

    @property
    def sha256(self) -> str:
        """Streamed SHA-256 of the part's bytes (the digest is cached, the bytes are not)."""
        if self._sha256 is None:
            self._sha256 = self._package.sha256_of(self.name)
        return self._sha256

    def xml(self):
        """Parsed XML root, or ``None`` when the part is not parseable XML.

        Results come from the package's bounded cache: a part larger than the
        per-part cap, or one arriving after the total cap is reached, is
        parsed fresh and discarded rather than retained.
        """
        return self._package.xml_of(self.name)


class OpcPackage:
    """Read-only view of a DOCX package.

    Use as a context manager (``with OpcPackage.open(path) as pkg:``) so the
    underlying ``ZipFile`` is closed deterministically.
    """

    def __init__(
        self,
        zip_file: zipfile.ZipFile,
        *,
        source: str = "",
        xml_cache_bytes: int = DEFAULT_XML_CACHE_BYTES,
        xml_part_max_bytes: int = DEFAULT_XML_PART_MAX_BYTES,
        xml_parse_max_bytes: Optional[int] = None,
        xml_parse_total_max_bytes: Optional[int] = None,
    ):
        self._zip = zip_file
        self.source = source
        self._xml_cache_bytes = max(0, xml_cache_bytes)
        self._xml_part_max_bytes = max(0, xml_part_max_bytes)
        self._xml_parse_max_bytes = (
            xml_parse_max_bytes
            if xml_parse_max_bytes is not None
            else _env_int("MARCUT_OPC_XML_PARSE_MAX_BYTES", DEFAULT_XML_PARSE_MAX_BYTES)
        )
        self._xml_parse_total_max_bytes = (
            xml_parse_total_max_bytes
            if xml_parse_total_max_bytes is not None
            else _env_int(
                "MARCUT_OPC_XML_PARSE_TOTAL_MAX_BYTES", DEFAULT_XML_PARSE_TOTAL_MAX_BYTES
            )
        )
        self._xml_cache: Dict[str, Any] = {}
        self._xml_cache_used = 0
        self._duplicate_names: List[str] = []
        self._oversized_xml_parts: List[str] = []
        self._parsed_bytes_used = 0
        self._pinned_parts: Set[str] = set()

        infos: Dict[str, zipfile.ZipInfo] = {}
        for info in self._zip.infolist():
            if info.filename.endswith("/"):
                continue
            if info.filename in infos:
                self._duplicate_names.append(info.filename)
            infos[info.filename] = info  # last occurrence wins, as the rewrite does
        self._infos = infos

        self.content_types = ContentTypes.parse(self._read_optional(CONTENT_TYPES_PART))
        self._parts: Dict[str, OpcPart] = {}
        for name, info in infos.items():
            self._parts[name] = OpcPart(
                name=name,
                content_type=self.content_types.content_type_for(name),
                kind=classify_part(name),
                zip_meta=_zip_meta(info),
                package=self,
            )
        self.rels = RelGraph(self._parse_relationships())

    # -- construction -----------------------------------------------------

    @classmethod
    def open(cls, path: str, **kwargs) -> "OpcPackage":
        return cls(zipfile.ZipFile(path, "r"), source=os.fspath(path), **kwargs)

    @classmethod
    def from_bytes(cls, data: bytes, *, source: str = "<bytes>", **kwargs) -> "OpcPackage":
        return cls(zipfile.ZipFile(io.BytesIO(data), "r"), source=source, **kwargs)

    def close(self) -> None:
        self._xml_cache.clear()
        self._xml_cache_used = 0
        try:
            self._zip.close()
        except Exception:
            pass

    def __enter__(self) -> "OpcPackage":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # -- part access ------------------------------------------------------

    @property
    def parts(self) -> Dict[str, OpcPart]:
        return self._parts

    @property
    def part_names(self) -> List[str]:
        return list(self._parts)

    @property
    def duplicate_entry_names(self) -> List[str]:
        return list(self._duplicate_names)

    @property
    def xml_parse_max_bytes(self) -> int:
        """The per-part cap ``xml_of``/``_read_optional`` enforce (0 means
        no cap). Public so callers deciding whether to even attempt a
        separate, unbounded read of a story part (N7) can check the same
        bound without reaching into a private attribute."""
        return self._xml_parse_max_bytes

    @property
    def oversized_xml_parts(self) -> List[str]:
        """Names of parts ``xml_of`` refused to parse because their
        uncompressed size exceeds ``xml_parse_max_bytes`` (N2)."""
        return list(self._oversized_xml_parts)

    @property
    def total_bytes(self) -> int:
        return sum(part.size for part in self._parts.values())

    def part(self, name: str) -> Optional[OpcPart]:
        direct = self._parts.get(name)
        if direct is not None:
            return direct
        key = part_names.part_key(name)
        for part in self._parts.values():
            if part_names.part_key(part.name) == key:
                return part
        return None

    def has_part(self, name: str) -> bool:
        return self.part(name) is not None

    def parts_of_kind(self, *kinds: PartKind) -> List[OpcPart]:
        wanted = set(kinds)
        return [part for part in self._parts.values() if part.kind in wanted]

    def parts_with_prefix(self, prefix: str) -> List[OpcPart]:
        lowered = prefix.lower()
        return [
            part for part in self._parts.values()
            if part_names.part_key(part.name).startswith(lowered)
        ]

    def read_part(self, name: str) -> bytes:
        part = self.part(name)
        target = part.name if part is not None else name
        return self._zip.read(target)

    def read_head(self, name: str, max_bytes: int) -> bytes:
        """The first ``max_bytes`` of a part, decompressed only that far.

        Unlike ``read_part`` (which always inflates the whole entry via
        ``ZipFile.read``), this streams through ``ZipFile.open`` and stops
        as soon as it has enough -- for callers (deep-explorer text
        excerpts) that only ever want a small bounded prefix of a part that
        could otherwise be arbitrarily large.
        """
        part = self.part(name)
        target = part.name if part is not None else name
        with self._zip.open(target, "r") as handle:
            return handle.read(max_bytes)

    def _reserve_parse_budget(self, name: str, size: int) -> bool:
        """True iff ``size`` uncompressed bytes of part ``name`` may be
        decompressed/parsed under both the per-part cap
        (``xml_parse_max_bytes``) and the cumulative per-package cap
        (``xml_parse_total_max_bytes``) (N1/N2). Records ``name`` on
        ``oversized_xml_parts`` and returns ``False`` otherwise -- the one
        place every raw or parsed read of an XML-ish part must go through
        *before* calling ``ZipFile.read``/``ZipFile.open``, so a 300 MB
        ``.rels`` or ``[Content_Types].xml`` is refused exactly like an
        oversized ``document.xml`` (N1) instead of being read unconditionally
        by ``_read_optional``."""
        if self._xml_parse_max_bytes and size > self._xml_parse_max_bytes:
            if name not in self._oversized_xml_parts:
                self._oversized_xml_parts.append(name)
            return False
        if (
            self._xml_parse_total_max_bytes
            and self._parsed_bytes_used + size > self._xml_parse_total_max_bytes
        ):
            if name not in self._oversized_xml_parts:
                self._oversized_xml_parts.append(name)
            return False
        self._parsed_bytes_used += size
        return True

    def _read_optional(self, name: str) -> Optional[bytes]:
        """A best-effort raw read of ``name``, bounded exactly like
        ``xml_of`` (N1): used for ``[Content_Types].xml`` and every
        ``.rels`` part, which are read here (at construction, and by
        ``_parse_relationships``) *before* ``OpcPart`` objects exist, so
        the size check goes against the raw ``ZipInfo.file_size`` from the
        central directory rather than a part's cached size."""
        info = self._infos.get(name)
        if info is not None and not self._reserve_parse_budget(name, info.file_size):
            return None
        try:
            return self._zip.read(name)
        except Exception:
            return None

    def read_part_bounded(self, name: str) -> Optional[bytes]:
        """Like ``read_part``, but refuses (returning ``None``, recording
        ``name`` on ``oversized_xml_parts``) a part over the parse budget
        instead of decompressing it unconditionally. The bounded
        counterpart callers that need raw bytes (rather than a parsed XML
        tree) -- e.g. ``opc/validate.py``'s content-types/rels well-
        formedness checks -- should use in place of ``read_part`` (N1)."""
        part = self.part(name)
        target = part.name if part is not None else name
        info = self._infos.get(target)
        if info is not None and not self._reserve_parse_budget(target, info.file_size):
            return None
        try:
            return self._zip.read(target)
        except Exception:
            return None

    def sha256_of(self, name: str, *, chunk_size: int = 256 * 1024) -> str:
        """SHA-256 of a part, streamed so media never lands in memory whole."""
        part = self.part(name)
        target = part.name if part is not None else name
        digest = hashlib.sha256()
        with self._zip.open(target, "r") as handle:
            while True:
                chunk = handle.read(chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    def cached_xml_of(self, name: str):
        """The parsed root for ``name`` iff it is already in the bounded
        cache -- ``None`` on a cache miss, without parsing or reading the
        part. F12: lets a second pass (e.g. the software-fingerprint scan)
        reuse work a probe already paid for, instead of re-parsing (via
        ``xml_of``) or re-reading (via ``read_part``) every part again."""
        part = self.part(name)
        if part is None:
            return None
        return self._xml_cache.get(part.name)

    def xml_of(self, name: str):
        """Parse a part as XML, honoring the bounded cache. ``None`` on
        failure -- including a part whose uncompressed size (N2, read from
        the central directory's ``ZipInfo.file_size``, never by inflating
        it) exceeds ``xml_parse_max_bytes``, which is recorded on
        :attr:`oversized_xml_parts` rather than decompressed and parsed.
        A small compressed part can inflate to hundreds of megabytes; this
        guard runs before ``ZipFile.read`` so that amplification is never
        paid for."""
        part = self.part(name)
        if part is None or not part.is_xml:
            return None
        cached = self._xml_cache.get(part.name)
        if cached is not None:
            return cached
        if not self._reserve_parse_budget(part.name, part.size):
            return None
        try:
            data = self._zip.read(part.name)
        except Exception:
            return None
        try:
            root = _safe_fromstring(data)
        except Exception:
            return None
        if part.name in self._pinned_parts or (
            part.size <= self._xml_part_max_bytes
            and self._xml_cache_used + part.size <= self._xml_cache_bytes
        ):
            self._xml_cache[part.name] = root
            self._xml_cache_used += part.size
        return root

    @contextlib.contextmanager
    def pinned_parts(self, names: Iterable[str]) -> Iterator[None]:
        """Force ``xml_of`` results for ``names`` to enter (and stay in)
        the cache for the duration of this context, regardless of
        ``xml_part_max_bytes`` (N4): a multi-pass caller like
        ``build_inventory`` (every probe, plus the software-fingerprint
        scan) or ``validate_package`` (content checks, then story-reference
        checks) otherwise re-decompresses and re-parses a large
        ``document.xml`` on every single pass, since a part over the 2 MiB
        default part-cache cap never gets cached at all. Parses each pinned
        part once on first access within the context (still subject to the
        parse-budget caps above); evicts the entries added here on exit so
        a long-lived ``OpcPackage`` does not keep an oversized part cached
        forever after the one call that needed it."""
        added = [name for name in names if name not in self._pinned_parts]
        self._pinned_parts.update(added)
        try:
            yield
        finally:
            for name in added:
                self._pinned_parts.discard(name)
                part = self.part(name)
                if part is not None and part.size > self._xml_part_max_bytes:
                    if self._xml_cache.pop(part.name, None) is not None:
                        self._xml_cache_used = max(0, self._xml_cache_used - part.size)

    def memoizable_parts(self) -> List[str]:
        """Parts worth pinning (via :meth:`pinned_parts`) for the lifetime
        of one multi-pass caller: the story parts plus ``settings.xml``/
        ``styles.xml``, which every probe or integrity check reads
        repeatedly regardless of size (N4)."""
        names = {part.name for part in self.story_parts()}
        for extra in ("word/settings.xml", "word/styles.xml"):
            if self.has_part(extra):
                names.add(extra)
        return sorted(names)

    # -- structure --------------------------------------------------------

    def _parse_relationships(self) -> List[Relationship]:
        relationships: List[Relationship] = []
        for name in self._parts:
            if not name.lower().endswith(".rels"):
                continue
            data = self._read_optional(name)
            if not data:
                continue
            try:
                root = _safe_fromstring(data)
            except Exception:
                continue
            source = part_names.rels_source_part(name)
            for element in root:
                tag = element.tag if isinstance(element.tag, str) else ""
                if tag.rpartition("}")[2] != "Relationship":
                    continue
                target = element.get("Target") or ""
                mode = element.get("TargetMode") or ""
                resolved = None
                if mode != "External" and target:
                    resolved = part_names.normalize_part_name(
                        part_names.resolve_target(name, target)
                    )
                relationships.append(Relationship(
                    source_part=source,
                    rels_path=name,
                    r_id=element.get("Id") or "",
                    reltype=element.get("Type") or "",
                    target=target,
                    target_mode=mode,
                    resolved=resolved,
                ))
        return relationships

    def story_parts(self) -> List[OpcPart]:
        """Parts holding document text (body, headers/footers, notes, comments).

        Selected by content type where one is declared, falling back to the
        part kind so a package with a missing/blank ``[Content_Types].xml``
        still yields its stories.
        """
        selected: List[OpcPart] = []
        for part in self._parts.values():
            content_type = part.content_type
            if content_type and content_type.endswith(STORY_CONTENT_TYPE_SUFFIXES):
                selected.append(part)
            elif not content_type and part.kind in (
                PartKind.DOCUMENT, PartKind.STORY, PartKind.COMMENTS
            ):
                selected.append(part)
        selected.sort(key=lambda p: (p.kind is not PartKind.DOCUMENT, p.name))
        return selected

    def nested_candidates(self) -> List[OpcPart]:
        """Parts that may themselves contain a package (OLE ``.bin``, embedded Office files)."""
        candidates = [
            part for part in self._parts.values()
            if part_names.extension_of(part.name) in NESTED_PACKAGE_EXTENSIONS
            and part.kind in (PartKind.EMBEDDING, PartKind.MEDIA, PartKind.OTHER, PartKind.VBA)
        ]
        candidates.sort(key=lambda p: p.name)
        return candidates

    def r_references(self, part: OpcPart) -> List[Tuple[str, str, str]]:
        """All ``r:*`` references in an XML part as ``(tag, attribute, rId)``."""
        root = self.xml_of(part.name)
        if root is None:
            return []
        return [tuple(ref) for ref in iter_r_references(root)]

    def dangling_references(self) -> List[Tuple[str, str]]:
        """``(part, rId)`` pairs whose relationship does not exist."""
        dangling: List[Tuple[str, str]] = []
        for part in self._parts.values():
            if not part.is_xml or part.kind is PartKind.RELATIONSHIPS:
                continue
            known = {rel.r_id for rel in self.rels.for_source(part.name)}
            for _tag, _attr, r_id in self.r_references(part):
                if r_id not in known:
                    dangling.append((part.name, r_id))
        return dangling

    def orphaned_parts(self) -> List[str]:
        """Parts no relationship points at (excluding rels/content-types)."""
        referenced = self.rels.referenced_parts()
        orphans = []
        for part in self._parts.values():
            if part.kind in (PartKind.CONTENT_TYPES, PartKind.RELATIONSHIPS):
                continue
            if part_names.part_key(part.name) not in referenced:
                orphans.append(part.name)
        return sorted(orphans)
