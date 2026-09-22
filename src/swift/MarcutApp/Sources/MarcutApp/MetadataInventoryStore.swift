import Foundation

extension Notification.Name {
    /// Posted by `FileAccessCoordinator.clearMetadataReportCache()`. The on-disk
    /// metadata reports are gone, so any in-memory inventory record pointing at
    /// them is stale.
    static let marcutMetadataReportCacheCleared = Notification.Name("marcut.metadataReportCacheCleared")
}

/// The small, always-resident summary of one inventory. A document row shows a
/// severity pill from this without any decoded inventory in memory -- the whole
/// point of splitting header from body (plan risk R8: inventory size and scan
/// time on media-heavy batches).
struct InventoryHeader: Equatable {
    let mode: InventoryMode
    /// The legacy `summary.report_type` (`"metadata_only"` / `"scrub"`) when the
    /// report carried one, else `nil`.
    let reportType: String?
    let inventoryVersion: Int
    let severityCounts: [InventorySeverity: Int]
    let integrityOK: Bool?
    let topSeverity: InventorySeverity?
    let createdAt: Date

    init(
        mode: InventoryMode,
        reportType: String?,
        inventoryVersion: Int,
        severityCounts: [InventorySeverity: Int],
        integrityOK: Bool?,
        topSeverity: InventorySeverity?,
        createdAt: Date = Date()
    ) {
        self.mode = mode
        self.reportType = reportType
        self.inventoryVersion = inventoryVersion
        self.severityCounts = severityCounts
        self.integrityOK = integrityOK
        self.topSeverity = topSeverity
        self.createdAt = createdAt
    }

    init(inventory: MetadataInventory, reportType: String? = nil, createdAt: Date = Date()) {
        self.init(
            mode: inventory.mode,
            reportType: reportType,
            inventoryVersion: inventory.inventoryVersion,
            severityCounts: inventory.severityCounts,
            integrityOK: inventory.integrity?.ok,
            topSeverity: inventory.topSeverity,
            createdAt: createdAt
        )
    }

    /// Total observations, i.e. the sum over every severity bucket.
    var observationCount: Int {
        severityCounts.values.reduce(0, +)
    }

    func count(_ severity: InventorySeverity) -> Int {
        severityCounts[severity] ?? 0
    }
}

/// Owns every metadata inventory this session has produced: a per-document,
/// per-kind record with its on-disk paths and header, plus an LRU of at most
/// four decoded inventories (64 MB) so the explorer can open one without the
/// app holding every batch document's inventory at once.
///
/// Decoding never happens on the main actor: `inventory(for:)` reloads from
/// `jsonURL` on a detached task and hands back the decoded value. Eviction is
/// wired to the same points `FileAccessCoordinator.clearMetadataReportCache()`
/// runs, because a record whose JSON has been erased must not linger.
@MainActor
final class MetadataInventoryStore: ObservableObject {
    /// Which run produced an inventory. `postScrubInspect` is the verification
    /// re-inspection of a scrubbed output (S4), kept distinct from the `scrub`
    /// run's own inventory.
    enum Kind: String, CaseIterable, Hashable {
        case inspect
        case scrub
        case postScrubInspect

        /// What a picker or a window subtitle calls this record. "Verification" for
        /// `postScrubInspect`: it is an inspection of the scrubbed output, and
        /// naming it after what it proves rather than after when it ran is what
        /// makes it legible next to the scrub's own inventory.
        var title: String {
            switch self {
            case .inspect: "Inspection"
            case .scrub: "Scrub"
            case .postScrubInspect: "Verification"
            }
        }
    }

    struct RecordID: Hashable {
        let documentID: UUID
        let kind: Kind

        init(documentID: UUID, kind: Kind) {
            self.documentID = documentID
            self.kind = kind
        }
    }

    struct Record: Identifiable {
        let id: RecordID
        var jsonURL: URL?
        var htmlURL: URL?
        var scrubbedOutputURL: URL?
        var header: InventoryHeader
    }

