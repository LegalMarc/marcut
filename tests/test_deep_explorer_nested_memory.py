"""The deep explorer's nested-package walk must stay inside its budgets.

``pipeline._build_scrub_report``'s ``_nested_entries`` used to read *every*
entry of *every* nested package into a list and hand the whole thing to the
caller, which only then applied ``MARCUT_DEEP_EXPLORER_MAX_PARTS`` /
``MAX_BYTES`` / ``MAX_PART_BYTES``. Nesting is bounded at depth 2, but the
*sizes* were not: a nested part that the per-part limit would skip was read
in full first, and every one of them was held until the walk finished. A
ZIP compresses zeros to almost nothing, so a few tens of KB on disk expands
to hundreds of MB in memory on the shipping Inspect path.

The fixture here is a docx-in-docx-in-docx: the innermost package carries a
4 MiB *stored* (uncompressed) filler part, sixteen of those sit inside the
middle package, and sixteen middle packages sit inside the outer one -- a
41 KB file. Measured on this machine, the old list-building walk peaked
135 MB above baseline; the generator peaks under 2 MB, because a nested
entry over ``MAX_PART_BYTES`` is now skipped on its declared ``file_size``
without ever being read.

Measured in a fresh subprocess, like
``tests/test_large_docx_performance.py``: ``ru_maxrss`` is a high-water
mark, so a shared process would carry every earlier test's allocations into
the reading.
"""
from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

#: Comfortably above the ~2 MB the generator actually costs and far below
#: the ~135 MB the list-building walk cost, so noise cannot flip it.
MAX_RSS_DELTA_BYTES = 64 * 1024 * 1024

_CHILD = textwrap.dedent(
    """
    import io, os, resource, sys, zipfile
    sys.path.insert(0, {src_python!r})

    from marcut.docx_pkg.settings import MetadataCleaningSettings
    from marcut.pipeline import _build_scrub_report

    CT = (
        '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
        'package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
        'package.relationships+xml"/>'
        '<Default Extension="docx" ContentType="application/vnd.openxmlformats-'
        'officedocument.wordprocessingml.document"/>'
        '<Default Extension="bin" ContentType="application/octet-stream"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.'
        'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
    )
    RELS = (
        '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
        'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
        'openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    )
    DOC = (
        '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>x</w:t></w:r></w:p>'
        '</w:body></w:document>'
    )

    def package(inner=None, copies=0, filler=0):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", CT)
            z.writestr("_rels/.rels", RELS)
            z.writestr("word/document.xml", DOC)
            if filler:
                # STORED, so the part is large inside its own package but
                # compresses away when that package is embedded in another.
                z.writestr(zipfile.ZipInfo("word/media/filler.bin"), b"\\0" * filler)
            for index in range(copies):
                z.writestr("word/embeddings/inner%d.docx" % index, inner)
        return buf.getvalue()

    innermost = package(filler=4 * 1024 * 1024)
    middle = package(innermost, {copies})
    outer = package(middle, {copies})
    del innermost, middle

    path = os.path.join({work!r}, "nested.docx")
    with open(path, "wb") as fh:
        fh.write(outer)
    file_size = len(outer)
    del outer

    report_dir = os.path.join({work!r}, "report")
    os.makedirs(report_dir, exist_ok=True)

    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report, _inventory = _build_scrub_report(
        MetadataCleaningSettings(),
        input_path=path, mode="inspect", report_dir=report_dir,
    )
    after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    unit = 1 if sys.platform == "darwin" else 1024  # macOS bytes, Linux KB
    codes = sorted({{w.get("code") for w in report.get("warnings", [])}})
    print("FILE_SIZE", file_size)
    print("RSS_DELTA", (after - before) * unit)
    print("WARNINGS", ",".join(c for c in codes if c))
    """
)


def _run_child(tmp_path: Path) -> dict:
    src_python = str(Path(__file__).resolve().parents[1] / "src" / "python")
    script = _CHILD.format(src_python=src_python, work=str(tmp_path), copies=16)
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=300,
        env={"PATH": "/usr/bin:/bin", "MARCUT_ENABLE_DEEP_EXPLORER": "1"},
    )
    assert result.returncode == 0, f"child process failed: {result.stderr}"
    out = {}
    for line in result.stdout.splitlines():
        key, _, value = line.partition(" ")
        out[key] = value
    return out


@pytest.mark.slow
def test_nested_explorer_walk_peak_memory_bounded(tmp_path):
    measured = _run_child(tmp_path)
    file_size = int(measured["FILE_SIZE"])
    delta = int(measured["RSS_DELTA"])
    warnings = measured.get("WARNINGS", "").split(",")

    assert file_size < 1024 * 1024, (
        "the fixture must stay small on disk -- that is the whole point: "
        f"{file_size} bytes"
    )
    assert delta < MAX_RSS_DELTA_BYTES, (
        f"deep-explorer nested walk peaked {delta / 1e6:.1f} MB above baseline "
        f"on a {file_size} byte file (limit {MAX_RSS_DELTA_BYTES / 1e6:.0f} MB): "
        "the budgets are not being applied inside the walk"
    )
    assert any(
        code.startswith("DEEP_EXPLORER_") and code.endswith("_LIMIT")
        for code in warnings
    ), f"a budget stop must be reported, got {warnings}"
