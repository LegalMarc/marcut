import Foundation

/// Batch orchestration collaborator extracted from `DocumentRedactionViewModel`
/// (`docs/design/view_controller_decomposition.md` §2.1, final slice; issue #111). Owns
/// `processAllDocuments`, `scrubMetadataOnly`, `generateMetadataReportsInPlace`,
/// `needsRedaction`, `stopProcessing`, `retryDocument`/`retryFailedDocuments`/
/// `retryFailedDocumentsHandler`, and the state that drives a document's in-flight lifecycle:
/// `processingTasks` and `activeAttemptTokens`.
///
/// `outputArtifactManager`/`progressMonitor`/`processRunner` are held directly (the same pattern
/// `ProcessRunner` uses for `outputArtifactManager`/`progressMonitor`): all three are themselves
/// already-extracted collaborators with no reach back into this one, so a direct reference is
/// simpler than re-deriving their surface as closures. `pythonBridge` is held directly for the
/// same reason `ProcessRunner` holds it directly. Everything else this collaborator needs from
/// the view model -- the live item list, the runner, `updateState`, and the `batchETA` sink --
/// comes in as a constructor closure, matching every other slice in this design doc.
///
/// `mintAttemptToken`/`isAttemptCurrent`/`registerProcessingTask`/`isProcessingCancelled` are the
/// same seam `ProcessRunner` (#110) already calls through -- only their owner changed, from the
/// view model to here, so `DocumentRedactionViewModel`'s construction of `processRunner` now
/// routes those four closures through `batchCoordinator` instead of `self`.
/// `abandonAttempt(for:)`/`cancelProcessingTask(for:)`/`removeProcessingTask(for:)` are the mirror
/// image: small seams the view model reaches through for the handful of call sites that stay on
/// it (`handleSystemWake`, the `progressMonitor.failItem` closure, `removeDocument`,
/// `finalizeProcessing`) but still need to touch this state now that it lives here.
@MainActor
final class BatchCoordinator {
    private let defaults: UserDefaults
    private let pythonBridge: PythonBridgeService
    private let outputArtifactManager: OutputArtifactManager
    private let progressMonitor: ProgressMonitor
    private let processRunner: ProcessRunner

    private let runnerProvider: () -> (any RedactionRunning)?
    private let itemsProvider: () -> [DocumentItem]
    private let updateState: () -> Void
    /// Writes the view model's `@Published var batchETA` -- reset to `nil` at the start of every
    /// `processAllDocuments` run, since estimates never persist across runs or app launches.
    private let setBatchETA: (TimeInterval?) -> Void
    /// Called once `generateMetadataReportsInPlace` has finished, with the items it
    /// actually ran. The view model decides what to do with that (S2: auto-open the
    /// Metadata Explorer for a single-document run); this collaborator stays out of
    /// window management.
    private let didFinishMetadataReports: ([DocumentItem]) -> Void

    /// Writes the view model's `@Published var hasInFlightProcessingTasks`, the
    /// observable mirror of this object's `processingTasks` (F8).
    private let publishHasInFlightProcessingTasks: (Bool) -> Void

    /// Every other member of this file reads the runner through here, mirroring
    /// `DocumentRedactionViewModel.pythonRunner`/`ProcessRunner.pythonRunner`.
    private var pythonRunner: (any RedactionRunning)? {
        runnerProvider()
    }

    /// Every other member of this file reads the live item list through here, mirroring
    /// `ProcessRunner`'s direct `itemsProvider()` calls.
    private var items: [DocumentItem] {
        itemsProvider()
    }

    private var processingTasks: [UUID: Task<Void, Never>] = [:] {
        didSet {
            // F8: the view model's `isBusyForPythonWork` used to read this dictionary
            // directly, mixing a plain property into a predicate every other term of
            // which was `@Published` -- so a run starting or finishing changed the
            // answer without telling SwiftUI, and the buttons it gates only caught up
            // when something else happened to publish. Every mutation goes through
            // this dictionary, so mirroring it here is the one place that cannot be
            // forgotten by a future caller.
            // N2: through the accessor, not a second copy of `!isEmpty`. It is the
            // definition `DocumentRedactionViewModel.isBusyForPythonWork` documents,
            // and having the mirror re-derive it left two places to change.
            let inFlight = hasInFlightProcessingTasks
            guard inFlight != !oldValue.isEmpty else { return }
            publishHasInFlightProcessingTasks(inFlight)
        }
    }

