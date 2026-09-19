import SwiftUI

/// What produced this document: the application it names, the version and
/// compatibility level it was saved at, and the quieter surfaces that fingerprint a
/// build even when the application string is blank -- the markup-compatibility
/// prefixes each part declares, the ZIP writer's own habits, the theme family, and
/// the style/font table sizes.
///
/// None of this is PII on its own. Together it narrows "which machine wrote this"
/// far more than most users expect, which is the point of showing it.
struct SoftwareSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel

    private var fingerprint: InventorySoftwareFingerprint? {
        viewModel.inventory?.softwareFingerprint
    }

    var body: some View {
        Group {
            if let fingerprint, viewModel.count(for: .software) ?? 0 > 0 {
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        facts
                        evidence(fingerprint)
                        zipProducer
                        xmlDeclarations(fingerprint)
                        mcIgnorable(fingerprint)
                    }
                    .padding(20)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            } else {
                ExplorerEmptyState(
                    systemImage: "desktopcomputer",
                    title: "No software fingerprint",
                    message: "This document names no producing application and carries none of the secondary "
                        + "fingerprint surfaces."
                )
            }
        }
        .accessibilityIdentifier("explorer.section.software")
    }

    private var facts: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Producer").font(.system(size: 13, weight: .semibold))
            KeyValueGrid(rows: viewModel.softwareFacts, onCopy: viewModel.actions.copy)
                .padding(12)
                .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.06)))
        }
    }

    @ViewBuilder
    private func evidence(_ fingerprint: InventorySoftwareFingerprint) -> some View {
        if !fingerprint.evidence.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                Text("Evidence").font(.system(size: 13, weight: .semibold))
                ForEach(Array(fingerprint.evidence.enumerated()), id: \.offset) { _, line in
                    Text(line)
                        .font(.system(size: 11, design: .monospaced))
                        .textSelection(.enabled)
                        .foregroundStyle(.secondary)
                }
            }
        }
    }

    @ViewBuilder
    private var zipProducer: some View {
        let rows = viewModel.zipProducerFacts
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text("ZIP writer").font(.system(size: 13, weight: .semibold))
                Text("The container's own metadata: which OS wrote the entries, at what ZIP version, and what "
                    + "dates they carry. Marcut normalizes these on output.")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                KeyValueGrid(rows: rows, onCopy: viewModel.actions.copy)
                    .padding(12)
                    .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.06)))
            }
        }
    }

    @ViewBuilder
    private func xmlDeclarations(_ fingerprint: InventorySoftwareFingerprint) -> some View {
        if !fingerprint.xmlDeclarations.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text("XML declarations").font(.system(size: 13, weight: .semibold))
                Text("Different writers spell the declaration differently (quote style, capitalized encoding, "
                    + "`standalone`), so a mix of spellings shows which parts were rewritten and by what.")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Table(fingerprint.xmlDeclarations.keys.sorted().map {
                    SoftwarePartValue(part: $0, value: fingerprint.xmlDeclarations[$0] ?? "")
                }) {
                    TableColumn("Part") { row in
                        Text(row.part).font(.system(size: 11, design: .monospaced)).lineLimit(1)
                    }
                    TableColumn("Declaration") { row in
                        Text(row.value)
                            .font(.system(size: 11, design: .monospaced))
                            .textSelection(.enabled)
                            .lineLimit(1)
                    }
                }
                .frame(height: min(200, CGFloat(fingerprint.xmlDeclarations.count) * 26 + 40))
            }
        }
    }

    @ViewBuilder
    private func mcIgnorable(_ fingerprint: InventorySoftwareFingerprint) -> some View {
        if !fingerprint.mcIgnorable.isEmpty {
            DisclosureGroup {
                Table(fingerprint.mcIgnorable.keys.sorted().map {
                    SoftwarePartValue(part: $0, value: fingerprint.mcIgnorable[$0] ?? "")
                }) {
                    TableColumn("Part") { row in
                        Text(row.part).font(.system(size: 11, design: .monospaced)).lineLimit(1)
                    }
                    TableColumn("Ignorable prefixes") { row in
                        Text(row.value).font(.system(size: 11, design: .monospaced)).textSelection(.enabled)
                    }
                }
                .frame(height: min(240, CGFloat(fingerprint.mcIgnorable.count) * 26 + 40))
            } label: {
                Text("Markup-compatibility prefixes (\(fingerprint.mcIgnorable.count) part(s))")
                    .font(.system(size: 13, weight: .semibold))
            }
            .accessibilityIdentifier("explorer.software.mcIgnorable")
        }
    }
}

/// One `part -> value` row for the fingerprint's per-part dictionaries.
private struct SoftwarePartValue: Identifiable {
    let part: String
    let value: String

    var id: String { part }
}
