import Charts
import SwiftUI

/// When the document says things happened, and where those claims disagree.
///
/// Every number here comes from `TimelineAnalyzer`: the view places marks, shows a
/// hover popover and lists what the analyzer found. The anomalies are heuristic
/// *indicators*, never proof -- a wrong machine clock, a restored backup or content
/// pasted from another document all trip them -- which the section says in as many
/// words above the list rather than leaving to a reader's judgement.
struct TimelineSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel

    private var model: TimelineAnalyzer.Model {
        viewModel.timeline
    }

    private var points: [TimelineAnalyzer.Point] {
        viewModel.filteredTimelinePoints
    }

    private var unplaced: [TimelineAnalyzer.UnplacedEvent] {
        viewModel.filteredUnplacedTimelineEvents
    }

    var body: some View {
        Group {
            if model.isEmpty {
                ExplorerEmptyState(
                    systemImage: "clock",
                    title: "No timeline",
                    message: "This document carries no timestamps: no created, modified, printed, revision or "
                        + "comment date was found."
                )
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 20) {
                        chartSection
                        if !model.anomalies.isEmpty {
                            anomalyList
                        }
                        if !unplaced.isEmpty {
                            unplacedTable
                        }
                    }
                    .padding(20)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .accessibilityIdentifier("explorer.section.timeline")
    }

    // MARK: Chart

    @ViewBuilder
    private var chartSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Text("Events").font(.system(size: 13, weight: .semibold))
                Text("\(points.count) placed, \(unplaced.count) unplaceable")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
            }
            if points.isEmpty {
                Text("No event matches the current search.")
                    .font(.system(size: 12))
                    .foregroundStyle(.secondary)
            } else if model.isScrollable {
                // Over five years of history, a fixed-width chart puts every event
                // in one column; scrolling keeps the marks separable.
                ScrollView(.horizontal) {
                    timelineChart.frame(width: max(900, CGFloat(points.count) * 40))
                }
            } else {
                timelineChart
            }
        }
    }

    // F8: the chart and its hover state live in their own child view
    // (`TimelineChartView`) rather than inline here. `hoveredPointID` used to be
    // `@State` on this whole section, so every mouse move re-evaluated the
    // section's entire `body` -- including `anomalyList` and `unplacedTable`,
    // neither of which the hover touches -- instead of only the chart that
    // actually redraws.
    private var timelineChart: some View {
        TimelineChartView(
            model: model,
            points: points,
            revealObservation: viewModel.revealObservation,
            copy: viewModel.actions.copy
        )
    }

    // MARK: Anomalies

    private var anomalyList: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Anomalies").font(.system(size: 13, weight: .semibold))
            Text("Indicators, not proof. A wrong clock on the producing machine, a file restored from backup "
                + "or text pasted from another document each produce these without anything being amiss.")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            ForEach(model.anomalies) { anomaly in
                anomalyRow(anomaly)
            }
        }
    }

    private func anomalyRow(_ anomaly: TimelineAnalyzer.Anomaly) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                SeverityBadge(severity: anomaly.severity)
                Text(anomaly.title).font(.system(size: 12, weight: .semibold))
                if anomaly.origin == .pythonFinding {
                    Text("engine finding")
                        .font(.system(size: 9, weight: .medium))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1)
                        .background(Capsule().fill(Color.secondary.opacity(0.15)))
                }
                if anomaly.isOutOfSnapshot {
                    Text("not in this snapshot")
                        .font(.system(size: 9, weight: .medium))
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1)
                        .background(Capsule().stroke(Color.secondary.opacity(0.3)))
                        .help("Every event this anomaly cites is backed only by an observation the current "
                            + "snapshot does not include.")
                }
                Spacer()
                if let observationID = observationID(for: anomaly) {
                    Button("Reveal") { viewModel.revealObservation(id: observationID) }
                        .buttonStyle(.borderless)
                        .font(.system(size: 11))
                }
            }
            Text(anomaly.detail)
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(anomaly.severity.color.opacity(0.08)))
        // `anomaly.id`, not `anomaly.code`: a codeless Python finding writes the same
        // literal `code` for every finding (see `Anomaly.id`'s doc comment), so keying
        // the identifier on `code` gave several rows one identifier.
        .accessibilityIdentifier("explorer.timeline.anomaly.\(anomaly.id)")

    }

    private func observationID(for anomaly: TimelineAnalyzer.Anomaly) -> String? {
        for eventID in anomaly.eventIDs {
            if let point = model.points.first(where: { $0.id == eventID }), let first = point.observationIDs.first {
                return first
            }
        }
        return nil
    }

    // MARK: Unplaceable

    private var unplacedTable: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Could not place on axis").font(.system(size: 13, weight: .semibold))
            Text("The document carries these timestamps, but none of them parses as a date. An unparseable "
                + "timestamp is itself worth reading — it is shown exactly as written.")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Table(unplaced) {
                TableColumn("Kind") { event in
                    Text(event.kindTitle).font(.system(size: 11))
                }
                .width(min: 90, ideal: 110)
                TableColumn("Raw value") { event in
                    Text(event.tsRaw)
                        .font(.system(size: 11, design: .monospaced))
                        .textSelection(.enabled)
                        .lineLimit(1)
                }
                TableColumn("Actor") { event in
                    Text(event.actor ?? "—").font(.system(size: 11))
                }
                .width(min: 80, ideal: 110)
                TableColumn("Source") { event in
                    Text(event.source).font(.system(size: 11, design: .monospaced)).lineLimit(1)
                }
            }
            .frame(height: min(220, CGFloat(unplaced.count) * 28 + 40))
            .accessibilityIdentifier("explorer.timeline.unplaced")
        }
    }
}