    /// Identifies the *current* processing attempt for a document, keyed by item id. See
    /// `DocumentRedactionViewModel`'s former doc comment on this property (preserved here) for the
    /// full B1/stale-completion rationale: a fresh token is minted each time
    /// `ProcessRunner.processDocumentWithPythonKit` starts a run, and that run's completion
    /// handler refuses to apply its result if a newer attempt (a retry) has since superseded it,
    /// or the attempt was explicitly abandoned (`stopProcessing`, a heartbeat stall, or a failed
    /// wake health check).
    private var activeAttemptTokens: [UUID: UUID] = [:]

    init(
        defaults: UserDefaults,
        pythonBridge: PythonBridgeService,
        outputArtifactManager: OutputArtifactManager,
        progressMonitor: ProgressMonitor,
        processRunner: ProcessRunner,
        runnerProvider: @escaping () -> (any RedactionRunning)?,
        itemsProvider: @escaping () -> [DocumentItem],
        updateState: @escaping () -> Void,
        setBatchETA: @escaping (TimeInterval?) -> Void,
        didFinishMetadataReports: @escaping ([DocumentItem]) -> Void = { _ in },
        publishHasInFlightProcessingTasks: @escaping (Bool) -> Void = { _ in }
    ) {
        self.defaults = defaults
        self.pythonBridge = pythonBridge
        self.outputArtifactManager = outputArtifactManager
        self.progressMonitor = progressMonitor
        self.processRunner = processRunner
        self.runnerProvider = runnerProvider
        self.itemsProvider = itemsProvider
        self.updateState = updateState
        self.setBatchETA = setBatchETA
        self.didFinishMetadataReports = didFinishMetadataReports
        self.publishHasInFlightProcessingTasks = publishHasInFlightProcessingTasks
    }

    deinit {
        // Clean up all running tasks to prevent memory leaks -- moved verbatim from
        // `DocumentRedactionViewModel.deinit`; `processingTasks` now lives here instead, so it's
        // cleaned up here, on this object's own deinit, the same way `ProgressMonitor` cancels its
        // `heartbeatTasks` on its own deinit rather than the view model reaching across.
        for (_, task) in processingTasks {
            task.cancel()
        }
        processingTasks.removeAll()
    }

    /// Mints a fresh attempt token for `itemId`, stores it in `activeAttemptTokens`, and returns
    /// it. Used by `ProcessRunner.processDocumentWithPythonKit` via the view model's
    /// `processRunner` construction closure.
    func mintAttemptToken(for itemId: UUID) -> UUID {
        let token = UUID()
        activeAttemptTokens[itemId] = token
        return token
    }

    /// Whether `token` is still the current attempt for `itemId` -- `false` means a newer attempt
    /// (a retry) or an explicit abandon has since superseded it. Used by `ProcessRunner`'s
    /// completion handler.
    func isAttemptCurrent(_ itemId: UUID, _ token: UUID) -> Bool {
        activeAttemptTokens[itemId] == token
    }

    /// Cancels any existing processing task for `itemId` and stores `task` as the new one. Used by
    /// `ProcessRunner.processDocumentWithPythonKit`.
    func registerProcessingTask(_ itemId: UUID, _ task: Task<Void, Never>) {
        processingTasks[itemId]?.cancel()
        processingTasks[itemId] = task
    }

    /// Whether any per-document run is still registered.
    ///
    /// F3: the Metadata Explorer's "Re-inspect Scrubbed Output" queues another call
    /// onto the shared FIFO Python worker thread, where it waits behind whatever is
    /// running until the 120 s bridge watchdog fires and reports a failure that was
    /// really just a queue. `DocumentRedactionViewModel.isBusyForPythonWork` reads
    /// this so the action is disabled while a batch is in flight, rather than
    /// accepted and then timed out.
    var hasInFlightProcessingTasks: Bool {
        !processingTasks.isEmpty
    }

