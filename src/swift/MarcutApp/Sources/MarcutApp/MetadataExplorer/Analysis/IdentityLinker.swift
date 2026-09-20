import Foundation

/// The bipartite identity-to-source graph the Identities section draws, derived
/// once from an inventory and never touched by a view.
///
/// Pure: no SwiftUI, no store, no I/O. `IdentitiesSectionView` renders what this
/// produces and computes nothing of its own, so every joining rule here -- which
/// observation counts as a source, what "the same person" means -- is unit-testable
/// and is stated in exactly one place.
enum IdentityLinker {
    /// One identity in the left column, flattened out of `InventoryIdentity` (a
    /// decode-only mirror with no `Equatable`) so the graph can be compared in a
    /// test and diffed by SwiftUI.
    struct Node: Identifiable, Equatable {
        let id: String
        let kind: InventoryIdentityKind
        let value: String
        let normalized: String
        let roles: [String]
        let confidence: InventoryIdentityConfidence
        /// Contract `sources` (probe surfaces), kept for the table and for the
        /// fallback when nothing references the identity.
        let sources: [String]
        /// Package parts this identity was observed in, sorted and deduplicated.
        let parts: [String]
        /// The observations that name this identity in `identity_refs`.
        let observationIDs: [String]
        /// Most severe severity among `observationIDs`, or `.info` when none.
        let severity: InventorySeverity

        /// True when no observation references the identity, so the graph can say
        /// "the inventory lists this identity but no observation carries it"
        /// instead of drawing a link to nothing.
        ///
        /// F5: reads `observationIDs`, not `parts`. `parts` drops observations the
        /// contract left partless (`observation.part == nil`), so an identity
        /// referenced only by partless observations had an empty `parts` array
        /// while still being drawn with real links (through the `""` source
        /// group) -- it badged "no observation" while plainly having one.
        var isUnlinked: Bool {
            observationIDs.isEmpty
        }
    }

    /// One package part in the right column, with the observations that put an
    /// identity there.
    struct SourceGroup: Identifiable, Equatable {
        /// The part name, or `""` for observations the contract left partless.
        let part: String
        let observationIDs: [String]
        let identityIDs: [String]
        let severity: InventorySeverity

        var id: String { part }

        var title: String {
            part.isEmpty ? "(no part)" : part
        }
    }

    /// A drawn edge: this identity was observed in this part.
    struct Link: Identifiable, Hashable {
        let identityID: String
        let part: String

        var id: String { "\(identityID)->\(part)" }
    }

    /// A dotted "probably the same person" edge between two identities, never a
    /// contract fact. Marcut derives these on the Swift side; Python does not
    /// assert them, and the section labels them as a heuristic.
    struct HeuristicLink: Identifiable, Hashable {
        let fromIdentityID: String
        let toIdentityID: String
        let rationale: String

        var id: String { "\(fromIdentityID)~\(toIdentityID)" }
    }

    struct Graph: Equatable {
        let nodes: [Node]
        let groups: [SourceGroup]
        let links: [Link]
        let heuristicLinks: [HeuristicLink]
        /// `parts(forIdentity:)`/`identityIDs(forPart:)` precomputed at build time
        /// (F2): `IdentitiesSectionView.segments(anchors:in:)` calls both of those,
        /// once per link, while drawing the diagram, and each call used to be a
        /// linear scan over every link -- an O(links²) cost paid on every hover,
        /// since a hover recomputes `segments` through `isIdentityLit`/`isPartLit`.
        let partsByIdentity: [String: Set<String>]
        let identitiesByPart: [String: Set<String>]

        static let empty = Graph(
            nodes: [], groups: [], links: [], heuristicLinks: [], partsByIdentity: [:], identitiesByPart: [:]
        )

        var isEmpty: Bool {
            nodes.isEmpty
        }

        /// Nodes grouped by kind in the contract's own order, for the left column's
        /// per-kind headers.
        var nodesByKind: [(kind: InventoryIdentityKind, nodes: [Node])] {
            InventoryIdentityKind.displayOrder.compactMap { kind in
                let members = nodes.filter { $0.kind == kind }
                return members.isEmpty ? nil : (kind, members)
            }
        }

