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

    /// The paragraph the popover describes: the pinned one when there is one,
    /// otherwise whatever the cursor is over.
    private var focusedParagraph: Int? {
        viewModel.pinnedParagraphIndex ?? hoveredParagraphIndex
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            GeometryReader { geometry in
                strip(width: geometry.size.width)
            }
            .frame(height: height)
            legend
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
            // Clicking the pinned paragraph again unpins it, so there is always a
            // way back without hunting for a close button.
            viewModel.pinnedParagraphIndex = viewModel.pinnedParagraphIndex == paragraph ? nil : paragraph
            viewModel.selectedSessionIndex = model.sessionIndex(atParagraph: paragraph)
        }
        .popover(isPresented: Binding(
            get: { focusedParagraph != nil },
            set: { presented in
                if !presented {
                    hoveredParagraphIndex = nil
                    viewModel.pinnedParagraphIndex = nil
                }
            }
        )) {
            if let focusedParagraph {
                paragraphPopover(focusedParagraph)
            }
        }
        // The canvas is a picture of the table below it, which carries every value
        // in text with Copy and Reveal actions -- the same rule the Identities
        // diagram follows.
        .accessibilityHidden(true)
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

    /// Part labels under the strip. Only the parts, in order -- the paragraph
    /// numbers themselves are in the popover, where they are actually readable.
    @ViewBuilder
    private var legend: some View {
        if model.boundaries.count > 1 {
            HStack(spacing: 10) {
                ForEach(model.boundaries) { boundary in
                    Text(boundary.shortLabel)
                        .font(.system(size: 9, design: .monospaced))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            }
        }
    }

    private func paragraphPopover(_ paragraph: Int) -> some View {
        let session = model.session(atParagraph: paragraph)
        let sample = model.sample(atParagraph: paragraph)
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                if let index = model.sessionIndex(atParagraph: paragraph) {
                    RoundedRectangle(cornerRadius: 3)
                        .fill(SessionMapModel.style(forSession: index).color)
                        .frame(width: 12, height: 12)
                    Text("Session \(index)")
                        .font(.system(size: 12, weight: .semibold))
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
