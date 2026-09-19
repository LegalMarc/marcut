import Foundation

/// The sidebar's top-level grouping. Ordered as the sidebar renders them: what the
/// document says about people and time first, how it was produced second, what it
/// leaks third, and the raw container last.
enum ExplorerSectionGroup: String, CaseIterable, Identifiable, Hashable {
    case summary
    case whoWhenWhere
    case how
    case whatLeaks
    case container

    var id: String {
        rawValue
    }

    var title: String {
        switch self {
        case .summary: "Summary"
        case .whoWhenWhere: "Who / When / Where"
        case .how: "How"
        case .whatLeaks: "What Leaks"
        case .container: "Container"
        }
    }
}

/// One selectable sidebar destination.
///
/// Every section exists from S2 so the sidebar is complete and stable; the ones
/// `isImplemented` is false for render a placeholder with their real counts and a
/// "coming in a later phase" note (Identities/Timeline/Locations/Software/Content
/// Leakage/Correlation land in S3, Sessions in S5, Package in S4 -- see the phasing
/// table in `docs/plans/2026-09-10-metadata-inventory-v2.md`).
enum ExplorerSection: String, CaseIterable, Identifiable, Hashable {
    case overview
    case observations
    case identities
    case timeline
    case locations
    case software
    case sessions
    case contentLeakage
    case correlation
    case residualsIntegrity
    case package
    case warnings

    var id: String {
        rawValue
    }

    var title: String {
        switch self {
        case .overview: "Overview"
        case .observations: "Observations"
        case .identities: "Identities"
        case .timeline: "Timeline"
        case .locations: "Locations & Paths"
        case .software: "Software & Device"
        case .sessions: "Editing Sessions"
        case .contentLeakage: "Content Leakage"
        case .correlation: "Correlation IDs"
        case .residualsIntegrity: "Residuals & Integrity"
        case .package: "Package"
        case .warnings: "Warnings"
        }
    }

    var systemImage: String {
        switch self {
        case .overview: "gauge.with.dots.needle.33percent"
        case .observations: "list.bullet.rectangle"
        case .identities: "person.2"
        case .timeline: "clock"
        case .locations: "folder"
        case .software: "desktopcomputer"
        case .sessions: "square.stack.3d.down.right"
        case .contentLeakage: "text.magnifyingglass"
        case .correlation: "link"
        case .residualsIntegrity: "checkmark.shield"
        case .package: "shippingbox"
        case .warnings: "exclamationmark.triangle"
        }
    }

    var group: ExplorerSectionGroup {
        switch self {
        case .overview, .observations: .summary
        case .identities, .timeline, .locations: .whoWhenWhere
        case .software, .sessions: .how
        case .contentLeakage, .correlation, .residualsIntegrity: .whatLeaks
        case .package, .warnings: .container
        }
    }

    /// False for the sections whose real views land in S3/S4/S5. The placeholder
    /// still shows the section's count, so an empty section and an unimplemented one
    /// are never confused.
    var isImplemented: Bool {
        switch self {
        case .overview, .observations, .residualsIntegrity, .warnings: true
        case .identities, .timeline, .locations, .software, .sessions, .contentLeakage, .correlation, .package: false
        }
    }

    /// The phase that implements this section, for the placeholder's note.
    var plannedPhase: String? {
        switch self {
        case .identities, .timeline, .locations, .software, .contentLeakage, .correlation: "S3"
        case .package: "S4"
        case .sessions: "S5"
        default: nil
        }
    }

    static func sections(in group: ExplorerSectionGroup) -> [ExplorerSection] {
        allCases.filter { $0.group == group }
    }
}
