import Foundation

/// Turns the inventory's two flat lists of package parts into the tree the Package
/// section renders, with the diff and observation joins already resolved.
///
/// Pure and synchronous, like `IdentityLinker` and `TimelineAnalyzer`: the view
/// model memoizes one `Tree` per (inventory generation, snapshot) and the view only
/// reads it. Nothing here touches disk -- `export_path` resolution and every byte
/// read belong to `PartPreviewView`, behind `ReportPathContainment`.
enum PackageTreeBuilder {
    /// What the scrub did to one part, as the contract's `diff` reports it.
    enum Diff: Equatable {
        case unchanged
        case added
        case removed
        /// Present on both sides with different bytes. `delta` is
        /// `size_after - size_before`, so a negative number means the part shrank.
        case changed(delta: Int)

        /// The short badge text the row shows. `nil` for an unchanged part: a badge
        /// on every row would make the changed ones harder to find, not easier.
        var badge: String? {
            switch self {
            case .unchanged: nil
            case .added: "+ added"
            case .removed: "− removed"
            case let .changed(delta):
                delta == 0 ? "Δ changed" : "Δ \(delta > 0 ? "+" : "−")\(abs(delta)) B"
            }
        }
    }

    /// One row of the tree: either a folder (`children != nil`) or a part.
    ///
    /// `id` is the full path from the package root, which is also what makes a
    /// nested package's children nest correctly: the contract names a part inside a
    /// nested package `outer.bin!inner/path`, so the outer part's own id is a prefix
    /// of every id underneath it.
    struct Node: Identifiable, Equatable {
        let id: String
        /// The single path segment this row displays.
        let name: String
        /// The contract part name, or `nil` for a folder, which is a display
        /// construct rather than a ZIP entry.
        let partName: String?
        let kind: InventoryPartKind?
        let contentType: String?
        let size: Int?
        let diff: Diff
        /// The most severe observation referencing this part in the current
        /// snapshot; on a folder, the most severe among its descendants. `nil` when
        /// nothing observed it, which is what leaves the severity dot off the row.
        let severity: InventorySeverity?
        /// True for a part that itself contains other parts (an embedded OPC
        /// package, an OLE container) -- drawn as an expandable subtree rather than
        /// a leaf.
        let isNestedPackage: Bool
        /// The contract's `nested_depth`: 0 for a part of the document's own
        /// package, 1 for a part of a package embedded in it, and so on.
        let nestedDepth: Int
        var children: [Node]?

        var isFolder: Bool {
            partName == nil
        }
    }

    /// Not `Equatable`: `parts` holds `InventoryPackagePart`s, and the decode mirror
    /// deliberately does not conform (an `extra="allow"` contract type with
    /// `JSONValue` payloads has no obvious equality) -- the same reason
    /// `ExplorerOverview` does not conform. Recomputation is driven by the view
    /// model's generation counter, and `Node` alone is `Equatable` for the tests.
    struct Tree {
        let roots: [Node]

        /// Every part the tree shows, keyed by contract name and already resolved
        /// for the snapshot: in After a changed part is the post-scrub one, in
        /// Before the pre-scrub one. The inspector previews exactly this.
        let parts: [String: InventoryPackagePart]

        static let empty = Tree(roots: [], parts: [:])

        var isEmpty: Bool {
            roots.isEmpty
        }

        /// Every node, depth-first -- what a "select the node for this part" lookup
        /// and the tests both walk.
        var allNodes: [Node] {
            var out: [Node] = []
            func walk(_ nodes: [Node]) {
                for node in nodes {
                    out.append(node)
                    walk(node.children ?? [])
                }
            }
            walk(roots)
            return out
        }

        func node(forPart partName: String) -> Node? {
            allNodes.first { $0.partName == partName }
        }

        /// The ids of every folder on the path to `partName`, so selecting a part
        /// can expand exactly the folders that reveal it.
        func ancestorIDs(ofPart partName: String) -> [String] {
            var out: [String] = []
            func walk(_ nodes: [Node], trail: [String]) {
                for node in nodes {
                    if node.partName == partName {
                        out = trail
                        return
                    }
                    walk(node.children ?? [], trail: trail + [node.id])
                }
            }
            walk(roots, trail: [])
            return out
        }
    }

    // MARK: Build

