import AppKit
import SwiftUI

extension DocumentRedactionViewModel {
    /// Kinds worth exploring, most specific first: a scrub inventory (which has both
    /// package sides) beats an inspect one, and the S4 verification re-inspection
    /// beats both once it exists.
    private static let explorerKindPreference: [MetadataInventoryStore.Kind] = [
        .postScrubInspect, .scrub, .inspect,
    ]

    /// The record kind the Explore action opens for this item, or `nil` when the
    /// item has no inventory at all (which is what the buttons gate on).
    func explorableInventoryKind(for item: DocumentItem) -> MetadataInventoryStore.Kind? {
        Self.explorerKindPreference.first { item.inventoryHeaders[$0] != nil }
    }

    func canExploreMetadata(_ item: DocumentItem) -> Bool {
        explorableInventoryKind(for: item) != nil
    }

    /// The single item an "Explore" button with no row context should open, or `nil`
    /// when zero or more than one document has an inventory.
    var soleExplorableItem: DocumentItem? {
        let candidates = items.filter { canExploreMetadata($0) }
        return candidates.count == 1 ? candidates.first : nil
    }

    /// Whether a single-document Extract Metadata run should open the explorer when
    /// it finishes. Defaults to true; a batch never auto-opens regardless.
    var autoOpenMetadataExplorer: Bool {
        defaults.object(forKey: DefaultsKey.autoOpenMetadataExplorer.key) as? Bool ?? true
    }

    /// Opens the Metadata Explorer for `item`, wiring every outward action to the
    /// collaborators that already own it.
    @discardableResult
    func openMetadataExplorer(_ item: DocumentItem, kind: MetadataInventoryStore.Kind? = nil) -> Bool {
        guard let resolvedKind = kind ?? explorableInventoryKind(for: item) else { return false }
        return LifecycleUtils.openMetadataExplorerWindow(
            documentID: item.id,
            kind: resolvedKind,
            documentName: item.url.lastPathComponent,
            store: metadataInventoryStore,
            actions: makeExplorerActions(for: item, kind: resolvedKind)
        )
    }

    /// Shows one inventory record in its explorer window, through the injectable
    /// `presentInventoryWindow` seam when a test installed one.
    @discardableResult
    func presentInventory(_ item: DocumentItem, kind: MetadataInventoryStore.Kind) -> Bool {
        if let presentInventoryWindow {
            return presentInventoryWindow(item, kind)
        }
        return openMetadataExplorer(item, kind: kind)
    }

