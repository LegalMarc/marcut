"""The residual scan: did any identity token actually survive the scrub? (P7)

Every other part of this package reasons about *surfaces* -- this element,
that attribute, this ZIP entry. The residual scan reasons about *bytes*: it
takes the identity tokens the inventory found in the **input** and looks
for them anywhere in the **output**, XML and binary alike, without caring
which probe was supposed to have removed them. It is the check that catches
a surface nobody thought of, which is exactly the class of leak a
metadata-removal tool exists to prevent.

Two halves:

``build_token_set`` turns a pre-scrub inventory into a de-duplicated,
classified token set. Tokens are deliberately conservative -- a minimum
length of four characters, a stoplist built from ``excluded-words.txt``
plus common English plus every OOXML element/attribute local name -- because
a false positive here reads as "Marcut failed to clean your document" and
costs far more trust than it buys (R7).

``scan_residuals`` walks a package looking for them: XML parts element by
element (text, tail and every attribute value, located by xpath) and binary
parts as both ASCII and UTF-16LE over an overlapping window, recursing into
nested packages. Every read is bounded -- per part and in total -- so the
scan can never be the thing that blows the memory budget on a media-heavy
document.

A token whose controlling setting is *disabled* is still scanned for, but
its hits are ``info`` severity and flagged ``expected_preserved``: the user
asked for that value to stay, and saying "residual" about it would be
wrong. Only a token whose setting was on and which is still there is a real
failure, and those raise ``RESIDUAL_IDENTITY_TOKENS_FOUND`` and the
``RESIDUAL_AFTER_SCRUB`` forensic finding.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import regex

from ..inventory_schema import Locator, LocatorKind, Residual, Severity
from .opc.package import OpcPackage
from .probes._util import is_rsid_attribute
from .probes.registry import REGISTRY

__all__ = [
    "Token",
    "TokenSet",
    "ResidualLimits",
    "build_token_set",
    "scan_residuals",
]

#: Minimum length for a name/org/username token. Shorter than this and the
#: token matches half the OOXML vocabulary (R7).
MIN_TOKEN_CHARS = 4
#: Minimum length for a path or URL token.
MIN_PATH_CHARS = 8
#: Overlap between successive windows of a binary part, so a token that
#: straddles a window boundary is still found.
WINDOW_OVERLAP = 64 * 1024

_GUID_RE = regex.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_WORD_SPLIT_RE = regex.compile(r"[^\p{L}\p{N}]+", regex.UNICODE)
#: The structural rsid check uses the one predicate the hardener and the
#: stream probe share (``probes/_util.is_rsid_attribute``), so a
#: foreign-namespace lookalike the scrub deliberately keeps is not a residual.

_USER_DIR_MARKERS = ("\\users\\", "/users/", "/home/", "%userprofile%\\", "%userprofile%/")

#: Words that are never an identity on their own, on top of the two lists
#: below: Office's own vocabulary and the roles a metadata surface names.
_BUILTIN_STOPWORDS = frozenset({
    "microsoft", "office", "word", "normal", "default", "author", "user",
    "admin", "document",
})

#: A small built-in English list. Deliberately short: ``excluded-words.txt``
#: is the project's real domain stoplist and this only has to cover the
#: function words a person's display name might contain.
_ENGLISH_STOPWORDS = frozenset({
    "about", "above", "after", "again", "against", "also", "because", "been",
    "before", "being", "below", "between", "both", "cannot", "could", "does",
    "doing", "down", "during", "each", "either", "from", "further", "have",
    "having", "here", "into", "itself", "more", "most", "must", "neither",
    "only", "other", "over", "same", "should", "some", "such", "than", "that",
    "their", "them", "then", "there", "these", "they", "this", "those",
    "through", "under", "until", "very", "were", "what", "when", "where",
    "which", "while", "will", "with", "would", "your",
})


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, str(default))))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class ResidualLimits:
    """Byte and count caps for one scan."""

    max_part_bytes: int = 8 * 1024 * 1024
    max_total_bytes: int = 64 * 1024 * 1024
    max_residuals: int = 500
    max_nested_depth: int = 2

    @classmethod
    def from_env(cls, *, max_residuals: Optional[int] = None) -> "ResidualLimits":
        return cls(
            max_part_bytes=_env_int("MARCUT_RESIDUAL_SCAN_MAX_PART_BYTES", 8 * 1024 * 1024),
            max_total_bytes=_env_int("MARCUT_RESIDUAL_SCAN_MAX_BYTES", 64 * 1024 * 1024),
            max_residuals=(
                max_residuals if max_residuals is not None
                else _env_int("MARCUT_INVENTORY_MAX_RESIDUALS", 500)
            ),
            max_nested_depth=_env_int("MARCUT_NESTED_PACKAGE_MAX_DEPTH", 2),
        )


@dataclass(frozen=True)
class Token:
    """One string to look for, and what it means if it is found."""

    text: str
    token_class: str
    setting: Optional[str] = None
    setting_enabled: bool = True
    identity_ref: Optional[str] = None

    @property
    def expected_preserved(self) -> bool:
        """A token whose setting is off is *meant* to survive."""
        return self.setting is not None and not self.setting_enabled

    @property
    def severity(self) -> Severity:
        return Severity.INFO if self.expected_preserved else Severity.HIGH


#: Lower is more conservative: report it rather than explain it away.
_SEVERITY_RANK = {
    "critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4,
}


#: Tie-break for two tokens that share a text and are equally conservative
#: (P7-N3). ``Token.severity`` is derived from ``expected_preserved``
#: alone, so it is *always* equal once the first key is -- which left the
#: winner decided by insertion order, i.e. by the order ``build_token_set``
#: happens to walk identities, locations and correlation ids. Lower wins.
#: A structural class (a path, a URL, an email address, a guid) is
#: preferred over a word-shaped one: those texts match a hit for a
#: structural reason, and their locator and explanation say something the
#: reader can act on, where "person"/"org" on the same bytes says only
#: that a word matched.
_TOKEN_CLASS_RANK = {
    "path": 0, "url": 1, "email": 2, "guid": 3, "username": 4,
    "person": 5, "org": 6,
}


def _conservativeness(token: "Token") -> Tuple[bool, int, int]:
    return (
        token.expected_preserved,
        _SEVERITY_RANK.get(getattr(token.severity, "value", ""), 9),
        _TOKEN_CLASS_RANK.get(token.token_class, 9),
    )


@dataclass
class TokenSet:
    """The tokens to look for, plus the one compiled pattern that finds them."""

    tokens: Tuple[Token, ...] = ()
    #: Whether ``clean_rsids`` was on, which makes a surviving ``rsid*``
    #: attribute a structural residual regardless of any token.
    check_rsids: bool = False
    _pattern: Any = field(default=None, repr=False)
    _by_text: Dict[str, Token] = field(default_factory=dict, repr=False)

    def __bool__(self) -> bool:
        return bool(self.tokens) or self.check_rsids

    def __len__(self) -> int:
        return len(self.tokens)

    def compile(self) -> None:
        """Build the single alternation every scan runs.

        One pattern over all tokens rather than one pass per token: a
        document with two hundred tokens would otherwise be two hundred
        passes over every part.
        """
        # F7: two tokens can share a text and differ in class and in the
        # setting that governs them (an org name that is also a UNC host,
        # a guid reported by two surfaces). The lookup is by text, so the
        # *most conservative* of them has to win: a token whose setting is
        # on outranks one that is expected to survive, and a higher
        # severity outranks a lower one. Keeping whichever happened to be
        # inserted last would let a disabled setting silence a hit the
        # user did ask to have removed.
        #
        # N3: severity cannot discriminate between two tokens that are
        # equal on the first key -- it is derived from that key -- so the
        # class breaks the tie (``_TOKEN_CLASS_RANK``) instead of
        # insertion order.
        self._by_text = {}
        for token in self.tokens:
            key = token.text.lower()
            existing = self._by_text.get(key)
            if existing is None or _conservativeness(token) < _conservativeness(existing):
                self._by_text[key] = token
        if not self.tokens:
            self._pattern = None
            return
        # Longest first so an alternation prefers the most specific match
        # (``leak.quinn@example.test`` over ``quinn``).
        ordered = sorted({token.text for token in self.tokens}, key=len, reverse=True)
        body = "|".join(regex.escape(text) for text in ordered)
        # ``\b`` on each side where the token starts/ends with a word
        # character; a path like ``\\HOST\share`` has no word boundary at
        # its start, so the guard is applied conditionally.
        self._pattern = regex.compile(
            rf"(?<![\p{{L}}\p{{N}}])(?:{body})(?![\p{{L}}\p{{N}}])",
            regex.IGNORECASE | regex.UNICODE,
        )

    def find(self, haystack: str) -> List[Tuple[Token, int]]:
        """``(token, offset)`` for every token occurrence in ``haystack``."""
        if self._pattern is None or not haystack:
            return []
        hits: List[Tuple[Token, int]] = []
        for match in self._pattern.finditer(haystack):
            token = self._by_text.get(match.group(0).lower())
            if token is not None:
                hits.append((token, match.start()))
        return hits


# --------------------------------------------------------------------------
# Token construction
# --------------------------------------------------------------------------

_STOPLIST_CACHE: Optional[frozenset] = None


def _excluded_words() -> Set[str]:
    """Every word appearing in ``excluded-words.txt``, lowercased.

    Multi-word entries are split: the file's job there is to exclude the
    phrase from redaction, and for the residual scan each of its words is
    equally unusable as an identity token.
    """
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "excluded-words.txt")
    words: Set[str] = set()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                for word in _WORD_SPLIT_RE.split(line.lower()):
                    if word:
                        words.add(word)
    except OSError:
        pass
    return words


def _ooxml_local_names() -> Set[str]:
    """Element/attribute local names a residual token must never be.

    Derived from the probe registry's own vocabulary rather than a hand
    list, so it tracks the surfaces the package actually knows about:
    every dotted segment of every probe id, plus every setting name's
    words.
    """
    names: Set[str] = set()
    for probe in REGISTRY:
        for segment in probe.spec.id.split("."):
            names.add(segment.lower())
        for setting in probe.spec.settings:
            for word in setting.split("_"):
                names.add(word.lower())
    return names


def stoplist() -> frozenset:
    """The union of every stoplist source, cached for the process."""
    global _STOPLIST_CACHE
    if _STOPLIST_CACHE is None:
        _STOPLIST_CACHE = frozenset(
            _excluded_words()
            | _ooxml_local_names()
            | set(_ENGLISH_STOPWORDS)
            | set(_BUILTIN_STOPWORDS)
        )
    return _STOPLIST_CACHE


def _usable(word: str, minimum: int = MIN_TOKEN_CHARS) -> bool:
    word = (word or "").strip()
    if len(word) < minimum or word.lower() in stoplist():
        return False
    # A bare number is a year, a count or an id fragment, never a name.
    return not word.isdigit()


#: The setting that actually decides whether a Microsoft Information
#: Protection label survives. ``docprops.custom.typed`` reports the label's
#: properties under ``clean_custom_properties``, but that setting
#: deliberately *keeps* them (R4) -- only ``clean_sensitivity_labels``, an
#: opt-in, removes a label. Attributing a surviving label guid to
#: ``clean_custom_properties`` would report the documented retention as a
#: scrub failure.
LABEL_SETTING = "clean_sensitivity_labels"
_LABEL_PROBE_IDS = frozenset({
    "container.sensitivity_labels", "docprops.custom.label_retention",
})
#: Probes that report a value *because* a label carries it. A value from
#: one of these is label-governed no matter which probe reports it first.
_LABEL_VALUE_SOURCES = frozenset(_LABEL_PROBE_IDS | {"docprops.custom.typed"})
#: Correlation kinds a label property produces (``docprops.custom.typed``
#: derives both from ``MSIP_Label_<guid>_SiteId``).
_LABEL_CORRELATION_KINDS = frozenset({"sensitivity_label_id", "tenant_id"})


def _setting_for_probe(probe_id: str) -> Optional[str]:
    """The single setting governing a probe id, or ``None``."""
    if probe_id in _LABEL_PROBE_IDS:
        return LABEL_SETTING
    probe = REGISTRY.get(probe_id)
    return probe.spec.setting if probe is not None else None


def _setting_for_sources(sources: Sequence[str]) -> Optional[str]:
    """The governing setting for a value reported by several probes.

    A label surface wins over any other, for the reason above; otherwise
    the first probe that names a setting decides.
    """
    resolved = [s for s in (_setting_for_probe(src) for src in sources) if s]
    if LABEL_SETTING in resolved:
        return LABEL_SETTING
    return resolved[0] if resolved else None


def _derive_username(value: str) -> Optional[str]:
    """The account name in a user path, if the path names one."""
    lowered = value.lower()
    for marker in _USER_DIR_MARKERS:
        index = lowered.find(marker)
        if index == -1:
            continue
        tail = value[index + len(marker):]
        candidate = regex.split(r"[\\/]", tail, maxsplit=1)[0].strip()
        if candidate:
            return candidate
    return None


def _unc_segments(value: str) -> List[str]:
    """``[host, share]`` for a UNC path, else ``[]``."""
    if not value.startswith("\\\\"):
        return []
    parts = [segment for segment in value[2:].split("\\") if segment]
    return parts[:2]


def _from_label_source(sources: Sequence[str]) -> bool:
    return any(source in _LABEL_VALUE_SOURCES for source in sources or ())


#: The ``MSIP_Label_<guid>_<suffix>`` suffixes whose whole value is an
#: identifier rather than free text (P7-N1). Matched on the lowercased
#: locator, which is the property name.
_LABEL_IDENTIFIER_SUFFIXES = ("_siteid", "_actionid")


def _is_label_identifier_property(lowered_locator: str) -> bool:
    """Is this label property's value an identifier, not prose?

    The locator is an xpath ending in the property name, possibly quoted
    (``op:property[@name='MSIP_Label_{guid}_SiteId']``), so the suffix is
    matched anywhere after ``msip_label_`` rather than at the very end.
    """
    tail = lowered_locator.rpartition("msip_label_")[2]
    return any(suffix in tail for suffix in _LABEL_IDENTIFIER_SUFFIXES)


def _label_governed_texts(inventory_pre: Any) -> Set[str]:
    """Every value a sensitivity label is the reason for, lowercased.

    F1: the label exception cannot be applied per-loop. ``docprops.custom.typed``
    reports the label's SiteId as a tenant identity and as two correlation
    ids, and those loops run before the observation loop that knows the
    value came from an ``MSIP_Label_*`` property -- so the first insertion
    would claim the guid under ``clean_custom_properties`` (on) and a
    retained label would read as a scrub failure. Collecting the
    label-governed values up front makes the attribution independent of
    loop order.

    A guid a label carries *and* some other surface also carries is
    attributed to the label: the label is a documented reason for it to
    still be in the output, so reporting it as a residual would be wrong
    either way.

    P7-N1: only the *identifier* half of a label property is absorbed
    whole. An ``MSIP_Label_<guid>_SiteId`` (or ``_ActionId``) value is a
    guid and nothing else, so taking it whole is taking an identifier.
    ``_Name``, ``_SetDate``, ``_Method``, ``_Owner`` and the rest carry
    free text -- and a label named after the organization ("Acme
    Confidential", or just "Acme") used to move the *organization's* token
    onto ``clean_sensitivity_labels``, an opt-in that is off by default.
    A real Acme leak anywhere in the output then read as
    ``expected_preserved``: the label silenced a residual it had nothing
    to do with. Those suffixes contribute only the guids inside their
    value (a label's own guid, a tenant guid quoted in a method string),
    never the prose.

    The limitation this leaves is per *hit*, not per token: a guid that a
    label carries and some other surface also carries is still attributed
    to the label wherever it is found, because the token set is keyed by
    text and a hit does not say which surface put the bytes there. For a
    guid that is the right trade (a documented retention beats a false
    residual); it is only wrong for text a label shares with an unrelated
    identity, which is exactly what this change stops absorbing.
    """
    texts: Set[str] = set()

    def absorb(value: Any, *, whole: bool = True) -> None:
        if not isinstance(value, str):
            return
        value = value.strip()
        if not value:
            return
        if whole:
            texts.add(value.lower())
        for match in _GUID_RE.finditer(value):
            texts.add(match.group(0).lower())

    for observation in getattr(inventory_pre, "observations", ()) or ():
        locator_value = observation.locator.value if observation.locator else ""
        lowered_locator = (locator_value or "").lower()
        if "msip_label_" not in lowered_locator:
            continue
        # The locator names the property, so its guid is the label's own.
        absorb(locator_value, whole=False)
        before = observation.before
        if isinstance(before, str):
            value = before.partition("=")[2] if "=" in before else before
            absorb(value, whole=_is_label_identifier_property(lowered_locator))

    for entry in getattr(inventory_pre, "correlation_ids", ()) or ():
        kind = getattr(entry.kind, "value", entry.kind)
        if kind == "sensitivity_label_id" or (
            kind in _LABEL_CORRELATION_KINDS and _from_label_source(entry.sources)
        ):
            absorb(entry.value)

    for identity in getattr(inventory_pre, "identities", ()) or ():
        kind = getattr(identity.kind, "value", identity.kind)
        if kind == "tenant" and _from_label_source(identity.sources):
            absorb(identity.value)

    return texts


class _TokenBuilder:
    def __init__(self, settings: Any, label_texts: Optional[Set[str]] = None):
        self._settings = settings
        self._tokens: Dict[Tuple[str, str], Token] = {}
        self._label_texts: Set[str] = label_texts or set()

    def add(
        self,
        text: str,
        token_class: str,
        *,
        setting: Optional[str],
        identity_ref: Optional[str] = None,
        minimum: int = MIN_TOKEN_CHARS,
    ) -> None:
        text = (text or "").strip()
        if len(text) < minimum:
            return
        if token_class in ("person", "org", "username") and not _usable(text, minimum):
            return
        lowered = text.lower()
        # F1: label-governed values are label-governed whichever loop
        # reaches them first.
        if lowered in self._label_texts:
            setting = LABEL_SETTING
        key = (token_class, lowered)
        if key in self._tokens:
            return
        enabled = True
        if setting is not None:
            enabled = bool(getattr(self._settings, setting, True))
        self._tokens[key] = Token(
            text=text,
            token_class=token_class,
            setting=setting,
            setting_enabled=enabled,
            identity_ref=identity_ref,
        )

    def add_words(
        self, value: str, token_class: str, *, setting: Optional[str],
        identity_ref: Optional[str] = None,
    ) -> None:
        for word in _WORD_SPLIT_RE.split(value or ""):
            self.add(word, token_class, setting=setting, identity_ref=identity_ref)

    def add_email(
        self, value: str, *, setting: Optional[str], identity_ref: Optional[str] = None,
    ) -> None:
        self.add(value, "email", setting=setting, identity_ref=identity_ref, minimum=MIN_TOKEN_CHARS)
        local, _, domain = value.partition("@")
        self.add(local, "username", setting=setting, identity_ref=identity_ref)
        first_label = domain.split(".")[0] if domain else ""
        self.add(first_label, "org", setting=setting, identity_ref=identity_ref)

    def add_guids(self, value: str, *, setting: Optional[str]) -> None:
        for match in _GUID_RE.finditer(value or ""):
            self.add(match.group(0), "guid", setting=setting, minimum=8)

    @property
    def tokens(self) -> Tuple[Token, ...]:
        return tuple(self._tokens.values())


def build_token_set(inventory_pre: Any, settings: Any) -> TokenSet:
    """Classify the identity tokens a pre-scrub inventory found.

    ``inventory_pre`` is anything carrying ``identities``, ``locations``,
    ``correlation_ids`` and ``observations`` -- a full
    :class:`~marcut.inventory_schema.MetadataInventory`, or the partially
    built one ``build_inventory`` has in hand when it runs the scan.
    """
    builder = _TokenBuilder(settings, _label_governed_texts(inventory_pre))

    for identity in getattr(inventory_pre, "identities", ()) or ():
        setting = _setting_for_sources(identity.sources)
        kind = getattr(identity.kind, "value", identity.kind)
        value = identity.value
        if kind == "email":
            builder.add_email(value, setting=setting, identity_ref=identity.id)
        elif kind == "username":
            builder.add(value, "username", setting=setting, identity_ref=identity.id)
        elif kind == "org":
            builder.add_words(value, "org", setting=setting, identity_ref=identity.id)
        elif kind in ("tenant", "account_id", "device"):
            builder.add_guids(value, setting=setting)
        else:
            builder.add_words(value, "person", setting=setting, identity_ref=identity.id)

    for location in getattr(inventory_pre, "locations", ()) or ():
        setting = _setting_for_sources(location.sources)
        kind = getattr(location.kind, "value", location.kind)
        token_class = "url" if kind == "url" else "path"
        builder.add(location.value, token_class, setting=setting, minimum=MIN_PATH_CHARS)
        username = location.derived_username or _derive_username(location.value)
        if username:
            builder.add(username, "username", setting=setting)
        for segment in _unc_segments(location.value):
            builder.add(segment, "username", setting=setting)
        builder.add_guids(location.value, setting=setting)

    for entry in getattr(inventory_pre, "correlation_ids", ()) or ():
        setting = _setting_for_sources(entry.sources)
        builder.add_guids(entry.value, setting=setting)

    # Identity-category observations carry values no Identity was built from
    # (a Company string, a Manager, a mail-merge source), plus any GUID.
    for observation in getattr(inventory_pre, "observations", ()) or ():
        category = getattr(observation.category, "value", observation.category)
        locator_value = observation.locator.value if observation.locator else ""
        setting = observation.setting
        if "msip_label_" in locator_value.lower():
            setting = LABEL_SETTING
        before = observation.before
        text = before if isinstance(before, str) else ""
        # ``docprops`` reports a custom property as ``name=value``; the
        # property *name* (``MSIP_Label_<guid>_SiteId``) is Microsoft's
        # vocabulary, not the author's, so only the value is tokenized.
        if "=" in text and observation.locator is not None and (
            observation.locator.kind is LocatorKind.XPATH
        ):
            text = text.partition("=")[2]
        # A part name or a path is not a person: ``word/commentsExtended.xml``
        # would otherwise yield "commentsExtended" as a person token and
        # flag every reference to that part as a residual.
        looks_structural = (
            "/" in text or "\\" in text or text.lower().endswith((".xml", ".rels"))
        )
        if category in ("identity", "organization") and text and not looks_structural:
            if "@" in text:
                builder.add_email(text, setting=setting)
            else:
                builder.add_words(text, "org" if category == "organization" else "person",
                                  setting=setting)
        if text:
            builder.add_guids(text, setting=setting)

    token_set = TokenSet(
        tokens=builder.tokens,
        check_rsids=bool(getattr(settings, "clean_rsids", False)),
    )
    token_set.compile()
    return token_set


# --------------------------------------------------------------------------
# Scanning
# --------------------------------------------------------------------------

@dataclass
class _ScanState:
    limits: ResidualLimits
    warn: Any
    bytes_scanned: int = 0
    parts_scanned: int = 0
    parts_skipped: List[str] = field(default_factory=list)
    truncated: bool = False
    budget_exhausted: bool = False
    #: ``(token, part, encoding) -> Residual``
    found: Dict[Tuple[str, str, str], Residual] = field(default_factory=dict)

    def record(
        self, token: Token, *, part: str, encoding: str,
        locator_kind: LocatorKind, locator_value: str, nested_path: Optional[str],
    ) -> None:
        key = (token.text.lower(), part, encoding)
        existing = self.found.get(key)
        if existing is not None:
            existing.count += 1
            return
        if self.limits.max_residuals and len(self.found) >= self.limits.max_residuals:
            self.truncated = True
            return
        self.found[key] = Residual(
            id=f"res_{len(self.found) + 1:04d}",
            token_class=token.token_class,
            token=token.text,
            part=part,
            locator=Locator(
                kind=locator_kind, value=locator_value, nested_path=nested_path
            ),
            encoding=encoding,
            severity=token.severity,
            identity_ref=token.identity_ref,
            expected_preserved=token.expected_preserved,
        )

    def spend(self, size: int, part: str) -> bool:
        """Reserve ``size`` bytes of scan budget, or refuse this part."""
        if self.limits.max_part_bytes and size > self.limits.max_part_bytes:
            self.parts_skipped.append(part)
            self.warn(
                "RESIDUAL_SCAN_PART_SKIPPED",
                f"'{part}' was too large to scan for residual identity tokens.",
                f"{size} bytes > {self.limits.max_part_bytes}",
            )
            return False
        if (
            self.limits.max_total_bytes
            and self.bytes_scanned + size > self.limits.max_total_bytes
        ):
            if not self.budget_exhausted:
                self.budget_exhausted = True
                self.warn(
                    "RESIDUAL_SCAN_BUDGET_EXHAUSTED",
                    "The residual scan stopped early after reaching its total byte budget.",
                    f"limit {self.limits.max_total_bytes} bytes",
                )
            return False
        self.bytes_scanned += size
        self.parts_scanned += 1
        return True


def _element_path(element) -> str:
    try:
        return element.getroottree().getpath(element)
    except Exception:  # pragma: no cover - lxml always provides this
        tag = element.tag
        return tag.rpartition("}")[2] if isinstance(tag, str) else "?"


#: Elements whose text is the document's *visible content*. A metadata
#: scrub deliberately never edits these -- removing the author's name from
#: a sentence is the redaction pipeline's job, not the scrub's -- so a
#: name found here is content, not a metadata residual. Attributes on the
#: same elements are still scanned: ``w:author`` on a ``w:ins`` wrapping a
#: run is metadata even though the run's text is not.
#:
#: F2: ``w:instrText``/``w:delInstrText`` are deliberately *not* here. A
#: field code is an instruction, not visible content -- an ``INCLUDETEXT``
#: pointing at a UNC share or a ``FILENAME`` path is exactly the kind of
#: metadata the scrub claims to remove, and the user never sees it.
_VISIBLE_TEXT_TAGS = frozenset({"t", "delText"})

#: The token classes the exclusion above covers. A person, an organization
#: or an account name in a sentence is content the scrub must not touch; a
#: path, a URL, an email address or a guid sitting in body text is a
#: machine-written value, and a field cache that still names the author's
#: home directory is a leak whichever element holds it (F2).
_CONTENT_TOKEN_CLASSES = frozenset({"person", "org", "username"})


def _scan_xml(root, tokens: TokenSet, state: _ScanState, *, part: str,
              nested_path: Optional[str], visible_text: bool = True) -> None:
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        content_text = (
            not visible_text
            and element.tag.rpartition("}")[2] in _VISIBLE_TEXT_TAGS
        )
        for is_body, text in ((content_text, element.text), (False, element.tail)):
            for token, _offset in tokens.find(text or ""):
                if is_body and token.token_class in _CONTENT_TOKEN_CLASSES:
                    continue
                state.record(
                    token, part=part, encoding="xml_text",
                    locator_kind=LocatorKind.XPATH,
                    locator_value=_element_path(element),
                    nested_path=nested_path,
                )
        for name, value in (element.attrib or {}).items():
            for token, _offset in tokens.find(str(value)):
                state.record(
                    token, part=part, encoding="xml_attr",
                    locator_kind=LocatorKind.ATTRIBUTE,
                    locator_value=f"{_element_path(element)}/@{name}",
                    nested_path=nested_path,
                )


def _scan_rsid_attributes(root, state: _ScanState, *, part: str,
                          nested_path: Optional[str]) -> None:
    """A surviving ``w:rsid*`` attribute when ``clean_rsids`` is on.

    Structural rather than token-based: the scrub renumbers nothing here,
    it removes, so *any* remaining rsid attribute is a failure -- and the
    value itself was never in the token set, because the settings list it
    came from was removed too.
    """
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        for name, value in (element.attrib or {}).items():
            if not isinstance(name, str) or not is_rsid_attribute(name):
                continue
            token = Token(text=str(value), token_class="guid", setting="clean_rsids")
            state.record(
                token, part=part, encoding="xml_attr",
                locator_kind=LocatorKind.ATTRIBUTE,
                locator_value=f"{_element_path(element)}/@{name}",
                nested_path=nested_path,
            )


def _scan_binary(data: bytes, tokens: TokenSet, state: _ScanState, *, part: str,
                 nested_path: Optional[str]) -> None:
    """Scan raw bytes as both ASCII and UTF-16LE.

    Windows writes most of the strings that end up inside a binary part
    (an OLE property set, a CFB stream, an EMF comment) as UTF-16LE, and
    the rest as Latin-1; decoding both is the only way to see either.

    Two things a naive window loop gets wrong, and this one does not (F3):

    * A UTF-16LE string is only readable when the decode starts on its own
      parity. Nothing aligns an OLE stream's strings to an even offset, so
      each window is decoded at both parities and the shift is carried
      into the reported byte range.
    * Successive windows overlap by ``WINDOW_OVERLAP`` so a token that
      straddles a boundary is still seen whole. Recording every hit would
      then count the tokens in the overlap twice, inflating ``count``, so
      a window records only the hits that *start* in its own non-overlap
      region -- which the next window's region continues exactly. The
      final window has no successor and keeps everything to the end.
    """
    window = max(WINDOW_OVERLAP * 2, WINDOW_OVERLAP + 1)
    step = window - WINDOW_OVERLAP
    size = len(data)
    for start in range(0, max(size, 1), step):
        chunk = data[start:start + window]
        if not chunk:
            break
        final = start + window >= size
        limit = size if final else start + step
        for encoding, shift, decoded in (
            ("ascii", 0, chunk.decode("latin-1", "replace")),
            ("utf-16le", 0, chunk.decode("utf-16-le", "replace")),
            ("utf-16le", 1, chunk[1:].decode("utf-16-le", "replace")),
        ):
            width = 2 if encoding == "utf-16le" else 1
            for token, offset in tokens.find(decoded):
                byte_offset = start + shift + offset * width
                if byte_offset >= limit:
                    continue
                state.record(
                    token, part=part, encoding=encoding,
                    locator_kind=LocatorKind.BYTE_RANGE,
                    locator_value=(
                        f"{byte_offset}:{byte_offset + len(token.text) * width}"
                    ),
                    nested_path=nested_path,
                )
        if final:
            break


def _is_package(data: bytes) -> bool:
    return data[:2] == b"PK" and len(data) > 22


def _scan_package(
    pkg: OpcPackage, tokens: TokenSet, state: _ScanState, *,
    depth: int, nested_prefix: Optional[str],
) -> None:
    story_part_names = {item.name for item in pkg.story_parts()}
    for part in sorted(pkg.parts.values(), key=lambda item: item.name):
        name = part.name
        if not state.spend(part.size, name):
            continue
        try:
            data = part.read()
        except Exception:
            continue
        if part.is_xml:
            root = pkg.xml_of(name)
            if root is not None:
                _scan_xml(
                    root, tokens, state, part=name, nested_path=nested_prefix,
                    visible_text=name not in story_part_names,
                )
                if tokens.check_rsids:
                    _scan_rsid_attributes(root, state, part=name, nested_path=nested_prefix)
                continue
            # Unparseable XML still gets the byte scan rather than a pass.
        _scan_binary(data, tokens, state, part=name, nested_path=nested_prefix)
        if depth < state.limits.max_nested_depth and _is_package(data):
            inner_prefix = f"{nested_prefix}!{name}" if nested_prefix else name
            try:
                with OpcPackage.from_bytes(data, source=inner_prefix) as inner:
                    _scan_package(
                        inner, tokens, state,
                        depth=depth + 1, nested_prefix=inner_prefix,
                    )
            except Exception:
                continue


def scan_residuals(
    pkg: OpcPackage,
    tokens: TokenSet,
    *,
    limits: Optional[ResidualLimits] = None,
    warn: Any = None,
) -> Tuple[List[Residual], Dict[str, Any]]:
    """Look for ``tokens`` everywhere in ``pkg``.

    Returns the de-duplicated residuals and the stats dict the inventory
    publishes as ``residual_scan``.
    """
    limits = limits or ResidualLimits.from_env()
    warn = warn or (lambda *args, **kwargs: None)
    state = _ScanState(limits=limits, warn=warn)
    if tokens:
        _scan_package(pkg, tokens, state, depth=0, nested_prefix=None)

    residuals = sorted(
        state.found.values(),
        key=lambda item: (item.expected_preserved, item.part or "", item.token.lower()),
    )
    for index, residual in enumerate(residuals, start=1):
        residual.id = f"res_{index:04d}"

    real = [item for item in residuals if not item.expected_preserved]
    if real:
        warn(
            "RESIDUAL_IDENTITY_TOKENS_FOUND",
            "Identity tokens from the input are still present in the cleaned document.",
            "; ".join(
                f"{item.token_class}:{item.token} in {item.part}" for item in real[:10]
            ),
        )
    if state.truncated:
        warn(
            "INVENTORY_RESIDUALS_TRUNCATED",
            "The residual list was truncated to keep the inventory within budget.",
            f"limit {limits.max_residuals} residuals",
        )

    stats: Dict[str, Any] = {
        "performed": True,
        "tokens": len(tokens),
        "token_classes": sorted({token.token_class for token in tokens.tokens}),
        "parts_scanned": state.parts_scanned,
        "bytes_scanned": state.bytes_scanned,
        "parts_skipped": state.parts_skipped,
        "residuals": len(residuals),
        "expected_preserved": len(residuals) - len(real),
        "truncated": state.truncated,
        "budget_exhausted": state.budget_exhausted,
        "limits": {
            "max_part_bytes": limits.max_part_bytes,
            "max_total_bytes": limits.max_total_bytes,
            "max_residuals": limits.max_residuals,
            "max_nested_depth": limits.max_nested_depth,
        },
    }
    return residuals, stats


def residual_forensic_finding(residuals: Sequence[Residual]) -> Optional[Dict[str, Any]]:
    """The ``RESIDUAL_AFTER_SCRUB`` finding, when there is anything to report."""
    real = [item for item in residuals if not item.expected_preserved]
    if not real:
        return None
    classes = sorted({item.token_class for item in real})
    return {
        "code": "RESIDUAL_AFTER_SCRUB",
        "severity": "high",
        "title": "Identity tokens survived the scrub",
        "detail": (
            f"{len(real)} identity token(s) from the input are still present in the "
            f"cleaned document ({', '.join(classes)})."
        ),
        "evidence": [
            f"{item.token_class}: '{item.token}' in {item.part}" for item in real[:10]
        ],
    }