    /// Whether the processing task for `itemId` has been cancelled. Used by `ProcessRunner`'s
    /// `cancellationChecker` closure.
    func isProcessingCancelled(_ itemId: UUID) -> Bool {
        processingTasks[itemId]?.isCancelled ?? false
    }

    /// Drops the current attempt token for `itemId` without touching `processingTasks`. Used by
    /// the view model's `progressMonitor.failItem` closure (heartbeat stall),
    /// `handleSystemWake()` (failed wake health check), and `removeDocument` -- all cases where an
    /// attempt is being abandoned rather than completing normally, so a late completion from the
    /// still-wedged underlying call must not be applied.
    func abandonAttempt(for itemId: UUID) {
        activeAttemptTokens.removeValue(forKey: itemId)
    }

    /// Cancels and removes the processing task for `itemId`, if one exists. Returns whether a task
    /// was found, so the view model's `removeDocument` knows whether to also cancel the
    /// Python-side process for that id.
    @discardableResult
    func cancelProcessingTask(for itemId: UUID) -> Bool {
        guard let task = processingTasks[itemId] else { return false }
        task.cancel()
        processingTasks.removeValue(forKey: itemId)
        return true
    }

    /// Removes the (already-completed) processing task entry for `itemId`, without cancelling it.
    /// Used by the view model's `finalizeProcessing`, called once a document's run has already
    /// reached a terminal state.
    func removeProcessingTask(for itemId: UUID) {
        processingTasks.removeValue(forKey: itemId)
    }

    // MARK: - State Management

    func needsRedaction(_ item: DocumentItem, includeRetryItems: Bool = true) -> Bool {
        if item.status == .validDocument {
            return true
        }
        if item.status.canRetry {
            return includeRetryItems
        }
        return false
    }

    // MARK: - Batch Processing

