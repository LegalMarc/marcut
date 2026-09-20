import Foundation

/// What the strip is describing right now, and in which of its two registers.
///
/// F3: the popover used to be presented on hover. A popover takes key focus, which
/// ends the hover that opened it, which dismisses the popover -- so it flickered and
/// stole focus from whatever the reader was doing. Hovering now shows an inline
/// caption under the strip (cheap, no focus, no window) and the popover is reserved
/// for a pinned paragraph: a deliberate click, anchored to the column it describes.
///
/// A value, not a view: the pinned paragraph lives on the view model (the section's
/// Clear selection and the chart both touch it) and hover lives in the view, so this
/// type only says what the two of them mean together.
struct SessionStripFocus: Equatable {
    /// The paragraph under the cursor, if any.
    var hovered: Int?
    /// The paragraph the reader clicked, if any.
    var pinned: Int?

    /// The paragraph the strip outlines: the pinned one wins, because a click
    /// outranks a cursor that happens to be somewhere else.
    var focused: Int? { pinned ?? hovered }

    /// The popover is for the pinned paragraph and nothing else.
    var showsPopover: Bool { pinned != nil }

    /// The inline caption describes the hovered paragraph, and steps out of the way
    /// once a popover is open on a pinned one.
    var captionParagraph: Int? { pinned == nil ? hovered : nil }

    /// Clicking the pinned paragraph again unpins it, so there is always a way back
    /// without hunting for a close button.
    static func pinning(_ paragraph: Int, currentlyPinned: Int?) -> Int? {
        currentlyPinned == paragraph ? nil : paragraph
    }
}

extension SessionMapModel.Model {
    /// One line describing a paragraph, for the hover caption: what the popover says
    /// in full, short enough to read without a click.
    func caption(forParagraph paragraph: Int) -> String? {
        guard paragraph >= 0, paragraph < paragraphCount else { return nil }
        var fields = ["Paragraph \(paragraph)"]
        if let part = part(atParagraph: paragraph) {
            fields.append(part)
        }
        if let index = sessionIndex(atParagraph: paragraph), !isDescribed(session: index) {
            fields.append("session \(index) is not described by this report")
        } else if let index = describedSessionIndex(atParagraph: paragraph) {
            let session = sessionsByIndex[index]
            let rsid = session?.rsid ?? ""
            fields.append(rsid.isEmpty ? "Session \(index)" : "Session \(index) · rsid \(rsid)")
            if let authors = session.map({ $0.authors.joined(separator: ", ") }), !authors.isEmpty {
                fields.append(authors)
            }
        } else {
            fields.append("no revision-save id")
        }
        return fields.joined(separator: "  ·  ")
    }
}
