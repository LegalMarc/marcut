"""Per-format behaviour of ``marcut.docx_pkg.binary`` (plan P3).

Each format gets the same four questions: does ``inspect`` find every item
the fixture injected, does ``strip`` remove exactly those, is the pixel (or
profile) payload identical afterwards, and does a second ``inspect`` find
nothing left to strip. Malformed inputs must come back byte-for-byte
unchanged with a reason -- that is the fail-closed contract of
``docs/adr/0003-fail-closed-binary-parsers.md``.
"""

from __future__ import annotations

import struct
import time
import zlib

import pytest

from marcut.docx_pkg import binary
from marcut.docx_pkg.binary import cfb, emf, gif, icc, jpeg, pdf_info, png, svg, tiff, webp
from marcut.docx_pkg.binary._reader import BoundedReader
from marcut.docx_pkg.binary._types import BinaryParseError, Format, text_excerpt
from tests import binary_fixtures as fx


def _labels(observations) -> str:
    return " | ".join(o.label for o in observations)


def _png_chunks(data: bytes):
    chunks = {}
    index = len(fx.PNG_MAGIC)
    while index + 12 <= len(data):
        length = int.from_bytes(data[index:index + 4], "big")
        chunk_type = data[index + 4:index + 8]
        chunks.setdefault(chunk_type, []).append(data[index + 8:index + 8 + length])
        index += 12 + length
    return chunks


class TestBoundedReader:
    def test_every_short_read_raises(self):
        reader = BoundedReader(b"\x01\x02")
        with pytest.raises(BinaryParseError):
            reader.u32be()

    def test_seek_outside_the_buffer_raises(self):
        reader = BoundedReader(b"abc")
        with pytest.raises(BinaryParseError):
            reader.seek(99)


class TestSniff:
    @pytest.mark.parametrize("builder,expected", [
        (fx.build_jpeg, Format.JPEG),
        (fx.build_png, Format.PNG),
        (fx.build_gif, Format.GIF),
        (fx.build_tiff, Format.TIFF),
        (fx.build_wdp, Format.WDP),
        (fx.build_webp, Format.WEBP),
        (fx.build_icc_profile, Format.ICC),
        (fx.build_svg, Format.SVG),
        (fx.build_emf, Format.EMF),
        (fx.build_wmf, Format.WMF),
    ])
    def test_sniffed_by_magic_bytes(self, builder, expected):
        assert binary.sniff(builder()) is expected

    def test_unknown_bytes(self):
        assert binary.sniff(b"not an image at all") is Format.UNKNOWN
        assert binary.strip_media(b"nope").unsupported

    def test_soi_alone_is_not_a_jpeg(self):
        """``FF D8`` is two bytes; a real JPEG follows it with a marker.

        Sniffing on ``SOI`` alone claimed every file whose first two bytes
        happened to match, which then surfaced as "a damaged image we could
        not parse" instead of "a format we do not handle".
        """
        assert binary.sniff(b"\xff\xd8" + b"hello, not a jpeg") is Format.UNKNOWN
        assert binary.sniff(b"\xff\xd8\xff\xe0" + b"\x00" * 8) is Format.JPEG

    def test_a_truncated_real_jpeg_is_still_recognized(self):
        """Truncation must stay "damaged JPEG", not become "unknown"."""
        assert binary.sniff(fx.build_jpeg()[:40]) is Format.JPEG


class TestJpeg:
    def test_inspect_finds_every_injected_segment(self):
        found = _labels(jpeg.inspect(fx.build_jpeg()))
        for expected in (
            "APP1 Exif", "APP1 XMP", "APP2 segment", "APP13 segment",
            "APP12 segment", "APP5 segment", "APP15 segment", "COM segment",
            "JFIF embedded thumbnail", "trailing bytes after EOI",
        ):
            assert expected in found, f"{expected!r} missing from {found}"

    def test_gps_is_reported_critical(self):
        gps = [o for o in jpeg.inspect(fx.build_jpeg()) if o.kind == "gps"]
        assert gps and gps[0].severity.value == "critical"

    def test_strip_removes_them_and_keeps_scan_bytes(self):
        original = fx.build_jpeg()
        result = jpeg.strip(original)
        assert result.changed and result.unsupported is None
        assert fx.JPEG_SCAN in result.data, "entropy-coded scan must be copied verbatim"
        assert fx.JPEG_COMMENT not in result.data
        assert fx.JPEG_TRAILER not in result.data
        assert b"Exif\x00\x00" not in result.data
        assert b"Adobe\x00" in result.data, "APP14 is kept"
        assert result.data.startswith(b"\xff\xd8") and result.data.endswith(b"\xff\xd9")

    def test_jfif_thumbnail_is_trimmed_not_dropped(self):
        result = jpeg.strip(fx.build_jpeg())
        assert b"JFIF\x00" in result.data
        start = result.data.index(b"JFIF\x00")
        assert result.data[start + 12:start + 14] == b"\x00\x00", "thumbnail dimensions zeroed"

    def test_icc_profile_is_kept_but_scrubbed(self):
        result = jpeg.strip(fx.build_jpeg())
        assert b"ICC_PROFILE\x00" in result.data
        assert fx.ICC_DESC not in result.data

    def test_second_inspect_finds_nothing(self):
        assert jpeg.inspect(jpeg.strip(fx.build_jpeg()).data) == []

    @pytest.mark.parametrize("data", [
        b"\xff\xd8\xff\xe1\x00",              # truncated segment length
        b"\xff\xd8\xff\xe1\xff\xff" + b"x",   # length runs past the end
        b"\xff\xd8",                          # no EOI
    ])
    def test_malformed_is_unsupported_and_unchanged(self, data):
        result = binary.strip_media(data, Format.JPEG)
        assert result.unsupported and result.data == data and not result.changed


