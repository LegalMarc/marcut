import Foundation
import SwiftUI

/// Everything the explorer can do that reaches outside itself, injected as plain
/// closures.
///
/// The explorer window is opened from a document row, a toolbar button and a menu
/// command, and each of those has a different owner; more importantly, the explorer
/// must not hold `DocumentRedactionViewModel` (or `BatchCoordinator`) directly, or
/// every section view would transitively depend on the batch state machine and the
/// whole thing would be untestable without one. Closures keep the dependency one-way.
struct ExplorerActions {
    /// Open the HTML report in the existing report viewer.
    var openHTMLReport: () -> Void = {}
    /// Save the HTML+JSON pair through the app's normal save flow.
    var saveHTMLReport: () -> Void = {}
    /// Share the HTML report, behind the same disclosure confirmation the report
    /// viewer uses.
    var shareHTMLReport: () -> Void = {}
    /// Byte-copy the inventory JSON somewhere the user picks.
    var exportJSON: () -> Void = {}
    /// Burn the report, its siblings and any `forensic_explorer/` tree, then evict
    /// the store record and clear the row's headers.
    var burn: () -> Void = {}
    /// Open Settings with the metadata sheet focused on the given Python setting
    /// key. Returns false when this build has no such setting -- Python's phases run
    /// ahead of Swift's, so an inventory can name one whose Swift mirror has not
    /// landed yet (`normalize_container`/`anonymize_revision_authors`, S6) -- and the
    /// explorer says so instead of silently opening an unfocused sheet.
    var jumpToSetting: (String) -> Bool = { _ in false }
    /// Put a string on the pasteboard.
    var copy: (String) -> Void = { _ in }
    /// Re-run the scrub with the settings the confirmation sheet resolved, and
    /// persist them as the user's own when the second argument is true. `nil` when
    /// this explorer has no document to scrub.
    var scrubWithRecommendedSettings: ((MetadataCleaningSettings, Bool) -> Void)?
    /// The user's currently-saved metadata settings -- the floor the recommendation
    /// starts from, so accepting it can only ever turn more things on.
    var currentMetadataSettings: () -> MetadataCleaningSettings = { .default }

    // MARK: S4 -- the package section's outward edges

    /// The directory the inventory JSON was written to. Every `export_path` the
    /// report names is resolved against it through `ReportPathContainment`, and
    /// nothing outside it is ever read.
    var reportDirectory: () -> URL? = { nil }
    /// Reveal one already-containment-checked file in Finder. Reveal, never open:
    /// the explorer must not launch a file a hostile document put on disk.
    var revealInFinder: (URL) -> Void = { _ in }
    /// The scrubbed output this record produced, when the store recorded one and the
    /// app can still reach it under its destination scope. `nil` disables the
    /// "scrubbed output" actions rather than letting them fail at the click.
    var scrubbedOutputURL: () -> URL? = { nil }
    /// Re-run the inspect path over the scrubbed output and register the result as a
    /// `.postScrubInspect` ("Verification") record. `nil` when this explorer has no
    /// scrubbed output to verify.
    var reinspectScrubbedOutput: (() async -> Bool)?
    /// Whether the app is already busy with Python work. F3: every Python call goes
    /// through one FIFO worker thread, so a re-inspection queued behind a batch sits
    /// there until the 120 s bridge watchdog fires and reports a failure that was
    /// really just a queue. `DocumentRedactionViewModel.isBusyForPythonWork` -- the
    /// same predicate `ContentView`'s Extract Metadata button is disabled by.
    var isAppBusy: () -> Bool = { false }
}

/// One category tile on the Overview.
struct ExplorerCategoryCard: Identifiable, Equatable {
    let category: InventoryCategory
    let count: Int
    let topSeverity: InventorySeverity?
    /// The most severe observation's before-value, trimmed -- a concrete example of
    /// what this category means in *this* document rather than in the abstract.
    let example: String?

    var id: String {
        category.rawValue
    }
}

/// The Overview's whole model, derived once per (inventory, filter, snapshot).
///
/// Not `Equatable`: `remaining` holds `InventoryObservation`s, and the decode mirror
/// deliberately does not conform (a contract type with `JSONValue` payloads has no
/// obvious equality). Recomputation is driven by the view model's generation counter,
/// not by comparing overviews.
struct ExplorerOverview {
    let mode: InventoryMode
    let preset: String?
    let marcutVersion: String?
    let fileName: String?
    let sha256: String?
    /// Total bytes of the package's parts. The contract's `FileRef` carries only
    /// `file_name`/`sha256` (it deliberately never carries a path or a size), so the
    /// size shown is the package side's `total_bytes`, which is what the inventory
    /// actually measures.
    let packageBytes: Int?
    let partCount: Int?

    let topSeverity: InventorySeverity?
    let severityCounts: [InventorySeverity: Int]
    let actionCounts: [InventoryAction: Int]
    let categoryCards: [ExplorerCategoryCard]

    let integrityOK: Bool?
    let integrityIssueCount: Int
    let preexistingIssueCount: Int

    /// Observations that leave data in the output at `medium` severity or above,
    /// most severe first -- the "what remains" list.
    let remaining: [InventoryObservation]
    let residualCount: Int

    var criticalCount: Int {
        severityCounts[.critical] ?? 0
    }

    var highCount: Int {
        severityCounts[.high] ?? 0
    }

    var observationCount: Int {
        severityCounts.values.reduce(0, +)
    }

    /// Ordered severity buckets for the stacked bar, always in the fixed contract
    /// order with zeroes included so the bar's segment order never depends on data.
    var orderedSeverityCounts: [(severity: InventorySeverity, count: Int)] {
        InventorySeverity.displayOrder.map { ($0, severityCounts[$0] ?? 0) }
    }

    var orderedActionCounts: [(action: InventoryAction, count: Int)] {
        InventoryAction.displayOrder.compactMap { action in
            guard let count = actionCounts[action], count > 0 else { return nil }
            return (action, count)
        }
    }
}

/// The explorer's whole UI state and every derivation the section views render.
///
/// Views stay thin by contract: they read published state and memoized derived
/// values from here and call `reveal`/`ExplorerActions`, and every filtering,
/// counting and aggregation rule lives in `Analysis/` reducers this class calls.
@MainActor
final class MetadataExplorerViewModel: ObservableObject {
    enum LoadState: Equatable {
        case loading
        case loaded(MetadataInventory)
        case failed(String)

        static func == (lhs: LoadState, rhs: LoadState) -> Bool {
            switch (lhs, rhs) {
            case (.loading, .loading): true
            case let (.failed(a), .failed(b)): a == b
            // Two `.loaded` states are never compared for equality in the UI; the
            // generation counter is what drives recomputation.
            case (.loaded, .loaded): true
            default: false
            }
        }
    }

    // MARK: Published state

    @Published private(set) var state: LoadState = .loading
    @Published var section: ExplorerSection = .overview
    @Published var criteria = InventoryFilter.Criteria()
    @Published var selectedObservationIDs: Set<String> = []
    @Published var selectedResidualIDs: Set<String> = []
    /// The identity highlighted in the Identities section, driving which bipartite
    /// links and which source parts are lit. Selection (not hover) lives here
    /// because it survives a re-render and is what the table and the diagram share.
    @Published var selectedIdentityIDs: Set<String> = []
    /// The source part selected on the right-hand column, the mirror of the above.
    @Published var selectedSourcePart: String?
    @Published var selectedLocationIDs: Set<String> = []
    @Published var selectedTimelineEventID: String?
    /// The package part selected in the tree, which is what the Package inspector
    /// previews. A contract part name, not a node id, so a reveal can name it
    /// without knowing how the tree spells its folders.
    @Published var selectedPartName: String?
    /// Folders the tree has expanded, so `reveal(part:)` can open exactly the ones
    /// that make the selected part visible.
    @Published var expandedPackageNodeIDs: Set<String> = []
    /// The session highlighted in the Editing Sessions section: selecting a bar in
    /// the legend, or a row in the table, dims every other session's paragraphs in
    /// the strip. Selection, not hover -- hover lives in `SessionStripView` itself
    /// (the S3 F8 lesson: hover state on a section re-evaluates the whole section's
    /// body on every mouse move, table included).
    @Published var selectedSessionIndex: Int?
    /// The paragraph whose popover is pinned open by a click in the strip.
    @Published var pinnedParagraphIndex: Int?
    /// Which measure the Editing Sessions bar chart plots.
    @Published var sessionMetric: SessionMetric = .charCount

