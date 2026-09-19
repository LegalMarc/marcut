import AppKit
import SwiftUI

extension LifecycleUtils {
    /// Opens (or re-fronts) the Metadata Explorer for one document's inventory
    /// record.
    ///
    /// Same pattern as `openReportWindow`: dedupe on `representedURL`, which is the
    /// record's `jsonURL`, so a second Explore on the same run brings the existing
    /// window forward instead of stacking another copy. `isReleasedWhenClosed` stays
    /// false because the SwiftUI hosting view owns state the window must not take
    /// down under it.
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
        guard let record = store.record(for: documentID, kind: kind) else { return false }
        // `NSApp` is an implicitly unwrapped optional that is nil until an
        // application object exists -- which it does not under `swift test`.
        guard let app: NSApplication = NSApp else { return false }

        if let jsonURL = record.jsonURL?.standardizedFileURL,
           let existing = app.windows.first(where: { $0.representedURL?.standardizedFileURL == jsonURL })
        {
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
        window.representedURL = record.jsonURL
        window.minSize = NSSize(width: 960, height: 640)
        window.center()
        window.contentView = NSHostingView(
            rootView: MetadataExplorerView(viewModel: viewModel, store: store)
        )
        window.isReleasedWhenClosed = false
        window.makeKeyAndOrderFront(nil)
        return true
    }

    /// Closes the explorer window showing `jsonURL`, if one is open. Called after a
    /// burn, since the report the window is reading no longer exists.
    @MainActor
    static func closeMetadataExplorerWindow(jsonURL: URL?) {
        guard let target = jsonURL?.standardizedFileURL, let app: NSApplication = NSApp else { return }
        app.windows
            .filter { $0.representedURL?.standardizedFileURL == target }
            .forEach { $0.performClose(nil) }
    }
}
