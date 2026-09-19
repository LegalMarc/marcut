import SwiftUI

/// The stand-in for a section whose real view lands in a later phase.
///
/// It is selectable and it shows the section's real count, so the sidebar is
/// complete from S2 and an empty section is never mistaken for an unbuilt one.
struct PlaceholderSectionView: View {
    let section: ExplorerSection
    let count: Int

    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: section.systemImage)
                .font(.system(size: 30, weight: .regular))
                .foregroundStyle(.secondary)
            Text(section.title)
                .font(.system(size: 16, weight: .semibold))
            Text("\(count) item(s) in this inventory")
                .font(.system(size: 13))
            if let phase = section.plannedPhase {
                Text("The full view for this section is coming in phase \(phase). "
                    + "Its data is already in the report — the Observations table shows it today.")
                    .font(.system(size: 12))
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: 400)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityIdentifier("explorer.section.\(section.rawValue).placeholder")
    }
}