/// The Swift Charts plot and its hover popover, split out of `TimelineSectionView`
/// (F8) so `hoveredPointID` is `@State` on this small view alone. Before the split,
/// it lived on the whole section: `onContinuousHover` fires on every mouse move
/// over the plot, and each firing re-evaluated the section's entire `body` --
/// recomputing the anomaly list and the "Could not place on axis" table on every
/// pixel of mouse movement, even though neither reads `hoveredPointID`.
private struct TimelineChartView: View {
    let model: TimelineAnalyzer.Model
    let points: [TimelineAnalyzer.Point]
    let revealObservation: (String) -> Void
    let copy: (String) -> Void

    @State private var hoveredPointID: String?

    var body: some View {
        Chart {
            ForEach(model.anomalies.filter { $0.start != nil && $0.end != nil }) { anomaly in
                RectangleMark(
                    xStart: .value("From", anomaly.start ?? .distantPast),
                    xEnd: .value("To", anomaly.end ?? .distantFuture)
                )
                .foregroundStyle(anomaly.severity.color.opacity(0.12))
                .annotation(position: .top, alignment: .leading) {
                    Text(anomaly.title)
                        .font(.system(size: 9, weight: .medium))
                        .foregroundStyle(anomaly.severity.color)
                }
            }

            if let created = model.created {
                RuleMark(x: .value("Created", created))
                    .foregroundStyle(Color.secondary.opacity(0.5))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                    .annotation(position: .bottom, alignment: .leading) {
                        Text("created").font(.system(size: 9)).foregroundStyle(.secondary)
                    }
            }
            if let modified = model.modified {
                RuleMark(x: .value("Modified", modified))
                    .foregroundStyle(Color.secondary.opacity(0.5))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                    .annotation(position: .bottom, alignment: .trailing) {
                        Text("modified").font(.system(size: 9)).foregroundStyle(.secondary)
                    }
            }

            ForEach(points) { point in
                PointMark(
                    x: .value("When", point.date),
                    y: .value("Kind", point.kindTitle)
                )
                .symbol(by: .value("Kind", point.kindTitle))
                .symbolSize(hoveredPointID == point.id ? 160 : 90)
                .foregroundStyle(by: .value("Severity", point.severity.title))
                .annotation(position: .top, alignment: .center) {
                    if point.count > 1 {
                        Text("×\(point.count)")
                            .font(.system(size: 9, weight: .medium))
                            .foregroundStyle(.secondary)
                    }
                }
            }
        }
        .chartForegroundStyleScale(
            domain: InventorySeverity.displayOrder.map(\.title),
            range: InventorySeverity.displayOrder.map(\.color)
        )
        .chartYScale(domain: model.kinds.map(\.title))
        .chartXScale(domain: model.paddedDomain ?? (Date.distantPast ... Date.distantFuture))
        .chartLegend(position: .bottom, alignment: .leading)
        .frame(height: 260)
        .chartOverlay { chartProxy in
            GeometryReader { geometry in
                Rectangle().fill(.clear).contentShape(Rectangle())
                    .onContinuousHover { phase in
                        switch phase {
                        case let .active(location):
                            hoveredPointID = nearestPoint(to: location, chart: chartProxy, geometry: geometry)?.id
                        case .ended:
                            hoveredPointID = nil
                        }
                    }
            }
        }
        .popover(isPresented: Binding(
            get: { hoveredPoint != nil },
            set: { if !$0 { hoveredPointID = nil } }
        )) {
            if let hoveredPoint {
                pointPopover(hoveredPoint)
            }
        }
        .accessibilityIdentifier("explorer.timeline.chart")
    }

    private var hoveredPoint: TimelineAnalyzer.Point? {
        hoveredPointID.flatMap { id in points.first { $0.id == id } }
    }

    /// The point under the cursor, in plot coordinates: nearest in x within the
    /// same y band, and only within a small radius so an idle cursor over empty
    /// plot area shows nothing.
    private func nearestPoint(
        to location: CGPoint,
        chart: ChartProxy,
        geometry: GeometryProxy
    ) -> TimelineAnalyzer.Point? {
        guard let plotFrame = chart.plotFrame else { return nil }
        let origin = geometry[plotFrame].origin
        let inPlot = CGPoint(x: location.x - origin.x, y: location.y - origin.y)

        var best: (point: TimelineAnalyzer.Point, distance: CGFloat)?
        for point in points {
            guard let x = chart.position(forX: point.date),
                  let y = chart.position(forY: point.kindTitle)
            else { continue }
            let distance = hypot(x - inPlot.x, y - inPlot.y)
            if distance < 24, best == nil || distance < best!.distance {
                best = (point, distance)
            }
        }
        return best?.point
    }

    private func pointPopover(_ point: TimelineAnalyzer.Point) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Label(point.kindTitle, systemImage: point.kind.systemImage)
                    .font(.system(size: 12, weight: .semibold))
                SeverityBadge(severity: point.severity)
            }
            KeyValueGrid(
                rows: [
                    KeyValueRow(label: "Timestamp", value: point.tsRaw, isMonospaced: true, isCopyable: true),
                    KeyValueRow(label: "Source", value: point.source, isMonospaced: true),
                    KeyValueRow(label: "Actor", value: point.actor ?? ""),
                    KeyValueRow(label: "Occurrences", value: "\(point.count)"),
                ] + (point.isNormalizedSentinel
                    ? [KeyValueRow(label: "Note", value: "1980-01-01 — normalized by Marcut")]
                    : []),
                onCopy: copy
            )
            if let observationID = point.observationIDs.first {
                Button {
                    revealObservation(observationID)
                } label: {
                    Label("Reveal observation", systemImage: "arrow.right.circle")
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
            }
        }
        .padding(14)
        .frame(width: 320)
    }
}