    /// The explorer's outward edges. Everything here already existed for the HTML
    /// report; the explorer reuses it rather than growing a second path to disk.
    func makeExplorerActions(
        for item: DocumentItem,
        kind: MetadataInventoryStore.Kind
    ) -> ExplorerActions {
        ExplorerActions(
            openHTMLReport: { [weak self, weak item] in
                guard let self, let item else { return }
                _ = self.openMetadataReport(item)
            },
            saveHTMLReport: { [weak self, weak item] in
                guard let self, let item else { return }
                _ = self.saveMetadataReport(item)
            },
            shareHTMLReport: { [weak self, weak item] in
                guard let self, let item else { return }
                self.shareMetadataReportWithDisclosure(item, kind: kind)
            },
            exportJSON: { [weak self, weak item] in
                guard let self, let item else { return }
                self.exportInventoryJSON(item, kind: kind)
            },
            burn: { [weak self, weak item] in
                guard let self, let item else { return }
                self.confirmBurnInventoryReport(item, kind: kind)
            },
            jumpToSetting: { [weak self] key in
                self?.jumpToMetadataSetting(key) ?? false
            },
            copy: { text in
                guard !text.isEmpty else { return }
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(text, forType: .string)
            },
            scrubWithRecommendedSettings: { [weak self, weak item] settings, persist in
                guard let self, let item else { return }
                Task { @MainActor in
                    // Persisting is the user's explicit checkbox, but it waits for the
                    // run to have completed -- `startMetadataScrub` awaits the scrub
                    // itself, so this resumes once the run has started and finished,
                    // failed or not (F3, S7 review). It used to happen first, so a
                    // scrub the busy gate refused outright still changed the user's
                    // saved settings on their behalf -- a side effect from an action
                    // that did nothing. A run that started and then failed still
                    // persists: they asked to keep these settings, and the attempt was
                    // real.
                    let started = await self.startMetadataScrub(for: item, overridingSettings: settings)
                    guard started, persist else { return }
                    settings.save(defaults: self.defaults)
                }
            },
            currentMetadataSettings: { [weak self] in
                guard let self else { return .default }
                return MetadataCleaningSettings.load(defaults: self.defaults)
            },
            reportDirectory: { [weak self] in
                self?.metadataInventoryStore.record(for: item.id, kind: kind)?
                    .jsonURL?.deletingLastPathComponent()
            },
            revealInFinder: { url in
                // Reveal, never open. `NSWorkspace.shared.open` would hand a file that
                // came out of an untrusted document to whatever application claims its
                // type; the explorer's security invariants forbid it outright.
                NSWorkspace.shared.activateFileViewerSelecting([url])
            },
            scrubbedOutputURL: { [weak self] in
                guard let self,
                      let url = self.metadataInventoryStore.record(for: item.id, kind: kind)?.scrubbedOutputURL,
                      FileAccessCoordinator.shared.canAccessFile(at: url)
                else { return nil }
                return url
            },
            reinspectScrubbedOutput: { [weak self, weak item] in
                guard let self, let item,
                      let url = self.metadataInventoryStore.record(for: item.id, kind: kind)?.scrubbedOutputURL,
                      FileAccessCoordinator.shared.canAccessFile(at: url),
                      let runner = self.runnerProvider()

                else { return false }
                let ok = await self.processRunner.generateMetadataReport(
                    forFileAt: url,
                    item: item,
                    kind: .postScrubInspect,
                    runner: runner
                )
                // F2: a re-inspection used to succeed silently. Its Verification
                // record was reachable only by going back to the document row and
                // pressing Explore again, so the reader stayed on the report they
                // had already read and the whole point of the action -- seeing
                // whether the scrub actually removed what it claimed -- was one
                // undiscoverable step away. On success the explorer opens (or
                // re-fronts, `openMetadataExplorerWindow` dedupes on the record's
                // represented URL) the window for that record.
                if ok {
                    self.presentInventory(item, kind: .postScrubInspect)
                }
                return ok
            },
            isAppBusy: { [weak self] in
                self?.isBusyForPythonWork ?? true
            }
        )
    }

    /// Opens the explorer for a single-document Extract Metadata run, behind
    /// `DefaultsKey.autoOpenMetadataExplorer` (default on).
    ///
    /// A batch never auto-opens: a dozen windows appearing at the end of a batch run
    /// is not a feature, and there is no "the" document to pick.
    func autoOpenExplorerAfterMetadataReports(_ processedItems: [DocumentItem]) {
        guard autoOpenMetadataExplorer, processedItems.count == 1, let item = processedItems.first else { return }
        guard canExploreMetadata(item) else { return }
        openMetadataExplorer(item)
    }

    // MARK: - Actions

    /// Share behind the same disclosure confirmation `ReportViewer` shows, with the
    /// same copy: an inventory report can contain original document text.
    func shareMetadataReportWithDisclosure(_ item: DocumentItem, kind: MetadataInventoryStore.Kind) {
        guard let record = metadataInventoryStore.record(for: item.id, kind: kind),
              let url = record.htmlURL ?? record.jsonURL,
              FileManager.default.fileExists(atPath: url.path)
        else {
            outputArtifactManager.setMetadataReportError(
                "The metadata report file is no longer available.",
                needsPermissionRetry: false,
                item: item
            )
            return
        }

        let alert = NSAlert()
        alert.messageText = "Report May Contain Original Text"
        alert.informativeText = "Audit and metadata reports may include original detected text, filenames, "
            + "document metadata, and forensic artifacts. Share or print only to approved destinations."
        alert.addButton(withTitle: "Continue")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }

