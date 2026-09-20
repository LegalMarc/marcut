"""``DocxMap`` -- the thin coordinator, extracted from ``marcut.docx_io``.

Slice 5 of the docx_io package split (docs/design/docx_io_package_split.md,
Section 4) -- the final slice. ``DocxMap`` composes:

  - ``DocumentIndex`` (``scan.py``, Slice 4) for the flat ``.text``/
    ``.index``/``.detached_parts`` character-offset index.
  - ``MetadataHardener`` (``hardening.py``) for ``harden_document()``/
    ``scrub_metadata()`` and their private helpers.
  - ``RevisionWriter`` (``revision_writer.py``) for ``apply_replacements()``
    and track-changes authoring.

Per the design doc, ``_iter_part_elements``/``_iter_part_elements_with_parts``
stay one method owned by ``DocumentIndex``; ``MetadataHardener`` and
``RevisionWriter`` receive it as an injected callable rather than a
duplicated implementation. ``DocxMap`` itself keeps thin delegating methods
for ``_iter_part_elements``/``_iter_part_elements_with_parts`` (Slice 4
behavior, preserved) and for ``_comment_visibility_map`` (called directly
in tests), plus its full existing public method surface --
``load``/``load_accepting_revisions``/``save``/``harden_document``/
``scrub_metadata``/``apply_replacements``/``.text``/``.index``/``.warnings``
-- unchanged, so ``pipeline.py`` and ``cli.py`` need no call-site changes
beyond the import path.

The ``_metadata_settings`` -> ``save()`` order-dependency contract
(docs/design/docx_io_package_split.md §3.2 item 5, pinned by
``tests/test_docx_io_characterization.py::TestSaveHardeningOrderDependency``)
is preserved exactly: ``scrub_metadata()`` delegates to
``MetadataHardener.scrub_metadata()`` (which sets ``_metadata_settings`` on
itself, same as the pre-split code did on ``self``), then copies that value
onto ``self`` here -- so ``hasattr(dm, "_metadata_settings")`` stays False
until ``scrub_metadata()`` has actually run, exactly as before, and
``_postprocess_zip()``/``save()``/``_rewrite_docx_zip`` are untouched thin
methods living directly on this class as they did pre-split.

``save()`` gained one step after ``_postprocess_zip()``:
``_finalize_container()`` (P2, ``docs/adr/0002-deterministic-container-normalization.md``).
Unlike ``_postprocess_zip``, it runs whether or not ``scrub_metadata()`` has
set ``_metadata_settings`` -- ``python-docx`` stamps the wall clock on every
entry it writes, so a bare ``save()`` is exactly the case that must not skip
it. The order-dependency contract above is unaffected: what is gated on
``_metadata_settings`` is still only ``_rewrite_docx_zip``.
"""

from io import BytesIO
from typing import Any, Dict, Iterable, List, Optional, Tuple

from docx import Document

from .hardening import MetadataHardener
from .opc.finalize import (
    SourceEntryMeta,
    normalize_container,
    restore_entry_metadata,
    snapshot_entry_metadata,
)
from .probes.base import Action, ScrubAction
from .revision_writer import RevisionWriter
from .scan import DocumentIndex
from .settings import MetadataCleaningSettings
from .zip_postprocess import rewrite_docx_zip as _rewrite_docx_zip_impl


