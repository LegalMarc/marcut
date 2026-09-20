import SwiftUI

extension InventoryAction {
    /// Green for "the data is gone", orange for "the data is still there", red for
    /// a failure, gray for the neutral bookkeeping actions.
    var color: Color {
        switch self {
        case .removed, .replaced, .anonymized: .green
        case .preserved, .reportOnly, .unsupported, .introduced: .orange
        case .failed: .red
        case .notPresent, .unknown: .gray
        }
    }

    var systemImage: String {
        switch self {
        case .removed: "trash"
        case .replaced: "arrow.left.arrow.right"
        case .anonymized: "person.fill.questionmark"
        case .preserved: "lock.open"
        case .reportOnly: "eye"
        case .unsupported: "questionmark.diamond"
        case .failed: "exclamationmark.octagon"
        case .introduced: "plus.circle"
        case .notPresent: "minus.circle"
        case .unknown: "questionmark.circle"
        }
    }
}

/// A small pill naming what the scrub did (or, in inspect mode, that it only
/// looked).
struct ActionBadge: View {
    let action: InventoryAction

    var body: some View {
        HStack(spacing: 4) {
            Image(systemName: action.systemImage)
                .font(.system(size: 9, weight: .semibold))
            Text(action.title)
                .font(.system(size: 11, weight: .medium))
        }
        .foregroundStyle(action.color)
        .padding(.horizontal, 7)
        .padding(.vertical, 2)
        .background(Capsule().fill(action.color.opacity(0.12)))
        .accessibilityLabel(action.title)
    }
}
