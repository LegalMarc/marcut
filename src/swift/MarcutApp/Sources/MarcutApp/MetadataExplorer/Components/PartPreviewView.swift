import AppKit
import ImageIO
import SwiftUI

/// Raster formats the explorer is willing to hand to `NSImage`.
///
/// Deliberately short. Every member is a still-image format `ImageIO` decodes
/// without running anything the document controls. SVG is absent because it is a
/// document format with scripting and external references, and EMF/WMF are absent
/// because they are replayable GDI command streams -- both are shown as text or as
/// a hex summary instead, never rendered.
enum RasterPreviewFormat: String, Equatable, CaseIterable {
    case png
    case jpeg
    case gif
    case tiff
    case bmp

    var displayName: String {
        switch self {
        case .png: "PNG"
        case .jpeg: "JPEG"
        case .gif: "GIF"
        case .tiff: "TIFF"
        case .bmp: "BMP"
        }
    }
}

/// How one part should be previewed.
enum PartPreviewMode: Equatable {
    case text
    case image(RasterPreviewFormat)
    case hex
}

/// The preview decision, kept pure and free of SwiftUI so it can be tested against
/// byte fixtures.
///
/// The rule that matters: **the format is decided by the bytes, never by the part
/// name, the content type or the contract's `media_format`**. A document author
/// chooses all three, and the explorer exists to inspect documents chosen by someone
/// else. A part called `image1.png` whose bytes are an EMF is shown as hex; a part
/// called `oleObject1.bin` whose bytes are a PNG is rendered.
enum PartPreviewDecider {
    /// Refuse to decode an image larger than this. A decompressed raster is many
    /// times its encoded size, and a forensic viewer must not be the thing that
    /// exhausts memory on a hostile document.
    static let maximumImageBytes = 25 * 1024 * 1024
    /// Refuse to read more than this from an exported part for the text preview.
    static let maximumTextBytes = 2 * 1024 * 1024

    /// The format `data` actually is, by magic bytes, or `nil` for anything else.
    static func rasterFormat(of data: Data) -> RasterPreviewFormat? {
        func matches(_ signature: [UInt8], at offset: Int = 0) -> Bool {
            guard data.count >= offset + signature.count else { return false }
            let start = data.index(data.startIndex, offsetBy: offset)
            return Array(data[start ..< data.index(start, offsetBy: signature.count)]) == signature
        }
        if matches([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) { return .png }
        if matches([0xFF, 0xD8, 0xFF]) { return .jpeg }
        if matches(Array("GIF87a".utf8)) || matches(Array("GIF89a".utf8)) { return .gif }
        if matches([0x49, 0x49, 0x2A, 0x00]) || matches([0x4D, 0x4D, 0x00, 0x2A]) { return .tiff }
        if matches([0x42, 0x4D]) { return .bmp }
        return nil
    }

    /// True for a part whose bytes are text the reader can usefully be shown:
    /// every XML/relationship/content-type part, plus anything the inventory
    /// excerpted (which Python only does for parts it decoded as text).
    static func isTextual(_ part: InventoryPackagePart) -> Bool {
        if part.textExcerpt != nil { return true }
        switch part.kind {
        case .contentTypes, .relationships, .docProps, .document, .story, .settings,
             .styles, .numbering, .fontTable, .webSettings, .theme, .comments, .people,
             .glossary, .chart, .diagram, .customXML, .webExtension, .labelInfo:
            return true
        default:
            break
        }
        guard let contentType = part.contentType?.lowercased() else { return false }
        return contentType.contains("xml") || contentType.hasPrefix("text/")
    }

    /// The preview to show. `data` is the exported bytes when the report exported
    /// this part and containment allowed reading them, else `nil` -- in which case
    /// the decision falls back to what the inventory itself says about the part.
    static func mode(for part: InventoryPackagePart, data: Data?) -> PartPreviewMode {
        if let data, !data.isEmpty {
            if let format = rasterFormat(of: data), data.count <= maximumImageBytes {
                return .image(format)
            }
            return isTextual(part) ? .text : .hex
        }
        return isTextual(part) ? .text : .hex
    }

    /// A short, fixed-width dump of the first bytes of a part the explorer will not
    /// render -- enough to recognize a format, never enough to reconstruct content.
    static func hexSummary(_ data: Data, byteCount: Int = 128) -> String {
        let slice = Array(data.prefix(byteCount))
        var lines: [String] = []
        for offset in stride(from: 0, to: slice.count, by: 16) {
            let row = slice[offset ..< min(offset + 16, slice.count)]
            let hex = row.map { String(format: "%02X", $0) }.joined(separator: " ")
            let ascii = String(row.map { $0 >= 0x20 && $0 < 0x7F ? Character(UnicodeScalar($0)) : "." })
            lines.append(String(format: "%08X  %-47s  %@", offset, (hex as NSString).utf8String!, ascii))
        }
        return lines.joined(separator: "\n")
    }
}

/// The trailing inspector for the selected package part: its facts, then a preview
/// that is either the inventory's text excerpt, a raster image verified by magic
/// bytes, or a hex summary.
struct PartPreviewView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel

