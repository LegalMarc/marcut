import SwiftUI

/// The explorer window's root: a grouped sidebar, a filtering toolbar and one
/// section view at a time.
///
/// Deliberately no `WKWebView` and no HTML anywhere in this hierarchy (plan risk
/// R10): every value rendered here comes from the decoded inventory as a Swift
/// `String` placed in a `Text`, so a hostile document's metadata cannot execute or
/// lay out anything.
struct MetadataExplorerView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel
    let store: MetadataInventoryStore
    @State private var columnVisibility: NavigationSplitViewVisibility = .all

    var body: some View {
        NavigationSplitView(columnVisibility: $columnVisibility) {
            sidebar
        } detail: {
            detail
                .toolbar { toolbarContent }
        }
        .navigationTitle(viewModel.documentName)
        // Which run produced this inventory: "Inspection", "Scrub", or the S4
        // "Verification" re-inspection of a scrubbed output. Two explorer windows on
        // the same document otherwise look identical.
        .navigationSubtitle(viewModel.recordKind.title)

        .sheet(
            isPresented: Binding(
                get: { viewModel.recommendedScrub != nil },
                set: {
                    if !$0 {
                        viewModel.recommendedScrub = nil
                    }
                }
            )
        ) {
            RecommendedScrubSheet(viewModel: viewModel)
        }
        .alert(
            "Setting Not Available",
            isPresented: Binding(
                get: { viewModel.settingUnavailableMessage != nil },
                set: {
                    if !$0 {
                        viewModel.settingUnavailableMessage = nil
                    }
                }
            )
        ) {
            Button("OK", role: .cancel) {}
                .accessibilityIdentifier("explorer.settingUnavailable.ok")
        } message: {
            Text(viewModel.settingUnavailableMessage ?? "")
        }
        .alert(
            "Cannot Show Observation",
            isPresented: Binding(
                get: { viewModel.revealUnavailableMessage != nil },
                set: {
                    if !$0 {
                        viewModel.revealUnavailableMessage = nil
                    }
                }
            )
        ) {
            Button("OK", role: .cancel) {}
                .accessibilityIdentifier("explorer.revealUnavailable.ok")
        } message: {
            Text(viewModel.revealUnavailableMessage ?? "")
        }
        .task {
            if !viewModel.isLoaded {
                await viewModel.load(from: store)
            }
        }
        .onReceive(store.$lastInvalidatedBody.dropFirst()) { id in
            Task { await viewModel.reloadIfInvalidated(id, from: store) }
        }
    }

    // MARK: Sidebar

    private var sidebar: some View {
        List(selection: Binding(
            get: { viewModel.section },
            set: { viewModel.section = $0 ?? .overview }
        )) {
            ForEach(ExplorerSectionGroup.allCases) { group in
                Section(group.title) {
                    ForEach(ExplorerSection.sections(in: group)) { section in
                        sidebarRow(section)
                            .tag(section)
                    }
                }
            }
        }
        .listStyle(.sidebar)
        .navigationSplitViewColumnWidth(min: 190, ideal: 210, max: 280)
        .accessibilityIdentifier("explorer.sidebar")
    }

    private func sidebarRow(_ section: ExplorerSection) -> some View {
        HStack(spacing: 6) {
            Label(section.title, systemImage: section.systemImage)
                .font(.system(size: 12))
            Spacer()
            if let count = viewModel.count(for: section), count > 0 {
                Text("\(count)")
                    .font(.system(size: 10, weight: .medium))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 1)
                    .background(Capsule().fill(Color.secondary.opacity(0.18)))
            }
        }
        .accessibilityIdentifier("explorer.sidebar.\(section.rawValue)")
    }

    // MARK: Detail

    @ViewBuilder
    private var detail: some View {
        switch viewModel.state {
        case .loading:
            ProgressView("Loading inventory…")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        case let .failed(message):
            ExplorerEmptyState(
                systemImage: "exclamationmark.triangle",
                title: "Inventory unavailable",
                message: message
            )
        case let .loaded(inventory):
            sectionView(inventory)
        }
    }

    @ViewBuilder
    private func sectionView(_ inventory: MetadataInventory) -> some View {
        switch viewModel.section {
        case .overview:
            if let overview = viewModel.overview {
                OverviewSectionView(viewModel: viewModel, overview: overview)
            }
        case .observations:
            ObservationsSectionView(viewModel: viewModel)
        case .warnings:
            WarningsSectionView(viewModel: viewModel, warnings: inventory.warnings)
        case .residualsIntegrity:
            ResidualsIntegritySectionView(
                viewModel: viewModel,
                residuals: inventory.residuals,
                integrity: inventory.integrity
            )
        case .identities:
            IdentitiesSectionView(viewModel: viewModel)
        case .timeline:
            TimelineSectionView(viewModel: viewModel)
        case .locations:
            LocationsSectionView(viewModel: viewModel)
        case .software:
            SoftwareSectionView(viewModel: viewModel)
        case .correlation:
            CorrelationSectionView(viewModel: viewModel)
        case .lineage:
            LineageSectionView(viewModel: viewModel)
        case .contentLeakage:
            ContentLeakageSectionView(viewModel: viewModel)
        case .package:
            PackageSectionView(viewModel: viewModel)
        case .sessions:
            SessionsSectionView(viewModel: viewModel)
        }
    }

    // MARK: Toolbar

    @ToolbarContentBuilder
    private var toolbarContent: some ToolbarContent {
        ToolbarItem(placement: .navigation) {
            TextField("Search", text: $viewModel.criteria.query)
                .textFieldStyle(.plain)
                .frame(width: 200)
                .accessibilityIdentifier("explorer.search")
        }

        ToolbarItem {
            filterMenu
        }

        if viewModel.supportsSnapshots {
            ToolbarItem {
                Picker("Snapshot", selection: $viewModel.snapshot) {
                    ForEach(InventoryFilter.Snapshot.allCases) { snapshot in
                        Text(snapshot.title).tag(snapshot)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(width: 150)
                .accessibilityIdentifier("explorer.snapshot")
            }
        }

        ToolbarItem {
            actionsMenu
        }
    }

    private var filterMenu: some View {
        Menu {
            facetMenu("Severity", values: viewModel.availableSeverities, titles: \.title, set: \.severities)
            facetMenu("Category", values: viewModel.availableCategories, titles: \.title, set: \.categories)
            facetMenu("Action", values: viewModel.availableActions, titles: \.title, set: \.actions)
            facetMenu("Part", values: viewModel.availableParts, titles: { $0 }, set: \.parts)
            Divider()
            Button("Clear Filters") { viewModel.criteria.clear() }
                .disabled(viewModel.criteria.isEmpty)
        } label: {
            Label(
                viewModel.criteria.isEmpty ? "Filter" : "Filter (\(viewModel.criteria.activeDimensionCount))",
                systemImage: "line.3.horizontal.decrease.circle"
            )
        }
        .accessibilityIdentifier("explorer.filters")
    }

    /// One multi-select submenu with a checkmark per selected value, writing through
    /// to a `Set` on the criteria.
    private func facetMenu<Value: Hashable>(
        _ title: String,
        values: [Value],
        titles: @escaping (Value) -> String,
        set keyPath: WritableKeyPath<InventoryFilter.Criteria, Set<Value>>
    ) -> some View {
        Menu(title) {
            ForEach(values, id: \.self) { value in
                Button {
                    if viewModel.criteria[keyPath: keyPath].contains(value) {
                        viewModel.criteria[keyPath: keyPath].remove(value)
                    } else {
                        viewModel.criteria[keyPath: keyPath].insert(value)
                    }
                } label: {
                    if viewModel.criteria[keyPath: keyPath].contains(value) {
                        Label(titles(value), systemImage: "checkmark")
                    } else {
                        Text(titles(value))
                    }
                }
            }
            if values.isEmpty {
                Text("None in this inventory").foregroundStyle(.secondary)
            }
        }
    }

    private var actionsMenu: some View {
        Menu {
            Button("Open HTML Report") { viewModel.actions.openHTMLReport() }
            Button("Save HTML + JSON…") { viewModel.actions.saveHTMLReport() }
            Button("Share HTML Report…") { viewModel.actions.shareHTMLReport() }
            Divider()
            Button("Export Inventory JSON…") { viewModel.actions.exportJSON() }
            Divider()
            Button("Scrub with Recommended Settings…") {
                viewModel.requestRecommendedScrub()
            }
            .disabled(!viewModel.canScrubWithRecommendedSettings)
            .accessibilityIdentifier("explorer.actions.recommendedScrub")
            Divider()
            Button("Burn Report", role: .destructive) { viewModel.actions.burn() }
        } label: {
            Label("Actions", systemImage: "ellipsis.circle")
        }
        .accessibilityIdentifier("explorer.actions")
    }
}
