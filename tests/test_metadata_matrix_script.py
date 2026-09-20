"""The metadata-matrix script's own import surface (F8).

``tests/scripts/run_metadata_matrix.py`` is run as a script, not imported
as a module, so nothing puts the repository root on ``sys.path`` for it --
and ``--leak-corpus`` needs exactly that to reach
``tests.docx_io_golden.fixtures``. These run it out of process, from a
directory that is not the repository, which is the only way to prove the
fixup rather than inherit pytest's own path.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "tests" / "scripts" / "run_metadata_matrix.py"


def _env() -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src" / "python")
    return env


def test_the_script_imports_and_parses_its_arguments(tmp_path):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"],
        cwd=str(tmp_path), env=_env(), capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "--leak-corpus" in result.stdout


def test_the_leak_corpus_fixtures_are_importable_after_the_path_fixup(tmp_path):
    """What ``--leak-corpus`` does on its first line."""
    code = (
        "import importlib.util, sys;"
        f"spec = importlib.util.spec_from_file_location('matrix', r'{SCRIPT}');"
        "module = importlib.util.module_from_spec(spec);"
        "spec.loader.exec_module(module);"
        "from tests.docx_io_golden import fixtures;"
        "print(bool(fixtures.LEAK_TOKENS))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(tmp_path), env=_env(), capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True"
