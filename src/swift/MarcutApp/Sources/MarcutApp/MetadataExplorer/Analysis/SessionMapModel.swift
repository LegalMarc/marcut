import Foundation
import SwiftUI

/// What the Editing Sessions bar chart plots. Four measures of "how much did this
/// session do", because they answer different questions: characters written, text
/// deleted (a session that only deleted has a char count of zero and is still the
/// interesting one), paragraphs touched, and tracked changes attributed.
enum SessionMetric: String, CaseIterable, Identifiable {
    case charCount
    case deletedCharCount
    case paragraphCount
    case changeCount

    var id: String { rawValue }

    var title: String {
        switch self {
        case .charCount: "Characters"
        case .deletedCharCount: "Deleted"
        case .paragraphCount: "Paragraphs"
        case .changeCount: "Changes"
        }
    }

    func value(_ session: InventorySession) -> Int {
        switch self {
        case .charCount: session.charCount
        case .deletedCharCount: session.deletedCharCount
        case .paragraphCount: session.paragraphCount
        case .changeCount: session.changeRefs.count
        }
    }
}

/// The document's editing sessions, turned into something drawable.
///
/// Pure and synchronous like `IdentityLinker`, `TimelineAnalyzer` and
/// `PackageTreeBuilder`: the view model memoizes one `Model` per inventory
/// generation and `SessionStripView`/`SessionsSectionView` only read it.
///
/// What a session *is* matters for how the section talks about one. Word stamps
/// every run it writes with a revision-save id (`w:rsid`), and all the runs written
/// between two saves share one. So a session is **one editing sitting of one copy
/// of the document**, not a person: two people editing the same file on the same
/// machine share sessions, one person's two sittings do not, and a document
/// assembled by pasting from another file inherits that file's rsids. The section
/// says so in as many words rather than leaving a reader to infer authorship.
enum SessionMapModel {
    /// One contiguous stretch of paragraphs attributed to a single session.
    struct Run: Identifiable, Equatable {
        /// The index of the first paragraph, which is also a stable identity: runs
        /// never overlap and always cover the document in order.
        let firstParagraph: Int
        let length: Int
        /// `nil` for the contract's `-1`: the paragraph carries no rsid the map
        /// could attribute. Drawn hatched, never silently folded into a neighbour.
        let sessionIndex: Int?

        var id: Int { firstParagraph }

        var lastParagraph: Int { firstParagraph + length - 1 }

        func contains(paragraph: Int) -> Bool {
            paragraph >= firstParagraph && paragraph <= lastParagraph
        }
    }

    /// Where one package part's paragraphs begin, for the strip's tick marks.
    struct PartBoundary: Identifiable, Equatable {
        let part: String
        let firstParagraph: Int
        let count: Int

        var id: String { "\(part)#\(firstParagraph)" }

        /// The last path component -- `word/document.xml` is a tick label, not a
        /// place to spend 90 points of strip width.
        var shortLabel: String {
            part.split(separator: "/").last.map(String.init) ?? part
        }
    }

    /// One paragraph's excerpt.
    ///
    /// S5 deviation: the frozen contract's `SessionMap` carries no `samples[]`.
    /// The Swift mirror decodes one if it appears (`decodeIfPresent ?? []`, like
    /// every other list), so the popover lights up the day P7 emits it, and says
    /// "no sample" until then rather than showing an empty quote box.
    struct Sample: Equatable {
        let paragraphIndex: Int
        let sessionIndex: Int?
        let excerpt: String
    }

    /// One session's colour, as plain numbers so a test can assert determinism
    /// without comparing `Color`s.
    ///
    /// Twelve hues, cycling: past twelve sessions the hue repeats and the *lightness*
    /// changes instead, so session 0 and session 12 are the same hue at different
    /// brightness rather than indistinguishable. Twelve because a categorical scale
    /// stops being readable long before that -- the strip is a map, and the table
    /// underneath is what identifies a session exactly.
    struct SessionStyle: Equatable {
        let hue: Double
        let saturation: Double
        let brightness: Double

        var color: Color {
            Color(hue: hue, saturation: saturation, brightness: brightness)
        }
    }

    /// How many hues before the palette repeats at a different lightness.
    static let paletteSize = 12

    /// The colour for a session index. Deterministic and position-independent: the
    /// same session is the same colour in the strip, the bar chart and the table.
    static func style(forSession index: Int) -> SessionStyle {
        guard index >= 0 else {
            return SessionStyle(hue: 0, saturation: 0, brightness: 0.62)
        }
        let hue = Double(index % paletteSize) / Double(paletteSize)
        let cycle = index / paletteSize
        let lightness: [(saturation: Double, brightness: Double)] = [
            (0.62, 0.86), (0.78, 0.62), (0.45, 0.97),
        ]
        let step = lightness[cycle % lightness.count]
        return SessionStyle(hue: hue, saturation: step.saturation, brightness: step.brightness)
    }

