"""chartEx label coverage (metadata coverage gap D).

The 2014 chartex schema (``cx:``) carries authored text in more places
than the category dimension P6-F3 covered. The decision table lives in
``docs/design/metadata_inventory_v2.md`` ("Coverage gap D"); this module
pins each row of it against the kitchen-sink v2 fixture's chartEx part.
"""

from __future__ import annotations

import shutil
import zipfile

import pytest
from lxml import etree

from marcut.docx_pkg.opc.validate import validate_package
from marcut.docx_pkg.probes.charts_diagrams import (
    clean_chart_labels,
    is_label_text,
    label_attributes,
)
from marcut.docx_pkg.settings import MetadataCleaningSettings
from marcut.docx_pkg.zip_postprocess import rewrite_docx_zip
from marcut.docx_pkg.xml_utils import _safe_fromstring

from tests.docx_io_golden import fixtures as fx

CX = fx.CX_NS
A = fx.A_NS
PART = "word/charts/chartEx1.xml"


def _entry(path: str, name: str) -> bytes:
    with zipfile.ZipFile(path) as zf:
        return zf.read(name)


@pytest.fixture()
def fixture_docx(tmp_path) -> str:
    path = str(tmp_path / "kitchen_sink_v2.docx")
    fx.build_kitchen_sink_v2_docx(path)
    return path


def _scrubbed(path: str, **overrides) -> bytes:
    settings = MetadataCleaningSettings.from_preset("none")
    for key, value in overrides.items():
        setattr(settings, key, value)
    rewrite_docx_zip(path, settings)
    return _entry(path, PART)


class TestFixture:
    def test_the_fixture_carries_every_shape(self, fixture_docx):
        part = _entry(fixture_docx, PART).decode()
        for value in fx.V2_D_VALUES.values():
            assert value in part, value


class TestDecisionTable:
    """One assertion per row: what ``clean_chart_labels`` blanks, and what
    it leaves alone."""

    def test_authored_text_is_blanked(self, fixture_docx):
        part = _scrubbed(fixture_docx, clean_chart_labels=True).decode()
        for key in (
            "chartex_level_name", "chartex_value_level_name", "chartex_title",
            "chartex_series_name", "chartex_data_label", "chartex_axis_title",
            "chartex_print_header",
        ):
            assert fx.V2_D_VALUES[key] not in part, key
        assert "London" not in part and "New York" not in part

    def test_data_ids_and_formatting_survive(self, fixture_docx):
        part = _scrubbed(fixture_docx, clean_chart_labels=True).decode()
        # Plotted numbers (numDim points) and number formats are data/format.
        assert ">41<" in part and ">17<" in part
        assert 'formatCode="#,##0"' in part
        # The series id and the formula belong to clean_chart_caches, off
        # here: both stay.
        assert fx.V2_D_VALUES["chartex_series_id"] in part
        assert fx.V2_P6_VALUES["chartex_formula"] in part
        assert "<cx:legend" in part and "<cx:txPr>" in part

    def test_setting_off_changes_nothing(self, fixture_docx):
        before = _entry(fixture_docx, PART)
        after = _scrubbed(fixture_docx, clean_chart_labels=False)
        assert after == before

    def test_the_output_is_a_valid_package_and_idempotent(self, fixture_docx):
        first = _scrubbed(fixture_docx, clean_chart_labels=True)
        assert not validate_package(fixture_docx).errors
        second = _scrubbed(fixture_docx, clean_chart_labels=True)
        assert second == first


