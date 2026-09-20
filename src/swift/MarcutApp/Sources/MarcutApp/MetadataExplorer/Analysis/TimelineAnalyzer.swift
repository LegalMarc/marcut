import Foundation

/// Everything the Timeline section draws, derived from the inventory's `timeline`
/// and `observations` and from nothing else.
///
/// Pure and clock-injectable (`now`), so every anomaly rule is a unit test rather
/// than a thing that only fires on the right day. The section view places marks;
/// it decides nothing.
enum TimelineAnalyzer {
    /// The canonical ZIP epoch. `opc/finalize.py` stamps `(1980, 1, 1, 0, 0, 0)` on
    /// every entry it normalizes or creates, so a 1980-01-01 timestamp in Marcut
    /// output is our own normalization, not a forged or implausible date. It is
    /// labelled as such and excluded from the "implausibly old" rule -- flagging our
    /// own scrub as an anomaly would train a reader to ignore the anomaly list.
    static let normalizedSentinelComponents = (year: 1980, month: 1, day: 1)

    /// Timestamps before this are treated as implausible for a DOCX: OOXML did not
    /// exist, and a date this old is either a broken parse or a deliberate forgery.
    static let implausiblyOldCutoffYear = 1995

    /// How far past `now` a timestamp may sit before it is called future-dated. A
    /// day absorbs time-zone skew between the producing machine and this one.
    static let futureTolerance: TimeInterval = 24 * 60 * 60

    /// One placeable event.
    struct Point: Identifiable, Equatable {
        let id: String
        let date: Date
        let kind: InventoryTimelineKind
        let actor: String?
        let source: String
        let tsRaw: String
        /// How many identical events Python folded into this one.
        let count: Int
        /// Severity of the most severe observation referencing this event, `.info`
        /// when none does -- what the point is colored by.
        let severity: InventorySeverity
        let observationIDs: [String]
        /// True for the 1980-01-01 container sentinel (see
        /// `normalizedSentinelComponents`).
        let isNormalizedSentinel: Bool

        var kindTitle: String { kind.title }
    }

    /// An event whose timestamp no parser could place on an axis. Listed under the
    /// chart verbatim rather than dropped: an unparseable timestamp is itself a
    /// finding.
    struct UnplacedEvent: Identifiable, Equatable {
        let id: String
        let tsRaw: String
        let kind: InventoryTimelineKind
        let actor: String?
        let source: String
        let observationIDs: [String]

        var kindTitle: String { kind.title }
    }

    /// Where an anomaly came from. Swift rules are heuristics computed here; Python
    /// findings are what `forensic_findings` carried.
    enum Origin: String, Equatable {
        case swiftRule
        case pythonFinding
    }

    struct Anomaly: Identifiable, Equatable {
        /// F4: stored rather than derived from `code`/`eventIDs`. A codeless
        /// Python finding (`forensic_findings` writes no `code` today; see the S3
        /// deviation note) has no `eventIDs` either, so the old computed
        /// `[code] + eventIDs` formula collapsed every codeless finding onto the
        /// same literal `"FORENSIC_FINDING"` id -- only one such finding ever
        /// rendered. `merge(swiftAnomalies:pythonFindings:)` derives a unique id
        /// per finding instead.
        let id: String
        let code: String
        let title: String
        let detail: String
        let severity: InventorySeverity
        let origin: Origin
        /// The timeline events the rule fired on, for the Reveal action and for the
        /// chart band.
        let eventIDs: [String]
        /// The band to shade on the chart, when the anomaly names an interval.
        let start: Date?
        let end: Date?
        /// F1: true when every event in `eventIDs` is referenced only by
        /// observations that are out of the current snapshot (e.g. a
        /// created-after-modified anomaly whose modified date came from a part the
        /// scrub removed, viewed `.after`). Always `false` for a Python finding
        /// (`eventIDs` is empty -- there is nothing to check) and for a rule whose
        /// events have no observation linkage at all.
        var isOutOfSnapshot: Bool = false
    }

    /// The whole section model.
    struct Model: Equatable {
        let points: [Point]
        let unplaced: [UnplacedEvent]
        let anomalies: [Anomaly]
        /// The core created/modified marks, drawn as rules across the chart.
        let created: Date?
        let modified: Date?
        let start: Date?
        let end: Date?

        static let empty = Model(
            points: [], unplaced: [], anomalies: [], created: nil, modified: nil, start: nil, end: nil
        )

        var isEmpty: Bool {
            points.isEmpty && unplaced.isEmpty
        }

