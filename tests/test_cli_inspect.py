"""End-to-end tests for ``marcut inspect``.

Run in a subprocess against the real entry point so argument parsing, env
translation, exit codes and stdout formatting are all exercised the way a
user (or a script) sees them.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from marcut.cli import build
from marcut.docx_pkg.settings import CLI_ARG_PAIRS

from tests.docx_io_golden import fixtures as fx

SRC_PYTHON = str(Path(__file__).resolve().parents[1] / "src" / "python")


@pytest.fixture(scope="module")
def kitchen_sink(tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("cli") / "kitchen_sink.docx"
    fx.build_kitchen_sink_docx(str(path))
    return str(path)


def _run(*args: str, cwd: Path, extra_env: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC_PYTHON
    for name in ("MARCUT_METADATA_PRESET", "MARCUT_METADATA_ARGS",
                 "MARCUT_METADATA_SETTINGS_JSON", "MARCUT_INVENTORY_V2"):
        env.pop(name, None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "marcut.cli", *args],
        capture_output=True, text=True, cwd=str(cwd), env=env,
    )


class TestArgumentSurface:
    def test_inspect_subcommand_exists(self):
        args = build().parse_args(["inspect", "--in", "a.docx", "--report", "r.json"])
        assert args.cmd == "inspect"
        assert args.inp == "a.docx" and args.report == "r.json"
        assert args.no_html is False

    def test_metadata_flags_are_shared_with_redact(self):
        parser = build()
        flag, field = CLI_ARG_PAIRS[0]
        inspect_args = parser.parse_args(
            ["inspect", "--in", "a.docx", "--report", "r.json", flag]
        )
        assert inspect_args.metadata_overrides == [flag]
        redact_args = parser.parse_args(
            ["redact", "--in", "a.docx", "--out", "o.docx", "--report", "r.json", flag]
        )
        assert redact_args.metadata_overrides == [flag]
        assert field  # the pair is the single registration source for both

    def test_every_cli_pair_is_accepted_by_inspect(self):
        parser = build()
        flags = [flag for flag, _field in CLI_ARG_PAIRS]
        args = parser.parse_args(
            ["inspect", "--in", "a.docx", "--report", "r.json", *flags]
        )
        assert args.metadata_overrides == flags

    def test_preset_flag(self):
        args = build().parse_args(
            ["inspect", "--in", "a.docx", "--report", "r.json", "--metadata-preset", "balanced"]
        )
        assert args.metadata_preset == "balanced"


class TestRun:
    def test_writes_json_and_html_and_exits_zero(self, kitchen_sink, tmp_path):
        result = _run(
            "inspect", "--in", kitchen_sink, "--report", str(tmp_path / "r.json"),
            cwd=tmp_path,
        )
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "r.json").exists()
        assert (tmp_path / "r.html").exists()
        assert "HTML report:" in result.stdout

    def test_no_html_skips_the_html_render(self, kitchen_sink, tmp_path):
        result = _run(
            "inspect", "--in", kitchen_sink, "--report", str(tmp_path / "r.json"),
            "--no-html", cwd=tmp_path,
        )
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "r.json").exists()
        assert not (tmp_path / "r.html").exists()
        assert "HTML report:" not in result.stdout

    def test_report_contains_the_v2_inventory(self, kitchen_sink, tmp_path):
        report_path = tmp_path / "r.json"
        result = _run(
            "inspect", "--in", kitchen_sink, "--report", str(report_path),
            "--no-html", cwd=tmp_path,
        )
        assert result.returncode == 0, result.stderr
        report = json.loads(report_path.read_text())
        assert report["inventory_version"] == 2
        inventory = report["inventory"]
        assert inventory["mode"] == "inspect"
        assert inventory["observations"]

    def test_prints_observation_counts_by_severity(self, kitchen_sink, tmp_path):
        report_path = tmp_path / "r.json"
        result = _run(
            "inspect", "--in", kitchen_sink, "--report", str(report_path),
            "--no-html", cwd=tmp_path,
        )
        assert "Observations:" in result.stdout
        inventory = json.loads(report_path.read_text())["inventory"]
        counted = sum(
            int(line.split()[-1])
            for line in result.stdout.splitlines()
            if line.startswith("  ") and line.split()[0] in
            ("critical", "high", "medium", "low", "info")
        )
        assert counted == len(inventory["observations"])

    def test_does_not_modify_the_input(self, kitchen_sink, tmp_path):
        before = Path(kitchen_sink).read_bytes()
        _run("inspect", "--in", kitchen_sink, "--report", str(tmp_path / "r.json"),
             "--no-html", cwd=tmp_path)
        assert Path(kitchen_sink).read_bytes() == before

    def test_metadata_flags_reach_the_report_settings(self, kitchen_sink, tmp_path):
        report_path = tmp_path / "r.json"
        result = _run(
            "inspect", "--in", kitchen_sink, "--report", str(report_path),
            "--no-html", "--metadata-preset", "none", cwd=tmp_path,
        )
        assert result.returncode == 0, result.stderr
        inventory = json.loads(report_path.read_text())["inventory"]
        assert inventory["document"]["preset"] == "none"
        assert set(inventory["document"]["settings"].values()) == {False}

    def test_missing_input_exits_two(self, tmp_path):
        result = _run(
            "inspect", "--in", str(tmp_path / "nope.docx"),
            "--report", str(tmp_path / "r.json"), "--no-html", cwd=tmp_path,
        )
        assert result.returncode == 2
        assert "failed" in result.stderr.lower()

    def test_oversized_part_exits_three_and_prints_the_warning(self, kitchen_sink, tmp_path):
        """N6: an XML part skipped as oversized must be visible on stdout/
        stderr (not just inside ``report["inventory"]["warnings"]``, which
        ``marcut inspect`` never read) and the process must signal the
        partial success distinctly from a clean 0."""
        report_path = tmp_path / "r.json"
        result = _run(
            "inspect", "--in", kitchen_sink, "--report", str(report_path),
            "--no-html", cwd=tmp_path,
            extra_env={"MARCUT_OPC_XML_PARSE_MAX_BYTES": "16"},
        )
        assert result.returncode == 3, result.stdout + result.stderr
        assert "INVENTORY_PART_TOO_LARGE" in result.stderr
        report = json.loads(report_path.read_text())
        codes = {w.get("code") for w in report.get("warnings", [])}
        assert "INVENTORY_PART_TOO_LARGE" in codes
