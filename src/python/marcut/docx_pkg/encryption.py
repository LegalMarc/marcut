"""Package encryption detection (metadata coverage gap C).

A password-protected Office document is not a ZIP at all. Word wraps the
real package in a Compound File whose streams are ``EncryptionInfo`` (the
key-derivation and cipher parameters), ``EncryptedPackage`` (the ciphertext,
prefixed by the plaintext size) and a ``\\x06DataSpaces`` storage describing
the transform. Three encryption schemes share that shape ([MS-OFFCRYPTO]):
*agile* (version 4.4, an XML descriptor), *standard* (vMajor 2, 3 or 4 with
vMinor 2, a binary header) and *extensible* (vMajor 3 or 4 with vMinor 3,
named here but not parsed). A ZIP package can also carry entries with the ZIP
encryption flag set, which ``zipfile`` refuses to read.

ZIP detection is central-directory based (``zipfile.infolist``), the same
place CPython's reader decides an entry is encrypted; a flag set only in a
local header is not seen, and such a file fails later as unreadable.

This module only *detects* and *describes*. It never attempts a password,
never touches key material, and reports algorithm names rather than bytes.
Every parse is bounded and fail-closed: an ``EncryptionInfo`` this module
cannot make sense of is still reported as encryption, just of ``unknown``
kind (ADR 0003).
"""

from __future__ import annotations

import os
import struct
import zipfile
from dataclasses import dataclass, field
from typing import List, Optional

from .binary import cfb
from .binary._types import BinaryParseError
from .xml_utils import _safe_fromstring

__all__ = [
    "ENCRYPTION_INFO_STREAM",
    "ENCRYPTED_PACKAGE_STREAM",
    "DATA_SPACES_STORAGE",
    "PackageEncryption",
    "detect_encryption",
]

ENCRYPTION_INFO_STREAM = "encryptioninfo"
ENCRYPTED_PACKAGE_STREAM = "encryptedpackage"
DATA_SPACES_STORAGE = "\x06dataspaces"

#: How much of ``EncryptionInfo`` is read for the descriptor. An agile
#: descriptor is a few kilobytes; nothing legitimate needs more.
MAX_ENCRYPTION_INFO_BYTES = 64 * 1024
_AGILE_NS = "http://schemas.microsoft.com/office/2006/encryption"


@dataclass
class PackageEncryption:
    """What the package says about its own encryption. No secrets."""

    #: ``"ole"`` (Office encryption, a Compound File wrapper) or
    #: ``"zip_entry"`` (ZIP entries with the encryption flag set).
    container: str
    #: ``"agile"``, ``"standard"``, ``"extensible"``, ``"zip"`` or ``"unknown"``.
    kind: str
    version: Optional[str] = None
    cipher: Optional[str] = None
    hash_algorithm: Optional[str] = None
    key_bits: Optional[int] = None
    has_data_spaces: bool = False
    #: The plaintext size ``EncryptedPackage`` declares in its first 8 bytes.
    encrypted_package_bytes: Optional[int] = None
    #: The parts present, for the observation's evidence.
    streams: List[str] = field(default_factory=list)
    #: Entries of a ZIP package that carry the encryption flag.
    encrypted_entries: List[str] = field(default_factory=list)
    #: Why the descriptor could not be parsed further, when it could not.
    note: Optional[str] = None

    def summary(self) -> str:
        if self.container == "zip_entry":
            return f"ZIP encryption on {len(self.encrypted_entries)} entr{'y' if len(self.encrypted_entries) == 1 else 'ies'}"
        bits = f" {self.key_bits}-bit" if self.key_bits else ""
        parts = [f"Office {self.kind} encryption"]
        if self.version:
            parts.append(f"(EncryptionInfo v{self.version})")
        if self.cipher:
            parts.append(f"{self.cipher}{bits}")
        if self.hash_algorithm:
            parts.append(f"/ {self.hash_algorithm}")
        return " ".join(parts)

    def evidence(self) -> List[str]:
        items = [f"container={self.container}", f"kind={self.kind}"]
        if self.version:
            items.append(f"version={self.version}")
        if self.cipher:
            items.append(f"cipher={self.cipher}")
        if self.key_bits:
            items.append(f"key_bits={self.key_bits}")
        if self.hash_algorithm:
            items.append(f"hash={self.hash_algorithm}")
        if self.has_data_spaces:
            items.append("data_spaces=present")
        if self.encrypted_package_bytes is not None:
            items.append(f"plaintext_bytes={self.encrypted_package_bytes}")
        items.extend(f"stream={name}" for name in self.streams)
        items.extend(f"entry={name}" for name in self.encrypted_entries[:10])
        if self.note:
            items.append(f"note={self.note}")
        return items


