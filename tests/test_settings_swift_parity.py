"""Python/Swift parity for ``MetadataCleaningSettings``.

Python is authoritative for setting names (plan decision D5); Swift mirrors
them. The two sides are held together by parsing the Swift ``CodingKeys``
enum out of ``MetadataCleaningSettings.swift`` -- not by a hand-maintained
Python list of Swift names, which would only catch drift in one direction.
Same shape as the ``SWIFT_HANDLED_MASS_EVENT_TYPES`` parity test in
``tests/test_progress.py``.

The two spellings are compared after normalizing to alphanumerics only, the
same normalization ``MetadataCleaningSettings.apply_mapping`` already uses to
accept Swift payload keys -- so ``clean_rsids``/``cleanRSIDs`` and
``clean_image_exif``/``cleanImageEXIF`` match without a bespoke acronym list.
"""
from __future__ import annotations

import re
from dataclasses import fields
from pathlib import Path

import pytest

from marcut.docx_pkg.settings import (
    CLI_ARG_PAIRS,
    MetadataCleaningSettings,
    _normalize_metadata_field_key,
)

SWIFT_SETTINGS_FILE = (
    Path(__file__).resolve().parents[1]
    / "src/swift/MarcutApp/Sources/MarcutApp/MetadataCleaningSettings.swift"
)

#: Python fields whose Swift mirror has not landed yet, with the phase that
#: lands it. Python is authoritative (plan decision D5) and its phases run
#: ahead of Swift's, so a Python-only window is expected -- but it must be
#: *declared*, not discovered by this test failing, and it must be a window
#: rather than a permanent exemption: every entry names the phase that
#: closes it, and the entry is deleted in that phase's PR.
#:
#: docs/plans/2026-09-10-metadata-inventory-v2.md, phase S6.
PENDING_SWIFT_MIRROR = {
    "normalize_container": "S6",
    "anonymize_revision_authors": "S6",
    "replace_unparseable_media": "S6",
    "scrub_nested_packages": "S6",
    "clean_bookmarks_auto": "S6",
    "clean_identity_fields": "S6",
    "clean_field_caches": "S6",
    "clean_editor_permissions": "S6",
    "clean_para_ids": "S6",
    "clean_original_filenames": "S6",
    "clean_hidden_paste_provenance": "S6",
    "clean_alt_chunks": "S6",
    # P6 package-part settings.
    "clean_dublin_core_extended": "S6",
    "clean_editor_state": "S6",
    "clean_style_fingerprint": "S6",
    "clean_font_fingerprint": "S6",
    "clean_theme_identity": "S6",
    "clean_numbering_ids": "S6",
    "clean_people_identities": "S6",
    "clean_chart_caches": "S6",
    "clean_web_extensions": "S6",
    "clean_sensitivity_labels": "S6",
}

#: Swift-only coding keys with no Python field, and why they exist.
SWIFT_ONLY_KEYS = {
    # A legacy convenience key that sets both review-comment flags at once;
    # Python models it as the two flags plus the --no-clean-review-comments
    # CLI sentinel, never as a field.
    "cleanReviewComments",
}


def _swift_coding_keys() -> set:
    """Parse ``case <name>`` lines out of the Swift ``enum CodingKeys`` block."""
    source = SWIFT_SETTINGS_FILE.read_text(encoding="utf-8")
    match = re.search(r"enum CodingKeys:[^\{]*\{(.*?)\n    \}", source, re.DOTALL)
    assert match, "could not locate the CodingKeys block in MetadataCleaningSettings.swift"
    body = match.group(1)
    keys = set(re.findall(r"^\s*case\s+([A-Za-z0-9_]+)", body, re.MULTILINE))
    assert keys, "the CodingKeys block parsed as empty"
    return keys


def _python_field_names() -> set:
    return {f.name for f in fields(MetadataCleaningSettings)}


def _mirrored_python_field_names() -> set:
    """Python fields Swift is expected to already mirror."""
    return _python_field_names() - set(PENDING_SWIFT_MIRROR)


@pytest.fixture(scope="module")
def swift_keys() -> set:
    return _swift_coding_keys()


class TestSettingsParity:
    def test_swift_file_exists(self):
        assert SWIFT_SETTINGS_FILE.exists(), SWIFT_SETTINGS_FILE

    def test_every_python_field_has_a_swift_coding_key(self, swift_keys):
        swift_normalized = {_normalize_metadata_field_key(k) for k in swift_keys}
        missing = {
            name for name in _mirrored_python_field_names()
            if _normalize_metadata_field_key(name) not in swift_normalized
        }
        assert not missing, f"Python fields with no Swift CodingKey: {sorted(missing)}"

    def test_every_swift_coding_key_has_a_python_field(self, swift_keys):
        python_normalized = {
            _normalize_metadata_field_key(name) for name in _python_field_names()
        }
        allowed = {_normalize_metadata_field_key(k) for k in SWIFT_ONLY_KEYS}
        extra = {
            key for key in swift_keys
            if _normalize_metadata_field_key(key) not in python_normalized
            and _normalize_metadata_field_key(key) not in allowed
        }
        assert not extra, f"Swift CodingKeys with no Python field: {sorted(extra)}"

    def test_counts_line_up(self, swift_keys):
        assert len(swift_keys) == (
            len(_mirrored_python_field_names()) + len(SWIFT_ONLY_KEYS)
        )

    def test_pending_mirror_fields_are_real_and_still_pending(self, swift_keys):
        """The allow-list is a window, not a hiding place.

        Every entry must be a real Python field (so a renamed field cannot
        leave a dead exemption behind) and must still be absent from Swift
        (so the entry is deleted the moment its phase lands, instead of
        silently suppressing the parity check forever).
        """
        swift_normalized = {_normalize_metadata_field_key(k) for k in swift_keys}
        unknown = set(PENDING_SWIFT_MIRROR) - _python_field_names()
        assert not unknown, f"PENDING_SWIFT_MIRROR names non-fields: {sorted(unknown)}"
        landed = {
            name for name in PENDING_SWIFT_MIRROR
            if _normalize_metadata_field_key(name) in swift_normalized
        }
        assert not landed, (
            f"these fields now have a Swift CodingKey -- remove them from "
            f"PENDING_SWIFT_MIRROR: {sorted(landed)}"
        )

    def test_normalization_maps_the_acronym_spellings(self):
        for python_name, swift_name in (
            ("clean_rsids", "cleanRSIDs"),
            ("clean_document_guid", "cleanDocumentGUID"),
            ("clean_hyperlink_urls", "cleanHyperlinkURLs"),
            ("clean_image_exif", "cleanImageEXIF"),
            ("clean_activex", "cleanActiveX"),
            ("clean_microsoft_extension_xml", "cleanMicrosoftExtensionXML"),
        ):
            assert _normalize_metadata_field_key(python_name) == \
                _normalize_metadata_field_key(swift_name)

    def test_swift_only_keys_are_actually_in_the_swift_file(self, swift_keys):
        assert SWIFT_ONLY_KEYS <= swift_keys


class TestCliParity:
    def test_every_field_has_exactly_one_cli_flag(self):
        cli_fields = [field for _flag, field in CLI_ARG_PAIRS]
        assert len(cli_fields) == len(set(cli_fields))
        assert set(cli_fields) == _python_field_names()
