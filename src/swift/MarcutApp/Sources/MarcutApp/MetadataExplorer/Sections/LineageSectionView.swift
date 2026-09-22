import SwiftUI

/// The batch-scoped identifier comparison (coverage gap E): which documents of
/// the same run this one was compared with, and every identifier they share,
/// grouped by how much a shared value says.
///
/// What this section is *not*, said in the footer rather than implied: names
/// were not compared, nothing was stored past the run, and the comparison
/// covers only the documents listed. A report written by a single-document run
/// carries no lineage at all, and the section says so.
struct LineageSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel

    private var lineage: InventoryLineage? {
        viewModel.inventory?.lineage
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let lineage {
                header(lineage)
                Divider()
                if lineage.shared.isEmpty {
                    ExplorerEmptyState(
                        systemImage: "point.3.connected.trianglepath.dotted",
                        title: "Nothing shared",
                        message: "This document was compared with \(lineage.comparedWith.count) other document(s) "
                            + "in its run and shares no identifier with any of them."
                    )
                } else {
                    table(lineage)
                }
                Divider()
                footer(lineage)
            } else {
                ExplorerEmptyState(
                    systemImage: "point.3.connected.trianglepath.dotted",
                    title: "Not compared",
                    message: "Lineage is written when two or more documents are inspected or scrubbed in one run. "
                        + "This report was produced on its own, so there was nothing to compare it with."
                )
            }
        }
        .accessibilityIdentifier("explorer.section.lineage")
    }

    // MARK: Pieces

    private func header(_ lineage: InventoryLineage) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Compared with \(lineage.comparedWith.count) document(s) in this run")
                .font(.system(size: 13, weight: .semibold))
            Text("Batch \(lineage.batchID)")
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(.secondary)
                .textSelection(.enabled)
            if !lineage.comparedWith.isEmpty {
                DisclosureGroup("Documents compared") {
                    ForEach(lineage.comparedWith, id: \.self) { ref in
                        LineageDocumentRow(ref: ref)
                    }
                }
                .font(.system(size: 11))
            }
            if !lineage.sameFile.isEmpty {
                DisclosureGroup("Same file (not compared)") {
                    ForEach(lineage.sameFile, id: \.self) { ref in
                        LineageDocumentRow(ref: ref)
                    }
                }
                .font(.system(size: 11))
            }
            if !lineage.skipped.isEmpty {
                DisclosureGroup("Not readable (not compared)") {
                    ForEach(lineage.skipped, id: \.self) { ref in
                        LineageDocumentRow(ref: ref)
                    }
                }
                .font(.system(size: 11))
            }
            if lineage.truncated || !lineage.truncatedElsewhere.isEmpty {
                Label(
                    LineageModel.truncationNote(lineage),
                    systemImage: "exclamationmark.triangle"
                )
                .font(.system(size: 11))
                .foregroundStyle(.orange)
                .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(14)
    }

    private func table(_ lineage: InventoryLineage) -> some View {
        List {
            ForEach(LineageModel.groups(lineage), id: \.strength) { group in
                Section(header: Text(LineageModel.strengthTitle(group.strength)).font(.system(size: 12, weight: .semibold))) {
                    ForEach(group.entries) { entry in
                        HStack(alignment: .top, spacing: 10) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(entry.kind).font(.system(size: 12, weight: .medium))
                                Text(entry.value)
                                    .font(.system(size: 11, design: .monospaced))
                                    .foregroundStyle(.secondary)
                                    .textSelection(.enabled)
                            }
                            Spacer()
                            VStack(alignment: .trailing, spacing: 2) {
                                Text(LineageModel.meaningTitle(entry.meaning)).font(.system(size: 11))
                                Text(entry.documents.compactMap(\.fileName).joined(separator: ", "))
                                    .font(.system(size: 11))
                                    .foregroundStyle(.secondary)
                                    .lineLimit(2)
                            }
                        }
                        .accessibilityIdentifier("explorer.lineage.row.\(entry.id)")
                    }
                }
            }
        }
        .listStyle(.inset)
    }

    private func footer(_ lineage: InventoryLineage) -> some View {
        Text("Names were not compared, nothing was stored past this run, and the comparison covers only the "
            + "documents listed above.")
            .font(.system(size: 11))
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(14)
    }
}

private struct LineageDocumentRow: View {
    let ref: InventoryDocumentRef

    var body: some View {
        HStack(spacing: 6) {
            Text(ref.fileName ?? ref.path ?? "(unnamed)")
            if let sha = ref.sha256, sha.count >= 8 {
                Text(String(sha.prefix(8)))
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundStyle(.tertiary)
            }
        }
    }
}

/// The pure grouping the Lineage section renders: entries by strength, strongest
/// first, and the words the fixed vocabulary is shown as. A value this build does
/// not know is shown as its raw word, never dropped.
enum LineageModel {
    struct Group: Equatable {
        let strength: String
        let entries: [InventoryLineageShared]
    }

    static let strengthOrder = ["strong", "moderate", "organizational", "weak"]

    static func groups(_ lineage: InventoryLineage) -> [Group] {
        var buckets: [String: [InventoryLineageShared]] = [:]
        for entry in lineage.shared {
            buckets[entry.strength, default: []].append(entry)
        }
        let known = strengthOrder.compactMap { key -> Group? in
            guard let entries = buckets.removeValue(forKey: key), !entries.isEmpty else { return nil }
            return Group(strength: key, entries: entries.sorted { ($0.kind, $0.value) < ($1.kind, $1.value) })
        }
        let unknown = buckets.keys.sorted().map { key in
            Group(strength: key, entries: buckets[key]!.sorted { ($0.kind, $0.value) < ($1.kind, $1.value) })
        }
        return known + unknown
    }

    static func strengthTitle(_ strength: String) -> String {
        switch strength {
        case "strong": "Strong: the documents share their origin or a copied object"
        case "moderate": "Moderate: an editing session, building block or data item is shared"
        case "organizational": "Organizational: the same tenant, label policy or library"
        case "weak": "Weak: the same tools were used (many unrelated documents share these)"
        default: strength
        }
    }

    static func meaningTitle(_ meaning: String) -> String {
        switch meaning {
        case "same_origin": "same origin"
        case "copied_object": "copied object"
        case "shared_session": "shared session"
        case "same_organization": "same organization"
        case "same_tools": "same tools"
        default: meaning
        }
    }

    static func truncationNote(_ lineage: InventoryLineage) -> String {
        var parts: [String] = []
        if lineage.truncated {
            parts.append("This document's identifier list was truncated by the inventory budget, so a shared identifier may be missing.")
        }
        if !lineage.truncatedElsewhere.isEmpty {
            let names = lineage.truncatedElsewhere.compactMap(\.fileName).joined(separator: ", ")
            parts.append("Truncated lists elsewhere: \(names).")
        }
        return parts.joined(separator: " ")
    }
}
