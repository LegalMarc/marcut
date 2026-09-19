"""OPC package layer for the metadata inventory (``docs/design/metadata_inventory_v2.md``).

Pure ``zipfile``/``lxml``: no ``python-docx`` import is allowed anywhere
under this package (pinned by ``tests/test_opc_package.py``). Media bytes are
never cached; digests are streamed.

Submodules import cheaply and are re-exported here for convenience, except
where a caller wants only :mod:`marcut.docx_pkg.opc.names` (which has no
``lxml`` dependency and is imported by ``zip_postprocess`` for relationship
resolution).
"""

from .diff import diff_packages
from .names import (
    normalize_part_name,
    part_key,
    rels_path_for,
    rels_source_dir,
    rels_source_part,
    resolve_target,
    same_part,
)
from .package import (
    ContentTypes,
    OpcPackage,
    OpcPart,
    PartKind,
    RelGraph,
    Relationship,
    ZipMeta,
    classify_part,
)
from .refs import RReference, iter_r_references

__all__ = [
    "ContentTypes",
    "OpcPackage",
    "OpcPart",
    "PartKind",
    "RReference",
    "RelGraph",
    "Relationship",
    "ZipMeta",
    "classify_part",
    "diff_packages",
    "iter_r_references",
    "normalize_part_name",
    "part_key",
    "rels_path_for",
    "rels_source_dir",
    "rels_source_part",
    "resolve_target",
    "same_part",
]
