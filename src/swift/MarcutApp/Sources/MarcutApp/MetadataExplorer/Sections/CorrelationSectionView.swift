import SwiftUI

/// The identifiers that would let someone tie this document to another one: GUIDs,
/// rsids, paragraph ids, tenant ids.
///
/// Individually meaningless; collectively they are what makes two documents
/// provably the same origin. Cross-document correlation itself is deferred (plan D3
/// -- the inventory exposes the identifiers, a future phase compares them across
/// documents), which the header says rather than implying this section already does
/// the comparing.
struct CorrelationSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel

    @State private var sortOrder: [KeyPathComparator<InventoryCorrelationID>] = [
        KeyPathComparator(\InventoryCorrelationID.kind, order: .forward),
    ]

    private var rows: [InventoryCorrelationID] {
        viewModel.filteredCorrelationIDs
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            if rows.isEmpty {
                ExplorerEmptyState(
                    systemImage: "link",
                    title: viewModel.criteria.query.isEmpty ? "No correlation identifiers" : "No matches",
                    message: viewModel.criteria.query.isEmpty
                        ? "This document carries no document GUID, revision-save id or other cross-document "
                            + "identifier."
                        : "No correlation identifier matches the current search."
                )
            } else {
                table
            }
        }
        .accessibilityIdentifier("explorer.section.correlation")
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("\(rows.count) identifier(s)").font(.system(size: 13, weight: .semibold))
            Text("Marcut lists these; it does not compare them across documents. Matching two documents by "
                + "their identifiers is a later phase.")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Text("The Before/After picker does not narrow this list: the inventory carries no link from an "
                + "observation to a correlation identifier, so there is no data path to tell which side of "
                + "the scrub an identifier belongs to.")

                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(14)
    }

    private var table: some View {
        Table(viewModel.sortedCorrelationIDs(order: sortOrder), sortOrder: $sortOrder) {
            TableColumn("Kind", value: \.kind) { row in
                Text(row.kind).font(.system(size: 11))
            }
            .width(min: 110, ideal: 150)

            TableColumn("Value", value: \.value) { row in
                Text(row.value)
                    .font(.system(size: 11, design: .monospaced))
                    .textSelection(.enabled)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
            .width(min: 180, ideal: 300)

            TableColumn("Sources", value: \.sourceCount) { row in
                Text("\(row.sources.count)")
                    .font(.system(size: 11))
                    .help(row.sources.joined(separator: "\n"))
            }
            .width(min: 60, ideal: 70)

            TableColumn("") { row in
                Button("Copy") { viewModel.actions.copy(row.value) }
                    .buttonStyle(.borderless)
                    .font(.system(size: 11))
            }
            .width(min: 60, ideal: 70)
        }
        .accessibilityIdentifier("explorer.correlation.table")
    }
}

extension InventoryCorrelationID {
    var sourceCount: Int { sources.count }
}