    /// How a session is labelled on the bar chart's categorical axis, and how that
    /// label is read back when a click lands on a bar. One definition, because the
    /// chart plots by label and the tap handler has nothing else to map back from.
    static func barLabel(forSession index: Int) -> String {
        "Session \(index)"
    }

    static func sessionIndex(fromBarLabel label: String) -> Int? {
        let prefix = "Session "
        guard label.hasPrefix(prefix) else { return nil }
        return Int(label.dropFirst(prefix.count))
    }

    /// The colour an unattributed (`-1`) stretch is hatched in.
    static let unattributedColor = Color.secondary

    struct Model {
        let ordering: InventorySessionOrdering
        let rsidRoot: String?
        let sessions: [InventorySession]
        /// Keyed by the contract's own `index`, which is what the RLE refers to --
        /// never by position in `sessions`.
        let sessionsByIndex: [Int: InventorySession]
        /// Every run, one per RLE entry, in document order.
        let runs: [Run]
        let paragraphCount: Int
        let boundaries: [PartBoundary]
        let samples: [Sample]
        /// Session indices the paragraph map refers to that `sessions[]` does not
        /// describe, sorted. A report can say "paragraph 40 was written by session
        /// 7" and then never mention session 7; painting one of those a real colour
        /// and captioning it "Session 7" with every field blank claims a session
        /// that is not there, so the strip hatches them and says so instead.
        let undescribedSessionIndices: [Int]
        let unlistedRsids: [String]
        let truncated: Bool

        static let empty = Model(
            ordering: .settingsRsidsOrderHeuristic,
            rsidRoot: nil,
            sessions: [],
            sessionsByIndex: [:],
            runs: [],
            paragraphCount: 0,
            boundaries: [],
            samples: [],
            undescribedSessionIndices: [],
            unlistedRsids: [],
            truncated: false
        )

        var isEmpty: Bool {
            sessions.isEmpty && runs.isEmpty
        }

        /// What the header says about the ordering, and why it is a caveat.
        ///
        /// `settings_rsids_order_heuristic` means the order comes from the order
        /// `settings.xml` happens to list the rsids in, which Word does not promise
        /// is chronological. `document_order` means first appearance in the body,
        /// which is a fact about the text rather than a guess about time. Neither is
        /// a timeline, and the label never pretends otherwise.
        var orderingLabel: String {
            switch ordering {
            case .settingsRsidsOrderHeuristic: "settings order (heuristic)"
            case .documentOrder: "document order"
            case .unknown: "unknown order"
            }
        }

        var orderingCaveat: String {
            switch ordering {
            case .settingsRsidsOrderHeuristic:
                "Sessions are numbered in the order settings.xml lists their rsids. Word does not "
                    + "promise that order is chronological, so session 1 is not necessarily the first "
                    + "sitting."
            case .documentOrder:
                "Sessions are numbered by where their text first appears in the document, which is a "
                    + "fact about the text rather than a claim about when anything happened."
            case .unknown:
                "This report does not say how its sessions are ordered, so the numbering carries no "
                    + "meaning beyond telling them apart."
            }
        }

        /// Sessions with at least one tracked change referencing them.
        var sessionsWithTrackedChanges: [InventorySession] {
            sessions.filter { !$0.changeRefs.isEmpty }
        }

        /// The session that wrote the most characters, and its share of all
        /// characters the map attributes.
        ///
        /// Measured in characters, not paragraphs: "one session wrote 94% of this
        /// document" is a statement about the text, and a session that touched one
        /// character in each of forty paragraphs did not write the document. Falls
        /// back to paragraph coverage when every `char_count` is zero, which is what
        /// a map built from rsids alone (no run text measured) looks like.
        var largestSession: (session: InventorySession, share: Double, basis: ShareBasis)? {
            let totalChars = sessions.reduce(0) { $0 + $1.charCount }
            if totalChars > 0, let top = sessions.max(by: { $0.charCount < $1.charCount }) {
                return (top, Double(top.charCount) / Double(totalChars), .characters)
            }
            let totalParagraphs = sessions.reduce(0) { $0 + $1.paragraphCount }
            guard totalParagraphs > 0, let top = sessions.max(by: { $0.paragraphCount < $1.paragraphCount })
            else { return nil }
            return (top, Double(top.paragraphCount) / Double(totalParagraphs), .paragraphs)
        }

        enum ShareBasis: Equatable {
            case characters
            case paragraphs

            var label: String {
                switch self {
                case .characters: "characters"
                case .paragraphs: "paragraphs"
                }
            }
        }

        /// True when `sessions[]` actually carries this index.
        func isDescribed(session index: Int) -> Bool {
            sessionsByIndex[index] != nil
        }