class TestPng:
    def test_inspect_finds_every_private_chunk(self):
        found = _labels(png.inspect(fx.build_png(with_trailer=True)))
        for chunk_type in fx.PNG_DROPPED_FIXTURE_CHUNKS:
            assert chunk_type.decode() in found
        assert "trailing bytes after IEND" in found

    def test_strip_keeps_pixels_and_drops_metadata(self):
        original = fx.build_png(with_trailer=True)
        result = png.strip(original)
        assert result.changed and result.unsupported is None
        before, after = _png_chunks(original), _png_chunks(result.data)
        assert before[b"IDAT"] == after[b"IDAT"], "pixel payload must be identical"
        assert before[b"IHDR"] == after[b"IHDR"]
        for chunk_type in fx.PNG_DROPPED_FIXTURE_CHUNKS:
            assert chunk_type not in after
        assert fx.PNG_TEXT not in result.data
        assert result.data.endswith(b"IEND\xae\x42\x60\x82")

    def test_iccp_is_recompressed_and_scrubbed(self):
        result = png.strip(fx.build_png())
        profile_chunk = _png_chunks(result.data)[b"iCCP"][0]
        separator = profile_chunk.index(b"\x00")
        profile = zlib.decompress(profile_chunk[separator + 2:])
        assert fx.ICC_DESC not in profile
        assert icc.inspect(profile) == []

    def test_unknown_ancillary_chunk_is_dropped(self):
        result = png.strip(fx.build_png(with_unknown_ancillary=True))
        assert b"zzZz" not in result.data
        assert any("zzZz" in name for name in result.removed)

    def test_unknown_critical_chunk_is_unsupported(self):
        original = fx.build_png(with_unknown_critical=True)
        result = png.strip(original)
        assert result.unsupported and "ZZZZ" in result.unsupported
        assert result.data == original

    def test_bad_crc_is_unsupported(self):
        original = bytearray(fx.build_png())
        original[-1] ^= 0xFF
        result = png.strip(bytes(original))
        assert result.unsupported and result.data == bytes(original)

    def test_second_inspect_finds_nothing(self):
        assert png.inspect(png.strip(fx.build_png()).data) == []


class TestTextExcerpt:
    """One excerpt helper, shared by every format that reports a value."""

    def test_non_printable_bytes_become_spaces(self):
        assert text_excerpt(b"Jane\x00Doe\x01\x02") == "Jane Doe"

    def test_whitespace_collapses(self):
        assert text_excerpt(b"a  \t\n  b") == "a b"

    def test_an_empty_or_blank_payload_is_none(self):
        assert text_excerpt(b"") is None
        assert text_excerpt(b"\x00\x00\x00") is None

    def test_the_excerpt_is_bounded(self):
        assert len(text_excerpt(b"x" * 10_000, limit=40)) == 40

    def test_only_a_bounded_window_is_examined(self):
        """A megabyte comment must not cost a megabyte of decoding."""
        payload = b"a" * 40 + b"z" * 1_000_000
        assert text_excerpt(payload, limit=10) == "a" * 10

    @pytest.mark.parametrize("builder, needle", [
        (fx.build_png, "Jane"),
        (fx.build_jpeg, "Jane"),
        (fx.build_gif, "Jane"),
    ])
    def test_every_format_still_reports_a_readable_value(self, builder, needle):
        values = [o.value for o in binary.inspect_media(builder()) if o.value]
        assert any(needle in value for value in values), values


class TestPrematureEoi:
    """The image ends at the first ``EOI``; the rest is a reported trailer.

    A marker-free gap between two ``EOI`` markers is undecidable: a scan cut
    short by a planted ``FF D9`` and a payload appended after the real one
    have the same shape. Extending the scan to the last ``EOI`` shipped
    whatever sat in between, so the first one wins and the remainder is
    dropped -- which costs no pixels, because a decoder stops there anyway.
    """

    @staticmethod
    def _seg(marker: int, payload: bytes) -> bytes:
        return b"\xff" + bytes([marker]) + (len(payload) + 2).to_bytes(2, "big") + payload

    def _jpeg_with_scan(self, scan: bytes, trailer: bytes = b"") -> bytes:
        return (
            b"\xff\xd8"
            + self._seg(0xE1, b"Exif\x00\x00" + b"\x00" * 12)
            + self._seg(0xDB, b"\x00" + b"\x10" * 64)
            + self._seg(0xC0, b"\x08\x00\x08\x00\x08\x01\x01\x11\x00")
            + self._seg(0xDA, b"\x01\x01\x00\x00\x3f\x00")
            + scan
            + b"\xff\xd9"
            + trailer
        )

    def test_a_fake_eoi_ends_the_image_and_the_rest_is_reported(self):
        """Bytes after the planted EOI are dropped, and never silently."""
        scan = b"\x11\x22" + b"\xff\xd9" + b"\x33\x44\x55\x66"
        original = self._jpeg_with_scan(scan)
        result = jpeg.strip(original)

        assert result.unsupported is None
        assert b"\x33\x44\x55\x66" not in result.data
        assert result.data.endswith(b"\xff\xd9")
        trailer = [entry for entry in result.removed if "trailing bytes" in entry]
        assert len(trailer) == 1
        assert "may have been cut short" in trailer[0]

    def test_a_trailer_hiding_behind_a_fake_eoi_is_dropped(self):
        """The leak N1 named: a secret after a planted EOI rode through.

        The gap between the two ``EOI`` markers is marker-free, so it is
        indistinguishable from a cut-short scan -- and exactly that is why
        it must not be shipped.
        """
        original = self._jpeg_with_scan(b"\x11\x22") + b"\x00jane@example.com\xff\xd9"
        result = jpeg.strip(original)

        assert b"jane@example.com" not in result.data
        trailer = [entry for entry in result.removed if "trailing bytes" in entry]
        assert len(trailer) == 1
        assert "may have been cut short" in trailer[0]
        observed = [o for o in jpeg.inspect(original) if o.kind == "trailer"]
        assert len(observed) == 1 and observed[0].length == len(b"\x00jane@example.com\xff\xd9")

    def test_an_appended_image_behind_one_junk_byte_is_dropped(self):
        """An SOI in the gap is a marker: appended content beyond doubt."""
        appended = (
            b"\xff\xd8" + self._seg(0xE1, b"Exif\x00\x00SECRETSECOND")
            + self._seg(0xDA, b"\x01\x01\x00\x00\x3f\x00") + b"\x55" * 10 + b"\xff\xd9"
        )
        original = self._jpeg_with_scan(b"\x11\x22\x33", trailer=b"\x00" + appended)
        result = jpeg.strip(original)

        assert b"SECRETSECOND" not in result.data
        trailer = [entry for entry in result.removed if "trailing bytes" in entry]
        assert len(trailer) == 1 and "cut short" not in trailer[0]

    def test_an_appended_second_image_is_still_a_trailer(self):
        """A trailing JPEG carries its own metadata; it is not our scan."""
        appended = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x02\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
        original = self._jpeg_with_scan(b"\x11\x22\x33", trailer=appended)
        result = jpeg.strip(original)

        assert appended not in result.data
        trailer = [entry for entry in result.removed if "trailing bytes" in entry]
        assert len(trailer) == 1
        assert "earlier EOI" not in trailer[0]

    def test_an_ordinary_trailer_keeps_the_plain_label(self):
        result = jpeg.strip(fx.build_jpeg(with_trailer=True))
        trailer = [entry for entry in result.removed if "trailing bytes" in entry]
        assert len(trailer) == 1 and "earlier EOI" not in trailer[0]


