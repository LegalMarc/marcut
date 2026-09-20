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

    /// The value when it really is a string, for the contract's heterogeneous
    /// tuples (`SessionMap.paragraph_parts` is `[part, first_index, count]`). A
    /// number is not silently rendered into a string here: `displayText` is for
    /// showing a value, these two are for reading one.
    var stringValue: String? {
        if case let .string(value) = self { return value }
        return nil
    }

    /// The value when it really is a boolean. A `0`/`1` or a `"true"` string is
    /// not coerced here for the same reason `stringValue` does not coerce a
    /// number: a contract flag is written as a JSON boolean or it is absent.
    var boolValue: Bool? {
        if case let .bool(value) = self { return value }
        return nil
    }

    var intValue: Int? {
        switch self {
        case let .int(value): value
        // A writer that emitted `3.0` for a paragraph index meant 3; a fractional
        // one is not an index and is rejected.
        case let .double(value): value == value.rounded() ? Int(value) : nil
        default: nil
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
        inSnapshot(action: observation.action, snapshot)
    }

    /// The action-only half of `inSnapshot(_:_:)`, generalized so any
    /// contract type carrying its own `action` -- not only `InventoryObservation`
    /// -- can be scoped to a snapshot the same way. `InventoryContentLeak` is the
    /// other one today (F1).
    static func inSnapshot(action: InventoryAction, _ snapshot: Snapshot) -> Bool {
        switch action {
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

    /// Which of `ids(...)`'s referenced ids -- collected from every observation,
    /// regardless of snapshot -- are still backed by at least one in-snapshot
    /// observation.
    ///
    /// F1: identities, locations and other join targets have no `action` of their
    /// own; whether they belong in a snapshot is only known through the
    /// observations that reference them. An id no observation ever referenced is
    /// not in `all` at all, so it is never hidden by this check -- the join is the
    /// only information a snapshot has about it, and having none is not the same
    /// as having only out-of-snapshot ones.
    static func idsVisibleInSnapshot(
        observations: [InventoryObservation],
        snapshot: Snapshot,
        refs: (InventoryObservation) -> [String]
    ) -> (all: Set<String>, inSnapshot: Set<String>) {
        var all: Set<String> = []
        var visible: Set<String> = []
        for observation in observations {
            let ids = refs(observation)
            guard !ids.isEmpty else { continue }
            all.formUnion(ids)
            if inSnapshot(observation, snapshot) {
                visible.formUnion(ids)
            }
        }
        return (all, visible)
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

    // MARK: - Insight sections

    /// The explorer's single search box applies to the insight sections too, but
    /// only over the fields a reader would actually search those sections by. The
    /// observation facets (severity/category/action/part) deliberately do not:
    /// an identity is not an observation, and a severity facet meant for the
    /// Observations table silently emptying the Identities list would be a bug, not
    /// a feature.
    static func identities(_ all: [InventoryIdentity], query: String) -> [InventoryIdentity] {
        let needle = normalize(query)
        guard !needle.isEmpty else { return all }
        return all.filter { identity in
            contains([identity.value, identity.normalized, identity.kind.rawValue, identity.kind.title]
                + identity.roles + identity.sources, needle)
        }
    }

    /// F1: a location referenced only by an out-of-snapshot observation (a path
    /// removed by the scrub, viewed `.after`) is dropped, through the same
    /// `location_refs` join `LocationsSectionView`'s Reveal action already uses. A
    /// location no observation ever referenced is unaffected -- see
    /// `idsVisibleInSnapshot`.
    static func locations(
        _ all: [InventoryLocation],
        query: String,
        snapshot: Snapshot = .before,
        observations: [InventoryObservation] = []
    ) -> [InventoryLocation] {
        let needle = normalize(query)
        let (allRefs, visibleRefs) = idsVisibleInSnapshot(observations: observations, snapshot: snapshot) {
            $0.locationRefs
        }
        return all.filter { location in
            (!allRefs.contains(location.id) || visibleRefs.contains(location.id))
                && (needle.isEmpty || contains([
                    location.value, location.kind.rawValue, location.kind.title,
                    location.derivedUsername ?? "", location.derivedHost ?? "",
                ] + location.sources, needle))
        }
    }

    /// Timeline search is by kind and actor (plus the raw timestamp and the source
    /// probe, which read the same way): "who touched it" and "what kind of event".
    static func timelineEvents(_ all: [InventoryTimelineEvent], query: String) -> [InventoryTimelineEvent] {
        let needle = normalize(query)
        guard !needle.isEmpty else { return all }
        return all.filter { event in
            contains([event.kind.rawValue, event.kind.title, event.actor ?? "", event.source, event.tsRaw], needle)
        }
    }

    /// Sessions matching the search box, by rsid or author.
    ///
    /// Not snapshot-scoped, and deliberately so: the session map describes the
    /// *input* document (Word's rsids are what the producing application wrote, and
    /// the scrub does not rewrite them), so there is no After side to filter
    /// against. The section says "(input document)" rather than letting the Before/
    /// After picker imply one.
    static func sessions(_ all: [InventorySession], query: String) -> [InventorySession] {
        let needle = normalize(query)
        guard !needle.isEmpty else { return all }
        return all.filter { contains([$0.rsid] + $0.authors, needle) }
    }

    static func correlationIDs(_ all: [InventoryCorrelationID], query: String) -> [InventoryCorrelationID] {
        let needle = normalize(query)
        guard !needle.isEmpty else { return all }
        return all.filter { contains([$0.kind, $0.value] + $0.sources, needle) }
    }

    /// F1: unlike identities/locations, a content leak carries its own `action`
    /// (`InventoryContentLeak.action`), so its snapshot membership is direct --
    /// `inSnapshot(action:_:)` -- rather than joined through an observation.
    static func contentLeaks(
        _ all: [InventoryContentLeak],
        query: String,
        snapshot: Snapshot = .before
    ) -> [InventoryContentLeak] {
        let needle = normalize(query)
        return all.filter { leak in
            inSnapshot(action: leak.action, snapshot)
                && (needle.isEmpty || contains([leak.kind, leak.part ?? "", leak.excerpt ?? "", leak.source], needle))
        }
    }

    private static func normalize(_ query: String) -> String {
        query.trimmingCharacters(in: .whitespaces).lowercased()
    }

    private static func contains(_ haystacks: [String], _ needle: String) -> Bool {
        haystacks.contains { $0.lowercased().contains(needle) }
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
