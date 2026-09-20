"""Deterministic container finalization (P2).

``docs/adr/0002-deterministic-container-normalization.md``. Two finalizers,
one of which always runs on every ``DocxMap.save()``:

- ``normalize_container`` -- the canonical package shape.
- ``restore_entry_metadata`` -- the input's own per-entry ZIP metadata.

The property that matters to a user is the same either way: the moment they
ran the redaction is not in the file they send.

Every fixture here is synthetic. ``sample-files/`` is a symlink to real
documents and must never be a test's input.
"""
from __future__ import annotations

import datetime
import io
import zipfile
from pathlib import Path

import pytest
from docx import Document

from marcut.docx_pkg.opc.finalize import (
    CANONICAL_CREATE_SYSTEM,
    CANONICAL_DATE_TIME,
    XML_DECLARATION,
    normalize_container,
    restore_entry_metadata,
    snapshot_entry_metadata,
)
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_io import DocxMap

_CT = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    b'<Default Extension="xml" ContentType="application/xml"/>'
    b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    b'<Default Extension="bmp" ContentType="image/bmp"/>'
    b'<Default Extension="png" ContentType="image/png"/>'
    b'<Override PartName="/word/document.xml" '
    b'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    b'<Override PartName="/docProps/core.xml" '
    b'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    b'</Types>'
)
_ROOT_RELS = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    b'<Relationship Id="rId1" '
    b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    b'Target="word/document.xml"/>'
    b'<Relationship Id="rId2" '
    b'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
    b'Target="docProps/core.xml"/>'
    b'<Relationship Id="rId3" '
    b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml" '
    b'Target="customXml/item1.xml"/>'
    b'</Relationships>'
)
_DOC_RELS = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    b'<Relationship Id="rId9" '
    b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
    b'Target="media/image1.png"/></Relationships>'
)
_DOC = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    b'<w:body><w:p><w:r><w:t>hello</w:t></w:r></w:p></w:body></w:document>'
)
_CORE = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"/>'
)
_CUSTOM_XML = b'<?xml version="1.0"?><item/>'
_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

#: A wall-clock stamp: the thing that must never survive finalization.
_NOW = (2026, 9, 19, 14, 3, 7)


def _write(zout: zipfile.ZipFile, name: str, data: bytes, *, date_time=_NOW,
           create_system: int = 3, extra: bytes = b"") -> None:
    info = zipfile.ZipInfo(name, date_time=date_time)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = create_system
    info.external_attr = 0o600 << 16
    info.extra = extra
    zout.writestr(info, data)


def build_synthetic_package(path: Path, *, case_variant: bool = False,
                            trash: bool = False, directories: bool = False,
                            duplicate: bool = False) -> None:
    """A small but awkward package: the shapes normalization has to handle."""
    with zipfile.ZipFile(path, "w") as zout:
        if directories:
            zout.writestr(zipfile.ZipInfo("word/"), b"")
        _write(zout, "word/document.xml", _DOC)
        _write(zout, "word/_rels/document.xml.rels", _DOC_RELS)
        _write(zout, "word/media/image1.png", _PNG)
        # A referenced part spelled differently from the reference.
        _write(zout, "customXML/item1.xml" if case_variant else "customXml/item1.xml", _CUSTOM_XML)
        _write(zout, "docProps/core.xml", _CORE)
        _write(zout, "_rels/.rels", _ROOT_RELS)
        _write(zout, "[Content_Types].xml", _CT)
        if trash:
            _write(zout, "[trash]/word/oldDocument.xml", _DOC)
            _write(zout, "__MACOSX/._word", b"junk")
        if duplicate:
            _write(zout, "word/document.xml", _DOC.replace(b"hello", b"WINS!"))


@pytest.fixture
def package(tmp_path) -> Path:
    path = tmp_path / "synthetic.docx"
    build_synthetic_package(path)
    return path


def _entries(path):
    with zipfile.ZipFile(path) as z:
        return z.infolist()


def _names(path):
    return [info.filename for info in _entries(path)]