    /// Builds the tree for one snapshot.
    ///
    /// Snapshot semantics, which is the whole reason the builder takes one:
    /// **Before** is the input package, so a part the scrub removed is present and
    /// ordinary, and a part it added does not exist yet and is not shown. **After**
    /// is the output package plus the removed parts, kept so the reader can see what
    /// went -- the view strikes those through rather than the builder dropping them.
    /// An inspect inventory has no post side at all and is always Before.
    static func build(
        package: InventoryPackage?,
        diff: InventoryPackageDiff?,
        observations: [InventoryObservation],
        snapshot: InventoryFilter.Snapshot
    ) -> Tree {
        guard let package else { return .empty }
        let addedNames = Set(diff?.added ?? [])
        let removedNames = Set(diff?.removed ?? [])
        var changedDeltas: [String: Int] = [:]
        for change in diff?.changed ?? [] {
            changedDeltas[change.name] = change.sizeAfter - change.sizeBefore
        }

        let preParts = package.pre?.parts ?? []
        var visible: [InventoryPackagePart]
        switch snapshot {
        case .before:
            // Defensive: a part the diff calls "added" cannot belong to the input,
            // so it is dropped even if a writer listed it on both sides.
            visible = preParts.filter { !addedNames.contains($0.name) }
        case .after:
            if let post = package.post {
                let postNames = Set(post.parts.map(\.name))
                visible = post.parts + preParts.filter {
                    removedNames.contains($0.name) && !postNames.contains($0.name)
                }
            } else {
                visible = preParts
            }
        }

        // One entry per name, first occurrence wins (post before the removed tail).
        var parts: [String: InventoryPackagePart] = [:]
        var orderedNames: [String] = []
        for part in visible where parts[part.name] == nil {
            parts[part.name] = part
            orderedNames.append(part.name)
        }

        let severities = severityByPart(observations, snapshot: snapshot)

        let root = MutableNode(name: "", id: "")
        for name in orderedNames {
            guard let part = parts[name] else { continue }
            let diffState: Diff
            if addedNames.contains(name) {
                diffState = .added
            } else if removedNames.contains(name) {
                diffState = .removed
            } else if let delta = changedDeltas[name] {
                diffState = .changed(delta: delta)
            } else {
                diffState = .unchanged
            }
            insert(
                part: part,
                name: name,
                diff: diffState,
                severity: severities[name],
                partNames: Set(orderedNames),
                into: root
            )
        }

        return Tree(roots: root.finish(), parts: parts)
    }

    /// The most severe observation per part, restricted to the snapshot so the dot
    /// on a row means the same thing as the Observations table's own contents.
    static func severityByPart(
        _ observations: [InventoryObservation],
        snapshot: InventoryFilter.Snapshot
    ) -> [String: InventorySeverity] {
        var out: [String: InventorySeverity] = [:]
        for observation in observations {
            guard let part = observation.part, !part.isEmpty else { continue }
            guard InventoryFilter.inSnapshot(observation, snapshot) else { continue }
            if let existing = out[part] {
                out[part] = max(existing, observation.severity)
            } else {
                out[part] = observation.severity
            }
        }
        return out
    }

    /// Splits a contract part name into its display segments.
    ///
    /// `"word/media/image1.png"` -> `["word", "media", "image1.png"]`.
    /// `"word/embeddings/o.bin!word/document.xml"` ->
    /// `["word", "embeddings", "o.bin", "word", "document.xml"]`, with the segment
    /// index of each `!` boundary returned so the caller knows which segment is the
    /// nested package itself.
    ///
    /// F5: `!` is a legal character in a ZIP entry name, so it cannot be treated as
    /// a nesting separator on sight -- `word/media/image!1.png` used to become a
    /// folder `image` containing a part `1.png`, inventing a directory the package
    /// does not have and losing the real part's name. A `!` is a boundary only when
    /// the text to its left **is itself a part of this package** (so something
    /// really does contain the rest), or when the part is already known to be nested
    /// (`nested_depth > 0`), which is the producer stating the same thing. Anything
    /// else is a literal `!` and stays inside its segment.
    ///
    /// `partNames`/`nestedDepth` are deliberately not defaulted: a caller that does
    /// not supply them would silently get the old, wrong rule back.
    static func segments(
        of partName: String,
        partNames: Set<String>,
        nestedDepth: Int
    ) -> (segments: [String], nestedPackageIndices: Set<Int>) {
        let packages = containerComponents(of: partName, partNames: partNames, nestedDepth: nestedDepth)
        var segments: [String] = []
        var nested: Set<Int> = []
        for (index, package) in packages.enumerated() {
            let pieces = package.split(separator: "/", omittingEmptySubsequences: true).map(String.init)
            segments.append(contentsOf: pieces)
            // Every package but the last ends on the entry that *is* the nested
            // package, so that segment gets the container treatment.
            if index < packages.count - 1, !segments.isEmpty {
                nested.insert(segments.count - 1)
            }
        }
        return (segments, nested)
    }

