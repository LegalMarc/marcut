#!/usr/bin/env python3
"""Generate the probe table in ``docs/METADATA_HARDENING.md`` from the registry.

The table is the one place the docs describe every metadata surface Marcut
knows about, and it used to be hand-maintained -- which is how it came to
claim 104 cleaning operations and a ``MetadataCleaningReport`` class that
has not existed for a long time. It is generated now: one row per probe,
straight off ``docx_pkg.probes.registry.REGISTRY`` and the three presets.

    python3 scripts/gen_metadata_inventory_doc.py --print   # to stdout
    python3 scripts/gen_metadata_inventory_doc.py --write   # into the doc

``--write`` replaces only what lies between the two marker comments, so
the prose around it is untouched. ``tests/test_metadata_hardening_doc.py``
asserts the committed table equals ``--print``, and
``scripts/release_preflight.sh`` runs that check alongside the settings-key
one.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src" / "python"))

BEGIN = "<!-- probe-table:begin -->"
END = "<!-- probe-table:end -->"
DOC_PATH = REPO_ROOT / "docs" / "METADATA_HARDENING.md"

#: Preset column order.
PRESETS = ("maximum", "balanced", "none")


def _escape(value: str) -> str:
    """Markdown-table-safe: a pipe in a surface description breaks the row."""
    return (value or "").replace("|", r"\|").replace("\n", " ").strip()


def _code(value: str) -> str:
    return f"`{_escape(value)}`" if value else "--"


def build_table() -> str:
    from marcut.docx_pkg.probes.registry import REGISTRY
    from marcut.docx_pkg.settings import MetadataCleaningSettings

    presets = {name: MetadataCleaningSettings.from_preset(name) for name in PRESETS}

    lines: List[str] = [
        "| Probe | Surface | Category | Severity | Setting(s) | M | B | N | Scope | Parts |",
        "|---|---|---|---|---|:-:|:-:|:-:|---|---|",
    ]
    for probe in sorted(REGISTRY, key=lambda p: p.spec.id):
        spec = probe.spec
        settings_cell = ", ".join(_code(name) for name in spec.settings) or "--"
        preset_cells = []
        for name in PRESETS:
            if not spec.settings:
                preset_cells.append("--")
                continue
            values = [bool(getattr(presets[name], s, False)) for s in spec.settings]
            if all(values):
                preset_cells.append("ON")
            elif any(values):
                preset_cells.append("part")
            else:
                preset_cells.append("off")
        parts = ", ".join(_code(part) for part in spec.parts) or "--"
        lines.append(
            f"| `{_escape(spec.id)}` | {_escape(spec.surface)} "
            f"| {spec.category.value} | {spec.default_severity.value} "
            f"| {settings_cell} | {preset_cells[0]} | {preset_cells[1]} "
            f"| {preset_cells[2]} | `{spec.scope.value}` | {parts} |"
        )
    lines.append("")
    lines.append(
        f"{len(list(REGISTRY))} probes covering "
        f"{len(MetadataCleaningSettings.__dataclass_fields__)} settings. "
        "**Generated** by `scripts/gen_metadata_inventory_doc.py`; edit the "
        "`ProbeSpec`, not this table."
    )
    return "\n".join(lines)


def _split_doc(text: str, doc_path: Path = None):
    if BEGIN not in text or END not in text:
        raise SystemExit(
            f"{doc_path or DOC_PATH} is missing the {BEGIN} / {END} markers; "
            "add them first."
        )
    head, rest = text.split(BEGIN, 1)
    _body, tail = rest.split(END, 1)
    return head, tail


def committed_table(doc_path: Path = None) -> str:
    """The table as ``doc_path`` currently has it, markers excluded.

    ``doc_path`` defaults to the committed doc; it is a parameter so the
    stale-table path can be exercised against a copy rather than by
    dirtying the real one (P8-F8).
    """
    doc_path = doc_path or DOC_PATH
    text = doc_path.read_text(encoding="utf-8")
    _split_doc(text, doc_path)  # raises with a clear message if the markers are gone
    return text.split(BEGIN, 1)[1].split(END, 1)[0].strip("\n")


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--print", dest="do_print", action="store_true",
                       help="write the generated table to stdout")
    group.add_argument("--write", action="store_true",
                       help="replace the table in docs/METADATA_HARDENING.md")
    group.add_argument("--check", action="store_true",
                       help="exit non-zero if the committed table is stale")
    parser.add_argument("--doc", type=Path, default=DOC_PATH,
                        help="the document to read/write (default: "
                             "docs/METADATA_HARDENING.md); used by the tests "
                             "to check a copy")
    args = parser.parse_args(argv)

    doc_path: Path = args.doc
    table = build_table()
    if args.do_print:
        print(table)
        return 0
    if args.check:
        if committed_table(doc_path) == table:
            print(f"{doc_path.name} probe table is up to date.")
            return 0
        print(
            f"{doc_path.name} probe table is stale. "
            "Run: python3 scripts/gen_metadata_inventory_doc.py --write",
            file=sys.stderr,
        )
        return 1

    text = doc_path.read_text(encoding="utf-8")
    head, tail = _split_doc(text, doc_path)
    doc_path.write_text(f"{head}{BEGIN}\n{table}\n{END}{tail}", encoding="utf-8")
    try:
        printable = doc_path.relative_to(REPO_ROOT)
    except ValueError:
        printable = doc_path
    print(f"Wrote {printable}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