    /// Set when a package action (reveal, re-inspect, load full text) could not be
    /// carried out; the view shows it as an alert and clears it.
    @Published var packageActionMessage: String?
    /// True while a verification re-inspection is running, so the action can be
    /// disabled rather than queued twice.
    @Published private(set) var isReinspecting = false

    /// Set when a jump names a setting this build does not have; the view shows it
    /// as an alert and clears it.
    @Published var settingUnavailableMessage: String?

    /// The pending "Scrub with Recommended Settings" confirmation, or `nil` when
    /// the sheet is closed. Non-nil presents the sheet; the sheet is what actually
    /// runs the scrub, through `confirmRecommendedScrub()`.
    @Published var recommendedScrub: RecommendedScrubProposal?

    /// Set when `revealObservation(id:)` cannot show the named observation in any
    /// snapshot this build can switch to; the view shows it as a short alert and
    /// clears it. `reveal(observationID:)` itself stays a pure no-op (used directly
    /// by tests), so this is a separate wrapper rather than a side effect inside it.
    @Published var revealUnavailableMessage: String?

    /// Which side of the scrub the observation list shows. Always `.before` for an
    /// inspect inventory: nothing happened, so "after" would be the same list under
    /// a misleading label. The picker is hidden in that case (`supportsSnapshots`).
    @Published var snapshot: InventoryFilter.Snapshot = .before {
        didSet {
            if !supportsSnapshots, snapshot != .before {
                snapshot = .before
            }
        }
    }

    let documentID: UUID
    let recordKind: MetadataInventoryStore.Kind
    let documentName: String
    let actions: ExplorerActions

    /// Bumped on every load, so the memoization key changes when the body does.
    private var generation = 0

    init(
        documentID: UUID,
        recordKind: MetadataInventoryStore.Kind,
        documentName: String,
        actions: ExplorerActions = ExplorerActions()
    ) {
        self.documentID = documentID
        self.recordKind = recordKind
        self.documentName = documentName
        self.actions = actions
    }

    // MARK: Loading

    var inventory: MetadataInventory? {
        if case let .loaded(inventory) = state {
            return inventory
        }
        return nil
    }

    /// True once a body is resident. The toolbar and every section gate on this.
    var isLoaded: Bool {
        inventory != nil
    }

    /// Only a scrub inventory has two sides to compare.
    var supportsSnapshots: Bool {
        inventory?.mode == .scrub
    }

    /// Enters `.loading` and invalidates every memoized derivation.
    ///
    /// N5: bumping the generation here (not only in `apply`/`fail`) is what stops a
    /// reload from serving the *previous* inventory's filtered observations,
    /// overview and section counts while the new body is still being read -- the
    /// memoization key is the generation, so leaving it unchanged made the stale
    /// values look current.
    func beginLoading() {
        generation += 1
        derivedKey = nil
        state = .loading
    }

    func load(from store: MetadataInventoryStore) async {
        beginLoading()
        do {
            let inventory = try await store.inventory(for: documentID, kind: recordKind)
            apply(inventory)
        } catch {
            state = .failed(error.localizedDescription)
        }
    }

    /// Re-reads this window's record after the store invalidated its body (a
    /// report rewritten in place, coverage gap E), keeping the section the reader
    /// was on rather than jumping back to Overview.
    func reloadIfInvalidated(_ id: MetadataInventoryStore.RecordID?, from store: MetadataInventoryStore) async {
        guard let id, id.documentID == documentID, id.kind == recordKind, hasEverLoaded else { return }
        let current = section
        await load(from: store)
        if case .failed = state {
            // A second invalidation while the first reload was in flight bumps
            // the record's generation under it (`StoreError.recordChanged`);
            // one more read settles on the latest body instead of an error.
            await load(from: store)
        }
        section = current
    }

    /// True once any body has been resident, so a reload can be driven even while
    /// a previous load is mid-flight (when `isLoaded` is momentarily false).
    private(set) var hasEverLoaded = false

    /// Installs a decoded inventory directly (the bridge already had one, or a test
    /// supplies one) and resets every derivation.
    func apply(_ inventory: MetadataInventory) {
        generation += 1
        derivedKey = nil
        hasEverLoaded = true
        state = .loaded(inventory)
        if inventory.mode != .scrub {
            snapshot = .before
        }
        section = .overview
        selectedObservationIDs = []
        selectedIdentityIDs = []
        selectedSourcePart = nil
        selectedLocationIDs = []
        selectedTimelineEventID = nil
        selectedPartName = nil
        expandedPackageNodeIDs = []
        selectedSessionIndex = nil
        pinnedParagraphIndex = nil
    }

    func fail(_ message: String) {
        generation += 1
        derivedKey = nil
        state = .failed(message)
    }

    // MARK: Memoized derivations

    private struct DerivedKey: Equatable {
        let generation: Int
        let criteria: InventoryFilter.Criteria
        let snapshot: InventoryFilter.Snapshot
    }

    private var derivedKey: DerivedKey?
    private var cachedFiltered: [InventoryObservation] = []
    private var cachedOverview: ExplorerOverview?
    private var cachedSectionCounts: [ExplorerSection: Int] = [:]
    private var cachedAvailableParts: [String] = []
    private var cachedAvailableCategories: [InventoryCategory] = []
    private var cachedAvailableActions: [InventoryAction] = []
    private var cachedAvailableSeverities: [InventorySeverity] = []
    private var cachedIdentityGraph = IdentityLinker.Graph.empty
    private var cachedTimeline = TimelineAnalyzer.Model.empty
    private var cachedFilteredTimelinePoints: [TimelineAnalyzer.Point] = []
    private var cachedFilteredUnplacedTimelineEvents: [TimelineAnalyzer.UnplacedEvent] = []
    private var cachedLocations: [InventoryLocation] = []
    private var cachedCorrelationIDs: [InventoryCorrelationID] = []
    private var cachedContentLeaks: [InventoryContentLeak] = []
    private var cachedPackageTree = PackageTreeBuilder.Tree.empty
    private var cachedSessionModel = SessionMapModel.Model.empty
    private var cachedFilteredSessions: [InventorySession] = []

    /// Bumped once per actual recomputation (a cache miss), not per access.
    /// Internal (not private) so a test can assert that repeated access with an
    /// unchanged generation is a cache hit rather than re-deriving every value on
    /// every SwiftUI body evaluation (F5).
    private(set) var recomputeCount = 0

