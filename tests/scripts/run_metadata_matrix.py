#!/usr/bin/env python3
import argparse
import csv
import json
import os
from dataclasses import fields
from pathlib import Path
from typing import Dict, List, Tuple

import sys

TESTS_ROOT = Path(__file__).resolve().parents[1]
#: F8: ``--leak-corpus`` imports ``tests.docx_io_golden.fixtures``, which
#: only resolves with the *repository* root on the path. Running a script
#: puts its own directory on ``sys.path``, never the working directory,
#: so neither root is there on the documented invocation
#: (``PYTHONPATH=src/python python3 tests/scripts/run_metadata_matrix.py``).
REPO_ROOT = TESTS_ROOT.parent
for _entry in (REPO_ROOT, TESTS_ROOT):
    if str(_entry) not in sys.path:
        sys.path.insert(0, str(_entry))

from marcut.docx_io import MetadataCleaningSettings  # noqa: E402 -- must follow the sys.path fixup above
from marcut import pipeline  # noqa: E402 -- must follow the sys.path fixup above
from marcut.docx_pkg.opc.validate import validate_package  # noqa: E402 -- same


def read_baseline_args(log_path: Path) -> List[str]:
    if not log_path.exists():
        return []
    lines = log_path.read_text(errors="ignore").splitlines()
    for line in reversed(lines):
        if "Metadata args:" in line:
            _, args = line.split("Metadata args:", 1)
            return args.strip().split()
    return []


def input_baseline(path: Path):
    """What was already wrong with the matrix input (Q4).

    The matrix exists to find issues a *toggle* introduces, and the
    sample corpus carries pre-existing ones of its own (a dangling
    `w:styleLink`, an undeclared latent style). Reporting them against
    every one of the ninety-odd toggle rows buries the one row that
    actually broke something. The same baseline diff the pipeline itself
    applies (``_package_validation_baseline``) is applied here.

    Like the pipeline's, this must never be the thing that fails the run:
    an unreadable input yields no baseline, and every output issue is
    then reported as new.
    """
    try:
        return validate_package(path)
    except Exception:
        return None


def validate_docx(path: Path, baseline=None) -> Tuple[List[str], int]:
    """``(new issues, pre-existing count)`` for one matrix output.

    P2: this used to be a hand-rolled re-implementation of relationship,
    r:id and proofState checking that had drifted from what the pipeline
    itself enforces. It now calls the same validator the pipeline fails
    closed on (``opc/validate.py``), so the matrix can never report a
    package clean that a real run would reject, or vice versa.

    Q4: an issue whose key the *input* already had is counted, not
    listed -- it is not this toggle's doing.
    """
    result = validate_package(path)
    known = baseline.keys() if baseline is not None else set()
    new: List[str] = []
    preexisting = 0
    for issue in result.issues:
        if issue.key() in known:
            preexisting += 1
            continue
        new.append(f"{issue.code}: {issue.part or '(package)'} ({issue.detail})")
    return new, preexisting


def residual_summary(report: Dict) -> Tuple[int, int, List[str]]:
    """``(real, expected_preserved, samples)`` from one run's inventory (P7).

    The matrix's third column after success and package validity: a toggle
    can produce a perfectly valid package that still leaves an identity
    token in it, and only the residual scan says so. ``MARCUT_INVENTORY_V2``
    must be set for the inventory (and therefore this column) to exist.
    """
    inventory = (report or {}).get("inventory") or {}
    residuals = inventory.get("residuals") or []
    real = [r for r in residuals if not r.get("expected_preserved")]
    kept = [r for r in residuals if r.get("expected_preserved")]
    samples = [
        f"{r.get('token_class')}:{r.get('token')} in {r.get('part')}" for r in real[:5]
    ]
    return len(real), len(kept), samples