    func processAllDocuments(to destination: URL? = nil, includeRetryItems: Bool = false) async {
        // Clear any lingering cancellation flags from previous operations
        pythonRunner?.clearCancellationRequest()

        // Fresh ETA estimation for every run — never persisted across runs or app launches.
        progressMonitor.batchProcessingStartTimes.removeAll()
        progressMonitor.batchETASamples.removeAll()
        setBatchETA(nil)

        let shouldLog = DebugPreferences.isEnabled()
        let logPath = DebugLogger.shared.logPath
        let timestamp = ISO8601DateFormatter().string(from: Date())
        DebugLogger.shared.log("=== processAllDocuments CALLED ===", component: "DocumentRedactionViewModel")

        if shouldLog {
            // Log all document statuses in a batch to avoid opening the file 1000s of times
            var batchLog = ""
            batchLog.reserveCapacity(items.count * 100)
            batchLog += "[\(timestamp)] Total documents: \(items.count)\n"
            for (index, item) in items.enumerated() {
                batchLog += "[\(timestamp)] Doc \(index): \(item.id.uuidString) - Status: \(item.status)\n"
            }
            let validItems = items.filter { needsRedaction($0, includeRetryItems: includeRetryItems) }
            batchLog += "[\(timestamp)] Valid items for processing: \(validItems.count)\n"

            if let fileHandle = FileHandle(forWritingAtPath: logPath) {
                fileHandle.seekToEndOfFile()
                fileHandle.write(batchLog.data(using: .utf8) ?? Data())
                fileHandle.closeFile()
            }
        }

        var processedIDs = Set<UUID>()

        while let item = items
            .first(where: { needsRedaction($0, includeRetryItems: includeRetryItems) && !processedIDs.contains($0.id)
            })
        {
            guard items.contains(where: { $0.id == item.id }) else {
                DebugLogger.shared.log(
                    "Skipping removed document: \(item.url.lastPathComponent)",
                    component: "DocumentRedactionViewModel"
                )
                continue
            }
            processedIDs.insert(item.id)
            // CRITICAL: Clear any lingering cancellation state before starting new document
            // This prevents race conditions where the previous document's cleanup affects the next
            pythonRunner?.clearCancellationRequest()
            DebugLogger.shared.log(
                "🔄 Cleared cancellation state before processing: \(item.url.lastPathComponent)",
                component: "DocumentRedactionViewModel"
            )

            if Task.isCancelled {
                DebugLogger.shared.log(
                    "processAllDocuments cancelled before processing next item",
                    component: "DocumentRedactionViewModel"
                )
                updateState()
                return
            }

            if shouldLog {
                let itemStartMessage = "[\(timestamp)] Starting processing for: \(item.url.lastPathComponent)\n"
                if let fileHandle = FileHandle(forWritingAtPath: logPath) {
                    fileHandle.seekToEndOfFile()
                    fileHandle.write(itemStartMessage.data(using: .utf8) ?? Data())
                    fileHandle.closeFile()
                }
            }

            guard let resolvedDestination = await outputArtifactManager.resolveOutputDirectory(
                for: item,
                baseDestination: destination,
                isMetadataOperation: false
            ) else {
                let message = "\(item.url.lastPathComponent): \(outputArtifactManager.outputLocationErrorMessage())"
                await MainActor.run {
                    item.status = .failed
                    item.errorMessage = message
                    outputArtifactManager.setReportError(message)
                    updateState()
                }
                continue
            }

            // Await the handle `processDocument` returned, never a fresh lookup in
            // `processingTasks`: `stopProcessing()` clears that dictionary, so a
            // re-read can miss a completion task that is still resolving and let this
            // loop advance into the next document mid-cancellation.
            let completionTask = await processRunner.processDocument(item, destination: resolvedDestination)
            await completionTask?.value


            // Clear cancellation again after document completion to ensure clean state
            pythonRunner?.clearCancellationRequest()
            DebugLogger.shared.log(
                "🔄 Cleared cancellation state after completing: \(item.url.lastPathComponent)",
                component: "DocumentRedactionViewModel"
            )

            if Task.isCancelled {
                DebugLogger.shared.log(
                    "processAllDocuments cancelled during processing",
                    component: "DocumentRedactionViewModel"
                )
                updateState()
                return
            }
        }

        updateState()

        if shouldLog {
            let endMessage = "[\(timestamp)] === processAllDocuments COMPLETED ===\n"
            if let fileHandle = FileHandle(forWritingAtPath: logPath) {
                fileHandle.seekToEndOfFile()
                fileHandle.write(endMessage.data(using: .utf8) ?? Data())
                fileHandle.closeFile()
            }
        }

        // Send completion notification with accurate counts
        let processedItems = items.filter { processedIDs.contains($0.id) }
        let succeeded = processedItems.filter { $0.status == .completed }.count
        let failed = processedItems.filter { $0.status == .failed }.count
        let title = "Redaction Complete"
        let body = "Finished processing \(processedItems.count) document(s). Success: \(succeeded), Failed: \(failed)."
        PermissionManager.shared.sendSystemNotification(title: title, body: body)
    }

    /// Scrub metadata only - no rules or LLM redaction
    /// This is a fast operation that only applies metadata cleaning based on saved preferences
    func scrubMetadataOnly(to destination: URL? = nil, includeRetryItems: Bool = true) async {
        DebugLogger.shared.log("=== scrubMetadataOnly CALLED ===", component: "DocumentRedactionViewModel")

        pythonRunner?.clearCancellationRequest()

        if Task.isCancelled {
            DebugLogger.shared.log("Metadata scrub cancelled before start", component: "DocumentRedactionViewModel")
            return
        }

        let validItems = items.filter { item in
            if item.status.canRetry && !includeRetryItems {
                return false
            }
            let eligibleStatus = item.status == .validDocument || item.status.canRetry || item.status.isComplete
            return eligibleStatus && item.scrubOutputURL == nil
        }

        guard !validItems.isEmpty else {
            DebugLogger.shared.log("No valid items for metadata scrub", component: "DocumentRedactionViewModel")
            return
        }

        for item in validItems {
            if Task.isCancelled {
                DebugLogger.shared.log(
                    "Metadata scrub cancelled while processing queue",
                    component: "DocumentRedactionViewModel"
                )
                await MainActor.run {
                    item.status = .cancelled
                    updateState()
                }
                return
            }
            guard let resolvedDestination = await outputArtifactManager.resolveOutputDirectory(
                for: item,
                baseDestination: destination,
                isMetadataOperation: true
            ) else {
                let message = "\(item.url.lastPathComponent): \(outputArtifactManager.outputLocationErrorMessage())"
                await MainActor.run {
                    item.status = .failed
                    item.errorMessage = message
                    outputArtifactManager.setMetadataReportError(message, needsPermissionRetry: true, item: item)
                    updateState()
                }
                continue
            }

            await processRunner.scrubDocumentMetadataOnly(item, destination: resolvedDestination)
        }

        // Coverage gap E: compare the identifiers of everything this run scrubbed.
        if let runner = pythonRunner {
            _ = await processRunner.applyBatchLineage(
                for: validItems.filter { $0.status == .completed }, kind: .scrub, runner: runner
            )
        }

        updateState()

        // Send completion notification
        let succeeded = items.filter { $0.status == .completed }.count
        PermissionManager.shared.sendSystemNotification(
            title: "Metadata Scrub Complete",
            body: "Scrubbed metadata from \(succeeded) document(s)."
        )
    }

