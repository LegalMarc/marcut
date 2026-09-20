import SwiftUI

/// What the session strip paints, expressed as calls rather than pixels.
///
/// `Canvas`'s `GraphicsContext` is a value nothing can read back, so the drawing
/// routine was untestable and a clipping bug in it (the hatch's clip leaking into
/// every later fill) went unseen. Painting through this surface instead lets a test
/// record the calls and assert what the strip claims to draw.
///
/// `clipped(to:)` is the whole reason the protocol exists: `GraphicsContext.clip`
/// *accumulates* -- a second clip intersects with the first rather than replacing
/// it, so there is no such thing as "reset the clip". The only correct way to clip
/// one element is a layer, and making that the surface's single clipping verb means
/// a caller cannot express the broken version.
protocol SessionStripSurface {
    mutating func fill(_ path: Path, color: Color)
    mutating func stroke(_ path: Path, color: Color, lineWidth: CGFloat)
    /// Draws `body` into its own layer, clipped to `rect`. The clip ends with the
    /// layer; nothing drawn after this call is affected.
    mutating func clipped(to rect: CGRect, _ body: (inout Self) -> Void)
}

/// The real surface: a `Canvas`'s `GraphicsContext`.
struct GraphicsContextStripSurface: SessionStripSurface {
    var context: GraphicsContext

    mutating func fill(_ path: Path, color: Color) {
        context.fill(path, with: .color(color))
    }

    mutating func stroke(_ path: Path, color: Color, lineWidth: CGFloat) {
        context.stroke(path, with: .color(color), lineWidth: lineWidth)
    }

    mutating func clipped(to rect: CGRect, _ body: (inout GraphicsContextStripSurface) -> Void) {
        context.drawLayer { layer in
            layer.clip(to: Path(rect))
            var surface = GraphicsContextStripSurface(context: layer)
            body(&surface)
        }
    }
}

/// The strip's drawing routine, separated from the view that hosts it.
///
/// Pure: everything it needs is in the struct, so a test renders it into a
/// recording surface and reads back every rectangle the strip would paint.
struct SessionStripRenderer {
    let model: SessionMapModel.Model
    /// The runs to paint -- already merged for the strip's width by the view model,
    /// never merged here: this type draws, it does not decide.
    let runs: [SessionMapModel.Run]
    /// How strongly a session's paragraphs are painted given the current selection.
    let opacity: (Int?) -> Double
    /// The paragraph to outline: the pinned one, or the hovered one.
    let focusedParagraph: Int?

    /// Hatch spacing for unattributed stretches, in points.
    static let hatchSpacing: CGFloat = 5

    func draw(into surface: inout some SessionStripSurface, size: CGSize) {
        guard model.paragraphCount > 0, size.width > 0 else { return }
        let step = size.width / CGFloat(model.paragraphCount)

        for run in runs {
            let x = CGFloat(run.firstParagraph) * step
            // At least a hairline: a run rounded to zero width would be a paragraph
            // the strip silently does not show.
            let runWidth = max(step * CGFloat(run.length), 0.5)
            let rect = CGRect(x: x, y: 0, width: runWidth, height: size.height)
            // An index `sessions[]` does not describe is drawn like an unattributed
            // stretch: hatched, with the caption saying which index it was.
            let painted = run.sessionIndex.flatMap { model.isDescribed(session: $0) ? $0 : nil }
            let opacity = opacity(painted)

            if let sessionIndex = painted {
                surface.fill(
                    Path(rect),
                    color: SessionMapModel.style(forSession: sessionIndex).color.opacity(opacity)
                )
            } else {
                drawUnattributed(into: &surface, rect: rect, opacity: opacity)
            }
        }

        // Part boundaries: a tick at the first paragraph of each part after the
        // first, so a reader can see where the body ends and the footnotes begin.
        for boundary in model.boundaries.dropFirst() {
            let x = CGFloat(boundary.firstParagraph) * step
            var tick = Path()
            tick.move(to: CGPoint(x: x, y: 0))
            tick.addLine(to: CGPoint(x: x, y: size.height))
            surface.stroke(tick, color: .primary.opacity(0.55), lineWidth: 1)
        }

        if let focusedParagraph, let range = model.xRange(forParagraph: focusedParagraph, width: size.width) {
            let rect = CGRect(
                x: range.lowerBound, y: 0,
                width: max(range.upperBound - range.lowerBound, 1.5), height: size.height
            )
            surface.stroke(Path(rect), color: .primary, lineWidth: 1.5)
        }
    }

    /// Unattributed: hatched grey, never a flat colour. "No rsid here" must not look
    /// like a thirteenth session.
    private func drawUnattributed(
        into surface: inout some SessionStripSurface, rect: CGRect, opacity: Double
    ) {
        surface.fill(Path(rect), color: SessionMapModel.unattributedColor.opacity(0.12 * opacity))
        var hatch = Path()
        var offset = rect.minX - rect.height
        while offset < rect.maxX {
            hatch.move(to: CGPoint(x: offset, y: rect.maxY))
            hatch.addLine(to: CGPoint(x: offset + rect.height, y: rect.minY))
            offset += Self.hatchSpacing
        }
        // The hatch runs past both edges of the run by a full strip height, so it
        // must be clipped -- in a layer, so the clip ends here and every run after
        // this one still paints.
        surface.clipped(to: rect) { clipped in
            clipped.stroke(
                hatch, color: SessionMapModel.unattributedColor.opacity(0.5 * opacity), lineWidth: 1
            )
        }
    }
}