class TestNormalizeShape:
    def test_output_is_byte_identical_across_two_runs(self, tmp_path):
        a, b = tmp_path / "a.docx", tmp_path / "b.docx"
        build_synthetic_package(a)
        build_synthetic_package(b)
        normalize_container(str(a))
        normalize_container(str(b))
        assert a.read_bytes() == b.read_bytes()

    def test_normalizing_twice_changes_nothing(self, package):
        normalize_container(str(package))
        once = package.read_bytes()
        normalize_container(str(package))
        assert package.read_bytes() == once

    def test_entry_order_is_the_canonical_order(self, package):
        normalize_container(str(package))
        assert _names(package) == [
            "[Content_Types].xml",
            "_rels/.rels",
            "docProps/core.xml",
            "word/_rels/document.xml.rels",
            "word/document.xml",
            "word/media/image1.png",
            "customXml/item1.xml",
        ]

    def test_every_entry_carries_the_canonical_metadata(self, package):
        normalize_container(str(package))
        for info in _entries(package):
            assert tuple(info.date_time) == CANONICAL_DATE_TIME
            assert info.create_system == CANONICAL_CREATE_SYSTEM
            assert info.create_version == 20
            assert info.extract_version == 20
            assert info.external_attr == 0
            assert not info.extra
            assert not info.comment

    def test_compressed_media_is_stored_and_text_is_deflated(self, package):
        normalize_container(str(package))
        by_name = {info.filename: info for info in _entries(package)}
        assert by_name["word/media/image1.png"].compress_type == zipfile.ZIP_STORED
        assert by_name["word/document.xml"].compress_type == zipfile.ZIP_DEFLATED

    def test_xml_parts_get_words_declaration(self, package):
        normalize_container(str(package))
        with zipfile.ZipFile(package) as z:
            for name in ("word/document.xml", "_rels/.rels", "[Content_Types].xml"):
                assert z.read(name).startswith(XML_DECLARATION), name

    def test_media_bytes_are_untouched(self, package):
        normalize_container(str(package))
        with zipfile.ZipFile(package) as z:
            assert z.read("word/media/image1.png") == _PNG

    def test_archive_has_no_comment(self, package):
        normalize_container(str(package))
        with zipfile.ZipFile(package) as z:
            assert z.comment == b""


class TestContentTypes:
    def test_unused_defaults_are_pruned_and_the_rest_sorted(self, package):
        normalize_container(str(package))
        with zipfile.ZipFile(package) as z:
            content_types = z.read("[Content_Types].xml").decode()
        # bmp has no part; png does.
        assert 'Extension="bmp"' not in content_types
        assert 'Extension="png"' in content_types
        extensions = [
            content_types[i:].split('"')[1]
            for i in _positions(content_types, 'Extension="')
        ]
        assert extensions == sorted(extensions)

    def test_rels_and_xml_defaults_are_kept_even_when_unused(self, tmp_path):
        """Structural defaults: a package missing either is invalid whatever
        its parts happen to use."""
        path = tmp_path / "p.docx"
        build_synthetic_package(path)
        normalize_container(str(path))
        with zipfile.ZipFile(path) as z:
            content_types = z.read("[Content_Types].xml").decode()
        assert 'Extension="rels"' in content_types
        assert 'Extension="xml"' in content_types

    def test_pruning_can_be_turned_off(self, package):
        normalize_container(str(package), content_types_prune=False)
        with zipfile.ZipFile(package) as z:
            assert 'Extension="bmp"' in z.read("[Content_Types].xml").decode()

    def test_overrides_are_sorted(self, package):
        normalize_container(str(package))
        with zipfile.ZipFile(package) as z:
            content_types = z.read("[Content_Types].xml").decode()
        parts = [
            content_types[i:].split('"')[1]
            for i in _positions(content_types, 'PartName="')
        ]
        assert parts == sorted(parts, key=str.lower)

    def test_override_for_a_removed_part_is_pruned(self, tmp_path):
        """F7 (docs/design/metadata_inventory_v2.md): a maximum-preset
        scrub can remove a part -- an image, a comments part -- while
        leaving its ``Override`` behind (``OVERRIDE_WITHOUT_PART``). The
        part gone before ``normalize_container`` runs (as it always is: the
        scrub happens first) means the ``Override`` is already dangling and
        must be pruned along with the stale ``Default`` entries."""
        path = tmp_path / "p.docx"
        content_types = _CT.replace(
            b'</Types>',
            b'<Override PartName="/word/comments.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
            b'</Types>',
        )
        with zipfile.ZipFile(path, "w") as zout:
            _write(zout, "word/document.xml", _DOC)
            _write(zout, "word/_rels/document.xml.rels", _DOC_RELS)
            _write(zout, "word/media/image1.png", _PNG)
            _write(zout, "customXml/item1.xml", _CUSTOM_XML)
            _write(zout, "docProps/core.xml", _CORE)
            _write(zout, "_rels/.rels", _ROOT_RELS)
            _write(zout, "[Content_Types].xml", content_types)
            # No word/comments.xml -- the scrub already removed it.

        result = normalize_container(str(path))
        assert result.pruned_overrides == ["word/comments.xml"]
        with zipfile.ZipFile(path) as z:
            rewritten = z.read("[Content_Types].xml").decode()
        assert "comments.xml" not in rewritten
        assert 'PartName="/word/document.xml"' in rewritten

    def test_override_pruning_can_be_turned_off(self, tmp_path):
        path = tmp_path / "p.docx"
        content_types = _CT.replace(
            b'</Types>',
            b'<Override PartName="/word/comments.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
            b'</Types>',
        )
        with zipfile.ZipFile(path, "w") as zout:
            _write(zout, "word/document.xml", _DOC)
            _write(zout, "word/_rels/document.xml.rels", _DOC_RELS)
            _write(zout, "word/media/image1.png", _PNG)
            _write(zout, "customXml/item1.xml", _CUSTOM_XML)
            _write(zout, "docProps/core.xml", _CORE)
            _write(zout, "_rels/.rels", _ROOT_RELS)
            _write(zout, "[Content_Types].xml", content_types)

        result = normalize_container(str(path), content_types_prune=False)
        assert result.pruned_overrides == []
        with zipfile.ZipFile(path) as z:
            assert b"comments.xml" in z.read("[Content_Types].xml")

    def test_a_present_parts_override_is_never_pruned(self, package):
        """The existing Overrides (word/document.xml, docProps/core.xml)
        name parts the fixture actually has -- pruning must leave them."""
        result = normalize_container(str(package))
        assert result.pruned_overrides == []
        with zipfile.ZipFile(package) as z:
            content_types = z.read("[Content_Types].xml").decode()
        assert 'PartName="/word/document.xml"' in content_types
        assert 'PartName="/docProps/core.xml"' in content_types