    /// Generate metadata-only reports without modifying documents.
    /// This captures the "before" view for compliance/preview and writes to the app cache.
    func generateMetadataReportsInPlace(destination: URL? = nil) async {
        DebugLogger.shared.log("=== metadataReportOnly IN-PLACE CALLED ===", component: "DocumentRedactionViewModel")
        outputArtifactManager.clearMetadataReportError()

        pythonRunner?.clearCancellationRequest()

        if Task.isCancelled {
            DebugLogger.shared.log("Metadata report cancelled before start", component: "DocumentRedactionViewModel")
            return
        }

        let validItems = items.filter { item in
            let eligibleStatus = item.status == .validDocument || item.status == .completed || item.status.canRetry
            let hasMetadataReport = item.metadataReportOutputURL != nil || item.metadataReportHTMLOutputURL != nil
            return eligibleStatus && !hasMetadataReport
        }

        guard !validItems.isEmpty else {
            DebugLogger.shared.log("No valid items for metadata report", component: "DocumentRedactionViewModel")
            return
        }

        let metadataSettings = MetadataCleaningSettings.load(defaults: defaults)
        processRunner.applyMetadataSettingsEnvironment(metadataSettings, context: "report only")

        guard let runner = pythonRunner else {
            DebugLogger.shared.log(
                "❌ Python runtime unavailable for metadata report",
                component: "DocumentRedactionViewModel"
            )
            await MainActor.run {
                outputArtifactManager.setMetadataReportError(
                    "Metadata reports are unavailable until the AI engine finishes starting.",
                    needsPermissionRetry: false
                )
            }
            return
        }

        for item in validItems {
            if Task.isCancelled {
                DebugLogger.shared.log(
                    "Metadata report cancelled while processing queue",
                    component: "DocumentRedactionViewModel"
                )
                await MainActor.run {
                    item.status = .cancelled
                    updateState()
                }
                return
            }
            if !item.ensureFileAccess() {
                let message = "\(item.url.lastPathComponent): Document not accessible. Re-add the file and try again."
                await MainActor.run {
                    item.errorMessage = message
                    outputArtifactManager.setMetadataReportError(message, needsPermissionRetry: false, item: item)
                    updateState()
                }
                continue
            }
            await processRunner.generateMetadataReport(for: item, runner: runner, destination: destination)
            await MainActor.run {
                updateState()
            }
        }

        // Coverage gap E: compare the identifiers of everything this run inspected.
        _ = await processRunner.applyBatchLineage(
            for: validItems.filter { $0.metadataReportOutputURL != nil }, kind: .inspect, runner: runner
        )

        updateState()
        didFinishMetadataReports(validItems)
    }

    func stopProcessing() {
        if !processingTasks.isEmpty, let runner = pythonRunner {
            runner.cancelCurrentOperation(source: "stopProcessing_userStop")
        }
        // Cancel all running tasks
        for (id, task) in processingTasks {
            task.cancel()
            pythonBridge.cancelProcess(for: id)
            // Also cancel any ongoing model download
            pythonBridge.cancelModelDownload()

            // Update document status and release security scope
            if let item = items.first(where: { $0.id == id }) {
                item.status = .cancelled
                item.cleanupProgressAnimations()
                item.releaseSecurityScope()
            }
            // A wedged underlying call can only be abandoned, not killed (see
            // `PythonBridgeError`), so its completion may still fire after this point.
            // Dropping the attempt token here ensures that late result is ignored rather than
            // silently overwriting the `.cancelled` status set above.
            activeAttemptTokens.removeValue(forKey: id)
        }
        processingTasks.removeAll()

        progressMonitor.cancelAllHeartbeats()
        pythonRunner?.clearCancellationRequest()
        updateState()
        progressMonitor.updateBatchETA()
    }