    private func recomputeIfNeeded() {
        let key = DerivedKey(generation: generation, criteria: criteria, snapshot: snapshot)
        guard derivedKey != key else { return }
        derivedKey = key
        recomputeCount += 1
        guard let inventory else {
            cachedFiltered = []
            cachedOverview = nil
            cachedSectionCounts = [:]
            cachedAvailableParts = []
            cachedAvailableCategories = []
            cachedAvailableActions = []
            cachedAvailableSeverities = []
            cachedIdentityGraph = .empty
            cachedTimeline = .empty
            cachedFilteredTimelinePoints = []
            cachedFilteredUnplacedTimelineEvents = []
            cachedLocations = []
            cachedCorrelationIDs = []
            cachedContentLeaks = []
            cachedPackageTree = .empty
            cachedFilteredSessions = []
            return
        }

        cachedFiltered = InventoryFilter.observations(
            inventory.observations, criteria: criteria, snapshot: snapshot
        )
        cachedOverview = Self.makeOverview(inventory: inventory, filtered: cachedFiltered)

        // Facets follow the snapshot, not the full criteria (see the doc comment on
        // `availableParts` etc.), so they are derived from snapshot-filtered
        // observations rather than `cachedFiltered`, but still cached on the same
        // generation-keyed cycle so a criteria-only change does not force every
        // SwiftUI body evaluation to re-filter and re-sort the whole inventory.
        let snapshotObservations = inventory.observations.filter { InventoryFilter.inSnapshot($0, snapshot) }
        cachedAvailableParts = InventoryFilter.availableParts(snapshotObservations)
        cachedAvailableCategories = InventoryFilter.availableCategories(snapshotObservations)
        cachedAvailableActions = InventoryFilter.availableActions(snapshotObservations)
        let presentSeverities = Set(snapshotObservations.map(\.severity))
        cachedAvailableSeverities = InventorySeverity.displayOrder.filter(presentSeverities.contains)

        // The insight sections follow the search box (see
        // `InventoryFilter.identities(_:query:)` for why not the observation
        // facets) and, per F1, the current snapshot: an identity, location or
        // content-leak entry backed only by an out-of-snapshot observation is
        // dropped, exactly as the Observations table itself would drop it. They
        // are derived on this same generation-keyed cycle so a section view's
        // `body` never rebuilds a graph or re-runs the timeline rules on every
        // render.
        let query = criteria.query
        cachedIdentityGraph = IdentityLinker.build(
            identities: InventoryFilter.identities(inventory.identities, query: query),
            observations: inventory.observations,
            snapshot: snapshot
        )
        cachedTimeline = TimelineAnalyzer.build(inventory: inventory, now: now(), snapshot: snapshot)

        // F3: `filteredTimelinePoints`/`filteredUnplacedTimelineEvents` used to
        // re-filter the whole timeline by the search box on every access -- every
        // `TimelineSectionView.body` evaluation, including ones the query never
        // changed -- rather than being part of this generation-keyed cache.
        let trimmedQuery = query.trimmingCharacters(in: .whitespaces)
        if trimmedQuery.isEmpty {
            cachedFilteredTimelinePoints = cachedTimeline.points
            cachedFilteredUnplacedTimelineEvents = cachedTimeline.unplaced
        } else {
            let allowed = Set(InventoryFilter.timelineEvents(inventory.timeline, query: query).map(\.id))
            cachedFilteredTimelinePoints = cachedTimeline.points.filter { allowed.contains($0.id) }
            cachedFilteredUnplacedTimelineEvents = cachedTimeline.unplaced.filter { allowed.contains($0.id) }
        }

        cachedLocations = InventoryFilter.locations(
            inventory.locations, query: query, snapshot: snapshot, observations: inventory.observations
        )
        // Correlation ids carry no observation join in the frozen contract (no
        // `correlation_refs` on `InventoryObservation`), so there is no data path
        // to scope them to a snapshot; see the S3 review deviation note.
        cachedCorrelationIDs = InventoryFilter.correlationIDs(inventory.correlationIDs, query: query)
        cachedContentLeaks = InventoryFilter.contentLeaks(inventory.contentLeakage, query: query, snapshot: snapshot)

        // The package tree follows the snapshot (Before is the input package, After
        // the output plus what the scrub removed) but deliberately not the search
        // box: a tree with its middle nodes filtered out is not a container listing
        // any more, and the Observations table is where searching belongs.
        cachedPackageTree = PackageTreeBuilder.build(
            package: inventory.package,
            diff: inventory.diff,
            observations: inventory.observations,
            snapshot: snapshot
        )

        // S5: the session map describes the *input* document -- rsids are what the
        // producing application wrote, and Marcut's scrub does not rewrite them --
        // so it is built once and shown in both snapshots, labelled "(input
        // document)" rather than silently implying the After package was measured.
        // The search box does filter the table (by rsid and author), the way it
        // filters every other insight section's list.
        cachedFilteredSessions = InventoryFilter.sessions(
            sessionModel(forGeneration: inventory).sessions, query: query
        )

        // F7: section badges must equal what the section body actually shows --
        // computed after the snapshot/search-filtered collections above exist,
        // rather than the inventory's raw, unfiltered totals.
        cachedSectionCounts = Self.makeSectionCounts(
            inventory: inventory,
            filtered: cachedFiltered,
            identityCount: cachedIdentityGraph.nodes.count,
            timelineCount: cachedFilteredTimelinePoints.count + cachedFilteredUnplacedTimelineEvents.count,
            locationCount: cachedLocations.count,
            correlationCount: cachedCorrelationIDs.count,
            leakCount: cachedContentLeaks.count,
            sessionCount: cachedFilteredSessions.count
        )
    }

    /// The clock the timeline rules read. Injectable so "is this timestamp in the
    /// future" is a test, not a thing that depends on the day the suite runs.
    var now: () -> Date = Date.init

    /// The identity graph for the current search, memoized per generation.
    var identityGraph: IdentityLinker.Graph {
        recomputeIfNeeded()
        return cachedIdentityGraph
    }

    /// The timeline model: points, unplaceable events and merged anomalies.
    ///
    /// Deliberately *not* filtered by the search box. The anomaly rules compare
    /// events against each other (created vs modified, a revision against the
    /// document's lifetime), so running them over a subset would invent anomalies
    /// that do not exist; the section filters its visible points instead
    /// (`filteredTimelinePoints`).
    var timeline: TimelineAnalyzer.Model {
        recomputeIfNeeded()
        return cachedTimeline
    }

    /// The points the chart draws: the analyzed model restricted to the events the
    /// search box matches (by kind and actor). Memoized alongside `timeline` (F3).
    var filteredTimelinePoints: [TimelineAnalyzer.Point] {
        recomputeIfNeeded()
        return cachedFilteredTimelinePoints
    }

    var filteredUnplacedTimelineEvents: [TimelineAnalyzer.UnplacedEvent] {
        recomputeIfNeeded()
        return cachedFilteredUnplacedTimelineEvents
    }

    var filteredLocations: [InventoryLocation] {
        recomputeIfNeeded()
        return cachedLocations
    }

    /// Locations grouped by kind in contract order -- how the section stacks them.
    var locationsByKind: [(kind: InventoryLocationKind, locations: [InventoryLocation])] {
        let locations = filteredLocations
        return InventoryLocationKind.displayOrder.compactMap { kind in
            let members = locations.filter { $0.kind == kind }
            return members.isEmpty ? nil : (kind, members)
        }
    }

    /// Distinct hosts and usernames the paths gave away -- the Locations summary.
    var locationSummary: (hosts: [String], usernames: [String]) {
        let locations = filteredLocations
        return (
            Array(Set(locations.compactMap(\.derivedHost).filter { !$0.isEmpty })).sorted(),
            Array(Set(locations.compactMap(\.derivedUsername).filter { !$0.isEmpty })).sorted()
        )
    }

    var filteredCorrelationIDs: [InventoryCorrelationID] {
        recomputeIfNeeded()
        return cachedCorrelationIDs
    }

    var filteredContentLeaks: [InventoryContentLeak] {
        recomputeIfNeeded()
        return cachedContentLeaks
    }

    // MARK: Package (S4)

