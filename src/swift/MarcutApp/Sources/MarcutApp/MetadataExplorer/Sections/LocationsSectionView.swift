import SwiftUI

/// Every filesystem path, UNC share and URL the document carries, plus the
/// usernames and hostnames Python derived from them.
///
/// A path is often the most identifying thing in a DOCX: `C:\Users\jsmith\...`
/// names a person and a machine even when every author field is blank, which is why
/// the distinct hosts and usernames are summarized above the table rather than left
/// to be spotted row by row.
struct LocationsSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel

    @State private var sortOrder: [KeyPathComparator<InventoryLocation>] = [
        KeyPathComparator(\InventoryLocation.kindSortKey, order: .forward),
    ]

    private var locations: [InventoryLocation] {
        viewModel.filteredLocations
    }

    var body: some View {
        Group {
            if locations.isEmpty {
                ExplorerEmptyState(
                    systemImage: "folder",
                    title: viewModel.criteria.query.isEmpty ? "No paths or URLs" : "No matching locations",
                    message: viewModel.criteria.query.isEmpty
                        ? "No filesystem path, network share, template path or URL was found in this document."
                        : "No location matches the current search."
                )
            } else {
                VStack(alignment: .leading, spacing: 0) {
                    summary
                    Divider()
                    table
                }
            }
        }
        .accessibilityIdentifier("explorer.section.locations")
    }

    private var summary: some View {
        let derived = viewModel.locationSummary
        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 16) {
                summaryPill(
                    "Hosts", values: derived.hosts, systemImage: "network"
                )
                summaryPill(
                    "Usernames", values: derived.usernames, systemImage: "person.crop.circle"
                )
                Spacer()
            }
            Text("\(locations.count) location(s) across \(viewModel.locationsByKind.count) kind(s)")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
        }
        .padding(14)
    }

    private func summaryPill(_ title: String, values: [String], systemImage: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Label("\(title) (\(values.count))", systemImage: systemImage)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(.secondary)
            Text(values.isEmpty ? "none derived" : values.joined(separator: ", "))
                .font(.system(size: 12, design: .monospaced))
                .textSelection(.enabled)
                .lineLimit(2)
        }
        .frame(maxWidth: 320, alignment: .leading)
    }

    private var table: some View {
        Table(
            viewModel.sortedLocations(order: sortOrder), selection: $viewModel.selectedLocationIDs,
            sortOrder: $sortOrder
        ) {
            TableColumn("Value", value: \.value) { location in
                Text(location.value)
                    .font(.system(size: 11, design: .monospaced))
                    .textSelection(.enabled)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
            .width(min: 180, ideal: 280)

            TableColumn("Kind", value: \.kindSortKey) { location in
                Label(location.kind.title, systemImage: location.kind.systemImage)
                    .font(.system(size: 11))
            }
            .width(min: 110, ideal: 130)

            TableColumn("Username", value: \.usernameSortKey) { location in
                Text(location.derivedUsername ?? "—").font(.system(size: 11))
            }
            .width(min: 90, ideal: 110)

            TableColumn("Host", value: \.hostSortKey) { location in
                Text(location.derivedHost ?? "—").font(.system(size: 11))
            }
            .width(min: 90, ideal: 120)

            TableColumn("Sources", value: \.sourceCount) { location in
                Text("\(location.sources.count)")
                    .font(.system(size: 11))
                    .help(location.sources.joined(separator: "\n"))
            }
            .width(min: 60, ideal: 70)

            TableColumn("") { location in
                HStack(spacing: 6) {
                    Button("Copy") { viewModel.actions.copy(location.value) }
                        .buttonStyle(.borderless)
                        .font(.system(size: 11))
                    Button("Reveal") { reveal(location) }
                        .buttonStyle(.borderless)
                        .font(.system(size: 11))
                        .disabled(observationID(for: location) == nil)
                }
            }
            .width(min: 110, ideal: 120)
        }
        .contextMenu(forSelectionType: String.self) { ids in
            let selected = locations.filter { ids.contains($0.id) }
            Button("Copy Value") {
                viewModel.actions.copy(selected.map(\.value).joined(separator: "\n"))
            }
            .disabled(selected.isEmpty)
        }
        .accessibilityIdentifier("explorer.locations.table")
    }

    /// The first observation that references this location, which is what Reveal
    /// lands on.
    private func observationID(for location: InventoryLocation) -> String? {
        viewModel.inventory?.observations.first { $0.locationRefs.contains(location.id) }?.id
    }

    private func reveal(_ location: InventoryLocation) {
        guard let id = observationID(for: location) else { return }
        viewModel.revealObservation(id: id)
    }
}

extension InventoryLocation {
    var kindSortKey: String { kind.title }
    var usernameSortKey: String { derivedUsername ?? "" }
    var hostSortKey: String { derivedHost ?? "" }
    var sourceCount: Int { sources.count }
}