        /// The kinds actually present, in contract order -- the categorical y axis.
        var kinds: [InventoryTimelineKind] {
            let present = Set(points.map(\.kind))
            return InventoryTimelineKind.displayOrder.filter(present.contains)
        }

        var span: TimeInterval {
            guard let start, let end else { return 0 }
            return end.timeIntervalSince(start)
        }

        /// A span over five years is scrolled rather than squeezed: five years of
        /// document history in 600 points puts every event in one column.
        var isScrollable: Bool {
            span > 5 * 365.25 * 24 * 60 * 60
        }

        /// The padded x domain, so the first and last points are never on the axis
        /// edge. A single-instant timeline gets a symmetric day of padding.
        var paddedDomain: ClosedRange<Date>? {
            guard let start, let end else { return nil }
            let padding = max(span * 0.05, 12 * 60 * 60)
            return start.addingTimeInterval(-padding) ... end.addingTimeInterval(padding)
        }
    }

    // MARK: - Build

    /// F1: `snapshot` never changes which timeline points are placed or which
    /// anomaly rules fire -- `severityByEvent`/`observationsByEvent` and the rules
    /// in `anomalies(points:now:)` still see the whole timeline, as the design doc
    /// requires (running the rules over a subset would invent or hide anomalies
    /// that do not exist). It is used only to mark an anomaly whose *every* cited
    /// event is backed solely by out-of-snapshot observations
    /// (`Anomaly.isOutOfSnapshot`), e.g. a created-after-modified anomaly whose
    /// modified date came from a part the scrub removed, viewed `.after`.
    static func build(
        inventory: MetadataInventory,
        now: Date = Date(),
        snapshot: InventoryFilter.Snapshot = .before
    ) -> Model {
        var severityByEvent: [String: InventorySeverity] = [:]
        var observationsByEvent: [String: Set<String>] = [:]
        var eventHasObservation: Set<String> = []
        var eventHasInSnapshotObservation: Set<String> = []
        for observation in inventory.observations {
            for eventID in Set(observation.timelineRefs) {
                severityByEvent[eventID] = max(severityByEvent[eventID] ?? .info, observation.severity)
                observationsByEvent[eventID, default: []].insert(observation.id)
                eventHasObservation.insert(eventID)
                if InventoryFilter.inSnapshot(observation, snapshot) {
                    eventHasInSnapshotObservation.insert(eventID)
                }
            }
        }
        func isEventOutOfSnapshot(_ eventID: String) -> Bool {
            eventHasObservation.contains(eventID) && !eventHasInSnapshotObservation.contains(eventID)
        }

        var points: [Point] = []
        var unplaced: [UnplacedEvent] = []
        for event in inventory.timeline {
            let observationIDs = (observationsByEvent[event.id] ?? []).sorted()
            guard let date = event.date else {
                unplaced.append(UnplacedEvent(
                    id: event.id,
                    tsRaw: event.tsRaw,
                    kind: event.kind,
                    actor: event.actor,
                    source: event.source,
                    observationIDs: observationIDs
                ))
                continue
            }
            points.append(Point(
                id: event.id,
                date: date,
                kind: event.kind,
                actor: event.actor,
                source: event.source,
                tsRaw: event.tsRaw,
                count: max(event.count, 1),
                severity: severityByEvent[event.id] ?? .info,
                observationIDs: observationIDs,
                isNormalizedSentinel: isNormalizedSentinel(date)
            ))
        }
        points.sort { $0.date == $1.date ? $0.id < $1.id : $0.date < $1.date }
        unplaced.sort { $0.id < $1.id }

        var swiftAnomalies = anomalies(points: points, now: now)
        for index in swiftAnomalies.indices where !swiftAnomalies[index].eventIDs.isEmpty {
            swiftAnomalies[index].isOutOfSnapshot = swiftAnomalies[index].eventIDs.allSatisfy(isEventOutOfSnapshot)
        }
        return Model(
            points: points,
            unplaced: unplaced,
            anomalies: merge(swiftAnomalies: swiftAnomalies, pythonFindings: inventory.forensicFindings),
            created: points.first { $0.kind == .created }?.date,
            modified: points.last { $0.kind == .modified }?.date,
            start: points.first?.date,
            end: points.last?.date
        )
    }

    /// True for the container's normalized 1980-01-01 stamp, read in UTC (naive
    /// contract timestamps are parsed as UTC by `InventoryTimestamp`).
    static func isNormalizedSentinel(_ date: Date) -> Bool {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .gmt
        let parts = calendar.dateComponents([.year, .month, .day], from: date)
        return parts.year == normalizedSentinelComponents.year
            && parts.month == normalizedSentinelComponents.month
            && parts.day == normalizedSentinelComponents.day
    }

