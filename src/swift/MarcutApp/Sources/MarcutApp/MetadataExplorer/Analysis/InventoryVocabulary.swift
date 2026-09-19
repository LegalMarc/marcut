import Foundation

/// Display order and human labels for the contract's closed vocabularies.
///
/// Kept out of `MetadataInventory.swift` on purpose: that file is the decode mirror
/// of `inventory_schema.py` and must stay free of presentation, so a contract diff
/// reads as a contract diff. `InventorySeverity.displayOrder` predates this file and
/// stays there, since the store's header derivation (not just the explorer) uses it.
extension InventoryCategory {
    /// Forensic reading order: who, when, where, who-for, what-with, what-leaked,
    /// what-links, and the container last.
    static let displayOrder: [Self] = [
        .identity, .timestamps, .locationsPaths, .organization,
        .softwareDevice, .contentLeakage, .correlationIDs, .container, .unknown,
    ]

    var title: String {
        switch self {
        case .identity: "Identity"
        case .timestamps: "Timestamps"
        case .locationsPaths: "Locations & Paths"
        case .organization: "Organization"
        case .softwareDevice: "Software & Device"
        case .contentLeakage: "Content Leakage"
        case .correlationIDs: "Correlation IDs"
        case .container: "Container"
        case .unknown: "Other"
        }
    }

    var systemImage: String {
        switch self {
        case .identity: "person.crop.circle"
        case .timestamps: "clock"
        case .locationsPaths: "folder"
        case .organization: "building.2"
        case .softwareDevice: "desktopcomputer"
        case .contentLeakage: "text.magnifyingglass"
        case .correlationIDs: "link"
        case .container: "shippingbox"
        case .unknown: "questionmark.circle"
        }
    }
}

extension InventoryAction {
    /// Scrubbed first, retained second, failed/unknown last -- the order a reader
    /// checks when asking "what did it do, and what did it not do".
    static let displayOrder: [Self] = [
        .removed, .replaced, .anonymized, .preserved,
        .reportOnly, .unsupported, .introduced, .notPresent, .failed, .unknown,
    ]

    var title: String {
        switch self {
        case .removed: "Removed"
        case .replaced: "Replaced"
        case .anonymized: "Anonymized"
        case .preserved: "Preserved"
        case .reportOnly: "Report only"
        case .unsupported: "Unsupported"
        case .failed: "Failed"
        case .introduced: "Introduced"
        case .notPresent: "Not present"
        case .unknown: "Unknown"
        }
    }

    /// True for the actions that mean "this is still in the document". What the
    /// Overview's "what remains" list is built from.
    var leavesDataInPlace: Bool {
        switch self {
        case .preserved, .reportOnly, .unsupported, .failed, .introduced: true
        case .removed, .replaced, .anonymized, .notPresent, .unknown: false
        }
    }
}

extension InventorySeverity {
    var title: String {
        switch self {
        case .critical: "Critical"
        case .high: "High"
        case .medium: "Medium"
        case .low: "Low"
        case .info: "Info"
        case .unknown: "Unknown"
        }
    }
}

extension InventoryCategory {
    /// The insight section that owns this category, when one does. An Overview card
    /// for a category with a dedicated section goes there; the rest fall back to the
    /// Observations table filtered to the category.
    var insightSection: ExplorerSection? {
        switch self {
        case .identity, .organization: .identities
        case .timestamps: .timeline
        case .locationsPaths: .locations
        case .softwareDevice: .software
        case .contentLeakage: .contentLeakage
        case .correlationIDs: .correlation
        case .container, .unknown: nil
        }
    }
}