        /// The session at a paragraph, but only when the report describes it. This
        /// is what the strip paints and what a click selects: an index nothing
        /// describes is not a session a reader can be shown or filter by.
        func describedSessionIndex(atParagraph paragraph: Int) -> Int? {
            guard let index = sessionIndex(atParagraph: paragraph), isDescribed(session: index)
            else { return nil }
            return index
        }

        func session(atParagraph paragraph: Int) -> InventorySession? {
            guard let index = sessionIndex(atParagraph: paragraph) else { return nil }
            return sessionsByIndex[index]
        }

        func sessionIndex(atParagraph paragraph: Int) -> Int? {
            run(atParagraph: paragraph)?.sessionIndex
        }

        func run(atParagraph paragraph: Int) -> Run? {
            // Runs are contiguous and ordered, so a binary search is the honest
            // lookup even though a document rarely has enough of them to need one.
            var low = 0
            var high = runs.count - 1
            while low <= high {
                let mid = (low + high) / 2
                let run = runs[mid]
                if paragraph < run.firstParagraph {
                    high = mid - 1
                } else if paragraph > run.lastParagraph {
                    low = mid + 1
                } else {
                    return run
                }
            }
            return nil
        }

        func part(atParagraph paragraph: Int) -> String? {
            boundaries.first {
                paragraph >= $0.firstParagraph && paragraph < $0.firstParagraph + $0.count
            }?.part
        }

        func sample(atParagraph paragraph: Int) -> Sample? {
            samples.first { $0.paragraphIndex == paragraph }
        }

        /// The paragraph under a point `x` in a strip `width` points wide, or `nil`
        /// outside it.
        ///
        /// The right edge belongs to the last paragraph rather than to nothing:
        /// `x == width` is where the cursor sits when it leaves the strip to the
        /// right, and reporting "no paragraph" there makes the popover flicker off
        /// on the last column.
        func paragraphIndex(atX x: CGFloat, width: CGFloat) -> Int? {
            guard paragraphCount > 0, width > 0, x >= 0, x <= width else { return nil }
            let fraction = min(max(Double(x / width), 0), 1)
            return min(paragraphCount - 1, Int(fraction * Double(paragraphCount)))
        }

        /// The x range a paragraph occupies in a strip `width` points wide.
        func xRange(forParagraph paragraph: Int, width: CGFloat) -> ClosedRange<CGFloat>? {
            guard paragraphCount > 0, width > 0, paragraph >= 0, paragraph < paragraphCount else { return nil }
            let step = width / CGFloat(paragraphCount)
            return (CGFloat(paragraph) * step) ... (CGFloat(paragraph + 1) * step)
        }

        /// A part label and the x it belongs at, under the strip.
        struct PartLabel: Identifiable, Equatable {
            let id: String
            let text: String
            let x: CGFloat
        }

        /// Part labels placed under their own tick marks.
        ///
        /// F10: they used to be evenly spaced in an `HStack` regardless of where
        /// their ticks fell, so a label sat under a part it did not name -- worse
        /// than no label. Each one now sits at its tick, and labels that would
        /// collide are dropped rather than overprinted: the strip is a map, and a
        /// map with unreadable labels is read wrong rather than not read.
        func partLabels(width: CGFloat, minimumSpacing: CGFloat = 56) -> [PartLabel] {
            guard boundaries.count > 1, paragraphCount > 0, width > 0 else { return [] }
            var labels: [PartLabel] = []
            var lastX: CGFloat?
            for boundary in boundaries {
                let x = min(
                    max(CGFloat(boundary.firstParagraph) / CGFloat(paragraphCount) * width, 0),
                    max(width - 8, 0)
                )
                if let lastX, x - lastX < minimumSpacing { continue }
                lastX = x
                labels.append(PartLabel(id: boundary.id, text: boundary.shortLabel, x: x))
            }
            return labels
        }

        /// The runs to actually paint in a strip `width` points wide.
        ///
        /// A 4,000-paragraph document in a 600-point strip gives each paragraph 0.15
        /// of a point: drawing one rectangle per run produces a grey smear of
        /// hairlines and costs thousands of fills per frame. Runs narrower than
        /// `minimumRunWidth` are merged into their neighbours, each merged block
        /// taking the session that owns the most paragraphs in it, so the strip stays
        /// a readable map of who wrote what instead of becoming unreadable at scale.
        func drawableRuns(width: CGFloat, minimumRunWidth: CGFloat = 2) -> [Run] {
            SessionMapModel.merge(
                runs, paragraphCount: paragraphCount, width: width, minimumRunWidth: minimumRunWidth
            )
        }
    }

    // MARK: Build