    // MARK: - Rules

    /// Every Swift-side anomaly rule, in a fixed order. Each is a heuristic
    /// *indicator*: a document can be perfectly innocent and still trip one (a
    /// machine with a wrong clock, a file restored from a backup), which is what the
    /// section says above the list.
    static func anomalies(points: [Point], now: Date = Date()) -> [Anomaly] {
        var found: [Anomaly] = []
        let created = points.first { $0.kind == .created && !$0.isNormalizedSentinel }
        let modified = points.last { $0.kind == .modified && !$0.isNormalizedSentinel }

        if let created, let modified, created.date > modified.date {
            found.append(Anomaly(
                id: makeID("TIMELINE_CREATED_AFTER_MODIFIED", [created.id, modified.id]),
                code: "TIMELINE_CREATED_AFTER_MODIFIED",
                title: "Created after last modified",
                detail: "The document reports a creation time (\(created.tsRaw)) later than its last "
                    + "modification (\(modified.tsRaw)). Copying, template reuse and clock changes all "
                    + "produce this; so does back-dating.",
                severity: .high,
                origin: .swiftRule,
                eventIDs: [created.id, modified.id],
                start: modified.date,
                end: created.date
            ))
        }

        if let modified, let printed = points.last(where: { $0.kind == .printed && !$0.isNormalizedSentinel }),
           printed.date > modified.date
        {
            found.append(Anomaly(
                id: makeID("TIMELINE_PRINTED_AFTER_MODIFIED", [printed.id, modified.id]),
                code: "TIMELINE_PRINTED_AFTER_MODIFIED",
                title: "Printed after last modified",
                detail: "The last print (\(printed.tsRaw)) is later than the last recorded modification "
                    + "(\(modified.tsRaw)), so the file was printed from a copy whose edits are not in "
                    + "this document, or the modification time was rewritten.",
                severity: .medium,
                origin: .swiftRule,
                eventIDs: [printed.id, modified.id],
                start: modified.date,
                end: printed.date
            ))
        }

        if let created {
            for capture in points where isImageCapture(capture) && !capture.isNormalizedSentinel
                && capture.date > created.date
            {
                found.append(Anomaly(
                    id: makeID("TIMELINE_CAPTURE_AFTER_CREATED", [capture.id]),
                    code: "TIMELINE_CAPTURE_AFTER_CREATED",
                    title: "Embedded image captured after the document was created",
                    detail: "An embedded image carries a capture time (\(capture.tsRaw)) later than the "
                        + "document's creation (\(created.tsRaw)): the image was added to an existing "
                        + "document, so the document's creation date does not date its content.",
                    severity: .medium,
                    origin: .swiftRule,
                    eventIDs: [capture.id],
                    start: created.date,
                    end: capture.date
                ))
            }
        }

        if let created, let modified, created.date <= modified.date {
            for point in points where !point.isNormalizedSentinel
                && (point.kind == .revision || point.kind == .comment)
                && (point.date < created.date || point.date > modified.date)
            {
                found.append(Anomaly(
                    id: makeID("TIMELINE_EVENT_OUTSIDE_DOCUMENT_LIFETIME", [point.id]),
                    code: "TIMELINE_EVENT_OUTSIDE_DOCUMENT_LIFETIME",
                    title: "\(point.kindTitle) dated outside the document's lifetime",
                    detail: "A \(point.kindTitle.lowercased()) is dated \(point.tsRaw), outside the "
                        + "created-to-modified window (\(created.tsRaw) — \(modified.tsRaw)). Content "
                        + "pasted from another document keeps its original revision dates.",
                    severity: .medium,
                    origin: .swiftRule,
                    eventIDs: [point.id],
                    start: nil,
                    end: nil
                ))
            }
        }

        let futureCutoff = now.addingTimeInterval(futureTolerance)
        for point in points where !point.isNormalizedSentinel && point.date > futureCutoff {
            found.append(Anomaly(
                id: makeID("TIMELINE_FUTURE_TIMESTAMP", [point.id]),
                code: "TIMELINE_FUTURE_TIMESTAMP",
                title: "Timestamp in the future",
                detail: "\(point.kindTitle) is dated \(point.tsRaw), more than a day ahead of this "
                    + "machine's clock. Either the producing machine's clock was wrong or the value was set "
                    + "deliberately.",
                severity: .high,
                origin: .swiftRule,
                eventIDs: [point.id],
                start: nil,
                end: nil
            ))
        }

        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .gmt
        for point in points where !point.isNormalizedSentinel
            && (calendar.component(.year, from: point.date) < implausiblyOldCutoffYear)
        {
            found.append(Anomaly(
                id: makeID("TIMELINE_IMPLAUSIBLY_OLD", [point.id]),
                code: "TIMELINE_IMPLAUSIBLY_OLD",
                title: "Timestamp predates the format",
                detail: "\(point.kindTitle) is dated \(point.tsRaw), before \(implausiblyOldCutoffYear). "
                    + "A DOCX cannot legitimately carry a date that old, so this is a broken value or a "
                    + "deliberate one.",
                severity: .medium,
                origin: .swiftRule,
                eventIDs: [point.id],
                start: nil,
                end: nil
            ))
        }

        return found
    }