class TestIccpRecompression:
    """An already-clean profile must come back byte-for-byte."""

    @staticmethod
    def _iccp_chunk(data: bytes) -> bytes:
        payloads = _png_chunks(data).get(b"iCCP")
        assert payloads, "no iCCP chunk"
        return payloads[0]

    def test_a_clean_profile_is_not_re_deflated(self):
        stripped = png.strip(fx.build_png()).data
        again = png.strip(stripped)

        assert not again.changed
        assert self._iccp_chunk(again.data) == self._iccp_chunk(stripped)

    def test_a_dirty_profile_is_still_rewritten(self):
        original = fx.build_png()
        result = png.strip(original)
        assert result.changed
        assert self._iccp_chunk(result.data) != self._iccp_chunk(original)


class TestPartialStrip:
    """A nested profile we cannot scrub is kept -- and said out loud."""

    def test_png_reports_an_unscrubbable_iccp_as_partial(self):
        original = fx.build_png_with_unscrubbable_icc()
        result = png.strip(original)

        assert result.unsupported is None, "the PNG itself parses fine"
        assert result.changed, "the tEXt chunk still came out"
        assert b"tEXt" not in result.data
        assert b"iCCP" in result.data, "the profile is kept, not dropped"
        assert len(result.partial) == 1
        assert "iCCP profile not scrubbed" in result.partial[0]

    def test_a_scrubbable_iccp_reports_nothing_partial(self):
        assert png.strip(fx.build_png()).partial == []

    def test_webp_reports_an_unscrubbable_iccp_as_partial(self):
        body = bytearray()
        body += fx._riff_chunk(b"VP8X", bytes([0x20]) + b"\x00" * 3 + b"\x03\x00\x00\x03\x00\x00")
        body += fx._riff_chunk(b"ICCP", fx.build_unscrubbable_icc_profile())
        body += fx._riff_chunk(b"VP8 ", b"\x00" * 16)
        original = b"RIFF" + (4 + len(body)).to_bytes(4, "little") + b"WEBP" + bytes(body)
        result = webp.strip(original)

        assert result.unsupported is None
        assert len(result.partial) == 1
        assert "ICCP profile not scrubbed" in result.partial[0]

    def test_the_facade_carries_partial_through(self):
        result = binary.strip_media(fx.build_png_with_unscrubbable_icc())
        assert result.partial and result.unsupported is None


class TestChunkCaps:
    """Pixel chunks are not metadata, and must not be counted as such."""

    @staticmethod
    def _png_with(chunk_type: bytes, count: int, payload: bytes) -> bytes:
        import struct

        out = bytearray(fx.PNG_MAGIC)
        out += fx.png_chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 3, 0, 0, 0))
        out += fx.png_chunk(b"PLTE", b"\xff\x00\x00\x00\xff\x00\x00\x00\xff")
        for _ in range(count):
            out += fx.png_chunk(chunk_type, payload)
        if chunk_type != b"IDAT":
            out += fx.png_chunk(b"IDAT", fx.png_idat_payload())
        out += fx.png_chunk(b"IEND", b"")
        return bytes(out)

    def test_a_png_with_ten_thousand_idats_still_strips(self):
        """A 20 MB PNG written in 4 KB IDATs is ordinary, not an attack."""
        original = self._png_with(b"IDAT", 10_000, fx.png_idat_payload())
        result = png.strip(original)
        assert result.unsupported is None
        assert result.data.count(b"IDAT") == 10_000

    def test_the_metadata_chunk_cap_is_still_enforced(self):
        """The cap that matters -- how many headers a file may declare."""
        original = self._png_with(b"tEXt", 5_000, b"k\x00v")
        result = png.strip(original)
        assert result.unsupported and "non-pixel PNG chunks" in result.unsupported
        assert result.data == original

    def test_a_jpeg_scan_is_not_a_metadata_segment(self):
        original = fx.build_jpeg()
        segments, _end, _recovered = jpeg._walk(original)
        assert any(segment.is_scan for segment in segments)
        assert jpeg.strip(original).unsupported is None


class TestGif:
    def test_inspect_and_strip(self):
        original = fx.build_gif()
        found = _labels(gif.inspect(original))
        assert "comment extension" in found and "XMP Data" in found
        result = gif.strip(original)
        assert result.changed and fx.GIF_COMMENT not in result.data
        assert b"NETSCAPE2.0" in result.data, "the loop block drives playback and is kept"
        assert result.data.endswith(b"\x3b")
        assert gif.inspect(result.data) == []

    def test_animexts_loop_block_is_kept(self):
        original = fx.build_gif(with_loop=False).replace(b"GIF89a", b"GIF89a", 1)
        assert gif.strip(original).unsupported is None

    def test_malformed_is_unsupported(self):
        result = gif.strip(b"GIF89a" + b"\x00" * 4)
        assert result.unsupported

    def test_bytes_after_the_trailer_are_dropped_and_reported(self):
        """The walk stops at ``0x3B``; what follows must not vanish quietly."""
        appended = b"jane@example.com"
        original = fx.build_gif() + appended
        result = gif.strip(original)

        assert appended not in result.data
        trailer = [entry for entry in result.removed if "trailing bytes" in entry]
        assert len(trailer) == 1 and f"({len(appended)} bytes)" in trailer[0]
        observed = [o for o in gif.inspect(original) if o.kind == "trailer"]
        assert len(observed) == 1 and observed[0].length == len(appended)

    def test_a_gif_without_a_trailer_reports_none(self):
        assert [o for o in gif.inspect(fx.build_gif()) if o.kind == "trailer"] == []