        func parts(forIdentity identityID: String) -> Set<String> {
            partsByIdentity[identityID] ?? []
        }

        func identityIDs(forPart part: String) -> Set<String> {
            identitiesByPart[part] ?? []
        }

        /// The identities a heuristic edge ties to this one, in both directions.
        func heuristicPeers(of identityID: String) -> Set<String> {
            var peers: Set<String> = []
            for link in heuristicLinks {
                if link.fromIdentityID == identityID { peers.insert(link.toIdentityID) }
                if link.toIdentityID == identityID { peers.insert(link.fromIdentityID) }
            }
            return peers
        }
    }

    /// Builds the graph. An identity is joined to an observation by the contract's
    /// `identity_refs` -- the only authoritative join -- and to a part through that
    /// observation's `part`.
    ///
    /// F1: `snapshot` restricts which of an identity's observations count towards
    /// its node. An identity referenced by at least one observation, none of which
    /// survive in `snapshot` (a removed-only author, viewed `.after`), is dropped
    /// from the graph entirely rather than kept and badged `isUnlinked` -- that
    /// badge means something different (the inventory lists this identity, but no
    /// observation *ever* referenced it). An identity with no reference at all is
    /// unaffected by the snapshot and keeps that badge as before.
    static func build(
        identities: [InventoryIdentity],
        observations: [InventoryObservation],
        snapshot: InventoryFilter.Snapshot = .before
    ) -> Graph {
        var allObservationsByIdentity: [String: [InventoryObservation]] = [:]
        for observation in observations {
            for identityID in Set(observation.identityRefs) {
                allObservationsByIdentity[identityID, default: []].append(observation)
            }
        }

        var inSnapshotByIdentity: [String: [InventoryObservation]] = [:]
        let nodes: [Node] = identities.compactMap { identity -> Node? in
            let allRelated = allObservationsByIdentity[identity.id] ?? []
            let related = allRelated.filter { InventoryFilter.inSnapshot($0, snapshot) }
            if !allRelated.isEmpty, related.isEmpty {
                return nil
            }
            inSnapshotByIdentity[identity.id] = related
            return Node(
                id: identity.id,
                kind: identity.kind,
                value: identity.value,
                normalized: identity.normalized,
                roles: identity.roles,
                confidence: identity.confidence,
                sources: identity.sources,
                parts: Array(Set(related.compactMap(\.part))).sorted(),
                observationIDs: related.map(\.id).sorted(),
                severity: topSeverity(of: related)
            )
        }

        var links: Set<Link> = []
        var groupObservations: [String: Set<String>] = [:]
        var groupIdentities: [String: Set<String>] = [:]
        var groupSeverity: [String: InventorySeverity] = [:]
        for node in nodes {
            for observation in inSnapshotByIdentity[node.id] ?? [] {
                let part = observation.part ?? ""
                links.insert(Link(identityID: node.id, part: part))
                groupObservations[part, default: []].insert(observation.id)
                groupIdentities[part, default: []].insert(node.id)
                let current = groupSeverity[part] ?? .info
                groupSeverity[part] = max(current, observation.severity)
            }
        }

        let groups = groupObservations.keys.sorted().map { part in
            SourceGroup(
                part: part,
                observationIDs: (groupObservations[part] ?? []).sorted(),
                identityIDs: (groupIdentities[part] ?? []).sorted(),
                severity: groupSeverity[part] ?? .info
            )
        }

        let sortedLinks = links.sorted { $0.id < $1.id }
        var partsByIdentity: [String: Set<String>] = [:]
        var identitiesByPart: [String: Set<String>] = [:]
        for link in sortedLinks {
            partsByIdentity[link.identityID, default: []].insert(link.part)
            identitiesByPart[link.part, default: []].insert(link.identityID)
        }

        return Graph(
            nodes: nodes,
            groups: groups,
            links: sortedLinks,
            heuristicLinks: heuristicLinks(identities: identities),
            partsByIdentity: partsByIdentity,
            identitiesByPart: identitiesByPart
        )
    }