def run_scrub(
    input_path: Path,
    output_path: Path,
    settings: MetadataCleaningSettings,
) -> Tuple[bool, str, Dict]:
    args = settings.to_cli_args()
    os.environ["MARCUT_METADATA_ARGS"] = " ".join(args)
    success, error, report = pipeline.scrub_metadata_only(
        input_path=str(input_path),
        output_path=str(output_path),
        debug=False,
    )
    if error is None:
        error = ""
    return success, error, report or {}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run per-toggle metadata scrub matrix.")
    parser.add_argument(
        "--input",
        help="Path to input DOCX (omit with --leak-corpus to generate one)",
    )
    parser.add_argument(
        "--leak-corpus", action="store_true",
        help=(
            "Run the matrix over a freshly built leak corpus (P7) instead of a "
            "real document, so every toggle is exercised against a package that "
            "carries a known token on every metadata surface."
        ),
    )
    parser.add_argument("--out", default="runs/metadata-matrix", help="Output directory")
    parser.add_argument("--baseline-args", default="", help="Baseline CLI args string")
    parser.add_argument("--log-path", default=os.path.expanduser("~/Library/Containers/com.marclaw.marcutapp/Data/Library/Application Support/MarcutApp/logs/marcut.log"))
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.leak_corpus:
        from tests.docx_io_golden import fixtures as leak_fixtures

        input_path = out_dir / "leak_corpus.docx"
        leak_fixtures.build_leak_corpus_docx(str(input_path))
    elif args.input:
        input_path = Path(args.input)
    else:
        parser.error("--input is required unless --leak-corpus is given")

    # P7: the residual column only exists when the inventory is emitted.
    os.environ.setdefault("MARCUT_INVENTORY_V2", "1")

    if args.baseline_args:
        baseline_args = args.baseline_args.split()
    elif args.leak_corpus:
        # The leak corpus is generated, not something the app ever
        # scrubbed, so there is no run to take a baseline from -- and
        # reading the default log path means touching
        # ~/Library/Containers, which on macOS can block a non-interactive
        # process on a TCC prompt that never gets answered.
        baseline_args = []
    else:
        baseline_args = read_baseline_args(Path(args.log_path))
    baseline_settings = MetadataCleaningSettings.from_cli_args(baseline_args)

    results = []

    # Q4: what the input was already guilty of, so no row inherits it.
    package_baseline = input_baseline(input_path)

    # Baseline run
    baseline_output = out_dir / "baseline.docx"
    success, error, report = run_scrub(input_path, baseline_output, baseline_settings)
    issues, preexisting = validate_docx(baseline_output, package_baseline)
    residuals, preserved, samples = residual_summary(report)
    results.append({
        "field": "baseline",
        "value": "baseline",
        "success": success,
        "error": error,
        "issues": issues,
        "preexisting_issues": preexisting,
        "residuals": residuals,
        "expected_preserved": preserved,
        "residual_samples": samples,
    })

    # Per-toggle runs
    for field in fields(MetadataCleaningSettings):
        field_name = field.name
        base_value = getattr(baseline_settings, field_name)
        test_settings = MetadataCleaningSettings.from_cli_args(baseline_args)
        setattr(test_settings, field_name, not base_value)

        output_name = f"{field_name}-{'on' if not base_value else 'off'}.docx"
        output_path = out_dir / output_name
        success, error, report = run_scrub(input_path, output_path, test_settings)
        issues, preexisting = validate_docx(output_path, package_baseline)
        residuals, preserved, samples = residual_summary(report)

        results.append({
            "field": field_name,
            "value": "on" if not base_value else "off",
            "success": success,
            "error": error,
            "issues": issues,
            "preexisting_issues": preexisting,
            "residuals": residuals,
            "expected_preserved": preserved,
            "residual_samples": samples,
        })

    # Write summary
    summary_json = out_dir / "summary.json"
    summary_csv = out_dir / "summary.csv"
    summary_json.write_text(json.dumps(results, indent=2))

    with summary_csv.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "field", "value", "success", "error", "issue_count", "issues",
            "preexisting_issues",
            "residuals", "expected_preserved", "residual_samples",
        ])
        for row in results:
            writer.writerow([
                row["field"],
                row["value"],
                row["success"],
                row["error"],
                len(row["issues"]),
                "; ".join(row["issues"]),
                row["preexisting_issues"],
                row["residuals"],
                row["expected_preserved"],
                "; ".join(row["residual_samples"]),
            ])

    print(f"Matrix complete. Summary: {summary_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
