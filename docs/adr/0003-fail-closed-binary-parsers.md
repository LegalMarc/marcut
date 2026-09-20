# ADR 0003: Hand-rolled binary metadata parsers that fail closed

## Status

Accepted

## Context

An embedded image is the one part of a DOCX that Marcut used to hand back
almost untouched. `zip_postprocess.py` dropped two JPEG application segments
(APP1, APP13) and four PNG chunks (`tEXt`, `iTXt`, `zTXt`, `eXIf`), for parts
under `word/media/` only. Everything else survived: the JFIF thumbnail, the
`APP2` MPF index, `APP3`-`APP15`, the `COM` comment, whatever an editor
appended after `EOI`, the ICC profile's creation date and device identity,
PNG's `tIME` and the Apple/editor private chunks, and every byte of GIF,
TIFF, HD Photo and WebP metadata. Nor did it look anywhere but
`word/media/` -- a picture in an embedding, in chart media, or in the
`docProps` thumbnail was not touched at all.

That is a real leak. Exif carries the camera or scanner model, its serial
number, the operator's name, the editing software, timestamps and, in the
GPS IFD, coordinates. A scanned letter is a photograph of a document, and it
knows where it was scanned.

Two constraints shape the fix. The plan's D2 forbids new dependencies, so
Pillow, `exifread`, `piexif` and friends are out; these are stdlib parsers.
And the input is hostile by assumption: a redaction tool is handed files by
opposing counsel.

## Decision

One module per format under `src/python/marcut/docx_pkg/binary/`
(`jpeg`, `png`, `gif`, `tiff` -- shared with HD Photo/WDP and with JPEG's
APP1 Exif payload -- `webp`, `icc`, and from P4 `svg`, `emf`/`wmf`, `cfb`
and `pdf_info`), each exposing exactly
`inspect(bytes) -> list[BinaryObservation]` and `strip(bytes) ->
StripResult`, behind a `sniff`/`examine`/`strip_media` facade that picks the
module by magic bytes. `probes/media.py` is the only caller and never learns
which format it is holding.

Three rules make this safe enough to run on untrusted bytes:

**1. Every read is bounds-checked.** All parsing goes through
`BoundedReader`; a read that would run past the end raises
`BinaryParseError` rather than returning a short read or a wrong integer.
Structure counts are capped (`MAX_SEGMENTS`, `MAX_CHUNKS`, `MAX_ENTRIES`),
IFD chains are cycle-guarded by visited offset, and an inflating `iCCP`
profile has a byte budget.

**2. Fail closed, never partially.** Any `BinaryParseError`, `IndexError`,
`struct.error`, `zlib.error`, `ValueError` or `OverflowError` anywhere in a
strip returns `StripResult(data=<the input>, changed=False,
unsupported="<reason>")`. There is no path that returns half-rewritten
bytes. The inventory then reports that part with `action=unsupported`, so
"we left this alone" is visible rather than silent.

**3. Offset-based formats are rewritten in place, at the same length.**
TIFF, HD Photo and ICC are tables of byte offsets: shortening the file
invalidates every offset past the hole. So a TIFF directory entry is removed
by shifting the surviving entries down inside their own IFD, decrementing
the entry count, relocating the next-IFD pointer that follows them, and
zero-filling both the vacated slots and the removed entries' out-of-line
values (including a sub-IFD, such as the Exif or GPS directory, that the
removal orphans). An ICC profile has its header identity fields zeroed and
its text tags overwritten in place, keeping each tag's four-byte type
signature so the tag reads back as empty rather than as malformed.
`len(strip(data).data) == len(data)` is a property test for both.

**Pixels are never re-encoded.** A strip only ever removes or overwrites
metadata *around* the image data. JPEG entropy-coded scan bytes (restart
markers and `FF 00` stuffing stepped over, not parsed), PNG `IDAT` payloads
and TIFF strip data are copied byte for byte. Re-encoding would change the
image, would be lossy for JPEG, and would make "the redaction altered the
evidence" a live question in exactly the setting this tool is used in.

**`replace_unparseable_media` is the escape hatch, off by default.** A
fail-closed parser leaves an unparseable image, and its metadata, in the
document. With the setting on, such a part is quarantined instead: the part,
its relationship and its `[Content_Types].xml` `Override` are removed, and
every `w:drawing`/`w:pict` that referenced it -- in any story part, headers
and footers included -- is replaced by a `[REDACTED IMAGE]` run. It is off
in every preset because it trades document fidelity for certainty, and only
the user can make that trade. It applies only to formats this package claims
to parse -- which, since P4, includes SVG, EMF and WMF: the carve-out that
excluded them ("not yet handled") is retired along with the gap it named.

**Containers are rewritten in place too, and never restructured.** A
Compound File (`cfb`) is a little file system: a header, a FAT, a mini-FAT
and a directory of streams. A PDF (`pdf_info`) is a graph of byte offsets
held together by a cross-reference table. Removing bytes from either means
rebuilding structures whose consumers are decades of other people's code,
so neither is rebuilt: an OLE property-set string becomes spaces of the
same byte length in the same code page, a FILETIME becomes zeros, an
`Ole10Native` path becomes spaces, a PDF string keeps its delimiters and
its length (a hex string keeps hex digits), and an XMP packet's body
becomes the whitespace padding that format already allows. Both re-parse
what they wrote before returning it, and `len(strip(data).data) ==
len(data)` is a property test for both. An encrypted PDF is `unsupported`
(its strings are ciphertext); a PDF with object streams is scrubbed as far
as it is visible and reported `partial`.

**A nested package is re-entered, not special-cased.** An embedded
`.docx`/`.xlsx`/`.pptx` -- a package part, or the `Package` stream inside a
Compound File -- is opened with `OpcPackage.from_bytes` and run through the
*same* probe registry and container normalizer as the outer document
(`probes/embeddings.py`, setting `scrub_nested_packages`), bounded by
`MARCUT_NESTED_PACKAGE_MAX_DEPTH` and `MARCUT_NESTED_PACKAGE_MAX_BYTES`.
Writing one back into a Compound File is the one place the same-length rule
bites: the rewritten package is padded with a ZIP comment (or recompressed
entry by entry at deflate level 9, stored entries included) to fit the
stream exactly, and when it cannot fit, the original is kept and
the run reports `NESTED_PACKAGE_NOT_REWRITABLE` rather than half-writing a
container.

## Consequences

Easier:

- One place to add a format, one shape to test it in.
- The scrub and the report cannot disagree about what an image carries:
  `pipeline._read_metadata_values` calls the same parsers.
- A picture is scrubbed wherever it lives, because detection is by magic
  bytes rather than by directory.
- GPS is its own critical observation, not a line inside a list.

Harder:

- These are hand-rolled parsers for formats with long, quirky tails. The
  hypothesis suite (re-parses, idempotent, payload identical, same length
  for offset formats, never raises on arbitrary bytes or on single-byte
  corruption of a valid file) is not optional maintenance.
- `clean_image_exif` now removes a strict superset of what it removed
  before, so the P1 byte-identity differential gate needed a documented,
  narrow media exception (new chunk/marker types a subset of old, pixel
  payload identical) rather than staying at "byte for byte".
- Quarantine planning reads media a second time, which is why it runs only
  when its setting is on.

## Date

2026-09-19 (extended for P4: `svg`, `emf`/`wmf`, `cfb`, `pdf_info` and the
nested-package recursion, same date)