class TestClassifier:
    def _root(self, xml: str):
        return _safe_fromstring(
            f'<cx:chartSpace xmlns:cx="{CX}" xmlns:a="{A}">{xml}</cx:chartSpace>'.encode()
        )

    def test_a_point_under_a_string_dimension_is_a_label(self):
        root = self._root('<cx:chartData><cx:data><cx:strDim><cx:lvl><cx:pt>x</cx:pt></cx:lvl></cx:strDim></cx:data></cx:chartData>')
        assert is_label_text(root.find(f".//{{{CX}}}pt"))

    def test_a_point_under_a_numeric_dimension_is_data(self):
        root = self._root('<cx:chartData><cx:data><cx:numDim><cx:lvl><cx:pt>4</cx:pt></cx:lvl></cx:numDim></cx:data></cx:chartData>')
        assert not is_label_text(root.find(f".//{{{CX}}}pt"))

    def test_a_point_with_no_dimension_is_left_alone(self):
        root = self._root('<cx:pt>?</cx:pt>')
        assert not is_label_text(root.find(f".//{{{CX}}}pt"))

    def test_txdata_v_under_tx_is_a_label(self):
        root = self._root('<cx:chart><cx:title><cx:tx><cx:txData><cx:v>T</cx:v></cx:txData></cx:tx></cx:title></cx:chart>')
        assert is_label_text(root.find(f".//{{{CX}}}v"))

    def test_rich_text_run_is_a_label(self):
        root = self._root('<cx:chart><cx:title><cx:tx><cx:rich><a:p><a:r><a:t>T</a:t></a:r></a:p></cx:rich></cx:tx></cx:title></cx:chart>')
        assert is_label_text(root.find(f".//{{{A}}}t"))

    def test_print_header_text_is_a_label_only_inside_headerfooter(self):
        inside = self._root('<cx:printSettings><cx:headerFooter><cx:oddHeader>H</cx:oddHeader></cx:headerFooter></cx:printSettings>')
        assert is_label_text(inside.find(f".//{{{CX}}}oddHeader"))
        stray = self._root('<cx:oddHeader>H</cx:oddHeader>')
        assert not is_label_text(stray.find(f".//{{{CX}}}oddHeader"))

    def test_level_name_is_a_label_attribute_in_either_dimension(self):
        root = self._root(
            '<cx:chartData><cx:data>'
            '<cx:strDim><cx:lvl cx:name="Office"><cx:pt>x</cx:pt></cx:lvl></cx:strDim>'
            '<cx:numDim><cx:lvl cx:name="Count"><cx:pt>1</cx:pt></cx:lvl></cx:numDim>'
            '</cx:data></cx:chartData>'
        )
        levels = root.findall(f".//{{{CX}}}lvl")
        assert [label_attributes(level) for level in levels] == [("name",), ("name",)]
        assert clean_chart_labels(root)
        assert [level.get(f"{{{CX}}}name") for level in levels] == ["", ""]
        assert root.find(f".//{{{CX}}}numDim//{{{CX}}}pt").text == "1"

    def test_an_unprefixed_level_name_as_word_writes_it_is_blanked(self):
        """Word writes chartEx attributes unqualified; the fixture's `cx:`
        prefix is the other spelling. Both must blank."""
        root = self._root('<cx:chartData><cx:data><cx:strDim><cx:lvl name="Office" ptCount="1"><cx:pt idx="0">x</cx:pt></cx:lvl></cx:strDim></cx:data></cx:chartData>')
        assert clean_chart_labels(root)
        level = root.find(f".//{{{CX}}}lvl")
        assert level.get("name") == "" and level.get("ptCount") == "1"
        assert root.find(f".//{{{CX}}}pt").text == ""

    def test_the_classic_chart_print_header_is_covered_too(self):
        c = "http://schemas.openxmlformats.org/drawingml/2006/chart"
        root = _safe_fromstring(
            f'<c:chartSpace xmlns:c="{c}"><c:printSettings><c:headerFooter>'
            '<c:oddFooter>Prepared by Priya</c:oddFooter></c:headerFooter></c:printSettings></c:chartSpace>'.encode()
        )
        assert clean_chart_labels(root)
        assert root.find(f".//{{{c}}}oddFooter").text == ""


class TestSeriesIdRenumbering:
    def test_clean_chart_caches_renumbers_the_series_id_deterministically(self, fixture_docx, tmp_path):
        part = _scrubbed(fixture_docx, clean_chart_caches=True).decode()
        assert fx.V2_D_VALUES["chartex_series_id"] not in part
        root = _safe_fromstring(part.encode())
        new_id = root.find(f".//{{{CX}}}series").get("uniqueId")
        assert new_id == "{00000000-0000-0000-0000-000000000001}"
        # Deterministic: a fresh fixture scrubbed the same way agrees.
        other = str(tmp_path / "again.docx")
        fx.build_kitchen_sink_v2_docx(other)
        again = _safe_fromstring(_scrubbed(other, clean_chart_caches=True))
        assert again.find(f".//{{{CX}}}series").get("uniqueId") == new_id
        # Idempotent: a second pass changes nothing.
        assert _scrubbed(fixture_docx, clean_chart_caches=True).decode() == part


class TestChartExProbeCorrelation:
    def test_the_series_id_is_a_correlation_id(self, fixture_docx):
        from marcut.docx_pkg.inventory import build_inventory

        inventory = build_inventory(fixture_docx, None, MetadataCleaningSettings(), mode="inspect")
        ids = [c for c in inventory.correlation_ids if c.kind == "chartex_series_id"]
        assert [c.value for c in ids] == [fx.V2_D_VALUES["chartex_series_id"]]
        observation = next(o for o in inventory.observations if o.probe_id == "charts.chartex")
        assert "1 chartEx series id(s)" in observation.evidence

    def test_a_scrub_observation_pairs_the_original_and_the_replacement(self, fixture_docx, tmp_path):
        """Scrub mode (F9): the observation carries the original id in
        ``before`` and the sequential one in ``after``."""
        from marcut.docx_pkg.inventory import build_inventory

        settings = MetadataCleaningSettings.from_preset("none")
        settings.clean_chart_caches = True
        output = str(tmp_path / "scrubbed.docx")
        shutil.copy(fixture_docx, output)
        actions = rewrite_docx_zip(output, settings)
        inventory = build_inventory(fixture_docx, output, settings, mode="scrub", actions=actions)
        observation = next(o for o in inventory.observations if o.probe_id == "charts.chartex")
        assert observation.before["series_ids"] == [fx.V2_D_VALUES["chartex_series_id"]]
        assert observation.after["series_ids"] == ["{00000000-0000-0000-0000-000000000001}"]
        # The surface still exists after the scrub with a changed value (the
        # renumbered id), so the observation reads REPLACED even though the
        # same pass also removed the formula: the inventory derives the
        # action from before/after, and a recorded REMOVED only wins when
        # the surface is gone.
        assert observation.action.value == "replaced"