def _positions(haystack: str, needle: str):
    start = 0
    while True:
        found = haystack.find(needle, start)
        if found < 0:
            return
        yield found + len(needle) - 1
        start = found + len(needle)


class TestDroppedAndRenamed:
    def test_trash_and_macosx_entries_are_dropped(self, tmp_path):
        path = tmp_path / "trash.docx"
        build_synthetic_package(path, trash=True)
        result = normalize_container(str(path))
        names = _names(path)
        assert not [n for n in names if n.startswith(("[trash]/", "__MACOSX/"))]
        assert sorted(result.dropped) == ["[trash]/word/oldDocument.xml", "__MACOSX/._word"]

    def test_directory_entries_are_dropped(self, tmp_path):
        path = tmp_path / "dirs.docx"
        build_synthetic_package(path, directories=True)
        normalize_container(str(path))
        assert not [n for n in _names(path) if n.endswith("/")]

    def test_duplicate_names_collapse_to_the_last_occurrence(self, tmp_path):
        path = tmp_path / "dup.docx"
        build_synthetic_package(path, duplicate=True)
        normalize_container(str(path))
        assert _names(path).count("word/document.xml") == 1
        with zipfile.ZipFile(path) as z:
            assert b"WINS!" in z.read("word/document.xml")

    def test_case_variant_part_is_renamed_to_the_referenced_spelling(self, tmp_path):
        path = tmp_path / "case.docx"
        build_synthetic_package(path, case_variant=True)
        result = normalize_container(str(path))
        assert "customXml/item1.xml" in _names(path)
        assert "customXML/item1.xml" not in _names(path)
        assert result.renamed == {"customxml/item1.xml": "customXml/item1.xml"}

    def test_unreferenced_part_keeps_its_own_spelling(self, tmp_path):
        """Nothing names it, so there is no referenced spelling to adopt --
        and normalization never deletes content (that is
        ``clean_orphaned_parts``' job)."""
        path = tmp_path / "orphan.docx"
        build_synthetic_package(path)
        with zipfile.ZipFile(path, "a") as z:
            _write(z, "word/Stray.xml", _CUSTOM_XML)
        normalize_container(str(path))
        assert "word/Stray.xml" in _names(path)

    def test_unparseable_xml_is_left_alone(self, tmp_path):
        path = tmp_path / "bad.docx"
        build_synthetic_package(path)
        with zipfile.ZipFile(path, "a") as z:
            _write(z, "word/broken.xml", b"<not-xml")
        normalize_container(str(path))
        with zipfile.ZipFile(path) as z:
            assert z.read("word/broken.xml") == b"<not-xml"