    /// The package tree for the current snapshot, memoized per generation.
    var packageTree: PackageTreeBuilder.Tree {
        recomputeIfNeeded()
        return cachedPackageTree
    }

    // MARK: Editing sessions (S5)

    private var cachedSessionModelGeneration: Int?
    /// Bumped once per actual build of the session map, for the F9 test.
    private(set) var sessionModelBuildCount = 0

    /// The session strip's whole model, built once per loaded report.
    ///
    /// F9: it was keyed on the same (generation, criteria, snapshot) key as every
    /// filtered collection, though it depends on the generation alone -- the map
    /// describes the input document in both snapshots and the search box filters
    /// only the table. Typing in the search box rebuilt the whole strip.
    var sessionModel: SessionMapModel.Model {
        recomputeIfNeeded()
        return sessionModel(forGeneration: inventory)
    }

    private func sessionModel(forGeneration inventory: MetadataInventory?) -> SessionMapModel.Model {
        if cachedSessionModelGeneration == generation { return cachedSessionModel }
        cachedSessionModelGeneration = generation
        sessionModelBuildCount += 1
        cachedSessionModel = SessionMapModel.build(inventory?.sessions)
        return cachedSessionModel
    }

    /// The sessions the table lists: the map's own, filtered by the search box on
    /// rsid and author.
    var filteredSessions: [InventorySession] {
        recomputeIfNeeded()
        return cachedFilteredSessions
    }

    /// True when this report carries no session map at all -- `sessions` is `null`
    /// until the Python side's P7 lands, which is a different thing from a document
    /// with no rsids and is said differently on screen.
    var hasSessionMap: Bool {
        inventory?.sessions != nil
    }

    private var cachedSortedSessions: [InventorySession] = []
    private var cachedSessionSortOrder: [KeyPathComparator<InventorySession>] = []
    private var cachedSessionSortDerivedKey: DerivedKey?
    private(set) var sessionSortCount = 0

    /// `filteredSessions`, sorted, cached on the same (derivedKey, sortOrder) cycle
    /// every other explorer table uses (F3/F5) so the `Table` body does not re-sort
    /// on every SwiftUI render.
    func sortedSessions(order: [KeyPathComparator<InventorySession>]) -> [InventorySession] {
        recomputeIfNeeded()
        if cachedSessionSortDerivedKey == derivedKey, cachedSessionSortOrder == order {
            return cachedSortedSessions
        }
        cachedSessionSortDerivedKey = derivedKey
        cachedSessionSortOrder = order
        sessionSortCount += 1
        cachedSortedSessions = cachedFilteredSessions.sorted(using: order)
        return cachedSortedSessions
    }

    private var cachedDrawableRuns: [SessionMapModel.Run] = []
    private var cachedDrawableRunsWidth: CGFloat?
    /// N1: the generation, not the whole `DerivedKey`. The merge reads
    /// `sessionModel`, which is itself memoized on the generation alone (F9), so
    /// keying this on the criteria and the snapshot too meant typing in the search
    /// field re-merged a strip the search cannot change -- thousands of runs, on
    /// every keystroke.
    private var cachedDrawableRunsGeneration: Int?
    /// Bumped once per actual merge, so a test can assert the strip is not merging
    /// on every frame.
    private(set) var sessionMergeCount = 0

    /// The runs the strip actually paints at `width`, merged once and cached.
    ///
    /// F2: `onContinuousHover` fires on every mouse move and re-draws the canvas,
    /// and merging is O(runs) over a document that can carry thousands of them.
    /// Cached on (generation, width): the merge depends on nothing else, so moving
    /// the cursor across the strip -- or typing in the search field -- re-paints
    /// without re-merging.
    func drawableSessionRuns(width: CGFloat) -> [SessionMapModel.Run] {
        recomputeIfNeeded()
        if cachedDrawableRunsGeneration == generation, cachedDrawableRunsWidth == width {
            return cachedDrawableRuns
        }
        cachedDrawableRunsGeneration = generation
        cachedDrawableRunsWidth = width
        sessionMergeCount += 1
        cachedDrawableRuns = sessionModel.drawableRuns(width: width)
        return cachedDrawableRuns
    }

    /// Selecting a session, or selecting nothing. Clicking the selected session
    /// again clears it, so there is always a way back to "show me all of them"
    /// without hunting for a Clear button.
    func toggleSession(_ index: Int) {
        selectedSessionIndex = selectedSessionIndex == index ? nil : index
        pinnedParagraphIndex = nil
    }

    /// How a session's paragraphs are drawn given the current selection: full
    /// strength when nothing is selected or this is the selected one, dimmed
    /// otherwise. A dimmed run is still drawn -- the strip is a map of the whole
    /// document, and blanking the rest would make the selected session look like
    /// the only thing in it.
    func sessionOpacity(forSession index: Int?) -> Double {
        guard let selectedSessionIndex else { return 1 }
        return index == selectedSessionIndex ? 1 : 0.3
    }

    /// Jumps to Correlation IDs scoped to one rsid -- every rsid the session table
    /// lists also appears there, as the raw identifier it is.
    func revealCorrelation(forRsid rsid: String) {
        criteria.clear()
        criteria.query = rsid
        section = .correlation
    }

    /// The part the inspector previews: the selected name resolved against the
    /// snapshot's own side of the package, so After previews the scrubbed bytes.
    var selectedPart: InventoryPackagePart? {
        guard let selectedPartName else { return nil }
        return packageTree.parts[selectedPartName]
    }

    /// "12,040 B → 8,112 B" for a changed part, a single size otherwise -- the one
    /// place the inspector shows both sides regardless of snapshot, because "what
    /// did the scrub do to this part" is the question the header answers.
    func sizeSummary(forPart partName: String) -> String {
        let before = inventory?.package?.pre?.parts.first { $0.name == partName }?.size
        let after = inventory?.package?.post?.parts.first { $0.name == partName }?.size
        switch (before, after) {
        case let (before?, after?) where before != after:
            return "\(Self.groupedDigits(before)) B → \(Self.groupedDigits(after)) B"
        case let (before?, _):
            return "\(Self.groupedDigits(before)) B"
        case let (_, after?):
            return "\(Self.groupedDigits(after)) B"
        default:
            return ""
        }
    }

    /// `12040` -> `"12,040"`.
    ///
    /// F10: `sizeSummary(forPart:)` promised grouped digits and printed raw ones, so
    /// a 12 MB part read as an unbroken eight-digit run. Grouped with a fixed comma
    /// rather than a locale-aware `NumberFormatter`: every other forensic value the
    /// inspector shows (part names, SHA-256, ZIP fields) is byte-exact and
    /// locale-independent, and a separator that changes with the reader's region
    /// would make two readers quote the same report differently.
    static func groupedDigits(_ value: Int) -> String {
        let digits = String(abs(value))
        var grouped = ""
        for (offset, digit) in digits.enumerated() {
            if offset > 0, (digits.count - offset) % 3 == 0 {
                grouped.append(",")
            }
            grouped.append(digit)
        }
        return value < 0 ? "-" + grouped : grouped
    }

    /// Whether the tree row with this node id is expanded.
    func isPackageNodeExpanded(_ nodeID: String) -> Bool {
        expandedPackageNodeIDs.contains(nodeID)
    }