class TestTiff:
    @pytest.mark.parametrize("little", [True, False])
    def test_inspect_finds_the_identity_tags(self, little):
        found = _labels(tiff.inspect(fx.build_tiff(little=little)))
        for tag in (270, 271, 272, 305, 306, 315, 700, 33432, 33723, 34377, 34665, 34853):
            assert f"tag {tag} " in found, f"tag {tag} missing from {found}"

    @pytest.mark.parametrize("little", [True, False])
    def test_strip_is_same_length_and_keeps_pixels(self, little):
        original = fx.build_tiff(little=little)
        result = tiff.strip(original)
        assert result.changed and result.unsupported is None
        assert len(result.data) == len(original), "TIFF is an offset format: length is fixed"
        assert result.data.endswith(fx.TIFF_PIXELS)
        assert fx.TIFF_ARTIST not in result.data
        assert fx.TIFF_SOFTWARE not in result.data
        assert b"IPTC:Jane Doe" not in result.data
        assert tiff.inspect(result.data) == []

    def test_gps_is_critical(self):
        gps = [o for o in tiff.inspect(fx.build_tiff()) if o.kind == "gps"]
        assert gps and gps[0].severity.value == "critical"

    def test_wdp_uses_the_same_walker(self):
        original = fx.build_wdp()
        assert binary.sniff(original) is Format.WDP
        result = binary.strip_media(original)
        assert result.changed and len(result.data) == len(original)
        assert binary.inspect_media(result.data) == []

    def test_bigtiff_is_unsupported(self):
        original = b"II\x2b\x00" + b"\x00" * 32
        result = tiff.strip(original)
        assert result.unsupported and "BigTIFF" in result.unsupported
        assert result.data == original

    @pytest.mark.parametrize("mode", ["pixels", "shared"])
    def test_removed_value_overlapping_retained_data_is_unsupported(self, mode):
        """Zero-filling a removed tag must never reach bytes something keeps.

        TIFF does not forbid two entries pointing at the same offset, so a
        crafted file can aim ``Artist`` straight at the strip data (or at a
        kept entry's value). Fail closed rather than silently destroy it.
        """
        original = fx.build_tiff_overlapping(mode=mode)
        result = tiff.strip(original)
        assert result.unsupported == "tiff: removed value overlaps retained data"
        assert result.data == original and not result.changed

    def test_overlap_fixture_pixels_survive_the_facade_too(self):
        original = fx.build_tiff_overlapping(mode="pixels")
        result = binary.strip_media(original)
        assert result.data == original
        assert fx.TIFF_OVERLAP_PIXELS in result.data

    @pytest.mark.parametrize("artist_after_pixels", [True, False])
    def test_an_uncounted_strip_next_to_a_removed_tag_still_strips(
        self, artist_after_pixels
    ):
        """The verifier must not refuse the bytes the strip itself zeroed.

        With no ``StripByteCounts`` the extent runs to the next known
        structure; once ``Artist`` is removed that structure is gone, so on
        the re-parse the extent covers the zeroed value.
        """
        original = fx.build_tiff_uncounted_strip(
            artist_after_pixels=artist_after_pixels
        )
        result = tiff.strip(original)

        assert result.unsupported is None and result.changed
        assert fx.TIFF_ARTIST not in result.data
        assert fx.TIFF_UNCOUNTED_PIXELS in result.data
        assert len(result.data) == len(original)

    @pytest.mark.parametrize(
        "span, expected",
        [
            ((0, 40), [(0, 10), (15, 30), (35, 40)]),
            ((10, 15), []),
            ((12, 14), []),
            ((14, 16), [(15, 16)]),
            ((30, 35), []),
            ((36, 40), [(36, 40)]),
        ],
    )
    def test_outside_skips_the_covered_pieces(self, span, expected):
        index = tiff._merge_ranges([(10, 5), (30, 5)])
        assert list(tiff._outside(span[0], span[1], index)) == expected

    def test_post_strip_verification_rejects_moved_pixels(self, monkeypatch):
        """A strip whose own re-parse cannot find the pixels returns untouched."""
        original = fx.build_tiff(little=True)

        def _corrupt(_buffer, _data, directory, little):
            _buffer[len(_buffer) - len(fx.TIFF_PIXELS):] = b"\x00" * len(fx.TIFF_PIXELS)
            return ["TIFF tag 315 (Artist)"]

        monkeypatch.setattr(tiff, "_rewrite_directory", _corrupt)
        result = tiff.strip(original)
        assert result.unsupported and "post-strip verification failed" in result.unsupported
        assert result.data == original

    def test_a_strip_table_is_walked_in_linear_time(self):
        """Bounding every strip by scanning the offset list is quadratic.

        300k strips with no ``StripByteCounts`` took ~7s before the extents
        were bisected; a 32 MB TIFF can declare a million of them and hang
        the scrub outright.
        """
        original = fx.build_tiff_many_strips(300_000, fillers=500)
        started = time.perf_counter()
        result = tiff.strip(original)
        elapsed = time.perf_counter() - started
        assert result.changed and result.unsupported is None
        assert fx.TIFF_ARTIST not in result.data
        assert len(result.data) == len(original)
        assert elapsed < 3.0, f"strip took {elapsed:.1f}s"

    def test_more_pixel_extents_than_the_cap_is_unsupported(self, monkeypatch):
        """Past the cap the file is refused, not walked.

        The cap is checked against the declared count before the offsets are
        materialised, so a header claiming millions of strips costs nothing.
        """
        original = fx.build_tiff_many_strips(8)
        monkeypatch.setattr(tiff, "MAX_PIXEL_EXTENTS", 4)
        result = tiff.strip(original)
        assert result.unsupported == "tiff: more than 4 pixel extents"
        assert result.data == original and not result.changed

    def test_under_the_cap_the_same_file_strips(self):
        original = fx.build_tiff_many_strips(8)
        result = tiff.strip(original)
        assert result.changed and result.unsupported is None

    @pytest.mark.parametrize(
        "ranges, expected",
        [
            ([], []),
            ([(10, 5), (12, 4)], [(10, 16)]),
            ([(12, 4), (10, 5)], [(10, 16)]),
            ([(10, 5), (15, 5)], [(10, 20)]),
            ([(10, 5), (20, 5), (0, 0)], [(10, 15), (20, 25)]),
        ],
    )
    def test_merge_ranges_sorts_and_coalesces(self, ranges, expected):
        merged = tiff._merge_ranges(ranges)
        assert list(zip(merged.starts, merged.ends)) == expected

    @pytest.mark.parametrize(
        "candidate, expected",
        [
            ((0, 10), False),
            ((0, 11), True),
            ((14, 1), True),
            ((15, 5), False),
            ((20, 0), False),
            ((5, 100), True),
        ],
    )
    def test_intersects_matches_a_linear_scan(self, candidate, expected):
        index = tiff._merge_ranges([(10, 5), (30, 5)])
        assert tiff._intersects(candidate, index) is expected

    def test_out_of_range_value_offset_is_unsupported(self):
        original = bytearray(fx.build_tiff())
        original[4:8] = (0xFFFFFF00).to_bytes(4, "little")  # first IFD offset
        result = tiff.strip(bytes(original))
        assert result.unsupported and result.data == bytes(original)


