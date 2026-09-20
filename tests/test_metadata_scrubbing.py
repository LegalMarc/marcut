#!/usr/bin/env python3
"""
Metadata scrubbing regression tests.
Focuses on:
- Settings parsing and CLI flags
- Report shape (groups + before/after values)
- ProofState validity after scrubbing
"""

import json
import os
import stat
import tempfile
import unittest
import warnings
import zipfile
from dataclasses import fields
from xml.etree import ElementTree as ET

try:
    from docx import Document
    DOCX_AVAILABLE = True
except Exception:
    DOCX_AVAILABLE = False

try:
    from marcut.docx_io import MetadataCleaningSettings, CLI_ARG_PAIRS
    from marcut import pipeline
    IMPORTS_SUCCESS = True
except Exception:
    IMPORTS_SUCCESS = False


class TestMetadataCleaningSettings(unittest.TestCase):
    """Test MetadataCleaningSettings dataclass and CLI parsing."""

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_default_settings(self):
        settings = MetadataCleaningSettings()
        self.assertTrue(settings.clean_company)
        self.assertTrue(settings.clean_author)
        self.assertFalse(settings.clean_created_date)
        self.assertFalse(settings.clean_modified_date)
        self.assertTrue(settings.clean_language_settings)
        self.assertTrue(settings.clean_ole_sources)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_from_cli_args(self):
        args = [
            "--no-clean-company",
            "--no-clean-language-settings",
            "--no-clean-ole-sources",
        ]
        settings = MetadataCleaningSettings.from_cli_args(args)
        self.assertFalse(settings.clean_company)
        self.assertFalse(settings.clean_language_settings)
        self.assertFalse(settings.clean_ole_sources)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_to_cli_args_none_preset(self):
        settings = MetadataCleaningSettings()
        for f in fields(settings):
            setattr(settings, f.name, False)
        args = settings.to_cli_args()
        self.assertIn("--preset-none", args)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_from_environment_balanced_preset(self):
        prev_preset = os.environ.get("MARCUT_METADATA_PRESET")
        prev_json = os.environ.get("MARCUT_METADATA_SETTINGS_JSON")
        try:
            os.environ["MARCUT_METADATA_PRESET"] = "balanced"
            os.environ.pop("MARCUT_METADATA_SETTINGS_JSON", None)
            settings = MetadataCleaningSettings.from_environment([])
        finally:
            if prev_preset is None:
                os.environ.pop("MARCUT_METADATA_PRESET", None)
            else:
                os.environ["MARCUT_METADATA_PRESET"] = prev_preset
            if prev_json is None:
                os.environ.pop("MARCUT_METADATA_SETTINGS_JSON", None)
            else:
                os.environ["MARCUT_METADATA_SETTINGS_JSON"] = prev_json
        self.assertFalse(settings.clean_headers_footers)
        self.assertFalse(settings.clean_watermarks)
        self.assertFalse(settings.clean_track_changes)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_from_environment_json_overrides_preset(self):
        prev_preset = os.environ.get("MARCUT_METADATA_PRESET")
        prev_json = os.environ.get("MARCUT_METADATA_SETTINGS_JSON")
        try:
            os.environ["MARCUT_METADATA_PRESET"] = "balanced"
            os.environ["MARCUT_METADATA_SETTINGS_JSON"] = json.dumps({
                "cleanHeadersFooters": True,
                "cleanWatermarks": True,
                "cleanCreatedDate": True,
            })
            settings = MetadataCleaningSettings.from_environment([])
        finally:
            if prev_preset is None:
                os.environ.pop("MARCUT_METADATA_PRESET", None)
            else:
                os.environ["MARCUT_METADATA_PRESET"] = prev_preset
            if prev_json is None:
                os.environ.pop("MARCUT_METADATA_SETTINGS_JSON", None)
            else:
                os.environ["MARCUT_METADATA_SETTINGS_JSON"] = prev_json
        self.assertTrue(settings.clean_headers_footers)
        self.assertTrue(settings.clean_watermarks)
        self.assertTrue(settings.clean_created_date)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_from_environment_cli_overrides_json(self):
        prev_preset = os.environ.get("MARCUT_METADATA_PRESET")
        prev_json = os.environ.get("MARCUT_METADATA_SETTINGS_JSON")
        try:
            os.environ["MARCUT_METADATA_PRESET"] = "balanced"
            os.environ["MARCUT_METADATA_SETTINGS_JSON"] = json.dumps({
                "cleanHeadersFooters": True,
                "cleanWatermarks": True,
            })
            settings = MetadataCleaningSettings.from_environment([
                "--no-clean-headers-footers",
                "--no-clean-watermarks",
                "--clean-headers-footers",
            ])
        finally:
            if prev_preset is None:
                os.environ.pop("MARCUT_METADATA_PRESET", None)
            else:
                os.environ["MARCUT_METADATA_PRESET"] = prev_preset
            if prev_json is None:
                os.environ.pop("MARCUT_METADATA_SETTINGS_JSON", None)
            else:
                os.environ["MARCUT_METADATA_SETTINGS_JSON"] = prev_json
        self.assertTrue(settings.clean_headers_footers)
        self.assertFalse(settings.clean_watermarks)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_all_fields_respected_from_json(self):
        prev_preset = os.environ.get("MARCUT_METADATA_PRESET")
        prev_json = os.environ.get("MARCUT_METADATA_SETTINGS_JSON")
        try:
            os.environ["MARCUT_METADATA_PRESET"] = "none"
            payload = {}
            expected = {}
            for idx, f in enumerate(fields(MetadataCleaningSettings())):
                value = (idx % 2) == 0
                payload[f.name] = value
                expected[f.name] = value
            os.environ["MARCUT_METADATA_SETTINGS_JSON"] = json.dumps(payload)
            settings = MetadataCleaningSettings.from_environment([])
        finally:
            if prev_preset is None:
                os.environ.pop("MARCUT_METADATA_PRESET", None)
            else:
                os.environ["MARCUT_METADATA_PRESET"] = prev_preset
            if prev_json is None:
                os.environ.pop("MARCUT_METADATA_SETTINGS_JSON", None)
            else:
                os.environ["MARCUT_METADATA_SETTINGS_JSON"] = prev_json

        for field_name, expected_value in expected.items():
            self.assertEqual(getattr(settings, field_name), expected_value, msg=f"field mismatch: {field_name}")

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_all_cli_clean_flags_enable_fields(self):
        from marcut.docx_pkg.settings import positive_flag_for

        args = [positive_flag_for(flag) for flag, _ in CLI_ARG_PAIRS]
        settings = MetadataCleaningSettings.from_cli_args(args, base=MetadataCleaningSettings.from_preset("none"))
        for f in fields(settings):
            self.assertTrue(getattr(settings, f.name), msg=f"expected cleaned field to be enabled: {f.name}")