    /// The two-way binding `PackageSectionView`'s `DisclosureGroup`s are driven by.
    ///
    /// F1: `expandedPackageNodeIDs` was write-only. The section rendered a bare
    /// `OutlineGroup` with no expansion binding, so `reveal(part:)` filled this set
    /// and the tree never opened -- a reveal from an observation or the Overview
    /// selected a part nobody could see. Every disclosure row now reads and writes
    /// this one set, which makes the view's expansion state and the view model's the
    /// same state rather than two that happen to agree.
    func packageExpansionBinding(forNodeID nodeID: String) -> Binding<Bool> {
        Binding(
            get: { [weak self] in self?.expandedPackageNodeIDs.contains(nodeID) ?? false },
            set: { [weak self] expanded in
                guard let self else { return }
                if expanded {
                    self.expandedPackageNodeIDs.insert(nodeID)
                } else {
                    self.expandedPackageNodeIDs.remove(nodeID)
                }
            }
        )
    }

    /// Selects one part in the tree, expanding the folders above it, and shows the
    /// Package section.
    ///
    /// S2 shipped this as "filter the Observations table to that part" because there
    /// was no tree to select in (S2 deviation 3). There is one now, so a reveal
    /// lands on the part itself.
    func reveal(part: String) {
        section = .package
        selectedPartName = part
        expandedPackageNodeIDs.formUnion(packageTree.ancestorIDs(ofPart: part))
    }

    /// Jumps to the Observations table scoped to one part -- what `reveal(part:)`
    /// did before S4 gave the Package section a tree to select in, kept as the
    /// tree's own context-menu action because "which findings are on this part" is
    /// still a question the tree cannot answer by itself.
    func revealObservations(forPart part: String) {
        criteria.clear()
        criteria.parts = [part]
        section = .observations
        selectedObservationIDs = []
    }

    // MARK: Exported part bytes

    /// The on-disk file the report exported this part to, or `nil` when the report
    /// exported nothing for it or the path escapes the report directory.
    ///
    /// `export_path` is a string from a JSON file derived from a document someone
    /// else wrote, so it is resolved through `ReportPathContainment` and never
    /// composed by hand. A path that resolves outside the report's own directory is
    /// not an error to report to the user, it is simply not a file this app reads.
    func exportURL(forPart part: InventoryPackagePart) -> URL? {
        guard let exportPath = part.exportPath, !exportPath.isEmpty,
              let root = actions.reportDirectory(),
              let url = ReportPathContainment.resolve(relativePath: exportPath, within: root),
              FileManager.default.fileExists(atPath: url.path)
        else { return nil }
        return url
    }

    var canRevealPartInFinder: Bool {
        guard let selectedPart else { return false }
        return exportURL(forPart: selectedPart) != nil
    }

    /// Reveals the exported part in Finder. Reveal only: the explorer never opens or
    /// executes a file that came out of an untrusted document.
    func revealSelectedPartInFinder() {
        guard let selectedPart, let url = exportURL(forPart: selectedPart) else {
            packageActionMessage = "This part was not exported to disk by the report."
            return
        }
        actions.revealInFinder(url)
    }

    /// What reading an exported part's bytes produced.
    ///
    /// F4: the old signature was `Data?`, read `upToCount: maximumImageBytes`, and
    /// handed the result to `PartPreviewDecider.mode(for:data:)`, whose oversize
    /// branch (`data.count <= maximumImageBytes`) was therefore unreachable -- a
    /// 40 MB PNG came back as exactly 25 MB of truncated PNG, and the inspector
    /// told the reader its bytes "could not be decoded as an image", which is both
    /// false and the wrong thing to act on. "Too large to decode" is its own state.
    enum BytesLoadResult: Equatable {
        case bytes(Data)
        /// The file is larger than `PartPreviewDecider.maximumImageBytes`. `size` is
        /// the cap, not the file's real length: nothing past `cap + 1` is read.
        case oversize(limit: Int)
        case unavailable
    }

    /// The exported bytes, capped so a hostile part cannot make the inspector read
    /// an arbitrarily large file into memory.
    ///
    /// Reads `cap + 1` bytes, not `cap`: at exactly `cap` a file of the cap's size
    /// and a file ten times it are indistinguishable, which is what made the
    /// oversize branch unreachable (F4).
    func loadExportedBytes(forPart part: InventoryPackagePart) -> BytesLoadResult {
        guard let url = exportURL(forPart: part) else { return .unavailable }
        guard let handle = try? FileHandle(forReadingFrom: url) else { return .unavailable }
        defer { try? handle.close() }
        let cap = PartPreviewDecider.maximumImageBytes
        guard let data = try? handle.read(upToCount: cap + 1) else { return .unavailable }
        if data.count > cap {
            return .oversize(limit: cap)
        }
        return .bytes(data)
    }

    enum TextLoadResult {
        case success(String)
        case failure(String)
    }

    /// Reads the exported part as plain text, capped at 2 MB and decoded UTF-8
    /// lossily: an undecodable byte is data about the part, not a reason to show the
    /// reader nothing.
    func loadExportedText(forPart part: InventoryPackagePart) -> TextLoadResult {
        guard let url = exportURL(forPart: part) else {
            return .failure("This part was not exported to disk by the report.")
        }
        guard let handle = try? FileHandle(forReadingFrom: url) else {
            return .failure("The exported part could not be opened.")
        }
        defer { try? handle.close() }
        // F6: `cap + 1`, then truncate to `cap`. Reading exactly `cap` and testing
        // `count == cap` labelled a file of precisely 2 MB as truncated when nothing
        // had been left behind.
        let cap = PartPreviewDecider.maximumTextBytes
        guard var data = try? handle.read(upToCount: cap + 1), !data.isEmpty else {
            return .failure("The exported part is empty.")
        }
        let isTruncated = data.count > cap
        if isTruncated {
            data = data.prefix(cap)
        }
        var text = String(decoding: data, as: UTF8.self)
        if isTruncated {
            text += "\n\n… truncated at \(cap) bytes."
        }
        return .success(text)
    }

    // MARK: Scrubbed-output actions

    var canOpenScrubbedOutput: Bool {
        actions.scrubbedOutputURL() != nil
    }

    var canReinspectScrubbedOutput: Bool {
        actions.reinspectScrubbedOutput != nil && canOpenScrubbedOutput && !isReinspecting
            && !actions.isAppBusy()
    }

    /// Shows the scrubbed output in Finder. Named "open" in the plan; implemented as
    /// a reveal because the explorer's security invariant forbids launching a file
    /// (`NSWorkspace.shared.open`) -- handing a document to whatever application
    /// claims its type is exactly what a forensic viewer must not do.
    func openScrubbedOutput() {
        guard let url = actions.scrubbedOutputURL() else {
            packageActionMessage = "The scrubbed output for this document is no longer available."
            return
        }
        actions.revealInFinder(url)
    }

    /// Runs the inspect path over the scrubbed output and registers the result as a
    /// Verification record.
    func reinspectScrubbedOutput() async {
        guard let reinspect = actions.reinspectScrubbedOutput, !isReinspecting else { return }
        // Re-checked here, not only in the button's `disabled`: a batch can start
        // between the menu opening and the click landing (F3).
        guard !actions.isAppBusy() else {
            packageActionMessage = "Marcut is busy with another document. Wait for the current run to "
                + "finish, then re-inspect the scrubbed output."
            return
        }
        isReinspecting = true
        let ok = await reinspect()
        isReinspecting = false
        if !ok {
            packageActionMessage = "Marcut could not re-inspect the scrubbed output. "
                + "Check the App Log in Settings for the reason."
        }
    }

    /// The software fingerprint's headline facts, in reading order. `nil` values are

