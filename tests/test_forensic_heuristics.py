"""Package-level forensic heuristics (P7, ``docx_pkg.probes.fingerprint``).

One test per stable code, each building the smallest package that should
trigger it and one that should not.
"""
from __future__ import annotations

import types

import pytest
from docx import Document

from marcut.docx_pkg.opc.package import OpcPackage
from marcut.docx_pkg.probes.fingerprint import FORENSIC_CODES, forensic_findings

from tests.docx_io_golden import fixtures as fx

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
EP = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"


def _codes(path, **kwargs):
    with OpcPackage.open(path) as pkg:
        return {f["code"] for f in forensic_findings(pkg, **kwargs)}


def _doc(tmp_path, name="f.docx", updates=None, new_entries=None):
    path = tmp_path / name
    Document().save(str(path))
    if updates or new_entries:
        fx._patch_zip(str(path), updates or {}, new_entries=new_entries)
    return str(path)


def _app_xml(**fields) -> bytes:
    body = "".join(f"<ep:{k}>{v}</ep:{k}>" for k, v in fields.items())
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<ep:Properties xmlns:ep="{EP}">{body}</ep:Properties>'
    ).encode("utf-8")


def test_every_code_is_declared():
    assert len(set(FORENSIC_CODES)) == len(FORENSIC_CODES)


class TestPeopleSurviveCommentDelete:
    PEOPLE = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w15:people xmlns:w15="{W15}" xmlns:w="{W}">'
        f'<w15:person w15:author="Robin Reviewer"/></w15:people>'
    ).encode("utf-8")

    def test_fires_when_people_remain_without_comments(self, tmp_path):
        path = _doc(tmp_path, new_entries={"word/people.xml": self.PEOPLE})
        assert "PRESENCE_IDENTITY_SURVIVES_COMMENT_DELETE" in _codes(path)

    def test_silent_when_the_comments_are_still_there(self, tmp_path):
        comments = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:comments xmlns:w="{W}"><w:comment w:id="1" w:author="Robin Reviewer">'
            f'<w:p/></w:comment></w:comments>'
        ).encode("utf-8")
        path = _doc(tmp_path, name="c.docx", new_entries={
            "word/people.xml": self.PEOPLE, "word/comments.xml": comments,
        })
        assert "PRESENCE_IDENTITY_SURVIVES_COMMENT_DELETE" not in _codes(path)

    def test_silent_without_a_people_part(self, tmp_path):
        assert "PRESENCE_IDENTITY_SURVIVES_COMMENT_DELETE" not in _codes(
            _doc(tmp_path, name="p.docx")
        )


class TestZipTimestampCluster:
    def test_fires_on_mixed_entry_timestamps(self, tmp_path):
        import zipfile

        source = _doc(tmp_path, name="ts.docx")
        target = str(tmp_path / "mixed.docx")
        with zipfile.ZipFile(source) as src, zipfile.ZipFile(target, "w") as dst:
            for index, info in enumerate(src.infolist()):
                info.date_time = (2020, 1, 1 + (index % 3), 0, 0, 0)
                dst.writestr(info, src.read(info.filename))
        assert "ZIP_TIMESTAMP_CLUSTER" in _codes(target)

    def test_silent_when_every_entry_agrees(self, tmp_path):
        import zipfile

        source = _doc(tmp_path, name="same.docx")
        target = str(tmp_path / "uniform.docx")
        with zipfile.ZipFile(source) as src, zipfile.ZipFile(target, "w") as dst:
            for info in src.infolist():
                info.date_time = (1980, 1, 1, 0, 0, 0)
                dst.writestr(info, src.read(info.filename))
        assert "ZIP_TIMESTAMP_CLUSTER" not in _codes(target)


class TestTemplateProvenance:
    def test_fires_on_a_named_template(self, tmp_path):
        path = _doc(tmp_path, name="t.docx", updates={
            "docProps/app.xml": _app_xml(Template="LEAKORG Brief.dotx"),
        })
        assert "TEMPLATE_PROVENANCE" in _codes(path)

    def test_silent_on_normal(self, tmp_path):
        path = _doc(tmp_path, name="n.docx", updates={
            "docProps/app.xml": _app_xml(Template="Normal.dotm"),
        })
        assert "TEMPLATE_PROVENANCE" not in _codes(path)


class TestOriginalFilenameLeak:
    def _document_with(self, name: str) -> bytes:
        return (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{W}" xmlns:wp="{WP}" xmlns:a="{A}"><w:body>'
            f'<w:p><w:r><w:drawing><wp:inline>'
            f'<wp:docPr id="1" name="{name}"/></wp:inline></w:drawing></w:r></w:p>'
            f'</w:body></w:document>'
        ).encode("utf-8")

    @pytest.mark.parametrize("name", [
        r"C:\Users\qdelacroix\Pictures\evidence.png",
        "Screenshot 2024-03-02 at 10.14.22",
        "IMG_4821",
    ])
    def test_fires_on_a_filename_like_name(self, tmp_path, name):
        path = _doc(tmp_path, name="d.docx", updates={
            "word/document.xml": self._document_with(name),
        })
        assert "ORIGINAL_FILENAME_LEAK" in _codes(path)

    def test_silent_on_a_caption(self, tmp_path):
        path = _doc(tmp_path, name="cap.docx", updates={
            "word/document.xml": self._document_with("Figure 1"),
        })
        assert "ORIGINAL_FILENAME_LEAK" not in _codes(path)


class TestTenantLinked:
    def test_fires_on_a_tenant_identity(self, tmp_path):
        identity = types.SimpleNamespace(
            kind="tenant", value="11111111-2222-3333-4444-555555555555"
        )
        assert "TENANT_LINKED" in _codes(
            _doc(tmp_path, name="tn.docx"), identities=[identity]
        )

    def test_silent_without_one(self, tmp_path):
        identity = types.SimpleNamespace(kind="person", value="Quinn")
        assert "TENANT_LINKED" not in _codes(
            _doc(tmp_path, name="tn2.docx"), identities=[identity]
        )


class TestSessionCountAnomaly:
    def _session_map(self, count: int):
        return types.SimpleNamespace(
            sessions=[types.SimpleNamespace(rsid=f"{i:08X}") for i in range(count)]
        )

    def _core(self, revision: int) -> bytes:
        return (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<cp:coreProperties xmlns:cp="{CP}"><cp:revision>{revision}</cp:revision>'
            f'</cp:coreProperties>'
        ).encode("utf-8")

    def test_fires_on_many_sessions_and_few_saves(self, tmp_path):
        path = _doc(tmp_path, name="s1.docx", updates={"docProps/core.xml": self._core(2)})
        assert "SESSION_COUNT_ANOMALY" in _codes(path, session_map=self._session_map(30))

    def test_fires_on_one_session_and_many_saves(self, tmp_path):
        path = _doc(tmp_path, name="s2.docx", updates={"docProps/core.xml": self._core(40)})
        assert "SESSION_COUNT_ANOMALY" in _codes(path, session_map=self._session_map(1))

    def test_silent_on_a_plausible_ratio(self, tmp_path):
        path = _doc(tmp_path, name="s3.docx", updates={"docProps/core.xml": self._core(12)})
        assert "SESSION_COUNT_ANOMALY" not in _codes(path, session_map=self._session_map(14))

    def test_silent_without_a_session_map(self, tmp_path):
        path = _doc(tmp_path, name="s4.docx", updates={"docProps/core.xml": self._core(40)})
        assert "SESSION_COUNT_ANOMALY" not in _codes(path)