    static func build(_ map: InventorySessionMap?) -> Model {
        guard let map else { return .empty }

        var runs: [Run] = []
        var cursor = 0
        for entry in map.paragraphSessionsRLE {
            // `[session_or_-1, run_length]`. A malformed entry (short, or a
            // non-positive length) is skipped rather than shifting every paragraph
            // after it: the RLE is positional, so one bad entry would silently
            // mis-attribute the whole rest of the document.
            guard entry.count >= 2 else { continue }
            let rawSession = entry[0]
            let length = entry[1]
            guard length > 0 else { continue }
            runs.append(Run(
                firstParagraph: cursor,
                length: length,
                sessionIndex: rawSession < 0 ? nil : rawSession
            ))
            cursor += length
        }

        var boundaries: [PartBoundary] = []
        for entry in map.paragraphParts {
            // `[part, first_index, count]` -- mixed types in the contract.
            guard entry.count >= 3,
                  let part = entry[0].stringValue, !part.isEmpty,
                  let first = entry[1].intValue,
                  let count = entry[2].intValue,
                  first >= 0, count > 0
            else { continue }
            boundaries.append(PartBoundary(part: part, firstParagraph: first, count: count))
        }
        boundaries.sort { $0.firstParagraph < $1.firstParagraph }

        var byIndex: [Int: InventorySession] = [:]
        for session in map.sessions {
            byIndex[session.index] = session
        }

        let undescribed = Set(runs.compactMap(\.sessionIndex)).subtracting(byIndex.keys).sorted()

        return Model(
            ordering: map.ordering,
            rsidRoot: map.rsidRoot,
            sessions: map.sessions,
            sessionsByIndex: byIndex,
            runs: runs,
            paragraphCount: cursor,
            boundaries: boundaries,
            samples: map.samples.map {
                Sample(
                    paragraphIndex: $0.paragraphIndex,
                    sessionIndex: $0.sessionIndex.flatMap { $0 < 0 ? nil : $0 },
                    excerpt: $0.excerpt
                )
            },
            undescribedSessionIndices: undescribed,
            unlistedRsids: map.unlistedRsids,
            truncated: map.truncated
        )
    }

    /// Merges runs too narrow to draw, taking each merged block's session from
    /// whichever session owns the most paragraphs in it.
    ///
    /// Ties go to the lower session index, so the result depends only on the data
    /// and the width -- never on dictionary ordering. Unattributed paragraphs can
    /// win a block outright -- hiding a majority of them would be the one merge that
    /// changes what the strip claims -- but not on a tie: a block half written by
    /// session 2 is a block session 2 wrote something in, and saying "no session"
    /// there would claim less than the data supports.
    static func merge(
        _ runs: [Run],
        paragraphCount: Int,
        width: CGFloat,
        minimumRunWidth: CGFloat
    ) -> [Run] {
        guard paragraphCount > 0, width > 0, !runs.isEmpty else { return [] }
        let pointsPerParagraph = width / CGFloat(paragraphCount)
        guard pointsPerParagraph > 0 else { return [] }
        // The smallest number of paragraphs that is still wide enough to draw.
        let minimumParagraphs = max(1, Int((minimumRunWidth / pointsPerParagraph).rounded(.up)))
        guard minimumParagraphs > 1 else { return runs }

        var merged: [Run] = []
        var bucketStart = runs[0].firstParagraph
        var bucketLength = 0
        var weights: [Int: Int] = [:]
        var unattributedWeight = 0

        func flush() {
            guard bucketLength > 0 else { return }
            var winner: Int?
            var winningWeight = 0
            for index in weights.keys.sorted() {
                let weight = weights[index] ?? 0
                if weight > winningWeight {
                    winningWeight = weight
                    winner = index
                }
            }
            // Unattributed owns the block only when it strictly outweighs the best
            // session. Seeding the contest with its weight instead made a tie go to
            // "no session", which is the one outcome that claims less than the data
            // supports -- and contradicted the tie rule this comment states.
            if unattributedWeight > winningWeight {
                winner = nil
            }
            merged.append(Run(firstParagraph: bucketStart, length: bucketLength, sessionIndex: winner))
            bucketStart += bucketLength
            bucketLength = 0
            weights.removeAll(keepingCapacity: true)
            unattributedWeight = 0
        }

        for run in runs {
            if let session = run.sessionIndex {
                weights[session, default: 0] += run.length
            } else {
                unattributedWeight += run.length
            }
            bucketLength += run.length
            if bucketLength >= minimumParagraphs {
                flush()
            }
        }
        flush()

        // A trailing bucket narrower than the minimum is folded into the one before
        // it rather than drawn as a sliver.
        if merged.count > 1, let last = merged.last, last.length < minimumParagraphs {
            let previous = merged[merged.count - 2]
            merged.removeLast(2)
            merged.append(Run(
                firstParagraph: previous.firstParagraph,
                length: previous.length + last.length,
                sessionIndex: previous.length >= last.length ? previous.sessionIndex : last.sessionIndex
            ))
        }
        return merged
    }
}
