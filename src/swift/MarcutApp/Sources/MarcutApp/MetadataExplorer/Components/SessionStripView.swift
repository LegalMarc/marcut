import SwiftUI

/// The document as one horizontal strip, painted a colour per editing session.
///
/// One `Canvas`, not a stack of shapes: a long document has thousands of
/// paragraphs, and a view per paragraph would be a view hierarchy nobody can
/// scroll. Runs too narrow to draw are merged by `SessionMapModel` before they
/// reach the canvas, so the strip stays readable rather than becoming a grey smear
/// of hairlines at scale.
///
/// Hover state lives here rather than on `SessionsSectionView` (the S3 F8 lesson):
/// `onContinuousHover` fires on every mouse move, and hover state on the section
/// would re-evaluate the bar chart and the session table on every pixel of
/// movement. Only the pinned paragraph -- a deliberate click, which must survive a
/// re-render -- goes to the view model.
struct SessionStripView: View {
    @ObservedObject var viewModel: MetadataExplorerViewModel
    var height: CGFloat = 34

    @State private var hoveredParagraphIndex: Int?

    private var model: SessionMapModel.Model {
        viewModel.sessionModel
    }

    /// Hover and pin, together: which paragraph the strip outlines, whether the
    /// popover is open, and what the caption says. See `SessionStripFocus`.
    private var focus: SessionStripFocus {
        SessionStripFocus(hovered: hoveredParagraphIndex, pinned: viewModel.pinnedParagraphIndex)
    }