class TestMetadataSettingsJsonValidation(unittest.TestCase):
    """Issue #94: MARCUT_METADATA_SETTINGS_JSON is validated against a
    pydantic model instead of being silently dropped on a bad payload.
    Warn-and-default was chosen over raising -- see the issue for the
    reasoning -- so every case here asserts the settings object still
    comes back usable (with defaults) rather than an exception."""

    def setUp(self):
        self._prev_preset = os.environ.get("MARCUT_METADATA_PRESET")
        self._prev_json = os.environ.get("MARCUT_METADATA_SETTINGS_JSON")
        self._prev_args = os.environ.get("MARCUT_METADATA_ARGS")
        os.environ.pop("MARCUT_METADATA_PRESET", None)
        os.environ.pop("MARCUT_METADATA_SETTINGS_JSON", None)
        os.environ.pop("MARCUT_METADATA_ARGS", None)

    def tearDown(self):
        for name, prev in (
            ("MARCUT_METADATA_PRESET", self._prev_preset),
            ("MARCUT_METADATA_SETTINGS_JSON", self._prev_json),
            ("MARCUT_METADATA_ARGS", self._prev_args),
        ):
            if prev is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = prev

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_valid_payload_applies_exactly_as_before(self):
        os.environ["MARCUT_METADATA_SETTINGS_JSON"] = json.dumps({
            "clean_author": False,
            "clean_company": False,
        })
        with _no_warnings(self):
            settings = MetadataCleaningSettings.from_environment([])
        self.assertFalse(settings.clean_author)
        self.assertFalse(settings.clean_company)
        # Untouched fields keep their defaults.
        self.assertTrue(settings.clean_thumbnail)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_malformed_json_produces_diagnostic_and_defaults(self):
        os.environ["MARCUT_METADATA_SETTINGS_JSON"] = "{not valid json"
        with self.assertWarns(RuntimeWarning) as caught:
            settings = MetadataCleaningSettings.from_environment([])
        self.assertIn("MARCUT_METADATA_SETTINGS_JSON", str(caught.warning))
        # Falls back to defaults rather than raising or half-applying.
        default = MetadataCleaningSettings()
        for f in fields(settings):
            self.assertEqual(getattr(settings, f.name), getattr(default, f.name), msg=f.name)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_wellformed_wrong_shape_produces_same_diagnostic(self):
        # Valid JSON, but a top-level array rather than an object.
        os.environ["MARCUT_METADATA_SETTINGS_JSON"] = json.dumps(["clean_author", False])
        with self.assertWarns(RuntimeWarning) as caught:
            settings = MetadataCleaningSettings.from_environment([])
        self.assertIn("MARCUT_METADATA_SETTINGS_JSON", str(caught.warning))
        default = MetadataCleaningSettings()
        for f in fields(settings):
            self.assertEqual(getattr(settings, f.name), getattr(default, f.name), msg=f.name)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_settings_key_present_but_wrong_type_is_also_flagged(self):
        # A "settings" key that isn't itself an object is a shape error too,
        # not a silent fall-through to the flat top-level keys.
        os.environ["MARCUT_METADATA_SETTINGS_JSON"] = json.dumps({
            "settings": "not-an-object",
            "clean_author": False,
        })
        with self.assertWarns(RuntimeWarning):
            settings = MetadataCleaningSettings.from_environment([])
        self.assertTrue(settings.clean_author)  # default, not applied

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_absent_variable_yields_defaults_with_no_diagnostic(self):
        with _no_warnings(self):
            settings = MetadataCleaningSettings.from_environment([])
        default = MetadataCleaningSettings()
        for f in fields(settings):
            self.assertEqual(getattr(settings, f.name), getattr(default, f.name), msg=f.name)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_unrecognised_cli_arg_warns_but_does_not_raise(self):
        with self.assertWarns(RuntimeWarning) as caught:
            settings = MetadataCleaningSettings.from_cli_args([
                "--no-clean-company",
                "--totally-bogus-flag",
            ])
        self.assertIn("bogus-flag", str(caught.warning))
        self.assertFalse(settings.clean_company)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.docx_io not available")
    def test_preset_none_sentinel_does_not_warn(self):
        with _no_warnings(self):
            settings = MetadataCleaningSettings.from_cli_args(["--preset-none"])
        self.assertIsInstance(settings, MetadataCleaningSettings)


class _no_warnings:
    """Context manager asserting no warnings were emitted in its block."""

    def __init__(self, test_case):
        self._test_case = test_case

    def __enter__(self):
        self._cm = warnings.catch_warnings(record=True)
        self._records = self._cm.__enter__()
        warnings.simplefilter("always")
        return self._records

    def __exit__(self, exc_type, exc, tb):
        self._cm.__exit__(exc_type, exc, tb)
        if exc_type is None:
            self._test_case.assertEqual(
                [str(r.message) for r in self._records], [],
                "expected no warnings to be emitted",
            )
        return False