def _read_head(path: str, size: int = 8) -> bytes:
    try:
        with open(path, "rb") as handle:
            return handle.read(size)
    except OSError:
        return b""


def _agile_descriptor(payload: bytes, info: PackageEncryption) -> None:
    """Fill cipher/hash/key size from the agile XML descriptor."""
    start = payload.find(b"<")
    if start < 0:
        info.note = "agile descriptor carries no XML"
        return
    try:
        root = _safe_fromstring(payload[start:])
    except Exception as exc:
        info.note = f"agile descriptor did not parse: {type(exc).__name__}"
        return
    key_data = root.find(f"{{{_AGILE_NS}}}keyData")
    if key_data is None:
        info.note = "agile descriptor has no keyData"
        return
    cipher = key_data.get("cipherAlgorithm")
    chaining = key_data.get("cipherChaining")
    if cipher:
        info.cipher = cipher + (f"-{chaining.replace('ChainingMode', '')}" if chaining else "")
    info.hash_algorithm = key_data.get("hashAlgorithm") or None
    try:
        info.key_bits = int(key_data.get("keyBits") or 0) or None
    except ValueError:
        info.key_bits = None


_STANDARD_ALG_IDS = {
    0x6801: "RC4",
    0x660E: "AES-128",
    0x660F: "AES-192",
    0x6610: "AES-256",
}
_STANDARD_HASH_IDS = {0x0000: None, 0x8004: "SHA1"}


def _standard_descriptor(payload: bytes, info: PackageEncryption) -> None:
    """Fill cipher/hash/key size from the binary (standard) header."""
    # Version (4), Flags (4), HeaderSize (4), then EncryptionHeader:
    # Flags, SizeExtra, AlgID, AlgIDHash, KeySize, ProviderType,
    # Reserved1, Reserved2, CSPName.
    if len(payload) < 12 + 32:
        info.note = "standard header truncated"
        return
    header_size = struct.unpack_from("<I", payload, 8)[0]
    if header_size < 32 or header_size > len(payload) - 12:
        info.note = "standard header size out of range"
        return
    flags, _extra, alg_id, hash_id, key_size = struct.unpack_from("<IIIII", payload, 12)
    if alg_id == 0:
        # 2.3.2: AlgID 0 means "as the header flags say" -- fAES (0x20) or
        # fCryptoAPI (0x04, RC4).
        info.cipher = "AES" if flags & 0x20 else ("RC4" if flags & 0x04 else None)
    else:
        info.cipher = _STANDARD_ALG_IDS.get(alg_id, f"AlgID 0x{alg_id:04X}")
    info.hash_algorithm = _STANDARD_HASH_IDS.get(hash_id, f"AlgIDHash 0x{hash_id:04X}")
    info.key_bits = key_size or None


#: The largest OLE wrapper this module will read whole to describe. A
#: real encrypted document is the plaintext package plus a few kilobytes;
#: past this the file is reported as encryption of unknown kind rather
#: than read into memory (the same budget discipline as
#: ``cfb.max_stream_bytes``). ``MARCUT_ENCRYPTION_MAX_WRAPPER_BYTES``.
DEFAULT_MAX_WRAPPER_BYTES = 256 * 1024 * 1024


def max_wrapper_bytes() -> int:
    try:
        value = int(os.environ.get("MARCUT_ENCRYPTION_MAX_WRAPPER_BYTES", ""))
    except (TypeError, ValueError):
        return DEFAULT_MAX_WRAPPER_BYTES
    return max(0, value) or DEFAULT_MAX_WRAPPER_BYTES