class TestRestoreMode:
    def test_original_zipinfo_fields_come_back(self, tmp_path):
        source = tmp_path / "source.docx"
        build_synthetic_package(source)
        snapshot = snapshot_entry_metadata(str(source))

        rewritten = tmp_path / "rewritten.docx"
        with zipfile.ZipFile(source) as zin, zipfile.ZipFile(rewritten, "w") as zout:
            for info in zin.infolist():
                _write(zout, info.filename, zin.read(info.filename),
                       date_time=(2030, 6, 6, 6, 6, 6), create_system=3)
        restore_entry_metadata(str(rewritten), snapshot)

        for info in _entries(rewritten):
            original = snapshot[info.filename.lower()]
            assert tuple(info.date_time) == tuple(original.date_time)
            assert info.create_system == original.create_system
            assert info.external_attr == original.external_attr

    def test_entries_with_no_source_get_the_canonical_defaults(self, tmp_path):
        path = tmp_path / "p.docx"
        build_synthetic_package(path)
        restore_entry_metadata(str(path), {})
        for info in _entries(path):
            assert tuple(info.date_time) == CANONICAL_DATE_TIME
            assert info.create_system == CANONICAL_CREATE_SYSTEM

    def test_names_order_and_bytes_are_preserved(self, tmp_path):
        path = tmp_path / "p.docx"
        build_synthetic_package(path)
        before_names = _names(path)
        with zipfile.ZipFile(path) as z:
            before_bytes = {n: z.read(n) for n in before_names}
        restore_entry_metadata(str(path), {})
        assert _names(path) == before_names
        with zipfile.ZipFile(path) as z:
            assert {n: z.read(n) for n in _names(path)} == before_bytes