    /// The id a Swift rule's anomaly used before `id` became a stored field --
    /// kept as the exact same formula so existing ids (and the tests that pin
    /// them through `Reveal`/accessibility identifiers) are unchanged.
    private static func makeID(_ code: String, _ eventIDs: [String]) -> String {
        ([code] + eventIDs).joined(separator: "|")
    }

    /// EXIF capture events. The contract has no dedicated `capture` kind (P3 adds
    /// the media probes that will emit these), so they are recognized by source:
    /// `media.exif.*`/`...DateTimeOriginal`. Kept in one predicate so the rule and
    /// its test agree on what "a capture time" is.
    static func isImageCapture(_ point: Point) -> Bool {
        let source = point.source.lowercased()
        return source.contains("exif") || source.contains("datetimeoriginal")
    }

    /// Python's own findings win over an identical Swift rule, so a reader never
    /// sees the same anomaly twice under two labels. Matching is by `code`, which
    /// is what the contract's `ForensicFinding` carries.
    static func merge(swiftAnomalies: [Anomaly], pythonFindings: [InventoryForensicFinding]) -> [Anomaly] {
        let pythonCodes = Set(pythonFindings.map { $0.code.uppercased() }.filter { !$0.isEmpty })
        let fromPython = pythonFindings.enumerated().map { index, finding -> Anomaly in
            let hasCode = !finding.code.isEmpty
            let codeText = hasCode ? finding.code : "FORENSIC_FINDING"
            // F4: `pipeline._perform_forensic_analysis` writes no `code` today (see
            // the S3 deviation note), and `eventIDs` is always `[]` for a Python
            // finding, so the old `[code] + eventIDs` id formula gave every
            // codeless finding the same literal id -- only one such finding ever
            // rendered, and the rest silently vanished from the list. The id is
            // the real code when there is one, else this finding's position plus a
            // hash of its detail text, so two codeless findings never collide.
            let id = hasCode ? finding.code : "FORENSIC_FINDING_\(index)_\(finding.detail.hashValue)"
            // The old fallback (`finding.code`) produced a blank title for a
            // codeless finding with no title either. Fall back to the detail text
            // first -- it is prose meant to be read -- and only to the code label
            // as a last resort when both are empty.
            let title = !finding.title.isEmpty ? finding.title : (!finding.detail.isEmpty ? finding.detail : codeText)
            return Anomaly(
                id: id,
                code: codeText,
                title: title,
                detail: finding.detail,
                severity: finding.severity,
                origin: .pythonFinding,
                eventIDs: [],
                start: nil,
                end: nil
            )
        }
        let deduped = swiftAnomalies.filter { !pythonCodes.contains($0.code.uppercased()) }
        return fromPython + deduped
    }
}

extension InventoryTimelineKind {
    /// The categorical y axis, top to bottom: the document's own life first, then
    /// what people did to it, then the container.
    static let displayOrder: [Self] = [
        .created, .modified, .printed, .revision, .comment, .session, .zipEntry, .other, .unknown,
    ]

    var title: String {
        switch self {
        case .created: "Created"
        case .modified: "Modified"
        case .printed: "Printed"
        case .revision: "Revision"
        case .comment: "Comment"
        case .session: "Editing session"
        case .zipEntry: "ZIP entry"
        case .other: "Other"
        case .unknown: "Unrecognized"
        }
    }

    var systemImage: String {
        switch self {
        case .created: "sparkles"
        case .modified: "pencil"
        case .printed: "printer"
        case .revision: "arrow.triangle.branch"
        case .comment: "bubble.left"
        case .session: "square.stack.3d.down.right"
        case .zipEntry: "shippingbox"
        case .other, .unknown: "questionmark.circle"
        }
    }
}
