import Foundation

extension JSONValue {
    /// A flat, human-readable rendering of a contract value for a table cell, a
    /// search haystack or the clipboard. Objects and arrays are rendered shallowly
    /// and deterministically (keys sorted) rather than as `JSONSerialization`
    /// output, because these are single-line cells, not documents.
    var displayText: String {
        switch self {
        case let .string(value): value
        case let .int(value): String(value)
        case let .double(value): String(value)
        case let .bool(value): value ? "true" : "false"
        case .null: ""
        case let .array(values): values.map(\.displayText).joined(separator: ", ")
        case let .object(values):
            values.keys.sorted().map { "\($0): \(values[$0]?.displayText ?? "")" }.joined(separator: ", ")
        }
    }
}

extension InventoryObservation {
    var beforeText: String {
        before?.displayText ?? ""
    }

    var afterText: String {
        after?.displayText ?? ""
    }
}

/// Pure reducer over an inventory's observations: no SwiftUI, no store, no I/O, so
/// every filtering rule the explorer applies is unit-testable on its own and the
/// views stay thin (`MetadataExplorerViewModel` memoizes the results).
enum InventoryFilter {
    /// Which side of a scrub the user is looking at.
    ///
    /// An inspect inventory has no "after" -- nothing happened -- so the view model
    /// pins `.before` for those and the picker is not shown at all.
    enum Snapshot: String, CaseIterable, Identifiable, Hashable {
        /// The document as it arrived: everything a probe found in the input.
        case before
        /// The document as it was written: everything still present in the output.
        case after

        var id: String {
            rawValue
        }

        var title: String {
            self == .before ? "Before" : "After"
        }
    }

    /// The user's current filter state. All four sets are "match any within the
    /// set, and all non-empty sets must match" -- an empty set means that dimension
    /// is not filtering at all, which is why this is not `Optional`.
    struct Criteria: Equatable {
        var query: String = ""
        var severities: Set<InventorySeverity> = []
        var categories: Set<InventoryCategory> = []
        var actions: Set<InventoryAction> = []
        var parts: Set<String> = []

        init(
            query: String = "",
            severities: Set<InventorySeverity> = [],
            categories: Set<InventoryCategory> = [],
            actions: Set<InventoryAction> = [],
            parts: Set<String> = []
        ) {
            self.query = query
            self.severities = severities
            self.categories = categories
            self.actions = actions
            self.parts = parts
        }

        var isEmpty: Bool {
            query.trimmingCharacters(in: .whitespaces).isEmpty
                && severities.isEmpty && categories.isEmpty && actions.isEmpty && parts.isEmpty
        }

        /// Number of active filter dimensions, for the toolbar's badge.
        var activeDimensionCount: Int {
            var count = 0
            if !query.trimmingCharacters(in: .whitespaces).isEmpty {
                count += 1
            }
            if !severities.isEmpty {
                count += 1
            }
            if !categories.isEmpty {
                count += 1
            }
            if !actions.isEmpty {
                count += 1
            }
            if !parts.isEmpty {
                count += 1
            }
            return count
        }

        mutating func clear() {
            self = Criteria()
        }
    }

    // MARK: - Observations

    /// Observations matching `criteria`, restricted to the requested snapshot.
    ///
    /// Snapshot semantics follow the contract's action vocabulary rather than the
    /// before/after value pair, because an action is what says whether the thing
    /// existed on each side:
    ///
    /// - `.before` excludes `introduced` (it was not in the input) and `not_present`
    ///   (it was in neither).
    /// - `.after` excludes `removed` (it is gone from the output) and `not_present`.
    ///
    /// Every other action -- `preserved`, `replaced`, `anonymized`, `report_only`,
    /// `unsupported`, `failed`, `unknown` -- describes something present on both
    /// sides, so it appears in either snapshot.
    static func observations(
        _ all: [InventoryObservation],
        criteria: Criteria,
        snapshot: Snapshot = .before
    ) -> [InventoryObservation] {
        all.filter { inSnapshot($0, snapshot) && matches($0, criteria) }
    }

    static func inSnapshot(_ observation: InventoryObservation, _ snapshot: Snapshot) -> Bool {
        switch observation.action {
        case .notPresent:
            false
        case .introduced:
            snapshot == .after
        case .removed:
            snapshot == .before
        default:
            true
        }
    }

    static func matches(_ observation: InventoryObservation, _ criteria: Criteria) -> Bool {
        if !criteria.severities.isEmpty, !criteria.severities.contains(observation.severity) {
            return false
        }
        if !criteria.categories.isEmpty, !criteria.categories.contains(observation.category) {
            return false
        }
        if !criteria.actions.isEmpty, !criteria.actions.contains(observation.action) {
            return false
        }
        if !criteria.parts.isEmpty {
            guard let part = observation.part, criteria.parts.contains(part) else { return false }
        }
        return matchesQuery(observation, criteria.query)
    }

    /// Case-insensitive substring search over the fields a reader would search by:
    /// the before and after values, the locator, the part name, the explanation and
    /// the surface. Deliberately not the probe id or the observation id -- those are
    /// contract identifiers, not prose, and matching them would surface rows whose
    /// visible text does not contain the query.
    static func matchesQuery(_ observation: InventoryObservation, _ query: String) -> Bool {
        let needle = query.trimmingCharacters(in: .whitespaces).lowercased()
        guard !needle.isEmpty else { return true }
        let haystacks = [
            observation.beforeText,
            observation.afterText,
            observation.locator?.value ?? "",
            observation.locator?.nestedPath ?? "",
            observation.part ?? "",
            observation.explanation ?? "",
            observation.surface,
        ]
        return haystacks.contains { $0.lowercased().contains(needle) }
    }

    // MARK: - Facets

    /// The part names present in an inventory's observations, sorted, for the Part
    /// filter menu. Only parts a filter could actually select are offered.
    static func availableParts(_ all: [InventoryObservation]) -> [String] {
        Array(Set(all.compactMap(\.part))).sorted()
    }

    static func availableCategories(_ all: [InventoryObservation]) -> [InventoryCategory] {
        let present = Set(all.map(\.category))
        return InventoryCategory.displayOrder.filter(present.contains)
    }

    static func availableActions(_ all: [InventoryObservation]) -> [InventoryAction] {
        let present = Set(all.map(\.action))
        return InventoryAction.displayOrder.filter(present.contains)
    }

    /// Severity histogram of an already-filtered list, in display order.
    static func severityCounts(_ observations: [InventoryObservation]) -> [InventorySeverity: Int] {
        observations.reduce(into: [:]) { counts, observation in
            counts[observation.severity, default: 0] += 1
        }
    }

    static func actionCounts(_ observations: [InventoryObservation]) -> [InventoryAction: Int] {
        observations.reduce(into: [:]) { counts, observation in
            counts[observation.action, default: 0] += 1
        }
    }

    static func categoryCounts(_ observations: [InventoryObservation]) -> [InventoryCategory: Int] {
        observations.reduce(into: [:]) { counts, observation in
            counts[observation.category, default: 0] += 1
        }
    }
}
