import Charts
import SwiftUI

/// The explorer's landing page: how bad is it, did the package survive, what was
/// looked at, and what is still in the document.
struct OverviewSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel
    let overview: ExplorerOverview

    private let cardColumns = [GridItem(.adaptive(minimum: 210), spacing: 12)]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                riskHeadline
                documentFacts
                severityBar
                if overview.mode == .scrub, !overview.orderedActionCounts.isEmpty {
                    actionRing
                }
                categoryCards
                whatRemains
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .accessibilityIdentifier("explorer.section.overview")
    }

    // MARK: Risk headline

    private var riskHeadline: some View {
        HStack(alignment: .top, spacing: 16) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    Image(systemName: overview.topSeverity == nil ? "checkmark.seal" : "exclamationmark.shield")
                        .font(.system(size: 22, weight: .semibold))
                        .foregroundStyle(overview.topSeverity?.color ?? .green)
                    Text(headlineText)
                        .font(.system(size: 18, weight: .semibold))
                }
                Text("\(overview.criticalCount) critical · \(overview.highCount) high · "
                    + "\(overview.observationCount) observations in total")
                    .font(.system(size: 12))
                    .foregroundStyle(.secondary)
            }
            Spacer()
            integrityBadge
        }
        .accessibilityIdentifier("explorer.overview.headline")
    }

    private var headlineText: String {
        guard let top = overview.topSeverity else {
            return "Nothing observed"
        }
        return "\(top.title) exposure"
    }

    @ViewBuilder
    private var integrityBadge: some View {
        if let ok = overview.integrityOK {
            VStack(alignment: .trailing, spacing: 3) {
                Label(
                    ok ? "Package valid" : "Package issues",
                    systemImage: ok ? "checkmark.shield.fill" : "xmark.shield.fill"
                )
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(ok ? Color.green : Color.red)
                if overview.integrityIssueCount > 0 {
                    Text("\(overview.integrityIssueCount) issue(s), "
                        + "\(overview.preexistingIssueCount) pre-existing")
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                }
            }
            .accessibilityIdentifier("explorer.overview.integrity")
        }
    }

    // MARK: Document facts

    private var documentFacts: some View {
        KeyValueGrid(
            rows: [
                KeyValueRow(label: "Mode", value: overview.mode == .scrub ? "Scrub" : "Inspect"),
                KeyValueRow(label: "Preset", value: overview.preset?.capitalized ?? "—"),
                KeyValueRow(label: "File", value: overview.fileName ?? "—"),
                KeyValueRow(
                    label: "SHA-256", value: overview.sha256 ?? "—", isMonospaced: true, isCopyable: true
                ),
                KeyValueRow(
                    label: "Package",
                    value: overview.packageBytes.map { bytes in
                        "\(ByteCountFormatter.string(fromByteCount: Int64(bytes), countStyle: .file))"
                            + " across \(overview.partCount ?? 0) part(s)"
                    } ?? "—"
                ),
                KeyValueRow(label: "Marcut", value: overview.marcutVersion ?? "—"),
            ],
            onCopy: viewModel.actions.copy
        )
        .padding(12)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.06)))
    }

    // MARK: Severity bar

    private var severityBar: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Observations by severity")
                .font(.system(size: 13, weight: .semibold))
            Chart(overview.orderedSeverityCounts, id: \.severity) { entry in
                BarMark(
                    x: .value("Count", entry.count),
                    y: .value("All", "All")
                )
                .foregroundStyle(by: .value("Severity", entry.severity.title))
            }
            .chartForegroundStyleScale(
                domain: InventorySeverity.displayOrder.map(\.title),
                range: InventorySeverity.displayOrder.map(\.color)
            )
            .chartYAxis(.hidden)
            .chartLegend(position: .bottom, alignment: .leading)
            .frame(height: 96)
            .accessibilityIdentifier("explorer.overview.severityBar")
        }
    }

    // MARK: Action ring

    private var actionRing: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("What the scrub did")
                .font(.system(size: 13, weight: .semibold))
            Chart(overview.orderedActionCounts, id: \.action) { entry in
                SectorMark(
                    angle: .value("Count", entry.count),
                    innerRadius: .ratio(0.6),
                    angularInset: 1.5
                )
                .foregroundStyle(by: .value("Action", entry.action.title))
            }
            .chartForegroundStyleScale(
                domain: InventoryAction.displayOrder.map(\.title),
                range: InventoryAction.displayOrder.map(\.color)
            )
            .chartLegend(position: .trailing, alignment: .center)
            .frame(height: 180)
            .accessibilityIdentifier("explorer.overview.actionRing")
        }
    }

    // MARK: Category cards

    private var categoryCards: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("By category")
                .font(.system(size: 13, weight: .semibold))
            LazyVGrid(columns: cardColumns, alignment: .leading, spacing: 12) {
                ForEach(overview.categoryCards) { card in
                    Button {
                        // Straight to the insight section that owns the category
                        // (Identities, Timeline, ...) when there is one with
                        // content; otherwise the Observations table filtered to it.
                        viewModel.revealCategory(card.category)
                    } label: {
                        categoryCard(card)
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("explorer.overview.category.\(card.category.rawValue)")
                }
            }
        }
    }

    private func categoryCard(_ card: ExplorerCategoryCard) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Image(systemName: card.category.systemImage)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.secondary)
                Text(card.category.title)
                    .font(.system(size: 13, weight: .semibold))
                Spacer()
                Text("\(card.count)")
                    .font(.system(size: 15, weight: .bold))
            }
            if let severity = card.topSeverity {
                SeverityBadge(severity: severity)
            }
            if let example = card.example, !example.isEmpty {
                Text(example)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
                    .truncationMode(.middle)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.07)))
        .overlay(
            RoundedRectangle(cornerRadius: 10).stroke(Color.secondary.opacity(0.15), lineWidth: 1)
        )
    }

    // MARK: What remains

    private var whatRemains: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Text("What remains")
                    .font(.system(size: 13, weight: .semibold))
                Text("\(overview.residualCount) residual token(s)")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
            }
            if overview.remaining.isEmpty {
                Text(overview.mode == .scrub
                    ? "Nothing at medium severity or above survived the scrub."
                    : "Nothing was changed — this is an inspection, so everything observed is still in the document.")
                    .font(.system(size: 12))
                    .foregroundStyle(.secondary)
            } else {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(overview.remaining.prefix(12), id: \.id) { observation in
                        Button {
                            viewModel.revealObservation(id: observation.id)
                        } label: {
                            HStack(spacing: 8) {
                                SeverityBadge(severity: observation.severity)
                                ActionBadge(action: observation.action)
                                Text(observation.explanation ?? observation.surface)
                                    .font(.system(size: 12))
                                    .lineLimit(1)
                                Spacer()
                                Text(observation.part ?? "")
                                    .font(.system(size: 11, design: .monospaced))
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                                    .truncationMode(.head)
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                    if overview.remaining.count > 12 {
                        Button("Show all \(overview.remaining.count) in Observations") {
                            viewModel.criteria.clear()
                            viewModel.section = .observations
                        }
                        .buttonStyle(.link)
                        .font(.system(size: 11))
                    }
                }
            }
        }
        .accessibilityIdentifier("explorer.overview.whatRemains")
    }
}