class TestWebp:
    def test_inspect_and_strip(self):
        original = fx.build_webp()
        found = _labels(webp.inspect(original))
        assert "EXIF chunk" in found and "XMP chunk" in found
        result = webp.strip(original)
        assert result.changed and result.unsupported is None
        assert b"EXIF" not in result.data and fx.WEBP_XMP not in result.data
        assert b"ICCP" in result.data and fx.ICC_DESC not in result.data
        assert b"VP8 " in result.data, "image data is kept"
        assert webp.inspect(result.data) == []

    def test_riff_size_and_vp8x_flags_are_updated(self):
        result = webp.strip(fx.build_webp())
        assert int.from_bytes(result.data[4:8], "little") == len(result.data) - 8
        flags = result.data[result.data.index(b"VP8X") + 8]
        assert not flags & 0x08 and not flags & 0x04, "Exif/XMP flags cleared"
        assert flags & 0x20, "the ICC flag stays: the profile is kept"

    def test_bytes_past_the_riff_size_are_dropped_and_reported(self):
        """A rewrite copies chunks, so anything outside the container is gone."""
        appended = b"jane@example.com"
        original = fx.build_webp() + appended
        result = webp.strip(original)

        assert appended not in result.data
        trailer = [entry for entry in result.removed if "trailing bytes" in entry]
        assert len(trailer) == 1 and f"({len(appended)} bytes)" in trailer[0]
        observed = [o for o in webp.inspect(original) if o.kind == "trailer"]
        assert len(observed) == 1 and observed[0].length == len(appended)

    def test_a_webp_that_fills_its_riff_size_reports_none(self):
        assert [o for o in webp.inspect(fx.build_webp()) if o.kind == "trailer"] == []

    def test_oversized_riff_size_is_unsupported(self):
        original = bytearray(fx.build_webp())
        original[4:8] = (0xFFFFFF).to_bytes(4, "little")
        result = webp.strip(bytes(original))
        assert result.unsupported and result.data == bytes(original)


class TestIcc:
    def test_inspect_and_scrub_preserve_length(self):
        original = fx.build_icc_profile()
        found = _labels(icc.inspect(original))
        assert "creation date/time" in found and "'desc' tag" in found
        result = icc.scrub(original)
        assert result.changed and len(result.data) == len(original)
        assert fx.ICC_DESC not in result.data and fx.ICC_CPRT not in result.data
        assert result.data[24:36] == b"\x00" * 12
        assert result.data[84:100] == b"\x00" * 16
        assert result.data[128:132] == original[128:132], "the tag table itself is untouched"
        assert icc.inspect(result.data) == []

    def test_text_tag_type_signature_survives(self):
        result = icc.scrub(fx.build_icc_profile())
        assert b"desc" in result.data and b"text" in result.data

    def test_a_tag_block_shared_with_a_retained_tag_is_left_alone(self):
        """Blanking it would blank what the retained tag reads."""
        original = fx.build_icc_profile_with_a_shared_tag_block()
        result = icc.scrub(original)

        assert result.unsupported is None
        assert fx.ICC_DESC in result.data, "the shared block is still readable"
        assert result.partial == ["ICC 'desc' tag shares its data with a retained tag"]
        assert fx.ICC_CPRT not in result.data, "the unshared text tag is still blanked"
        assert result.changed and len(result.data) == len(original)

    def test_the_shared_block_fixture_really_shares(self):
        """Guard the guard: two tags, one offset."""
        profile = fx.build_icc_profile_with_a_shared_tag_block()
        table = profile[132:132 + 36]
        entries = {table[i:i + 4]: table[i + 4:i + 12] for i in range(0, 36, 12)}
        assert entries[b"desc"] == entries[b"wtpt"]

    def test_truncated_tag_table_is_unsupported(self):
        original = fx.build_icc_profile()[:140]
        result = icc.scrub(original)
        assert result.unsupported and result.data == original


class TestStripMediaFacade:
    @pytest.mark.parametrize("builder", [
        fx.build_jpeg, fx.build_png, fx.build_gif, fx.build_tiff, fx.build_wdp,
        fx.build_webp, fx.build_icc_profile, fx.build_svg, fx.build_emf, fx.build_wmf,
    ])
    def test_round_trip_through_the_facade(self, builder):
        original = builder()
        result = binary.strip_media(original)
        assert result.unsupported is None and result.changed
        assert binary.inspect_media(result.data) == []
        assert binary.strip_media(result.data).data == result.data

    def test_arbitrary_bytes_never_raise(self):
        for data in (b"", b"\x00", b"\xff\xd8", b"RIFF", b"\x89PNG\r\n\x1a\n", b"II\x2a\x00"):
            assert binary.strip_media(data).data == data
            assert binary.inspect_media(data) == []


class TestSvg:
    """SVG is XML, so the questions are the same but the surgery is not."""

    def test_inspect_finds_every_injected_surface(self):
        found = _labels(svg.inspect(fx.build_svg()))
        for expected in ("<title>", "<desc>", "<metadata>", "<script>"):
            assert expected in found, found
        assert "sodipodi:docname" in found or "docname" in found
        assert "external reference" in found
        assert "comment" in found

    def test_strip_removes_them_and_keeps_the_drawing(self):
        result = svg.strip(fx.build_svg())
        assert result.unsupported is None and result.changed
        assert b"<rect" in result.data
        assert b'fill="#336699"' in result.data
        for gone in (b"<title", b"<desc", b"<metadata", b"<script", b"sodipodi:docname",
                     b"jane.example", b"internal note"):
            assert gone not in result.data, gone
        assert svg.inspect(result.data) == []

    def test_strip_is_idempotent(self):
        once = svg.strip(fx.build_svg())
        twice = svg.strip(once.data)
        assert twice.data == once.data and not twice.changed

    def test_a_clean_svg_is_left_byte_identical(self):
        clean = fx.build_svg(with_metadata=False)
        result = svg.strip(clean)
        assert result.data == clean and not result.changed

    def test_declaration_is_reproduced_only_when_it_was_there(self):
        without = b'<svg xmlns="http://www.w3.org/2000/svg"><title>x</title></svg>'
        assert not svg.strip(without).data.startswith(b"<?xml")
        with_declaration = b'<?xml version="1.0" encoding="UTF-8"?>' + without
        assert svg.strip(with_declaration).data.startswith(b"<?xml")

    def test_unused_editor_namespace_declarations_are_dropped(self):
        """F6: the xmlns names the editor even after its elements are gone."""
        result = svg.strip(fx.build_svg())

        assert b"inkscape" not in result.data
        assert b"sodipodi" not in result.data

    def test_the_declaration_is_written_the_way_word_writes_it(self):
        """F12: lxml emits single quotes; every producer writes double."""
        result = svg.strip(fx.build_svg())

        assert result.data.startswith(b'<?xml version="1.0" encoding="UTF-8"?>'), (
            result.data[:60]
        )

    def test_malformed_svg_fails_closed(self):
        broken = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"><rect'
        result = svg.strip(broken)
        assert result.unsupported is not None
        assert result.data == broken and not result.changed
        assert svg.inspect(broken) == []

    def test_sniff_never_claims_an_ordinary_word_part(self):
        document = (
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            b"<w:body><w:p><w:r><w:t>svg</w:t></w:r></w:p></w:body></w:document>"
        )
        assert not svg.is_svg(document)
        assert binary.sniff(document) is Format.UNKNOWN

    def test_external_link_detection_is_scheme_based(self):
        local = (
            b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            b'<image xlink:href="#fragment"/></svg>'
        )
        assert svg.inspect(local) == []
        assert not svg.strip(local).changed