def _backdate(path: Path, date_time=(2020, 1, 1, 0, 0, 0)) -> None:
    """Rewrite every entry of a package with a fixed, old timestamp."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(buffer, "w") as zout:
        for item in zin.infolist():
            info = zipfile.ZipInfo(item.filename, date_time=date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(info, zin.read(item.filename))
    path.write_bytes(buffer.getvalue())


def _current_year_entries(path):
    year = datetime.datetime.now().year
    return [info.filename for info in _entries(path) if info.date_time[0] == year]


class TestSaveAlwaysFinalizes:
    """The wall clock must not reach the output on *any* path."""

    def _doc(self, tmp_path, name: str = "in.docx") -> Path:
        """A source document whose own ZIP entries are dated 2020.

        Restore mode puts the *input's* timestamps back, and ``python-docx``
        stamps the current time on everything it writes -- so a source saved
        a moment ago would make "no entry dated this year" pass or fail for
        the wrong reason. Backdating the source makes the assertion mean
        what it says: nothing in the output is dated by *this run*.
        """
        path = tmp_path / name
        document = Document()
        document.add_paragraph("body text")
        document.save(str(path))
        _backdate(path)
        return path

    def test_bare_save_restores_instead_of_stamping_now(self, tmp_path):
        source = self._doc(tmp_path)
        out = tmp_path / "out.docx"
        DocxMap.load(str(source)).save(str(out))
        assert not _current_year_entries(out)

    def test_none_preset_save_carries_no_wall_clock(self, tmp_path):
        source = self._doc(tmp_path)
        out = tmp_path / "out.docx"
        dm = DocxMap.load(str(source))
        dm.scrub_metadata(MetadataCleaningSettings.from_preset("none"))
        dm.save(str(out))
        assert not _current_year_entries(out)

    def test_normalizing_save_produces_the_canonical_shape(self, tmp_path):
        source = self._doc(tmp_path)
        out = tmp_path / "out.docx"
        dm = DocxMap.load(str(source))
        dm.scrub_metadata(MetadataCleaningSettings())
        dm.save(str(out))
        assert {tuple(i.date_time) for i in _entries(out)} == {CANONICAL_DATE_TIME}
        assert _names(out)[0] == "[Content_Types].xml"

    def test_a_document_built_in_memory_still_loses_the_wall_clock(self, tmp_path):
        """No source package to restore from, so the canonical defaults
        apply -- the one case that would otherwise ship ``datetime.now()``."""
        out = tmp_path / "out.docx"
        document = Document()
        document.add_paragraph("body")
        DocxMap(document).save(str(out))
        assert not _current_year_entries(out)

    def test_output_reopens_in_python_docx(self, tmp_path):
        source = self._doc(tmp_path)
        out = tmp_path / "out.docx"
        dm = DocxMap.load(str(source))
        dm.scrub_metadata(MetadataCleaningSettings())
        dm.save(str(out))
        assert "body text" in Document(str(out)).paragraphs[0].text

    def test_a_finalizer_failure_is_a_warning_not_a_lost_save(self, tmp_path, monkeypatch):
        import marcut.docx_pkg.document as document_module

        def boom(*_args, **_kwargs):
            raise RuntimeError("synthetic finalize failure")

        monkeypatch.setattr(document_module, "normalize_container", boom)
        source = self._doc(tmp_path)
        out = tmp_path / "out.docx"
        dm = DocxMap.load(str(source))
        dm.scrub_metadata(MetadataCleaningSettings())
        dm.save(str(out))
        assert out.exists()
        assert any(w["code"] == "FINALIZE_CONTAINER_FAILED" for w in dm.warnings)


class TestRunRedactionOutput:
    def test_redaction_output_has_no_entry_dated_this_year(self, tmp_path, monkeypatch):
        """The end-to-end property F1 is about: the file the user sends does
        not say when they redacted it. Runs through ``run_redaction`` so the
        post-save accept-revisions rewrite -- which reuses ``ZipInfo`` -- is
        in the path.
        """
        from marcut import pipeline

        source = tmp_path / "in.docx"
        document = Document()
        document.add_paragraph("Call Alice Johnson at alice@example.com.")
        document.save(str(source))
        _backdate(source)

        out = tmp_path / "out.docx"
        report = tmp_path / "out.json"
        monkeypatch.setenv("MARCUT_METADATA_PRESET", "maximum")
        status, _timings = pipeline.run_redaction(
            input_path=str(source),
            output_path=str(out),
            report_path=str(report),
            mode="rules",
            model_id="",
            chunk_tokens=1000,
            overlap=100,
            temperature=0.0,
            seed=7,
            debug=False,
        )
        assert status == 0
        assert not _current_year_entries(out)
        assert Document(str(out)) is not None

    def _redact(self, tmp_path, out_name, preset, monkeypatch, seed=7):
        from marcut import pipeline

        source = tmp_path / "in.docx"
        if not source.exists():
            document = Document()
            document.add_paragraph("Call Alice Johnson at alice@example.com.")
            document.save(str(source))
            _backdate(source)

        out = tmp_path / out_name
        report = tmp_path / f"{out_name}.json"
        monkeypatch.setenv("MARCUT_METADATA_PRESET", preset)
        status, _timings = pipeline.run_redaction(
            input_path=str(source),
            output_path=str(out),
            report_path=str(report),
            mode="rules",
            model_id="",
            chunk_tokens=1000,
            overlap=100,
            temperature=0.0,
            seed=seed,
            debug=False,
        )
        assert status == 0
        return out

    @pytest.mark.parametrize("preset", ["balanced", "maximum"])
    def test_two_redactions_are_byte_identical(self, tmp_path, monkeypatch, preset):
        """F1: RevisionWriter's own w:date used to be datetime.now(), so two
        redactions of the same input were never byte-identical -- falsifying
        ADR 0002's headline claim. With normalize_container on (balanced and
        maximum both leave it at its default True), the marks Marcut writes
        now carry the canonical sentinel from the moment they are authored.
        """
        out_a = self._redact(tmp_path, "out_a.docx", preset, monkeypatch)
        out_b = self._redact(tmp_path, "out_b.docx", preset, monkeypatch)
        assert out_a.read_bytes() == out_b.read_bytes()

    def test_none_preset_keeps_the_real_authoring_date(self, tmp_path, monkeypatch):
        """The ``none`` preset opts back into the real timestamp (it also
        turns off normalize_container/restores the input's own ZIP
        metadata) -- the sentinel is not forced on a preset that asked for
        no cleaning at all."""
        before = datetime.datetime.now(datetime.timezone.utc)
        out = self._redact(tmp_path, "out_none.docx", "none", monkeypatch)
        after = datetime.datetime.now(datetime.timezone.utc)

        dates = _wdate_values(out)
        assert dates, "expected at least one w:date on a Marcut-authored mark"
        for raw in dates:
            stamp = datetime.datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=datetime.timezone.utc
            )
            assert before - datetime.timedelta(seconds=5) <= stamp <= after + datetime.timedelta(seconds=5)

    def test_no_wdate_carries_the_current_year_anywhere(self, tmp_path, monkeypatch):
        """The property F1 exists for: whatever preset ran, no part of the
        output package should say *when* it was redacted via a fresh
        ``w:date``. Under normalize_container (balanced/maximum) that is the
        1980 sentinel; the ``none`` preset is the one deliberate exception
        (ADR 0002 "off means look like the input, not leak the clock" --
        the real timestamp is the input's own choice under that preset,
        checked separately above), so it is not asserted here.
        """
        for preset in ("balanced", "maximum"):
            out = self._redact(tmp_path, f"out_{preset}.docx", preset, monkeypatch)
            current_year = str(datetime.datetime.now().year)
            for raw in _wdate_values(out):
                assert current_year not in raw, (preset, raw)


def _wdate_values(path):
    """Every ``w:date`` attribute value found in any XML part of ``path``."""
    import re

    values: list = []
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            if not name.endswith((".xml", ".rels")):
                continue
            try:
                text = zf.read(name).decode("utf-8", errors="ignore")
            except Exception:
                continue
            values.extend(re.findall(r'w:date="([^"]*)"', text))
    return values


class TestPostSaveRefinalization:
    """F3: the post-save accept-revisions rewrite in ``_finalize_and_write``
    writes the output a second time with stdlib ``zipfile.writestr()``,
    using the ``ZipInfo`` objects from ``dm.save()``'s own (already
    canonical) write. ``ZipFile._open_to_write`` substitutes
    ``0o600 << 16`` for a zero ``external_attr`` on the way in, so that
    second write un-canonicalizes it again, and any part the rewrite itself
    re-serialized reverts to lxml's own XML declaration. The fix re-runs
    the finalizer (``DocxMap.refinalize_container``) after that rewrite.
    """

    def _input_with_a_pending_revision(self, tmp_path) -> Path:
        """A document with one pre-existing tracked insertion, so
        ``clean_track_changes`` finds something to accept post-save.

        ``run_redaction`` itself always loads through
        ``DocxMap.load_accepting_revisions``, which strips every
        pre-existing revision at *load* time -- so by the time
        ``_finalize_and_write``'s own post-save accept-revisions rewrite
        runs, a document that went through the full ``run_redaction`` path
        never has anything left for it to find. This test calls
        ``_finalize_and_write`` directly with a plain ``DocxMap.load()``
        (revisions intact) instead, which is the only way to actually
        exercise that rewrite with real content in it.
        """
        path = tmp_path / "in.docx"
        document = Document()
        document.add_paragraph("Plain paragraph, nothing to redact here.")
        document.save(str(path))

        w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        body = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{w}"><w:body>'
            f'<w:p><w:ins w:id="1" w:author="Dana Reviewer" w:date="2024-03-04T05:06:00Z">'
            f"<w:r><w:t>inserted text</w:t></w:r></w:ins></w:p>"
            f"</w:body></w:document>"
        ).encode()
        buffer = io.BytesIO()
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(buffer, "w") as zout:
            for item in zin.infolist():
                data = body if item.filename == "word/document.xml" else zin.read(item.filename)
                zout.writestr(item, data)
        path.write_bytes(buffer.getvalue())
        _backdate(path)
        return path

    def test_accept_revisions_rewrite_is_refinalized(self, tmp_path, monkeypatch):
        from marcut.pipeline import _finalize_and_write

        source = self._input_with_a_pending_revision(tmp_path)
        dm = DocxMap.load(str(source))
        text = dm.text

        out = tmp_path / "out.docx"
        report = tmp_path / "out.json"
        monkeypatch.setenv("MARCUT_METADATA_PRESET", "maximum")

        # clean_track_changes on, zero replacements -- exactly the branch
        # that runs the post-save accept-revisions rewrite.
        code = _finalize_and_write(
            dm,
            text,
            [],
            str(out),
            str(report),
            str(source),
            "mock-model",
        )
        assert code == 0

        # The accept-revisions rewrite must actually have run (otherwise
        # this test proves nothing) -- the pre-existing insertion's
        # authorship is gone, and the inserted text survives unwrapped.
        with zipfile.ZipFile(out) as zf:
            document_xml = zf.read("word/document.xml")
            assert b"Dana Reviewer" not in document_xml
            assert b"inserted text" in document_xml

            for info in zf.infolist():
                assert info.external_attr == 0, (info.filename, info.external_attr)
                assert tuple(info.date_time) == CANONICAL_DATE_TIME, info.filename
                if info.filename.endswith((".xml", ".rels")):
                    assert zf.read(info.filename).startswith(XML_DECLARATION), info.filename