class DocxMap:
    def __init__(self, doc: Document, author_name: str = "Marcut"):
        self.doc = doc
        self._author_name = author_name
        self.warnings: List[Dict[str, Any]] = []
        self._index = DocumentIndex(self.doc, self.warnings)
        self.text = self._index.text
        self.index = self._index.index
        self.detached_parts = self._index.detached_parts # Track pars that need manual blob update
        self._hardening = MetadataHardener(
            self.doc, self.warnings, self._index._iter_part_elements
        )
        # Raw-ZIP scrub actions, filled by ``_postprocess_zip``. Paired with
        # the hardener's own trail by ``scrub_actions`` below and consumed by
        # the inventory builder to decide each observation's action.
        self._zip_actions: List[ScrubAction] = []
        # Per-entry ZIP metadata of the file this document was loaded from,
        # central directory only (``DocxMap.load``/``load_accepting_revisions``
        # fill it; a ``DocxMap`` built from an in-memory ``Document`` has
        # none). ``_finalize_container`` restores it when normalization is
        # off, so the redaction wall clock never reaches the output (F1).
        self._source_zip_infos: Dict[str, SourceEntryMeta] = {}
        self._revisions = RevisionWriter(
            self.doc,
            self.index,
            self._index._iter_part_elements_with_parts,
            self.warnings,
            self.author_name,
        )

    def diagram_part_at(self, offset: int) -> Optional[str]:
        """The ``word/diagrams/*.xml`` part a character offset falls in, or
        ``None`` (P9). Owned by ``DocumentIndex``; delegated here because
        ``pipeline.py`` holds the ``DocxMap``, not the index, and needs it
        to name the part on a diagram span in the audit report."""
        return self._index.diagram_part_at(offset)

    @property
    def author_name(self) -> str:
        return self._author_name

    @author_name.setter
    def author_name(self, value: str) -> None:
        """Live-forwarded to ``RevisionWriter`` so a post-construction
        assignment (as ``pipeline.py`` does after
        ``load_accepting_revisions()``) still controls the ``w:author``
        stamped on emitted ``w:ins``/``w:del`` elements -- ``RevisionWriter``
        was constructed with a copy of ``author_name``, not a live
        reference, so it must be updated here too."""
        self._author_name = value
        revisions = getattr(self, "_revisions", None)
        if revisions is not None:
            revisions.author_name = value

    @property
    def canonical_revision_dates(self) -> bool:
        """Whether ``RevisionWriter`` stamps the canonical sentinel date
        (``1980-01-01T00:00:00Z``) instead of the real authoring instant on
        the ``w:ins``/``w:del`` marks Marcut writes (F1,
        docs/design/metadata_inventory_v2.md; ADR 0002). The caller (
        ``pipeline.py``) sets this from the resolved
        ``normalize_container`` setting *before* calling
        ``apply_replacements`` -- the decision has to be known at authoring
        time, not just at ``_finalize_container`` time, because the ZIP
        layer cannot rewrite an attribute value inside already-serialized
        XML content without re-parsing every story part."""
        return self._revisions.canonical_dates

    @canonical_revision_dates.setter
    def canonical_revision_dates(self, value: bool) -> None:
        self._revisions.canonical_dates = bool(value)

    def _append_warning(self, code: str, message: str, details: Optional[str] = None) -> None:
        warning: Dict[str, Any] = {"code": code, "message": message}
        if details:
            warning["details"] = details
        self.warnings.append(warning)

    @staticmethod
    def load(path: str) -> "DocxMap":
        dm = DocxMap(Document(path))
        dm._source_zip_infos = snapshot_entry_metadata(path)
        return dm

    @staticmethod
    def load_accepting_revisions(path: str, debug: bool = False) -> "DocxMap":
        from ..docx_revisions import accept_revisions_in_docx_bytes

        # Q2 (docs/design/metadata_inventory_v2.md): collected here, before
        # ``dm`` exists, then attached to it below -- ``dm.warnings`` is
        # where every later reader (the scrub report, the audit report)
        # already looks.
        load_warnings: List[Dict[str, Any]] = []
        docx_bytes, changed = accept_revisions_in_docx_bytes(path, debug=debug, warnings=load_warnings)
        if not changed or docx_bytes is None:
            dm = DocxMap.load(path)
            dm.warnings.extend(load_warnings)
            return dm
        dm = DocxMap(Document(BytesIO(docx_bytes)))
        # The revision-accepted bytes are an in-memory derivative, but the
        # entries still came from ``path``, so its central directory is the
        # right source for restore mode.
        dm._source_zip_infos = snapshot_entry_metadata(path)
        dm.warnings.extend(load_warnings)
        return dm

    def save(self, path: str):
        # Flush detached parts back to blob before saving
        from lxml import etree
        for part, root in self.detached_parts:
            # Manually update the blob because python-docx treats this as a generic Part
            # Ensure proper XML declaration
            part._blob = etree.tostring(root, encoding='UTF-8', xml_declaration=True)

        # P9: SmartArt. Only a diagram part something actually replaced
        # text in is rewritten -- a scrub-only run must ship
        # ``word/diagrams/*.xml`` exactly as it arrived.
        for diagram in self._index.diagram_parts:
            if diagram.dirty:
                diagram.part._blob = etree.tostring(
                    diagram.root, encoding='UTF-8', xml_declaration=True
                )

        # F17: ``_zip_actions`` is populated (never cleared) by
        # ``_rewrite_docx_zip`` below. A ``DocxMap`` is normally saved once,
        # but nothing prevents a caller from saving the same instance twice
        # (e.g. to two output paths); without resetting here, the second
        # save's inventory would carry duplicate zip-scrub actions from the
        # first. Reset at the start of every save so the trail always
        # reflects only the save that is about to happen.
        self._zip_actions = []

        self.doc.save(path)
        self._postprocess_zip(path)
        self._finalize_container(path)

    @property
    def scrub_actions(self) -> List[ScrubAction]:
        """Every scrub action performed on this document, object graph first."""
        return list(self._hardening.actions) + list(self._zip_actions)

    def _postprocess_zip(self, path: str):
        settings = getattr(self, "_metadata_settings", None)
        if settings is None:
            return
        try:
            self._rewrite_docx_zip(path, settings)
        except (OSError, MemoryError):
            raise
        except Exception as exc:
            # Best-effort hardening; don't fail save on post-processing errors.
            self._append_warning(
                "POSTPROCESS_ZIP_FAILED",
                "Post-save ZIP hardening encountered an error.",
                str(exc),
            )

    def _finalize_container(self, path: str) -> None:
        """Restore or normalize the output container. Always runs.

        Unlike ``_postprocess_zip`` (gated on ``scrub_metadata()`` having set
        ``_metadata_settings``), this runs after *every* save, including a
        bare ``save()`` and the ``none`` preset: ``python-docx`` stamps
        ``datetime.now()`` on every entry it writes, so without this the
        redaction wall clock and the producer OS ship with the document (F1,
        docs/adr/0002-deterministic-container-normalization.md).

        Best-effort in the same sense as ``_postprocess_zip``: a finalizer
        failure is a warning, never a lost save -- both helpers write to a
        sibling temp file and ``os.replace`` only on success, so a failure
        leaves the saved document exactly as it was.
        """
        settings = getattr(self, "_metadata_settings", None)
        try:
            if settings is not None and getattr(settings, "normalize_container", False):
                result = normalize_container(path)
                self._zip_actions.append(ScrubAction(
                    probe_id="container.zip_entry_metadata",
                    action=Action.REPLACED,
                    part=None,
                    detail=(
                        f"normalized {len(result.entries)} entries, "
                        f"dropped {len(result.dropped)}, renamed {len(result.renamed)}"
                    ),
                    locator_value="(zip central directory)",
                ))
            elif restore_entry_metadata(path, self._source_zip_infos):
                self._zip_actions.append(ScrubAction(
                    probe_id="container.zip_entry_metadata",
                    action=Action.REPLACED,
                    part=None,
                    detail="restored the input package's per-entry ZIP metadata",
                    locator_value="(zip central directory)",
                ))
        except (OSError, MemoryError):
            raise
        except Exception as exc:
            self._append_warning(
                "FINALIZE_CONTAINER_FAILED",
                "Post-save container finalization encountered an error.",
                str(exc),
            )

    def refinalize_container(self, path: str) -> None:
        """Re-run the restore-or-normalize finalization ``save()`` already
        performed, against ``path`` instead of whatever path was last saved
        to (F3, docs/design/metadata_inventory_v2.md; ADR 0002).

        Needed when something writes to the output file *after*
        ``save()`` -- today, ``pipeline.py``'s post-save accept-revisions
        rewrite, which uses stdlib ``zipfile.writestr()`` with the
        *previous* run's ``ZipInfo`` objects for every entry it does not
        itself change. ``ZipFile._open_to_write`` substitutes
        ``0o600 << 16`` for a zero ``external_attr`` on the way in -- the
        same stdlib quirk ``_finalize_container`` already works around once
        below -- so a package ``normalize_container`` already canonicalized
        comes back with that field un-canonicalized, and any XML part the
        rewrite itself re-serialized (through ``lxml``'s own declaration,
        not this codebase's Word-form one) reverts its declaration too.
        Re-running the same finalizer repairs both, using the settings and
        source ZIP metadata already resolved for the original ``save()``.
        """
        self._finalize_container(path)

    def _rewrite_docx_zip(self, path: str, settings: MetadataCleaningSettings):
        """Raw ZIP/XML post-processing pass, extracted to
        marcut/docx_pkg/zip_postprocess.py (docx_io package split, Slice 3
        -- see docs/design/docx_io_package_split.md). Kept as a DocxMap
        method (rather than removed outright) so existing call sites --
        including tests that call it unbound via
        ``DocxMap._rewrite_docx_zip(None, path, settings)`` -- keep working
        unchanged; it does not use ``self``.
        """
        # ``self`` is None when called unbound (see the docstring above), so
        # the action list is fetched defensively rather than attribute-accessed.
        actions = getattr(self, "_zip_actions", None)
        _rewrite_docx_zip_impl(
            path,
            settings,
            actions=actions,
            # The stream phase's warnings land on the document's own warning
            # list, the same one the hardener writes to, so they reach the
            # report instead of dying in a ``ScrubContext``.
            warnings=getattr(self, "warnings", None),
            # Marcut's own redaction revisions must survive
            # ``anonymize_revision_authors`` with their author intact: they
            # are what distinguishes a redaction from the document author's
            # own edits in Word's review pane.
            preserve_authors=(getattr(self, "author_name", None) or "Marcut",),
        )

    def _iter_part_elements(self) -> Iterable[Any]:
        """Extracted to marcut/docx_pkg/scan.py (docx_io package split,
        Slice 4 -- see docs/design/docx_io_package_split.md), owned by
        `DocumentIndex`. Kept as a thin delegating `DocxMap` method for
        backward compatibility (the hardening/revision-writing code now in
        `hardening.py`/`revision_writer.py` calls `DocumentIndex`'s method
        directly, injected at construction time -- see `__init__` above).
        """
        return self._index._iter_part_elements()

    def _iter_part_elements_with_parts(self) -> Iterable[Tuple[Any, Any]]:
        """See `_iter_part_elements` above -- same delegation rationale."""
        return self._index._iter_part_elements_with_parts()

    def _comment_visibility_map(self) -> Dict[str, str]:
        """Extracted to marcut/docx_pkg/hardening.py (docx_io package
        split, Slice 5 -- see docs/design/docx_io_package_split.md), owned
        by `MetadataHardener`. Kept as a thin delegating `DocxMap` method
        since it is called directly in tests
        (tests/test_docx_io_characterization.py::TestCommentVisibilityMap).
        """
        return self._hardening._comment_visibility_map()

    def harden_document(
        self,
        scrub_all_images: bool = False,
        settings: Optional[MetadataCleaningSettings] = None,
    ):
        """Extracted to marcut/docx_pkg/hardening.py (docx_io package
        split, Slice 5 -- see docs/design/docx_io_package_split.md), owned
        by `MetadataHardener`. Kept as a thin delegating `DocxMap` method
        so the public surface is unchanged."""
        return self._hardening.harden_document(scrub_all_images, settings)

    def scrub_metadata(self, settings: Optional[MetadataCleaningSettings] = None):
        """Extracted to marcut/docx_pkg/hardening.py (docx_io package
        split, Slice 5 -- see docs/design/docx_io_package_split.md), owned
        by `MetadataHardener`. Kept as a thin delegating `DocxMap` method;
        `_metadata_settings` is copied back onto `self` after delegating so
        the `_metadata_settings` -> `save()` order-dependency contract
        (docs/design/docx_io_package_split.md §3.2 item 5) is preserved
        exactly -- `hasattr(dm, "_metadata_settings")` is False until this
        method has actually run, same as pre-split.
        """
        self._hardening.scrub_metadata(settings)
        self._metadata_settings = self._hardening._metadata_settings

    def apply_replacements(self, spans: List[Dict[str, Any]], track_changes: bool = True):
        """Extracted to marcut/docx_pkg/revision_writer.py (docx_io
        package split, Slice 5 -- see
        docs/design/docx_io_package_split.md), owned by `RevisionWriter`.
        Kept as a thin delegating `DocxMap` method so the public surface is
        unchanged."""
        return self._revisions.apply_replacements(spans, track_changes)
