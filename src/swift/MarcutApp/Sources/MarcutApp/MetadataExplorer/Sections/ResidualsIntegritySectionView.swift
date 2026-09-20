import SwiftUI

/// Two answers to "did the scrub actually work": the residual identity tokens the
/// post-scrub scan still found, and the package-integrity issues the validator
/// recorded.
///
/// Both are populated: the residual scan runs after every scrub (it takes the identity
/// tokens the *input* revealed and greps the *output* for them, XML and binary alike)
/// and the integrity list is the package validator's result. An empty residual table on
/// a scrub report is therefore a real answer -- nothing survived -- not a missing feature.
struct ResidualsIntegritySectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel
    let residuals: [InventoryResidual]
    let integrity: InventoryIntegrity?

    @State private var sortOrder: [KeyPathComparator<InventoryResidual>] = [
        KeyPathComparator(\InventoryResidual.severityRank, order: .forward),
    ]

    var body: some View {
        VSplitView {
            residualsTable
            integrityList
        }
        .accessibilityIdentifier("explorer.section.residualsIntegrity")
    }

    private var residualsTable: some View {
        VStack(alignment: .leading, spacing: 0) {
            sectionHeader("Residual tokens", count: residuals.count)
            if residuals.isEmpty {
                ExplorerEmptyState(
                    systemImage: "text.magnifyingglass",
                    title: "No residual tokens",
                    message: "The post-scrub residual scan searched the output for every identity "
                        + "token the input revealed, in the XML and in the raw bytes, and found none."
                )
                .frame(minHeight: 140)
            } else {
                Table(viewModel.sortedResiduals(order: sortOrder), selection: $viewModel.selectedResidualIDs,
                      sortOrder: $sortOrder)
                {
                    TableColumn("Severity", value: \.severityRank) { residual in
                        SeverityBadge(severity: residual.severity)
                    }
                    .width(min: 84, ideal: 96)
                    TableColumn("Class", value: \.tokenClass) { residual in
                        Text(residual.tokenClass).font(.system(size: 12))
                    }
                    .width(min: 100, ideal: 120)
                    TableColumn("Token", value: \.token) { residual in
                        Text(residual.token)
                            .font(.system(size: 11, design: .monospaced))
                            .textSelection(.enabled)
                            .lineLimit(1)
                    }
                    TableColumn("Part", value: \.partSortKey) { residual in
                        Text(residual.part ?? "—")
                            .font(.system(size: 11, design: .monospaced))
                            .lineLimit(1)
                            .truncationMode(.head)
                    }
                    TableColumn("Expected", value: \.expectedSortKey) { residual in
                        Text(residual.expectedPreserved ? "Expected" : "Unexpected")
                            .font(.system(size: 11))
                            .foregroundStyle(residual.expectedPreserved ? Color.secondary : Color.red)
                    }
                    .width(min: 90, ideal: 100)
                }
                .frame(minHeight: 160)
            }
        }
    }

    private var integrityList: some View {
        VStack(alignment: .leading, spacing: 0) {
            sectionHeader("Package integrity", count: integrity?.issues.count ?? 0)
            if let integrity {
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        Label(
                            integrity.ok ? "The package validated cleanly." : "The validator recorded problems.",
                            systemImage: integrity.ok ? "checkmark.shield.fill" : "xmark.shield.fill"
                        )
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(integrity.ok ? Color.green : Color.red)

                        ForEach(Array(integrity.issues.enumerated()), id: \.offset) { index, issue in
                            issueRow(issue, index: index)
                        }
                        if !integrity.checked.isEmpty {
                            Text("Checked: \(integrity.checked.joined(separator: ", "))")
                                .font(.system(size: 11))
                                .foregroundStyle(.secondary)
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            } else {
                ExplorerEmptyState(
                    systemImage: "shield",
                    title: "No integrity result",
                    message: "This report carries no package-validation result."
                )
                .frame(minHeight: 120)
            }
        }
    }

    private func issueRow(_ issue: InventoryIntegrityIssue, index: Int) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 8) {
                SeverityBadge(severity: issue.severity)
                Text(issue.code)
                    .font(.system(size: 12, weight: .semibold, design: .monospaced))
                    .textSelection(.enabled)
                if issue.preexisting {
                    Text("pre-existing")
                        .font(.system(size: 10, weight: .medium))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1)
                        .background(Capsule().fill(Color.secondary.opacity(0.15)))
                }
            }
            if let part = issue.part {
                Text(part)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(.secondary)
            }
            if let detail = issue.detail, !detail.isEmpty {
                Text(detail)
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.07)))
        .accessibilityIdentifier("explorer.integrityIssue.\(index)")
    }

    private func sectionHeader(_ title: String, count: Int) -> some View {
        HStack(spacing: 8) {
            Text(title).font(.system(size: 13, weight: .semibold))
            Text("\(count)")
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(.secondary)
            Spacer()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
    }
}

extension InventoryResidual {
    /// See `InventoryObservation.severityRank` -- `InventorySeverity.order` is
    /// already descending-severity (critical = 0), so this is a pass-through, not a
    /// negation.
    var severityRank: Int {
        severity.order
    }

    var partSortKey: String {
        part ?? ""
    }

    var expectedSortKey: String {
        expectedPreserved ? "expected" : "unexpected"
    }
}