def _describe_ole(path: str) -> Optional[PackageEncryption]:
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    if size > max_wrapper_bytes():
        # Not read: the magic says Compound File, and a Compound File that
        # large at the top level is either an encrypted package or a legacy
        # binary document, neither of which Marcut can open. Say so without
        # materializing it.
        return PackageEncryption(
            container="ole", kind="unknown",
            note=f"OLE wrapper of {size} bytes exceeds the inspection byte budget",
        )
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return None
    try:
        parsed = cfb.CfbFile(data)
    except (BinaryParseError, struct.error, IndexError, ValueError):
        return None
    keys = {entry.key: entry for entry in parsed.entries}
    if ENCRYPTION_INFO_STREAM not in keys and ENCRYPTED_PACKAGE_STREAM not in keys:
        return None
    info = PackageEncryption(container="ole", kind="unknown")
    info.streams = sorted(
        entry.name for key, entry in keys.items()
        if key in (ENCRYPTION_INFO_STREAM, ENCRYPTED_PACKAGE_STREAM)
    )
    info.has_data_spaces = any(
        entry.key == DATA_SPACES_STORAGE and entry.is_storage for entry in parsed.entries
    )
    package = keys.get(ENCRYPTED_PACKAGE_STREAM)
    if package is not None and package.is_stream and package.size >= 8:
        try:
            head = parsed.read_stream(package.name)[:8]
            info.encrypted_package_bytes = struct.unpack("<Q", head)[0]
        except (BinaryParseError, struct.error, ValueError):
            info.encrypted_package_bytes = None
    descriptor = keys.get(ENCRYPTION_INFO_STREAM)
    if descriptor is None or not descriptor.is_stream:
        info.note = "no EncryptionInfo stream"
        return info
    try:
        payload = parsed.read_stream(descriptor.name)[:MAX_ENCRYPTION_INFO_BYTES]
    except (BinaryParseError, ValueError) as exc:
        info.note = f"EncryptionInfo unreadable: {exc}"
        return info
    if len(payload) < 8:
        info.note = "EncryptionInfo shorter than its version header"
        return info
    major, minor = struct.unpack_from("<HH", payload, 0)
    info.version = f"{major}.{minor}"
    # [MS-OFFCRYPTO] 2.3.4.10 agile: 4.4. 2.3.4.5 standard: vMajor 2, 3 or
    # 4 with vMinor 2. 2.3.5.1 extensible: vMajor 3 or 4 with vMinor 3 --
    # an EncryptionHeader too, but the stream layout differs, so it is
    # named and not parsed.
    if (major, minor) == (4, 4):
        info.kind = "agile"
        _agile_descriptor(payload[8:], info)
    elif minor == 2 and major in (2, 3, 4):
        info.kind = "standard"
        _standard_descriptor(payload, info)
    elif minor == 3 and major in (3, 4):
        info.kind = "extensible"
    else:
        info.note = f"unrecognized EncryptionInfo version {major}.{minor}"
    return info


def _describe_zip(path: str) -> Optional[PackageEncryption]:
    try:
        with zipfile.ZipFile(path) as zf:
            flagged = [
                item.filename for item in zf.infolist()
                if item.flag_bits & 0x1 and not item.filename.endswith("/")
            ]
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        return None
    if not flagged:
        return None
    return PackageEncryption(
        container="zip_entry", kind="zip", encrypted_entries=sorted(flagged),
    )


def detect_encryption(path: Optional[str]) -> Optional[PackageEncryption]:
    """Describe the package's encryption, or ``None`` when there is none.

    Cheap on the common case: eight bytes decide which container it is,
    and a plain ZIP costs one central-directory read.
    """
    if not path or not os.path.exists(path):
        return None
    head = _read_head(path)
    if cfb.is_cfb(head):
        return _describe_ole(path)
    if head.startswith(b"PK\x03\x04"):
        return _describe_zip(path)
    return None
