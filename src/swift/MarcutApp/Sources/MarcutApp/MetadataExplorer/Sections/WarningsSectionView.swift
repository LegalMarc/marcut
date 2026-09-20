import SwiftUI

/// The inventory's own `warnings` list.
///
/// Every budget truncation and every scrub that had no effect emits one, which is
/// exactly how a reader tells a short inventory from a clean document. Warnings are
/// free-form `Dict[str, Any]` on the Python side, so this renders the conventional
/// `code`/`message`/`detail` keys and falls back to the whole object for anything
/// a later phase adds.
struct WarningsSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel
    let warnings: [[String: JSONValue]]

    var body: some View {
        Group {
            if warnings.isEmpty {
                ExplorerEmptyState(
                    systemImage: "checkmark.circle",
                    title: "No warnings",
                    message: "Nothing was truncated and every enabled setting had an effect."
                )
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(Array(warnings.enumerated()), id: \.offset) { index, warning in
                            warningRow(warning, index: index)
                        }
                    }
                    .padding(16)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .accessibilityIdentifier("explorer.section.warnings")
    }

    private func warningRow(_ warning: [String: JSONValue], index: Int) -> some View {
        let code = warning["code"]?.displayText ?? "WARNING"
        let message = warning["message"]?.displayText ?? ""
        let extras = warning
            .filter { $0.key != "code" && $0.key != "message" }
            .keys.sorted()
            .map { "\($0): \(warning[$0]?.displayText ?? "")" }
            .joined(separator: "  ·  ")

        return VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .font(.system(size: 11))
                    .foregroundStyle(.orange)
                Text(code)
                    .font(.system(size: 12, weight: .semibold, design: .monospaced))
                    .textSelection(.enabled)
            }
            if !message.isEmpty {
                Text(message)
                    .font(.system(size: 12))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !extras.isEmpty {
                Text(extras)
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.orange.opacity(0.08)))
        .accessibilityIdentifier("explorer.warning.\(index)")
    }
}

/// The three strings a `ExplorerEmptyState` renders, as a value a view model can
/// decide and a test can assert without touching SwiftUI (F1, S7 review).
struct ExplorerEmptyStateContent: Equatable {
    let systemImage: String
    let title: String
    let message: String
}

/// Shared "there is nothing here, and that is fine" panel.
struct ExplorerEmptyState: View {
    let systemImage: String
    let title: String
    let message: String

    init(systemImage: String, title: String, message: String) {
        self.systemImage = systemImage
        self.title = title
        self.message = message
    }

    init(_ content: ExplorerEmptyStateContent) {
        self.init(systemImage: content.systemImage, title: content.title, message: content.message)
    }

    var body: some View {
        VStack(spacing: 8) {
            Image(systemName: systemImage)
                .font(.system(size: 26, weight: .regular))
                .foregroundStyle(.secondary)
            Text(title)
                .font(.system(size: 14, weight: .semibold))
            Text(message)
                .font(.system(size: 12))
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 360)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}
