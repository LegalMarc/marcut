"""The probe table in ``docs/METADATA_HARDENING.md`` is generated (P8).

The doc used to describe 104 numbered "fixes" and a
``MetadataCleaningReport`` class, neither of which had existed for several
phases -- the inevitable end state of a hand-maintained mirror of the
code. The table is generated from the registry now, and this fails the
build when the committed copy drifts from it.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "gen_metadata_inventory_doc.py"
DOC = REPO_ROOT / "docs" / "METADATA_HARDENING.md"


@pytest.fixture(scope="module")
def generator():
    spec = importlib.util.spec_from_file_location("_gen_metadata_doc", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_table_matches_the_registry(generator):
    assert generator.committed_table() == generator.build_table(), (
        "docs/METADATA_HARDENING.md is stale. Regenerate it with:\n"
        "  python3 scripts/gen_metadata_inventory_doc.py --write"
    )


def test_every_probe_has_a_row(generator):
    from marcut.docx_pkg.probes.registry import REGISTRY

    table = generator.committed_table()
    for probe in REGISTRY:
        assert f"`{probe.spec.id}`" in table, probe.spec.id


def test_the_check_mode_exits_zero_when_the_doc_is_current():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        cwd=str(REPO_ROOT), capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_doc_carries_no_stale_claims():
    """The three the P8 review named, each of which described code that
    had not existed for phases."""
    text = DOC.read_text(encoding="utf-8")
    assert "MetadataCleaningReport:" not in text
    assert "104 distinct metadata cleaning operations" not in text
    assert "104 Helper Methods" not in text
    assert "re-exported by `docx_io.py`" not in text


class TestCheckModeFailsOnAStaleTable:
    """P8-F8: ``--check`` returning 1 was never exercised.

    Only the passing branch had a test, so a refactor that made the check
    always report success would have shipped green. The failing branch is
    exercised against a *copy* of the doc (``--doc``), never by dirtying
    the committed one.
    """

    def _copy(self, tmp_path, mutate) -> Path:
        text = DOC.read_text(encoding="utf-8")
        copy = tmp_path / "METADATA_HARDENING.md"
        copy.write_text(mutate(text), encoding="utf-8")
        return copy

    def _run(self, doc: Path):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--check", "--doc", str(doc)],
            capture_output=True, text=True, cwd=str(REPO_ROOT),
        )

    def test_an_untouched_copy_still_passes(self, tmp_path):
        result = self._run(self._copy(tmp_path, lambda text: text))
        assert result.returncode == 0, result.stderr

    def test_a_mutated_row_fails(self, tmp_path):
        def mutate(text: str) -> str:
            row = "| `docprops.core.creator` |"
            assert row in text, "the fixture row moved; pick another"
            return text.replace(row, "| `docprops.core.imposter` |", 1)

        result = self._run(self._copy(tmp_path, mutate))
        assert result.returncode == 1
        assert "stale" in result.stderr

    def test_a_deleted_row_fails(self, tmp_path):
        def mutate(text: str) -> str:
            head, rest = text.split(generator_begin(), 1)
            body, tail = rest.split(generator_end(), 1)
            lines = [line for line in body.splitlines() if line.strip()]
            return head + generator_begin() + "\n" + "\n".join(lines[:-1]) + "\n" \
                + generator_end() + tail

        result = self._run(self._copy(tmp_path, mutate))
        assert result.returncode == 1


def generator_begin() -> str:
    return "<!-- probe-table:begin -->"


def generator_end() -> str:
    return "<!-- probe-table:end -->"