    /// The one Swift-side inference: a `username` identity and an `email` identity
    /// whose **local part** (everything before the `@`) is the same string, case
    /// folded, are probably the same person.
    ///
    /// Only the local part is compared. Matching the whole address would never fire,
    /// and matching anywhere in the address would join `example` to
    /// `someone@example.com`, which says nothing about who wrote the document. Even
    /// the local-part match is a guess -- two organizations can both have an `mjones`
    /// -- so the edge is drawn dotted and labelled as a heuristic rather than folded
    /// into the identity list as fact.
    static func heuristicLinks(identities: [InventoryIdentity]) -> [HeuristicLink] {
        let usernames = identities.filter { $0.kind == .username }
        let emails = identities.filter { $0.kind == .email }
        guard !usernames.isEmpty, !emails.isEmpty else { return [] }

        // F9: one dictionary keyed by the case-folded local part, built once, in
        // place of an O(usernames x emails) nested scan that re-derived and
        // re-lowercased every email's local part on every username.
        var emailsByLocalPart: [String: [InventoryIdentity]] = [:]
        for email in emails {
            let address = email.normalized.isEmpty ? email.value : email.normalized
            guard let localPart = emailLocalPart(address) else { continue }
            emailsByLocalPart[comparisonKey(localPart), default: []].append(email)
        }

        var links: [HeuristicLink] = []
        for username in usernames {
            let name = comparisonKey(username.normalized.isEmpty ? username.value : username.normalized)
            guard !name.isEmpty, !name.contains("@") else { continue }
            for email in emailsByLocalPart[name] ?? [] {
                links.append(HeuristicLink(
                    fromIdentityID: username.id,
                    toIdentityID: email.id,
                    rationale: "Username \"\(username.value)\" matches the local part of \(email.value)"
                ))
            }
        }
        return links.sorted { $0.id < $1.id }
    }

    /// Everything before the first `@`, or `nil` when the value is not an address.
    static func emailLocalPart(_ address: String) -> String? {
        guard let at = address.firstIndex(of: "@"), at != address.startIndex else { return nil }
        return String(address[address.startIndex ..< at])
    }

    private static func comparisonKey(_ value: String) -> String {
        value.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    }

    private static func topSeverity(of observations: [InventoryObservation]) -> InventorySeverity {
        observations.map(\.severity).max() ?? .info
    }
}

extension InventoryIdentityKind {
    /// Who first, what they log in as second, where they belong third, what they
    /// used last -- the order the left column stacks its groups in.
    static let displayOrder: [Self] = [
        .person, .email, .username, .accountID, .org, .tenant, .device, .unknown,
    ]

    var title: String {
        switch self {
        case .person: "Person"
        case .email: "Email"
        case .username: "Username"
        case .org: "Organization"
        case .tenant: "Tenant"
        case .device: "Device"
        case .accountID: "Account ID"
        case .unknown: "Other"
        }
    }

    var systemImage: String {
        switch self {
        case .person: "person.crop.circle"
        case .email: "envelope"
        case .username: "at"
        case .org: "building.2"
        case .tenant: "cloud"
        case .device: "desktopcomputer"
        case .accountID: "number"
        case .unknown: "questionmark.circle"
        }
    }
}

extension InventoryIdentityConfidence {
    var title: String {
        switch self {
        case .exact: "Exact"
        case .derived: "Derived"
        case .unknown: "Unknown"
        }
    }
}

extension InventoryLocationKind {
    static let displayOrder: [Self] = [
        .windowsPath, .posixPath, .uncPath, .url, .mailMergeSource, .templatePath, .other, .unknown,
    ]

    var title: String {
        switch self {
        case .windowsPath: "Windows path"
        case .posixPath: "POSIX path"
        case .uncPath: "UNC path"
        case .url: "URL"
        case .mailMergeSource: "Mail-merge source"
        case .templatePath: "Template path"
        case .other: "Other"
        case .unknown: "Unrecognized"
        }
    }

    var systemImage: String {
        switch self {
        case .windowsPath: "folder"
        case .posixPath: "folder"
        case .uncPath: "network"
        case .url: "link"
        case .mailMergeSource: "tablecells"
        case .templatePath: "doc.on.doc"
        case .other, .unknown: "questionmark.folder"
        }
    }
}
