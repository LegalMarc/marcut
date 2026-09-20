import AppKit
import SwiftUI

extension MetadataInventoryStore.RecordID {
    /// A synthetic, always-present `representedURL` for the explorer window over
    /// this record: `marcut-inventory://<documentID>/<kind>`.
    ///
    /// Not the record's `jsonURL`: a record with no `jsonURL` yet (a deferred-decode
    /// header registered before the store has loaded the file, `ProcessRunner`'s
    /// `registerMetadataInventoryRecord`) used to skip dedupe entirely and let
    /// windows for the same document/kind stack, and a burn's
    /// `closeMetadataExplorerWindow` returned early with nothing to close. A URL
    /// keyed on the record identity instead of a file path exists (and is stable)
    /// for the whole lifetime of the explorer window, independent of whether the
    /// backing file has been written, moved, or burned yet.
    var representedURL: URL {
        // Force-unwrapped: `documentID.uuidString` and `kind.rawValue` are both
        // ASCII path-component-safe, so this can never fail to parse.
        URL(string: "marcut-inventory://\(documentID.uuidString)/\(kind.rawValue)")!
    }
}

extension LifecycleUtils {
    /// Opens (or re-fronts) the Metadata Explorer for one document's inventory
    /// record.
    ///
    /// Same pattern as `openReportWindow`: dedupe on `representedURL`, but keyed on
    /// `RecordID.representedURL` (F6) rather than the record's `jsonURL`, so a
    /// second Explore on the same run brings the existing window forward instead of
    /// stacking another copy -- including before the store has a `jsonURL` for this
    /// record yet. `isReleasedWhenClosed` stays false because the SwiftUI hosting
    /// view owns state the window must not take down under it.
    ///
    /// Returns false when the store has no record for `(documentID, kind)` -- the
    /// callers all gate their buttons on `inventoryHeaders`, so this is the
    /// belt-and-braces path (a burn between the click and the open).
    @MainActor
    @discardableResult
    static func openMetadataExplorerWindow(
        documentID: UUID,
        kind: MetadataInventoryStore.Kind,
        documentName: String,
        store: MetadataInventoryStore,
        actions: ExplorerActions = ExplorerActions()
    ) -> Bool {
        guard store.record(for: documentID, kind: kind) != nil else { return false }
        // `NSApp` is an implicitly unwrapped optional that is nil until an
        // application object exists -- which it does not under `swift test`.
        guard let app: NSApplication = NSApp else { return false }

        let recordID = MetadataInventoryStore.RecordID(documentID: documentID, kind: kind)
        let target = recordID.representedURL
        if let existing = app.windows.first(where: { $0.representedURL == target }) {
            existing.makeKeyAndOrderFront(nil)
            return true
        }

        let viewModel = MetadataExplorerViewModel(
            documentID: documentID,
            recordKind: kind,
            documentName: documentName,
            actions: actions
        )
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 760),
            styleMask: [.titled, .closable, .resizable, .miniaturizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Metadata Explorer — \(documentName)"
        window.representedURL = target
        window.minSize = NSSize(width: 960, height: 640)
        window.center()
        window.contentView = NSHostingView(
            rootView: MetadataExplorerView(viewModel: viewModel, store: store)
        )
        window.isReleasedWhenClosed = false
        window.makeKeyAndOrderFront(nil)
        return true
    }

    /// Closes the explorer window for `(documentID, kind)`, if one is open. Called
    /// after a burn, since the report the window is reading no longer exists.
    @MainActor
    static func closeMetadataExplorerWindow(documentID: UUID, kind: MetadataInventoryStore.Kind) {
        guard let app: NSApplication = NSApp else { return }
        let target = MetadataInventoryStore.RecordID(documentID: documentID, kind: kind).representedURL
        app.windows
            .filter { $0.representedURL == target }
            .forEach { $0.performClose(nil) }
    }
}
