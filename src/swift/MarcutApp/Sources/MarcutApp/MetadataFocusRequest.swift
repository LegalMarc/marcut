import Foundation

/// One "Jump to setting" request from the Metadata Explorer.
///
/// The key alone is not enough to drive the sheet: SwiftUI's `.onChange` fires on a
/// *change*, so a second jump to the setting the sheet is already focused on would
/// not re-scroll or re-pulse anything (N2). The monotonically bumped `sequence`
/// makes every jump a distinct value, so each one re-focuses even when it names the
/// same setting.
struct MetadataFocusRequest: Equatable, Hashable {
    /// The Python setting name (`clean_author`) to focus.
    let key: String
    /// Monotonic within one Settings presentation; never read for meaning, only
    /// compared.
    let sequence: Int
}

/// The pure decision behind `SettingsView.consumePendingMetadataFocus()`: what to
/// do when the Metadata Explorer's "Jump to setting" hands Settings a Python
/// setting key.
///
/// It lives outside the view because the interesting rules are state rules, not
/// layout ones, and a `View`'s private method cannot be tested: a jump must not
/// destroy edits the user has already made in an open sheet (N1), and a repeat jump
/// must still re-focus (N2).
enum MetadataFocusPresenter {
    /// What the caller should do with the pending key.
    struct Decision: Equatable {
        /// The focus request to hand the sheet, or `nil` when there was no pending
        /// jump.
        var request: MetadataFocusRequest?
        /// Whether to re-read `MetadataCleaningSettings` from disk.
        ///
        /// Only when the sheet is *not* already presented. Reloading under an open
        /// sheet replaces the binding the sheet is editing, silently discarding
        /// every toggle the user has changed but not yet saved (N1) -- a second
        /// jump would wipe the first jump's edits.
        var reloadSettings: Bool
        /// Whether to present the sheet. Idempotent when it already is.
        var presentSheet: Bool

        /// Nothing pending: change nothing.
        static let idle = Decision(request: nil, reloadSettings: false, presentSheet: false)
    }

    /// - Parameter previous: the request currently held by the view, whose sequence
    ///   the new one is bumped past.
    static func decide(
        pendingKey: String?,
        isSheetPresented: Bool,
        previous: MetadataFocusRequest? = nil
    ) -> Decision {
        guard let pendingKey else { return .idle }
        return Decision(
            request: MetadataFocusRequest(key: pendingKey, sequence: (previous?.sequence ?? 0) + 1),
            reloadSettings: !isSheetPresented,
            presentSheet: true
        )
    }
}