class TestEmf:
    def test_inspect_finds_description_comments_and_the_nested_wmf(self):
        found = _labels(emf.inspect(fx.build_emf()))
        assert "EMF header description" in found
        assert "EMF private comment record" in found
        assert "EMF GDI comment (type 0x00000002)" in found
        assert "EMF+ EmfPlusComment record" in found
        assert "embedded WMF -> WMF META_ESCAPE MFCOMMENT record" in found

    def test_strip_removes_them_and_keeps_the_drawing_records(self):
        original = fx.build_emf()
        result = emf.strip(original)
        assert result.unsupported is None and result.changed
        assert fx.EMF_DESCRIPTION.encode("utf-16-le") not in result.data
        assert fx.EMF_PRIVATE_COMMENT not in result.data
        assert fx.EMF_PLUS_COMMENT not in result.data
        assert fx.WMF_COMMENT not in result.data
        # The EMF+ header record and the drawing record survive.
        assert b"EMF+" in result.data
        assert struct.pack("<ii", 64, 64) in result.data
        assert emf.inspect(result.data) == []

    def test_header_totals_are_recomputed(self):
        result = emf.strip(fx.build_emf())
        n_bytes, n_records = struct.unpack_from("<II", result.data, 48)
        assert n_bytes == len(result.data)
        assert n_records == len(emf._emf_records(result.data))

    def test_strip_is_idempotent(self):
        once = emf.strip(fx.build_emf())
        twice = emf.strip(once.data)
        assert twice.data == once.data and not twice.changed

    def test_a_clean_emf_is_left_byte_identical(self):
        clean = fx.build_emf(
            with_description=False, with_private_comment=False,
            with_emf_plus=False, with_gdic_group=False, with_embedded_wmf=False,
        )
        result = emf.strip(clean)
        assert result.data == clean and not result.changed

    @pytest.mark.parametrize("mangle", [
        lambda d: d[:60],
        lambda d: d[:4] + struct.pack("<I", 7) + d[8:],       # size below the minimum
        lambda d: d[:4] + struct.pack("<I", 1 << 30) + d[8:],  # size past the end
        lambda d: d[:-20],                                     # EOF record truncated
    ])
    def test_malformed_emf_fails_closed(self, mangle):
        broken = mangle(fx.build_emf())
        result = emf.strip(broken)
        assert result.unsupported is not None
        assert result.data == broken and not result.changed

    def test_a_description_inside_the_fixed_fields_is_refused(self):
        """F8: ``offDescription`` must clear ``EmfMetafileHeader``'s 88 bytes.

        The bound was 72, far enough to clear ``nDescription``/
        ``offDescription`` themselves but not ``szlDevice`` /
        ``szlMillimeters``, so a file aiming its description at 72 had the
        device geometry zeroed and the strip reported success.
        """
        data = bytearray(fx.build_emf())
        struct.pack_into("<I", data, 64, 72)
        device_fields = bytes(data[72:88])

        result = emf.strip(bytes(data))

        assert result.unsupported is not None
        assert result.data == bytes(data) and not result.changed
        assert result.data[72:88] == device_fields

    def test_a_broken_embedded_wmf_fails_the_whole_strip(self):
        """Fail closed rather than ship an EMF whose inner metafile we guessed at."""
        broken_wmf = fx.build_wmf()[:30]
        payload = fx.build_windows_metafile_comment(broken_wmf)
        original = fx.build_emf(with_embedded_wmf=False)
        # Splice the bad comment in just before the EOF record.
        records = emf._emf_records(original)
        body = b"".join(r for _o, _t, r in records[:-1])
        comment = emf._emf_comment_record(payload)
        spliced = bytearray(body + comment + records[-1][2])
        struct.pack_into("<II", spliced, 48, len(spliced), len(records) + 1)
        result = emf.strip(bytes(spliced))
        assert result.unsupported is not None
        assert result.data == bytes(spliced)


class TestWmf:
    @pytest.mark.parametrize("placeable", [True, False])
    def test_inspect_and_strip_the_mfcomment(self, placeable):
        original = fx.build_wmf(placeable=placeable)
        assert binary.sniff(original) is Format.WMF
        assert "MFCOMMENT" in _labels(emf.inspect_wmf(original))
        result = emf.strip_wmf(original)
        assert result.unsupported is None and result.changed
        assert fx.WMF_COMMENT not in result.data
        assert struct.pack("<IHhh", 5, 0x020C, 64, 64) in result.data
        assert emf.inspect_wmf(result.data) == []

    def test_header_size_fields_are_recomputed(self):
        result = emf.strip_wmf(fx.build_wmf())
        base = 22  # placeable header
        size_words = struct.unpack_from("<I", result.data, base + 6)[0]
        assert size_words * 2 == len(result.data) - base

    def test_a_clean_wmf_is_left_byte_identical(self):
        clean = fx.build_wmf(with_comment=False)
        result = emf.strip_wmf(clean)
        assert result.data == clean and not result.changed

    @pytest.mark.parametrize("mangle", [
        lambda d: d[:24],
        lambda d: d[:22] + struct.pack("<HH", 1, 5) + d[26:],  # wrong header size
        lambda d: d[:-6],                                      # META_EOF removed
    ])
    def test_malformed_wmf_fails_closed(self, mangle):
        broken = mangle(fx.build_wmf())
        result = emf.strip_wmf(broken)
        assert result.unsupported is not None
        assert result.data == broken and not result.changed


