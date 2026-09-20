import SwiftUI

/// The container itself: every ZIP entry of the package, as a tree, with what the
/// scrub did to each one and an inspector that previews the selected part.
///
/// This is the section a reader reaches for when the question is "what is actually
/// *in* this file" rather than "what did Marcut find in it" -- an embedded object
/// nobody knew was there, a printer-settings blob, a thumbnail of the unredacted
/// first page. The tree is the package as the OPC layer sees it, so a part with no
/// observation at all is still listed.
struct PackageSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel
    @State private var showInspector = true

    private var tree: PackageTreeBuilder.Tree {
        viewModel.packageTree
    }

    var body: some View {
        Group {
            if tree.isEmpty {
                ExplorerEmptyState(
                    systemImage: "shippingbox",
                    title: "No package listing",
                    message: "This report does not carry a package inventory. Re-run Extract Metadata to "
                        + "produce one."
                )
            } else {
                partList
            }
        }
        .inspector(isPresented: $showInspector) {
            PartPreviewView(viewModel: viewModel)
                .inspectorColumnWidth(min: 280, ideal: 360, max: 520)
        }
        .toolbar {
            ToolbarItem {
                Menu {
                    Button("Reveal Scrubbed Output in Finder") { viewModel.openScrubbedOutput() }
                        .disabled(!viewModel.canOpenScrubbedOutput)
                        .accessibilityIdentifier("explorer.package.openScrubbedOutput")
                    Button("Re-inspect Scrubbed Output") {
                        Task { await viewModel.reinspectScrubbedOutput() }
                    }
                    .disabled(!viewModel.canReinspectScrubbedOutput)
                    .accessibilityIdentifier("explorer.package.reinspect")
                } label: {
                    Label("Scrubbed Output", systemImage: "checkmark.seal")
                }
                .accessibilityIdentifier("explorer.package.outputMenu")
            }
            ToolbarItem {
                Button {
                    showInspector.toggle()
                } label: {
                    Label("Details", systemImage: "sidebar.trailing")
                }
                .help("Show or hide the selected part's details")
                .accessibilityIdentifier("explorer.package.toggleInspector")
            }
        }
        .alert(
            "Package Action Unavailable",
            isPresented: Binding(
                get: { viewModel.packageActionMessage != nil },
                set: {
                    if !$0 {
                        viewModel.packageActionMessage = nil
                    }
                }
            )
        ) {
            Button("OK", role: .cancel) {}
                .accessibilityIdentifier("explorer.package.message.ok")
        } message: {
            Text(viewModel.packageActionMessage ?? "")
        }
        .accessibilityIdentifier("explorer.section.package")
    }

    private var partList: some View {
        List(selection: Binding(
            get: { viewModel.selectedPartName },
            set: { viewModel.selectedPartName = $0 }
        )) {
            header
            OutlineGroup(tree.roots, children: \.children) { node in
                // A folder is a display construct, not a ZIP entry: it carries a nil
                // tag so selecting one cannot put a meaningless name in
                // `selectedPartName` and leave the inspector with nothing to show.
                row(node)
                    .tag(node.partName as String?)

            }
        }
        .accessibilityIdentifier("explorer.package.tree")
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("\(tree.parts.count) part(s)").font(.system(size: 13, weight: .semibold))
            Text(viewModel.supportsSnapshots
                ? "Before is the package Marcut read; After is the package it wrote, with the parts it "
                + "removed struck through so what went is still visible."
                : "The package as Marcut read it. An inspect run writes no output, so there is nothing "
                + "to compare it against.")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .listRowSeparator(.hidden)
    }

    @ViewBuilder
    private func row(_ node: PackageTreeBuilder.Node) -> some View {
        let isRemoved = node.diff == .removed
        HStack(spacing: 6) {
            Image(systemName: Self.systemImage(for: node))
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .frame(width: 14)
            Text(node.name)
                .font(.system(size: 12, design: node.isFolder ? .default : .monospaced))
                .strikethrough(isRemoved && viewModel.snapshot == .after)
                .lineLimit(1)
            if let size = node.size {
                Text("\(size) B")
                    .font(.system(size: 10))
                    .foregroundStyle(.secondary)
            }
            if let badge = node.diff.badge {
                Text(badge)
                    .font(.system(size: 9, weight: .medium))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 1)
                    .background(Capsule().fill(Self.badgeColor(node.diff).opacity(0.18)))
            }
            Spacer()
            if let severity = node.severity {
                Circle()
                    .fill(severity.color)
                    .frame(width: 8, height: 8)
                    .help("Most severe observation on this part: \(severity.title)")
            }
        }
        // A removed part is history in After: shown, dimmed and struck through, never
        // silently dropped -- "the scrub deleted this whole part" is a finding.
        .opacity(isRemoved && viewModel.snapshot == .after ? 0.5 : 1)
        .contextMenu {
            if let partName = node.partName {
                Button("Copy Part Name") { viewModel.actions.copy(partName) }
                Button("Show Observations for This Part") {
                    viewModel.revealObservations(forPart: partName)
                }
            }
        }
        .accessibilityIdentifier("explorer.package.node.\(node.id)")
    }

    private static func systemImage(for node: PackageTreeBuilder.Node) -> String {
        if node.isNestedPackage { return "shippingbox.fill" }
        if node.isFolder { return "folder" }
        switch node.kind {
        case .media, .thumbnail: return "photo"
        case .embedding: return "paperclip"
        case .vba, .activeX: return "exclamationmark.triangle"
        case .embeddedFont: return "textformat"
        case .relationships, .contentTypes: return "link"
        case .signature: return "signature"
        case .printerSettings: return "printer"
        case .chart, .diagram: return "chart.bar"
        default: return "doc.text"
        }
    }

    private static func badgeColor(_ diff: PackageTreeBuilder.Diff) -> Color {
        switch diff {
        case .added: .blue
        case .removed: .red
        case .changed: .orange
        case .unchanged: .secondary
        }
    }
}