    /// rendered as an em dash by `KeyValueGrid` rather than dropped, so a reader can
    /// tell "not present" from "not inspected".
    var softwareFacts: [KeyValueRow] {
        guard let fingerprint = inventory?.softwareFingerprint else { return [] }
        return [
            KeyValueRow(label: "Application", value: fingerprint.application ?? "", isCopyable: true),
            KeyValueRow(label: "App version", value: fingerprint.appVersion ?? ""),
            KeyValueRow(label: "Compatibility mode", value: fingerprint.compatMode ?? ""),
            KeyValueRow(label: "Producer guess", value: fingerprint.producerGuess ?? ""),
            KeyValueRow(label: "OS guess", value: fingerprint.osGuess ?? ""),
            KeyValueRow(label: "Confidence", value: fingerprint.confidence ?? ""),
            KeyValueRow(label: "Theme family", value: fingerprint.themeFamily ?? ""),
            KeyValueRow(
                label: "Latent styles",
                value: fingerprint.latentStylesCount.map(String.init) ?? ""
            ),
            KeyValueRow(label: "Font table bytes", value: fingerprint.fontTableSize.map(String.init) ?? ""),
            KeyValueRow(label: "Embedded fonts", value: fingerprint.embeddedFonts.map(String.init) ?? ""),
        ]
    }

    /// `zip_producer` is an open `Dict[str, Any]` (create systems, create versions,
    /// entry dates today; more later), so it is flattened generically rather than
    /// against a fixed key list that a Python phase could outgrow silently.
    var zipProducerFacts: [KeyValueRow] {
        guard let fingerprint = inventory?.softwareFingerprint else { return [] }
        return fingerprint.zipProducer.keys.sorted().map { key in
            KeyValueRow(
                label: Self.humanizedKey(key),
                value: fingerprint.zipProducer[key]?.displayText ?? "",
                isMonospaced: true
            )
        }
    }

    /// `create_systems` -> `Create systems`: sentence case, not title case, because
    /// these are contract keys rather than proper nouns and title-casing them reads
    /// as a heading per row.
    static func humanizedKey(_ key: String) -> String {
        let spaced = key.replacingOccurrences(of: "_", with: " ")
        guard let first = spaced.first else { return spaced }
        return first.uppercased() + spaced.dropFirst()
    }

    /// Observations after search, facets and snapshot. Every list, count and chart
    /// in the explorer is built from this same list, so the sidebar badges and the
    /// Overview always agree with the table.
    var filteredObservations: [InventoryObservation] {
        recomputeIfNeeded()
        return cachedFiltered
    }

    var overview: ExplorerOverview? {
        recomputeIfNeeded()
        return cachedOverview
    }

    /// Sidebar badge counts. `Observations` follows the filter (the badge is what
    /// the table will show); the sections a filter does not apply to carry their own
    /// section's total.
    var sectionCounts: [ExplorerSection: Int] {
        recomputeIfNeeded()
        return cachedSectionCounts
    }

    func count(for section: ExplorerSection) -> Int? {
        sectionCounts[section]
    }

    private var cachedSortedObservations: [InventoryObservation] = []
    private var cachedSortOrder: [KeyPathComparator<InventoryObservation>] = []
    private var cachedSortDerivedKey: DerivedKey?

    /// `filteredObservations`, sorted, cached by (derivedKey, sortOrder) so the
    /// Observations table's `Table` body -- re-evaluated on every SwiftUI render,
    /// including ones the sort order and the filter did not change -- does not
    /// re-sort the whole list every time (F5).
    func sortedObservations(order: [KeyPathComparator<InventoryObservation>]) -> [InventoryObservation] {
        recomputeIfNeeded()
        if cachedSortDerivedKey == derivedKey, cachedSortOrder == order {
            return cachedSortedObservations
        }
        cachedSortDerivedKey = derivedKey
        cachedSortOrder = order
        cachedSortedObservations = cachedFiltered.sorted(using: order)
        return cachedSortedObservations
    }

    // MARK: F1 -- what an empty residual table actually means

    /// The Residuals table's empty state. An empty table is not one statement:
    /// the post-scrub scan can have run and found nothing, can never have run at
    /// all (an inspection report has no scrubbed output to scan), can have been
    /// skipped because a scrub run's output package was missing on disk, or can
    /// have failed outright. Saying "the scan searched the output and found none" in
    /// all three cases claims a verification that did not happen (F1, S7 review).
    var residualEmptyState: ExplorerEmptyStateContent {
        guard let inventory else {
            return ExplorerEmptyStateContent(
                systemImage: "text.magnifyingglass",
                title: "No residual tokens",
                message: "This report carries no residual scan."
            )
        }
        switch inventory.residualScanPerformed {
        case .some(true):
            var message = "The post-scrub residual scan searched the output for every identity "
                + "token the input revealed, in the XML and in the raw bytes, and found none."
            if inventory.residualScanTruncated {
                message += " The scan did not reach every part, though: see Warnings for what it skipped."
            }
            return ExplorerEmptyStateContent(
                systemImage: "text.magnifyingglass",
                title: "No residual tokens",
                message: message
            )
        case .some(false) where inventory.residualScanReason == "scan failed":
            return ExplorerEmptyStateContent(
                systemImage: "exclamationmark.triangle",
                title: "The residual scan did not complete",
                message: "The scan failed, so this empty table is not a clean result. "
                    + "See Warnings for the failure."
            )
        case .some(false) where inventory.mode == .scrub
            && inventory.residualScanReason == "no output package":
            // A scrub run whose output package was missing on disk when the scan
            // went looking. Nothing was verified, and the reason is not "this
            // report never had an output" -- it is "the output went missing".
            return ExplorerEmptyStateContent(
                systemImage: "exclamationmark.triangle",
                title: "The residual scan did not complete",
                message: "The scrubbed output could not be found, so no residual scan ran; "
                    + "see Warnings."
            )
        case .some(false):
            return ExplorerEmptyStateContent(
                systemImage: "text.magnifyingglass",
                title: "No residual scan",
                message: "No scrubbed output to check: this is an inspection report, "
                    + "so no residual scan ran."
            )
        case .none:
            // No `residual_scan` object at all: a writer older than P7. Nothing is
            // known either way, so claim nothing.
            return ExplorerEmptyStateContent(
                systemImage: "text.magnifyingglass",
                title: "No residual tokens",
                message: "This report carries no residual scan."
            )
        }
    }

    private var cachedSortedResiduals: [InventoryResidual] = []
    private var cachedResidualSortOrder: [KeyPathComparator<InventoryResidual>] = []
    private var cachedResidualSortDerivedKey: DerivedKey?

    /// Bumped once per actual residual sort, so a test can assert the cache is hit
    /// rather than the list being re-sorted on every SwiftUI body evaluation.
    private(set) var residualSortCount = 0

    /// The inventory's residuals, sorted, cached by (derivedKey, sortOrder) exactly
    /// as `sortedObservations(order:)` is (N6). `ResidualsIntegritySectionView` used
    /// to sort inline in its `body`, which re-sorted the whole list on every render.
    func sortedResiduals(order: [KeyPathComparator<InventoryResidual>]) -> [InventoryResidual] {
        recomputeIfNeeded()
        if cachedResidualSortDerivedKey == derivedKey, cachedResidualSortOrder == order {
            return cachedSortedResiduals
        }
        cachedResidualSortDerivedKey = derivedKey
        cachedResidualSortOrder = order
        residualSortCount += 1
        cachedSortedResiduals = (inventory?.residuals ?? []).sorted(using: order)
        return cachedSortedResiduals
    }

    // MARK: F3 -- memoized sorts for the insight-section tables
    //
    // `IdentitiesSectionView`/`LocationsSectionView`/`CorrelationSectionView`/
    // `ContentLeakageSectionView` used to sort their (already filtered) list
    // inline in `body` -- `graph.nodes.sorted(using: sortOrder)` and friends --
    // which re-sorted the whole list on every SwiftUI render, including ones
    // neither the filter nor the sort order changed. Each follows the same
    // (derivedKey, sortOrder) cache `sortedObservations(order:)`/
    // `sortedResiduals(order:)` already use.