class TestScrubReportPrePostValues(unittest.TestCase):
    """The report's groups, values and export budgets.

    P8: ``_build_scrub_report`` derives all of this from one inventory
    built off a real package, so these drive it with real documents
    instead of hand-built before/after dicts.
    """

    def _package(self, tmpdir, name="input.docx", *, title=None, media=None):
        """A minimal but *valid* OPC package the probes can actually read."""
        path = os.path.join(tmpdir, name)
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
            'package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Default Extension="bin" ContentType="image/png"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.'
            'openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.'
            'openxmlformats-package.core-properties+xml"/></Types>'
        )
        root_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.'
            'org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/><Relationship Id="rId2" Type="http://schemas.'
            'openxmlformats.org/package/2006/relationships/metadata/core-properties" '
            'Target="docProps/core.xml"/></Relationships>'
        )
        core = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/'
            '2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:creator>Alice Example</dc:creator><dc:title>{title or "A title"}</dc:title>'
            '</cp:coreProperties>'
        )
        document = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
            '2006/main"><w:body><w:p><w:r><w:t>Body</w:t></w:r></w:p><w:sectPr/>'
            '</w:body></w:document>'
        )
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", root_rels)
            zf.writestr("docProps/core.xml", core)
            zf.writestr("word/document.xml", document)
            for media_name, payload in (media or {}).items():
                zf.writestr(media_name, payload)
        return path

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.pipeline not available")
    def test_a_setting_that_is_off_reports_the_surface_as_preserved(self):
        settings = MetadataCleaningSettings.from_preset("none")
        with tempfile.TemporaryDirectory() as tmpdir:
            package_path = self._package(tmpdir)
            report, _inventory = pipeline._build_scrub_report(  # pylint: disable=protected-access
                settings, input_path=package_path, mode="inspect", report_dir=None,
            )
        author_row = next(
            row for row in report["groups"]["Core Properties"]
            if row["field"] == "Author"
        )
        self.assertEqual(author_row["before"], "Alice Example")
        self.assertEqual(author_row["status"], "preserved")
        self.assertEqual(report["summary"]["total_cleaned"], 0)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.pipeline not available")
    def test_a_setting_that_removed_the_surface_reports_it_as_cleaned(self):
        settings = MetadataCleaningSettings.from_preset("maximum")
        with tempfile.TemporaryDirectory() as tmpdir:
            package_path = self._package(tmpdir)
            output_path = os.path.join(tmpdir, "out.docx")
            ok, error, report = pipeline.scrub_metadata_only(package_path, output_path)
            self.assertTrue(ok, error)
        author_row = next(
            row for row in report["groups"]["Core Properties"]
            if row["field"] == "Author"
        )
        self.assertEqual(author_row["before"], "Alice Example")
        self.assertEqual(author_row["status"], "cleaned")
        self.assertGreater(report["summary"]["total_cleaned"], 0)
        del settings

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.pipeline not available")
    def test_input_file_info_snapshot_is_respected(self):
        settings = MetadataCleaningSettings.from_preset("none")
        with tempfile.TemporaryDirectory() as tmpdir:
            package_path = self._package(tmpdir)
            report, _inventory = pipeline._build_scrub_report(  # pylint: disable=protected-access
                settings,
                input_path=package_path,
                mode="inspect",
                input_file_info={
                    "sha256": "prehash",
                    "file_name": "input.docx",
                    "file_extension": "docx",
                    "mime_type": "application/octet-stream",
                    "size_bytes": 123,
                },
                report_dir=None,
            )
        self.assertEqual(report["file_info"]["input"]["sha256"], "prehash")
        self.assertEqual(report["summary"]["input_sha256"], "prehash")

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.pipeline not available")
    def test_forensic_exports_are_disabled_by_default(self):
        settings = MetadataCleaningSettings.from_preset("none")
        with tempfile.TemporaryDirectory() as tmpdir:
            package_path = self._package(
                tmpdir, media={"word/media/image1.bin": b"raw-binary"}
            )
            report, _inventory = pipeline._build_scrub_report(  # pylint: disable=protected-access
                settings,
                input_path=package_path,
                mode="inspect",
                file_path=package_path,
                report_dir=tmpdir,
            )

            self.assertNotIn("binary_exports", report)
            self.assertNotIn("deep_explorer", report)
            warning_codes = {warning["code"] for warning in report.get("warnings", [])}
            self.assertIn("FORENSIC_BINARY_EXPORTS_DISABLED", warning_codes)
            self.assertIn("DEEP_EXPLORER_DISABLED", warning_codes)
            self.assertFalse(os.path.exists(os.path.join(tmpdir, "binaries")))
            self.assertFalse(os.path.exists(os.path.join(tmpdir, "forensic_explorer")))

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.pipeline not available")
    def test_binary_parts_are_enumerated_without_being_read_when_exports_are_off(self):
        """P8: the disabled path still has to know the document carries
        binaries so it can say they were not written out -- but it must
        not pull their bytes into memory to find out."""
        with tempfile.TemporaryDirectory() as tmpdir:
            package_path = self._package(
                tmpdir, media={"word/media/image1.bin": b"x" * 128}
            )
            parts = pipeline._collect_binary_parts(  # pylint: disable=protected-access
                package_path, read_bytes=False
            )
        self.assertEqual(len(parts), 1)
        self.assertNotIn("data", parts[0])
        self.assertEqual(parts[0]["size"], 128)
        self.assertEqual(parts[0]["type"], "image")

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.pipeline not available")
    def test_report_values_are_bounded_with_warnings(self):
        settings = MetadataCleaningSettings.from_preset("none")
        previous = os.environ.get("MARCUT_METADATA_REPORT_MAX_STRING_CHARS")
        os.environ["MARCUT_METADATA_REPORT_MAX_STRING_CHARS"] = "16"
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                package_path = self._package(tmpdir, title="T" * 200)
                report, _inventory = pipeline._build_scrub_report(  # pylint: disable=protected-access
                    settings, input_path=package_path, mode="inspect", report_dir=None,
                )
        finally:
            if previous is None:
                os.environ.pop("MARCUT_METADATA_REPORT_MAX_STRING_CHARS", None)
            else:
                os.environ["MARCUT_METADATA_REPORT_MAX_STRING_CHARS"] = previous

        title_row = next(
            row for row in report["groups"]["Core Properties"]
            if row["field"] == "Title"
        )
        # P8: the *inventory* applies this same budget first (the plan
        # deliberately reuses MARCUT_METADATA_REPORT_MAX_STRING_CHARS for
        # it), so the row already holds the bounded string rather than the
        # report serializer's truncation envelope. Either way the value is
        # bounded and the run says so.
        self.assertEqual(title_row["before"], "T" * 16)
        warning_codes = {warning["code"] for warning in report.get("warnings", [])}
        self.assertIn("METADATA_REPORT_VALUE_TRUNCATED", warning_codes)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.pipeline not available")
    def test_an_image_over_the_media_budget_is_named_not_silently_dropped(self):
        """The scrub path says so (``IMAGE_METADATA_SNIFF_SKIPPED`` from
        ``probes/media.py``); the report has to say the same thing, or it
        claims an image carries no metadata when nobody ever looked.

        P8: the warning reaches the report through the inventory now, and
        must do so whether or not the inventory payload itself is emitted.
        """
        from marcut.docx_pkg.probes import media as media_probe
        from tests import binary_fixtures as bfx

        settings = MetadataCleaningSettings.from_preset("none")
        original = media_probe.MAX_MEDIA_BYTES
        media_probe.MAX_MEDIA_BYTES = 4  # smaller than any real image
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                package_path = self._package(
                    tmpdir, media={"word/media/huge.bin": bfx.build_jpeg()}
                )
                report, _inventory = pipeline._build_scrub_report(  # pylint: disable=protected-access
                    settings, input_path=package_path, mode="inspect", report_dir=None,
                )
        finally:
            media_probe.MAX_MEDIA_BYTES = original

        warning_codes = [w["code"] for w in report.get("warnings", [])]
        self.assertIn("IMAGE_METADATA_SNIFF_SKIPPED", warning_codes)

    @unittest.skipUnless(IMPORTS_SUCCESS, "marcut.pipeline not available")
    def test_forensic_exports_are_bounded_and_private_when_enabled(self):
        settings = MetadataCleaningSettings.from_preset("none")
        previous = {key: os.environ.get(key) for key in (
            "MARCUT_ENABLE_FORENSIC_EXPORTS",
            "MARCUT_REPORT_EXPORT_MAX_COUNT",
            "MARCUT_DEEP_EXPLORER_MAX_TEXT_CHARS",
        )}
        os.environ["MARCUT_ENABLE_FORENSIC_EXPORTS"] = "1"
        os.environ["MARCUT_REPORT_EXPORT_MAX_COUNT"] = "1"
        os.environ["MARCUT_DEEP_EXPLORER_MAX_TEXT_CHARS"] = "8"
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                package_path = self._package(tmpdir, media={
                    "word/media/image1.bin": b"raw-binary",
                    "word/media/image2.bin": b"extra",
                })
                report, _inventory = pipeline._build_scrub_report(  # pylint: disable=protected-access
                    settings,
                    input_path=package_path,
                    mode="inspect",
                    file_path=package_path,
                    report_dir=tmpdir,
                )

                self.assertEqual(len(report.get("binary_exports", [])), 1)
                exported_path = os.path.join(tmpdir, report["binary_exports"][0]["path"])
                self.assertTrue(os.path.exists(exported_path))
                self.assertEqual(stat.S_IMODE(os.stat(exported_path).st_mode), 0o600)
                warning_codes = {warning["code"] for warning in report.get("warnings", [])}
                self.assertIn("FORENSIC_BINARY_EXPORT_COUNT_LIMIT", warning_codes)
                self.assertIn("DEEP_EXPLORER_TEXT_TRUNCATED", warning_codes)
                raw_text_path = os.path.join(tmpdir, report["deep_explorer"]["pre"]["raw_text_path"])
                self.assertEqual(stat.S_IMODE(os.stat(raw_text_path).st_mode), 0o600)
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

