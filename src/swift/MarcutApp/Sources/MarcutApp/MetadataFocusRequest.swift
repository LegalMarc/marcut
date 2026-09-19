import Foundation

/// The pure decision behind `SettingsView.consumePendingMetadataFocus()`: what to
/// do when the Metadata Explorer's "Jump to setting" hands Settings a Python
/// setting key.
///
/// It lives outside the view because the interesting rule is a state rule, not a
/// layout one, and a `View`'s private method cannot be tested: a jump must not
/// destroy edits the user has already made in an open sheet.
enum MetadataFocusPresenter {
    /// What the caller should do with the pending key.
    struct Decision: Equatable {
        /// The setting to focus, or `nil` when there was no pending jump.
        var focusKey: String?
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
        static let idle = Decision(focusKey: nil, reloadSettings: false, presentSheet: false)
    }

    static func decide(pendingKey: String?, isSheetPresented: Bool) -> Decision {
        guard let pendingKey else { return .idle }
        return Decision(
            focusKey: pendingKey,
            reloadSettings: !isSheetPresented,
            presentSheet: true
        )
    }
}
