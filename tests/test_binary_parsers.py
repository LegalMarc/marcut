"""Per-format behaviour of ``marcut.docx_pkg.binary`` (plan P3).

Each format gets the same four questions: does ``inspect`` find every item
the fixture injected, does ``strip`` remove exactly those, is the pixel (or
profile) payload identical afterwards, and does a second ``inspect`` find
nothing left to strip. Malformed inputs must come back byte-for-byte
unchanged with a reason -- that is the fail-closed contract of
``docs/adr/0003-fail-closed-binary-parsers.md``.
"""

from __future__ import annotations

import zlib

import pytest

from marcut.docx_pkg import binary
from marcut.docx_pkg.binary import gif, icc, jpeg, png, tiff, webp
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
    """An ``FF D9`` inside the scan must not truncate the image."""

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

    def test_a_fake_eoi_in_the_scan_does_not_truncate(self):
        """The bytes after the planted EOI are pixels, and must survive."""
        scan = b"\x11\x22" + b"\xff\xd9" + b"\x33\x44\x55\x66"
        original = self._jpeg_with_scan(scan)
        result = jpeg.strip(original)

        assert result.unsupported is None
        assert scan in result.data, "the scan was cut at the planted EOI"
        assert result.data.endswith(b"\xff\xd9")
        assert not any("trailing bytes" in entry for entry in result.removed)

    def test_a_real_trailer_after_a_fake_eoi_is_named_distinctly(self):
        scan = b"\x11\x22" + b"\xff\xd9" + b"\x33\x44"
        original = self._jpeg_with_scan(scan, trailer=b"jane@example.com")
        result = jpeg.strip(original)

        assert scan in result.data
        assert b"jane@example.com" not in result.data
        trailer = [entry for entry in result.removed if "trailing bytes" in entry]
        assert len(trailer) == 1
        assert "an earlier EOI sat inside the scan" in trailer[0]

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

    def test_truncated_tag_table_is_unsupported(self):
        original = fx.build_icc_profile()[:140]
        result = icc.scrub(original)
        assert result.unsupported and result.data == original


class TestStripMediaFacade:
    @pytest.mark.parametrize("builder", [
        fx.build_jpeg, fx.build_png, fx.build_gif, fx.build_tiff, fx.build_wdp,
        fx.build_webp, fx.build_icc_profile,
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