class TestMetadataScrubReport(unittest.TestCase):
    """Integration tests that require python-docx."""

    @staticmethod
    def _read_zip_entry(path: str, name: str) -> bytes:
        with zipfile.ZipFile(path) as zf:
            return zf.read(name)

    @staticmethod
    def _patch_zip(path: str, updates: dict, new_entries: dict | None = None) -> None:
        new_entries = new_entries or {}
        temp_path = path + ".tmp"
        with zipfile.ZipFile(path, "r") as zin:
            existing = {item.filename for item in zin.infolist()}
            with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    name = item.filename
                    data = updates.get(name, zin.read(name))
                    zout.writestr(item, data)
                for name, data in new_entries.items():
                    if name not in existing:
                        zout.writestr(name, data)
        os.replace(temp_path, path)

    @staticmethod
    def _add_override(content_types: bytes, part_name: str, content_type: str) -> bytes:
        root = ET.fromstring(content_types)
        ns = root.tag.split("}")[0].strip("{")
        for override in root.findall(f"{{{ns}}}Override"):
            if override.get("PartName") == part_name:
                return content_types
        ET.SubElement(root, f"{{{ns}}}Override", {
            "PartName": part_name,
            "ContentType": content_type,
        })
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    @staticmethod
    def _add_relationship(rels_xml: bytes, rel_id: str, rel_type: str, target: str) -> bytes:
        root = ET.fromstring(rels_xml)
        ns = root.tag.split("}")[0].strip("{")
        for rel in root.findall(f"{{{ns}}}Relationship"):
            if rel.get("Id") == rel_id:
                return rels_xml
        ET.SubElement(root, f"{{{ns}}}Relationship", {
            "Id": rel_id,
            "Type": rel_type,
            "Target": target,
        })
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    def _make_docx_with_header(self, path: str) -> None:
        doc = Document()
        doc.add_paragraph("Metadata scrub test document.")
        header = doc.sections[0].header
        header.paragraphs[0].text = "Header content"
        doc.save(path)

    def _inject_mail_merge(self, path: str) -> None:
        document_xml = self._read_zip_entry(path, "word/document.xml")
        root = ET.fromstring(document_xml)
        w_ns = root.tag.split("}")[0].strip("{")
        body = root.find(f"{{{w_ns}}}body")
        para = ET.SubElement(body, f"{{{w_ns}}}p")
        fld = ET.SubElement(para, f"{{{w_ns}}}fldSimple")
        fld.set(f"{{{w_ns}}}instr", " MERGEFIELD FirstName \\* MERGEFORMAT ")
        run = ET.SubElement(fld, f"{{{w_ns}}}r")
        text = ET.SubElement(run, f"{{{w_ns}}}t")
        text.text = "FirstName"
        updated_doc = ET.tostring(root, encoding="utf-8", xml_declaration=True)

        settings_xml = self._read_zip_entry(path, "word/settings.xml")
        settings_root = ET.fromstring(settings_xml)
        w_ns = settings_root.tag.split("}")[0].strip("{")
        mail_merge = ET.SubElement(settings_root, f"{{{w_ns}}}mailMerge")
        ET.SubElement(mail_merge, f"{{{w_ns}}}dataSource")
        ET.SubElement(mail_merge, f"{{{w_ns}}}headerSource")
        updated_settings = ET.tostring(settings_root, encoding="utf-8", xml_declaration=True)

        self._patch_zip(path, {
            "word/document.xml": updated_doc,
            "word/settings.xml": updated_settings,
        })

    def _inject_complex_mail_merge_field(self, path: str) -> None:
        """A *complex* (fldChar begin/separate/end) MERGEFIELD, unlike
        ``_inject_mail_merge``'s ``fldSimple`` case, with a bold ``begin``
        run and a plain (no ``w:rPr``, N10's "childless template run")
        result run -- so a wrong fallback to the begin run's formatting is
        observable: the replacement run would come out bold when it must
        not.
        """
        document_xml = self._read_zip_entry(path, "word/document.xml")
        root = ET.fromstring(document_xml)
        w_ns = root.tag.split("}")[0].strip("{")

        def q(tag: str) -> str:
            return f"{{{w_ns}}}{tag}"

        body = root.find(q("body"))
        para = ET.SubElement(body, q("p"))

        begin_run = ET.SubElement(para, q("r"))
        begin_rpr = ET.SubElement(begin_run, q("rPr"))
        ET.SubElement(begin_rpr, q("b"))
        begin_fld = ET.SubElement(begin_run, q("fldChar"))
        begin_fld.set(q("fldCharType"), "begin")

        instr_run = ET.SubElement(para, q("r"))
        instr = ET.SubElement(instr_run, q("instrText"))
        instr.text = " MERGEFIELD LastName \\* MERGEFORMAT "

        sep_run = ET.SubElement(para, q("r"))
        sep_fld = ET.SubElement(sep_run, q("fldChar"))
        sep_fld.set(q("fldCharType"), "separate")

        # The template/result run: no w:rPr at all.
        result_run = ET.SubElement(para, q("r"))
        result_t = ET.SubElement(result_run, q("t"))
        result_t.text = "LastName"

        end_run = ET.SubElement(para, q("r"))
        end_fld = ET.SubElement(end_run, q("fldChar"))
        end_fld.set(q("fldCharType"), "end")

        updated_doc = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        self._patch_zip(path, {"word/document.xml": updated_doc})

    def _inject_hidden_text(self, path: str) -> None:
        document_xml = self._read_zip_entry(path, "word/document.xml")
        root = ET.fromstring(document_xml)
        w_ns = root.tag.split("}")[0].strip("{")
        body = root.find(f"{{{w_ns}}}body")
        para = ET.SubElement(body, f"{{{w_ns}}}p")
        run = ET.SubElement(para, f"{{{w_ns}}}r")
        rpr = ET.SubElement(run, f"{{{w_ns}}}rPr")
        ET.SubElement(rpr, f"{{{w_ns}}}vanish")
        text = ET.SubElement(run, f"{{{w_ns}}}t")
        text.text = "Hidden content"
        updated_doc = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        self._patch_zip(path, {"word/document.xml": updated_doc})

    def _inject_data_binding(self, path: str) -> None:
        document_xml = self._read_zip_entry(path, "word/document.xml")
        root = ET.fromstring(document_xml)
        w_ns = root.tag.split("}")[0].strip("{")
        body = root.find(f"{{{w_ns}}}body")
        sdt = ET.SubElement(body, f"{{{w_ns}}}sdt")
        sdt_pr = ET.SubElement(sdt, f"{{{w_ns}}}sdtPr")
        ET.SubElement(sdt_pr, f"{{{w_ns}}}dataBinding")
        sdt_content = ET.SubElement(sdt, f"{{{w_ns}}}sdtContent")
        run = ET.SubElement(sdt_content, f"{{{w_ns}}}r")
        text = ET.SubElement(run, f"{{{w_ns}}}t")
        text.text = "Bound content"
        updated_doc = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        self._patch_zip(path, {"word/document.xml": updated_doc})

    def _inject_invisible_shape(self, path: str) -> None:
        document_xml = self._read_zip_entry(path, "word/document.xml")
        root = ET.fromstring(document_xml)
        w_ns = root.tag.split("}")[0].strip("{")
        body = root.find(f"{{{w_ns}}}body")
        para = ET.SubElement(body, f"{{{w_ns}}}p")
        run = ET.SubElement(para, f"{{{w_ns}}}r")
        pict = ET.SubElement(run, f"{{{w_ns}}}pict")
        v_ns = "urn:schemas-microsoft-com:vml"
        shape = ET.SubElement(pict, f"{{{v_ns}}}shape")
        shape.set("style", "visibility:hidden")
        updated_doc = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        self._patch_zip(path, {"word/document.xml": updated_doc})

    def _inject_hyperlink_base(self, path: str) -> None:
        app_xml = self._read_zip_entry(path, "docProps/app.xml")
        root = ET.fromstring(app_xml)
        ep_ns = root.tag.split("}")[0].strip("{")
        hb = ET.SubElement(root, f"{{{ep_ns}}}HyperlinkBase")
        hb.text = "https://example.com/base"
        updated_app = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        self._patch_zip(path, {"docProps/app.xml": updated_app})

    def _inject_custom_xml(self, path: str) -> None:
        content_types = self._read_zip_entry(path, "[Content_Types].xml")
        content_types = self._add_override(
            content_types,
            "/docProps/custom.xml",
            "application/vnd.openxmlformats-officedocument.custom-properties+xml",
        )
        content_types = self._add_override(
            content_types,
            "/customXml/item1.xml",
            "application/xml",
        )
        custom_props = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
            b'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            b'<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="ClientId">'
            b'<vt:lpwstr>ABC-123</vt:lpwstr></property></Properties>'
        )
        custom_xml = b'<?xml version="1.0" encoding="UTF-8"?><foo xmlns="http://example.com/custom">bar</foo>'
        rels_xml = self._read_zip_entry(path, "_rels/.rels")
        rels_xml = self._add_relationship(
            rels_xml,
            "rIdCustomProps",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties",
            "docProps/custom.xml",
        )
        doc_rels = self._read_zip_entry(path, "word/_rels/document.xml.rels")
        doc_rels = self._add_relationship(
            doc_rels,
            "rIdCustomXml",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml",
            "../customXml/item1.xml",
        )
        self._patch_zip(
            path,
            {
                "[Content_Types].xml": content_types,
                "_rels/.rels": rels_xml,
                "word/_rels/document.xml.rels": doc_rels,
            },
            {
                "docProps/custom.xml": custom_props,
                "customXml/item1.xml": custom_xml,
            },
        )

    @staticmethod
    def _find_part(path: str, prefix: str) -> str | None:
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if name.startswith(prefix):
                    return name
        return None

    def _inject_watermark(self, path: str) -> None:
        header_part = self._find_part(path, "word/header")
        if not header_part:
            raise AssertionError("header part not found for watermark injection")
        header_xml = self._read_zip_entry(path, header_part)
        root = ET.fromstring(header_xml)
        w_ns = root.tag.split("}")[0].strip("{")
        para = root.find(f"{{{w_ns}}}p")
        if para is None:
            para = ET.SubElement(root, f"{{{w_ns}}}p")
        run = ET.SubElement(para, f"{{{w_ns}}}r")
        pict = ET.SubElement(run, f"{{{w_ns}}}pict")
        v_ns = "urn:schemas-microsoft-com:vml"
        shape = ET.SubElement(pict, f"{{{v_ns}}}shape")
        shape.set("id", "PowerPlusWaterMarkObject")
        shape.set("style", "mso-position-horizontal:center; mso-position-vertical:center; z-index:-1")
        updated_header = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        self._patch_zip(path, {header_part: updated_header})

    def _inject_document_versions(self, path: str) -> None:
        content_types = self._read_zip_entry(path, "[Content_Types].xml")
        content_types = self._add_override(content_types, "/word/versions/versions.xml", "application/xml")
        doc_rels = self._read_zip_entry(path, "word/_rels/document.xml.rels")
        doc_rels = self._add_relationship(
            doc_rels,
            "rIdVersions",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/versions",
            "versions/versions.xml",
        )
        versions_xml = b'<?xml version="1.0" encoding="UTF-8"?><versions xmlns="http://example.com/versions" />'
        self._patch_zip(
            path,
            {
                "[Content_Types].xml": content_types,
                "word/_rels/document.xml.rels": doc_rels,
            },
            {"word/versions/versions.xml": versions_xml},
        )

    def _inject_ink_annotations(self, path: str) -> None:
        content_types = self._read_zip_entry(path, "[Content_Types].xml")
        content_types = self._add_override(content_types, "/word/ink/ink1.xml", "application/xml")
        doc_rels = self._read_zip_entry(path, "word/_rels/document.xml.rels")
        doc_rels = self._add_relationship(
            doc_rels,
            "rIdInk",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/ink",
            "ink/ink1.xml",
        )
        ink_xml = b'<?xml version="1.0" encoding="UTF-8"?><ink xmlns="http://example.com/ink" />'
        self._patch_zip(
            path,
            {
                "[Content_Types].xml": content_types,
                "word/_rels/document.xml.rels": doc_rels,
            },
            {"word/ink/ink1.xml": ink_xml},
        )

    def _copy_docx(self, source: str, name: str) -> str:
        import shutil

        path = os.path.join(self.temp_dir, name)
        shutil.copy2(source, path)
        return path

    def _run_scrub(self, input_path: str, output_name: str, metadata_args: str = "") -> tuple[str, dict]:
        output_docx = os.path.join(self.temp_dir, output_name)
        prev_args = os.environ.get("MARCUT_METADATA_ARGS")
        os.environ["MARCUT_METADATA_ARGS"] = metadata_args
        try:
            success, error, report = pipeline.scrub_metadata_only(
                input_path=input_path,
                output_path=output_docx,
                debug=False,
            )
        finally:
            if prev_args is None:
                os.environ.pop("MARCUT_METADATA_ARGS", None)
            else:
                os.environ["MARCUT_METADATA_ARGS"] = prev_args
        self.assertTrue(success, msg=error or "scrub failed")
        return output_docx, report

    @staticmethod
    def _extract_text(xml_bytes: bytes) -> str:
        root = ET.fromstring(xml_bytes)
        texts = []
        for el in root.iter():
            if el.tag.endswith("}t") and el.text:
                texts.append(el.text)
        return "".join(texts)

    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.mkdtemp(prefix="marcut_metadata_")
        cls.input_docx = None
        if not (DOCX_AVAILABLE and IMPORTS_SUCCESS):
            return

        doc = Document()
        doc.add_paragraph("Metadata scrub test document.")
        doc.core_properties.author = "Test Author"
        doc.core_properties.title = "Test Title"
        cls.input_docx = os.path.join(cls.temp_dir, "input.docx")
        doc.save(cls.input_docx)

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(cls.temp_dir):
            import shutil
            shutil.rmtree(cls.temp_dir)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_scrub_report_groups(self):
        output_docx, report = self._run_scrub(self.input_docx, "output.docx")
        self.assertIn("groups", report)
        self.assertIn("summary", report)

        expected_groups = {
            "App Properties",
            "Core Properties",
            "Custom Properties",
            "Document Structure",
            "Embedded Content",
            "Advanced Hardening",
        }
        self.assertEqual(set(report["groups"].keys()), expected_groups)

        for group_name, items in report["groups"].items():
            self.assertIsInstance(items, list)
            self.assertGreater(len(items), 0, msg=f"{group_name} empty")
            for item in items:
                self.assertIn("field", item)
                self.assertIn("before", item)
                self.assertIn("after", item)
                self.assertIn("status", item)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_scrub_report_includes_new_fields(self):
        output_docx, report = self._run_scrub(self.input_docx, "report_fields.docx")
        self.assertTrue(os.path.exists(output_docx))

        # P8: a row exists only for a surface the document actually has.
        # The fixture carries no docProps/app.xml HyperlinkBase, so the
        # legacy table's permanently-"unchanged" Hyperlink Base row is gone.
        app_fields = {item["field"] for item in report["groups"]["App Properties"]}
        self.assertIn("Application", app_fields)
        self.assertNotIn("Hyperlink Base", app_fields)

        custom_fields = {item["field"] for item in report["groups"]["Custom Properties"]}
        self.assertIn("Custom Properties & Custom XML", custom_fields)

        # The surfaces this plain fixture actually carries. The rest of
        # the group's vocabulary (Mail Merge Data, Data Bindings, Document
        # Versions, Ink Annotations, Hidden Text, Invisible Objects,
        # Headers & Footers, Watermarks) has its own test below, each
        # against a document that has the surface -- the legacy table
        # listed all of them on every document whether or not it did.
        doc_fields = {item["field"] for item in report["groups"]["Document Structure"]}
        for name in ["RSIDs", "Document GUID", "Spell/Grammar State", "Editor State"]:
            self.assertIn(name, doc_fields)
        self.assertNotIn("Watermarks", doc_fields)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_scrub_accepts_track_changes_for_final_copy(self):
        input_docx = self._copy_docx(self.input_docx, "track_changes_input.docx")
        document_xml = self._read_zip_entry(input_docx, "word/document.xml")
        original_text = b"<w:t>Metadata scrub test document.</w:t>"
        revised_text = (
            b"<w:del w:id=\"1\"><w:r><w:delText>Client Secret</w:delText></w:r></w:del>"
            b"<w:ins w:id=\"2\"><w:r><w:t>PERSON_1</w:t></w:r></w:ins>"
        )
        self.assertIn(original_text, document_xml)
        self._patch_zip(input_docx, {
            "word/document.xml": document_xml.replace(original_text, revised_text, 1)
        })

        output_docx, _report = self._run_scrub(input_docx, "track_changes_final.docx")

        final_xml = self._read_zip_entry(output_docx, "word/document.xml")
        final_text = self._extract_text(final_xml)
        self.assertIn("PERSON_1", final_text)
        self.assertNotIn("Client Secret", final_text)
        self.assertNotIn(b"delText", final_xml)
        self.assertNotIn(b"<w:del", final_xml)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_mail_merge_cleanup(self):
        input_docx = self._copy_docx(self.input_docx, "mail_merge_input.docx")
        self._inject_mail_merge(input_docx)
        output_docx, _report = self._run_scrub(input_docx, "mail_merge_output.docx")

        settings_xml = self._read_zip_entry(output_docx, "word/settings.xml")
        self.assertNotIn(b"mailMerge", settings_xml)

        doc_xml = self._read_zip_entry(output_docx, "word/document.xml")
        text = self._extract_text(doc_xml)
        self.assertIn("<<FirstName>>", text)
        self.assertNotIn("MERGEFIELD", text)
        self.assertNotIn(b"MERGEFIELD", doc_xml)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_complex_mail_merge_field_with_childless_template_run(self):
        """N10: ``_convert_mail_merge_fields`` used to pick the replacement
        run's formatting with ``template_run or run``, which truth-tests an
        lxml element instead of comparing it to ``None`` -- a FutureWarning
        today, and (per lxml's own deprecation notice) headed toward always
        evaluating truthy regardless of children in a future release, which
        would silently start preferring the wrong run's formatting. Here
        the begin run is bold and the template (result) run has no
        ``w:rPr`` at all; the replacement must come out with the template
        run's (plain) formatting, never the begin run's bold.
        """
        import warnings

        input_docx = self._copy_docx(self.input_docx, "complex_mail_merge_input.docx")
        self._inject_complex_mail_merge_field(input_docx)

        with warnings.catch_warnings():
            warnings.simplefilter("error", FutureWarning)
            output_docx, _report = self._run_scrub(input_docx, "complex_mail_merge_output.docx")

        doc_xml = self._read_zip_entry(output_docx, "word/document.xml")
        text = self._extract_text(doc_xml)
        self.assertIn("<<LastName>>", text)
        self.assertNotIn("MERGEFIELD", text)

        root = ET.fromstring(doc_xml)
        w_ns = root.tag.split("}")[0].strip("{")
        replacement_run = None
        for run in root.iter(f"{{{w_ns}}}r"):
            t = run.find(f"{{{w_ns}}}t")
            if t is not None and t.text == "<<LastName>>":
                replacement_run = run
                break
        self.assertIsNotNone(replacement_run, "expected the replacement run in the output")
        rpr = replacement_run.find(f"{{{w_ns}}}rPr")
        self.assertIsNone(
            rpr,
            "replacement run must carry the childless template run's (no) "
            "formatting, not the bold begin run's",
        )

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_data_bindings_removed(self):
        input_docx = self._copy_docx(self.input_docx, "data_bindings_input.docx")
        self._inject_data_binding(input_docx)
        output_docx, _report = self._run_scrub(input_docx, "data_bindings_output.docx")

        doc_xml = self._read_zip_entry(output_docx, "word/document.xml")
        root = ET.fromstring(doc_xml)
        self.assertEqual(sum(1 for el in root.iter() if el.tag.endswith("}dataBinding")), 0)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_hidden_text_removed(self):
        input_docx = self._copy_docx(self.input_docx, "hidden_text_input.docx")
        self._inject_hidden_text(input_docx)
        output_docx, _report = self._run_scrub(input_docx, "hidden_text_output.docx")

        doc_xml = self._read_zip_entry(output_docx, "word/document.xml")
        root = ET.fromstring(doc_xml)
        self.assertEqual(sum(1 for el in root.iter() if el.tag.endswith("}vanish")), 0)
        self.assertNotIn("Hidden content", self._extract_text(doc_xml))

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_invisible_objects_removed(self):
        input_docx = self._copy_docx(self.input_docx, "invisible_input.docx")
        self._inject_invisible_shape(input_docx)
        output_docx, _report = self._run_scrub(input_docx, "invisible_output.docx")

        doc_xml = self._read_zip_entry(output_docx, "word/document.xml")
        self.assertNotIn(b"visibility:hidden", doc_xml)
        self.assertNotIn(b"visibility: hidden", doc_xml)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_hyperlink_base_removed(self):
        input_docx = self._copy_docx(self.input_docx, "hyperlink_base_input.docx")
        self._inject_hyperlink_base(input_docx)
        output_docx, _report = self._run_scrub(input_docx, "hyperlink_base_output.docx")

        app_xml = self._read_zip_entry(output_docx, "docProps/app.xml")
        root = ET.fromstring(app_xml)
        self.assertEqual(sum(1 for el in root.iter() if el.tag.endswith("}HyperlinkBase")), 0)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_custom_xml_report_details(self):
        input_docx = self._copy_docx(self.input_docx, "custom_xml_input.docx")
        self._inject_custom_xml(input_docx)
        output_docx, report = self._run_scrub(input_docx, "custom_xml_output.docx")

        custom_group = report["groups"]["Custom Properties"]
        entry = next(item for item in custom_group if item["field"] == "Custom Properties & Custom XML")
        before = entry["before"]
        # P8: the row's value is the probe's own observation payload now,
        # not a hand-shaped {custom_property_names, custom_xml_parts,
        # custom_xml_rel_count} dict assembled in the report builder. Two
        # probes share this glossary key (docprops.custom and
        # docprops.custom.typed), so it is a list of their payloads.
        flattened = json.dumps(before)
        self.assertIn("ClientId", flattened)
        self.assertIn("customXml/item1.xml", flattened)

        with zipfile.ZipFile(output_docx) as zf:
            names = set(zf.namelist())
        self.assertNotIn("docProps/custom.xml", names)
        self.assertNotIn("customXml/item1.xml", names)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_document_versions_removed(self):
        input_docx = self._copy_docx(self.input_docx, "versions_input.docx")
        self._inject_document_versions(input_docx)
        output_docx, report = self._run_scrub(input_docx, "versions_output.docx")

        doc_group = report["groups"]["Document Structure"]
        versions_entry = next(item for item in doc_group if item["field"] == "Document Versions")
        # P8: the part names themselves, not a "<n> parts" summary string
        # the report builder used to compose.
        self.assertIn("word/versions/versions.xml", json.dumps(versions_entry["before"]))

        with zipfile.ZipFile(output_docx) as zf:
            names = set(zf.namelist())
        self.assertNotIn("word/versions/versions.xml", names)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_ink_annotations_removed(self):
        input_docx = self._copy_docx(self.input_docx, "ink_input.docx")
        self._inject_ink_annotations(input_docx)
        output_docx, report = self._run_scrub(input_docx, "ink_output.docx")

        doc_group = report["groups"]["Document Structure"]
        ink_entry = next(item for item in doc_group if item["field"] == "Ink Annotations")
        self.assertIn("word/ink/ink1.xml", json.dumps(ink_entry["before"]))

        with zipfile.ZipFile(output_docx) as zf:
            names = set(zf.namelist())
        self.assertNotIn("word/ink/ink1.xml", names)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_headers_footers_removed(self):
        input_docx = os.path.join(self.temp_dir, "headers_input.docx")
        self._make_docx_with_header(input_docx)
        output_docx, _report = self._run_scrub(input_docx, "headers_output.docx")

        with zipfile.ZipFile(output_docx) as zf:
            names = set(zf.namelist())
        self.assertFalse(any(name.startswith("word/header") for name in names))
        self.assertFalse(any(name.startswith("word/footer") for name in names))

        doc_xml = self._read_zip_entry(output_docx, "word/document.xml")
        root = ET.fromstring(doc_xml)
        self.assertEqual(sum(1 for el in root.iter() if el.tag.endswith("}headerReference")), 0)
        self.assertEqual(sum(1 for el in root.iter() if el.tag.endswith("}footerReference")), 0)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_watermarks_removed(self):
        input_docx = os.path.join(self.temp_dir, "watermark_input.docx")
        self._make_docx_with_header(input_docx)
        self._inject_watermark(input_docx)
        output_docx, _report = self._run_scrub(
            input_docx,
            "watermark_output.docx",
            metadata_args="--no-clean-headers-footers",
        )

        header_part = self._find_part(output_docx, "word/header")
        self.assertIsNotNone(header_part)
        header_xml = self._read_zip_entry(output_docx, header_part)
        self.assertNotIn(b"WaterMark", header_xml)
        self.assertNotIn(b"watermark", header_xml.lower())

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_proof_state_valid(self):
        output_docx, _report = self._run_scrub(self.input_docx, "proofstate.docx")

        with zipfile.ZipFile(output_docx) as zf:
            data = zf.read("word/settings.xml")
        root = ET.fromstring(data)
        proof_states = [el for el in root.iter() if el.tag.endswith("}proofState")]
        self.assertEqual(len(proof_states), 1)
        attrs = proof_states[0].attrib
        for key in attrs.keys():
            self.assertFalse(key.endswith("}clean"), msg="invalid proofState attribute")
        self.assertTrue(
            any(key.endswith("}spelling") for key in attrs.keys()) or
            any(key.endswith("}grammar") for key in attrs.keys())
        )

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_redaction_writes_scrub_report(self):
        output_docx = os.path.join(self.temp_dir, "redaction.docx")
        audit_report = os.path.join(self.temp_dir, "redaction_report.json")
        scrub_report = os.path.join(self.temp_dir, "scrub_report.json")
        prev_args = os.environ.get("MARCUT_METADATA_ARGS")
        prev_scrub = os.environ.get("MARCUT_SCRUB_REPORT_PATH")
        os.environ["MARCUT_METADATA_ARGS"] = ""
        os.environ["MARCUT_SCRUB_REPORT_PATH"] = scrub_report
        try:
            code, _timings = pipeline.run_redaction(
                input_path=self.input_docx,
                output_path=output_docx,
                report_path=audit_report,
                mode="rules",
                model_id="mock",
                chunk_tokens=200,
                overlap=20,
                temperature=0.1,
                seed=123,
                debug=False,
                backend="mock",
            )
        finally:
            if prev_args is None:
                os.environ.pop("MARCUT_METADATA_ARGS", None)
            else:
                os.environ["MARCUT_METADATA_ARGS"] = prev_args
            if prev_scrub is None:
                os.environ.pop("MARCUT_SCRUB_REPORT_PATH", None)
            else:
                os.environ["MARCUT_SCRUB_REPORT_PATH"] = prev_scrub

        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(output_docx))
        self.assertTrue(os.path.exists(audit_report))
        self.assertTrue(os.path.exists(scrub_report))
        scrub_html = os.path.splitext(scrub_report)[0] + ".html"
        self.assertTrue(os.path.exists(scrub_html))
        self.assertEqual(stat.S_IMODE(os.stat(scrub_report).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(scrub_html).st_mode), 0o600)
        with open(scrub_report, "r", encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertIn("groups", report)
        self.assertIn("summary", report)

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_scrub_report_validation_failure_finalizes_as_artifact_finalize_failed(self):
        """Issue #67: a schema-invalid scrub report (report_schema.ScrubReport)
        must be caught before the T7 temp write, cleaning up every staged
        temp artifact and leaving no partial file at any final path -- the
        same ARTIFACT_FINALIZE_FAILED code the transactional-write path
        already uses for any other finalize-time failure."""
        from unittest import mock

        output_docx = os.path.join(self.temp_dir, "scrub_invalid_output.docx")
        audit_report = os.path.join(self.temp_dir, "scrub_invalid_audit_report.json")
        scrub_report = os.path.join(self.temp_dir, "scrub_invalid_scrub_report.json")
        prev_args = os.environ.get("MARCUT_METADATA_ARGS")
        prev_scrub = os.environ.get("MARCUT_SCRUB_REPORT_PATH")
        os.environ["MARCUT_METADATA_ARGS"] = ""
        os.environ["MARCUT_SCRUB_REPORT_PATH"] = scrub_report

        try:
            captured_error = None
            try:
                pipeline.ScrubReport.model_validate({})
            except Exception as real_validation_error:  # genuine pydantic.ValidationError
                captured_error = real_validation_error
            self.assertIsNotNone(captured_error, "expected ScrubReport.model_validate({}) to raise")

            with mock.patch.object(
                pipeline.ScrubReport, "model_validate", side_effect=captured_error
            ):
                code, _timings = pipeline.run_redaction(
                    input_path=self.input_docx,
                    output_path=output_docx,
                    report_path=audit_report,
                    mode="rules",
                    model_id="mock",
                    chunk_tokens=200,
                    overlap=20,
                    temperature=0.1,
                    seed=123,
                    debug=False,
                    backend="mock",
                )
        finally:
            if prev_args is None:
                os.environ.pop("MARCUT_METADATA_ARGS", None)
            else:
                os.environ["MARCUT_METADATA_ARGS"] = prev_args
            if prev_scrub is None:
                os.environ.pop("MARCUT_SCRUB_REPORT_PATH", None)
            else:
                os.environ["MARCUT_SCRUB_REPORT_PATH"] = prev_scrub

        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(output_docx))
        self.assertFalse(os.path.exists(scrub_report))
        # The failure-report writer targets the original report_path.
        self.assertTrue(os.path.exists(audit_report))
        payload = json.loads(open(audit_report, encoding="utf-8").read())
        self.assertEqual(payload["error_code"], "ARTIFACT_FINALIZE_FAILED")
        leftover_temps = [
            name for name in os.listdir(self.temp_dir)
            if name.startswith(".") and "scrub_invalid" in name
        ]
        self.assertEqual(leftover_temps, [])

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_metadata_report_only_validation_failure_writes_no_file(self):
        """Issues #67/#91: metadata_report_only() must validate its report
        payload (report_schema.MetadataReportPayload) immediately before its
        write *and* before it crosses the PythonKit bridge as the function's
        tuple element 2, and must leave no file at report_path if that
        validation fails."""
        from unittest import mock

        report_path = os.path.join(self.temp_dir, "report_only_invalid.json")
        self.assertFalse(os.path.exists(report_path))

        captured_error = None
        try:
            pipeline.MetadataReportPayload.model_validate({})
        except Exception as real_validation_error:  # genuine pydantic.ValidationError
            captured_error = real_validation_error
        self.assertIsNotNone(captured_error, "expected MetadataReportPayload.model_validate({}) to raise")

        with mock.patch.object(
            pipeline.MetadataReportPayload, "model_validate", side_effect=captured_error
        ) as mock_validate:
            success, error, report, json_path, html_path = pipeline.metadata_report_only(
                self.input_docx, report_path,
            )

        self.assertEqual(mock_validate.call_count, 1)
        self.assertFalse(success)
        self.assertTrue(error)
        self.assertEqual(report, {})
        self.assertEqual(json_path, "")
        self.assertEqual(html_path, "")
        self.assertFalse(os.path.exists(report_path))

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_scrub_metadata_only_validation_failure_does_not_return_report(self):
        """Issue #91: scrub_metadata_only() must validate its report payload
        (report_schema.MetadataScrubPayload) immediately before returning it
        as the function's tuple element 2 -- a schema-invalid report must
        never cross the PythonKit bridge. Prior to this ticket,
        scrub_metadata_only() performed no such validation at all, so this
        mock only has something to intercept once the call exists."""
        from unittest import mock

        output_docx = os.path.join(self.temp_dir, "scrub_payload_invalid_output.docx")
        prev_args = os.environ.get("MARCUT_METADATA_ARGS")
        os.environ["MARCUT_METADATA_ARGS"] = ""

        captured_error = None
        try:
            pipeline.MetadataScrubPayload.model_validate({})
        except Exception as real_validation_error:  # genuine pydantic.ValidationError
            captured_error = real_validation_error
        self.assertIsNotNone(captured_error, "expected MetadataScrubPayload.model_validate({}) to raise")

        try:
            with mock.patch.object(
                pipeline.MetadataScrubPayload, "model_validate", side_effect=captured_error
            ) as mock_validate:
                success, error, report = pipeline.scrub_metadata_only(
                    input_path=self.input_docx,
                    output_path=output_docx,
                    debug=False,
                )
        finally:
            if prev_args is None:
                os.environ.pop("MARCUT_METADATA_ARGS", None)
            else:
                os.environ["MARCUT_METADATA_ARGS"] = prev_args

        self.assertEqual(mock_validate.call_count, 1)
        self.assertFalse(success)
        self.assertTrue(error)
        self.assertEqual(report, {})

    @unittest.skipUnless(DOCX_AVAILABLE and IMPORTS_SUCCESS, "python-docx or marcut not available")
    def test_rewrite_docx_zip_cleans_both_lang_and_form_defaults(self):
        """Verify clean_language_settings does not short-circuit downstream cleaners like clean_form_defaults."""
        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_language_settings = True
        settings.clean_form_defaults = True
        test_docx = os.path.join(self.temp_dir, "test_dual_clean.docx")
        doc_xml = (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">\n'
            b'  <w:body>\n'
            b'    <w:p>\n'
            b'      <w:r>\n'
            b'        <w:rPr><w:lang w:val="en-US"/></w:rPr>\n'
            b'        <w:fldSimple><w:ffData><w:default w:val="secret_default"/></w:ffData></w:fldSimple>\n'
            b'        <w:t>Hello</w:t>\n'
            b'      </w:r>\n'
            b'    </w:p>\n'
            b'  </w:body>\n'
            b'</w:document>'
        )
        with zipfile.ZipFile(test_docx, "w") as zf:
            zf.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            zf.writestr("word/document.xml", doc_xml)

        from marcut.docx_io import DocxMap
        DocxMap._rewrite_docx_zip(None, test_docx, settings)

        with zipfile.ZipFile(test_docx, "r") as zf:
            cleaned_xml = zf.read("word/document.xml")

        self.assertNotIn(b"w:lang", cleaned_xml)
        self.assertNotIn(b"secret_default", cleaned_xml)


if __name__ == "__main__":
    unittest.main()

