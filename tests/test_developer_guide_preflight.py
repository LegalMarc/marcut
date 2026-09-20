"""The release-preflight step list, wherever it is written down, is the script.

Two drifts found in the P8 review (F5, N4) and fixed here: the numbered
list had skipped the generated hardening-doc table that
``release_preflight.sh`` actually runs, and it pointed at
``scripts/run_metadata_matrix.py`` for a script that lives under
``tests/scripts/``. Both are the kind of thing a reader only discovers by
running the wrong command, so they are pinned rather than re-proofread.

The script's own header comment is pinned the same way (N2): it had listed
seven steps while ``main`` ran nine, folding two separate steps into one
line and omitting the generated hardening-doc table entirely.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GUIDE = REPO_ROOT / "docs" / "DEVELOPER_GUIDE.md"
PREFLIGHT = REPO_ROOT / "scripts" / "release_preflight.sh"

#: ``run_step "<label>" step_<fn>`` inside the script's ``main``.
_RUN_STEP = re.compile(r'^\s*run_step\s+"([^"]+)"', re.MULTILINE)

#: The numbered list under "### Release Preflight" in the guide.
_NUMBERED = re.compile(r"^(\d+)\.\s+(.*)$", re.MULTILINE)

#: The numbered list inside the script's own leading comment block.
_HEADER_NUMBERED = re.compile(r"^#\s+(\d+)\.\s+(.*)$", re.MULTILINE)


def _script_labels() -> list:
    return _RUN_STEP.findall(PREFLIGHT.read_text(encoding="utf-8"))


def _header_steps() -> list:
    text = PREFLIGHT.read_text(encoding="utf-8")
    header = text.split("\nset -euo pipefail", 1)[0]
    return [(int(n), body.strip()) for n, body in _HEADER_NUMBERED.findall(header)]


def _guide_steps() -> list:
    text = GUIDE.read_text(encoding="utf-8")
    section = text.split("### Release Preflight", 1)[1]
    section = section.split("\nRun it with", 1)[0]
    return [(int(n), body.strip()) for n, body in _NUMBERED.findall(section)]


def test_the_list_has_one_entry_per_preflight_step_in_order():
    steps = _guide_steps()
    labels = _script_labels()
    assert [n for n, _ in steps] == list(range(1, len(labels) + 1))
    assert len(steps) == len(labels), (
        f"the guide lists {len(steps)} preflight steps, the script runs "
        f"{len(labels)}: {labels}"
    )


def test_the_generated_hardening_table_check_is_listed():
    bodies = " ".join(body for _n, body in _guide_steps())
    assert "gen_metadata_inventory_doc.py --check" in bodies
    assert "dump_metadata_settings_keys.py --check" in bodies


def test_every_script_path_the_guide_names_exists():
    text = GUIDE.read_text(encoding="utf-8")
    referenced = set(re.findall(r"`((?:tests/)?scripts/[A-Za-z0-9_./-]+\.(?:py|sh))`", text))
    assert referenced, "the guide names no scripts at all; the pattern is wrong"
    missing = sorted(path for path in referenced if not (REPO_ROOT / path).exists())
    assert missing == []


def test_the_script_header_lists_one_entry_per_step_in_order():
    steps = _header_steps()
    labels = _script_labels()
    assert [n for n, _ in steps] == list(range(1, len(labels) + 1))
    assert len(steps) == len(labels), (
        f"the header comment lists {len(steps)} preflight steps, the script "
        f"runs {len(labels)}: {labels}"
    )


def test_the_script_header_names_the_two_generated_check_scripts():
    bodies = " ".join(body for _n, body in _header_steps())
    assert "dump_metadata_settings_keys.py --check" in bodies
    assert "gen_metadata_inventory_doc.py --check" in bodies