    private var focusedParagraph: Int? { focus.focused }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            GeometryReader { geometry in
                strip(width: geometry.size.width)
            }
            .frame(height: height)
            legend
            caption
        }
        .accessibilityIdentifier("explorer.sessions.strip")
    }

    @ViewBuilder
    private func strip(width: CGFloat) -> some View {
        Canvas { context, size in
            draw(in: &context, size: size)
        }
        .frame(width: width, height: height)
        .contentShape(Rectangle())
        .onContinuousHover { phase in
            switch phase {
            case let .active(location):
                hoveredParagraphIndex = model.paragraphIndex(atX: location.x, width: width)
            case .ended:
                hoveredParagraphIndex = nil
            }
        }
        .onTapGesture { location in
            guard let paragraph = model.paragraphIndex(atX: location.x, width: width) else { return }
            viewModel.pinnedParagraphIndex = SessionStripFocus.pinning(
                paragraph, currentlyPinned: viewModel.pinnedParagraphIndex
            )
            viewModel.selectedSessionIndex = viewModel.pinnedParagraphIndex
                .flatMap { model.describedSessionIndex(atParagraph: $0) }
        }
        // Only a pinned paragraph gets a popover, and it is anchored to that
        // paragraph's own column rather than to the whole strip.
        .popover(
            isPresented: Binding(
                get: { focus.showsPopover },
                set: { presented in
                    if !presented { viewModel.pinnedParagraphIndex = nil }
                }
            ),
            attachmentAnchor: .rect(.rect(pinnedColumn(width: width)))
        ) {
            if let pinned = viewModel.pinnedParagraphIndex {
                paragraphPopover(pinned)
            }
        }
        // The canvas is a picture of the table below it, which carries every value
        // in text with Copy and Reveal actions -- the same rule the Identities
        // diagram follows.
        .accessibilityHidden(true)
    }

    /// The column the popover points at. Falls back to the whole strip when the
    /// pinned paragraph is somehow off the map, so the popover still appears.
    private func pinnedColumn(width: CGFloat) -> CGRect {
        guard let pinned = viewModel.pinnedParagraphIndex,
              let range = model.xRange(forParagraph: pinned, width: width)
        else { return CGRect(x: 0, y: 0, width: width, height: height) }
        return CGRect(
            x: range.lowerBound, y: 0,
            width: max(range.upperBound - range.lowerBound, 1), height: height
        )
    }

    /// The hover register: one line under the strip, no window and no focus change.
    @ViewBuilder
    private var caption: some View {
        if let paragraph = focus.captionParagraph, let text = model.caption(forParagraph: paragraph) {
            Text(text)
                .font(.system(size: 10, design: .monospaced))
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .accessibilityIdentifier("explorer.sessions.strip.caption")
        } else {
            Text("Hover the strip for a paragraph's session; click to pin it.")
                .font(.system(size: 10))
                .foregroundStyle(.tertiary)
                .lineLimit(1)
        }
    }

    // MARK: Painting

    /// The drawing itself lives in `SessionStripRenderer`, which is pure and
    /// testable; the view only hands it the current state.
    private func draw(in context: inout GraphicsContext, size: CGSize) {
        var surface = GraphicsContextStripSurface(context: context)
        SessionStripRenderer(
            model: model,
            runs: viewModel.drawableSessionRuns(width: size.width),
            opacity: viewModel.sessionOpacity(forSession:),
            focusedParagraph: focusedParagraph
        )
        .draw(into: &surface, size: size)
    }

    // MARK: Labels and popover

    /// Part labels under the strip, each at its own tick. Only the parts -- the
    /// paragraph numbers themselves are in the popover, where they are readable.
    @ViewBuilder
    private var legend: some View {
        if model.boundaries.count > 1 {
            GeometryReader { geometry in
                ZStack(alignment: .topLeading) {
                    ForEach(model.partLabels(width: geometry.size.width)) { label in
                        // N3: the rightmost label sits at its own tick, so a long
                        // part name ran off the right edge of the strip and was
                        // clipped by the window instead of by its own box. Bounding
                        // each label by the space actually left to the right of its
                        // tick truncates it visibly rather than cutting it off.
                        Text(label.text)
                            .font(.system(size: 9, design: .monospaced))
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .truncationMode(.middle)
                            .frame(
                                maxWidth: max(geometry.size.width - label.x, 24),
                                alignment: .leading
                            )
                            .offset(x: label.x)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .topLeading)
            }
            .frame(height: 12)
        }
    }

    private func paragraphPopover(_ paragraph: Int) -> some View {
        let session = model.session(atParagraph: paragraph)
        let sample = model.sample(atParagraph: paragraph)
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                if let index = model.describedSessionIndex(atParagraph: paragraph) {
                    RoundedRectangle(cornerRadius: 3)
                        .fill(SessionMapModel.style(forSession: index).color)
                        .frame(width: 12, height: 12)
                    Text("Session \(index)")
                        .font(.system(size: 12, weight: .semibold))
                } else if let index = model.sessionIndex(atParagraph: paragraph) {
                    // The map attributes this paragraph to an index the report never
                    // describes. Saying "Session 7" over five blank fields would be
                    // claiming a session that is not there.
                    Text("Session \(index) is not described by this report")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    Text("No session")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.secondary)
                }
                if viewModel.pinnedParagraphIndex == paragraph {
                    Text("pinned")
                        .font(.system(size: 9, weight: .medium))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1)
                        .background(Capsule().stroke(Color.secondary.opacity(0.35)))
                }
            }
            KeyValueGrid(
                rows: [
                    KeyValueRow(label: "Paragraph", value: "\(paragraph)"),
                    KeyValueRow(
                        label: "Part", value: model.part(atParagraph: paragraph) ?? "", isMonospaced: true
                    ),
                    KeyValueRow(
                        label: "rsid", value: session?.rsid ?? "", isMonospaced: true, isCopyable: true
                    ),
                    KeyValueRow(label: "Authors", value: session?.authors.joined(separator: ", ") ?? ""),
                    KeyValueRow(label: "Date hint", value: session?.dateHint?.raw ?? ""),
                ],
                onCopy: viewModel.actions.copy
            )
            excerpt(sample)
        }
        .padding(14)
        .frame(width: 340)
    }

    @ViewBuilder
    private func excerpt(_ sample: SessionMapModel.Sample?) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Excerpt")
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(.secondary)
            if let sample, !sample.excerpt.isEmpty {
                // Plain text in a Text, like every other document value in the
                // explorer. Never markup, never a web view.
                Text(sample.excerpt)
                    .font(.system(size: 11, design: .monospaced))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                Text("No sample. This report's session map carries no paragraph excerpts — the metadata "
                    + "engine does not emit them yet, so the strip can say which session wrote a "
                    + "paragraph but not what it says.")
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
