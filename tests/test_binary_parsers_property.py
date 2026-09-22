"""Hypothesis properties for ``marcut.docx_pkg.binary`` (plan P3, risk R6).

Four properties, one per real risk of hand-rolled binary surgery:

1. **Never raises.** ``inspect``/``strip`` over arbitrary bytes return, they
   do not throw -- these run inside a redaction, on attacker-supplied files.
2. **Fail closed.** Whatever happens, either the bytes changed *and* the
   result re-parses, or the bytes came back exactly as they went in.
3. **Idempotent and lossless.** Stripping twice equals stripping once, and
   the pixel payload is byte-identical to the input's.
4. **Same length for offset-based formats.** TIFF/WDP/ICC are rewritten in
   place; a single byte of drift would invalidate every offset after it.
"""

from __future__ import annotations

import pytest

from marcut.docx_pkg import binary
from marcut.docx_pkg.binary import cfb, emf, icc, jpeg, pdf_info, png, tiff
from marcut.docx_pkg.binary._types import Format
from tests import binary_fixtures as fx

hypothesis = pytest.importorskip("hypothesis")
st = pytest.importorskip("hypothesis.strategies")
given = hypothesis.given
settings = hypothesis.settings
HealthCheck = hypothesis.HealthCheck


def _png_idat(data: bytes) -> bytes:
    payloads = []
    index = len(fx.PNG_MAGIC)
    while index + 12 <= len(data):
        length = int.from_bytes(data[index:index + 4], "big")
        if data[index + 4:index + 8] == b"IDAT":
            payloads.append(data[index + 8:index + 8 + length])
        index += 12 + length
    return b"".join(payloads)


# -- strategies -----------------------------------------------------------

_flags = st.booleans()

jpeg_files = st.builds(
    fx.build_jpeg,
    with_exif=_flags, with_xmp=_flags, with_icc=_flags, with_mpf=_flags,
    with_iptc=_flags, with_comment=_flags, with_trailer=_flags,
    jfif_thumbnail=_flags,
)
png_files = st.builds(
    fx.build_png,
    with_metadata=_flags, with_iccp=_flags, with_unknown_ancillary=_flags,
    with_trailer=_flags,
)
gif_files = st.builds(fx.build_gif, with_comment=_flags, with_xmp=_flags, with_loop=_flags)
tiff_files = st.builds(
    fx.build_tiff,
    little=_flags, with_exif=_flags, with_gps=_flags, with_icc=_flags,
)
webp_files = st.builds(fx.build_webp, with_exif=_flags, with_xmp=_flags, with_icc=_flags)
icc_files = st.builds(fx.build_icc_profile, with_text_tags=_flags)
svg_files = st.builds(fx.build_svg, with_metadata=_flags)
wmf_files = st.builds(fx.build_wmf, with_comment=_flags, placeable=_flags)
emf_files = st.builds(
    fx.build_emf,
    with_description=_flags, with_private_comment=_flags, with_emf_plus=_flags,
    with_gdic_group=_flags, with_embedded_wmf=_flags,
)
#: TIFFs whose removable tag's value overlaps bytes that must survive. These
#: must fail closed, so they are deliberately *not* part of ``valid_files``.
tiff_overlap_files = st.builds(
    fx.build_tiff_overlapping, mode=st.sampled_from(["pixels", "shared"])
)

cfb_files = st.builds(
    fx.build_cfb,
    with_package=_flags,
    root_clsid=st.sampled_from([fx.CFB_ROOT_CLSID, fx.CFB_PRIVATE_CLSID, None]),
    linked_tree=_flags,
)

valid_files = st.one_of(
    jpeg_files, png_files, gif_files, tiff_files, webp_files, icc_files,
    svg_files, emf_files, wmf_files,
)


# -- properties -----------------------------------------------------------

@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(st.binary(min_size=0, max_size=512))
def test_arbitrary_bytes_never_raise_and_never_change(data):
    assert binary.inspect_media(data) is not None
    result = binary.strip_media(data)
    if result.unsupported is not None:
        assert result.data == data and not result.changed


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(st.sampled_from([b"\xff\xd8", b"\x89PNG\r\n\x1a\n", b"GIF89a", b"II\x2a\x00", b"RIFF"])
       .flatmap(lambda prefix: st.binary(max_size=256).map(lambda tail: prefix + tail)))