    enum StoreError: Error, LocalizedError {
        case unknownRecord(RecordID)
        case noJSONPath(RecordID)
        case noInventoryInReport(URL)
        /// N2: the record for `id` still exists after the load's `await`, but it is not the
        /// SAME record that was current when the load started -- a re-register (or an
        /// evict immediately followed by a fresh register) landed while the load was in
        /// flight. Distinct from `.unknownRecord`, which means the id has no record at all.
        case recordChanged(RecordID)

        var errorDescription: String? {
            switch self {
            case .unknownRecord:
                "No metadata inventory has been recorded for this document."
            case .noJSONPath:
                "The metadata inventory for this document has no report file to load."
            case let .noInventoryInReport(url):
                "\(url.lastPathComponent) does not contain a v2 metadata inventory."
            case .recordChanged:
                "The metadata inventory for this document changed while it was loading. Try again."
            }
        }
    }

    /// Header-only records, safe to keep for every document in a batch.
    @Published private(set) var records: [RecordID: Record] = [:]

    /// Bumped for a `RecordID` on every `register`, `evict`, or `clearAll` that touches it
    /// (N2). An in-flight `inventory(for:)` load captures the generation for its id before its
    /// `await`; if the generation has moved by the time it resumes, the SAME id now names a
    /// different record (or was evicted and re-registered) and the stale load's result must not
    /// be cached over it -- the pre-existing `records[id] != nil` check alone only catches "the
    /// record is gone", not "the record was replaced".
    ///
    /// O1: an id's entry is removed once no record remains for it (`evict`/`clearAll`), so a
    /// long batch session that keeps burning and re-adding documents does not grow this
    /// dictionary forever. Values come from a single ever-increasing `nextGeneration` counter
    /// shared across every id, rather than each id counting from its own 0 -- if pruning let a
    /// per-id counter restart at 1, an evict-then-immediately-re-register racing an in-flight
    /// load could land on the exact same number the load captured, which a per-id counter
    /// cannot tell apart from "nothing happened".
    private var generations: [RecordID: Int] = [:]
    private var nextGeneration = 1

    private func bumpGeneration(_ id: RecordID) {
        generations[id] = nextGeneration
        nextGeneration += 1
    }

    /// Removes `id`'s generation entry entirely, once its record is gone. Call
    /// after `bumpGeneration`, never before -- an in-flight load must still see a
    /// changed (indeed absent) generation, not silently keep comparing against a
    /// stale captured value that happens to match a later re-insertion.
    private func pruneGeneration(_ id: RecordID) {
        generations.removeValue(forKey: id)
    }

    /// LRU of decoded inventories. `NSCache` evicts on its own under memory
    /// pressure, which is exactly the desired behavior: `inventory(for:)` reloads
    /// from disk on a miss. `countLimit` is the bound that actually governs this
    /// cache in practice -- four entries' worth of decoded inventories rarely
    /// approaches `totalCostLimit`'s 64 MB before the count limit itself starts
    /// evicting. `cost` (F11) is therefore a nominal hint `NSCache` may use to
    /// prioritize *which* entry to drop, not a tracked/enforced budget: neither
    /// limit is a hard guarantee (Apple's docs call both advisory).
    private let cache: NSCache<NSString, CachedInventory> = {
        let cache = NSCache<NSString, CachedInventory>()
        cache.countLimit = 4
        cache.totalCostLimit = 64 * 1024 * 1024
        return cache
    }()

    /// A rough byte-size stand-in for `NSCache`'s nominal `cost` when the
    /// caller has no measured `jsonByteCount` -- e.g. an inventory registered
    /// directly (tests, or a caller that built one in memory) rather than
    /// decoded from a JSON payload the bridge measured (F11). ~500 bytes per
    /// observation is a coarse guess at what that observation would serialize
    /// to, good enough for a hint that only influences eviction ordering.
    /// Not `private`: exercised directly by `testInventoryStoreRegisterEstimatesCostWhenByteCountIsNil`
    /// (F11) via `@testable import`, which cannot see a `private` member declared in this file
    /// from the separate test-target file it lives in.
    static func estimatedCost(for inventory: MetadataInventory) -> Int {
        max(1, inventory.observations.count * 500)
    }