    /// The part name split at its real nesting boundaries, with a literal `!`
    /// rejoined into the piece it belongs to.
    static func containerComponents(
        of partName: String,
        partNames: Set<String>,
        nestedDepth: Int
    ) -> [String] {
        let pieces = partName.components(separatedBy: "!")
        guard pieces.count > 1 else { return pieces }
        var packages: [String] = []
        var current = pieces[0]
        // The candidate container: everything to the left of the `!` under test.
        var prefix = pieces[0]
        for piece in pieces.dropFirst() {
            if nestedDepth > 0 || partNames.contains(prefix) {
                packages.append(current)
                current = piece
            } else {
                current += "!" + piece
            }
            prefix += "!" + piece
        }
        packages.append(current)
        return packages
    }

    private static func insert(
        part: InventoryPackagePart,
        name: String,
        diff: Diff,
        severity: InventorySeverity?,
        partNames: Set<String>,
        into root: MutableNode
    ) {
        let split = segments(of: name, partNames: partNames, nestedDepth: part.nestedDepth)
        guard !split.segments.isEmpty else { return }
        var cursor = root
        var idPrefix = ""
        for (index, segment) in split.segments.enumerated() {
            // Rebuild the id with the separator the contract used, so a nested
            // package's children keep their `outer!inner` spelling.
            idPrefix = idPrefix.isEmpty
                ? segment
                : idPrefix + (split.nestedPackageIndices.contains(index - 1) ? "!" : "/") + segment
            cursor = cursor.child(named: segment, id: idPrefix)
            if index == split.segments.count - 1 {
                cursor.assign(part: part, partName: name, diff: diff, severity: severity)
            } else if split.nestedPackageIndices.contains(index) {
                cursor.isNestedPackage = true
            }
        }
    }

    /// Mutable scaffolding; nothing outside `build` ever sees one.
    private final class MutableNode {
        let name: String
        let id: String
        var order: [String] = []
        var childrenByName: [String: MutableNode] = [:]
        var part: InventoryPackagePart?
        var partName: String?
        var diff: Diff = .unchanged
        var severity: InventorySeverity?
        var isNestedPackage = false

        init(name: String, id: String) {
            self.name = name
            self.id = id
        }

        func child(named name: String, id: String) -> MutableNode {
            if let existing = childrenByName[name] { return existing }
            let node = MutableNode(name: name, id: id)
            childrenByName[name] = node
            order.append(name)
            return node
        }

        func assign(part: InventoryPackagePart, partName: String, diff: Diff, severity: InventorySeverity?) {
            self.part = part
            self.partName = partName
            self.diff = diff
            self.severity = severity
        }

        /// Folders first, then parts, each alphabetically and case-insensitively --
        /// the ordering a file browser uses, and stable regardless of the order the
        /// inventory happened to list its entries in.
        func finish() -> [Node] {
            order.compactMap { childrenByName[$0] }
                .map { $0.node() }
                .sorted { lhs, rhs in
                    if (lhs.children != nil) != (rhs.children != nil) {
                        return lhs.children != nil
                    }
                    return lhs.name.localizedStandardCompare(rhs.name) == .orderedAscending
                }
        }

        func node() -> Node {
            let children = finish()
            let descendantSeverity = children.compactMap(\.severity).max()
            let severity = [severity, descendantSeverity].compactMap { $0 }.max()
            return Node(
                id: id,
                name: name,
                partName: partName,
                kind: part?.kind,
                contentType: part?.contentType,
                size: part?.size,
                diff: diff,
                severity: severity,
                isNestedPackage: isNestedPackage,
                nestedDepth: part?.nestedDepth ?? 0,
                children: children.isEmpty ? nil : children
            )
        }
    }
}
