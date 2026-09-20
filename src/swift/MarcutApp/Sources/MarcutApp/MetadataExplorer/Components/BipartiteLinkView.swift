import SwiftUI

/// One drawn edge between a left-column anchor and a right-column anchor.
struct BipartiteSegment: Identifiable, Equatable {
    let id: String
    /// Right edge of the left-hand row.
    let from: CGPoint
    /// Left edge of the right-hand row.
    let to: CGPoint
    /// Lit because the row at either end is hovered or selected.
    var isHighlighted: Bool = false
    /// Drawn dotted: a Swift-side guess (`IdentityLinker.HeuristicLink`), never a
    /// contract fact.
    var isHeuristic: Bool = false
    var color: Color = .accentColor
}

/// The curves between the Identities section's two columns.
///
/// A `Canvas` rather than a stack of `Path` views: the link set is derived state
/// redrawn on every hover, and one canvas draw is cheaper than N view identities
/// churning. It renders only what it is given -- every geometry decision (which
/// rows exist, where their anchors are, what is lit) is made by the section view
/// from resolved `Anchor<CGRect>` preferences, so nothing here reads the inventory.
///
/// Purely decorative: the same relationships are in the table below, which is the
/// accessibility path, so this is hidden from assistive technology rather than
/// announced as a meaningless list of shapes.
struct BipartiteLinkView: View {
    let segments: [BipartiteSegment]

    var body: some View {
        Canvas { context, _ in
            // Dim links first, lit links last, so a highlighted curve is never
            // painted over by an idle one.
            for segment in segments.sorted(by: { !$0.isHighlighted && $1.isHighlighted }) {
                var path = Path()
                path.move(to: segment.from)
                let dx = max((segment.to.x - segment.from.x) * 0.45, 24)
                path.addCurve(
                    to: segment.to,
                    control1: CGPoint(x: segment.from.x + dx, y: segment.from.y),
                    control2: CGPoint(x: segment.to.x - dx, y: segment.to.y)
                )
                let style = StrokeStyle(
                    lineWidth: segment.isHighlighted ? 2 : 1,
                    lineCap: .round,
                    dash: segment.isHeuristic ? [3, 3] : []
                )
                context.stroke(
                    path,
                    with: .color(segment.color.opacity(segment.isHighlighted ? 0.95 : 0.28)),
                    style: style
                )
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}
