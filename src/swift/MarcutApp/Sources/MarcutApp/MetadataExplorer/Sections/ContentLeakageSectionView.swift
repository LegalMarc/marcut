import SwiftUI

/// Document text that lives somewhere the redaction pass never looked.
///
/// SmartArt and diagram text, chart caches, embedded `altChunk` payloads, nested
/// packages: all of them carry readable prose, and `scanned_by_redaction == false`
/// means that prose went into the output un-redacted even though the body text was
/// handled. That flag is the whole reason this section exists, so it is a warning
/// icon in the table rather than a column a reader has to interpret.
///
/// Excerpts are rendered as plain `Text` and nothing else -- never markup, never a
/// web view (plan risk R10): this is the one section whose content is document
/// *body text*, the most attacker-controlled bytes in the whole inventory.
struct ContentLeakageSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel

    @State private var selection: Set<String> = []
    @State private var sortOrder: [KeyPathComparator<InventoryContentLeak>] = [
        KeyPathComparator(\InventoryContentLeak.scannedSortKey, order: .forward),
    ]

    private var rows: [InventoryContentLeak] {
        viewModel.filteredContentLeaks
    }

    var body: some View {
        Group {
            if rows.isEmpty {
                ExplorerEmptyState(
                    systemImage: "text.magnifyingglass",
                    title: viewModel.criteria.query.isEmpty ? "No content leakage recorded" : "No matches",
                    message: viewModel.criteria.query.isEmpty
                        ? "This section lists document text the redaction pass does not reach: SmartArt and "
                            + "diagram text, chart data caches, embedded altChunk documents and text inside "
                            + "nested packages. An empty list means none were found in the parts that could "
                            + "be read -- a part too large or unreadable to scan is reported under Warnings "
                            + "instead."
                        : "No content-leakage entry matches the current search."
                )
            } else {
                table
                    .inspector(isPresented: .constant(true)) {
                        excerptInspector
                            .inspectorColumnWidth(min: 260, ideal: 320, max: 460)
                    }
            }
        }
        .accessibilityIdentifier("explorer.section.contentLeakage")
    }

    private var table: some View {
        Table(viewModel.sortedContentLeaks(order: sortOrder), selection: $selection, sortOrder: $sortOrder) {
            TableColumn("Kind", value: \.kind) { leak in
                Text(leak.kind).font(.system(size: 11))
            }
            .width(min: 100, ideal: 140)

            TableColumn("Part", value: \.partSortKey) { leak in
                Text(leak.part ?? "—")
                    .font(.system(size: 11, design: .monospaced))
                    .lineLimit(1)
                    .truncationMode(.head)
            }
            .width(min: 120, ideal: 200)

            TableColumn("Chars", value: \.charCount) { leak in
                Text(leak.chars.map(String.init) ?? "—").font(.system(size: 11))
            }
            .width(min: 60, ideal: 70)

            TableColumn("Redaction", value: \.scannedSortKey) { leak in
                HStack(spacing: 4) {
                    Image(systemName: leak.scannedByRedaction ? "checkmark.circle" : "exclamationmark.triangle.fill")
                        .font(.system(size: 10))
                        .foregroundStyle(leak.scannedByRedaction ? Color.green : Color.orange)
                    Text(leak.scannedByRedaction ? "Scanned" : "Not scanned")
                        .font(.system(size: 11))
                }
                .help(leak.scannedByRedaction
                    ? "This text went through the redaction pass."
                    : "This text was NOT scanned for PII; it reaches the output as written.")
            }
            .width(min: 110, ideal: 130)

            TableColumn("Action", value: \.actionSortKey) { leak in
                ActionBadge(action: leak.action)
            }
            .width(min: 96, ideal: 110)
        }
        .accessibilityIdentifier("explorer.contentLeakage.table")
    }

    private var selectedLeak: InventoryContentLeak? {
        guard selection.count == 1, let id = selection.first else { return nil }
        return rows.first { $0.id == id }
    }

    private var excerptInspector: some View {
        Group {
            if let leak = selectedLeak {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        HStack(spacing: 8) {
                            Text(leak.kind).font(.system(size: 12, weight: .semibold))
                            ActionBadge(action: leak.action)
                        }
                        KeyValueGrid(
                            rows: [
                                KeyValueRow(label: "Part", value: leak.part ?? "", isMonospaced: true,
                                            isCopyable: true),
                                KeyValueRow(label: "Source", value: leak.source, isMonospaced: true),
                                KeyValueRow(label: "Characters", value: leak.chars.map(String.init) ?? ""),
                                KeyValueRow(
                                    label: "Scanned by redaction",
                                    value: leak.scannedByRedaction ? "yes" : "no — reaches the output as written"
                                ),
                            ],
                            onCopy: viewModel.actions.copy
                        )
                        if let excerpt = leak.excerpt, !excerpt.isEmpty {
                            VStack(alignment: .leading, spacing: 4) {
                                Text("Excerpt")
                                    .font(.system(size: 11, weight: .semibold))
                                    .foregroundStyle(.secondary)
                                // Plain text only. This is document body text from
                                // an untrusted file; it is never interpreted.
                                Text(excerpt)
                                    .font(.system(size: 11, design: .monospaced))
                                    .textSelection(.enabled)
                                    .fixedSize(horizontal: false, vertical: true)
                                Button("Copy Excerpt") { viewModel.actions.copy(excerpt) }
                                    .buttonStyle(.bordered)
                                    .controlSize(.small)
                            }
                        }
                    }
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            } else {
                VStack(spacing: 6) {
                    Text("Select one entry to read its excerpt.")
                        .font(.system(size: 12))
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                }
                .padding(20)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .accessibilityIdentifier("explorer.contentLeakage.inspector")
    }
}

extension InventoryContentLeak {
    var partSortKey: String { part ?? "" }
    var charCount: Int { chars ?? 0 }
    /// Unscanned first: that is the row a reader is looking for.
    var scannedSortKey: Int { scannedByRedaction ? 1 : 0 }
    var actionSortKey: String { action.title }
}
