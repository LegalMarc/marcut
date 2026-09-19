import SwiftUI

/// Where the anchor of one diagram row is, keyed by
/// `"identity:<id>"` / `"part:<name>"`.
struct IdentityAnchorKey: PreferenceKey {
    static var defaultValue: [String: Anchor<CGRect>] = [:]

    static func reduce(value: inout [String: Anchor<CGRect>], nextValue: () -> [String: Anchor<CGRect>]) {
        value.merge(nextValue()) { _, new in new }
    }
}

/// Who the document names, and where each of those names was found.
///
/// Two halves, both fed by `IdentityLinker.Graph`: a bipartite diagram (identities
/// on the left grouped by kind, the package parts they were observed in on the
/// right, curves between them) and a table underneath. The table is not a
/// consolation prize -- it is the accessibility path and the one that supports Copy
/// and Reveal, which is why the diagram is `accessibilityHidden` and carries no
/// actions the table does not.
struct IdentitiesSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel

    @State private var hoveredIdentityID: String?
    @State private var hoveredPart: String?
    @State private var sortOrder: [KeyPathComparator<IdentityLinker.Node>] = [
        KeyPathComparator(\IdentityLinker.Node.kindSortKey, order: .forward),
    ]

    private var graph: IdentityLinker.Graph {
        viewModel.identityGraph
    }

    var body: some View {
        Group {
            if graph.isEmpty {
                ExplorerEmptyState(
                    systemImage: "person.2",
                    title: viewModel.criteria.query.isEmpty ? "No identities" : "No matching identities",
                    message: viewModel.criteria.query.isEmpty
                        ? "No person, email address, username, organization or device identifier was found in "
                            + "this document's metadata."
                        : "No identity matches the current search."
                )
            } else {
                VSplitView {
                    diagram
                    identityTable
                }
            }
        }
        .accessibilityIdentifier("explorer.section.identities")
    }

    // MARK: Diagram

    private var diagram: some View {
        ScrollView {
            HStack(alignment: .top, spacing: 120) {
                identityColumn
                sourceColumn
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlayPreferenceValue(IdentityAnchorKey.self) { anchors in
                GeometryReader { proxy in
                    BipartiteLinkView(segments: segments(anchors: anchors, in: proxy))
                }
            }
        }
        .frame(minHeight: 200)
    }

    private var identityColumn: some View {
        VStack(alignment: .leading, spacing: 14) {
            columnHeader("Identities", count: graph.nodes.count)
            ForEach(graph.nodesByKind, id: \.kind) { group in
                VStack(alignment: .leading, spacing: 5) {
                    Label(group.kind.title, systemImage: group.kind.systemImage)
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.secondary)
                    ForEach(group.nodes) { node in
                        identityChip(node)
                    }
                }
            }
            if !graph.heuristicLinks.isEmpty {
                Label(
                    "Dotted links are a Marcut guess: a username matching an email's local part. "
                        + "Not a statement from the document.",
                    systemImage: "questionmark.circle"
                )
                .font(.system(size: 10))
                .foregroundStyle(.secondary)
                .frame(maxWidth: 240, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(width: 260, alignment: .leading)
    }

    private func identityChip(_ node: IdentityLinker.Node) -> some View {
        let isLit = isIdentityLit(node.id)
        return Button {
            viewModel.selectedIdentityIDs = [node.id]
            viewModel.selectedSourcePart = nil
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text(node.value.isEmpty ? "(empty)" : node.value)
                    .font(.system(size: 12, weight: .medium))
                    .lineLimit(1)
                HStack(spacing: 5) {
                    SeverityBadge(severity: node.severity)
                    if node.confidence == .derived {
                        Text("derived")
                            .font(.system(size: 9))
                            .foregroundStyle(.secondary)
                    }
                    if node.isUnlinked {
                        Text("no observation")
                            .font(.system(size: 9))
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 9)
            .padding(.vertical, 6)
            .background(
                RoundedRectangle(cornerRadius: 8)
                    .fill(isLit ? Color.accentColor.opacity(0.16) : Color.secondary.opacity(0.07))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .stroke(isLit ? Color.accentColor : Color.secondary.opacity(0.18), lineWidth: 1)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering in
            hoveredIdentityID = hovering ? node.id : (hoveredIdentityID == node.id ? nil : hoveredIdentityID)
        }
        .anchorPreference(key: IdentityAnchorKey.self, value: .bounds) { ["identity:\(node.id)": $0] }
        .accessibilityIdentifier("explorer.identity.\(node.id)")
    }

    private var sourceColumn: some View {
        VStack(alignment: .leading, spacing: 8) {
            columnHeader("Observed in", count: graph.groups.count)
            ForEach(graph.groups) { group in
                sourceChip(group)
            }
        }
        .frame(width: 300, alignment: .leading)
    }

    private func sourceChip(_ group: IdentityLinker.SourceGroup) -> some View {
        let isLit = isPartLit(group.part)
        return Button {
            viewModel.reveal(sourcePart: group.part)
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text(group.title)
                    .font(.system(size: 11, design: .monospaced))
                    .lineLimit(1)
                    .truncationMode(.head)
                Text("\(group.observationIDs.count) observation(s)")
                    .font(.system(size: 10))
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 9)
            .padding(.vertical, 6)
            .background(
                RoundedRectangle(cornerRadius: 8)
                    .fill(isLit ? Color.accentColor.opacity(0.16) : Color.secondary.opacity(0.07))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .stroke(isLit ? Color.accentColor : Color.secondary.opacity(0.18), lineWidth: 1)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering in
            hoveredPart = hovering ? group.part : (hoveredPart == group.part ? nil : hoveredPart)
        }
        .anchorPreference(key: IdentityAnchorKey.self, value: .bounds) { ["part:\(group.part)": $0] }
        .accessibilityIdentifier("explorer.identitySource.\(group.part)")
    }

    private func columnHeader(_ title: String, count: Int) -> some View {
        HStack(spacing: 6) {
            Text(title).font(.system(size: 12, weight: .semibold))
            Text("\(count)").font(.system(size: 11)).foregroundStyle(.secondary)
        }
    }

    // MARK: Link geometry

    /// Resolves the captured anchors into curve endpoints. Rows the layout has not
    /// measured yet are simply skipped, so a link never lands at the origin.
    private func segments(anchors: [String: Anchor<CGRect>], in proxy: GeometryProxy) -> [BipartiteSegment] {
        var segments: [BipartiteSegment] = []
        for link in graph.links {
            guard let left = anchors["identity:\(link.identityID)"],
                  let right = anchors["part:\(link.part)"]
            else { continue }
            let leftFrame = proxy[left]
            let rightFrame = proxy[right]
            segments.append(BipartiteSegment(
                id: link.id,
                from: CGPoint(x: leftFrame.maxX, y: leftFrame.midY),
                to: CGPoint(x: rightFrame.minX, y: rightFrame.midY),
                isHighlighted: isIdentityLit(link.identityID) || isPartLit(link.part),
                color: .accentColor
            ))
        }
        for link in graph.heuristicLinks {
            guard let from = anchors["identity:\(link.fromIdentityID)"],
                  let to = anchors["identity:\(link.toIdentityID)"]
            else { continue }
            let fromFrame = proxy[from]
            let toFrame = proxy[to]
            segments.append(BipartiteSegment(
                id: link.id,
                from: CGPoint(x: fromFrame.minX, y: fromFrame.midY),
                to: CGPoint(x: toFrame.minX, y: toFrame.midY),
                isHighlighted: isIdentityLit(link.fromIdentityID) || isIdentityLit(link.toIdentityID),
                isHeuristic: true,
                color: .purple
            ))
        }
        return segments
    }

    private func isIdentityLit(_ identityID: String) -> Bool {
        if hoveredIdentityID == identityID || viewModel.selectedIdentityIDs.contains(identityID) {
            return true
        }
        if let hoveredPart, graph.identityIDs(forPart: hoveredPart).contains(identityID) {
            return true
        }
        if let selectedPart = viewModel.selectedSourcePart,
           graph.identityIDs(forPart: selectedPart).contains(identityID)
        {
            return true
        }
        return false
    }

    private func isPartLit(_ part: String) -> Bool {
        if hoveredPart == part || viewModel.selectedSourcePart == part {
            return true
        }
        if let hoveredIdentityID, graph.parts(forIdentity: hoveredIdentityID).contains(part) {
            return true
        }
        return viewModel.selectedIdentityIDs.contains { graph.parts(forIdentity: $0).contains(part) }
    }

    // MARK: Table

    private var identityTable: some View {
        Table(viewModel.sortedIdentityNodes(order: sortOrder), selection: $viewModel.selectedIdentityIDs,
              sortOrder: $sortOrder)
        {
            TableColumn("Identity", value: \.value) { node in
                Text(node.value.isEmpty ? "(empty)" : node.value)
                    .font(.system(size: 12))
                    .textSelection(.enabled)
            }
            .width(min: 140, ideal: 200)

            TableColumn("Kind", value: \.kindSortKey) { node in
                Label(node.kind.title, systemImage: node.kind.systemImage)
                    .font(.system(size: 11))
            }
            .width(min: 100, ideal: 120)

            TableColumn("Roles", value: \.rolesSortKey) { node in
                Text(node.roles.isEmpty ? "—" : node.roles.joined(separator: ", "))
                    .font(.system(size: 11))
                    .lineLimit(1)
            }
            .width(min: 100, ideal: 140)

            TableColumn("Confidence", value: \.confidenceSortKey) { node in
                Text(node.confidence.title).font(.system(size: 11))
            }
            .width(min: 80, ideal: 90)

            TableColumn("Appears in", value: \.partCount) { node in
                Text("\(node.parts.count) part(s)")
                    .font(.system(size: 11))
                    .foregroundStyle(node.parts.isEmpty ? Color.secondary : Color.primary)
            }
            .width(min: 90, ideal: 100)

            TableColumn("") { node in
                HStack(spacing: 6) {
                    Button("Copy") { viewModel.actions.copy(node.value) }
                        .buttonStyle(.borderless)
                        .font(.system(size: 11))
                    Button("Reveal") { revealObservations(for: node) }
                        .buttonStyle(.borderless)
                        .font(.system(size: 11))
                        .disabled(node.observationIDs.isEmpty)
                }
            }
            .width(min: 110, ideal: 120)
        }
        .contextMenu(forSelectionType: String.self) { ids in
            let selected = graph.nodes.filter { ids.contains($0.id) }
            Button("Copy Value") {
                viewModel.actions.copy(selected.map(\.value).joined(separator: "\n"))
            }
            .disabled(selected.isEmpty)
            if let node = selected.first, selected.count == 1, !node.observationIDs.isEmpty {
                Button("Reveal Observations") { revealObservations(for: node) }
            }
        }
        .frame(minHeight: 160)
        .accessibilityIdentifier("explorer.identities.table")
    }

    /// Scopes the Observations table to the identity's own observations. The
    /// explorer has no identity facet, so this selects them and lands there -- the
    /// closest honest equivalent of "show me where this came from".
    private func revealObservations(for node: IdentityLinker.Node) {
        guard let first = node.observationIDs.first else { return }
        viewModel.revealObservation(id: first)
        viewModel.selectedObservationIDs = Set(node.observationIDs)
    }
}

extension IdentityLinker.Node {
    var kindSortKey: String { kind.title }
    var rolesSortKey: String { roles.joined(separator: ", ") }
    var confidenceSortKey: String { confidence.title }
    var partCount: Int { parts.count }
}