    private var cachedSortedIdentityNodes: [IdentityLinker.Node] = []
    private var cachedIdentitySortOrder: [KeyPathComparator<IdentityLinker.Node>] = []
    private var cachedIdentitySortDerivedKey: DerivedKey?
    private(set) var identitySortCount = 0

    func sortedIdentityNodes(order: [KeyPathComparator<IdentityLinker.Node>]) -> [IdentityLinker.Node] {
        recomputeIfNeeded()
        if cachedIdentitySortDerivedKey == derivedKey, cachedIdentitySortOrder == order {
            return cachedSortedIdentityNodes
        }
        cachedIdentitySortDerivedKey = derivedKey
        cachedIdentitySortOrder = order
        identitySortCount += 1
        cachedSortedIdentityNodes = cachedIdentityGraph.nodes.sorted(using: order)
        return cachedSortedIdentityNodes
    }

    private var cachedSortedLocations: [InventoryLocation] = []
    private var cachedLocationSortOrder: [KeyPathComparator<InventoryLocation>] = []
    private var cachedLocationSortDerivedKey: DerivedKey?
    private(set) var locationSortCount = 0

    func sortedLocations(order: [KeyPathComparator<InventoryLocation>]) -> [InventoryLocation] {
        recomputeIfNeeded()
        if cachedLocationSortDerivedKey == derivedKey, cachedLocationSortOrder == order {
            return cachedSortedLocations
        }
        cachedLocationSortDerivedKey = derivedKey
        cachedLocationSortOrder = order
        locationSortCount += 1
        cachedSortedLocations = cachedLocations.sorted(using: order)
        return cachedSortedLocations
    }

    private var cachedSortedCorrelationIDs: [InventoryCorrelationID] = []
    private var cachedCorrelationSortOrder: [KeyPathComparator<InventoryCorrelationID>] = []
    private var cachedCorrelationSortDerivedKey: DerivedKey?
    private(set) var correlationSortCount = 0

    func sortedCorrelationIDs(order: [KeyPathComparator<InventoryCorrelationID>]) -> [InventoryCorrelationID] {
        recomputeIfNeeded()
        if cachedCorrelationSortDerivedKey == derivedKey, cachedCorrelationSortOrder == order {
            return cachedSortedCorrelationIDs
        }
        cachedCorrelationSortDerivedKey = derivedKey
        cachedCorrelationSortOrder = order
        correlationSortCount += 1
        cachedSortedCorrelationIDs = cachedCorrelationIDs.sorted(using: order)
        return cachedSortedCorrelationIDs
    }

    private var cachedSortedContentLeaks: [InventoryContentLeak] = []
    private var cachedContentLeakSortOrder: [KeyPathComparator<InventoryContentLeak>] = []
    private var cachedContentLeakSortDerivedKey: DerivedKey?
    private(set) var contentLeakSortCount = 0

    func sortedContentLeaks(order: [KeyPathComparator<InventoryContentLeak>]) -> [InventoryContentLeak] {
        recomputeIfNeeded()
        if cachedContentLeakSortDerivedKey == derivedKey, cachedContentLeakSortOrder == order {
            return cachedSortedContentLeaks
        }
        cachedContentLeakSortDerivedKey = derivedKey
        cachedContentLeakSortOrder = order
        contentLeakSortCount += 1
        cachedSortedContentLeaks = cachedContentLeaks.sorted(using: order)
        return cachedSortedContentLeaks
    }

    // MARK: Facets

    /// Facet values are derived from the current snapshot's observations, not from
    /// every observation in the inventory: an inspect (or `.before`) snapshot never
    /// shows an `introduced` observation, so offering "Introduced" as an Action
    /// facet there, or "Not present" in either snapshot (no snapshot shows it), let
    /// a user pick a value that always produces an empty table. Memoized by
    /// `recomputeIfNeeded()` alongside `filteredObservations` (F5).
    var availableParts: [String] {
        recomputeIfNeeded()
        return cachedAvailableParts
    }

    var availableCategories: [InventoryCategory] {
        recomputeIfNeeded()
        return cachedAvailableCategories
    }

    var availableActions: [InventoryAction] {
        recomputeIfNeeded()
        return cachedAvailableActions
    }

    var availableSeverities: [InventorySeverity] {
        recomputeIfNeeded()
        return cachedAvailableSeverities
    }

    // MARK: Navigation

    /// Jumps to the Observations section with `observationID` selected, clearing
    /// exactly the filter dimensions that would otherwise hide it (and switching
    /// snapshot if the observation only exists on the other side). A reveal that
    /// silently showed an empty table would be worse than no reveal at all.
    ///
    /// Returns `false` and changes nothing when no snapshot this build can show
    /// (the current one, or -- when `supportsSnapshots` -- either one) actually
    /// contains the observation: a `not_present` observation is in neither, and a
    /// fixed-snapshot inspect inventory (`supportsSnapshots == false`) cannot switch
    /// to the other side to reach an `introduced`/`removed` one. The caller shows a
    /// short message in that case rather than the reveal silently no-op'ing into an
    /// unchanged, unexplained view.
    @discardableResult
    func reveal(observationID: String) -> Bool {
        guard let observation = inventory?.observations.first(where: { $0.id == observationID }) else { return false }
        let showableSnapshot: InventoryFilter.Snapshot?
        if InventoryFilter.inSnapshot(observation, snapshot) {
            showableSnapshot = snapshot
        } else if supportsSnapshots, InventoryFilter.inSnapshot(observation, snapshot == .before ? .after : .before) {
            showableSnapshot = snapshot == .before ? .after : .before
        } else {
            showableSnapshot = nil
        }
        guard let showableSnapshot else { return false }
        snapshot = showableSnapshot
        if !InventoryFilter.matches(observation, criteria) {
            criteria.clear()
        }
        section = .observations
        selectedObservationIDs = [observationID]
        return true
    }

    /// The view's entry point for a reveal click: calls `reveal(observationID:)` and
    /// surfaces `revealUnavailableMessage` when it refused.
    func revealObservation(id: String) {
        if !reveal(observationID: id) {
            revealUnavailableMessage = "This observation is not visible in either snapshot and cannot be shown."
        }
    }

    /// Jumps to Observations filtered to one category -- what an Overview category
    /// card does.
    func reveal(category: InventoryCategory) {
        criteria.clear()
        criteria.categories = [category]
        section = .observations
        selectedObservationIDs = []
    }

    /// Selects one identity and shows the Identities section -- what an Overview
    /// identity card and an observation's identity reference both do. Clears the
    /// search when it would hide the identity, for the same reason
    /// `reveal(observationID:)` clears conflicting facets: a reveal that lands on an
    /// empty list is worse than no reveal.
    @discardableResult
    func reveal(identityID: String) -> Bool {
        guard let identity = inventory?.identities.first(where: { $0.id == identityID }) else { return false }
        if InventoryFilter.identities([identity], query: criteria.query).isEmpty {
            criteria.clear()
        }
        section = .identities
        selectedIdentityIDs = [identityID]
        selectedSourcePart = nil
        return true
    }

    /// Selects one source part in the Identities diagram (the right-hand column),
    /// lighting the identities observed there.
    func reveal(sourcePart part: String) {
        section = .identities
        selectedSourcePart = part
        selectedIdentityIDs = identityGraph.identityIDs(forPart: part)
    }

    /// Plain navigation to a section, with no filter change -- what a sidebar click
    /// and an Overview category card that maps onto an insight section do.
    func reveal(section target: ExplorerSection) {
        section = target
    }

