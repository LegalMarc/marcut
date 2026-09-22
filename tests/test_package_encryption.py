"""Package encryption (metadata coverage gap C).

A password-protected Office document is a Compound File wrapping the real
package. Marcut cannot open it, but it can say so: ``marcut inspect`` still
writes a report -- the encryption scheme as one observation, the
``Package Encryption`` legacy row, a ``PACKAGE_ENCRYPTED`` warning -- and
every path that would write an output fails closed with
``error_code="PACKAGE_ENCRYPTED"`` instead of ``DOC_LOAD_FAILED``.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from marcut.docx_pkg import encryption
from marcut.docx_pkg.inventory import build_inventory
from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.probes.container import ENCRYPTION_PROBE
from marcut.docx_pkg.probes.registry import REGISTRY
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.pipeline import metadata_report_only, run_redaction, scrub_metadata_only

from tests import binary_fixtures as bfx
from tests.docx_io_golden import fixtures as fx

SRC_PYTHON = str(Path(__file__).resolve().parents[1] / "src" / "python")


@pytest.fixture()
def agile_docx(tmp_path) -> str:
    path = tmp_path / "protected_agile.docx"
    path.write_bytes(bfx.build_encrypted_ooxml("agile"))
    return str(path)


@pytest.fixture()
def standard_docx(tmp_path) -> str:
    path = tmp_path / "protected_standard.docx"
    path.write_bytes(bfx.build_encrypted_ooxml("standard", with_data_spaces=False))
    return str(path)


@pytest.fixture()
def zip_flagged_docx(tmp_path) -> str:
    """A real package whose ``word/document.xml`` entry carries the ZIP
    encryption flag (bit 0) in both its local header and its central
    directory record -- what ``zipfile`` lists but refuses to read."""
    plain = tmp_path / "plain.docx"
    fx.build_kitchen_sink_docx(str(plain))
    data = bytearray(plain.read_bytes())
    with zipfile.ZipFile(str(plain)) as zf:
        info = zf.getinfo("word/document.xml")
        header_offset = info.header_offset
    # Local file header: flag at +6.
    assert data[header_offset:header_offset + 4] == b"PK\x03\x04"
    data[header_offset + 6] |= 0x01
    # Central directory record for the same name: flag at +8.
    needle = b"PK\x01\x02"
    index = data.rfind(b"word/document.xml")
    record = data.rfind(needle, 0, index)
    assert record > 0
    data[record + 8] |= 0x01
    path = tmp_path / "flagged.docx"
    path.write_bytes(bytes(data))
    return str(path)


class TestDetect:
    def test_agile_is_described_without_secrets(self, agile_docx):
        info = encryption.detect_encryption(agile_docx)
        assert info is not None
        assert info.container == "ole" and info.kind == "agile"
        assert info.version == "4.4"
        assert info.cipher == "AES-CBC" and info.hash_algorithm == "SHA512"
        assert info.key_bits == 256
        assert info.has_data_spaces is True
        assert info.encrypted_package_bytes == bfx.ENCRYPTED_PLAINTEXT_BYTES
        assert sorted(info.streams) == ["EncryptedPackage", "EncryptionInfo"]
        summary = info.summary()
        assert "agile" in summary and "AES-CBC" in summary and "256-bit" in summary
        assert "saltValue" not in " ".join(info.evidence())

    def test_standard_is_described(self, standard_docx):
        info = encryption.detect_encryption(standard_docx)
        assert info is not None
        assert info.kind == "standard" and info.version == "3.2"
        assert info.cipher == "AES-128" and info.hash_algorithm == "SHA1"
        assert info.key_bits == 128
        assert info.has_data_spaces is False

    def test_every_standard_major_is_standard_and_4_2_is_not_extensible(self, tmp_path):
        """[MS-OFFCRYPTO] 2.3.4.5: vMajor 2, 3 or 4 with vMinor 2."""
        for major in (2, 3, 4):
            path = tmp_path / f"standard_{major}.docx"
            path.write_bytes(bfx.build_encrypted_ooxml("standard", major=major))
            info = encryption.detect_encryption(str(path))
            assert info is not None and info.kind == "standard", (major, info)
            assert info.version == f"{major}.2" and info.cipher == "AES-128"

    def test_extensible_is_named_not_parsed(self, tmp_path):
        """2.3.5.1: vMajor 3 or 4 with vMinor 3."""
        for major in (3, 4):
            path = tmp_path / f"ext_{major}.docx"
            path.write_bytes(bfx.build_encrypted_ooxml("extensible", major=major))
            info = encryption.detect_encryption(str(path))
            assert info is not None and info.kind == "extensible", (major, info)
            assert info.cipher is None and info.note is None

    def test_alg_id_zero_reads_the_cipher_from_the_flags(self, tmp_path):
        path = tmp_path / "flags.docx"
        path.write_bytes(bfx.build_encrypted_ooxml("standard_flags"))
        info = encryption.detect_encryption(str(path))
        assert info is not None and info.cipher == "AES"

    def test_an_oversized_wrapper_is_not_read_but_still_reported(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MARCUT_ENCRYPTION_MAX_WRAPPER_BYTES", "1024")
        path = tmp_path / "big.docx"
        path.write_bytes(bfx.build_encrypted_ooxml("agile"))
        assert path.stat().st_size > 1024
        info = encryption.detect_encryption(str(path))
        assert info is not None and info.container == "ole" and info.kind == "unknown"
        assert "byte budget" in (info.note or "")

    def test_encryption_info_without_a_package_stream_is_still_encryption(self, tmp_path):
        streams = {"EncryptionInfo": bfx.build_encryption_info("agile")}
        path = tmp_path / "info_only.docx"
        path.write_bytes(bfx.build_cfb(streams, root_clsid=None))
        info = encryption.detect_encryption(str(path))
        assert info is not None and info.kind == "agile"
        assert info.streams == ["EncryptionInfo"]
        assert info.encrypted_package_bytes is None

    def test_a_plain_package_is_not_encrypted(self, tmp_path):
        plain = tmp_path / "plain.docx"
        fx.build_kitchen_sink_docx(str(plain))
        assert encryption.detect_encryption(str(plain)) is None

    def test_an_ordinary_ole_embedding_is_not_encryption(self, tmp_path):
        path = tmp_path / "ole.bin"
        path.write_bytes(bfx.build_cfb())
        assert encryption.detect_encryption(str(path)) is None

    def test_zip_entry_encryption_is_detected(self, zip_flagged_docx):
        info = encryption.detect_encryption(zip_flagged_docx)
        assert info is not None
        assert info.container == "zip_entry" and info.kind == "zip"
        assert info.encrypted_entries == ["word/document.xml"]

    def test_an_unrecognized_version_is_still_encryption(self, tmp_path):
        streams = {
            "EncryptionInfo": struct.pack("<HHI", 9, 9, 0) + b"?" * 16,
            "EncryptedPackage": struct.pack("<Q", 10) + b"\x00" * 64,
        }
        path = tmp_path / "odd.docx"
        path.write_bytes(bfx.build_cfb(streams, root_clsid=None))
        info = encryption.detect_encryption(str(path))
        assert info is not None and info.kind == "unknown"
        assert info.version == "9.9"
        assert "unrecognized" in (info.note or "")

    def test_a_truncated_descriptor_fails_closed_as_unknown(self, tmp_path):
        streams = {"EncryptionInfo": b"\x04\x00", "EncryptedPackage": b"\x00" * 4}
        path = tmp_path / "short.docx"
        path.write_bytes(bfx.build_cfb(streams, root_clsid=None))
        info = encryption.detect_encryption(str(path))
        assert info is not None and info.kind == "unknown"
        assert info.encrypted_package_bytes is None

    def test_missing_or_garbage_files_are_none(self, tmp_path):
        assert encryption.detect_encryption(str(tmp_path / "nope.docx")) is None
        garbage = tmp_path / "g.docx"
        garbage.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100)
        assert encryption.detect_encryption(str(garbage)) is None
        assert encryption.detect_encryption(None) is None


class TestProbe:
    def test_the_probe_is_registered_report_only(self):
        probe = next(p for p in REGISTRY if p.spec.id == "container.encryption")
        assert probe is ENCRYPTION_PROBE
        assert probe.spec.settings == ()
        assert probe.spec.glossary_key == "Package Encryption"
        assert probe.spec.default_severity.value == "high"
        assert probe.spec.category.value == "container"

    def test_zip_flagged_entries_reach_the_inventory(self, zip_flagged_docx):
        """``zipfile`` lists a flagged entry but refuses to read it, so the
        inventory takes the same short-circuit as an OLE wrapper rather than
        letting the first part read raise."""
        inventory = build_inventory(zip_flagged_docx, None, MetadataCleaningSettings(), mode="inspect")
        assert [o.probe_id for o in inventory.observations] == ["container.encryption"]
        observation = inventory.observations[0]
        assert observation.severity.value == "high"
        assert "ZIP encryption on 1 entry" in str(observation.before)
        assert observation.locator.value == "zip entries"
        assert "entry=word/document.xml" in observation.evidence
        assert any(w["code"] == "PACKAGE_ENCRYPTED" for w in inventory.warnings)

    def test_the_probe_itself_finds_nothing_on_an_open_package(self, tmp_path):
        """One definition of "encrypted": the detector. A package that reaches
        a probe is not encrypted, and the probe says nothing."""
        from marcut.docx_pkg.opc.package import OpcPackage
        from marcut.docx_pkg.probes.base import InspectContext

        plain = tmp_path / "plain.docx"
        fx.build_kitchen_sink_docx(str(plain))
        ctx = InspectContext(settings=MetadataCleaningSettings())
        with OpcPackage.open(str(plain)) as pkg:
            assert ENCRYPTION_PROBE.inspect(pkg, ctx) == []


class TestInventory:
    def test_an_encrypted_package_yields_one_observation_and_a_warning(self, agile_docx):
        integrity = validate_package(agile_docx)
        inventory = build_inventory(
            agile_docx, None, MetadataCleaningSettings.from_preset("maximum"),
            mode="inspect", integrity=integrity.as_inventory_dict(integrity),
        )
        assert [o.probe_id for o in inventory.observations] == ["container.encryption"]
        observation = inventory.observations[0]
        assert observation.action.value == "report_only"
        assert observation.glossary_key == "Package Encryption"
        assert observation.locator.value == "EncryptedPackage/EncryptionInfo"
        assert "kind=agile" in observation.evidence
        assert any(w["code"] == "PACKAGE_ENCRYPTED" for w in inventory.warnings)
        assert inventory.package.pre.part_count == 0
        assert inventory.package.pre.total_bytes == os.path.getsize(agile_docx)
        assert inventory.residual_scan["performed"] is False
        assert any(i.code == "ZIP_UNREADABLE" and i.preexisting for i in inventory.integrity.issues)


class TestReportOnly:
    def test_inspect_writes_a_report_not_a_failure(self, agile_docx, tmp_path, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_V2", "1")
        report_path = str(tmp_path / "report.json")
        ok, error, report, json_path, html_path = metadata_report_only(
            agile_docx, report_path, generate_html=True,
        )
        assert ok, error
        assert os.path.exists(json_path) and os.path.exists(html_path)
        codes = {w["code"] for w in report.get("warnings", [])}
        assert "PACKAGE_ENCRYPTED" in codes
        rows = {row["field"]: row for group in report["groups"].values() for row in group}
        assert "Package Encryption" in rows
        assert rows["Package Encryption"]["status"] == "observed"
        assert "agile" in json.dumps(rows["Package Encryption"]["before"])
        assert report["summary"]["total_observed"] >= 1
        inventory = report["inventory"]
        assert [o["probe_id"] for o in inventory["observations"]] == ["container.encryption"]

    def test_a_flagged_zip_reports_encryption_without_calling_it_corrupt(self, zip_flagged_docx, tmp_path, monkeypatch):
        monkeypatch.setenv("MARCUT_INVENTORY_V2", "1")
        report_path = str(tmp_path / "flagged_report.json")
        ok, error, report, _json_path, _html = metadata_report_only(
            zip_flagged_docx, report_path, generate_html=False,
        )
        assert ok, error
        assert "PACKAGE_ENCRYPTED" in {w["code"] for w in report.get("warnings", [])}
        issues = report["inventory"]["integrity"]["issues"]
        assert not [i for i in issues if i["part"] == "word/document.xml"], issues
        assert report["inventory"]["integrity"]["ok"] is True

    def test_the_cli_exits_partial_and_prints_the_warning(self, agile_docx, tmp_path):
        env = dict(os.environ)
        env["PYTHONPATH"] = SRC_PYTHON
        report_path = str(tmp_path / "cli_report.json")
        completed = subprocess.run(
            [sys.executable, "-m", "marcut.cli", "inspect", "--in", agile_docx,
             "--report", report_path, "--no-html"],
            capture_output=True, text=True, env=env,
            cwd=str(Path(__file__).resolve().parents[1]),
        )
        assert completed.returncode == 3, completed.stderr
        assert "PACKAGE_ENCRYPTED" in completed.stderr
        assert "Observations: 1" in completed.stdout
        assert os.path.exists(report_path)


class TestFailClosed:
    def test_scrub_metadata_only_refuses(self, agile_docx, tmp_path, monkeypatch):
        monkeypatch.setenv("MARCUT_METADATA_PRESET", "maximum")
        output = tmp_path / "out.docx"
        ok, error, report = scrub_metadata_only(agile_docx, str(output))
        assert ok is False
        assert error.startswith("[PACKAGE_ENCRYPTED]")
        assert "password" in error
        assert not output.exists()
        assert report == {}

    def test_scrub_metadata_only_refuses_zip_entry_encryption(self, zip_flagged_docx, tmp_path, monkeypatch):
        monkeypatch.setenv("MARCUT_METADATA_PRESET", "maximum")
        output = tmp_path / "out.docx"
        ok, error, _report = scrub_metadata_only(zip_flagged_docx, str(output))
        assert ok is False and error.startswith("[PACKAGE_ENCRYPTED]")
        assert not output.exists()

    def test_run_redaction_fails_with_the_code_before_any_load(self, standard_docx, tmp_path, monkeypatch):
        from marcut.docx_pkg import document as document_module

        def never(*_args, **_kwargs):
            raise AssertionError("the document must not be loaded once encryption is detected")

        monkeypatch.setattr(document_module.DocxMap, "load_accepting_revisions", never)
        monkeypatch.setattr(document_module.DocxMap, "load", never)
        output = tmp_path / "out.docx"
        report_path = tmp_path / "report.json"
        code, _timings = run_redaction(
            standard_docx, str(output), str(report_path),
            mode="rules", model_id="rules", chunk_tokens=250, overlap=50,
            temperature=0.0, seed=42, debug=False,
        )
        assert code != 0
        assert not output.exists()
        report = json.loads(report_path.read_text())
        assert report["status"] == "error"
        assert report["error_code"] == "PACKAGE_ENCRYPTED"
        assert "AES-128" in report["technical_details"]