    @State private var loadedText: String?
    @State private var loadError: String?
    /// The exported bytes, or the explicit "too large to decode" state (F4).
    @State private var bytes: MetadataExplorerViewModel.BytesLoadResult = .unavailable

    private var imageData: Data? {
        if case let .bytes(data) = bytes { return data }
        return nil
    }

    private var part: InventoryPackagePart? {
        viewModel.selectedPart
    }

    var body: some View {
        Group {
            if let part {
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        header(part)
                        Divider()
                        preview(part)
                    }
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            } else {
                VStack(spacing: 6) {
                    Image(systemName: "shippingbox")
                        .font(.system(size: 20))
                        .foregroundStyle(.secondary)
                    Text("Select a part to inspect it.")
                        .font(.system(size: 12))
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                }
                .padding(20)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .onChange(of: viewModel.selectedPartName) { _ in
            loadedText = nil
            loadError = nil
            bytes = .unavailable
            loadImageDataIfNeeded()
        }
        .onAppear { loadImageDataIfNeeded() }
        .accessibilityIdentifier("explorer.package.inspector")
    }

    // MARK: Header

    @ViewBuilder
    private func header(_ part: InventoryPackagePart) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(part.name)
                .font(.system(size: 12, weight: .semibold, design: .monospaced))
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
            KeyValueGrid(rows: headerRows(part), onCopy: viewModel.actions.copy)
            if !part.zip.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text("ZIP entry")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.secondary)
                    KeyValueGrid(rows: zipRows(part))
                }
            }
            if viewModel.canRevealPartInFinder {
                Button {
                    viewModel.revealSelectedPartInFinder()
                } label: {
                    Label("Reveal Exported Part in Finder", systemImage: "folder")
                }
                .buttonStyle(.bordered)
                .accessibilityIdentifier("explorer.package.revealExport")
            }
        }
    }

    private func headerRows(_ part: InventoryPackagePart) -> [KeyValueRow] {
        var rows: [KeyValueRow] = [
            KeyValueRow(label: "Content type", value: part.contentType ?? "", isMonospaced: true),
            KeyValueRow(label: "Kind", value: part.kind?.rawValue ?? "", isMonospaced: true),
        ]
        rows.append(KeyValueRow(label: "Size", value: viewModel.sizeSummary(forPart: part.name)))
        rows.append(KeyValueRow(
            label: "SHA-256", value: part.sha256 ?? "", isMonospaced: true, isCopyable: true
        ))
        rows.append(KeyValueRow(label: "Nested depth", value: "\(part.nestedDepth)"))
        if let mediaFormat = part.mediaFormat {
            rows.append(KeyValueRow(
                label: "Media format (declared)", value: mediaFormat, isMonospaced: true
            ))
        }
        return rows
    }

    private func zipRows(_ part: InventoryPackagePart) -> [KeyValueRow] {
        part.zip.keys.sorted().map { key in
            KeyValueRow(
                label: MetadataExplorerViewModel.humanizedKey(key),
                value: part.zip[key]?.displayText ?? "",
                isMonospaced: true
            )
        }
    }

    // MARK: Preview

    @ViewBuilder
    private func preview(_ part: InventoryPackagePart) -> some View {
        // F4: a part whose exported file is past the decode cap gets its own state.
        // Falling through to the decoder produced "could not be decoded as an image"
        // for a perfectly valid 40 MB PNG, which is both wrong and unactionable. A
        // textual part still gets its text preview: `loadExportedText` reads its own,
        // much smaller cap, so "too large for the image decoder" says nothing about it.
        if case let .oversize(limit) = bytes, !PartPreviewDecider.isTextual(part) {
            oversizePreview(limit: limit)
        } else {
            switch PartPreviewDecider.mode(for: part, data: imageData) {
            case .text:
                textPreview(part)
            case let .image(format):
                imagePreview(part, format: format)
            case .hex:
                hexPreview(part)
            }
        }
    }

    @ViewBuilder
    private func oversizePreview(limit: Int) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Too large to preview")
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(.secondary)
            Text("This part's exported bytes exceed the "
                + "\(MetadataExplorerViewModel.groupedDigits(limit))-byte preview limit, so Marcut does "
                + "not decode them. A decompressed raster is many times its encoded size, and a forensic "
                + "viewer must not be the thing that exhausts memory on a hostile document. The part's "
                + "facts above still describe it, and Reveal in Finder shows the exported file itself.")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityIdentifier("explorer.package.oversize")
    }

    @ViewBuilder
    private func textPreview(_ part: InventoryPackagePart) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(loadedText == nil ? "Excerpt" : "Full text")
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(.secondary)
            let body = loadedText ?? part.textExcerpt ?? ""
            if body.isEmpty {
                Text("This part carries no text excerpt in the report.")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
            } else {
                TextEditor(text: .constant(body))
                    .font(.system(size: 11, design: .monospaced))
                    .disabled(true)
                    .frame(minHeight: 160, maxHeight: 360)
                    .accessibilityIdentifier("explorer.package.text")
            }
            if loadedText == nil {
                loadFullTextButton(part)
            }
            if let loadError {
                Text(loadError)
                    .font(.system(size: 11))
                    .foregroundStyle(.orange)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder
    private func loadFullTextButton(_ part: InventoryPackagePart) -> some View {
        if viewModel.exportURL(forPart: part) != nil {
            Button("Load full text") {
                switch viewModel.loadExportedText(forPart: part) {
                case let .success(text):
                    loadedText = text
                    loadError = nil
                case let .failure(message):
                    loadError = message
                }
            }
            .buttonStyle(.bordered)
            .accessibilityIdentifier("explorer.package.loadFullText")
        } else {
            Text("The report did not export this part's bytes, so only the excerpt above is available.")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder
    private func imagePreview(_ part: InventoryPackagePart, format: RasterPreviewFormat) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Image (\(format.displayName), verified by its bytes)")
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(.secondary)
            if let imageData, let image = NSImage(data: imageData) {
                Image(nsImage: image)
                    .resizable()
                    .scaledToFit()
                    .frame(maxHeight: 260)
                    .accessibilityIdentifier("explorer.package.image")
                let properties = Self.imageProperties(imageData)
                if !properties.isEmpty {
                    KeyValueGrid(rows: properties)
                }
            } else {
                Text("The exported bytes could not be decoded as an image.")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
            }
        }
    }

    @ViewBuilder
    private func hexPreview(_ part: InventoryPackagePart) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Binary")
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(.secondary)
            Text("Marcut does not render this part. Vector and metafile formats (SVG, EMF, WMF) are "
                + "instruction streams the document controls, and an unrecognized format is not "
                + "something to hand to a decoder — the first bytes are shown instead.")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            if let imageData, !imageData.isEmpty {
                Text(PartPreviewDecider.hexSummary(imageData))
                    .font(.system(size: 10, design: .monospaced))
                    .textSelection(.enabled)
                    .accessibilityIdentifier("explorer.package.hex")
            } else {
                Text("The report did not export this part's bytes.")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
            }
        }
    }

    /// The ImageIO property table for the exported bytes -- what the file itself
    /// claims about its pixels, colour space and (when present) its EXIF and GPS.
    ///
    /// F7: a nested dictionary (`{Exif}`, `{GPS}`, `{TIFF}` -- exactly the ones
    /// worth reading in a forensic viewer) used to be flattened to its *key names*,
    /// so the row read "DateTimeOriginal, Make, Model" and the camera, the date and
    /// the coordinates never reached the screen. One level of values is flattened
    /// instead, each sub-key as its own `Exif.DateTimeOriginal` row. Only one level:
    /// a deeper dictionary is summarized rather than recursed, so a pathological
    /// property tree cannot make this table unbounded.
    static func imageProperties(_ data: Data) -> [KeyValueRow] {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let raw = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [String: Any]
        else { return [] }
        return propertyRows(raw)
    }

    /// The pure half of `imageProperties`, so the flattening is testable against a
    /// synthetic property dictionary without an encoder in the loop.
    static func propertyRows(_ raw: [String: Any]) -> [KeyValueRow] {
        var rows: [KeyValueRow] = []
        // Sorted by the *displayed* label, not the raw key: `{Exif}` would otherwise
        // sort after `PixelWidth` on its brace and the grid would read out of order.
        for key in raw.keys.sorted(by: { Self.trimmedPropertyKey($0) < Self.trimmedPropertyKey($1) }) {
            let label = Self.trimmedPropertyKey(key)
            if let dictionary = raw[key] as? [String: Any] {
                if dictionary.isEmpty {
                    rows.append(KeyValueRow(label: label, value: "(empty)", isMonospaced: true))
                    continue
                }
                for subKey in dictionary.keys.sorted() {
                    rows.append(KeyValueRow(
                        label: "\(label).\(Self.trimmedPropertyKey(subKey))",
                        value: Self.propertyText(dictionary[subKey]),
                        isMonospaced: true
                    ))
                }
            } else {
                rows.append(KeyValueRow(label: label, value: Self.propertyText(raw[key]), isMonospaced: true))
            }
        }
        return rows
    }

    private static func trimmedPropertyKey(_ key: String) -> String {
        key.replacingOccurrences(of: "{", with: "").replacingOccurrences(of: "}", with: "")
    }

    /// One property value as text. An array is joined; a dictionary at this depth
    /// (level two) is summarized by its keys rather than recursed into.
    private static func propertyText(_ value: Any?) -> String {
        switch value {
        case let dictionary as [String: Any]:
            return dictionary.keys.sorted().joined(separator: ", ")
        case let array as [Any]:
            return array.map { Self.propertyText($0) }.joined(separator: ", ")
        case let string as String:
            return string
        case .none:
            return ""
        case let other?:
            return String(describing: other)
        }
    }

    /// Reads the exported bytes once per selection, capped, so the preview decision
    /// and the image both work from the same buffer.
    private func loadImageDataIfNeeded() {
        guard let part, case .unavailable = bytes else { return }
        bytes = viewModel.loadExportedBytes(forPart: part)
    }
}
