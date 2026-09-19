import SwiftUI

/// A label/value pair for `KeyValueGrid`. `isMonospaced` is for hashes, XPaths and
/// part names, where character-level reading matters.
struct KeyValueRow: Identifiable {
    let label: String
    let value: String
    var isMonospaced: Bool = false
    var isCopyable: Bool = false

    var id: String {
        label
    }
}

/// A two-column label/value grid with optional per-row Copy buttons. Used by the
/// Overview's document facts and by the Observations inspector.
struct KeyValueGrid: View {
    let rows: [KeyValueRow]
    var onCopy: ((String) -> Void)?

    var body: some View {
        Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 12, verticalSpacing: 6) {
            ForEach(rows) { row in
                GridRow {
                    Text(row.label)
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(.secondary)
                        .gridColumnAlignment(.leading)
                    HStack(spacing: 6) {
                        Text(row.value.isEmpty ? "—" : row.value)
                            .font(.system(size: 12, design: row.isMonospaced ? .monospaced : .default))
                            .textSelection(.enabled)
                            .lineLimit(4)
                            .fixedSize(horizontal: false, vertical: true)
                        if row.isCopyable, !row.value.isEmpty, let onCopy {
                            Button {
                                onCopy(row.value)
                            } label: {
                                Image(systemName: "doc.on.doc")
                                    .font(.system(size: 10))
                            }
                            .buttonStyle(.borderless)
                            .help("Copy \(row.label)")
                            .accessibilityIdentifier("explorer.copy.\(row.label)")
                        }
                    }
                    .gridColumnAlignment(.leading)
                }
            }
        }
    }
}