        let picker = NSSharingServicePicker(items: [url])
        if let view = (NSApp as NSApplication?)?.keyWindow?.contentView {
            picker.show(relativeTo: .zero, of: view, preferredEdge: .minY)
        } else {
            NSWorkspace.shared.activateFileViewerSelecting([url])
        }
    }

    /// Byte-copies the inventory JSON to a location the user picks. A byte copy, not
    /// a re-serialization: the file on disk is what Python validated and wrote, and
    /// an exported copy that differs from it would be worthless as evidence.
    func exportInventoryJSON(_ item: DocumentItem, kind: MetadataInventoryStore.Kind) {
        guard let jsonURL = metadataInventoryStore.record(for: item.id, kind: kind)?.jsonURL,
              FileManager.default.fileExists(atPath: jsonURL.path)
        else {
            outputArtifactManager.setMetadataReportError(
                "The metadata inventory file is no longer available.",
                needsPermissionRetry: false,
                item: item
            )
            return
        }

        let panel = NSSavePanel()
        panel.nameFieldStringValue = "\(item.url.deletingPathExtension().lastPathComponent) metadata.json"
        panel.allowedContentTypes = [.json]
        panel.canCreateDirectories = true
        guard panel.runModal() == .OK, let destination = panel.url else { return }

        do {
            if FileManager.default.fileExists(atPath: destination.path) {
                try FileManager.default.removeItem(at: destination)
            }
            try FileManager.default.copyItem(at: jsonURL, to: destination)
            Self.makeSensitiveReportFilePrivate(destination)
        } catch {
            outputArtifactManager.setMetadataReportError(
                "Could not export the inventory JSON: \(error.localizedDescription)",
                needsPermissionRetry: false,
                item: item
            )
        }
    }

    /// Burn confirmation with the report viewer's exact copy, then the shared
    /// `ReportBurner` plus the explorer's own cleanup: evict the store record, clear
    /// the row's headers and report URLs, and close the explorer window.
    func confirmBurnInventoryReport(_ item: DocumentItem, kind: MetadataInventoryStore.Kind) {
        let alert = NSAlert()
        alert.messageText = "Burn Report?"
        alert.informativeText = "This permanently deletes the report files (HTML/JSON and extracted binaries)."
        alert.alertStyle = .critical
        alert.addButton(withTitle: "Burn")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        burnInventoryReport(item, kind: kind)
    }

    /// The burn itself, separated from its confirmation so it is testable without a
    /// modal.
    @discardableResult
    func burnInventoryReport(_ item: DocumentItem, kind: MetadataInventoryStore.Kind) -> Bool {
        guard let record = metadataInventoryStore.record(for: item.id, kind: kind) else { return false }
        let anchorURL = record.jsonURL ?? record.htmlURL

        let binaryURLs = record.jsonURL.map(ReportBurner.collectBinaryExportURLs(from:)) ?? []
        for url in [record.jsonURL, record.htmlURL].compactMap({ $0 }) {
            for related in ReportBurner.reportRelatedFiles(for: url) {
                try? ReportBurner.secureEraseFile(at: related)
            }
        }
        for url in binaryURLs {
            try? ReportBurner.secureEraseFile(at: url)
        }
        if let anchorURL {
            ReportBurner.secureEraseForensicExplorerDirectory(besideReportAt: anchorURL)
            ReportBurner.cleanupBinaryExportsDirectory(for: anchorURL)
        }

        metadataInventoryStore.evict(MetadataInventoryStore.RecordID(documentID: item.id, kind: kind))
        item.inventoryHeaders = metadataInventoryStore.headers(for: item.id)
        item.metadataReportOutputURL = nil
        item.metadataReportHTMLOutputURL = nil
        if kind == .scrub {
            item.scrubReportOutputURL = nil
            item.scrubReportHTMLOutputURL = nil
        }
        LifecycleUtils.closeMetadataExplorerWindow(documentID: item.id, kind: kind)
        updateState()
        return true
    }

    /// Runs a metadata-only scrub of one document with settings that are not the
    /// user's saved ones (the explorer's recommendation), without persisting them.
    ///
    /// Separate from `BatchCoordinator.scrubMetadataOnly`, which is the batch entry
    /// point: it walks every eligible item, loads the saved settings itself and has
    /// no way to say "this document, these settings, this once". Both end at the
    /// same `ProcessRunner.scrubDocumentMetadataOnly`.
    ///
    /// Gated on `isBusyForPythonWork` for the same reason the re-inspect action is
    /// (F3): everything Python runs on one FIFO worker thread, and a scrub queued
    /// behind a batch would sit there until the bridge watchdog reported a timeout
    /// that was really just a queue.
    @discardableResult
    func startMetadataScrub(
        for item: DocumentItem,
        overridingSettings: MetadataCleaningSettings?
    ) async -> Bool {
        guard !isBusyForPythonWork else { return false }
        guard let destination = await outputArtifactManager.resolveOutputDirectory(
            for: item,
            baseDestination: nil,
            isMetadataOperation: true
        ) else {
            failMetadataScrub(
                item,
                message: "\(item.url.lastPathComponent): \(outputArtifactManager.outputLocationErrorMessage())",
                needsPermissionRetry: true
            )
            return false
        }
        await metadataScrubResolutionHook?()
        // N2: the busy gate above was checked before an `await`, so it only described the
        // app as it was when the menu item was clicked. `resolveOutputDirectory` suspends
        // (under the Downloads preference it awaits a file-access grant), and a batch or a
        // second explorer scrub starting in that window would pass its own entry check while
        // this one was suspended -- both then queue on the single FIFO Python worker thread,
        // where the second sits until the bridge watchdog reports a failure that is really a
        // queue. Re-checked on the near side of the call, the same way S4's F3 re-checks
        // re-inspect at the click.
        //
        // F3 (S7 review): this bail used to be silent, and every caller discards the
        // returned flag, so the user clicked Scrub and nothing at all happened. It
        // reports through the same item-error path the resolution failure above uses.
        guard !isBusyForPythonWork else {
            failMetadataScrub(
                item,
                message: "\(item.url.lastPathComponent): Marcut became busy with another document; "
                    + "try the scrub again.",
                needsPermissionRetry: false
            )
            return false
        }
        await processRunner.scrubDocumentMetadataOnly(
            item,
            destination: destination,
            overridingSettings: overridingSettings
        )
        updateState()
        return true
    }

    /// The one way `startMetadataScrub` reports a run that never reached Python:
    /// the item goes to `.failed` with the reason, and the metadata-report error
    /// banner carries the same text so it is visible without opening the row.
    private func failMetadataScrub(_ item: DocumentItem, message: String, needsPermissionRetry: Bool) {
        item.status = .failed
        item.errorMessage = message
        outputArtifactManager.setMetadataReportError(
            message, needsPermissionRetry: needsPermissionRetry, item: item
        )
        updateState()
    }

    /// Opens Settings focused on one metadata setting. Returns false when this build
    /// has no such setting, which is the explorer's cue to say so.
    ///
    /// `openSettings` is injected so the mapping is testable without an `NSApp`:
    /// `swift test` runs without a real application object, and the AppKit selector
    /// send is not what this method is interesting for.
    @discardableResult
    func jumpToMetadataSetting(
        _ pythonKey: String,
        openSettings: (@MainActor () -> Void)? = nil
    ) -> Bool {
        guard MetadataCleaningSettings.field(forPythonKey: pythonKey) != nil else { return false }
        pendingMetadataSettingFocus = pythonKey
        if let openSettings {
            openSettings()
        } else {
            LifecycleUtils.openSettingsWindow()
        }
        return true
    }
}