    /// Loads and decodes a report JSON off the main actor. Overridable so tests
    /// can inject a loader that suspends on a continuation to make the
    /// `inventory(for:)` race in F4 deterministic, instead of racing a real
    /// file read.
    var loader: (URL) async throws -> (inventory: MetadataInventory, byteCount: Int) = { url in
        try await MetadataInventoryStore.load(from: url)
    }

    /// Boxes a decoded inventory for `NSCache`, which only stores classes.
    private final class CachedInventory {
        let inventory: MetadataInventory
        init(_ inventory: MetadataInventory) { self.inventory = inventory }
    }

    private var cacheClearedObserver: NSObjectProtocol?

    init(observeCacheClearing: Bool = true) {
        guard observeCacheClearing else { return }
        cacheClearedObserver = NotificationCenter.default.addObserver(
            forName: .marcutMetadataReportCacheCleared,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.clearAll()
            }
        }
    }

    deinit {
        if let cacheClearedObserver {
            NotificationCenter.default.removeObserver(cacheClearedObserver)
        }
    }

    // MARK: - Registration

    /// Records (or replaces) the inventory produced for `documentID` by a run of
    /// `kind`. `inventory` is the already-decoded value when the bridge decoded
    /// one in-process; pass `nil` (with a `jsonURL`) when the payload was too
    /// large to decode inline, and the first `inventory(for:)` loads it lazily.
    @discardableResult
    func register(
        documentID: UUID,
        kind: Kind,
        inventory: MetadataInventory?,
        header: InventoryHeader? = nil,
        jsonURL: URL? = nil,
        htmlURL: URL? = nil,
        scrubbedOutputURL: URL? = nil,
        jsonByteCount: Int? = nil
    ) -> Record? {
        let id = RecordID(documentID: documentID, kind: kind)
        guard let resolvedHeader = header ?? inventory.map({ InventoryHeader(inventory: $0) }) else {
            // Nothing to record: no decoded inventory and no caller-supplied header.
            return nil
        }

        let record = Record(
            id: id,
            jsonURL: jsonURL,
            htmlURL: htmlURL,
            scrubbedOutputURL: scrubbedOutputURL,
            header: resolvedHeader
        )
        records[id] = record
        bumpGeneration(id)

        if let inventory {
            cache.setObject(
                CachedInventory(inventory),
                forKey: Self.cacheKey(id),
                cost: jsonByteCount ?? Self.estimatedCost(for: inventory)
            )
        } else {
            cache.removeObject(forKey: Self.cacheKey(id))
        }
        return record
    }

    func record(for documentID: UUID, kind: Kind) -> Record? {
        records[RecordID(documentID: documentID, kind: kind)]
    }

    func records(for documentID: UUID) -> [Record] {
        Kind.allCases.compactMap { records[RecordID(documentID: documentID, kind: $0)] }
    }

    /// Headers for one document, keyed by kind -- the shape `DocumentItem`
    /// publishes for its row UI.
    func headers(for documentID: UUID) -> [Kind: InventoryHeader] {
        var result: [Kind: InventoryHeader] = [:]
        for kind in Kind.allCases {
            if let record = records[RecordID(documentID: documentID, kind: kind)] {
                result[kind] = record.header
            }
        }
        return result
    }

    // MARK: - Loading

    /// The decoded inventory for a record: the cached copy when it is still
    /// resident, otherwise a fresh load from `jsonURL` performed off the main
    /// actor. Throws when the record is unknown, has no JSON path, or the report
    /// on disk carries no v2 inventory.
    ///
    /// F4: `records` is checked *before* the cache (not after), and re-checked
    /// *after* the `await` before caching the freshly loaded value. Without the
    /// second check, `evict(documentID:)`/`clearAll()` running while the load is
    /// in flight would not stop this call from resurrecting a cache entry for a
    /// document that was just removed or whose on-disk report was just burned --
    /// the two would disagree until the next eviction.
    ///
    /// N2: the post-`await` check also re-reads `generations[id]` and compares it against the
    /// generation captured before the `await`. `records[id] != nil` alone is not enough -- a
    /// re-register during the load leaves `records[id]` non-nil (it is simply a different
    /// record now), so without the generation check this method would cache the stale load's
    /// result over the newer registration.
    ///
    /// O1: `generations[id]` is compared as an `Optional` (via `-1`, a value `nextGeneration`
    /// never produces, standing in for "pruned/never seen") rather than defaulting a missing
    /// entry to the captured value's own default -- an id whose generation entry was pruned
    /// (evicted with no re-register) must read as changed, not as coincidentally unchanged.
    func inventory(for id: RecordID) async throws -> MetadataInventory {
        guard records[id] != nil else { throw StoreError.unknownRecord(id) }
        if let cached = cache.object(forKey: Self.cacheKey(id)) {
            return cached.inventory
        }
        guard let record = records[id] else { throw StoreError.unknownRecord(id) }
        guard let jsonURL = record.jsonURL else { throw StoreError.noJSONPath(id) }
        let generationAtLoad = generations[id] ?? -1

        let loaded = try await loader(jsonURL)
        guard records[id] != nil else { throw StoreError.unknownRecord(id) }
        guard generations[id] ?? -1 == generationAtLoad else { throw StoreError.recordChanged(id) }
        cache.setObject(CachedInventory(loaded.inventory), forKey: Self.cacheKey(id), cost: loaded.byteCount)
        return loaded.inventory
    }

    func inventory(for documentID: UUID, kind: Kind) async throws -> MetadataInventory {
        try await inventory(for: RecordID(documentID: documentID, kind: kind))
    }

    /// Reads and decodes a report JSON off the main actor. `nonisolated` plus
    /// `Task.detached` keeps both the file read and the decode away from the UI.
    nonisolated static func load(from url: URL) async throws -> (inventory: MetadataInventory, byteCount: Int) {
        try await Task.detached(priority: .userInitiated) {
            let data = try Data(contentsOf: url)
            guard let inventory = try MetadataInventory.decode(data) else {
                throw StoreError.noInventoryInReport(url)
            }
            return (inventory, data.count)
        }.value
    }

    // MARK: - Eviction

    /// Drops every record and cached inventory for one document (its files were
    /// burned, or the row was removed).
    func evict(documentID: UUID) {
        for kind in Kind.allCases {
            let id = RecordID(documentID: documentID, kind: kind)
            records.removeValue(forKey: id)
            cache.removeObject(forKey: Self.cacheKey(id))
            bumpGeneration(id)
            pruneGeneration(id)
        }
    }

    /// Drops a record's decoded body and bumps its generation, keeping the record
    /// (its header and file URLs) so a later open re-reads the file on disk --
    /// what a report rewritten in place (coverage gap E) needs.
    func invalidateBody(documentID: UUID, kind: Kind) {
        let id = RecordID(documentID: documentID, kind: kind)
        guard records[id] != nil else { return }
        cache.removeObject(forKey: Self.cacheKey(id))
        bumpGeneration(id)
        lastInvalidatedBody = id
    }

    /// The record whose body was last invalidated, published so an explorer
    /// window that is already showing it reloads rather than keeping a body the
    /// file on disk has outgrown.
    @Published private(set) var lastInvalidatedBody: RecordID?

    func evict(_ id: RecordID) {
        records.removeValue(forKey: id)
        cache.removeObject(forKey: Self.cacheKey(id))
        bumpGeneration(id)
        pruneGeneration(id)
    }

    /// Drops everything. Wired to the same app-open/app-close points that clear
    /// the on-disk metadata report cache, so the two never disagree. Every id with a captured
    /// generation is invalidated (N2): a load in flight for any of them will see its captured
    /// generation no longer match after this returns. Every entry is then pruned (O1): nothing
    /// remains to bump generations for once every record is gone.
    func clearAll() {
        records.removeAll()
        cache.removeAllObjects()
        for id in Array(generations.keys) {
            bumpGeneration(id)
            pruneGeneration(id)
        }
    }

    private static func cacheKey(_ id: RecordID) -> NSString {
        "\(id.documentID.uuidString)#\(id.kind.rawValue)" as NSString
    }
}
