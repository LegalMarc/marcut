import SwiftUI

/// The sortable observation table with a trailing inspector for the selected row.
///
/// The table is the explorer's workhorse: every other section's reveal lands here,
/// and the toolbar's search and facet menus filter exactly this list.
struct ObservationsSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel
    @State private var sortOrder: [KeyPathComparator<InventoryObservation>] = [
        KeyPathComparator(\InventoryObservation.severityRank, order: .forward),
    ]
    @State private var showInspector = true

    private var rows: [InventoryObservation] {
        viewModel.filteredObservations.sorted(using: sortOrder)
    }

    var body: some View {
        Table(rows, selection: $viewModel.selectedObservationIDs, sortOrder: $sortOrder) {
            TableColumn("Severity", value: \.severityRank) { observation in
                SeverityBadge(severity: observation.severity)
            }
            .width(min: 84, ideal: 96)

            TableColumn("Category", value: \.categorySortKey) { observation in
                Text(observation.category.title).font(.system(size: 12))
            }
            .width(min: 110, ideal: 130)

            TableColumn("Surface", value: \.surface) { observation in
                Text(observation.surface).font(.system(size: 12)).lineLimit(1)
            }
            .width(min: 110, ideal: 150)

            TableColumn("Part", value: \.partSortKey) { observation in
                Text(observation.part ?? "—")
                    .font(.system(size: 11, design: .monospaced))
                    .lineLimit(1)
                    .truncationMode(.head)
            }
            .width(min: 120, ideal: 180)

            TableColumn("Action", value: \.actionSortKey) { observation in
                ActionBadge(action: observation.action)
            }
            .width(min: 96, ideal: 110)

            TableColumn("Setting", value: \.settingSortKey) { observation in
                Text(observation.setting ?? "—")
                    .font(.system(size: 11, design: .monospaced))
                    .lineLimit(1)
            }
            .width(min: 120, ideal: 170)

            TableColumn("Before", value: \.beforeText) { observation in
                Text(observation.beforeText).font(.system(size: 12)).lineLimit(1)
            }
            .width(min: 100, ideal: 170)

            TableColumn("After", value: \.afterText) { observation in
                Text(observation.afterText).font(.system(size: 12)).lineLimit(1)
            }
            .width(min: 100, ideal: 150)
        }
        .contextMenu(forSelectionType: String.self) { ids in
            contextMenu(for: ids)
        }
        .inspector(isPresented: $showInspector) {
            ObservationInspector(viewModel: viewModel)
                .inspectorColumnWidth(min: 260, ideal: 320, max: 460)
        }
        .toolbar {
            ToolbarItem {
                Button {
                    showInspector.toggle()
                } label: {
                    Label("Details", systemImage: "sidebar.trailing")
                }
                .help("Show or hide the observation details")
                .accessibilityIdentifier("explorer.observations.toggleInspector")
            }
        }
        .accessibilityIdentifier("explorer.section.observations")
    }

    @ViewBuilder
    private func contextMenu(for ids: Set<String>) -> some View {
        let selected = viewModel.inventory?.observations.filter { ids.contains($0.id) } ?? []
        Button("Copy Value") {
            let text = selected
                .map { $0.beforeText.isEmpty ? $0.afterText : $0.beforeText }
                .filter { !$0.isEmpty }
                .joined(separator: "\n")
            viewModel.actions.copy(text)
        }
        .disabled(selected.isEmpty)

        if let part = selected.first?.part, selected.count == 1 {
            Button("Reveal Part") { viewModel.reveal(part: part) }
        }

        if let setting = selected.first?.setting, selected.count == 1 {
            Button("Jump to Setting") { viewModel.jumpToSetting(setting) }
        }
    }
}

/// The trailing detail pane for the single selected observation.
private struct ObservationInspector: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel

    var body: some View {
        Group {
            if let observation = viewModel.selectedObservation {
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        HStack(spacing: 8) {
                            SeverityBadge(severity: observation.severity)
                            ActionBadge(action: observation.action)
                        }
                        if let explanation = observation.explanation, !explanation.isEmpty {
                            Text(explanation)
                                .font(.system(size: 12))
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        KeyValueGrid(
                            rows: detailRows(observation),
                            onCopy: viewModel.actions.copy
                        )
                        if !observation.evidence.isEmpty {
                            VStack(alignment: .leading, spacing: 4) {
                                Text("Evidence")
                                    .font(.system(size: 11, weight: .semibold))
                                    .foregroundStyle(.secondary)
                                ForEach(Array(observation.evidence.enumerated()), id: \.offset) { _, line in
                                    Text(line)
                                        .font(.system(size: 11, design: .monospaced))
                                        .textSelection(.enabled)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                            }
                        }
                        if let setting = observation.setting {
                            Button {
                                viewModel.jumpToSetting(setting)
                            } label: {
                                Label("Jump to Setting", systemImage: "arrow.right.circle")
                            }
                            .buttonStyle(.bordered)
                            .accessibilityIdentifier("explorer.observations.jumpToSetting")
                        }
                    }
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            } else {
                VStack(spacing: 6) {
                    Image(systemName: "sidebar.trailing")
                        .font(.system(size: 20))
                        .foregroundStyle(.secondary)
                    Text("Select one observation to see its details.")
                        .font(.system(size: 12))
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                }
                .padding(20)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .accessibilityIdentifier("explorer.observations.inspector")
    }

    private func detailRows(_ observation: InventoryObservation) -> [KeyValueRow] {
        var rows: [KeyValueRow] = [
            KeyValueRow(label: "Category", value: observation.category.title),
            KeyValueRow(label: "Surface", value: observation.surface),
            KeyValueRow(label: "Probe", value: observation.probeID, isMonospaced: true),
            KeyValueRow(label: "Part", value: observation.part ?? "—", isMonospaced: true, isCopyable: true),
        ]
        if let locator = observation.locator {
            rows.append(KeyValueRow(
                label: "Locator (\(locator.kind.rawValue))",
                value: locator.value,
                isMonospaced: true,
                isCopyable: true
            ))
            if let nested = locator.nestedPath {
                rows.append(KeyValueRow(label: "Nested", value: nested, isMonospaced: true, isCopyable: true))
            }
        }
        rows.append(KeyValueRow(label: "Before", value: observation.beforeText, isCopyable: true))
        rows.append(KeyValueRow(label: "After", value: observation.afterText, isCopyable: true))
        if let count = observation.count {
            rows.append(KeyValueRow(label: "Occurrences", value: "\(count)"))
        }
        if let setting = observation.setting {
            let enabled = observation.settingEnabled.map { $0 ? "on" : "off" } ?? "unknown"
            rows.append(KeyValueRow(label: "Setting", value: "\(setting) (\(enabled))", isMonospaced: true))
        }
        return rows
    }
}

extension InventoryObservation {
    /// Sort key that orders critical first. `InventorySeverity.order` is already
    /// descending-severity (critical = 0, unknown = 5), which is exactly the
    /// ascending sort a `Table` column defaults to, so this is a direct pass-through
    /// rather than a negation -- negating it would put `.info`/`.unknown` on top.
    var severityRank: Int {
        severity.order
    }

    var categorySortKey: String {
        category.title
    }

    var actionSortKey: String {
        action.title
    }

    var partSortKey: String {
        part ?? ""
    }

    var settingSortKey: String {
        setting ?? ""
    }
}