class TestCfb:
    """The OLE container: read the file system, patch in place, never move a byte."""

    def test_directory_lists_every_stream(self):
        parsed = cfb.CfbFile(fx.build_cfb())
        assert set(parsed.stream_names) == {
            "\x05SummaryInformation", "\x05DocumentSummaryInformation",
            "\x01Ole10Native", "\x01CompObj", "Package",
        }

    def test_streams_read_back_byte_identical(self):
        parsed = cfb.CfbFile(fx.build_cfb())
        assert parsed.read_stream("\x01CompObj") == fx.build_compobj()
        assert parsed.read_stream("Package") == fx.build_minimal_docx()

    def test_inspect_finds_the_property_sets_paths_and_user_type(self):
        found = _labels(cfb.inspect(fx.build_cfb()))
        for expected in (
            "SummaryInformation Author", "SummaryInformation Last author",
            "SummaryInformation Created", "DocumentSummaryInformation Manager",
            "DocumentSummaryInformation Company", "custom property",
            "Ole10Native original file path", "Ole10Native temporary path",
            "CompObj user type", "CompObj ProgID", "Package stream",
        ):
            assert expected in found, found

    def test_values_are_reported_not_guessed(self):
        values = {o.value for o in cfb.inspect(fx.build_cfb())}
        assert fx.CFB_AUTHOR in values
        assert fx.CFB_COMPANY in values

    def test_strip_is_same_length_and_removes_the_values(self):
        original = fx.build_cfb()
        result = cfb.strip(original)
        assert result.unsupported is None and result.changed
        assert len(result.data) == len(original)
        for gone in (
            fx.CFB_AUTHOR.encode("cp1252"), fx.CFB_COMPANY.encode("cp1252"),
            fx.CFB_MANAGER.encode("cp1252"), fx.CFB_ORIGINAL_PATH, fx.CFB_TEMP_PATH,
            fx.CFB_CUSTOM_VALUE.encode("cp1252"),
        ):
            assert gone not in result.data, gone

    def test_a_utf16_property_set_is_blanked_in_its_own_encoding(self):
        """F9: under code page 1200 a VT_LPSTR is UTF-16LE, not ANSI.

        Filling it with 0x20 bytes spelled a run of U+2020 daggers, so the
        value was still there for any reader -- and ``inspect`` still
        reported it after a strip that claimed success.
        """
        original = fx.build_cfb({
            "\x05SummaryInformation": fx.build_summary_information_utf16(),
        })
        assert fx.CFB_AUTHOR.encode("utf-16-le") in original

        result = cfb.strip(original)

        assert result.unsupported is None and result.changed
        assert len(result.data) == len(original)
        assert fx.CFB_AUTHOR.encode("utf-16-le") not in result.data
        # The root CLSID stays (no CompObj was blanked here) and is reported;
        # what must be gone is every property-set value.
        assert [o for o in cfb.inspect(result.data)
                if not o.kind.startswith("correlation:") and o.kind != "software"] == []

    def test_the_root_clsid_is_reported_as_a_correlation_id_and_a_known_class(self):
        found = cfb.inspect(fx.build_cfb())
        clsids = [o for o in found if o.kind == f"correlation:{cfb.OLE_CLSID_CORRELATION_KIND}"]
        assert [o.value for o in clsids] == [fx.CFB_ROOT_CLSID]
        assert clsids[0].label == "OLE root storage CLSID"
        assert clsids[0].length == 16
        known = [o for o in found if o.label.startswith("OLE class (from the root storage CLSID)")]
        assert known and "Word.Document.8" in known[0].value

    def test_a_private_clsid_is_a_correlation_id_with_no_class_name(self):
        found = cfb.inspect(fx.build_cfb(root_clsid=fx.CFB_PRIVATE_CLSID))
        assert [o.value for o in found if o.kind == f"correlation:{cfb.OLE_CLSID_CORRELATION_KIND}"] == [fx.CFB_PRIVATE_CLSID]
        assert not [o for o in found if o.label.startswith("OLE class (from")]

    def test_no_clsid_means_no_observation(self):
        found = cfb.inspect(fx.build_cfb(root_clsid=None))
        assert not [o for o in found if o.kind == f"correlation:{cfb.OLE_CLSID_CORRELATION_KIND}"]

    def test_clsid_text_round_trips_the_on_disk_layout(self):
        assert cfb.clsid_text(fx.clsid_bytes(fx.CFB_ROOT_CLSID)) == fx.CFB_ROOT_CLSID
        with pytest.raises(cfb.BinaryParseError):
            cfb.clsid_text(b"\x00" * 15)

    def test_strip_zeroes_the_clsid_of_the_storage_whose_compobj_it_blanked(self):
        original = fx.build_cfb()
        result = cfb.strip(original)
        assert result.changed and len(result.data) == len(original)
        assert fx.clsid_bytes(fx.CFB_ROOT_CLSID) in original
        assert fx.clsid_bytes(fx.CFB_ROOT_CLSID) not in result.data
        assert any("root storage CLSID" in r for r in result.removed)
        assert not [o for o in cfb.inspect(result.data) if o.kind.startswith("correlation:")]
        assert cfb.strip(result.data).changed is False

    def test_strip_keeps_the_clsid_when_there_is_no_compobj_to_blank(self):
        streams = {
            "\x05SummaryInformation": fx.build_summary_information(),
            "\x01Ole10Native": fx.build_ole10native(),
        }
        original = fx.build_cfb(streams)
        result = cfb.strip(original)
        assert result.changed
        assert fx.clsid_bytes(fx.CFB_ROOT_CLSID) in result.data
        assert [o.value for o in cfb.inspect(result.data) if o.kind.startswith("correlation:")] == [fx.CFB_ROOT_CLSID]

    def test_an_unlinked_directory_tree_keeps_the_clsid_and_says_so(self):
        original = fx.build_cfb(linked_tree=False)
        result = cfb.strip(original)
        assert result.changed  # the property sets still went
        assert fx.clsid_bytes(fx.CFB_ROOT_CLSID) in result.data
        assert any("CLSID kept" in label for label in result.partial), result.partial

    def test_a_cyclic_directory_tree_keeps_the_clsid_and_says_so(self):
        original = bytearray(fx.build_cfb())
        parsed = cfb.CfbFile(bytes(original))
        first = parsed._slots[1]
        # Point the first stream's right sibling back at itself.
        struct.pack_into("<I", original, first.offset + 72, 1)
        result = cfb.strip(bytes(original))
        assert fx.clsid_bytes(fx.CFB_ROOT_CLSID) in result.data
        assert any("could not be walked" in label for label in result.partial), result.partial

    def test_the_revision_number_carries_its_own_correlation_kind(self):
        """pid 9 of SummaryInformation (F7): routed under its own kind, not
        mislabelled as a CLSID and not dropped to "other"."""
        found = [o for o in cfb.inspect(fx.build_cfb()) if "Revision number" in o.label]
        assert [o.kind for o in found] == ["correlation:ole_revision_number"]

    def test_inspect_never_reports_a_scrub_only_clsid_note(self):
        """A "CLSID kept" note describes a strip; a read-only inspect must
        not carry it (F3)."""
        found = cfb.inspect(fx.build_cfb(linked_tree=False))
        assert not [o for o in found if o.kind == "unsupported"]

    def test_a_deep_storage_chain_does_not_recurse(self):
        """4,000 nested storages sit inside MAX_DIRECTORY_ENTRIES and must be
        walked iteratively (F2, ADR 0003)."""
        parsed = cfb.CfbFile(fx.build_cfb())
        depth = 4000
        chain = []
        for index in range(depth):
            chain.append(cfb.DirectoryEntry(
                index=index + 1, name=f"s{index}", object_type=1, start_sector=0, size=0,
                child=(index + 2 if index + 1 < depth else cfb._NOSTREAM),
            ))
        parsed._slots = [parsed.root] + chain
        parsed.root.child = 1
        parents = parsed.parent_of()
        assert len(parents) == depth
        assert parents[depth] == depth - 1

    def test_the_fixture_tree_uses_both_link_directions(self):
        parsed = cfb.CfbFile(fx.build_cfb())
        assert any(e.left != cfb._NOSTREAM for e in parsed.entries)
        assert any(e.right != cfb._NOSTREAM for e in parsed.entries)

    def test_parent_of_maps_every_stream_to_the_root(self):
        parsed = cfb.CfbFile(fx.build_cfb())
        parents = parsed.parent_of()
        assert set(parents) == {e.index for e in parsed.entries if e.is_stream}
        assert set(parents.values()) == {parsed.root.index}

    def test_strip_keeps_the_nested_package_and_the_prog_id(self):
        result = cfb.strip(fx.build_cfb())
        parsed = cfb.CfbFile(result.data)
        assert parsed.read_stream("Package") == fx.build_minimal_docx()
        assert fx.CFB_PROG_ID.rstrip(b"\x00") in result.data

    def test_strip_is_idempotent(self):
        once = cfb.strip(fx.build_cfb())
        twice = cfb.strip(once.data)
        assert twice.data == once.data and not twice.changed

    def test_timestamps_are_zeroed(self):
        result = cfb.strip(fx.build_cfb())
        assert struct.pack("<Q", fx.CFB_FILETIME) not in result.data

    @pytest.mark.parametrize("mangle", [
        lambda d: d[:400],
        lambda d: d[:30] + struct.pack("<HH", 11, 6) + d[34:],   # unsupported sector size
        lambda d: d[:48] + struct.pack("<I", 1 << 20) + d[52:],  # directory past the end
        lambda d: b"NOTACFB!" + d[8:],
    ])
    def test_malformed_cfb_fails_closed(self, mangle):
        broken = mangle(fx.build_cfb())
        result = cfb.strip(broken)
        assert result.unsupported is not None
        assert result.data == broken and not result.changed

    def test_an_unparseable_stream_is_reported_not_guessed_at(self):
        """A stream we cannot read is ``partial``, never a silent success."""
        streams = {"\x01Ole10Native": b"\x00\x00"}
        data = fx.build_cfb(streams)
        assert "could not be parsed" in _labels(cfb.inspect(data))
        result = cfb.strip(data)
        assert result.partial and not result.changed

    def test_replace_stream_only_accepts_the_same_length(self):
        original = fx.build_cfb()
        package = fx.build_minimal_docx()
        assert cfb.replace_stream(original, "Package", package + b"x") is None
        replaced = cfb.replace_stream(original, "Package", b"Z" * len(package))
        assert replaced is not None and len(replaced) == len(original)
        assert cfb.CfbFile(replaced).read_stream("Package") == b"Z" * len(package)

    def test_the_stream_budget_is_enforced(self, monkeypatch):
        monkeypatch.setenv("MARCUT_NESTED_PACKAGE_MAX_BYTES", "64")
        parsed = cfb.CfbFile(fx.build_cfb())
        with pytest.raises(BinaryParseError):
            parsed.read_stream("Package")