    /// An Overview category card: straight to the insight section that owns the
    /// category when there is one and it has content, else to the Observations
    /// table filtered to that category (which is all S2 could do).
    func revealCategory(_ category: InventoryCategory) {
        if let target = category.insightSection, (count(for: target) ?? 0) > 0 {
            criteria.clear()
            selectedObservationIDs = []
            reveal(section: target)
            return
        }
        reveal(category: category)
    }

    /// Routes a "Jump to setting" through `ExplorerActions`, reporting the
    /// unknown-key case rather than swallowing it.
    func jumpToSetting(_ pythonKey: String) {
        if !actions.jumpToSetting(pythonKey) {
            settingUnavailableMessage = "\"\(pythonKey)\" is not available in this version of Marcut. "
                + "The inventory was produced by a newer metadata engine than this app's settings sheet mirrors."
        }
    }

    // MARK: - Scrub with recommended settings

    /// What the confirmation sheet shows and edits before anything runs.
    struct RecommendedScrubProposal {
        /// The observations the derivation reads, captured once so flipping a
        /// checkbox re-derives from the same inventory rather than a reloaded one.
        let observations: [InventoryObservation]
        let base: MetadataCleaningSettings
        /// R4: off by default, its own checkbox in the sheet.
        var includeSensitivityLabels = false
        /// Off by default -- a recommendation is a one-run override, not a silent
        /// rewrite of the user's saved preferences.
        var saveAsMySettings = false

        var derivation: RecommendedSettingsDeriver.Derivation {
            RecommendedSettingsDeriver.derive(
                from: observations,
                base: base,
                includingSensitivityLabels: includeSensitivityLabels
            )
        }
    }

    /// Whether the action can run at all: something to scrub, and the app not
    /// already busy on the single Python worker thread (F3).
    var canScrubWithRecommendedSettings: Bool {
        actions.scrubWithRecommendedSettings != nil && !actions.isAppBusy()
    }

    /// Builds the proposal and presents the confirmation sheet. Nothing runs here.
    func requestRecommendedScrub() {
        guard canScrubWithRecommendedSettings, let inventory else { return }
        recommendedScrub = RecommendedScrubProposal(
            observations: inventory.observations,
            base: actions.currentMetadataSettings()
        )
    }

    /// Runs the proposal the sheet has in hand, then dismisses it.
    func confirmRecommendedScrub() {
        guard let proposal = recommendedScrub else { return }
        recommendedScrub = nil
        actions.scrubWithRecommendedSettings?(proposal.derivation.settings, proposal.saveAsMySettings)
    }

    var selectedObservation: InventoryObservation? {
        guard selectedObservationIDs.count == 1, let id = selectedObservationIDs.first else { return nil }
        return inventory?.observations.first { $0.id == id }
    }

    // MARK: - Derivation (pure)

    static func makeOverview(
        inventory: MetadataInventory,
        filtered: [InventoryObservation]
    ) -> ExplorerOverview {
        let severityCounts = InventoryFilter.severityCounts(filtered)
        let categoryCounts = InventoryFilter.categoryCounts(filtered)

        let cards: [ExplorerCategoryCard] = InventoryCategory.displayOrder.compactMap { category in
            let members = filtered.filter { $0.category == category }
            guard !members.isEmpty else { return nil }
            let ranked = members.sorted { $0.severity > $1.severity }
            let example = ranked.first.map { observation -> String in
                let text = observation.beforeText.isEmpty ? observation.afterText : observation.beforeText
                return text.isEmpty ? (observation.explanation ?? observation.surface) : text
            }
            return ExplorerCategoryCard(
                category: category,
                count: categoryCounts[category] ?? members.count,
                topSeverity: ranked.first?.severity,
                example: example?.trimmingCharacters(in: .whitespacesAndNewlines)
            )
        }

        let remaining = filtered
            .filter { $0.action.leavesDataInPlace && $0.severity >= .medium }
            .sorted { lhs, rhs in
                lhs.severity == rhs.severity ? lhs.id < rhs.id : lhs.severity > rhs.severity
            }

        let issues = inventory.integrity?.issues ?? []

        return ExplorerOverview(
            mode: inventory.mode,
            preset: inventory.document?.preset,
            marcutVersion: inventory.document?.marcutVersion,
            fileName: inventory.document?.input?.displayName,
            sha256: inventory.document?.input?.sha256,
            packageBytes: inventory.package?.pre?.totalBytes,
            partCount: inventory.package?.pre?.partCount,
            topSeverity: InventorySeverity.displayOrder.first { (severityCounts[$0] ?? 0) > 0 },
            severityCounts: severityCounts,
            actionCounts: InventoryFilter.actionCounts(filtered),
            categoryCards: cards,
            integrityOK: inventory.integrity?.ok,
            integrityIssueCount: issues.count,
            preexistingIssueCount: issues.filter(\.preexisting).count,
            remaining: remaining,
            residualCount: inventory.residuals.count
        )
    }

    /// How many software-fingerprint facts the inventory actually carries.
    ///
    /// F6: must count exactly what `SoftwareSectionView`/`softwareFacts` render,
    /// or the sidebar badge and the "No software fingerprint" empty state (gated
    /// on this count being `> 0`) can disagree with the section body. The old
    /// count omitted `confidence` (rendered as a row in `softwareFacts`) and
    /// `evidence` (rendered as its own block, like `mcIgnorable`/
    /// `xmlDeclarations`, when non-empty) -- a document whose only fact was one of
    /// those two showed the section's content while badging 0 and claiming "No
    /// software fingerprint" in the sidebar.
    static func softwareFactCount(_ fingerprint: InventorySoftwareFingerprint) -> Int {
        let scalars: [String?] = [
            fingerprint.application, fingerprint.appVersion, fingerprint.compatMode,
            fingerprint.themeFamily, fingerprint.osGuess, fingerprint.producerGuess,
            fingerprint.confidence,
            fingerprint.latentStylesCount.map(String.init),
            fingerprint.fontTableSize.map(String.init),
            fingerprint.embeddedFonts.map(String.init),
        ]
        return scalars.compactMap { $0 }.filter { !$0.isEmpty }.count
            + fingerprint.zipProducer.count
            + (fingerprint.mcIgnorable.isEmpty ? 0 : 1)
            + (fingerprint.xmlDeclarations.isEmpty ? 0 : 1)
            + (fingerprint.evidence.isEmpty ? 0 : 1)
    }

    /// F7: every count here follows the current filter/snapshot, matching what
    /// each section's body actually renders -- `identityCount`/`timelineCount`/
    /// `locationCount`/`correlationCount`/`leakCount` are the caller's already
    /// snapshot- and search-filtered collections (`recomputeIfNeeded()`), not the
    /// inventory's raw totals. Sections a filter genuinely does not apply to
    /// (software, sessions, residuals/integrity, package, warnings) keep their own
    /// unfiltered total, as before.
    static func makeSectionCounts(
        inventory: MetadataInventory,
        filtered: [InventoryObservation],
        identityCount: Int,
        timelineCount: Int,
        locationCount: Int,
        correlationCount: Int,
        leakCount: Int,
        sessionCount: Int
    ) -> [ExplorerSection: Int] {
        [
            .observations: filtered.count,
            .identities: identityCount,
            .timeline: timelineCount,
            .locations: locationCount,
            // The fingerprint is one object, not a list: the count that means
            // something to a reader is how many of its facts were actually
            // determined, which is also what the section renders.
            .software: Self.softwareFactCount(inventory.softwareFingerprint),
            .sessions: sessionCount,
            .contentLeakage: leakCount,
            .correlation: correlationCount,
            .lineage: inventory.lineage?.shared.count ?? 0,
            .residualsIntegrity: inventory.residuals.count + (inventory.integrity?.issues.count ?? 0),
            .package: inventory.package?.pre?.partCount ?? 0,
            .warnings: inventory.warnings.count,
        ]
    }
}
