import Charts
import SwiftUI

/// Who wrote which part of this document, in how many sittings.
///
/// Word stamps every run of text with the revision-save id (`w:rsid`) of the
/// editing session that wrote it, and keeps every one of them forever. That makes a
/// DOCX a map of its own drafting history: which paragraphs were written in the
/// same sitting, which arrived from somewhere else, how much of the "new" document
/// is really one old session. The section shows that map and is careful, throughout,
/// about what it does not mean -- an rsid identifies a save, not a person, and the
/// numbering is not a timeline.
struct SessionsSectionView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel

    @State private var sortOrder: [KeyPathComparator<InventorySession>] = [
        KeyPathComparator(\InventorySession.index, order: .forward),
    ]

    private var model: SessionMapModel.Model {
        viewModel.sessionModel
    }

    var body: some View {
        Group {
            if !viewModel.hasSessionMap {
                ExplorerEmptyState(
                    systemImage: "square.stack.3d.down.right",
                    title: "No editing sessions",
                    message: "This report carries no session map. A report that has one shows the document "
                        + "as a strip of paragraphs coloured by the editing session that wrote each one, "
                        + "with each session's rsid, authors, character counts and tracked changes."
                )
            } else if model.isEmpty {
                ExplorerEmptyState(
                    systemImage: "square.stack.3d.down.right",
                    title: "No sessions found",
                    message: "Marcut inspected this document for revision-save identifiers and found none. "
                        + "A document written by an application that does not stamp them, or one whose "
                        + "rsids were already stripped, looks like this."
                )
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 20) {
                        summary
                        stripSection
                        chartSection
                        sessionTable
                    }
                    .padding(20)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .accessibilityIdentifier("explorer.section.sessions")
    }

    // MARK: Summary

    private var summary: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Text("\(model.sessions.count) session(s)")
                    .font(.system(size: 13, weight: .semibold))
                Text("(input document)")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
                    .help("Revision-save identifiers are written by the application that produced the "
                        + "document, and Marcut's scrub does not rewrite them, so this map describes the "
                        + "file Marcut read in both snapshots.")
                Text(model.orderingLabel)
                    .font(.system(size: 10, weight: .medium))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .background(Capsule().fill(Color.secondary.opacity(0.14)))
            }

            KeyValueGrid(rows: summaryRows, onCopy: viewModel.actions.copy)

            Text("A revision-save id marks the editing session that wrote a run of text. It identifies a "
                + "save, not a person: two people editing the same copy share sessions, one person's two "
                + "sittings do not, and text pasted from another document keeps that document's ids.")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            Text(model.orderingCaveat)
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            if model.truncated {
                noticeRow(
                    "This session map was truncated to fit the report's size budget, so some paragraph "
                        + "attributions are missing from the strip below.",
                    systemImage: "exclamationmark.triangle"
                )
            }
            if !model.undescribedSessionIndices.isEmpty {
                noticeRow(
                    "The paragraph map attributes text to session(s) "
                        + model.undescribedSessionIndices.map(String.init).joined(separator: ", ")
                        + ", which this report does not describe. Those paragraphs are hatched in the "
                        + "strip rather than coloured: the map knows an index for them, and nothing else.",
                    systemImage: "questionmark.square.dashed"
                )
            }
            if !model.unlistedRsids.isEmpty {
                noticeRow(
                    "\(model.unlistedRsids.count) rsid(s) appear in the document's text but are not listed "
                        + "in settings.xml: \(model.unlistedRsids.prefix(6).joined(separator: ", "))"
                        + (model.unlistedRsids.count > 6 ? " …" : "")
                        + ". Text carrying an id the document does not declare usually arrived from "
                        + "another file.",
                    systemImage: "questionmark.circle"
                )
            }
        }
    }

    private var summaryRows: [KeyValueRow] {
        var rows: [KeyValueRow] = [
            KeyValueRow(
                label: "Root rsid", value: model.rsidRoot ?? "", isMonospaced: true, isCopyable: true
            ),
            KeyValueRow(label: "Paragraphs mapped", value: "\(model.paragraphCount)"),
        ]
        if let largest = model.largestSession {
            rows.append(KeyValueRow(
                label: "Largest session",
                value: "Session \(largest.session.index) — "
                    + "\(Int((largest.share * 100).rounded()))% of \(largest.basis.label)"
            ))
        }
        rows.append(KeyValueRow(
            label: "With tracked changes", value: "\(model.sessionsWithTrackedChanges.count)"
        ))
        return rows
    }

    private func noticeRow(_ text: String, systemImage: String) -> some View {
        Label(text, systemImage: systemImage)
            .font(.system(size: 11))
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: Strip

    private var stripSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Text("Document").font(.system(size: 13, weight: .semibold))
                Text("each column is one paragraph, in document order")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
                Spacer()
                if viewModel.selectedSessionIndex != nil || viewModel.pinnedParagraphIndex != nil {
                    Button("Clear selection") {
                        viewModel.selectedSessionIndex = nil
                        viewModel.pinnedParagraphIndex = nil
                    }
                    .buttonStyle(.borderless)
                    .font(.system(size: 11))
                    .accessibilityIdentifier("explorer.sessions.clearSelection")
                }
            }
            SessionStripView(viewModel: viewModel)
            Text("Hatched grey is text carrying no revision-save id. Vertical ticks mark where one package "
                + "part's paragraphs end and the next part's begin.")
                .font(.system(size: 10))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    // MARK: Chart

    private var chartSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                Text("By session").font(.system(size: 13, weight: .semibold))
                Picker("", selection: $viewModel.sessionMetric) {
                    ForEach(SessionMetric.allCases) { metric in
                        Text(metric.title).tag(metric)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(width: 320)
                .accessibilityIdentifier("explorer.sessions.metric")
            }
            Chart(model.sessions) { session in
                BarMark(
                    x: .value(viewModel.sessionMetric.title, viewModel.sessionMetric.value(session)),
                    y: .value("Session", SessionMapModel.barLabel(forSession: session.index))
                )
                .foregroundStyle(
                    SessionMapModel.style(forSession: session.index).color
                        .opacity(viewModel.sessionOpacity(forSession: session.index))
                )
            }
            .chartYAxis {
                AxisMarks(preset: .aligned, position: .leading)
            }
            .chartLegend(.hidden)
            .frame(height: max(80, CGFloat(model.sessions.count) * 24 + 40))
            // The caption says the bars are the control, so they have to be: a tap
            // maps back to the bar's session through the one label definition.
            .chartOverlay { proxy in
                GeometryReader { geometry in
                    Rectangle().fill(.clear).contentShape(Rectangle())
                        .onTapGesture { location in
                            guard let index = sessionIndex(
                                at: location, chart: proxy, geometry: geometry
                            ) else { return }
                            viewModel.toggleSession(index)
                        }
                }
            }
            .accessibilityIdentifier("explorer.sessions.chart")
            Text("Click a bar to select that session, which dims the others in the strip above; "
                + "clicking it again clears the selection. Deleted counts a session's removed text, "
                + "which is why a session with no characters can still be the interesting one.")
                .font(.system(size: 10))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// The session whose bar is under a point, or `nil` for the gaps between bars.
    private func sessionIndex(
        at location: CGPoint, chart: ChartProxy, geometry: GeometryProxy
    ) -> Int? {
        guard let plotFrame = chart.plotFrame else { return nil }
        let y = location.y - geometry[plotFrame].origin.y
        guard let label: String = chart.value(atY: y) else { return nil }
        return SessionMapModel.sessionIndex(fromBarLabel: label)
    }

    // MARK: Table

    private var sessionTable: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Sessions").font(.system(size: 13, weight: .semibold))
            SessionTable(viewModel: viewModel, sortOrder: $sortOrder)
            if model.sessions.count != viewModel.filteredSessions.count {
                let matched = viewModel.filteredSessions.count
                Text("\(matched) of \(model.sessions.count) session(s) match the search. "
                    + "The strip and the chart above always show every session.")
                    .font(.system(size: 10))
                    .foregroundStyle(.secondary)
            }
        }
    }
}