    func retryDocument(_ item: DocumentItem, destination: URL? = nil, operation: DocumentOperation) {
        // Belt-and-braces (N1): the per-row Retry button is disabled whenever
        // `hasProcessingDocuments` is true, but this guard is the real backstop -- it protects
        // against any caller (a future UI path, `retryFailedDocuments`, a test) reaching this
        // method while a batch inspect/scrub/redact is already in flight on a *different* item.
        // Without it, a redaction queued here would race a concurrent inspect/scrub-only call on
        // the shared FIFO Python worker thread for the reason N1 describes. Items freshly marked
        // `.failed` by `retryFailedDocuments`'s own loop are not `.processing` yet at this point
        // (their retry `Task`s haven't started), so this does not block that existing multi-retry
        // behavior.
        guard !items.contains(where: { $0.status.isProcessing }) else {
            DebugLogger.shared.log(
                "⛔️ Retry ignored while another document is processing: \(item.url.lastPathComponent)",
                component: "BatchCoordinator"
            )
            return
        }
        item.errorMessage = nil
        Task { [weak self, weak item] in
            guard let self, let item else { return }
            guard let resolvedDestination = await self.outputArtifactManager.resolveOutputDirectory(
                for: item,
                baseDestination: destination,
                isMetadataOperation: operation == .scrub
            ) else {
                let message = "\(item.url.lastPathComponent): \(self.outputArtifactManager.outputLocationErrorMessage())"
                await MainActor.run {
                    item.status = .failed
                    item.errorMessage = message
                    self.outputArtifactManager.setOutputAccessError(
                        message,
                        isMetadataOperation: operation == .scrub,
                        needsPermissionRetry: true
                    )
                    self.updateState()
                }
                return
            }
            switch operation {
            case .scrub:
                await self.processRunner.scrubDocumentMetadataOnly(item, destination: resolvedDestination)
                if item.status == .completed {
                    if self.outputArtifactManager.outputSaveLocationPreference == .sameAsOriginal {
                        await self.scrubMetadataOnly(to: nil, includeRetryItems: false)
                    } else {
                        await self.scrubMetadataOnly(to: resolvedDestination, includeRetryItems: false)
                    }
                }
            case .redaction:
                let completionTask = await self.processRunner.processDocument(
                    item, destination: resolvedDestination
                )
                await completionTask?.value

                if item.status == .completed {
                    if self.outputArtifactManager.outputSaveLocationPreference == .sameAsOriginal {
                        await self.processAllDocuments(to: nil, includeRetryItems: false)
                    } else {
                        await self.processAllDocuments(to: resolvedDestination, includeRetryItems: false)
                    }
                }
            }
        }
        updateState()
    }

    /// Test-only injection point: when set, `retryFailedDocuments` calls this instead of
    /// dispatching the real `retryDocument` processing, so tests can assert on exactly
    /// which items were re-queued without a live Python runtime.
    var retryFailedDocumentsHandler: ((DocumentItem, URL?, DocumentOperation) -> Void)?

    /// Re-queues only the documents currently marked `.failed`, reusing whatever settings/
    /// operation/destination were active for each document's original run. Documents with any
    /// other status (including `.completed` and `.cancelled`) are left untouched.
    func retryFailedDocuments(destination: URL? = nil) {
        let failedItems = items.filter { $0.status == .failed }
        guard !failedItems.isEmpty else { return }

        for item in failedItems {
            let operation = item.lastOperation ?? .redaction
            let itemDestination = destination ?? item.lastDestinationURL
            if let handler = retryFailedDocumentsHandler {
                handler(item, itemDestination, operation)
            } else {
                retryDocument(item, destination: itemDestination, operation: operation)
            }
        }
    }
}
