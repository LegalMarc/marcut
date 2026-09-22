#!/usr/bin/env python3
"""Dump the authoritative metadata-settings contract for the Swift side.

Python owns the ``MetadataCleaningSettings`` field names and their preset
values (plan decision D5); Swift mirrors them. Two checks hold the sides
together and they look in opposite directions:

* ``tests/test_settings_swift_parity.py`` parses the Swift ``CodingKeys`` enum
  and compares it to the Python dataclass, so a Python field with no Swift
  mirror (or the reverse) fails the Python suite.
* the fixture this script writes,
  ``src/swift/MarcutApp/Tests/MarcutAppTests/Fixtures/metadata_settings_keys.json``,
  is read by ``testSettingsRegistryMatchesPythonKeyFixture``, so a Swift
  *registry* that is missing a field -- or a Swift preset that disagrees with
  Python's ``from_preset`` on any one of the 93 -- fails the Swift suite. A
  name-only check could not catch the preset half: both sides can agree on
  every name while Balanced quietly disagrees about six of them.

``--write`` regenerates the fixture; ``--check`` fails when it is stale
(``.github/workflows/ci.yml`` and ``scripts/release_preflight.sh`` run the
check). Standard library only, and it imports the dataclass rather than
re-deriving anything: the file is a projection of the Python contract, never a
second copy of it.

    python3 scripts/dump_metadata_settings_keys.py --write
    python3 scripts/dump_metadata_settings_keys.py --check
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import fields
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src" / "python"))

from marcut.docx_pkg.settings import MetadataCleaningSettings  # noqa: E402

FIXTURE_PATH = (
    REPO_ROOT
    / "src/swift/MarcutApp/Tests/MarcutAppTests/Fixtures/metadata_settings_keys.json"
)

#: Bumped only when the *shape* of the document changes, so a Swift test that
#: expects one shape cannot silently read another.
FIXTURE_VERSION = 1

PRESETS = ("maximum", "balanced", "none")


def build_payload() -> dict:
    keys = [f.name for f in fields(MetadataCleaningSettings)]
    presets = {
        preset: {
            key: getattr(MetadataCleaningSettings.from_preset(preset), key)
            for key in keys
        }
        for preset in PRESETS
    }
    return {"version": FIXTURE_VERSION, "keys": keys, "presets": presets}


def render(payload: dict) -> str:
    return json.dumps(payload, indent=2, sort_keys=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="regenerate the fixture")
    group.add_argument(
        "--check", action="store_true", help="fail if the fixture is stale"
    )
    args = parser.parse_args(argv)

    expected = render(build_payload())

    if args.write:
        FIXTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE_PATH.write_text(expected, encoding="utf-8")
        print(f"wrote {FIXTURE_PATH.relative_to(REPO_ROOT)}")
        return 0

    if not FIXTURE_PATH.exists():
        print(
            f"ERROR: {FIXTURE_PATH.relative_to(REPO_ROOT)} is missing; "
            "run scripts/dump_metadata_settings_keys.py --write",
            file=sys.stderr,
        )
        return 1

    actual = FIXTURE_PATH.read_text(encoding="utf-8")
    if actual != expected:
        print(
            f"ERROR: {FIXTURE_PATH.relative_to(REPO_ROOT)} is out of date with "
            "marcut.docx_pkg.settings.MetadataCleaningSettings; run "
            "scripts/dump_metadata_settings_keys.py --write and mirror any new "
            "field in MetadataCleaningSettings.swift",
            file=sys.stderr,
        )
        return 1

    print(f"{FIXTURE_PATH.relative_to(REPO_ROOT)} is up to date ({len(fields(MetadataCleaningSettings))} fields)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