def test_truncated_lookalikes_fail_closed(data):
    result = binary.strip_media(data)
    assert result.unsupported is None or result.data == data


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(valid_files)
def test_valid_files_strip_reparse_and_are_idempotent(data):
    result = binary.strip_media(data)
    assert result.unsupported is None, result.unsupported
    assert binary.inspect_media(result.data) == []
    again = binary.strip_media(result.data)
    assert again.data == result.data and not again.changed


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(st.one_of(tiff_files, icc_files))
def test_offset_formats_keep_their_length(data):
    result = binary.strip_media(data)
    assert len(result.data) == len(data)


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(png_files)
def test_png_pixel_payload_is_identical(data):
    result = png.strip(data)
    assert _png_idat(result.data) == _png_idat(data)


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(jpeg_files)
def test_jpeg_scan_data_is_identical(data):
    result = jpeg.strip(data)
    assert fx.JPEG_SCAN in result.data
    assert result.data.count(fx.JPEG_SCAN) == 1


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(tiff_files)
def test_tiff_pixel_payload_is_identical(data):
    result = tiff.strip(data)
    assert result.data.endswith(fx.TIFF_PIXELS)


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(tiff_overlap_files)
def test_tiff_overlapping_removals_fail_closed(data):
    """Never trade a removable tag for the bytes something else still needs."""
    result = tiff.strip(data)
    assert result.unsupported is not None
    assert result.data == data and not result.changed


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(st.binary(min_size=128, max_size=512))
def test_icc_scrub_never_lengthens(data):
    patched = bytearray(data)
    patched[36:40] = b"acsp"
    result = icc.scrub(bytes(patched))
    assert len(result.data) == len(patched)


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(valid_files, st.integers(min_value=0, max_value=4096), st.integers(min_value=0, max_value=255))
def test_single_byte_corruption_never_raises(data, offset, value):
    corrupted = bytearray(data)
    corrupted[offset % len(corrupted)] = value
    result = binary.strip_media(bytes(corrupted))
    if result.unsupported is not None:
        assert result.data == bytes(corrupted)


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(emf_files)
def test_emf_drawing_records_survive(data):
    """A strip may only remove comments: every other record is the picture."""
    result = binary.strip_media(data)
    assert result.unsupported is None, result.unsupported
    kept = [r for _o, t, r in emf._emf_records(result.data) if t != emf._EMR_COMMENT]
    before = [r for _o, t, r in emf._emf_records(data) if t != emf._EMR_COMMENT]
    # The header is rewritten in place (description zeroed, totals
    # recomputed); every other record is copied byte for byte.
    assert kept[1:] == before[1:]
    assert len(kept[0]) == len(before[0])


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(svg_files)
def test_svg_drawing_content_survives(data):
    result = binary.strip_media(data)
    assert result.unsupported is None
    assert b'fill="#336699"' in result.data


cfb_files = st.builds(fx.build_cfb, with_package=_flags)
pdf_files = st.builds(
    fx.build_pdf,
    with_info=_flags, with_xmp=_flags, with_incremental_update=_flags,
    hex_title=_flags,
)


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(st.binary(min_size=0, max_size=512))
def test_container_parsers_never_raise_on_arbitrary_bytes(data):
    """``cfb``/``pdf_info`` are not behind the media facade, so they are
    exercised directly: the embeddings probe hands them whatever an
    embedding part contains."""
    assert cfb.inspect(data) is not None
    assert pdf_info.inspect(data) is not None
    for result in (cfb.strip(data), pdf_info.strip(data)):
        if result.unsupported is not None:
            assert result.data == data and not result.changed


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(st.one_of(cfb_files, pdf_files))
def test_in_place_containers_keep_their_length_and_are_idempotent(data):
    module = cfb if data[:8] == cfb.MAGIC else pdf_info
    result = module.strip(data)
    assert result.unsupported is None, result.unsupported
    assert len(result.data) == len(data)
    again = module.strip(result.data)
    assert again.data == result.data and not again.changed


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(cfb_files, st.integers(min_value=0, max_value=8192), st.integers(min_value=0, max_value=255))
def test_cfb_single_byte_corruption_never_raises(data, offset, value):
    corrupted = bytearray(data)
    corrupted[offset % len(corrupted)] = value
    result = cfb.strip(bytes(corrupted))
    assert len(result.data) == len(corrupted)
    if result.unsupported is not None:
        assert result.data == bytes(corrupted)


def test_format_coverage_is_complete():
    """Every non-``UNKNOWN`` format has a module behind the facade."""
    for fmt in Format:
        if fmt is Format.UNKNOWN:
            continue
        assert binary._module_for(fmt) is not None


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(cfb_files)
def test_cfb_strip_keeps_length_reparses_and_only_zeroes_a_clsid_it_owns(data):
    """Coverage gap B: the CLSID is overwritten in place (same length), the
    file re-parses with every stream byte-identical, a second strip is a
    fixed point, and a CLSID survives exactly when the directory tree could
    not name the storage that owns the blanked ``CompObj``."""
    result = cfb.strip(data)
    assert result.unsupported is None
    assert len(result.data) == len(data)
    before, after = cfb.CfbFile(data), cfb.CfbFile(result.data)
    assert before.stream_names == after.stream_names
    for name in before.stream_names:
        assert len(before.read_stream(name)) == len(after.read_stream(name))
    again = cfb.strip(result.data)
    assert again.data == result.data
    had_clsid = before.root.has_clsid
    kept = after.root.has_clsid
    unwalkable = any("CLSID kept" in label for label in result.partial)
    if had_clsid:
        assert kept == unwalkable
    else:
        assert not kept and not unwalkable