class TestPdfInfo:
    def test_inspect_finds_info_fields_and_the_xmp_packet(self):
        found = _labels(pdf_info.inspect(fx.build_pdf()))
        for expected in ("author", "title", "creator application",
                         "producer application", "creation date", "XMP packet"):
            assert expected in found, found

    def test_incremental_updates_are_followed(self):
        values = {o.value for o in pdf_info.inspect(fx.build_pdf())}
        assert fx.PDF_AUTHOR in values
        assert "Second Example" in values

    def test_strip_is_same_length_and_removes_the_values(self):
        original = fx.build_pdf()
        result = pdf_info.strip(original)
        assert result.unsupported is None and result.changed
        assert len(result.data) == len(original)
        for gone in (fx.PDF_AUTHOR, fx.PDF_TITLE, fx.PDF_CREATOR, fx.PDF_PRODUCER,
                     fx.PDF_DATE, fx.PDF_XMP_AUTHOR, "Second Example"):
            assert gone.encode("utf-8") not in result.data, gone
        assert pdf_info.inspect(result.data) == []

    def test_the_packet_delimiters_survive(self):
        result = pdf_info.strip(fx.build_pdf())
        assert b"<?xpacket begin=" in result.data
        assert b"<?xpacket end=" in result.data

    def test_a_hex_string_keeps_its_digits(self):
        result = pdf_info.strip(fx.build_pdf(hex_title=True))
        assert len(result.data) == len(fx.build_pdf(hex_title=True))
        assert fx.PDF_TITLE.encode("ascii").hex().encode("ascii") not in result.data

    def test_strip_is_idempotent(self):
        once = pdf_info.strip(fx.build_pdf())
        twice = pdf_info.strip(once.data)
        assert twice.data == once.data and not twice.changed

    def test_an_encrypted_pdf_is_unsupported(self):
        encrypted = fx.build_pdf(encrypted=True)
        result = pdf_info.strip(encrypted)
        assert result.unsupported is not None
        assert result.data == encrypted and not result.changed
        assert pdf_info.inspect(encrypted) == []

    def test_a_direct_encrypt_dictionary_is_unsupported(self):
        """F2: ``/Encrypt<<...>>`` is the same key as ``/Encrypt 5 0 R``.

        The guard used to require whitespace after the name, so a trailer
        that writes the encryption dictionary inline was treated as an
        unencrypted PDF and its ciphertext strings were overwritten.
        """
        encrypted = fx.build_pdf(encrypted_direct=True)
        assert b"/Encrypt<<" in encrypted

        result = pdf_info.strip(encrypted)

        assert result.unsupported is not None
        assert result.data == encrypted and not result.changed
        assert pdf_info.inspect(encrypted) == []

    def test_a_non_pdf_is_unsupported(self):
        assert pdf_info.strip(b"not a pdf").unsupported is not None
        assert pdf_info.inspect(b"not a pdf") == []

    def test_a_compressed_metadata_stream_is_reported_partial(self):
        """F3: a Flate-encoded XMP packet is invisible, so it must be said.

        The packet scan looks for ``<?xpacket``; a compressed
        ``/Type /Metadata`` stream contains no such bytes, so the author
        inside it survived a scrub that reported nothing at all.
        """
        data = fx.build_pdf(compressed_metadata=True)
        assert fx.PDF_COMPRESSED_AUTHOR.encode("ascii") not in data

        result = pdf_info.strip(data)

        assert any("compressed XMP metadata stream" in p for p in result.partial), (
            result.partial
        )
        assert not any(
            "compressed XMP metadata stream" in p
            for p in pdf_info.strip(fx.build_pdf()).partial
        )

    def test_object_streams_are_reported_partial(self):
        data = fx.build_pdf().replace(b"/Type /Catalog", b"/Type /ObjStm")
        result = pdf_info.strip(data)
        assert result.partial and "object streams" in result.partial[0]