/// The session table, split out of the section so the type checker sees ten
/// `TableColumn`s in a body of their own -- SwiftUI's `Table` tops out at ten, and
/// a body this size in the section itself does not type-check in reasonable time.
///
/// Ten columns for twelve contract fields: `is_root`/`listed_in_settings` are
/// badges on the rsid they describe, and `rpr_change_count` is a secondary value in
/// the Runs column. Nothing is dropped -- the popover and the summary carry the
/// same facts again.
private struct SessionTable: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel
    @Binding var sortOrder: [KeyPathComparator<InventorySession>]

    var body: some View {
        Table(
            viewModel.sortedSessions(order: sortOrder),
            selection: Binding(
                get: { viewModel.selectedSessionIndex.map { Set([$0]) } ?? [] },
                set: { viewModel.selectedSessionIndex = $0.first }
            ),
            sortOrder: $sortOrder
        ) {
            TableColumn("#", value: \.index) { session in
                HStack(spacing: 5) {
                    RoundedRectangle(cornerRadius: 3)
                        .fill(SessionMapModel.style(forSession: session.index).color)
                        .frame(width: 10, height: 10)
                    Text("\(session.index)").font(.system(size: 11))
                }
            }
            .width(min: 48, ideal: 56)

            TableColumn("rsid", value: \.rsid) { session in
                rsidCell(session)
            }
            .width(min: 130, ideal: 170)

            TableColumn("Chars", value: \.charCount) { session in
                Text(MetadataExplorerViewModel.groupedDigits(session.charCount))
                    .font(.system(size: 11))
            }
            .width(min: 58, ideal: 70)

            TableColumn("Deleted", value: \.deletedCharCount) { session in
                Text(MetadataExplorerViewModel.groupedDigits(session.deletedCharCount))
                    .font(.system(size: 11))
                    .foregroundStyle(session.deletedCharCount > 0 ? Color.orange : Color.primary)
            }
            .width(min: 58, ideal: 70)

            TableColumn("Paras", value: \.paragraphCount) { session in
                Text("\(session.paragraphCount)").font(.system(size: 11))
            }
            .width(min: 50, ideal: 58)

            TableColumn("Runs", value: \.runCount) { session in
                runsCell(session)
            }
            .width(min: 70, ideal: 86)

            TableColumn("Changes", value: \.changeCount) { session in
                Text("\(session.changeRefs.count)")
                    .font(.system(size: 11))
                    .help("Tracked changes attributed to this session.")
            }
            .width(min: 60, ideal: 70)

            TableColumn("Authors", value: \.authorsSortKey) { session in
                Text(session.authors.isEmpty ? "—" : session.authorsSortKey)
                    .font(.system(size: 11))
                    .lineLimit(1)
            }
            .width(min: 90, ideal: 130)

            TableColumn("Date hint", value: \.dateHintSortKey) { session in
                Text(session.dateHintSortKey.isEmpty ? "—" : session.dateHintSortKey)
                    .font(.system(size: 11, design: .monospaced))
                    .lineLimit(1)
                    .help("A date the document associates with this session, shown exactly as written. "
                        + "Not a timestamp Marcut verified.")
            }
            .width(min: 90, ideal: 120)

            TableColumn("") { session in
                actionsCell(session)
            }
            .width(min: 112, ideal: 120)
        }
        .contextMenu(forSelectionType: Int.self) { indices in
            let selected = viewModel.filteredSessions.filter { indices.contains($0.index) }
            Button("Copy rsid") {
                viewModel.actions.copy(selected.map(\.rsid).joined(separator: "\n"))
            }
            .disabled(selected.isEmpty)
            if let session = selected.first, selected.count == 1, !session.rsid.isEmpty {
                Button("Reveal in Correlation IDs") {
                    viewModel.revealCorrelation(forRsid: session.rsid)
                }
            }
        }
        .frame(minHeight: 180)
        .accessibilityIdentifier("explorer.sessions.table")
    }

    private func rsidCell(_ session: InventorySession) -> some View {
        HStack(spacing: 5) {
            Text(session.rsid.isEmpty ? "—" : session.rsid)
                .font(.system(size: 11, design: .monospaced))
                .textSelection(.enabled)
            if session.isRoot {
                badge("root", color: .blue)
                    .help("The document's root rsid: the session the file was first saved in.")
            }
            if !session.listedInSettings {
                badge("unlisted", color: .orange)
                    .help("This rsid appears in the text but settings.xml does not declare it, which "
                        + "usually means the text came from another document.")
            }
        }
    }

    private func runsCell(_ session: InventorySession) -> some View {
        HStack(spacing: 4) {
            Text("\(session.runCount)").font(.system(size: 11))
            if session.rprChangeCount > 0 {
                Text("· \(session.rprChangeCount) rPr")
                    .font(.system(size: 10))
                    .foregroundStyle(.secondary)
                    .help("Formatting-only revisions attributed to this session.")
            }
        }
    }

    private func actionsCell(_ session: InventorySession) -> some View {
        HStack(spacing: 6) {
            Button("Copy") { viewModel.actions.copy(session.rsid) }
                .buttonStyle(.borderless)
                .font(.system(size: 11))
                .disabled(session.rsid.isEmpty)
            Button("Reveal") { viewModel.revealCorrelation(forRsid: session.rsid) }
                .buttonStyle(.borderless)
                .font(.system(size: 11))
                .disabled(session.rsid.isEmpty)
                .help("Show this rsid in Correlation IDs, where it appears as the raw identifier it is.")
        }
    }

    private func badge(_ text: String, color: Color) -> some View {
        Text(text)
            .font(.system(size: 9, weight: .medium))
            .padding(.horizontal, 5)
            .padding(.vertical, 1)
            .background(Capsule().fill(color.opacity(0.18)))
    }
}

extension InventorySession {
    var isRootSortKey: Int { isRoot ? 0 : 1 }
    var listedSortKey: Int { listedInSettings ? 0 : 1 }
    var changeCount: Int { changeRefs.count }
    var authorsSortKey: String { authors.joined(separator: ", ") }
    var dateHintSortKey: String { dateHint?.raw ?? "" }
}
