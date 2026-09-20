import SwiftUI

extension InventorySeverity {
    /// Semantic colors, fixed per severity so the stacked bar, the badges and the
    /// category cards all read the same. Deliberately the system colors rather than
    /// bespoke ones: they already adapt to light/dark and to increased contrast.
    var color: Color {
        switch self {
        case .critical: .red
        case .high: .orange
        case .medium: .yellow
        case .low: .blue
        case .info: .secondary
        case .unknown: .gray
        }
    }
}

/// A small filled pill naming one severity. Used in the Observations table, the
/// Overview cards and the "what remains" list.
struct SeverityBadge: View {
    let severity: InventorySeverity
    var count: Int?

    var body: some View {
        HStack(spacing: 4) {
            Circle()
                .fill(severity.color)
                .frame(width: 7, height: 7)
            Text(count.map { "\(severity.title) \($0)" } ?? severity.title)
                .font(.system(size: 11, weight: .medium))
        }
        .padding(.horizontal, 7)
        .padding(.vertical, 2)
        .background(
            Capsule().fill(severity.color.opacity(0.14))
        )
        .accessibilityLabel(count.map { "\(severity.title), \($0)" } ?? severity.title)
    }
}
