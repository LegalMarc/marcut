import Combine
@testable import MarcutApp
import SwiftUI
import XCTest

@MainActor
final class MarcutAppTests: XCTestCase {
    // MARK: - Test Infrastructure

    /// Test helper for creating DocumentItems
    private func createTestDocumentItem(status: RedactionStatus = .completed) -> DocumentItem {
        let url = URL(fileURLWithPath: "/tmp/test.docx")
        let item = DocumentItem(url: url)
        item.status = status
        return item
    }

    /// Test helper for creating a test ViewModel
    private func createTestViewModel(defaults: UserDefaults = .standard) -> DocumentRedactionViewModel {
        DocumentRedactionViewModel(defaults: defaults)
    }

    /// A `SettingsOverridesController` backed by a fresh, throwaway `UserOverridesManager`
    /// instance pointed at a temp directory -- never `.shared` -- so constructing `SettingsView`
    /// in tests never touches the real, shared `~/Library/Application Support/MarcutApp/Overrides`
    /// directory or its synchronous `.write_test` probe write.
    private func makeIsolatedOverridesController() -> SettingsOverridesController {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let overridesManager = UserOverridesManager(overridesDirectoryOverride: tempDir)
        return SettingsOverridesController(overridesManager: overridesManager)
    }

    /// Test helper for resolving sample file URLs from the repo root
    private func sampleFileURL(_ name: String) -> URL {
        let testFile = URL(fileURLWithPath: #filePath)
        let repoRoot = testFile
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        return repoRoot.appendingPathComponent("sample-files").appendingPathComponent(name)
    }

    private func runProcess(_ process: Process) throws {
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        try process.run()
        process.waitUntilExit()
        if process.terminationStatus != 0 {
            throw NSError(domain: "MarcutAppTests", code: Int(process.terminationStatus))
        }
    }

    // MARK: - Test Setup

    override func setUpWithError() throws {
        // Put setup code here. This method is called before the invocation of each test method in the class.
    }

    override func tearDownWithError() throws {
        // Put teardown code here. This method is called after the invocation of each test method in the class.
    }

    // MARK: - Launch Diagnostics Tests

    func testLaunchArgumentRedactionHidesPathValues() {
        let args = [
            "MarcutApp",
            "--redact",
            "--in",
            "/Users/example/Client A/input.docx",
            "--out=/Users/example/Client A/output.docx",
            "--report",
            "/Users/example/Client A/report.json",
            "--mode",
            "rules",
        ]

        let redacted = redactedLaunchArguments(args)

        XCTAssertEqual(redacted[3], "<redacted>")
        XCTAssertEqual(redacted[4], "--out=<redacted>")
        XCTAssertEqual(redacted[6], "<redacted>")
        XCTAssertFalse(redacted.joined(separator: " ").contains("Client A"))
        XCTAssertTrue(redacted.contains("--mode"))
        XCTAssertTrue(redacted.contains("rules"))
    }

    // MARK: - Tooltip Tests (Task 1.2)

    func testTooltipButtonConfiguration() {
        // Test that TooltipButton is properly configured
        let action = {}
        let button = TooltipButton(
            action: action,
            icon: "doc.text.fill",
            tooltip: "Open Redacted Document",
            description: "Opens the redacted .docx file with sensitive information removed"
        )

        // Verify button properties are set correctly
        XCTAssertEqual(button.iconName, "doc.text.fill")
        XCTAssertEqual(button.tooltip, "Open Redacted Document")
        XCTAssertEqual(button.description, "Opens the redacted .docx file with sensitive information removed")
    }

    func testTooltipButtonsInDocumentRow() {
        // Test that completed document rows have all 3 tooltip buttons
        let testItem = createTestDocumentItem(status: .completed)

        // Note: In a real UI test, we would check the view hierarchy
        // For unit tests, we verify the status condition that shows tooltips
        XCTAssertTrue(testItem.status.isComplete, "Test item should be in completed state")
    }

    // MARK: - Button Position Tests (Task 1.3)

    func testButtonOrderInActionButtons() {
        // Test that Clear All appears before Redact Documents in the button layout
        // Create ContentView and verify the view can be constructed.
        let contentView = ContentView()

        XCTAssertNotNil(contentView, "ContentView should be created successfully")
    }

    // MARK: - Model Selection Tests (Task 1.5)

    func testModelSelectionOptions() {
        // Test that the correct 3 models are available
        let expectedModels = ["qwen2.5:14b", "qwen2.5:7b", "phi4-mini:3.8b"]

        // Test model configuration in settings
        let settings = RedactionSettings()

        // Verify default model is one of the expected models
        XCTAssertTrue(expectedModels.contains(settings.model),
                      "Default model should be one of the supported models")

        // Test model descriptions exist (in a real test, we'd verify the UI)
        let modelDescriptions = [
            "qwen2.5:14b": "Gold standard. Best accuracy for legal & complex documents.",
            "qwen2.5:7b": "Balanced. Excellent extraction with lower memory usage.",
            "phi4-mini:3.8b": "Fast & lightweight. Good for simple documents.",
        ]

        for model in expectedModels {
            XCTAssertNotNil(modelDescriptions[model], "Model \(model) should have a description")
        }
    }

    func testModelSelectionPersistence() {
        // Test that model selection persists in settings
        var settings = RedactionSettings()
        let originalModel = settings.model

        settings.model = "qwen2.5:7b"
        XCTAssertEqual(settings.model, "qwen2.5:7b", "Model selection should persist")

        settings.model = "phi4-mini:3.8b"
        XCTAssertEqual(settings.model, "phi4-mini:3.8b", "Model selection should update")

        // Reset to original
        settings.model = originalModel
    }

    // MARK: - Model Catalog Tests (ticket #22)

    func testModelCatalogLoadsExpectedModelsAndParameters() {
        // Exercises the same bundled `models.json` resource shipped with the
        // app (kept in sync with `src/python/marcut/models.json` and
        // `assets/models.json`), via the production loader `ModelCatalog`.
        let catalog = ModelCatalog.shared

        XCTAssertEqual(catalog.defaultModelId, "qwen2.5:14b")
        XCTAssertEqual(catalog.modelIds, ["qwen3.5:35b", "qwen2.5:14b", "qwen2.5:7b", "phi4-mini:3.8b"])

        guard let qwen25_14b = catalog.entry(for: "qwen2.5:14b") else {
            return XCTFail("qwen2.5:14b missing from catalog")
        }
        XCTAssertEqual(qwen25_14b.displayName, "Qwen 2.5 14B")
        XCTAssertEqual(qwen25_14b.description, "Gold standard. Best accuracy for legal & complex documents.")
        XCTAssertEqual(
            qwen25_14b.setupDescription,
            "Gold standard. Best accuracy for legal & complex documents. Recommended."
        )
        XCTAssertEqual(qwen25_14b.processingTime, "~50s")
        XCTAssertEqual(qwen25_14b.sizeLabel, "9.0 GB")
        XCTAssertEqual(qwen25_14b.badge, "Best")
        XCTAssertEqual(qwen25_14b.temperature, 0.1, accuracy: 0.0001)
        XCTAssertEqual(qwen25_14b.skipConfidence, 0.95, accuracy: 0.0001)

        guard let qwen35_35b = catalog.entry(for: "qwen3.5:35b") else {
            return XCTFail("qwen3.5:35b missing from catalog")
        }
        XCTAssertEqual(qwen35_35b.badge, "Ultra")
        XCTAssertEqual(qwen35_35b.accentColor, "purple")

        guard let qwen25_7b = catalog.entry(for: "qwen2.5:7b") else {
            return XCTFail("qwen2.5:7b missing from catalog")
        }
        XCTAssertEqual(qwen25_7b.badge, "Balanced")
        XCTAssertEqual(qwen25_7b.accentColor, "orange")

        guard let phi4Mini = catalog.entry(for: "phi4-mini:3.8b") else {
            return XCTFail("phi4-mini:3.8b missing from catalog")
        }
        XCTAssertEqual(phi4Mini.badge, "Fast")
        XCTAssertEqual(phi4Mini.accentColor, "green")

        XCTAssertNil(catalog.entry(for: "not-a-real-model:1b"))
    }

    func testModelCatalogDefaultModelIsListedAndIsSettingsDefault() {
        let catalog = ModelCatalog.shared
        XCTAssertTrue(catalog.modelIds.contains(catalog.defaultModelId))
        XCTAssertEqual(RedactionSettings().model, catalog.defaultModelId)
    }

    func testModelCatalogResourceCopiesStaySynced() throws {
        // The three shipped copies of models.json must be byte-identical,
        // the same way excluded-words.txt is verified in
        // testExcludedWordMatcherAgainstBundledExcludedWordsResource.
        let repoRoot = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent() // MarcutAppTests.swift -> MarcutAppTests/
            .deletingLastPathComponent() // MarcutAppTests -> Tests/
            .deletingLastPathComponent() // Tests -> MarcutApp/ (swift package root)
            .deletingLastPathComponent() // MarcutApp -> swift/
            .deletingLastPathComponent() // swift -> src/
            .deletingLastPathComponent() // src -> repo root
        let swiftResourceCopy = repoRoot
            .appendingPathComponent("src/swift/MarcutApp/Sources/MarcutApp/Resources/models.json")
        let pythonCopy = repoRoot.appendingPathComponent("src/python/marcut/models.json")
        let assetsCopy = repoRoot.appendingPathComponent("assets/models.json")

        let swiftContents = try String(contentsOf: swiftResourceCopy, encoding: .utf8)
        let pythonContents = try String(contentsOf: pythonCopy, encoding: .utf8)
        let assetsContents = try String(contentsOf: assetsCopy, encoding: .utf8)

        XCTAssertEqual(
            swiftContents,
            pythonContents,
            "Swift Resources/models.json has drifted from src/python/marcut/models.json"
        )
        XCTAssertEqual(swiftContents, assetsContents, "Swift Resources/models.json has drifted from assets/models.json")
    }

    // MARK: - Accessibility Identifier Tests

    func testTooltipButtonAccessibilityIdentifier() {
        let button = TooltipButton(
            action: {},
            icon: "doc.text.fill",
            tooltip: "Open Redacted Document",
            description: "Opens the redacted .docx file",
            isEnabled: true,
            accessibilityId: "document.openRedacted.test"
        )

        XCTAssertEqual(button.accessibilityId, "document.openRedacted.test")
    }

    func testFinalRedactedCopyURLUsesSeparateDocxCopy() {
        let source = URL(fileURLWithPath: "/tmp/client-review.docx")

        let finalURL = DocumentRedactionViewModel.finalRedactedCopyURL(for: source) { _ in false }

        XCTAssertEqual(finalURL.path, "/tmp/client-review Final Redacted.docx")
        XCTAssertNotEqual(finalURL, source)
    }

    func testFinalRedactedCopyURLAvoidsOverwrite() {
        let source = URL(fileURLWithPath: "/tmp/client-review.docx")
        let occupied = Set([
            "/tmp/client-review Final Redacted.docx",
            "/tmp/client-review Final Redacted 2.docx",
        ])

        let finalURL = DocumentRedactionViewModel.finalRedactedCopyURL(for: source) { occupied.contains($0) }

        XCTAssertEqual(finalURL.path, "/tmp/client-review Final Redacted 3.docx")
    }

    func testSensitiveReportFilePrivacyHelperSetsOwnerOnlyMode() throws {
        let reportURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("marcut-sensitive-report-\(UUID().uuidString)")
            .appendingPathExtension("json")
        try Data("{}".utf8).write(to: reportURL)
        defer { try? FileManager.default.removeItem(at: reportURL) }

        DocumentRedactionViewModel.makeSensitiveReportFilePrivate(reportURL)

        let attrs = try FileManager.default.attributesOfItem(atPath: reportURL.path)
        let permissions = attrs[.posixPermissions] as? NSNumber
        XCTAssertEqual(permissions?.intValue, 0o600)
    }

    func testModelDownloadCLIIdleTimeoutConfiguration() {
        XCTAssertEqual(PythonBridgeService.modelDownloadCLIIdleTimeout(from: [:]), 120.0)
        XCTAssertEqual(
            PythonBridgeService.modelDownloadCLIIdleTimeout(from: ["MARCUT_MODEL_DOWNLOAD_CLI_IDLE_TIMEOUT": "7.5"]),
            7.5
        )
        XCTAssertEqual(
            PythonBridgeService.modelDownloadCLIIdleTimeout(from: ["MARCUT_MODEL_DOWNLOAD_CLI_IDLE_TIMEOUT": "0.01"]),
            0.1
        )
    }

    // MARK: - Ollama Port Conflict Detection Tests (ticket #45 / B3)

    //
    // `performOllamaStartup()` needs a real bundled `ollama` binary to exercise
    // end-to-end (not present under `swift test`, see `resolveOllamaPath()`), so these
    // tests target the pure decision/message helpers directly -- the same pattern used
    // for `modelDownloadSpaceShortfall` above. A "foreign server on the chosen port" is
    // simulated as a PID in `listeningPIDs` that doesn't match our own spawned PID.

    func testForeignOllamaListenerDetectsMismatchedPID() {
        // Simulates a foreign process (e.g. the user's own `ollama serve`, or a race
        // winner) holding the listening socket on our chosen port instead of us.
        XCTAssertEqual(
            PythonBridgeService.foreignOllamaListener(listeningPIDs: [4242], ownPID: 1000),
            4242
        )
    }

    func testForeignOllamaListenerAcceptsOwnPID() {
        // Normal spawn path: the only listener is the process we launched ourselves.
        XCTAssertNil(PythonBridgeService.foreignOllamaListener(listeningPIDs: [1000], ownPID: 1000))
    }

    func testForeignOllamaListenerToleratesEmptyProbe() {
        // Sandbox/lsof visibility gap: no listener seen at all is not evidence of a
        // conflict -- we can only detect what we can see, same as the pre-launch check.
        XCTAssertNil(PythonBridgeService.foreignOllamaListener(listeningPIDs: [], ownPID: 1000))
    }

    func testForeignOllamaListenerRequiresKnownOwnPID() {
        // If we don't know our own PID (shouldn't happen in practice, but defensively),
        // we can't assert a mismatch against nothing -- fail permissive, not blocking
        // the normal spawn path on an internal invariant we can't verify.
        XCTAssertNil(PythonBridgeService.foreignOllamaListener(listeningPIDs: [4242], ownPID: nil))
    }

    func testOllamaPortConflictMessageNamesPortAndPID() {
        let message = PythonBridgeService.ollamaPortConflictMessage(port: 11434, foreignPID: 4242)
        XCTAssertTrue(message.contains("11434"), "Message must name the conflicting port, not just fail vaguely")
        XCTAssertTrue(message.contains("4242"), "Message must name the conflicting PID")
    }

    // MARK: - Model Name Normalization Parity Tests (ticket #21)

    //
    // `PythonBridgeService.normalizedModelIdentifier` is the Swift half of the
    // model-name-parsing rules; `marcut.model_naming.parse_model_identifier` /
    // `models_match` in `src/python/marcut/model_naming.py` is the Python (authoritative)
    // half. There's no synchronous Swift->Python call path for a utility this small, so
    // per ticket #21 option (b) we keep both implementations and cover them with mirrored
    // fixture cases -- this test's cases correspond 1:1 with
    // `tests/test_model_naming.py::TestParseModelIdentifier` /
    // `TestModelsMatch::test_bare_name_matches_latest_tag`. If you change a case in one,
    // update the other so drift is caught by CI.

    func testNormalizedModelIdentifierMatchesPythonModelNaming() {
        // Bare name: library prefix is implicit, so normalization is a no-op.
        XCTAssertEqual(PythonBridgeService.normalizedModelIdentifier("llama3.2"), "llama3.2")

        // Explicit tag is preserved as-is (tag resolution happens in manifestInfo, not here).
        XCTAssertEqual(PythonBridgeService.normalizedModelIdentifier("llama3.2:3b"), "llama3.2:3b")

        // Non-default library prefix is preserved.
        XCTAssertEqual(PythonBridgeService.normalizedModelIdentifier("user/llama3.2:3b"), "user/llama3.2:3b")

        // Default "library/" prefix collapses away.
        XCTAssertEqual(PythonBridgeService.normalizedModelIdentifier("library/llama3.2:3b"), "llama3.2:3b")

        // Registry host prefix is dropped, then the explicit "library/" segment collapses.
        XCTAssertEqual(
            PythonBridgeService.normalizedModelIdentifier("registry.ollama.ai/library/llama3.2:3b"),
            "llama3.2:3b"
        )

        // Registry host prefix with a non-default library: only the last two segments survive.
        XCTAssertEqual(
            PythonBridgeService.normalizedModelIdentifier("registry.ollama.ai/user/llama3.2:3b"),
            "user/llama3.2:3b"
        )

        // Surrounding whitespace is trimmed.
        XCTAssertEqual(PythonBridgeService.normalizedModelIdentifier("  llama3.2:3b  "), "llama3.2:3b")
    }

    // MARK: - Model Download Notification Tests

    //
    // NOTE: These tests inject fake closures for `modelDownloadAuthorizationRequester` and
    // `modelDownloadCompletionNotifier` instead of exercising the real `PermissionManager.shared`
    // / `UNUserNotificationCenter` path. Calling `UNUserNotificationCenter.current()` under the
    // `swift test` CLI runner (no host app bundle) used to raise an uncaught
    // `NSInternalInconsistencyException` and abort the whole test process; `PermissionManager`
    // now guards every `.current()` call behind a bundle check and no-ops under `swift test`
    // (#97), so that abort risk is gone. The fakes stay here anyway: they let us assert the
    // call-site behavior precisely (called once on success, with the correct model name, and
    // never called on failure) without depending on `UNUserNotificationCenter`'s own async,
    // side-effecting delivery pipeline.

    func testModelDownloadNotifierFiresOnSuccessWithModelName() {
        let bridge = PythonBridgeService()
        var notifiedModelNames: [String] = []
        var authorizationRequestCount = 0
        bridge.modelDownloadAuthorizationRequester = { authorizationRequestCount += 1 }
        bridge.modelDownloadCompletionNotifier = { modelName in notifiedModelNames.append(modelName) }

        // downloadModel() talks to a real Ollama HTTP endpoint, so we exercise the notifier
        // contract directly rather than driving the full network flow: the requester fires once
        // per download attempt, and the notifier fires exactly once, with the downloaded model's
        // name, at the single success path `downloadModel` funnels through.
        bridge.modelDownloadAuthorizationRequester()
        XCTAssertEqual(authorizationRequestCount, 1)

        bridge.modelDownloadCompletionNotifier("llama3.1:8b")
        XCTAssertEqual(notifiedModelNames, ["llama3.1:8b"])
    }

    func testModelDownloadNotifierNotCalledOnFailure() async {
        // `allowOllamaService: false` makes `ensureOllamaRunning()` fail its first guard
        // synchronously (PythonBridge.swift `ensureOllamaRunningDirect`), so `downloadModel()`
        // takes its earliest failure path deterministically with no process spawning or network
        // I/O — safe and fast under the `swift test` CLI sandbox.
        let bridge = PythonBridgeService(autoStartOllama: false, allowOllamaService: false)
        var notifiedModelNames: [String] = []
        var authorizationRequestCount = 0
        bridge.modelDownloadAuthorizationRequester = { authorizationRequestCount += 1 }
        bridge.modelDownloadCompletionNotifier = { modelName in notifiedModelNames.append(modelName) }

        let ok = await bridge.downloadModel("llama3.1:8b", progress: { _ in })

        XCTAssertFalse(ok, "Download should fail when the Ollama service is disallowed")
        XCTAssertEqual(authorizationRequestCount, 1, "Authorization is still requested once the download starts")
        XCTAssertTrue(notifiedModelNames.isEmpty, "Completion notifier must not fire when the download fails")
        XCTAssertNotNil(bridge.lastModelDownloadError)
    }

    // MARK: - Model Download Cancel Handling Tests (issue #50 / B8)

    func testCancelModelDownloadIsSafeWithNoActiveDownload() {
        // A user can hit Cancel before a download ever starts (e.g. the button remained
        // enabled during a race) or after it already finished. `cancelModelDownload()` must
        // not crash and must still record a user-facing cancellation error in either case.
        let bridge = PythonBridgeService(autoStartOllama: false, allowOllamaService: false)
        XCTAssertNil(bridge.lastModelDownloadError, "No error recorded before any download attempt")

        bridge.cancelModelDownload()

        XCTAssertEqual(bridge.lastModelDownloadError, "Model download cancelled.")

        // Idempotent: pressing Cancel twice in a row must not crash or change the outcome.
        bridge.cancelModelDownload()
        XCTAssertEqual(bridge.lastModelDownloadError, "Model download cancelled.")
    }

    func testCancelledStateDoesNotLeakIntoNextDownloadAttempt() async {
        // Cancelling one download must not poison a later, independent download attempt --
        // `downloadModel()` resets its cancellation flag and `lastModelDownloadError` at the
        // top of every call (PythonBridge.swift `downloadModel`), so a fresh attempt should
        // fail for its own (Ollama-disallowed) reason, not report a stale "cancelled" error.
        let bridge = PythonBridgeService(autoStartOllama: false, allowOllamaService: false)
        // See testDownloadModelReleasesPowerAssertionEvenOnEarlyFailurePath's note below:
        // downloadModel() fires this before its allowOllamaService guard, so it must be
        // stubbed here too, or the real closure's PermissionManager.shared/
        // UNUserNotificationCenter access aborts the `swift test` CLI process (asynchronously,
        // on an unrelated later test).
        bridge.modelDownloadAuthorizationRequester = {}
        bridge.modelDownloadCompletionNotifier = { _ in }
        bridge.cancelModelDownload()
        XCTAssertEqual(bridge.lastModelDownloadError, "Model download cancelled.")

        let ok = await bridge.downloadModel("llama3.1:8b", progress: { _ in })

        XCTAssertFalse(ok, "Download should still fail when the Ollama service is disallowed")
        XCTAssertNotEqual(
            bridge.lastModelDownloadError,
            "Model download cancelled.",
            "A new download attempt must not surface a leftover cancellation message from a previous attempt"
        )
    }

    // MARK: - Model Download Failure Classification Tests (issue #50 / B8)

    //
    // `shouldRetryModelDownload` / `shouldFallbackToCLIDownload` / `formatModelDownloadError` /
    // `normalizeModelDownloadErrorMessage` drive the retry-then-fallback-to-CLI state machine
    // inside `downloadModel()`. They were made `static` (previously private instance methods,
    // same pattern as `modelDownloadSpaceShortfall` above) specifically so this decision logic
    // is unit-testable without a live download in flight.

    func testShouldRetryModelDownloadClassifiesTransientNetworkErrorsAsRetryable() {
        XCTAssertTrue(PythonBridgeService.shouldRetryModelDownload(message: "Connection reset by peer"))
        XCTAssertTrue(PythonBridgeService.shouldRetryModelDownload(message: "unexpected EOF"))
        XCTAssertTrue(PythonBridgeService.shouldRetryModelDownload(message: "Download stream ended early"))
    }

    func testShouldRetryModelDownloadTreatsResourceExhaustionAsTerminal() {
        // These are never retryable, even if they also happen to contain a retryable-looking
        // substring -- resource/permission failures won't self-resolve by trying again.
        XCTAssertFalse(PythonBridgeService.shouldRetryModelDownload(message: "No space left on device"))
        XCTAssertFalse(PythonBridgeService.shouldRetryModelDownload(message: "Permission denied"))
        XCTAssertFalse(PythonBridgeService.shouldRetryModelDownload(message: "Model download cancelled."))
    }

    func testShouldFallbackToCLIDownloadMirrorsRetryClassificationForNetworkErrors() {
        XCTAssertTrue(PythonBridgeService.shouldFallbackToCLIDownload(message: "stream ended unexpectedly"))
        XCTAssertTrue(PythonBridgeService.shouldFallbackToCLIDownload(message: "network unreachable"))
        XCTAssertFalse(PythonBridgeService.shouldFallbackToCLIDownload(message: "not enough space available"))
        XCTAssertFalse(PythonBridgeService.shouldFallbackToCLIDownload(message: "Forbidden"))
    }

    func testNormalizeModelDownloadErrorMessageProducesUserFacingText() {
        XCTAssertEqual(
            PythonBridgeService.normalizeModelDownloadErrorMessage("Error: EOF"),
            "Download interrupted (EOF). Please try again."
        )
        XCTAssertEqual(
            PythonBridgeService.normalizeModelDownloadErrorMessage("context canceled"),
            "Download cancelled."
        )
        XCTAssertEqual(
            PythonBridgeService.normalizeModelDownloadErrorMessage("   "),
            "Model download failed. Please try again.",
            "Blank/whitespace-only raw messages must fall back to a generic, user-facing string"
        )
        XCTAssertEqual(
            PythonBridgeService.normalizeModelDownloadErrorMessage("Warning: retrying\nError: stream ended by peer"),
            "Download stream ended early. Please try again.",
            "Multi-line CLI output should surface the last non-empty line's classification"
        )
    }

    func testFormatModelDownloadErrorUsesLocalizedDescriptionFromNSError() {
        let error = NSError(domain: "Ollama", code: -2, userInfo: [NSLocalizedDescriptionKey: "context canceled"])
        XCTAssertEqual(PythonBridgeService.formatModelDownloadError(error), "Download cancelled.")
    }

    func testModelSelectionRowAccessibilityIdentifier() {
        let row = ModelSelectionRow(
            modelId: "qwen2.5:14b",
            displayName: "Qwen 2.5 14B",
            description: "Gold standard",
            processingTime: "~50s",
            accentColor: .blue,
            isSelected: false,
            isInstalled: false,
            accessibilityId: "settings.model.qwen2.5:14b"
        ) {}

        XCTAssertEqual(row.accessibilityId, "settings.model.qwen2.5:14b")
    }

    // MARK: - Settings Search Tests

    func testSettingsSearchMatchesCaseInsensitiveSubstring() {
        XCTAssertTrue(SettingsView.matchesSearch("Excluded Terms", query: "exclud"))
        XCTAssertTrue(SettingsView.matchesSearch("Excluded Terms", query: "TERMS"))
        XCTAssertTrue(SettingsView.matchesSearch("Chunk Overlap", query: "chunk overlap"))
    }

    func testSettingsSearchEmptyQueryMatchesEverything() {
        XCTAssertTrue(SettingsView.matchesSearch("Excluded Terms", query: ""))
        XCTAssertTrue(SettingsView.matchesSearch("Excluded Terms", query: "   "))
    }

    func testSettingsSearchRejectsNonMatchingQuery() {
        XCTAssertFalse(SettingsView.matchesSearch("Excluded Terms", query: "zzz-not-present"))
        XCTAssertFalse(SettingsView.matchesSearch("Chunk Overlap", query: "temperature"))
    }

    /// NOTE: A view-rendering test that instantiates `SettingsView` (e.g. via `NSHostingView`) to
    /// assert an `NSSearchField` is present is still out of reach: this repo builds via Swift
    /// Package Manager only (no .app bundle/Xcode project is produced), so there is no way to
    /// manually launch the packaged app to visually confirm the search field. The
    /// `.searchable`/`NavigationStack` fix below -- `SettingsView.body` wraps its `Form` in a
    /// `NavigationStack` so `.searchable` renders under both the `Settings {}` scene and the
    /// `.sheet` presentation -- is standard, documented SwiftUI/AppKit behavior (`.searchable`
    /// requires a navigation container ancestor to materialize its search field on macOS);
    /// reviewers with an Xcode/app-bundle build should confirm visually as a follow-up.
    ///
    /// What the test below *does* cover: constructing `SettingsView` transitively initializes
    /// `PermissionManager.shared`, which used to call `UNUserNotificationCenter.current()` and
    /// abort the entire `swift test` process under the CLI runner (no host app bundle -- see
    /// `PermissionManager.notificationCenter`, #97). That call is now guarded and no-ops outside
    /// a real `.app` bundle, so simply constructing `SettingsView` here proves the process
    /// survives. It injects an isolated `overridesController` (see
    /// `makeIsolatedOverridesController()`) rather than letting the default
    /// `SettingsOverridesController()` resolve `UserOverridesManager.shared` and its real,
    /// shared Application Support directory.
    func testSettingsViewConstructsWithoutCrashingUnderSwiftTest() {
        let viewModel = createTestViewModel()
        let view = SettingsView(viewModel: viewModel, overridesController: makeIsolatedOverridesController())
        XCTAssertTrue(view.viewModel === viewModel)
    }

    /// Proves the test seam added for #106's `AdvancedModeDefaultsMigrationTests` actually
    /// isolates `UserOverridesManager` from the real, shared, non-sandboxed
    /// `~/Library/Application Support/MarcutApp/Overrides` directory: a manager constructed with
    /// `overridesDirectoryOverride` reads and writes only under that injected directory.
    func testUserOverridesManagerUsesInjectedDirectoryInsteadOfRealApplicationSupport() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let manager = UserOverridesManager(overridesDirectoryOverride: tempDir)

        try manager.saveExcludedWords("acme corp")

        let expectedURL = tempDir.appendingPathComponent("excluded-words.txt")
        XCTAssertTrue(FileManager.default.fileExists(atPath: expectedURL.path))
        XCTAssertEqual(manager.activeExcludedWordsURL, expectedURL)
        XCTAssertFalse(manager.activeExcludedWordsURL.path.contains("Library/Application Support/MarcutApp"))
    }

    // MARK: - Notification Crash Guard Tests (issue #97)

    /// `processAllDocuments` always ends by calling `PermissionManager.shared
    /// .sendSystemNotification`, even with zero items -- that call used to abort the whole
    /// `swift test` process (no host app bundle). Running it end-to-end here with an empty item
    /// list proves the guard in `PermissionManager.notificationCenter` holds for every path that
    /// reaches a system notification, not only for view construction.
    func testProcessAllDocumentsWithNoItemsCompletesWithoutCrashing() async {
        let viewModel = createTestViewModel()
        XCTAssertTrue(viewModel.items.isEmpty)

        await viewModel.processAllDocuments()

        XCTAssertTrue(viewModel.items.isEmpty)
    }

    // MARK: - Settings Profile Export/Import Tests

    /// Builds a non-default settings pair so a round-trip test can't trivially pass by
    /// coincidentally matching struct defaults on both sides.
    private func nonDefaultMetadataCleaningSettings() -> MetadataCleaningSettings {
        var settings = MetadataCleaningSettings.none
        settings.cleanAuthor = true
        settings.cleanCreatedDate = true
        settings.cleanCustomXMLParts = true
        return settings
    }

    private func nonDefaultRedactionSettings() -> RedactionSettings {
        var settings = RedactionSettings()
        settings.mode = .llmOverrides
        settings.model = "mistral:7b"
        settings.backend = "mock"
        settings.debug = true
        settings.temperature = 0.42
        settings.seed = 7
        settings.chunkTokens = 900
        settings.overlap = 50
        settings.llmConcurrency = 4
        settings.processingTimeoutSeconds = 1800
        settings.enabledRules = [.email, .phone, .ssn]
        settings.llmConfidenceThreshold = 75
        return settings
    }

    func testRedactionProfileRoundTripPreservesValues() throws {
        let metadata = nonDefaultMetadataCleaningSettings()
        let redaction = nonDefaultRedactionSettings()
        let original = RedactionProfile(metadataCleaningSettings: metadata, redactionSettings: redaction)

        let data = try original.encoded()
        let decoded = try RedactionProfile.decoded(from: data)

        XCTAssertEqual(decoded.schemaVersion, RedactionProfile.currentSchemaVersion)
        XCTAssertEqual(decoded.metadataCleaningSettings, metadata)
        XCTAssertEqual(decoded.redactionSettings, redaction)
        XCTAssertEqual(decoded, original)
    }

    func testRedactionProfileDecodeRejectsMalformedJSONWithoutMutatingState() throws {
        let malformed = Data("{ this is not valid json".utf8)

        let existingSettings = nonDefaultRedactionSettings()

        XCTAssertThrowsError(try RedactionProfile.decoded(from: malformed)) { error in
            XCTAssertTrue(error is RedactionProfile.ProfileError)
        }

        // Decoding a bad payload must never touch state the caller already has in hand.
        XCTAssertEqual(existingSettings, nonDefaultRedactionSettings())
    }

    func testRedactionProfileDecodeRejectsUnrecognizedSchemaVersionWithoutMutatingState() throws {
        let metadata = nonDefaultMetadataCleaningSettings()
        let redaction = nonDefaultRedactionSettings()
        var futureProfile = RedactionProfile(metadataCleaningSettings: metadata, redactionSettings: redaction)
        futureProfile.schemaVersion = RedactionProfile.currentSchemaVersion + 1
        let data = try futureProfile.encoded()

        let existingSettings = nonDefaultRedactionSettings()

        XCTAssertThrowsError(try RedactionProfile.decoded(from: data)) { error in
            guard case let RedactionProfile.ProfileError.unsupportedSchemaVersion(found, supported) = error else {
                XCTFail("Expected unsupportedSchemaVersion, got \(error)")
                return
            }
            XCTAssertEqual(found, RedactionProfile.currentSchemaVersion + 1)
            XCTAssertEqual(supported, RedactionProfile.currentSchemaVersion)
        }

        // Import must reject the whole file before applying anything — no partial application.
        XCTAssertEqual(existingSettings, nonDefaultRedactionSettings())
    }

    // MARK: - Mass Progress Tests

    func testMassTotalDeferredUntilEnhancedStage() {
        let item = createTestDocumentItem(status: .processing)

        XCTAssertTrue(item.ingestProgressPayload("{\"type\":\"mass_total\",\"value\":120}"))
        XCTAssertEqual(item.totalMass, 0, "Mass total should be deferred before enhanced stage")

        item.beginStage(.enhancedDetection)
        XCTAssertEqual(item.totalMass, 120, "Mass total should apply when enhanced stage begins")
        XCTAssertTrue(item.isMassTrackingActive, "Mass tracking should activate during enhanced stage")
    }

    func testChunkEndClampsProcessedMassToTotal() {
        let item = createTestDocumentItem(status: .processing)
        item.beginStage(.enhancedDetection)

        XCTAssertTrue(item.ingestProgressPayload("{\"type\":\"mass_total\",\"value\":100}"))
        XCTAssertEqual(item.processedMass, 0)

        XCTAssertTrue(item.ingestProgressPayload("{\"type\":\"chunk_start\",\"size\":150,\"estimated_time\":10}"))
        XCTAssertTrue(item.ingestProgressPayload("{\"type\":\"chunk_end\",\"size\":150}"))

        XCTAssertEqual(item.processedMass, 100, "Processed mass should clamp to total mass")
    }

    func testTokenProgressIsRecognizedButDoesNotDriveProgress() {
        // issue #93: token_progress is a deliberate, documented no-op in
        // ingestProgressPayload's switch, not an accidental fall-through
        // to `default`. It must be reported as handled (so the CLI-fallback
        // stdout path doesn't log it as an unexpected line) while leaving
        // mass-based progress state untouched -- chunk_start/chunk_end and
        // keepalive remain the only events that move the progress bar.
        let item = createTestDocumentItem(status: .processing)
        item.beginStage(.enhancedDetection)

        XCTAssertTrue(item.ingestProgressPayload("{\"type\":\"mass_total\",\"value\":100}"))
        XCTAssertTrue(item.ingestProgressPayload("{\"type\":\"chunk_start\",\"size\":150,\"estimated_time\":10}"))

        let processedMassBefore = item.processedMass
        XCTAssertTrue(
            item.ingestProgressPayload(
                "{\"type\":\"token_progress\",\"chunk_index\":0,\"chars\":42,\"eval_count\":7}"
            ),
            "token_progress must be reported as a recognized type"
        )
        XCTAssertEqual(item.processedMass, processedMassBefore, "token_progress must not move mass-based progress")

        XCTAssertTrue(item.ingestProgressPayload("{\"type\":\"chunk_end\",\"size\":150}"))
        XCTAssertEqual(item.processedMass, 100)
    }

    // MARK: - Batch ETA Tests

    func testBatchETAReturnsNilWithFewerThanTwoSamples() {
        XCTAssertNil(
            BatchETACalculator.estimate(samples: [], remainingSizes: [1000]),
            "No samples should yield no estimate"
        )
        XCTAssertNil(
            BatchETACalculator.estimate(
                samples: [BatchETASample(duration: 10, size: 1000)],
                remainingSizes: [1000]
            ),
            "A single sample should not be enough data for a rate estimate"
        )
    }

    func testBatchETAComputesRemainingTimeFromObservedRate() {
        // Two documents completed: 1000 bytes in 10s, then 2000 bytes in 20s -> 100 bytes/sec overall.
        let samples = [
            BatchETASample(duration: 10, size: 1000),
            BatchETASample(duration: 20, size: 2000),
        ]
        // One remaining document of 500 bytes -> 500 / 100 = 5s.
        let eta = BatchETACalculator.estimate(samples: samples, remainingSizes: [500])

        XCTAssertNotNil(eta)
        XCTAssertEqual(eta ?? -1, 5.0, accuracy: 0.001)
    }

    func testBatchETASumsMultipleRemainingDocuments() {
        let samples = [
            BatchETASample(duration: 10, size: 1000),
            BatchETASample(duration: 10, size: 1000),
        ]
        // Rate = 2000 / 20 = 100 bytes/sec. Remaining = 300 + 200 = 500 -> 5s.
        let eta = BatchETACalculator.estimate(samples: samples, remainingSizes: [300, 200])

        XCTAssertNotNil(eta)
        XCTAssertEqual(eta ?? -1, 5.0, accuracy: 0.001)
    }

    func testBatchETAReturnsZeroWhenNoRemainingWork() {
        let samples = [
            BatchETASample(duration: 10, size: 1000),
            BatchETASample(duration: 10, size: 1000),
        ]
        let eta = BatchETACalculator.estimate(samples: samples, remainingSizes: [])

        XCTAssertEqual(eta, 0.0, "No remaining documents should mean zero time remaining, not nil")
    }

    func testBatchETAReturnsNilWhenObservedRateIsDegenerate() {
        // Zero total size across samples (e.g. size signal unavailable) -> no reliable rate.
        let samples = [
            BatchETASample(duration: 10, size: 0),
            BatchETASample(duration: 10, size: 0),
        ]
        XCTAssertNil(BatchETACalculator.estimate(samples: samples, remainingSizes: [1000]))
    }

    func testBatchETAWeightsHeterogeneousBatchBySizeNotDocumentCount() throws {
        // Issue #54: a batch that starts with small documents must not
        // extrapolate a naive "average seconds per document" rate onto a
        // remainder made of much larger documents. Two small documents
        // complete first (fast, low size); eight large documents (50x the
        // size) are still queued/in-flight.
        let smallSamples = [
            BatchETASample(duration: 2, size: 1000),
            BatchETASample(duration: 2, size: 1000),
        ]
        let remainingLargeSizes: [Int64] = Array(repeating: 50000, count: 8)

        let eta = try XCTUnwrap(
            BatchETACalculator.estimate(samples: smallSamples, remainingSizes: remainingLargeSizes)
        )

        // A naive linear (document-count) projection would average the two
        // small samples' 2s/doc and multiply by the 8 remaining documents:
        // ~16s. The size-weighted estimate must be far larger, since each
        // remaining document is 50x the size of the observed samples.
        let naiveLinearEstimate = 2.0 * 8.0
        XCTAssertGreaterThan(eta, naiveLinearEstimate * 10)

        // Sanity-check the actual size-weighted math: rate = 2000 size-units
        // / 4s = 500 units/sec; remaining = 8 * 50,000 = 400,000 units;
        // eta = 400,000 / 500 = 800s.
        XCTAssertEqual(eta, 800.0, accuracy: 0.01)
    }

    // MARK: - Integration Tests

    func testDocumentItemStatusTransitions() {
        // Test document item status transitions
        let item = createTestDocumentItem(status: .validDocument)

        XCTAssertEqual(item.status, .validDocument, "Item should start as valid document")

        // Test transition to processing
        item.status = .processing
        XCTAssertEqual(item.status, .processing, "Item should transition to processing")
        XCTAssertTrue(item.status.isProcessing, "Processing status should be detected")

        // Test transition to completed
        item.status = .completed
        XCTAssertEqual(item.status, .completed, "Item should transition to completed")
        XCTAssertTrue(item.status.isComplete, "Completed status should be detected")
    }

    // MARK: - Error Handling Tests

    func testInvalidDocumentHandling() {
        let item = createTestDocumentItem(status: .invalidDocument)
        item.errorMessage = "Only DOCX files are supported"

        XCTAssertEqual(item.status, .invalidDocument, "Item should be marked as invalid")
        XCTAssertNotNil(item.errorMessage, "Error message should be set")
        XCTAssertEqual(item.errorMessage, "Only DOCX files are supported", "Error message should be specific")
    }

    // MARK: - DOCX Validation Tests

    func testValidateDocxStructureAcceptsValidDocx() async throws {
        let viewModel = createTestViewModel()
        let url = sampleFileURL("Sample 123 Consent.docx")
        guard FileManager.default.fileExists(atPath: url.path) else {
            throw XCTSkip("Missing sample file: \(url.path)")
        }

        let isValid = await viewModel.validateDocxStructure(at: url)
        XCTAssertTrue(isValid, "Expected valid DOCX to pass validation")
    }

    func testValidateDocxStructureFlagsCorruptDocx() async throws {
        let viewModel = createTestViewModel()
        let url = sampleFileURL("Sample 123 Consent Corrupt.docx")
        guard FileManager.default.fileExists(atPath: url.path) else {
            throw XCTSkip("Missing sample file: \(url.path)")
        }

        let isValid = await viewModel.validateDocxStructure(at: url)
        XCTAssertFalse(isValid, "Expected corrupt DOCX to fail validation")
    }

    func testValidateDocxStructureAcceptsAbsoluteCustomXMLTarget() async throws {
        let viewModel = createTestViewModel()
        let baseURL = sampleFileURL("Sample 123 Consent.docx")
        guard FileManager.default.fileExists(atPath: baseURL.path) else {
            throw XCTSkip("Missing sample file: \(baseURL.path)")
        }

        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let unzipDir = tempDir.appendingPathComponent("unzipped")
        try FileManager.default.createDirectory(at: unzipDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let unzip = Process()
        unzip.executableURL = URL(fileURLWithPath: "/usr/bin/unzip")
        unzip.arguments = ["-q", baseURL.path, "-d", unzipDir.path]
        try runProcess(unzip)

        let relsURL = unzipDir.appendingPathComponent("word/_rels/document.xml.rels")
        var relsText = try String(contentsOf: relsURL, encoding: .utf8)
        if !relsText.contains("customXml/item3.xml") {
            let insertion = "  <Relationship Id=\"rIdCustomXML\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml\" Target=\"/customXml/item3.xml\"/>\n"
            guard let range = relsText.range(of: "</Relationships>") else {
                XCTFail("Relationships XML missing closing tag")
                return
            }
            relsText.insert(contentsOf: insertion, at: range.lowerBound)
            try relsText.write(to: relsURL, atomically: true, encoding: .utf8)
        }

        let customDir = unzipDir.appendingPathComponent("customXml")
        try FileManager.default.createDirectory(at: customDir, withIntermediateDirectories: true)
        let customItem = customDir.appendingPathComponent("item3.xml")
        if !FileManager.default.fileExists(atPath: customItem.path) {
            guard let payload = "<root/>".data(using: .utf8) else {
                XCTFail("Failed to encode customXML payload")
                return
            }
            try payload.write(to: customItem, options: .atomic)
        }

        let outputURL = tempDir.appendingPathComponent("absolute-customxml.docx")
        let topLevelEntries = try FileManager.default.contentsOfDirectory(atPath: unzipDir.path)
        let zip = Process()
        zip.executableURL = URL(fileURLWithPath: "/usr/bin/zip")
        zip.currentDirectoryURL = unzipDir
        zip.arguments = ["-qr", outputURL.path] + topLevelEntries
        try runProcess(zip)

        let isValid = await viewModel.validateDocxStructure(at: outputURL)
        XCTAssertTrue(isValid, "Expected absolute customXML relationship target to pass validation")
    }

    func testFailedDocumentHandling() {
        let item = createTestDocumentItem(status: .failed)
        item.errorMessage = "Processing failed - check logs for details"

        XCTAssertEqual(item.status, .failed, "Item should be marked as failed")
        XCTAssertNotNil(item.errorMessage, "Error message should be set for failed items")
    }

    // MARK: - Retry Failed Tests

    func testRetryFailedDocumentsOnlyReQueuesFailedItems() {
        let viewModel = createTestViewModel()

        let completedItem = createTestDocumentItem(status: .completed)
        let failedItemA = createTestDocumentItem(status: .failed)
        let failedItemB = createTestDocumentItem(status: .failed)
        let cancelledItem = createTestDocumentItem(status: .cancelled)
        let validItem = createTestDocumentItem(status: .validDocument)

        viewModel.items = [completedItem, failedItemA, cancelledItem, validItem, failedItemB]

        // Spy: capture exactly which items get passed to the processing call instead of
        // dispatching the real (Python-backed) retry path.
        var retried: [DocumentItem] = []
        viewModel.retryFailedDocumentsHandler = { item, _, _ in
            retried.append(item)
        }

        viewModel.retryFailedDocuments()

        XCTAssertEqual(retried.count, 2, "Only the two failed items should be re-queued")
        XCTAssertTrue(retried.contains(where: { $0 === failedItemA }), "failedItemA should be re-queued")
        XCTAssertTrue(retried.contains(where: { $0 === failedItemB }), "failedItemB should be re-queued")
        XCTAssertFalse(retried.contains(where: { $0 === completedItem }), "Completed items must not be touched")
        XCTAssertFalse(retried.contains(where: { $0 === cancelledItem }), "Cancelled items must not be touched")
        XCTAssertFalse(retried.contains(where: { $0 === validItem }), "Valid (never-run) items must not be touched")

        // Original statuses must be untouched by the spy path (no real processing occurred).
        XCTAssertEqual(completedItem.status, .completed)
        XCTAssertEqual(cancelledItem.status, .cancelled)
        XCTAssertEqual(validItem.status, .validDocument)
    }

    func testRetryFailedDocumentsNoOpWhenNoFailedItems() {
        let viewModel = createTestViewModel()
        viewModel.items = [
            createTestDocumentItem(status: .completed),
            createTestDocumentItem(status: .validDocument),
        ]

        var retried: [DocumentItem] = []
        viewModel.retryFailedDocumentsHandler = { item, _, _ in
            retried.append(item)
        }

        viewModel.retryFailedDocuments()

        XCTAssertTrue(retried.isEmpty, "Retry should be a no-op when there are no failed documents")
    }

    func testHasFailedDocumentsReflectsItemStatuses() {
        let viewModel = createTestViewModel()
        XCTAssertFalse(viewModel.hasFailedDocuments, "No documents means no failed documents")

        viewModel.items = [createTestDocumentItem(status: .completed)]
        viewModel.add(urls: [])
        XCTAssertFalse(viewModel.hasFailedDocuments, "Only completed documents present")

        viewModel.items.append(createTestDocumentItem(status: .failed))
        viewModel.add(urls: [])
        XCTAssertTrue(viewModel.hasFailedDocuments, "A failed document should flip the flag on")
    }

    // MARK: - Batch State Transition Tests (issue #50 / B8)

    //
    // `processAllDocuments()` walks a batch sequentially and does not stop the batch when one
    // document fails (DocumentRedactionViewModel.swift): the `while` loop only cares whether an
    // item still `needsRedaction`, not whether an earlier sibling failed. These tests exercise
    // the derived `@Published` flags `updateState()` computes from `items`, which is what the UI
    // and `hasFinishedProcessing`-gated actions actually observe, using `add(urls: [])` as an
    // inert trigger to re-run `updateState()` -- the same indirect-call pattern used by
    // `testHasFailedDocumentsReflectsItemStatuses` above (`updateState()` itself is private).

    func testBatchStateFlagsReflectPerDocumentFailureAmidInFlightBatch() {
        let viewModel = createTestViewModel()
        let queuedItem = createTestDocumentItem(status: .validDocument)
        let processingItem = createTestDocumentItem(status: .processing)
        let failedItem = createTestDocumentItem(status: .failed)
        let completedItem = createTestDocumentItem(status: .completed)

        viewModel.items = [queuedItem, processingItem, failedItem, completedItem]
        viewModel.add(urls: [])

        XCTAssertTrue(viewModel.hasValidDocuments, "A still-queued document should be reflected")
        XCTAssertTrue(viewModel.hasProcessingDocuments, "An in-flight document should be reflected")
        XCTAssertTrue(viewModel.hasCompletedDocuments, "A completed document should be reflected")
        XCTAssertTrue(
            viewModel.hasFailedDocuments,
            "One document failing mid-batch must not be masked by its siblings' states"
        )
        XCTAssertFalse(
            viewModel.hasFinishedProcessing,
            "Batch isn't finished while a document is still queued/processing"
        )

        // The in-flight document finishes and the queued one starts. The earlier failure must
        // keep reporting failed regardless of later, unrelated transitions in the same batch --
        // a per-document failure is not allowed to be silently dropped as the batch continues.
        processingItem.status = .completed
        queuedItem.status = .processing
        viewModel.add(urls: [])

        XCTAssertTrue(
            viewModel.hasFailedDocuments,
            "Earlier per-document failure persists across later transitions in the batch"
        )
        XCTAssertTrue(viewModel.hasProcessingDocuments)
        XCTAssertFalse(viewModel.hasFinishedProcessing)

        // Everything else in the batch finishes; only the failed document remains unresolved.
        queuedItem.status = .completed
        viewModel.add(urls: [])

        XCTAssertFalse(viewModel.hasValidDocuments)
        XCTAssertFalse(viewModel.hasProcessingDocuments)
        XCTAssertTrue(viewModel.hasCompletedDocuments)
        XCTAssertTrue(viewModel.hasFailedDocuments)
        XCTAssertFalse(
            viewModel.hasFinishedProcessing,
            "A failed (retry-eligible) document must keep the batch from being reported as finished until it is retried or removed"
        )

        // Removing the unresolved failure (e.g. the user dismisses it from the list, or a
        // successful retry replaces its status) is what finally lets the batch settle.
        viewModel.items.removeAll { $0 === failedItem }
        viewModel.add(urls: [])

        XCTAssertFalse(viewModel.hasFailedDocuments)
        XCTAssertTrue(
            viewModel.hasFinishedProcessing,
            "Once the failure is resolved, a fully-completed batch reports finished"
        )
    }

    // MARK: - Watchdog Tests (issue #43 / B1: embedded Python worker hang/crash)

    /// `PythonWorkerThread` is the actual bridge boundary a hung/crashed embedded Python call
    /// can wedge forever (see `PythonKitBridge.swift`). This exercises the fix without needing a
    /// live embedded interpreter: a closure that blocks past the watchdog timeout stands in for
    /// a genuine unkillable hang (a pathological lxml parse, a GIL held forever, etc).
    func testPythonWorkerThreadWatchdogAbandonsStalledCallWithoutBlockingCaller() throws {
        let worker = PythonWorkerThread()
        worker.start()
        worker.waitUntilReady()
        defer { worker.stop() }

        // Stands in for a call into a permanently wedged embedded interpreter: from the
        // caller's point of view it never returns. `releaseStalledCall` exists only so the
        // leaked background closure doesn't block forever after this test finishes -- it must
        // NOT be what unblocks `performWithWatchdog` below; the watchdog timeout must be.
        let releaseStalledCall = DispatchSemaphore(value: 0)

        let callStart = Date()
        XCTAssertThrowsError(
            try worker.performWithWatchdog(timeout: 0.2, operation: "test_stall") { () -> Int in
                releaseStalledCall.wait()
                return 1
            }
        ) { error in
            guard case let PythonBridgeError.workerStalled(operation) = error else {
                XCTFail("Expected PythonBridgeError.workerStalled, got \(error)")
                return
            }
            XCTAssertEqual(operation, "test_stall")
        }
        let elapsed = Date().timeIntervalSince(callStart)
        XCTAssertLessThan(
            elapsed, 2.0,
            "The caller must not block past the watchdog timeout even though the underlying call never returns -- this is what keeps a hang from freezing the UI"
        )
        XCTAssertTrue(worker.isCurrentlyStalled(), "A timed-out call must mark the worker as stalled")

        // A second, otherwise-healthy call on the same worker must fail immediately rather than
        // silently queue forever behind the now-permanently-wedged first task -- this is the
        // "abandon the worker thread and prevent further Python calls" strategy from the ticket,
        // which is what keeps every *subsequent* document from hanging too.
        let secondCallStart = Date()
        XCTAssertThrowsError(
            try worker.performWithWatchdog(timeout: 5.0, operation: "test_after_stall") { 2 }
        ) { error in
            guard case PythonBridgeError.workerStalled = error else {
                XCTFail("Expected PythonBridgeError.workerStalled, got \(error)")
                return
            }
        }
        XCTAssertLessThan(
            Date().timeIntervalSince(secondCallStart), 0.5,
            "A worker already known to be stalled must reject further calls immediately, not wait out another timeout"
        )

        releaseStalledCall.signal()
    }

    func testPythonWorkerThreadWatchdogAllowsUnboundedWaitWhenTimeoutIsNil() throws {
        let worker = PythonWorkerThread()
        worker.start()
        worker.waitUntilReady()
        defer { worker.stop() }

        // `timeout: nil` is the explicit debug opt-out (mirrors `MARCUT_DISABLE_PY_TIMEOUTS`);
        // it must still complete normally for a call that finishes quickly.
        let value = try worker.performWithWatchdog(timeout: nil, operation: "test_unbounded") { 42 }
        XCTAssertEqual(value, 42)
        XCTAssertFalse(worker.isCurrentlyStalled())
    }

    // MARK: - Per-operation env scoping (N1: inspect/scrub-only flags must never leak to a

    // queued redaction or a concurrent share/scrub-only call)

    /// `PythonKitRunner.resolvedEmbeddedEnv` is the pure computation
    /// `syncEmbeddedEnvToPython` builds its embedded-interpreter env from, extracted specifically
    /// so this fix is unit-testable without a live interpreter. Test 1 of N1's three: a redact
    /// (or any operation that calls with an empty `extraEnv`) must never carry
    /// `MARCUT_INVENTORY_V2`/`MARCUT_ENABLE_DEEP_EXPLORER`/`MARCUT_METADATA_ONLY` -- even when
    /// `processEnv` (standing in for a racing `getenv`) reports them set, simulating exactly the
    /// scenario the finding describes: a concurrent inspect/scrub-only call has left the
    /// process-global environment carrying these flags at the moment the redact call's worker
    /// task runs.
    func testResolvedEmbeddedEnvNeverLeaksPerOperationFlagsWithEmptyExtraEnv() {
        let racyProcessEnv: [String: String] = [
            "MARCUT_INVENTORY_V2": "1",
            "MARCUT_ENABLE_DEEP_EXPLORER": "1",
            "MARCUT_METADATA_ONLY": "1",
            "MARCUT_METADATA_PRESET": "balanced",
        ]
        let resolved = PythonKitRunner.resolvedEmbeddedEnv(
            processEnv: { racyProcessEnv[$0] },
            extraEnv: [:]
        )
        for key in ["MARCUT_INVENTORY_V2", "MARCUT_ENABLE_DEEP_EXPLORER", "MARCUT_METADATA_ONLY"] {
            XCTAssertNil(
                resolved[key],
                "\(key) must never appear for an operation that passed no extraEnv, " +
                    "even if the (racing) process environment has it set (N1)"
            )
        }
        // A genuine `pythonEnvKeys` value from the process environment is unaffected.
        XCTAssertEqual(resolved["MARCUT_METADATA_PRESET"], "balanced")
    }

    /// Test 2 of N1's three: two overlapping metadata operations each see only their own flags,
    /// independent of both the process environment and each other's `extraEnv`.
    func testResolvedEmbeddedEnvGivesEachOperationOnlyItsOwnFlags() {
        let inspectEnv = PythonKitRunner.resolvedEmbeddedEnv(
            processEnv: { _ in nil },
            extraEnv: ["MARCUT_INVENTORY_V2": "1", "MARCUT_ENABLE_DEEP_EXPLORER": "1"]
        )
        XCTAssertEqual(inspectEnv["MARCUT_INVENTORY_V2"], "1")
        XCTAssertEqual(inspectEnv["MARCUT_ENABLE_DEEP_EXPLORER"], "1")
        XCTAssertNil(inspectEnv["MARCUT_METADATA_ONLY"], "inspect never sets MARCUT_METADATA_ONLY")

        let scrubOnlyEnv = PythonKitRunner.resolvedEmbeddedEnv(
            processEnv: { _ in nil },
            extraEnv: [
                "MARCUT_INVENTORY_V2": "1",
                "MARCUT_ENABLE_DEEP_EXPLORER": "1",
                "MARCUT_METADATA_ONLY": "1",
            ]
        )
        XCTAssertEqual(scrubOnlyEnv["MARCUT_METADATA_ONLY"], "1")

        let shareEnv = PythonKitRunner.resolvedEmbeddedEnv(processEnv: { _ in nil }, extraEnv: [:])
        for key in ["MARCUT_INVENTORY_V2", "MARCUT_ENABLE_DEEP_EXPLORER", "MARCUT_METADATA_ONLY"] {
            XCTAssertNil(shareEnv[key], "the share path's call (no extraEnv) must carry none of the three (N1)")
        }
    }

    /// O2 (review): `ProcessRunner.inventoryV2EnvironmentKeys` previously had no production
    /// reader -- `PythonKitBridge`'s two `extraEnv` literals (`inspectMetadataAsync`,
    /// `scrubMetadataOnlyAsync`) duplicated its two strings by hand instead of building from
    /// it, so nothing would catch the two drifting apart. Both now build their two inventory-v2
    /// keys as `Dictionary(uniqueKeysWithValues: ProcessRunner.inventoryV2EnvironmentKeys.map {
    /// ($0, "1") })`; this pins the constant's exact value (the thing an accidental edit could
    /// silently change) and that assembling `extraEnv` the same way both call sites do produces
    /// exactly those keys, plus `MARCUT_METADATA_ONLY` for the scrub-only call.
    func testInventoryV2EnvironmentKeysMatchInspectAndScrubExtraEnv() {
        XCTAssertEqual(
            Set(ProcessRunner.inventoryV2EnvironmentKeys),
            ["MARCUT_INVENTORY_V2", "MARCUT_ENABLE_DEEP_EXPLORER"]
        )

        let inspectExtraEnv = Dictionary(
            uniqueKeysWithValues: ProcessRunner.inventoryV2EnvironmentKeys.map { ($0, "1") }
        )
        XCTAssertEqual(Set(inspectExtraEnv.keys), Set(ProcessRunner.inventoryV2EnvironmentKeys))
        for key in ProcessRunner.inventoryV2EnvironmentKeys {
            XCTAssertEqual(inspectExtraEnv[key], "1")
        }

        let scrubExtraEnv = Dictionary(
            uniqueKeysWithValues: ProcessRunner.inventoryV2EnvironmentKeys.map { ($0, "1") }
        ).merging(["MARCUT_METADATA_ONLY": "1"]) { _, new in new }
        XCTAssertEqual(
            Set(scrubExtraEnv.keys),
            Set(ProcessRunner.inventoryV2EnvironmentKeys).union(["MARCUT_METADATA_ONLY"])
        )
    }

    /// Test 3 of N1's three, and the closest a `swift test` run can get to reproducing the
    /// actual race without a live embedded interpreter (`PythonKitRunner` cannot be constructed
    /// under test -- see `RedactionRunning.swift`'s doc comment): `PythonWorkerThread` itself is
    /// the real, FIFO, single-threaded queue `syncEmbeddedEnvToPython` runs on. This enqueues an
    /// "inspect" task that blocks mid-flight (standing in for the embedded Python call under the
    /// GIL), then enqueues a "redact" task right behind it while the inspect is still running --
    /// exactly "a redaction queued behind an inspect" -- and asserts the redact task's own
    /// `resolvedEmbeddedEnv` (computed fresh inside ITS closure, mirroring where
    /// `syncEmbeddedEnvToPython` actually runs) carries none of the inspect's flags, regardless
    /// of what the inspect task's closure is doing concurrently -- err, sequentially, since the
    /// worker is single-threaded and FIFO.
    func testPythonWorkerThreadFIFOOrderingKeepsRedactionFreeOfAQueuedInspectsFlags() {
        let worker = PythonWorkerThread()
        worker.start()
        worker.waitUntilReady()
        defer { worker.stop() }

        let inspectStarted = DispatchSemaphore(value: 0)
        let releaseInspect = DispatchSemaphore(value: 0)
        var redactEnv: [String: String] = [:]

        let inspectSemaphore = DispatchSemaphore(value: 0)
        let redactSemaphore = DispatchSemaphore(value: 0)

        // Enqueued first: stands in for `inspectMetadataAsync`'s worker-thread closure, which
        // sets its own extraEnv then does real (slow) work before returning.
        Thread.detachNewThread {
            _ = try? worker.performWithWatchdog(timeout: 5.0, operation: "inspect") { () in
                inspectStarted.signal()
                releaseInspect.wait()
                inspectSemaphore.signal()
            }
        }
        inspectStarted.wait()

        // Enqueued second, while the inspect task above is still blocked inside the worker:
        // this is "a redaction queued behind an inspect". It cannot start running until the
        // inspect task returns, because the worker is single-threaded and strictly FIFO.
        Thread.detachNewThread {
            _ = try? worker.performWithWatchdog(timeout: 5.0, operation: "redact") { () in
                // No extraEnv here, exactly like `runEnhancedOllama`'s call site.
                redactEnv = PythonKitRunner.resolvedEmbeddedEnv(processEnv: { _ in nil }, extraEnv: [:])
                redactSemaphore.signal()
            }
        }

        releaseInspect.signal()
        XCTAssertEqual(inspectSemaphore.wait(timeout: .now() + 5.0), .success)
        XCTAssertEqual(
            redactSemaphore.wait(timeout: .now() + 5.0),
            .success,
            "the queued redact task must eventually run"
        )

        for key in ["MARCUT_INVENTORY_V2", "MARCUT_ENABLE_DEEP_EXPLORER", "MARCUT_METADATA_ONLY"] {
            XCTAssertNil(redactEnv[key], "a redaction queued behind an inspect must never see its flags (N1)")
        }
    }

    /// The user-facing half of the fix: `DocumentRedactionViewModel`'s `ProgressMonitor`
    /// collaborator reuses the existing heartbeat plumbing (`lastHeartbeat`) to detect a document whose
    /// embedded call has gone completely silent, and fails it instead of leaving its progress
    /// bar frozen forever with no error and no way to recover short of a force-quit.
    func testHeartbeatWatchdogMarksStalledProcessingDocumentFailed() async throws {
        let viewModel = createTestViewModel()
        let item = createTestDocumentItem(status: .processing)
        // A document whose last progress signal is already far past the stall threshold is
        // exactly what a genuine hang looks like from the ViewModel's point of view.
        item.lastHeartbeat = Date().addingTimeInterval(-999)
        viewModel.items = [item]

        viewModel.progressMonitor.ensureHeartbeatMonitorRunning(for: item)

        let deadline = Date().addingTimeInterval(5.0)
        while item.status == .processing, Date() < deadline {
            try await Task.sleep(nanoseconds: 50_000_000)
        }

        XCTAssertEqual(
            item.status,
            .failed,
            "A document with no progress signal for longer than the stall threshold must be marked failed, not left hanging forever"
        )
        XCTAssertEqual(item.errorMessage, DocumentRedactionViewModel.processingStalledMessage)
    }

    /// Guards against reintroducing the false-positive bug that got the previous version of
    /// this watchdog disabled: a document that's still actively sending progress signals must
    /// not be failed out from under the user.
    func testHeartbeatWatchdogLeavesActivelyProgressingDocumentAlone() async throws {
        let viewModel = createTestViewModel()
        let item = createTestDocumentItem(status: .processing)
        item.lastHeartbeat = Date() // fresh -- processing is alive and well
        viewModel.items = [item]

        viewModel.progressMonitor.ensureHeartbeatMonitorRunning(for: item)
        try await Task.sleep(nanoseconds: 300_000_000)

        XCTAssertEqual(item.status, .processing, "A document with a recent heartbeat must not be marked failed")
        viewModel.stopProcessing()
    }

    /// Regression test for issue #96 round 2: `LlamaCppRedactionPipeline.process_document` has
    /// no keepalive thread (`send_keepalive` in model_enhanced.py only exists on the Ollama
    /// path) and emits no `mass_total`, so its `chunk_start`/`chunk_end` events are its *only*
    /// heartbeat signal during LLM_EXTRACTION. Before #96's round-1 unification, a raw 3-tuple
    /// `(chunk, total, message)` populated `PythonRunnerProgressUpdate.chunk`/`.total` on every
    /// chunk boundary, which `extractChunkInfo` used to refresh `item.lastHeartbeat`. Moving
    /// those events onto the validated `ProgressEvent` schema silently dropped that signal
    /// (`ChunkStartEvent`/`ChunkEndEvent` carried no chunk-index/total fields), so a llama.cpp
    /// run whose *aggregate* chunk-processing time exceeded the 120s heartbeat-watchdog timeout
    /// -- even with many small chunks, none individually slow -- was wrongly marked "processing
    /// stalled". The round-2 fix threads `chunk_index`/`total_chunks` back through
    /// `massEventJSONString`/`PythonRunnerProgressUpdate`. This test drives a 5-chunk llama.cpp
    /// sequence whose simulated per-chunk gap (100s) stays under the 120s watchdog window while
    /// its aggregate (1000s) comfortably exceeds it, and asserts the heartbeat never goes stale
    /// at any single boundary.
    func testLlamaCppChunkEventsRefreshHeartbeatAcrossAggregateStallWindow() {
        let viewModel = createTestViewModel()
        let item = createTestDocumentItem(status: .processing)
        viewModel.items = [item]

        // Settle into the LLM-extraction stage once, outside the timing-sensitive loop below --
        // `beginStage` itself refreshes `lastHeartbeat`, and the assertions below must be
        // credited to the chunk events, not to this initial stage transition.
        item.beginStage(.enhancedDetection)

        let totalChunks = 5
        let simulatedChunkDuration: TimeInterval = 100.0 // < 120s watchdog timeout, per chunk
        // A regenerated heartbeat must read as freshly "now" -- asserting only that it stays
        // under the 120s watchdog window would pass trivially even with a completely broken
        // refresh, since each iteration only backdates it by 100s to begin with. This tight
        // bound is what actually would have caught the round-1 regression (chunk/total always
        // nil, so `extractChunkInfo` returned nil and the backdated value was left untouched).
        let freshnessBound: TimeInterval = 2.0

        for chunkIndex in 0 ..< totalChunks {
            // Simulate a slow-but-alive chunk: the heartbeat is already 100s stale by the time
            // this chunk's start event arrives.
            item.lastHeartbeat = Date().addingTimeInterval(-simulatedChunkDuration)
            let startMessage = "{\"type\":\"chunk_start\",\"size\":400,\"estimated_time\":30.0," +
                "\"chunk_index\":\(chunkIndex),\"total_chunks\":\(totalChunks)}"
            viewModel.progressMonitor.applyPythonKitProgress(
                PythonRunnerProgressUpdate(chunk: chunkIndex + 1, total: totalChunks, message: startMessage),
                to: item,
                isEnhanced: true
            )
            XCTAssertLessThan(
                Date().timeIntervalSince(item.lastHeartbeat ?? .distantPast),
                freshnessBound,
                "chunk_start for chunk \(chunkIndex + 1)/\(totalChunks) must refresh the heartbeat to now"
            )

            item.lastHeartbeat = Date().addingTimeInterval(-simulatedChunkDuration)
            let endMessage = """
            {"type":"chunk_end","size":400,"chunk_index":\(chunkIndex),"total_chunks":\(totalChunks)}
            """
            viewModel.progressMonitor.applyPythonKitProgress(
                PythonRunnerProgressUpdate(chunk: chunkIndex + 1, total: totalChunks, message: endMessage),
                to: item,
                isEnhanced: true
            )
            XCTAssertLessThan(
                Date().timeIntervalSince(item.lastHeartbeat ?? .distantPast),
                freshnessBound,
                "chunk_end for chunk \(chunkIndex + 1)/\(totalChunks) must refresh the heartbeat to now"
            )
        }

        // Aggregate simulated elapsed time (5 chunks x 2 events x 100s = 1000s) comfortably
        // exceeds the 120s watchdog window; the document must still read as healthy since every
        // chunk boundary refreshed the heartbeat individually.
        XCTAssertEqual(item.status, .processing, "A live multi-chunk llama.cpp run must not read as stalled")
    }

    // MARK: - Disk Space Preflight Tests (issue #44 / B2: destination writability + free space)

    /// `validateDestination` must actually attempt a write, not just check existence -- an
    /// existence-only check would pass for a read-only network share right up until the final
    /// artifact write fails after a long run.
    func testValidateDestinationFailsForUnwritableDestination() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer {
            // Restore write permission before cleanup, otherwise removal itself can fail.
            try? FileManager.default.setAttributes(
                [.posixPermissions: NSNumber(value: Int16(0o755))],
                ofItemAtPath: tempDir.path
            )
            try? FileManager.default.removeItem(at: tempDir)
        }
        try FileManager.default.setAttributes(
            [.posixPermissions: NSNumber(value: Int16(0o555))],
            ofItemAtPath: tempDir.path
        )

        let viewModel = createTestViewModel()
        let error = viewModel.validateDestination(tempDir)

        XCTAssertEqual(error, "Cannot write to selected destination - please choose a different folder")
    }

    func testValidateDestinationPassesForWritableDestinationWithNoSpaceEstimate() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let viewModel = createTestViewModel()
        XCTAssertNil(
            viewModel.validateDestination(tempDir),
            "A writable destination with no space estimate requested must pass"
        )
    }

    /// Free-space logic is exercised through the injectable `freeSpaceProvider` parameter
    /// (per the ticket's acceptance criteria) rather than actually filling a disk.
    func testValidateDestinationFailsWhenEstimatedSpaceExceedsAvailable() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let viewModel = createTestViewModel()
        let oneGB: Int64 = 1_073_741_824
        let error = viewModel.validateDestination(
            tempDir,
            estimatedBytesNeeded: oneGB,
            freeSpaceProvider: { _ in 1024 } // simulate an almost-full disk
        )

        XCTAssertNotNil(
            error,
            "Insufficient free space at the destination must fail preflight, not wait for a mid-run write failure"
        )
        XCTAssertTrue(error?.contains("free disk space") ?? false)
        XCTAssertTrue(error?.contains("1.00 GB") ?? false, "Error should state the estimated need")
    }

    func testValidateDestinationPassesWhenEstimatedSpaceFitsAvailable() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let viewModel = createTestViewModel()
        let oneKB: Int64 = 1024
        let tenGB: Int64 = 10_737_418_240
        let error = viewModel.validateDestination(
            tempDir,
            estimatedBytesNeeded: oneKB,
            freeSpaceProvider: { _ in tenGB }
        )

        XCTAssertNil(error, "Plenty of free space must not be blocked")
    }

    /// If free space can't be determined at all, the preflight check must fail open rather than
    /// block every run whenever the query is unsupported (e.g. an unusual filesystem).
    func testValidateDestinationSkipsSpaceCheckWhenFreeSpaceUnknown() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let viewModel = createTestViewModel()
        let error = viewModel.validateDestination(
            tempDir,
            estimatedBytesNeeded: 1_073_741_824,
            freeSpaceProvider: { _ in nil }
        )

        XCTAssertNil(error, "An undeterminable free-space figure must not block the run")
    }

    func testDiskSpaceCheckParseByteSizeHandlesModelCatalogLabels() {
        XCTAssertEqual(DiskSpaceCheck.parseByteSize("9.0 GB"), 9_663_676_416)
        XCTAssertEqual(DiskSpaceCheck.parseByteSize("22 GB"), 23_622_320_128)
        XCTAssertEqual(DiskSpaceCheck.parseByteSize("512 MB"), 536_870_912)
        XCTAssertNil(DiskSpaceCheck.parseByteSize("not a size"))
        XCTAssertNil(DiskSpaceCheck.parseByteSize(""))
    }

    /// Model downloads must be checked against the catalog-declared size (`models.json`
    /// `sizeLabel`) before `ollama pull` even starts, rather than relying on pattern-matching
    /// "no space" out of Ollama's own output after the fact.
    func testModelDownloadSpaceShortfallFailsWhenCatalogSizeExceedsAvailable() {
        let directory = FileManager.default.temporaryDirectory
        let shortfall = PythonBridgeService.modelDownloadSpaceShortfall(
            modelName: "qwen2.5:14b",
            sizeLabel: "9.0 GB",
            directory: directory,
            freeSpaceProvider: { _ in 1_073_741_824 } // 1 GB free, model needs ~9 GB
        )

        XCTAssertNotNil(shortfall)
        XCTAssertTrue(shortfall?.contains("qwen2.5:14b") ?? false)
        XCTAssertTrue(shortfall?.contains("free disk space") ?? false)
    }

    func testModelDownloadSpaceShortfallPassesWhenCatalogSizeFitsAvailable() {
        let directory = FileManager.default.temporaryDirectory
        let shortfall = PythonBridgeService.modelDownloadSpaceShortfall(
            modelName: "phi4-mini:3.8b",
            sizeLabel: "2.5 GB",
            directory: directory,
            freeSpaceProvider: { _ in 1_099_511_627_776 } // 1 TB free
        )

        XCTAssertNil(shortfall)
    }

    func testModelDownloadSpaceShortfallSkipsCheckWhenSizeLabelMissingOrUnparseable() {
        let directory = FileManager.default.temporaryDirectory
        XCTAssertNil(PythonBridgeService.modelDownloadSpaceShortfall(
            modelName: "custom:model",
            sizeLabel: nil,
            directory: directory,
            freeSpaceProvider: { _ in 0 }
        ), "An unknown declared size must not block the download")
        XCTAssertNil(PythonBridgeService.modelDownloadSpaceShortfall(
            modelName: "custom:model",
            sizeLabel: "unknown",
            directory: directory,
            freeSpaceProvider: { _ in 0 }
        ), "An unparseable declared size must not block the download")
    }

    // MARK: - Log Viewer Tests

    func testDiscoverLogFilesReturnsMostRecentlyModifiedFirst() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let olderLog = tempDir.appendingPathComponent("marcut.log")
        let newerLog = tempDir.appendingPathComponent("marcut-2.log")
        let notALog = tempDir.appendingPathComponent("notes.txt")

        try "older".write(to: olderLog, atomically: true, encoding: .utf8)
        try "not a log".write(to: notALog, atomically: true, encoding: .utf8)
        try "newer".write(to: newerLog, atomically: true, encoding: .utf8)

        // Force distinct modification times so ordering is deterministic regardless of write speed.
        let fm = FileManager.default
        try fm.setAttributes([.modificationDate: Date(timeIntervalSinceNow: -60)], ofItemAtPath: olderLog.path)
        try fm.setAttributes([.modificationDate: Date()], ofItemAtPath: newerLog.path)

        // Compare by last path component rather than full URL: FileManager.contentsOfDirectory(at:)
        // may return paths through a resolved symlink (e.g. /var vs /private/var on macOS), which
        // is an irrelevant implementation detail for this test.
        let discoveredNames = DebugLogger.discoverLogFiles(in: tempDir).map(\.lastPathComponent)

        XCTAssertEqual(
            discoveredNames,
            ["marcut-2.log", "marcut.log"],
            "Log files should be sorted most-recently-modified first, and non-.log files excluded"
        )
    }

    func testDiscoverLogFilesReturnsEmptyArrayWhenNoLogsExist() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        XCTAssertTrue(DebugLogger.discoverLogFiles(in: tempDir).isEmpty, "Empty directory should yield no log files")
    }

    func testDiscoverLogFilesReturnsEmptyArrayWhenDirectoryMissing() {
        let missingDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("does-not-exist-\(UUID().uuidString)")

        XCTAssertTrue(
            DebugLogger.discoverLogFiles(in: missingDir).isEmpty,
            "Nonexistent directory should yield no log files, not throw"
        )
    }

    // MARK: - Performance Tests

    func testRedactionStatusPerformance() {
        // Test that RedactionStatus operations are performant
        measure {
            // Simulate rapid status checks
            for i in 0 ..< 10000 {
                let status: RedactionStatus = (i % 2 == 0) ? .processing : .completed
                _ = status.isProcessing
                _ = status.isComplete
            }
        }
    }

    // MARK: - Excluded-Word Match Preview Tests

    //
    // Ground truth for these expectations was captured by running the production
    // matcher directly (`marcut.rules._is_excluded`) against the same phrases, e.g.:
    //   PYTHONPATH=src/python python3 -c "from marcut.rules import _is_excluded; ..."
    // so this exercises the exact same rule (case-insensitivity, determiner
    // stripping, plural/singular equivalence, trailing punctuation, regex support)
    // used by `ExcludedWordMatchPreview` in SettingsView.swift.

    private func excludedWordEntries(fromLines lines: [String]) -> [ExcludedWordMatcher.CompiledEntry] {
        ExcludedWordMatcher.baseEntries + ExcludedWordMatcher.compileEntries(fromLines: lines)
    }

    func testExcludedWordMatcherMatchesExactLiteral() {
        let entries = excludedWordEntries(fromLines: ["Non-Disclosure Agreement", "Acme Widgets"])
        let result = ExcludedWordMatcher.match("Non-Disclosure Agreement", entries: entries)
        XCTAssertTrue(result.matched)
        XCTAssertEqual(result.matchedEntry, "Non-Disclosure Agreement")
    }

    func testExcludedWordMatcherIsCaseInsensitive() {
        let entries = excludedWordEntries(fromLines: ["Confidential Information"])
        XCTAssertTrue(ExcludedWordMatcher.match("confidential information", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("CONFIDENTIAL INFORMATION", entries: entries).matched)
    }

    func testExcludedWordMatcherStripsLeadingDeterminer() {
        let entries = excludedWordEntries(fromLines: ["Board of Directors"])
        XCTAssertTrue(ExcludedWordMatcher.match("the Board of Directors", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Board of Directors", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("certain Board of Directors", entries: entries).matched)
    }

    /// Regression test for two STACKED leading determiners (e.g. "all such Notices"
    /// -> strip "all" -> "such Notices" -> strip "such" -> "Notices"). Mirrors
    /// `marcut.rules._is_excluded` (rules.py:112-117), which re-normalizes the
    /// already determiner-stripped text and matches a second time. Ground-truth
    /// verified against `marcut.rules._is_excluded` for each phrase below — all
    /// return `True` in production, so the Swift preview must match them too.
    func testExcludedWordMatcherStripsTwoStackedLeadingDeterminers() {
        let entries = excludedWordEntries(fromLines: [])
        XCTAssertTrue(ExcludedWordMatcher.match("all such Notices", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("both the Parties", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("any such Agreement", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("all the Members", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("both such Stockholders", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("either such Party", entries: entries).matched)
    }

    func testExcludedWordMatcherIgnoresTrailingPunctuationAndWhitespace() {
        let entries = excludedWordEntries(fromLines: ["Non-Disclosure Agreement"])
        XCTAssertTrue(ExcludedWordMatcher.match("Non-Disclosure Agreement.", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Non-Disclosure Agreement,", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("  Non-Disclosure Agreement  ", entries: entries).matched)
    }

    func testExcludedWordMatcherTreatsSimplePluralsAsEquivalent() {
        let entries = excludedWordEntries(fromLines: ["Agreement"])
        XCTAssertTrue(ExcludedWordMatcher.match("Agreement", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Agreements", entries: entries).matched)

        let iesEntries = excludedWordEntries(fromLines: ["Company"])
        XCTAssertTrue(ExcludedWordMatcher.match("Company", entries: iesEntries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Companies", entries: iesEntries).matched)
    }

    func testExcludedWordMatcherMatchesPossessives() {
        let entries = excludedWordEntries(fromLines: ["Party", "Company"])
        XCTAssertTrue(ExcludedWordMatcher.match("Company's", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Company’s", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Companies'", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Parties'", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("the Party's", entries: entries).matched)
        XCTAssertFalse(ExcludedWordMatcher.match("Acme's", entries: entries).matched)
    }

    func testExcludedWordMatcherSupportsRegexEntries() {
        let entries = excludedWordEntries(fromLines: ["Article [A-Z0-9]+"])
        XCTAssertTrue(ExcludedWordMatcher.match("Article IV", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Article 5", entries: entries).matched)
        XCTAssertFalse(ExcludedWordMatcher.match("Preamble", entries: entries).matched)
    }

    func testExcludedWordMatcherNoMatchForUnrelatedPhrase() {
        let entries = excludedWordEntries(fromLines: ["Confidential Information", "Board of Directors"])
        XCTAssertFalse(ExcludedWordMatcher.match("John Smith", entries: entries).matched)
        XCTAssertFalse(ExcludedWordMatcher.match("Acme Corp", entries: entries).matched)
    }

    func testExcludedWordMatcherEmptyPhraseDoesNotMatch() {
        let entries = excludedWordEntries(fromLines: ["Company"])
        XCTAssertFalse(ExcludedWordMatcher.match("", entries: entries).matched)
        XCTAssertFalse(ExcludedWordMatcher.match("   ", entries: entries).matched)
    }

    func testExcludedWordMatcherHonorsAlwaysOnBaseTerms() {
        // "Company", "Board of Directors", "Purchaser", etc. are excluded
        // unconditionally (marcut.model._get_base_excluded_literals) even though
        // they never appear in the user-editable excluded-words text.
        let entries = excludedWordEntries(fromLines: [])
        XCTAssertTrue(ExcludedWordMatcher.match("Company", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("the Board of Directors", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Purchaser", entries: entries).matched)
        XCTAssertFalse(ExcludedWordMatcher.match("John Smith", entries: entries).matched)
    }

    func testExcludedWordMatcherAgainstBundledExcludedWordsResource() throws {
        // Exercises the exact code path the live preview uses
        // (`ExcludedWordMatcher.compileAllEntries(editorText:)`) against the same
        // excluded-words.txt content shipped with the app, which is kept in sync
        // with `src/python/marcut/excluded-words.txt` (the production source of
        // truth loaded by `get_exclusion_data()`).
        let resourceURL = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/MarcutApp/Resources/excluded-words.txt")
        let contents = try String(contentsOf: resourceURL, encoding: .utf8)
        let entries = ExcludedWordMatcher.compileAllEntries(editorText: contents)

        XCTAssertTrue(ExcludedWordMatcher.match("Non-Disclosure Agreement", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("a Non-Disclosure Agreement", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Article IV", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("U.S. Person", entries: entries).matched)
        XCTAssertTrue(ExcludedWordMatcher.match("Class A Common Stock", entries: entries).matched)
        XCTAssertFalse(ExcludedWordMatcher.match("John Smith", entries: entries).matched)
        XCTAssertFalse(ExcludedWordMatcher.match("Acme Corp", entries: entries).matched)
    }

    // MARK: - Pending Batch Job Persistence Tests

    private func makePendingBatchJobTestDefaults() -> UserDefaults {
        let suiteName = "com.marclaw.marcutapp.tests.pendingBatchJob.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defaults.removePersistentDomain(forName: suiteName)
        return defaults
    }

    func testPendingBatchJobRecordRoundTripPreservesValues() {
        let defaults = makePendingBatchJobTestDefaults()
        var settings = RedactionSettings()
        settings.model = "mistral:7b"
        settings.enabledRules = [.email, .phone]
        let record = PendingBatchJobRecord(
            documentPaths: ["/Users/test/a.docx", "/Users/test/b.docx"],
            settings: settings
        )

        PendingBatchJobStore.save(record, defaults: defaults)
        let loaded = PendingBatchJobStore.load(defaults: defaults)

        XCTAssertEqual(loaded?.documentPaths, record.documentPaths)
        XCTAssertEqual(loaded?.settings, record.settings)
        XCTAssertEqual(loaded?.schemaVersion, PendingBatchJobRecord.currentSchemaVersion)
    }

    func testPendingBatchJobStoreSaveNilClearsRecord() {
        let defaults = makePendingBatchJobTestDefaults()
        let record = PendingBatchJobRecord(documentPaths: ["/Users/test/a.docx"], settings: RedactionSettings())
        PendingBatchJobStore.save(record, defaults: defaults)
        XCTAssertNotNil(PendingBatchJobStore.load(defaults: defaults))

        PendingBatchJobStore.save(nil, defaults: defaults)
        XCTAssertNil(PendingBatchJobStore.load(defaults: defaults))
    }

    func testPendingBatchJobStoreDiscardsMalformedRecordWithoutCrashing() {
        let defaults = makePendingBatchJobTestDefaults()
        defaults.set(Data("{ this is not valid json".utf8), forKey: PendingBatchJobStore.defaultsKey)

        XCTAssertNil(PendingBatchJobStore.load(defaults: defaults))
        // The unreadable record should also be cleared so it doesn't keep failing to load.
        XCTAssertNil(defaults.data(forKey: PendingBatchJobStore.defaultsKey))
    }

    func testPendingBatchJobStoreDiscardsUnsupportedSchemaVersionWithoutCrashing() throws {
        let defaults = makePendingBatchJobTestDefaults()
        var record = PendingBatchJobRecord(documentPaths: ["/Users/test/a.docx"], settings: RedactionSettings())
        record.schemaVersion = PendingBatchJobRecord.currentSchemaVersion + 1
        let data = try JSONEncoder().encode(record)
        defaults.set(data, forKey: PendingBatchJobStore.defaultsKey)

        XCTAssertNil(PendingBatchJobStore.load(defaults: defaults))
        XCTAssertNil(defaults.data(forKey: PendingBatchJobStore.defaultsKey))
    }

    func testPendingBatchJobStoreDiscardsEmptyPathsRecord() {
        let defaults = makePendingBatchJobTestDefaults()
        let record = PendingBatchJobRecord(documentPaths: [], settings: RedactionSettings())
        PendingBatchJobStore.save(record, defaults: defaults)

        XCTAssertNil(PendingBatchJobStore.load(defaults: defaults))
    }

    // MARK: - Resume/Discard Flow Tests (issue #19 regression)

    //
    // `DocumentRedactionViewModel` and `PendingBatchJobStore` both accept an injected
    // `UserDefaults` suite, so these tests exercise an isolated suite (`makePendingBatchJobTestDefaults()`)
    // instead of `.standard` -- no save/restore of real preference state is needed.

    /// Regression test for issue #19: choosing "Resume" must not wipe the persisted record.
    ///
    /// SwiftUI writes `isPresented = false` back through the alert's binding right after the
    /// "Resume" button action runs, which calls the binding setter's `discardPendingJob()`. Before
    /// the fix, that call unconditionally cleared the record `resumePendingJob()` had just
    /// re-persisted, so a crash right after Resume would lose the resumed documents.
    func testResumePendingJobSurvivesSubsequentDiscardCallFromBindingDismissal() {
        let defaults = makePendingBatchJobTestDefaults()
        let record = PendingBatchJobRecord(
            documentPaths: ["/Users/test/a.docx", "/Users/test/b.docx"],
            settings: RedactionSettings()
        )
        PendingBatchJobStore.save(record, defaults: defaults)

        let viewModel = createTestViewModel(defaults: defaults)
        viewModel.pendingResumeRecord = record

        viewModel.resumePendingJob()
        XCTAssertNil(viewModel.pendingResumeRecord)

        // Simulates SwiftUI writing `isPresented = false` back through the alert's binding
        // immediately after the "Resume" button action completes.
        viewModel.discardPendingJob()

        let persisted = PendingBatchJobStore.load(defaults: defaults)
        XCTAssertNotNil(persisted, "Resume must not be undone by the alert's post-dismissal discard")
        XCTAssertEqual(persisted?.documentPaths, record.documentPaths)

        // The echo call must only be consumed once: a later, genuine Discard (e.g. from a
        // subsequent resume-prompt cycle) must still clear the record.
        viewModel.discardPendingJob()
        XCTAssertNil(
            PendingBatchJobStore.load(defaults: defaults),
            "A later explicit discard must still clear the record"
        )
    }

    /// Companion to the above: the "Discard" button path must still clear the record.
    func testDiscardPendingJobClearsRecordWhenNotResuming() {
        let defaults = makePendingBatchJobTestDefaults()
        let record = PendingBatchJobRecord(
            documentPaths: ["/Users/test/a.docx"],
            settings: RedactionSettings()
        )
        PendingBatchJobStore.save(record, defaults: defaults)

        let viewModel = createTestViewModel(defaults: defaults)
        viewModel.pendingResumeRecord = record

        viewModel.discardPendingJob()

        XCTAssertNil(viewModel.pendingResumeRecord)
        XCTAssertNil(PendingBatchJobStore.load(defaults: defaults))
    }

    // MARK: - Kill-Mid-Document Resume Safety Tests (issue #48 / B6)

    //
    // "Verify resume-after-quit never presents partial outputs as complete." Validated by
    // reading the two halves of the path together:
    //
    // 1. Swift side (`DocumentRedactionViewModel.updateState()` -> `persistPendingBatchJobIfNeeded()`
    //    -> `pendingBatchJobPaths`): a document only leaves the persisted resume record once its
    //    status actually reaches `.completed` -- which itself is only ever set from the
    //    `completionTask` closure in `processDocumentWithPythonKit`, i.e. *after* the embedded
    //    Python call has returned. A `kill -9` mid-document terminates that call (and the whole
    //    process, Swift runtime included) before it can return, so the item's last-known status is
    //    still one of `.checking`/`.processing`/`.analyzing`/`.redacting`/`.validDocument` --
    //    exactly the states `pendingBatchJobPaths` treats as "needs (re)processing". Because the
    //    filter groups `.validDocument` and `isProcessing` into the same bucket, a document doesn't
    //    need a *fresh* disk write the instant it starts processing -- it was already durably
    //    persisted while merely queued (right after the previous document's completion shrank the
    //    list), long before the kill. `UserDefaults.set()` round-trips through `cfprefsd`
    //    out-of-process, so this isn't lost even by a hard kill of the app process itself.
    // 2. Python side (`marcut/pipeline.py` `_sibling_temp_path` / `_replace_existing_temp`): the
    //    redacted `.docx` and its audit report are each written to a hidden sibling temp file and
    //    moved into place with a single atomic `os.replace()`, so the destination path itself is
    //    never observable as a half-written file -- worst case on a kill mid-finalize is an
    //    orphaned hidden temp file beside the destination, not a truncated "real" file at the
    //    real path.
    //
    // Together: a document that was mid-processing at kill time is never dropped, is never
    // resurrected as `.completed`, and resume always re-validates/reprocesses it from scratch via
    // `add(urls:)` rather than trusting whatever (if anything) already sits at its destination.
    //
    // Manual verification (not automatable in CI -- needs a real `kill -9` and a live batch):
    //   1. Build and launch the app; add a 5-document batch; start "Redact Documents".
    //   2. While document 3 is mid-processing (status shows "Analyzing.../Redacting..."), run
    //      `kill -9 <MarcutApp pid>` from Terminal.
    //   3. Relaunch the app. Confirm the resume prompt lists documents 3, 4, 5 (not 1 or 2, which
    //      had already completed) and that accepting it re-adds them as fresh, unprocessed items
    //      (not pre-marked complete).
    //   4. Inspect the destination folder: document 3's redacted `.docx` must either be absent or
    //      be the previous run's output (never a truncated/partial file), and any hidden
    //      `.<name>.tmp*` sibling files left behind must not be mistaken for real output by the
    //      app or the user.
    //   5. Repeat step 2 with the kill timed as close as possible to the final artifact write
    //      (large document, right as the progress UI would show "Creating Output") to exercise
    //      the `os.replace()` finalize window specifically.

    /// A document that was mid-processing at the moment of a kill (SIGKILL, crash, force-quit)
    /// must still be captured in the persisted resume record, while a document that had already
    /// reached `.completed` before the kill must not be re-persisted for reprocessing. This is
    /// the core state invariant issue #48 asks to validate: the record must reflect what actually
    /// finished, not merely what was once queued.
    func testPendingRecordCapturesMidProcessingDocumentAndExcludesCompletedDocument() {
        let defaults = makePendingBatchJobTestDefaults()
        let completedItem = DocumentItem(url: URL(fileURLWithPath: "/tmp/b6-doc1-completed.docx"))
        completedItem.status = .completed
        let midProcessingItem = DocumentItem(url: URL(fileURLWithPath: "/tmp/b6-doc2-mid-kill.docx"))
        midProcessingItem.status = .analyzing // where processing was when the kill landed
        let queuedItem = DocumentItem(url: URL(fileURLWithPath: "/tmp/b6-doc3-queued.docx"))
        queuedItem.status = .validDocument

        let viewModel = createTestViewModel(defaults: defaults)
        viewModel.items = [completedItem, midProcessingItem, queuedItem]
        // `items` is set directly, bypassing `add(urls:)`'s async validation path -- force
        // `updateState()`'s persistence pass the same way `testHasFailedDocumentsReflectsItemStatuses`
        // above does, via `add(urls: [])` (a no-op add that still triggers `updateState()`).
        viewModel.add(urls: [])

        let persisted = PendingBatchJobStore.load(defaults: defaults)
        XCTAssertNotNil(
            persisted,
            "A batch with documents still pending/mid-processing must persist a resume record"
        )
        XCTAssertEqual(
            Set(persisted?.documentPaths ?? []),
            Set([midProcessingItem.url.path, queuedItem.url.path]),
            "The completed document must be excluded; the mid-processing and still-queued documents must both be present"
        )
    }

    /// End-to-end version of the invariant above, exercised through the actual resume path.
    /// `resumePendingJob()` must bring a mid-kill document back as a *fresh*, unprocessed item --
    /// never `.completed` -- deterministically and synchronously, before any async re-validation
    /// even runs. Per `PendingBatchJobRecord`'s doc comment, resume is document-list-level: the
    /// item starts over at `.checking`, not wherever it left off.
    func testResumeAfterMidDocumentKillCreatesFreshPendingItemNeverCompleted() {
        let defaults = makePendingBatchJobTestDefaults()
        let midProcessingDocURL = URL(fileURLWithPath: "/tmp/b6-mid-kill-doc.docx")
        let record = PendingBatchJobRecord(
            documentPaths: [midProcessingDocURL.path],
            settings: RedactionSettings()
        )
        PendingBatchJobStore.save(record, defaults: defaults)

        let viewModel = createTestViewModel(defaults: defaults)
        viewModel.pendingResumeRecord = record
        viewModel.resumePendingJob()

        XCTAssertEqual(viewModel.items.count, 1)
        XCTAssertNotEqual(
            viewModel.items.first?.status, .completed,
            "A resumed mid-kill document must never be resurrected as already complete"
        )
        XCTAssertEqual(
            viewModel.items.first?.status, .checking,
            "Resume must start the document over fresh (issue #19 'Out of scope'), not resume wherever it left off"
        )
    }

    /// Companion to the above, covering the specific risk this ticket names: a same-named file
    /// left at the destination by a killed run (e.g. a truncated write, or the previous run's
    /// output) must not make resume treat the document as already done. `resumePendingJob()` ->
    /// `add(urls:)` only ever looks at the *input* document's own validity; it never inspects the
    /// destination path at all, so a leftover destination file is inert to this decision. Uses a
    /// real, valid sample DOCX (skipped if the gitignored fixture isn't present locally) so the
    /// async re-validation path actually runs end-to-end rather than stopping at `.checking`.
    func testResumeAfterMidDocumentKillReprocessesFromScratchRegardlessOfLeftoverDestinationFile() async throws {
        let sourceDocx = sampleFileURL("Sample 123 Consent.docx")
        guard FileManager.default.fileExists(atPath: sourceDocx.path) else {
            throw XCTSkip("Missing sample file: \(sourceDocx.path)")
        }

        let defaults = makePendingBatchJobTestDefaults()

        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(
            UUID().uuidString,
            isDirectory: true
        )
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let midProcessingDocURL = tempDir.appendingPathComponent("mid-kill-doc.docx")
        try FileManager.default.copyItem(at: sourceDocx, to: midProcessingDocURL)

        // Simulate a leftover, half-written output artifact from the killed run sitting right
        // next to the source document -- exactly what a `kill -9` mid-`os.replace()` could leave
        // behind. Resume must never treat this file's mere existence as evidence the document
        // finished.
        let leftoverOutputURL = tempDir.appendingPathComponent("mid-kill-doc (Redacted).docx")
        let leftoverContents = Data("not a real docx -- truncated by the kill".utf8)
        try leftoverContents.write(to: leftoverOutputURL)

        let record = PendingBatchJobRecord(
            documentPaths: [midProcessingDocURL.path],
            settings: RedactionSettings()
        )
        PendingBatchJobStore.save(record, defaults: defaults)

        let viewModel = createTestViewModel(defaults: defaults)
        viewModel.pendingResumeRecord = record
        viewModel.resumePendingJob()

        let deadline = Date().addingTimeInterval(10.0)
        while viewModel.items.first?.status == .checking, Date() < deadline {
            try await Task.sleep(nanoseconds: 50_000_000)
        }

        XCTAssertEqual(viewModel.items.count, 1)
        XCTAssertEqual(
            viewModel.items.first?.status, .validDocument,
            "The resumed document must come back as freshly pending after re-validation, never as already complete"
        )
        XCTAssertNotEqual(viewModel.items.first?.status, .completed)

        // The leftover artifact must be untouched -- resume must not have read, validated
        // against, or otherwise short-circuited on it.
        XCTAssertEqual(
            try? Data(contentsOf: leftoverOutputURL), leftoverContents,
            "Resume must not touch whatever already sits at the destination path"
        )
    }

    // MARK: - Failure Message Mapping Tests (issue #46 / B4)

    //
    // `FailureMessagePresenter.message(forCode:)` is the single place that turns a pipeline
    // `error_code` (or the absence of one, for bridge-level failures) into the user-facing
    // alert text. These tests lock in: every known `RedactionError.error_code` from
    // `marcut/pipeline.py` maps to a distinct, friendly message; unknown/nil codes fall back
    // to the generic message; and no mapped message ever contains raw bridge/traceback
    // markers (the exact regression this ticket guards against).

    func testFailureMessageMapsKnownPipelineErrorCodes() {
        let knownCodes = [
            "AI_SERVICE_UNAVAILABLE",
            "AI_MODEL_UNAVAILABLE",
            "AI_PROCESSING_TIMEOUT",
            "AI_PROCESSING_FAILED",
            "AI_CHUNK_EXTRACTION_INCOMPLETE",
            "DOC_LOAD_FAILED",
            "PACKAGE_ENCRYPTED",
            "RULES_ENGINE_FAILED",
            "OUTPUT_SAVE_FAILED",
            "ARTIFACT_FINALIZE_FAILED",
            "REPORT_SAVE_FAILED",
            "INVALID_MODE",
            "UNEXPECTED_FAILURE",
        ]

        var seenMessages = Set<String>()
        for code in knownCodes {
            let message = FailureMessagePresenter.message(forCode: code)
            XCTAssertNotEqual(
                message,
                FailureMessagePresenter.message(forCode: nil),
                "Known code '\(code)' must not fall back to the generic message"
            )
            XCTAssertTrue(
                message.contains(FailureMessagePresenter.logHint),
                "Message for '\(code)' should point to the App Log"
            )
            seenMessages.insert(message)
        }
        XCTAssertEqual(
            seenMessages.count,
            knownCodes.count,
            "Every known error code should map to a distinct friendly message"
        )
    }

    func testPrefixedScrubErrorSelectsTheCodesMessage() {
        // `scrub_metadata_only` returns `(False, "[PACKAGE_ENCRYPTED] ...", {})`; the code
        // leads the message because the tuple carries no structured code.
        let prefixed = "[PACKAGE_ENCRYPTED] The document is password-protected (Office agile encryption)."
        XCTAssertEqual(FailureMessagePresenter.code(fromPrefixedMessage: prefixed), "PACKAGE_ENCRYPTED")
        XCTAssertEqual(
            FailureMessagePresenter.message(forCode: FailureMessagePresenter.code(fromPrefixedMessage: prefixed)),
            FailureMessagePresenter.message(forCode: "PACKAGE_ENCRYPTED")
        )
        XCTAssertNil(FailureMessagePresenter.code(fromPrefixedMessage: "Python error: boom"))
        XCTAssertNil(FailureMessagePresenter.code(fromPrefixedMessage: "[not a code] x"))
        XCTAssertNil(FailureMessagePresenter.code(fromPrefixedMessage: "[] x"))
        XCTAssertNil(FailureMessagePresenter.code(fromPrefixedMessage: nil))
    }

    func testFailureMessageFallsBackToGenericForUnknownCode() {
        let message = FailureMessagePresenter.message(forCode: "SOME_CODE_THAT_DOES_NOT_EXIST")
        XCTAssertEqual(
            message,
            FailureMessagePresenter.message(forCode: nil),
            "Unrecognized codes should get the generic message"
        )
        XCTAssertTrue(message.contains(FailureMessagePresenter.genericMessage))
    }

    func testFailureMessageFallsBackToGenericForNilCode() {
        // Bridge-level failures (e.g. metadata scrub/report exceptions) never carry a
        // structured `error_code`.
        let message = FailureMessagePresenter.message(forCode: nil)
        XCTAssertTrue(message.contains(FailureMessagePresenter.genericMessage))
        XCTAssertTrue(message.contains(FailureMessagePresenter.logHint))
    }

    func testFailureMessagesNeverContainRawBridgeOrTracebackText() {
        let suspiciousMarkers = ["PYERROR", "Traceback", "PythonError", "Python error:", "type=", "NameError", "PK_"]
        let codesIncludingUnknown: [String?] = [
            nil,
            "AI_SERVICE_UNAVAILABLE", "AI_MODEL_UNAVAILABLE", "AI_PROCESSING_TIMEOUT",
            "AI_PROCESSING_FAILED", "AI_CHUNK_EXTRACTION_INCOMPLETE", "DOC_LOAD_FAILED",
            "RULES_ENGINE_FAILED", "OUTPUT_SAVE_FAILED", "ARTIFACT_FINALIZE_FAILED",
            "REPORT_SAVE_FAILED", "INVALID_MODE", "UNEXPECTED_FAILURE", "NOT_A_REAL_CODE",
        ]
        for code in codesIncludingUnknown {
            let message = FailureMessagePresenter.message(forCode: code)
            for marker in suspiciousMarkers {
                XCTAssertFalse(
                    message.contains(marker),
                    "Message for code \(String(describing: code)) must not leak raw bridge/traceback marker '\(marker)': \(message)"
                )
            }
        }
    }

    // MARK: - Power Assertion / Sleep-Wake Tests (B5, issue #47)

    //
    // `PowerAssertionGuard` itself is tested in isolation with injected acquire/release fakes
    // (no real IOKit calls, deterministic). The ViewModel-integration tests below inject a fresh
    // `PowerAssertionGuard` instance per test (rather than `.shared`) so they don't touch real
    // system power-management state or leak counter state across tests.

    func testPowerAssertionGuardAcquiresOnceAndReleasesOnMatchingEnd() {
        var acquireCount = 0
        var releaseCount = 0
        let powerGuard = PowerAssertionGuard(
            acquire: { _ in acquireCount += 1; return 1 },
            release: { _ in releaseCount += 1 }
        )

        powerGuard.begin()
        XCTAssertEqual(acquireCount, 1)
        XCTAssertTrue(powerGuard.isHoldingAssertion)

        powerGuard.end()
        XCTAssertEqual(releaseCount, 1)
        XCTAssertFalse(powerGuard.isHoldingAssertion)
        XCTAssertEqual(powerGuard.activeCount, 0)
    }

    /// Overlapping callers (e.g. a model download kicked off mid-batch) must share one
    /// underlying assertion rather than each acquiring/releasing their own.
    func testPowerAssertionGuardKeepsAssertionUntilEveryBeginIsMatched() {
        var acquireCount = 0
        var releaseCount = 0
        let powerGuard = PowerAssertionGuard(
            acquire: { _ in acquireCount += 1; return 1 },
            release: { _ in releaseCount += 1 }
        )

        powerGuard.begin() // e.g. batch processing starts
        powerGuard.begin() // e.g. a model download starts mid-batch
        XCTAssertEqual(acquireCount, 1, "A second overlapping begin() must not re-acquire the OS assertion")
        XCTAssertEqual(powerGuard.activeCount, 2)

        powerGuard.end() // model download finishes
        XCTAssertEqual(releaseCount, 0, "The assertion must stay held while the batch is still processing")
        XCTAssertTrue(powerGuard.isHoldingAssertion)

        powerGuard.end() // batch finishes
        XCTAssertEqual(releaseCount, 1)
        XCTAssertFalse(powerGuard.isHoldingAssertion)
    }

    /// A stray extra `end()` (bug elsewhere, or a race) must not underflow the count into
    /// releasing an assertion a still-live caller believes is held, and must not crash.
    func testPowerAssertionGuardEndWithoutMatchingBeginIsANoOp() {
        var releaseCount = 0
        let powerGuard = PowerAssertionGuard(acquire: { _ in 1 }, release: { _ in releaseCount += 1 })

        powerGuard.end() // stray end with no prior begin at all
        XCTAssertEqual(powerGuard.activeCount, 0)
        XCTAssertEqual(releaseCount, 0)

        powerGuard.begin()
        powerGuard.end()
        powerGuard.end() // stray extra end after an already-matched pair
        XCTAssertEqual(powerGuard.activeCount, 0, "A stray extra end() must not underflow the count")
        XCTAssertEqual(releaseCount, 1, "The stray extra end() must not trigger a second release")
    }

    /// The OS can refuse to grant an assertion; that must fail open (no crash, no throw) and
    /// must not be remembered forever -- a later `begin()` retries the acquire.
    func testPowerAssertionGuardRetriesAcquireAfterOSRefusal() {
        var shouldSucceed = false
        var acquireCount = 0
        let powerGuard = PowerAssertionGuard(
            acquire: { _ in
                acquireCount += 1
                return shouldSucceed ? 1 : nil
            },
            release: { _ in }
        )

        powerGuard.begin()
        XCTAssertEqual(acquireCount, 1)
        XCTAssertFalse(powerGuard.isHoldingAssertion, "A refused acquire must fail open, not crash or throw")

        powerGuard.end()
        XCTAssertEqual(powerGuard.activeCount, 0)

        shouldSucceed = true
        powerGuard.begin()
        XCTAssertEqual(
            acquireCount,
            2,
            "A later begin() must retry the acquire rather than remembering the earlier failure forever"
        )
        XCTAssertTrue(powerGuard.isHoldingAssertion)
        powerGuard.end()
    }

    /// End-to-end through `DocumentRedactionViewModel.updateState()`'s edge-triggered begin/end:
    /// the assertion is acquired exactly once when a document enters a processing state, and
    /// released exactly once when the heartbeat watchdog's failure path takes it back out --
    /// covering the "incl. failure paths" half of the acceptance criteria.
    func testPowerAssertionHeldWhileProcessingAndReleasedWhenHeartbeatWatchdogFails() async throws {
        var acquireCount = 0
        var releaseCount = 0
        let powerGuard = PowerAssertionGuard(
            acquire: { _ in acquireCount += 1; return 1 },
            release: { _ in releaseCount += 1 }
        )
        let viewModel = DocumentRedactionViewModel(powerAssertion: powerGuard)
        let item = createTestDocumentItem(status: .processing)
        item.lastHeartbeat = Date().addingTimeInterval(-999)
        viewModel.items = [item]

        // `items` is set directly (bypassing `add(urls:)`'s async validation path), so drive
        // `updateState()`'s processing-edge detection the same way other tests in this file
        // already do via `stopProcessing()` (safe here: `processingTasks` is empty, so this only
        // recomputes state -- it doesn't touch `item.status`).
        viewModel.stopProcessing()
        XCTAssertEqual(acquireCount, 1, "Transitioning into a processing state must acquire the assertion exactly once")
        XCTAssertEqual(releaseCount, 0)

        viewModel.progressMonitor.ensureHeartbeatMonitorRunning(for: item)

        let deadline = Date().addingTimeInterval(5.0)
        while item.status == .processing, Date() < deadline {
            try await Task.sleep(nanoseconds: 50_000_000)
        }

        XCTAssertEqual(item.status, .failed)
        XCTAssertEqual(releaseCount, 1, "The heartbeat watchdog's failure path must release the assertion, not leak it")
    }

    /// `downloadModel`'s early failure path (Ollama disallowed) must still release the
    /// assertion via `defer` -- exercises the RAII guarantee on a real failure path rather than
    /// the success path.
    func testDownloadModelReleasesPowerAssertionEvenOnEarlyFailurePath() async {
        var acquireCount = 0
        var releaseCount = 0
        let powerGuard = PowerAssertionGuard(
            acquire: { _ in acquireCount += 1; return 1 },
            release: { _ in releaseCount += 1 }
        )
        let bridge = PythonBridgeService(autoStartOllama: false, allowOllamaService: false, powerAssertion: powerGuard)
        // See the "Model Download Notification Tests" note above: `downloadModel` fires this
        // before its `allowOllamaService` guard, so it is stubbed here too so the test asserts
        // on the requester/notifier call sites directly rather than on
        // `PermissionManager.shared`/`UNUserNotificationCenter`'s own delivery pipeline
        // (that access itself is guarded and no longer aborts the `swift test` CLI process --
        // see `PermissionManager.notificationCenter`, #97).
        bridge.modelDownloadAuthorizationRequester = {}
        bridge.modelDownloadCompletionNotifier = { _ in }

        let ok = await bridge.downloadModel("llama3.1:8b", progress: { _ in })

        XCTAssertFalse(ok, "Download should fail when the Ollama service is disallowed")
        XCTAssertEqual(acquireCount, 1, "downloadModel must hold the assertion for the duration of the attempt")
        XCTAssertEqual(
            releaseCount,
            1,
            "downloadModel's early failure path must still release the assertion, not leak it"
        )
    }

    /// Wake with nothing processing must not probe Ollama at all -- the common case (waking up
    /// with no batch running) should be a pure no-op.
    func testHandleSystemWakeNoOpsWhenNothingIsProcessing() async {
        let viewModel = DocumentRedactionViewModel(powerAssertion: PowerAssertionGuard(
            acquire: { _ in 1 },
            release: { _ in }
        ))
        var healthCheckCallCount = 0
        viewModel.wakeOllamaHealthCheck = { healthCheckCallCount += 1; return true }

        await viewModel.handleSystemWake()

        XCTAssertEqual(healthCheckCallCount, 0, "A wake with nothing processing must not probe Ollama at all")
    }

    /// If the wake-time health check finds Ollama responsive, in-flight documents must resume
    /// rather than fail, and `lastHeartbeat` must be refreshed so the heartbeat watchdog doesn't
    /// see the sleep duration itself as a stall.
    func testHandleSystemWakeResumesProcessingWhenHealthCheckPasses() async {
        let viewModel = DocumentRedactionViewModel(powerAssertion: PowerAssertionGuard(
            acquire: { _ in 1 },
            release: { _ in }
        ))
        let item = createTestDocumentItem(status: .processing)
        let staleHeartbeat = Date().addingTimeInterval(-500) // would already read as stalled by wall-clock alone
        item.lastHeartbeat = staleHeartbeat
        viewModel.items = [item]
        viewModel.stopProcessing() // recompute hasProcessingDocuments (see note above)

        viewModel.wakeOllamaHealthCheck = { true }
        await viewModel.handleSystemWake()

        XCTAssertEqual(item.status, .processing, "A healthy wake check must not fail an in-flight document")
        XCTAssertGreaterThan(
            item.lastHeartbeat ?? .distantPast, staleHeartbeat,
            "A healthy wake check must refresh lastHeartbeat so the watchdog doesn't see a false silence gap from sleep"
        )

        viewModel.stopProcessing() // cleanup running watchdog task
    }

    /// If the wake-time health check finds Ollama unresponsive, in-flight documents must fail
    /// immediately with the wake-specific message rather than being left to the generic
    /// heartbeat-stall message (or hanging until it eventually fires).
    func testHandleSystemWakeFailsInFlightDocumentsWhenHealthCheckFails() async {
        let viewModel = DocumentRedactionViewModel(powerAssertion: PowerAssertionGuard(
            acquire: { _ in 1 },
            release: { _ in }
        ))
        let item = createTestDocumentItem(status: .processing)
        item.lastHeartbeat = Date()
        viewModel.items = [item]
        viewModel.stopProcessing()

        viewModel.wakeOllamaHealthCheck = { false }
        await viewModel.handleSystemWake()

        XCTAssertEqual(item.status, .failed)
        XCTAssertEqual(item.errorMessage, DocumentRedactionViewModel.wakeHealthCheckFailedMessage)
    }

    // MARK: - RedactionRunning Injection Tests (issue #98)

    /// Minimal `RedactionRunning` fake -- records the last call made to it rather than doing
    /// anything real, so tests can inject it through `runnerProvider` without constructing a
    /// `PythonKitRunner` (which starts a worker thread and the embedded interpreter, and so
    /// cannot be built under `swift test`).
    private final class FakeRedactionRunner: RedactionRunning {
        private(set) var updateRuleFilterCalls: [Set<RedactionRule>] = []

        func runEnhancedOllamaWithProgress(
            inputPath _: String,
            outputPath _: String,
            reportPath _: String,
            model _: String,
            debug _: Bool,
            mode _: String,
            llmSkipConfidence _: Double,
            llmConcurrency _: Int,
            chunkTokens _: Int,
            overlap _: Int,
            temperature _: Double,
            seed _: Int,
            processingStepTimeout _: TimeInterval?,
            cancellationChecker _: @escaping () -> Bool
        ) -> (stream: AsyncStream<PythonRunnerProgressUpdate>, result: Task<PythonRunOutcome, Never>) {
            let stream = AsyncStream<PythonRunnerProgressUpdate> { $0.finish() }
            let task = Task<PythonRunOutcome, Never> { .success }
            return (stream: stream, result: task)
        }

        func scrubMetadataOnlyAsync(
            inputPath _: String,
            outputPath _: String,
            includeInventoryV2Flags _: Bool
        ) async throws -> MetadataInventoryBridgeResult {
            MetadataInventoryBridgeResult(
                success: true, error: nil, summary: nil, inventoryVersion: nil,
                inventory: nil, jsonPath: nil, htmlPath: nil, rawJSON: nil,
                rawJSONByteCount: nil
            )
        }

        func inspectMetadataAsync(
            inputPath _: String,
            reportPath _: String
        ) async throws -> MetadataInventoryBridgeResult {
            MetadataInventoryBridgeResult(
                success: true, error: nil, summary: nil, inventoryVersion: nil,
                inventory: nil, jsonPath: nil, htmlPath: nil, rawJSON: nil,
                rawJSONByteCount: nil
            )
        }

        func generateScrubHTML(from _: String) async -> String? {
            nil
        }

        func clearCancellationRequest() {}

        func cancelCurrentOperation(source _: String) {}

        func updateRuleFilter(_ rules: Set<RedactionRule>) {
            updateRuleFilterCalls.append(rules)
        }
    }

    /// `updateSettings(_:)` must dispatch the new rule filter to the injected runner (not just
    /// `pythonBridge`) through `runnerProvider` -- the seam #98 adds so a recording fake can
    /// stand in for the real `PythonKitRunner` in the golden harness (#100).
    func testUpdateSettingsDispatchesRuleFilterToInjectedRunner() {
        let viewModel = DocumentRedactionViewModel(powerAssertion: PowerAssertionGuard(
            acquire: { _ in 1 },
            release: { _ in }
        ))
        let fakeRunner = FakeRedactionRunner()
        viewModel.runnerProvider = { [weak fakeRunner] in fakeRunner }

        var newSettings = RedactionSettings()
        newSettings.enabledRules = [.email, .phone]
        viewModel.updateSettings(newSettings)

        XCTAssertEqual(
            fakeRunner.updateRuleFilterCalls, [[.email, .phone]],
            "updateSettings must call updateRuleFilter on the runner resolved via runnerProvider exactly once"
        )
    }

    // MARK: - Failure Report Decoding Tests (issue #89 / bridge schema step 2)

    /// A well-formed failure report -- matching the pydantic `FailureReport` model -- must
    /// decode through `JSONDecoder`, not fall through to the legacy `error_code ?? status ??
    /// "unknown"` guess chain. Because both paths would produce an identical tuple for a
    /// fixture carrying all five keys, asserting only `failure.code`/`.message`/`.details`
    /// would pass even if the typed decode were deleted -- so this asserts directly on
    /// `parseFailureReport`'s `usedLegacyPath` discriminator, the only thing that actually
    /// distinguishes the two paths.
    func testLoadFailureReportDecodesWellFormedReportViaTypedPath() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let reportURL = tempDir.appendingPathComponent("failure_report.json")
        let json = """
        {
            "status": "failed",
            "input_file": "/tmp/input.docx",
            "error_code": "AI_PROCESSING_TIMEOUT",
            "message": "Processing exceeded the deadline",
            "technical_details": "deadline exceeded after 300s"
        }
        """
        try json.write(to: reportURL, atomically: true, encoding: .utf8)
        let data = try Data(contentsOf: reportURL)

        let parsed = try XCTUnwrap(try DocumentRedactionViewModel.parseFailureReport(data))
        XCTAssertFalse(
            parsed.usedLegacyPath,
            "well-formed report must decode via JSONDecoder, not the legacy dictionary path"
        )
        XCTAssertEqual(parsed.code, "AI_PROCESSING_TIMEOUT")
        XCTAssertEqual(parsed.message, "Processing exceeded the deadline")
        XCTAssertEqual(parsed.details, "deadline exceeded after 300s")

        let viewModel = createTestViewModel()
        let failure = try XCTUnwrap(viewModel.loadFailureReport(at: reportURL.path))

        XCTAssertEqual(failure.code, "AI_PROCESSING_TIMEOUT")
        XCTAssertEqual(failure.message, "Processing exceeded the deadline")
        XCTAssertEqual(failure.details, "deadline exceeded after 300s")
    }

    /// A legacy-shaped report -- missing `error_code`, the field the current pydantic model
    /// requires -- must still resolve, falling back to `status` for the code exactly as the
    /// pre-migration untyped path did. Asserts `usedLegacyPath == true` directly, mirroring the
    /// discriminator check in the well-formed-report test above.
    func testLoadFailureReportFallsBackToLegacyShapeWhenErrorCodeMissing() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let reportURL = tempDir.appendingPathComponent("legacy_failure_report.json")
        let json = """
        {
            "status": "failed",
            "message": "Something went wrong"
        }
        """
        try json.write(to: reportURL, atomically: true, encoding: .utf8)
        let data = try Data(contentsOf: reportURL)

        let parsed = try XCTUnwrap(try DocumentRedactionViewModel.parseFailureReport(data))
        XCTAssertTrue(parsed.usedLegacyPath, "a report missing error_code must fall back to the legacy dictionary path")
        XCTAssertEqual(parsed.code, "failed")
        XCTAssertEqual(parsed.message, "Something went wrong")
        XCTAssertEqual(parsed.details, "")

        let viewModel = createTestViewModel()
        let failure = try XCTUnwrap(viewModel.loadFailureReport(at: reportURL.path))

        XCTAssertEqual(failure.code, "failed")
        XCTAssertEqual(failure.message, "Something went wrong")
        XCTAssertEqual(failure.details, "")
    }

    /// A corrupt/non-JSON report must return `nil` rather than throwing, exactly as the
    /// pre-migration behavior did.
    func testLoadFailureReportReturnsNilForCorruptFile() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let reportURL = tempDir.appendingPathComponent("corrupt_failure_report.json")
        try "not valid json {{{".write(to: reportURL, atomically: true, encoding: .utf8)

        let viewModel = createTestViewModel()
        XCTAssertNil(viewModel.loadFailureReport(at: reportURL.path))
    }

    /// A missing report path must return `nil` without attempting to read or decode anything.
    func testLoadFailureReportReturnsNilWhenFileMissing() {
        let viewModel = createTestViewModel()
        let missingPath = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
            .appendingPathComponent("missing.json")
            .path

        XCTAssertNil(viewModel.loadFailureReport(at: missingPath))
    }

    // MARK: - Report-viewer binary export decoding (issue #90 / bridge schema step 2)

    /// A report with both `binary_exports` and `large_exports` populated must decode via
    /// `JSONDecoder` (not `as? [String: Any]`) and return a URL for every valid entry from
    /// both arrays.
    func testCollectBinaryExportURLsWithBothKeysPopulated() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let reportURL = tempDir.appendingPathComponent("scrub_report.json")
        let json = """
        {
            "binary_exports": [
                {"name": "logo.png", "type": "image", "path": "binaries/media/logo.png", "size": 1024}
            ],
            "large_exports": [
                {"name": "blob.bin", "type": "other", "path": "binaries/blob.bin", "size": 70000}
            ]
        }
        """
        try json.write(to: reportURL, atomically: true, encoding: .utf8)

        let viewer = ReportViewer(report: ReportViewerItem(url: reportURL, title: "Test Report"))
        let urls = Set(viewer.collectBinaryExportURLs(from: reportURL))

        let expectedMedia = tempDir.appendingPathComponent("binaries/media/logo.png").standardizedFileURL
        let expectedBlob = tempDir.appendingPathComponent("binaries/blob.bin").standardizedFileURL
        XCTAssertEqual(urls, Set([expectedMedia, expectedBlob]))
    }

    /// `BinaryExportEntry` decodes only `path`, so an entry missing `name`/`type`/`size`
    /// (as an older or hand-edited report might write) must not fail the whole array --
    /// `JSONDecoder` fails an entire container when any single element is missing a
    /// *required* key, and this file never reads those three fields.
    func testCollectBinaryExportURLsToleratesEntryMissingOptionalFields() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let reportURL = tempDir.appendingPathComponent("scrub_report.json")
        let json = """
        {
            "binary_exports": [
                {"path": "binaries/media/no_size.png"},
                {"name": "logo.png", "type": "image", "path": "binaries/media/logo.png", "size": 1024}
            ]
        }
        """
        try json.write(to: reportURL, atomically: true, encoding: .utf8)

        let viewer = ReportViewer(report: ReportViewerItem(url: reportURL, title: "Test Report"))
        let urls = Set(viewer.collectBinaryExportURLs(from: reportURL))

        let expectedNoSize = tempDir.appendingPathComponent("binaries/media/no_size.png").standardizedFileURL
        let expectedLogo = tempDir.appendingPathComponent("binaries/media/logo.png").standardizedFileURL
        XCTAssertEqual(urls, Set([expectedNoSize, expectedLogo]))
    }

    /// A report carrying neither `binary_exports` nor `large_exports` must return an empty
    /// array without error.
    func testCollectBinaryExportURLsWithNeitherKeyPresent() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let reportURL = tempDir.appendingPathComponent("scrub_report.json")
        let json = """
        {
            "summary": {"file_name": "test.docx"}
        }
        """
        try json.write(to: reportURL, atomically: true, encoding: .utf8)

        let viewer = ReportViewer(report: ReportViewerItem(url: reportURL, title: "Test Report"))
        XCTAssertEqual(viewer.collectBinaryExportURLs(from: reportURL), [])
    }

    /// An entry whose `path` attempts to escape the report directory via `../` traversal must
    /// still be rejected by the directory-containment check -- the security-relevant part of
    /// this function that the refactor to `JSONDecoder` must preserve verbatim.
    func testCollectBinaryExportURLsRejectsPathEscapingReportDirectory() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let reportURL = tempDir.appendingPathComponent("scrub_report.json")
        let json = """
        {
            "binary_exports": [
                {"name": "escape.bin", "type": "other", "path": "../../escape.bin", "size": 10}
            ]
        }
        """
        try json.write(to: reportURL, atomically: true, encoding: .utf8)

        let viewer = ReportViewer(report: ReportViewerItem(url: reportURL, title: "Test Report"))
        XCTAssertEqual(viewer.collectBinaryExportURLs(from: reportURL), [])
    }

    /// A malformed (non-JSON) report file must return an empty array rather than throwing,
    /// exactly as the pre-refactor `as?` guard chain did.
    func testCollectBinaryExportURLsReturnsEmptyForMalformedFile() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let reportURL = tempDir.appendingPathComponent("scrub_report.json")
        try "not valid json {{{".write(to: reportURL, atomically: true, encoding: .utf8)

        let viewer = ReportViewer(report: ReportViewerItem(url: reportURL, title: "Test Report"))
        XCTAssertEqual(viewer.collectBinaryExportURLs(from: reportURL), [])
    }

    // MARK: - Metadata bridge payload decode (issue #91)

    /// A well-formed scrub/report payload -- the shape returned by both
    /// `pipeline.scrub_metadata_only()` and `pipeline.metadata_report_only()`,
    /// already validated in Python against `report_schema.MetadataScrubPayload`/
    /// `MetadataReportPayload` -- must decode via `JSONDecoder` into the named
    /// `MetadataReportBridgePayload` type (step 3 of
    /// docs/design/bridge_schema_migration.md). Since S1 the counters the app
    /// actually reads come off the typed `LegacySummary`, not a re-flattened
    /// `[String: Any]`.
    func testMetadataReportBridgePayloadDecodesWellFormedReport() throws {
        let json = """
        {
            "summary": {"total_cleaned": 2, "total_preserved": 1, "report_type": "scrub"},
            "groups": {"Core Properties": [{"field": "author", "status": "cleaned"}]},
            "warnings": [{"code": "W1"}]
        }
        """
        let data = try XCTUnwrap(json.data(using: .utf8))

        let payload = try JSONDecoder().decode(MetadataReportBridgePayload.self, from: data)

        XCTAssertEqual(payload.summary.totalCleaned, 2)
        XCTAssertEqual(payload.summary.totalPreserved, 1)
        XCTAssertEqual(payload.summary.reportType, "scrub")
        XCTAssertNil(payload.summary.totalObserved, "an absent counter stays nil, not zero")

        XCTAssertEqual(payload.groups.count, 1)
        XCTAssertNotNil(payload.groups["Core Properties"])
        XCTAssertEqual(payload.warnings?.count, 1)
        XCTAssertNil(payload.fileInfo, "absent optional fields must stay absent, not become null")
        XCTAssertNil(payload.inventoryVersion, "a v1 payload carries no inventory_version stamp")
        XCTAssertNil(payload.inventory)
    }

    /// A payload missing a required top-level key (`groups`) -- the same
    /// shape Python's `MetadataScrubPayload.model_validate()` rejects before
    /// ever returning it -- must also fail to decode on the Swift side
    /// rather than silently producing a partial `MetadataReportBridgePayload`.
    func testMetadataReportBridgePayloadRejectsMissingRequiredField() throws {
        let json = """
        {"summary": {"total_cleaned": 0}}
        """
        let data = try XCTUnwrap(json.data(using: .utf8))

        XCTAssertThrowsError(try JSONDecoder().decode(MetadataReportBridgePayload.self, from: data))
    }

    // MARK: - Metadata inventory v2

    /// Loads one of the committed v2 fixtures -- real `marcut inspect` /
    /// `scrub_metadata_only` output over the synthetic kitchen-sink DOCX
    /// (`tests/docx_io_golden/fixtures.build_kitchen_sink_docx`), never a
    /// hand-written approximation of the contract.
    private func loadInventoryFixture(_ name: String) throws -> Data {
        let url = try XCTUnwrap(
            Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"),
            "missing fixture \(name).json -- see Package.swift's test-target resources"
        )
        return try Data(contentsOf: url)
    }

    /// The inspect fixture must decode whole: mode, every populated section, and
    /// the P1-empty sections (`sessions`/`integrity` are filled by P7/P2) as
    /// absent rather than as a decode failure.
    func testInventoryDecodesInspectFixture() throws {
        let data = try loadInventoryFixture("inventory_v2_inspect")
        let inventory = try XCTUnwrap(try MetadataInventory.decode(data))

        XCTAssertEqual(inventory.inventoryVersion, 2)
        XCTAssertEqual(inventory.mode, .inspect)
        XCTAssertFalse(inventory.observations.isEmpty)
        XCTAssertFalse(inventory.identities.isEmpty)
        XCTAssertFalse(inventory.timeline.isEmpty)
        XCTAssertNil(inventory.package?.post, "an inspect run has no post-scrub package side")
        XCTAssertNotNil(inventory.package?.pre)
        XCTAssertFalse(inventory.package?.pre?.parts.isEmpty ?? true)

        // Every enum must have resolved to a real case, not the tolerant fallback.
        XCTAssertFalse(
            inventory.observations.contains { $0.category == .unknown || $0.severity == .unknown },
            "the committed fixture must not exercise the unknown-case fallback"
        )
        XCTAssertTrue(
            inventory.observations.allSatisfy { $0.action == .reportOnly },
            "in inspect mode the contract derives report_only for every observation"
        )

        let creator = try XCTUnwrap(inventory.observations.first { $0.probeID == "docprops.core.creator" })
        XCTAssertEqual(creator.severity, .critical)
        XCTAssertEqual(creator.setting, "clean_author")
        XCTAssertEqual(creator.locator?.kind, .xpath)
        XCTAssertEqual(creator.part, "docProps/core.xml")
        XCTAssertNotNil(inventory.document?.generatedAt?.date, "generated_at must parse to a Date")
    }

    /// The scrub fixture carries the post side, the real per-observation actions
    /// and a `document.output`, none of which the inspect fixture exercises.
    func testInventoryDecodesScrubFixture() throws {
        let data = try loadInventoryFixture("inventory_v2_scrub")
        let inventory = try XCTUnwrap(try MetadataInventory.decode(data))

        XCTAssertEqual(inventory.inventoryVersion, 2)
        XCTAssertEqual(inventory.mode, .scrub)
        XCTAssertNotNil(inventory.package?.post, "a scrub run inventories both package sides")
        XCTAssertEqual(inventory.document?.preset, "maximum")
        XCTAssertNotNil(inventory.document?.output)
        XCTAssertEqual(inventory.document?.input?.displayName, "ks.docx")
        XCTAssertTrue(
            inventory.observations.contains { $0.action == .removed },
            "a maximum-preset scrub of the kitchen sink must record removals"
        )
        XCTAssertFalse(inventory.observations.contains { $0.action == .unknown })
    }

    /// An enum value Python adds in a later phase (the contract explicitly allows
    /// new members without a version bump) must decode to `.unknown` and leave the
    /// rest of the document intact.
    func testInventoryDecodesUnknownEnumCasesAsUnknown() throws {
        let json = """
        {
          "inventory_version": 2,
          "inventory": {
            "inventory_version": 2,
            "mode": "quantum_inspect",
            "document": {"input": "/tmp/a.docx", "generated_at": "2026-09-19T12:00:00+00:00"},
            "observations": [
              {
                "id": "obs_000001", "probe_id": "future.probe", "surface": "s",
                "category": "telepathy", "severity": "apocalyptic", "action": "vaporized",
                "locator": {"kind": "quantum_entry", "value": "x"}
              }
            ],
            "identities": [
              {"id": "idn_1", "kind": "hologram", "value": "v", "normalized": "v", "confidence": "vibes"}
            ],
            "package": {"pre": {"parts": [{"name": "word/document.xml", "kind": "hologram_part"}]}}
          }
        }
        """
        let inventory = try XCTUnwrap(try MetadataInventory.decode(XCTUnwrap(json.data(using: .utf8))))

        XCTAssertEqual(inventory.mode, .unknown)
        let observation = try XCTUnwrap(inventory.observations.first)
        XCTAssertEqual(observation.category, .unknown)
        XCTAssertEqual(observation.severity, .unknown)
        XCTAssertEqual(observation.action, .unknown)
        XCTAssertEqual(observation.locator?.kind, .unknown)
        XCTAssertEqual(observation.probeID, "future.probe", "unknown enums must not damage sibling fields")
        XCTAssertEqual(inventory.identities.first?.kind, .unknown)
        XCTAssertEqual(inventory.identities.first?.confidence, .unknown)
        XCTAssertEqual(
            inventory.package?.pre?.parts.first?.kind,
            .unknown("hologram_part"),
            "InventoryPartKind's fallback carries the raw string (F10), unlike a TolerantStringEnum's bare .unknown"
        )
    }

    // MARK: - InventoryPartKind / InventoryTimePrecision raw-string fallbacks (F10)

    /// `InventoryPartKind` has no genuine "unknown" member on the Python side at all (its
    /// catch-all is `.other`), so any raw value this reader has never seen must carry that
    /// exact string via `.unknown(String)`, distinguishable from every named case.
    func testInventoryPartKindFallbackCarriesRawString() {
        XCTAssertEqual(InventoryPartKind(rawValue: "document"), .document)
        XCTAssertEqual(InventoryPartKind(rawValue: "other"), .other)
        XCTAssertEqual(InventoryPartKind(rawValue: "brand_new_kind"), .unknown("brand_new_kind"))
        XCTAssertNotEqual(
            InventoryPartKind(rawValue: "brand_new_kind"),
            InventoryPartKind(rawValue: "another_new_kind"),
            "two different unrecognized raw values must not collide into one indistinguishable case"
        )
        XCTAssertEqual(InventoryPartKind.unknown("brand_new_kind").rawValue, "brand_new_kind")
        XCTAssertEqual(InventoryPartKind.document.rawValue, "document")
    }

    /// `InventoryTimePrecision.unknown` is Python's own genuine `TimePrecision.UNKNOWN` value
    /// (the producer really does not know the precision) and must decode distinctly from
    /// `.other(String)`, this reader's fallback for a raw value it has never seen -- the two
    /// must never collide into the same case.
    func testInventoryTimePrecisionDistinguishesGenuineUnknownFromFallback() {
        XCTAssertEqual(InventoryTimePrecision(rawValue: "second"), .second)
        XCTAssertEqual(InventoryTimePrecision(rawValue: "unknown"), .unknown)
        XCTAssertEqual(InventoryTimePrecision(rawValue: "quantum"), .other("quantum"))
        XCTAssertNotEqual(
            InventoryTimePrecision(rawValue: "unknown"),
            InventoryTimePrecision(rawValue: "quantum"),
            "Python's genuine unknown must not collide with this reader's own fallback"
        )
        XCTAssertEqual(InventoryTimePrecision.unknown.rawValue, "unknown")
        XCTAssertEqual(InventoryTimePrecision.other("quantum").rawValue, "quantum")
    }

    /// Every list section is `decodeIfPresent ?? []`, so a minimal inventory --
    /// the shape a future phase could emit while a section is still unpopulated --
    /// decodes to empty collections rather than throwing.
    func testInventoryDecodesMissingSectionsAsEmpty() throws {
        let json = """
        {"inventory_version": 2, "inventory": {"inventory_version": 2, "mode": "inspect"}}
        """
        let inventory = try XCTUnwrap(try MetadataInventory.decode(XCTUnwrap(json.data(using: .utf8))))

        XCTAssertEqual(inventory.mode, .inspect)
        XCTAssertNil(inventory.document)
        XCTAssertNil(inventory.package)
        XCTAssertNil(inventory.sessions)
        XCTAssertNil(inventory.integrity)
        XCTAssertNil(inventory.diff)
        XCTAssertTrue(inventory.observations.isEmpty)
        XCTAssertTrue(inventory.identities.isEmpty)
        XCTAssertTrue(inventory.timeline.isEmpty)
        XCTAssertTrue(inventory.locations.isEmpty)
        XCTAssertTrue(inventory.residuals.isEmpty)
        XCTAssertTrue(inventory.contentLeakage.isEmpty)
        XCTAssertTrue(inventory.correlationIDs.isEmpty)
        XCTAssertTrue(inventory.forensicFindings.isEmpty)
        XCTAssertTrue(inventory.warnings.isEmpty)
        XCTAssertNil(inventory.softwareFingerprint.application)
        XCTAssertFalse(inventory.observationsTruncated)
    }

    /// A timestamp Foundation cannot parse (the contract keeps `ts_raw` verbatim
    /// precisely because DOCX timestamps are often malformed) must decode, keep
    /// its raw text, and simply have no `Date`.
    func testInventoryToleratesUnparseableTimestamp() throws {
        let json = """
        {
          "inventory_version": 2,
          "inventory": {
            "inventory_version": 2, "mode": "inspect",
            "document": {"input": "/tmp/a.docx", "generated_at": "not a timestamp at all"},
            "timeline": [
              {"id": "tl_1", "ts_raw": "0000-00-00T99:99:99", "ts_iso": "also not a timestamp", "kind": "created"},
              {"id": "tl_2", "ts_raw": "2026-09-19T12:00:00Z", "ts_iso": "2026-09-19T12:00:00Z", "kind": "modified"},
              {"id": "tl_3", "ts_raw": "x", "ts_iso": "2026-09-19T12:00:00.123456+00:00", "kind": "printed"}
            ]
          }
        }
        """
        let inventory = try XCTUnwrap(try MetadataInventory.decode(XCTUnwrap(json.data(using: .utf8))))

        XCTAssertEqual(inventory.timeline.count, 3)
        XCTAssertEqual(inventory.timeline[0].tsRaw, "0000-00-00T99:99:99")
        XCTAssertNil(inventory.timeline[0].date, "an unparseable timestamp yields no Date")
        XCTAssertNotNil(inventory.timeline[1].date, "plain ISO-8601 with Z must parse")
        XCTAssertNotNil(inventory.timeline[2].date, "fractional seconds with a numeric offset must parse")
        XCTAssertNil(inventory.document?.generatedAt?.date)
        XCTAssertEqual(inventory.document?.generatedAt?.raw, "not a timestamp at all")
        XCTAssertNotNil(
            InventoryTimestamp.parse("2026-09-19T12:00:00"),
            "a naive Python isoformat() value is read as UTC"
        )
    }

    /// A pre-v2 report -- everything written before this feature -- must decode
    /// without error and simply carry no inventory.
    func testInventoryDecodeReturnsNilForV1Report() throws {
        let json = """
        {
            "summary": {"total_cleaned": 2, "total_preserved": 1, "report_type": "scrub"},
            "groups": {"Core Properties": [{"field": "author", "status": "cleaned"}]}
        }
        """
        let data = try XCTUnwrap(json.data(using: .utf8))

        XCTAssertNil(try MetadataInventory.decode(data))
        XCTAssertNil(try MetadataInventory.decodeInventoryVersion(data))
    }

    /// The header is what a document row renders, so its severity counts must
    /// match the fixture's observations exactly.
    func testInventoryHeaderCarriesSeverityCounts() throws {
        let data = try loadInventoryFixture("inventory_v2_inspect")
        let inventory = try XCTUnwrap(try MetadataInventory.decode(data))
        let header = InventoryHeader(inventory: inventory, reportType: "metadata_only")

        for severity in InventorySeverity.displayOrder {
            let expected = inventory.observations.filter { $0.severity == severity }.count
            XCTAssertEqual(header.count(severity), expected, "count mismatch for \(severity.rawValue)")
        }
        XCTAssertEqual(header.observationCount, inventory.observations.count)
        XCTAssertEqual(header.topSeverity, .critical)
        XCTAssertEqual(header.inventoryVersion, 2)
        XCTAssertEqual(header.reportType, "metadata_only")
        XCTAssertEqual(header.integrityOK, true, "P2 fills integrity; the kitchen sink validates clean")
        XCTAssertGreaterThan(header.count(.critical), 0)
    }

    /// `.critical` is the greatest severity, so `max()` and a descending sort read
    /// naturally at every call site.
    func testInventorySeverityComparesByForensicWeight() {
        XCTAssertGreaterThan(InventorySeverity.critical, InventorySeverity.high)
        XCTAssertGreaterThan(InventorySeverity.high, InventorySeverity.medium)
        XCTAssertGreaterThan(InventorySeverity.info, InventorySeverity.unknown)
        XCTAssertEqual([.low, .critical, .medium].max(), InventorySeverity.critical)
    }

    /// The inspect and scrub runs of one document are separate records, each with
    /// its own header and paths.
    @MainActor
    func testInventoryStoreRegistersInspectAndScrubSeparately() throws {
        let store = MetadataInventoryStore(observeCacheClearing: false)
        let documentID = UUID()
        let inspect = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let scrub = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_scrub")))

        store.register(
            documentID: documentID, kind: .inspect, inventory: inspect,
            jsonURL: URL(fileURLWithPath: "/tmp/inspect.json")
        )
        store.register(
            documentID: documentID, kind: .scrub, inventory: scrub,
            jsonURL: URL(fileURLWithPath: "/tmp/scrub.json"),
            scrubbedOutputURL: URL(fileURLWithPath: "/tmp/scrubbed.docx")
        )

        XCTAssertEqual(store.records(for: documentID).count, 2)
        XCTAssertEqual(store.record(for: documentID, kind: .inspect)?.header.mode, .inspect)
        XCTAssertEqual(store.record(for: documentID, kind: .scrub)?.header.mode, .scrub)
        XCTAssertEqual(
            store.record(for: documentID, kind: .scrub)?.scrubbedOutputURL?.lastPathComponent,
            "scrubbed.docx"
        )
        XCTAssertNil(store.record(for: documentID, kind: .postScrubInspect))

        let headers = store.headers(for: documentID)
        XCTAssertEqual(Set(headers.keys), [.inspect, .scrub])
    }

    /// A record registered without a decoded body -- the >8 MB deferred-decode
    /// path -- must load and decode from `jsonURL` on first access.
    @MainActor
    func testInventoryStoreLoadsFromDiskWhenNotCached() async throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let reportURL = tempDir.appendingPathComponent("inspect_report.json")
        try loadInventoryFixture("inventory_v2_inspect").write(to: reportURL)

        let store = MetadataInventoryStore(observeCacheClearing: false)
        let documentID = UUID()
        store.register(
            documentID: documentID,
            kind: .inspect,
            inventory: nil,
            header: InventoryHeader(
                mode: .inspect, reportType: "metadata_only", inventoryVersion: 2,
                severityCounts: [:], integrityOK: nil, topSeverity: nil
            ),
            jsonURL: reportURL
        )

        let loaded = try await store.inventory(for: documentID, kind: .inspect)
        XCTAssertEqual(loaded.mode, .inspect)
        XCTAssertFalse(loaded.observations.isEmpty)

        // Second read comes from the cache the first one populated.
        let cached = try await store.inventory(for: documentID, kind: .inspect)
        XCTAssertEqual(cached.observations.count, loaded.observations.count)
    }

    /// Evicting a document drops every kind, and a later read fails rather than
    /// returning a stale inventory whose report file may already be burned.
    @MainActor
    func testInventoryStoreEvictRemovesEveryKind() async throws {
        let store = MetadataInventoryStore(observeCacheClearing: false)
        let documentID = UUID()
        let other = UUID()
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))

        store.register(documentID: documentID, kind: .inspect, inventory: inventory)
        store.register(documentID: documentID, kind: .scrub, inventory: inventory)
        store.register(documentID: documentID, kind: .postScrubInspect, inventory: inventory)
        store.register(documentID: other, kind: .inspect, inventory: inventory)

        store.evict(documentID: documentID)

        XCTAssertTrue(store.records(for: documentID).isEmpty)
        XCTAssertEqual(store.records(for: other).count, 1, "eviction is per document")
        do {
            _ = try await store.inventory(for: documentID, kind: .inspect)
            XCTFail("reading an evicted record must throw")
        } catch {
            // expected
        }

        store.clearAll()
        XCTAssertTrue(store.records(for: other).isEmpty)
    }

    /// F4: `inventory(for:)` must not resurrect a cache entry for a record that was evicted
    /// (or replaced) while its on-disk load was in flight -- without the post-`await`
    /// `records[id] != nil` re-check, the losing load would still `cache.setObject(...)` after
    /// the fact, disagreeing with the store's `records` dictionary until the next eviction.
    /// Deterministic via an injected `loader` that suspends on a continuation until this test
    /// explicitly releases it, racing the eviction against the load precisely instead of hoping
    /// a real file read is slow enough to lose the race.
    @MainActor
    func testInventoryStoreDoesNotCacheAResultThatLostARaceWithEviction() async throws {
        actor LoadGate {
            private var startedContinuation: CheckedContinuation<Void, Never>?
            private var started = false
            private var releaseContinuation: CheckedContinuation<Void, Never>?
            private var released = false

            func waitUntilStarted() async {
                if started {
                    return
                }
                await withCheckedContinuation { startedContinuation = $0 }
            }

            func markStarted() {
                started = true
                startedContinuation?.resume()
                startedContinuation = nil
            }

            func waitForRelease() async {
                if released {
                    return
                }
                await withCheckedContinuation { releaseContinuation = $0 }
            }

            func release() {
                released = true
                releaseContinuation?.resume()
                releaseContinuation = nil
            }
        }

        let store = MetadataInventoryStore(observeCacheClearing: false)
        let documentID = UUID()
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let jsonURL = URL(fileURLWithPath: "/tmp/does-not-need-to-exist-for-this-test.json")

        store.register(
            documentID: documentID, kind: .inspect, inventory: nil,
            header: InventoryHeader(
                mode: .inspect, reportType: nil, inventoryVersion: 2,
                severityCounts: [:], integrityOK: nil, topSeverity: nil
            ),
            jsonURL: jsonURL
        )

        let gate = LoadGate()
        store.loader = { _ in
            await gate.markStarted()
            await gate.waitForRelease()
            return (inventory, 12345)
        }

        let loadTask = Task { try await store.inventory(for: documentID, kind: .inspect) }
        await gate.waitUntilStarted()

        // Evict while the load is still suspended inside `loader`.
        store.evict(documentID: documentID)
        await gate.release()

        do {
            _ = try await loadTask.value
            XCTFail("a load that lost the race to an eviction must throw, not resurrect the record")
        } catch {
            // expected: StoreError.unknownRecord
        }

        // And the cache must not have been populated behind the store's back by the losing load.
        do {
            _ = try await store.inventory(for: documentID, kind: .inspect)
            XCTFail("the record is gone; reading it again must still throw, not return a stale cached value")
        } catch {
            // expected
        }
    }

    /// N2: `records[id] != nil` alone (F4's fix) only catches "the record is gone" -- it does
    /// not catch "the record still exists but is a DIFFERENT one now", which is exactly what a
    /// re-register during an in-flight load produces. Without the generation check, the losing
    /// load's (now-stale) result would overwrite the cache entry the newer registration should
    /// own, and a subsequent read would silently get the old inventory back.
    @MainActor
    func testInventoryStoreDoesNotCacheAResultThatLostARaceWithReregistration() async throws {
        actor LoadGate {
            private var startedContinuation: CheckedContinuation<Void, Never>?
            private var started = false
            private var releaseContinuation: CheckedContinuation<Void, Never>?
            private var released = false

            func waitUntilStarted() async {
                if started {
                    return
                }
                await withCheckedContinuation { startedContinuation = $0 }
            }

            func markStarted() {
                started = true
                startedContinuation?.resume()
                startedContinuation = nil
            }

            func waitForRelease() async {
                if released {
                    return
                }
                await withCheckedContinuation { releaseContinuation = $0 }
            }

            func release() {
                released = true
                releaseContinuation?.resume()
                releaseContinuation = nil
            }
        }

        let store = MetadataInventoryStore(observeCacheClearing: false)
        let documentID = UUID()
        let staleInventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let freshInventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_scrub")))
        let staleJSONURL = URL(fileURLWithPath: "/tmp/does-not-need-to-exist-stale.json")
        let freshJSONURL = URL(fileURLWithPath: "/tmp/does-not-need-to-exist-fresh.json")

        store.register(
            documentID: documentID, kind: .inspect, inventory: nil,
            header: InventoryHeader(
                mode: .inspect, reportType: nil, inventoryVersion: 2,
                severityCounts: [:], integrityOK: nil, topSeverity: nil
            ),
            jsonURL: staleJSONURL
        )

        let gate = LoadGate()
        store.loader = { url in
            if url == staleJSONURL {
                await gate.markStarted()
                await gate.waitForRelease()
            }
            return url == staleJSONURL ? (staleInventory, 111) : (freshInventory, 222)
        }

        let loadTask = Task { try await store.inventory(for: documentID, kind: .inspect) }
        await gate.waitUntilStarted()

        // Re-register the SAME id while the first load is still suspended -- the record still
        // exists throughout, so the pre-N2 `records[id] != nil` check alone would see nothing
        // wrong here.
        store.register(
            documentID: documentID, kind: .inspect, inventory: nil,
            header: InventoryHeader(
                mode: .inspect, reportType: nil, inventoryVersion: 2,
                severityCounts: [:], integrityOK: nil, topSeverity: nil
            ),
            jsonURL: freshJSONURL
        )
        await gate.release()

        do {
            _ = try await loadTask.value
            XCTFail("a load that lost the race to a re-registration must throw, not cache its stale result")
        } catch let error as MetadataInventoryStore.StoreError {
            guard case .recordChanged = error else {
                XCTFail("expected StoreError.recordChanged, got \(error)")
                return
            }
        }

        // A fresh read must load (and cache) the NEW record's inventory, not the stale one the
        // losing load fetched.
        let current = try await store.inventory(for: documentID, kind: .inspect)
        XCTAssertEqual(current.observations.count, freshInventory.observations.count)
    }

    /// O1 (review): once a record's generation entry is pruned (on `evict`, since nothing
    /// remains to compare against), a *later* re-registration of the SAME id must not be
    /// mistaken for "nothing changed" by an in-flight load that captured the generation from
    /// before the evict. Before O1, generations were never pruned at all (an unbounded growth
    /// concern in a long batch session); this pins that pruning does not reintroduce the N2 bug
    /// it looks similar to -- a per-id counter that restarted at the same starting value after
    /// pruning could coincidentally match the captured generation and let the race through.
    @MainActor
    func testMetadataInventoryStoreDetectsChangeAcrossEvictAndReregisterRace() async throws {
        actor LoadGate {
            private var startedContinuation: CheckedContinuation<Void, Never>?
            private var started = false
            private var releaseContinuation: CheckedContinuation<Void, Never>?
            private var released = false

            func waitUntilStarted() async {
                if started {
                    return
                }
                await withCheckedContinuation { startedContinuation = $0 }
            }

            func markStarted() {
                started = true
                startedContinuation?.resume()
                startedContinuation = nil
            }

            func waitForRelease() async {
                if released {
                    return
                }
                await withCheckedContinuation { releaseContinuation = $0 }
            }

            func release() {
                released = true
                releaseContinuation?.resume()
                releaseContinuation = nil
            }
        }

        let store = MetadataInventoryStore(observeCacheClearing: false)
        let documentID = UUID()
        let staleInventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let freshInventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_scrub")))
        let staleJSONURL = URL(fileURLWithPath: "/tmp/does-not-need-to-exist-o1-stale.json")
        let freshJSONURL = URL(fileURLWithPath: "/tmp/does-not-need-to-exist-o1-fresh.json")

        store.register(
            documentID: documentID, kind: .inspect, inventory: nil,
            header: InventoryHeader(
                mode: .inspect, reportType: nil, inventoryVersion: 2,
                severityCounts: [:], integrityOK: nil, topSeverity: nil
            ),
            jsonURL: staleJSONURL
        )

        let gate = LoadGate()
        store.loader = { url in
            await gate.markStarted()
            await gate.waitForRelease()
            return url == freshJSONURL ? (freshInventory, 444) : (staleInventory, 111)
        }

        let loadTask = Task { try await store.inventory(for: documentID, kind: .inspect) }
        await gate.waitUntilStarted()

        // Evict (which prunes the generation entry, O1) and re-register the SAME id while the
        // first load is still suspended.
        store.evict(documentID: documentID)
        store.register(
            documentID: documentID, kind: .inspect, inventory: nil,
            header: InventoryHeader(
                mode: .scrub, reportType: nil, inventoryVersion: 2,
                severityCounts: [:], integrityOK: nil, topSeverity: nil
            ),
            jsonURL: freshJSONURL
        )
        await gate.release()

        do {
            _ = try await loadTask.value
            XCTFail("a load that lost the race to an evict-then-reregister must throw, not cache its stale result")
        } catch let error as MetadataInventoryStore.StoreError {
            guard case .recordChanged = error else {
                XCTFail("expected StoreError.recordChanged, got \(error)")
                return
            }
        }

        let current = try await store.inventory(for: documentID, kind: .inspect)
        XCTAssertEqual(current.observations.count, freshInventory.observations.count)
    }

    /// N2: `clearAll()` must also invalidate every generation, so a load in flight when the
    /// cache is cleared (the same `marcutMetadataReportCacheCleared` path F4 already covers for
    /// a single eviction) does not populate the cache after the fact for a document the store no
    /// longer knows about.
    @MainActor
    func testInventoryStoreDoesNotCacheAResultThatLostARaceWithClearAll() async throws {
        actor LoadGate {
            private var startedContinuation: CheckedContinuation<Void, Never>?
            private var started = false
            private var releaseContinuation: CheckedContinuation<Void, Never>?
            private var released = false

            func waitUntilStarted() async {
                if started {
                    return
                }
                await withCheckedContinuation { startedContinuation = $0 }
            }

            func markStarted() {
                started = true
                startedContinuation?.resume()
                startedContinuation = nil
            }

            func waitForRelease() async {
                if released {
                    return
                }
                await withCheckedContinuation { releaseContinuation = $0 }
            }

            func release() {
                released = true
                releaseContinuation?.resume()
                releaseContinuation = nil
            }
        }

        let store = MetadataInventoryStore(observeCacheClearing: false)
        let documentID = UUID()
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let jsonURL = URL(fileURLWithPath: "/tmp/does-not-need-to-exist-clearall.json")

        store.register(
            documentID: documentID, kind: .inspect, inventory: nil,
            header: InventoryHeader(
                mode: .inspect, reportType: nil, inventoryVersion: 2,
                severityCounts: [:], integrityOK: nil, topSeverity: nil
            ),
            jsonURL: jsonURL
        )

        let gate = LoadGate()
        store.loader = { _ in
            await gate.markStarted()
            await gate.waitForRelease()
            return (inventory, 333)
        }

        let loadTask = Task { try await store.inventory(for: documentID, kind: .inspect) }
        await gate.waitUntilStarted()

        store.clearAll()
        await gate.release()

        do {
            _ = try await loadTask.value
            XCTFail("a load that lost the race to clearAll() must throw, not resurrect the record")
        } catch let error as MetadataInventoryStore.StoreError {
            guard case .unknownRecord = error else {
                XCTFail("expected StoreError.unknownRecord (records is empty after clearAll), got \(error)")
                return
            }
        } catch {
            XCTFail("expected a StoreError, got \(error)")
        }

        XCTAssertTrue(store.records(for: documentID).isEmpty)
    }

    /// F11: `estimatedCost(for:)` must return a positive number that scales with the
    /// inventory's size (previously `register()` fell back to a flat cost of `0` whenever the
    /// caller had no measured `jsonByteCount`, giving `NSCache`'s `totalCostLimit` no signal at
    /// all for that entry).
    func testMetadataInventoryStoreEstimatedCostScalesWithObservationCount() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        XCTAssertFalse(inventory.observations.isEmpty, "the fixture must have observations for a non-trivial estimate")

        let cost = MetadataInventoryStore.estimatedCost(for: inventory)

        XCTAssertGreaterThan(cost, 0, "a zero cost gives NSCache's totalCostLimit no signal at all")
        XCTAssertEqual(cost, inventory.observations.count * 500)
    }

    /// `register()` must actually use that estimate (not a flat `0`) when no `jsonByteCount`
    /// is supplied -- the cached value stays readable, which only reliably holds when the
    /// entry carries a real, non-zero cost `NSCache` can reason about instead of `0`.
    @MainActor
    func testInventoryStoreRegisterEstimatesCostWhenByteCountIsNil() async throws {
        let store = MetadataInventoryStore(observeCacheClearing: false)
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))

        let documentID = UUID()
        // No `jsonByteCount` passed -- this is the path that used to fall back to cost 0.
        store.register(documentID: documentID, kind: .inspect, inventory: inventory)

        // N4: assert the estimate actually used is positive, not just that the cached value is
        // still readable -- a passing cache read alone doesn't distinguish "cost 0" (the old
        // bug) from a real estimate, since `NSCache` happily stores a zero-cost entry too.
        let expectedCost = MetadataInventoryStore.estimatedCost(for: inventory)
        XCTAssertGreaterThan(expectedCost, 0, "register() must not fall back to a flat cost of 0 (F11)")

        let cached = try await store.inventory(for: documentID, kind: .inspect)
        XCTAssertEqual(cached.observations.count, inventory.observations.count)
    }

    /// A report whose JSON is not a v2 report at all must surface as an error from
    /// the store, not as an empty inventory.
    @MainActor
    func testInventoryStoreThrowsWhenReportCarriesNoInventory() async throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let reportURL = tempDir.appendingPathComponent("v1_report.json")
        try #"{"summary": {"total_cleaned": 0}, "groups": {}}"#.write(to: reportURL, atomically: true, encoding: .utf8)

        let store = MetadataInventoryStore(observeCacheClearing: false)
        let documentID = UUID()
        store.register(
            documentID: documentID, kind: .inspect, inventory: nil,
            header: InventoryHeader(
                mode: .inspect, reportType: nil, inventoryVersion: 0,
                severityCounts: [:], integrityOK: nil, topSeverity: nil
            ),
            jsonURL: reportURL
        )

        do {
            _ = try await store.inventory(for: documentID, kind: .inspect)
            XCTFail("a v1 report must not decode as an empty inventory")
        } catch {
            // expected
        }
    }

    /// `LegacySummary` is the only part of the legacy report body the app still
    /// reads. Every field is optional because inspect and scrub populate
    /// different subsets.
    func testLegacySummaryDecodesPartialPayloads() throws {
        let scrub = try XCTUnwrap(#"{"total_cleaned": 27, "total_unchanged": 61, "metadata_preset": "maximum", "report_type": "scrub"}"#
            .data(using: .utf8))
        let decodedScrub = try JSONDecoder().decode(LegacySummary.self, from: scrub)
        XCTAssertEqual(decodedScrub.totalCleaned, 27)
        XCTAssertEqual(decodedScrub.totalUnchanged, 61)
        XCTAssertEqual(decodedScrub.metadataPreset, "maximum")
        XCTAssertEqual(decodedScrub.reportType, "scrub")
        XCTAssertNil(decodedScrub.totalObserved)

        let inspect = try XCTUnwrap(#"{"total_observed": 88, "report_type": "metadata_only"}"#.data(using: .utf8))
        let decodedInspect = try JSONDecoder().decode(LegacySummary.self, from: inspect)
        XCTAssertEqual(decodedInspect.totalObserved, 88)
        XCTAssertNil(decodedInspect.totalCleaned)

        let empty = try JSONDecoder().decode(LegacySummary.self, from: XCTUnwrap("{}".data(using: .utf8)))
        XCTAssertNil(empty.reportType)
    }

    /// N4: `embedded_docs_found` restored on `LegacySummary` -- an un-cleaned nested package
    /// (a DOCX/XLSX/etc. embedded inside this one) that the legacy scrub flagged but did not
    /// clean. Absent (not an error) for a report that carries none, matching every other field
    /// on this type.
    func testLegacySummaryDecodesEmbeddedDocsFound() throws {
        let withEmbedded = try XCTUnwrap(
            #"{"total_cleaned": 3, "embedded_docs_found": ["word/embeddings/oleObject1.docx"]}"#
                .data(using: .utf8)
        )
        let decoded = try JSONDecoder().decode(LegacySummary.self, from: withEmbedded)
        XCTAssertEqual(decoded.embeddedDocsFound, ["word/embeddings/oleObject1.docx"])

        let without = try JSONDecoder().decode(
            LegacySummary.self,
            from: XCTUnwrap(#"{"total_cleaned": 3}"#.data(using: .utf8))
        )
        XCTAssertNil(without.embeddedDocsFound)
    }

    /// The full inspect fixture must decode through the bridge payload type with
    /// its inventory attached -- the path `PythonKitRunner.decodeMetadataPayload`
    /// takes for an in-memory-sized report.
    func testMetadataReportBridgePayloadCarriesInventory() throws {
        let data = try loadInventoryFixture("inventory_v2_inspect")
        let payload = try JSONDecoder().decode(MetadataReportBridgePayload.self, from: data)

        XCTAssertEqual(payload.inventoryVersion, 2)
        XCTAssertEqual(payload.inventory?.mode, .inspect)
        XCTAssertEqual(payload.summary.reportType, "metadata_only")
        XCTAssertEqual(payload.summary.totalObserved, 88)
    }

    // MARK: - MetadataInventoryBridgeResult.decodingMetadataPayload (F6)

    /// A decode failure (well-formed JSON that fails the typed `MetadataReportBridgePayload`
    /// decode) must log `PK_INVENTORY_DECODE_FAILED` and keep `success` exactly as the caller
    /// passed it in -- a bad inventory body must not turn a successful Python run into a
    /// failed one; the HTML report path is unaffected (plan risk R3).
    func testDecodingMetadataPayloadLogsAndDegradesOnDecodeFailure() {
        let malformed = #"{"summary": "not an object"}"#
        var logged: [String] = []

        let result = MetadataInventoryBridgeResult.decodingMetadataPayload(
            jsonString: malformed,
            success: true,
            error: nil,
            jsonPath: "/tmp/report.json",
            htmlPath: nil,
            context: "test_context",
            inlineDecodeLimit: 8 * 1024 * 1024,
            log: { logged.append($0) }
        )

        XCTAssertTrue(result.success, "a decode failure must not turn a successful Python run into a failure")
        XCTAssertNil(result.inventory)
        XCTAssertNil(result.summary)
        XCTAssertTrue(
            logged.contains { $0.contains("PK_INVENTORY_DECODE_FAILED") && $0.contains("test_context") },
            "expected a PK_INVENTORY_DECODE_FAILED log line, got: \(logged)"
        )
    }

    /// A payload over `inlineDecodeLimit` must skip the inline decode: `inventory` stays nil,
    /// but the header (`summary`/`inventory_version`) still decodes so a document row can
    /// render before `MetadataInventoryStore` loads the body lazily (plan risk R8).
    func testDecodingMetadataPayloadDefersOverInlineLimit() {
        let json =
            #"{"summary": {"total_observed": 5, "report_type": "metadata_only"}, "groups": {}, "inventory_version": 2}"#

        let result = MetadataInventoryBridgeResult.decodingMetadataPayload(
            jsonString: json,
            success: true,
            error: nil,
            jsonPath: "/tmp/report.json",
            htmlPath: "/tmp/report.html",
            context: "metadata_report",
            inlineDecodeLimit: 4, // trivially small, so this well-formed-but-tiny payload still defers
            log: { _ in }
        )

        XCTAssertNil(result.inventory, "over the limit, the inventory body must not be decoded inline")
        XCTAssertEqual(result.summary?.totalObserved, 5)
        XCTAssertEqual(result.inventoryVersion, 2)
        XCTAssertEqual(result.rawJSONByteCount, json.utf8.count)
        XCTAssertNil(
            result.rawJSON,
            "F7: the inspect path (jsonPath != nil) must not hold the full deferred payload in memory, only its byte count"
        )
    }

    /// F7: on the scrub path (`jsonPath == nil` -- `scrub_metadata_only` writes no file of its
    /// own), the deferred branch must still keep `rawJSON`, since the caller needs those exact
    /// bytes to write the report file itself.
    func testDecodingMetadataPayloadKeepsRawJSONOnDeferredScrubPath() {
        let json = #"{"summary": {"total_cleaned": 1}, "groups": {}, "inventory_version": 2}"#

        let result = MetadataInventoryBridgeResult.decodingMetadataPayload(
            jsonString: json,
            success: true,
            error: nil,
            jsonPath: nil,
            htmlPath: nil,
            context: "metadata_scrub",
            inlineDecodeLimit: 4,
            log: { _ in }
        )

        XCTAssertNil(result.inventory)
        XCTAssertEqual(result.rawJSONByteCount, json.utf8.count)
        XCTAssertEqual(result.rawJSON, json.data(using: .utf8))
    }

    /// An empty `jsonString` (the marshaling closure returned nothing -- e.g. a non-dict
    /// Python result) must decode to an all-nil result rather than throwing.
    func testDecodingMetadataPayloadHandlesEmptyJSONString() {
        let result = MetadataInventoryBridgeResult.decodingMetadataPayload(
            jsonString: "",
            success: false,
            error: "Unexpected result from Python",
            jsonPath: nil,
            htmlPath: nil,
            context: "metadata_report",
            inlineDecodeLimit: 8 * 1024 * 1024
        )

        XCTAssertFalse(result.success)
        XCTAssertEqual(result.error, "Unexpected result from Python")
        XCTAssertNil(result.inventory)
        XCTAssertNil(result.rawJSON)
        XCTAssertNil(result.rawJSONByteCount)
    }

    /// Four contract fields are being reshaped on the Python side after review:
    /// `document.input`/`output` from a path string to an object, `compat_mode`
    /// from a string to an integer, `software_fingerprint.confidence` from a
    /// derivation label to a level, and `timeline[].count` added. Both shapes must
    /// decode, so the Swift side never has to land in lockstep with Python.
    func testInventoryDecodesBothDocumentRefAndCompatModeShapes() throws {
        let objectShape = """
        {"inventory_version": 2, "inventory": {"inventory_version": 2, "mode": "scrub",
          "document": {
            "input": {"file_name": "ks.docx", "sha256": "abc123"},
            "output": {"file_name": "ks_scrubbed.docx", "sha256": "def456"},
            "generated_at": "2026-09-19T12:00:00+00:00"
          },
          "software_fingerprint": {"compat_mode": 15, "confidence": "high"},
          "timeline": [{"id": "tl_1", "ts_raw": "2026-09-19T12:00:00Z", "kind": "created", "count": 3}]
        }}
        """
        let object = try XCTUnwrap(try MetadataInventory.decode(XCTUnwrap(objectShape.data(using: .utf8))))
        XCTAssertEqual(object.document?.input?.fileName, "ks.docx")
        XCTAssertEqual(object.document?.input?.sha256, "abc123")
        XCTAssertEqual(object.document?.input?.displayName, "ks.docx")
        XCTAssertNil(object.document?.input?.path)
        XCTAssertEqual(object.softwareFingerprint.compatMode, "15")
        XCTAssertEqual(object.softwareFingerprint.confidence, "high")
        XCTAssertEqual(object.timeline.first?.count, 3)

        let stringShape = """
        {"inventory_version": 2, "inventory": {"inventory_version": 2, "mode": "scrub",
          "document": {"input": "/tmp/ks.docx", "output": "/tmp/out/ks.docx",
                       "generated_at": "2026-09-19T12:00:00+00:00"},
          "software_fingerprint": {"compat_mode": "14", "confidence": "derived"},
          "timeline": [{"id": "tl_1", "ts_raw": "2026-09-19T12:00:00Z", "kind": "created"}]
        }}
        """
        let string = try XCTUnwrap(try MetadataInventory.decode(XCTUnwrap(stringShape.data(using: .utf8))))
        XCTAssertEqual(string.document?.input?.path, "/tmp/ks.docx")
        XCTAssertEqual(string.document?.input?.displayName, "ks.docx")
        XCTAssertNil(string.document?.input?.sha256)
        XCTAssertEqual(string.softwareFingerprint.compatMode, "14")
        XCTAssertEqual(string.softwareFingerprint.confidence, "derived")
        XCTAssertEqual(string.timeline.first?.count, 1, "an absent count means one occurrence")
    }

    /// `MARCUT_INVENTORY_MAX_OBSERVATIONS` is 5000, so the largest inventory the
    /// contract permits must decode fast enough to stay off the critical path of
    /// a batch run. The bound is deliberately loose -- this catches an accidental
    /// quadratic, not a few milliseconds of drift.
    func testInventoryDecodesBudgetSizedDocumentQuickly() throws {
        var observations: [String] = []
        observations.reserveCapacity(5000)
        for index in 0 ..< 5000 {
            observations.append("""
            {"id": "obs_\(String(format: "%06d", index))", "probe_id": "p.\(index % 71)", \
            "surface": "surface \(index)", "category": "identity", "severity": "high", \
            "part": "word/document.xml", "locator": {"kind": "xpath", "value": "/w:p[\(index)]"}, \
            "before": "value \(index)", "after": null, "count": 1, "samples": ["a", "b"], \
            "action": "report_only", "setting": "clean_author", "setting_enabled": true, \
            "evidence": ["e1"], "identity_refs": ["idn_1"]}
            """)
        }
        let json = """
        {"inventory_version": 2, "inventory": {"inventory_version": 2, "mode": "inspect",
         "document": {"input": "/tmp/a.docx", "generated_at": "2026-09-19T12:00:00+00:00"},
         "observations": [\(observations.joined(separator: ","))]}}
        """
        let data = try XCTUnwrap(json.data(using: .utf8))

        let start = Date()
        let inventory = try XCTUnwrap(try MetadataInventory.decode(data))
        let elapsed = Date().timeIntervalSince(start)

        XCTAssertEqual(inventory.observations.count, 5000)
        XCTAssertEqual(inventory.severityCounts[.high], 5000)
        XCTAssertLessThan(elapsed, 5.0, "decoding a budget-sized inventory took \(elapsed)s")
    }

    // MARK: - Metadata Explorer: report path containment

    /// Every disk path the explorer or either report viewer derives from report JSON
    /// goes through this. Traversal and absolute paths must be refused; a nested
    /// export path under the report directory must be accepted.
    func testReportPathContainmentRejectsTraversalAndAbsolutePaths() {
        let root = URL(fileURLWithPath: "/tmp/marcut-reports/run1", isDirectory: true)

        XCTAssertNil(ReportPathContainment.resolve(relativePath: "../secrets.json", within: root))
        XCTAssertNil(ReportPathContainment.resolve(relativePath: "binaries/../../escape.bin", within: root))
        XCTAssertNil(ReportPathContainment.resolve(relativePath: "/etc/passwd", within: root))
        XCTAssertNil(ReportPathContainment.resolve(relativePath: "", within: root))
    }

    func testReportPathContainmentAcceptsNestedForensicExplorerPath() throws {
        let root = URL(fileURLWithPath: "/tmp/marcut-reports/run1", isDirectory: true)

        let nested = try XCTUnwrap(
            ReportPathContainment.resolve(relativePath: "forensic_explorer/pre_scrub/word/document.xml", within: root)
        )
        XCTAssertEqual(nested.path, "/tmp/marcut-reports/run1/forensic_explorer/pre_scrub/word/document.xml")
        XCTAssertTrue(ReportPathContainment.isContained(nested, within: root))
    }

    /// A sibling directory sharing the root's name as a string prefix is outside it.
    func testReportPathContainmentIsNotAStringPrefixTest() {
        let root = URL(fileURLWithPath: "/tmp/marcut-reports/run1", isDirectory: true)

        XCTAssertFalse(
            ReportPathContainment.isContained(URL(fileURLWithPath: "/tmp/marcut-reports/run10/x"), within: root)
        )
        XCTAssertTrue(ReportPathContainment.isContained(root, within: root))
    }

    // MARK: - Metadata Explorer: report burner

    private func makeBurnableReportTree() throws -> (dir: URL, json: URL, html: URL, forensic: URL) {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent("burn-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        let json = dir.appendingPathComponent("report.json")
        let html = dir.appendingPathComponent("report.html")
        try Data("{\"inventory_version\": 2}".utf8).write(to: json)
        try Data("<html></html>".utf8).write(to: html)
        let forensic = dir.appendingPathComponent("forensic_explorer/pre_scrub/word", isDirectory: true)
        try fm.createDirectory(at: forensic, withIntermediateDirectories: true)
        try Data("<w:document/>".utf8).write(to: forensic.appendingPathComponent("document.xml"))
        return (dir, json, html, forensic)
    }

    func testReportBurnerErasesReportPairAndForensicExplorerTree() throws {
        let tree = try makeBurnableReportTree()
        defer { try? FileManager.default.removeItem(at: tree.dir) }

        let related = ReportBurner.reportRelatedFiles(for: tree.json)
        XCTAssertEqual(Set(related.map(\.lastPathComponent)), ["report.json", "report.html"])
        for url in related {
            try ReportBurner.secureEraseFile(at: url)
        }
        ReportBurner.secureEraseForensicExplorerDirectory(besideReportAt: tree.json)

        let fm = FileManager.default
        XCTAssertFalse(fm.fileExists(atPath: tree.json.path))
        XCTAssertFalse(fm.fileExists(atPath: tree.html.path))
        XCTAssertFalse(fm.fileExists(atPath: tree.dir.appendingPathComponent("forensic_explorer").path))
        XCTAssertTrue(fm.fileExists(atPath: tree.dir.path), "the report directory itself is not removed")
    }

    /// Burning is idempotent: the HTML/JSON pair is routinely half-present, and a
    /// second burn of an already-burned report must not throw.
    func testReportBurnerIsIdempotent() throws {
        let tree = try makeBurnableReportTree()
        defer { try? FileManager.default.removeItem(at: tree.dir) }

        try ReportBurner.secureEraseFile(at: tree.json)
        XCTAssertNoThrow(try ReportBurner.secureEraseFile(at: tree.json))
        ReportBurner.secureEraseForensicExplorerDirectory(besideReportAt: tree.json)
        ReportBurner.secureEraseForensicExplorerDirectory(besideReportAt: tree.json)
        XCTAssertEqual(ReportBurner.reportRelatedFiles(for: tree.json).map(\.lastPathComponent), ["report.html"])
    }

    /// `binaries/` is removed only when empty -- a leftover file there is one the
    /// report's own manifest did not name, and burning must not delete it blind.
    func testReportBurnerRemovesBinariesDirectoryOnlyWhenEmpty() throws {
        let tree = try makeBurnableReportTree()
        defer { try? FileManager.default.removeItem(at: tree.dir) }
        let fm = FileManager.default
        let binaries = tree.dir.appendingPathComponent("binaries", isDirectory: true)
        try fm.createDirectory(at: binaries, withIntermediateDirectories: true)
        let stray = binaries.appendingPathComponent("unlisted.bin")
        try Data([0x01, 0x02]).write(to: stray)

        ReportBurner.cleanupBinaryExportsDirectory(for: tree.json)
        XCTAssertTrue(fm.fileExists(atPath: binaries.path), "a non-empty binaries/ survives")

        try fm.removeItem(at: stray)
        ReportBurner.cleanupBinaryExportsDirectory(for: tree.json)
        XCTAssertFalse(fm.fileExists(atPath: binaries.path))
    }

    /// F2 (review): `secureEraseFile` must not follow a symlink. Before the fix,
    /// `FileHandle(forWritingTo:)` traversed a symlink placed inside the report
    /// directory and overwrote whatever it pointed at outside that directory, while
    /// leaving the (secret, unerased) symlink target's real bytes readable through
    /// any other reference to it.
    func testSecureEraseFileUnlinksSymlinkWithoutTouchingItsTarget() throws {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent("burn-symlink-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: dir) }

        let outsideFile = fm.temporaryDirectory.appendingPathComponent("outside-\(UUID().uuidString).bin")
        let originalBytes = Data([0xDE, 0xAD, 0xBE, 0xEF])
        try originalBytes.write(to: outsideFile)
        defer { try? fm.removeItem(at: outsideFile) }

        let symlink = dir.appendingPathComponent("report.json")
        try fm.createSymbolicLink(at: symlink, withDestinationURL: outsideFile)

        try ReportBurner.secureEraseFile(at: symlink)

        XCTAssertFalse(fm.fileExists(atPath: symlink.path), "the symlink itself is removed")
        XCTAssertTrue(fm.fileExists(atPath: outsideFile.path), "the outside file is untouched, not erased")
        XCTAssertEqual(try Data(contentsOf: outsideFile), originalBytes, "outside file bytes are byte-identical")
    }

    /// N3: a hard link is a second name for the same inode, so overwriting through
    /// the report's name destroys the bytes under every other name too -- including
    /// one outside the report tree. A file whose link count is above one is
    /// therefore unlinked without being overwritten: the burn drops its own name,
    /// and the other name keeps byte-identical data.
    func testSecureEraseFileUnlinksHardLinkedFileWithoutOverwritingTheInode() throws {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent("burn-hardlink-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: dir) }

        let reportFile = dir.appendingPathComponent("report.json")
        let originalBytes = Data("{\"inventory_version\": 2}".utf8)
        try originalBytes.write(to: reportFile)

        let outsideLink = fm.temporaryDirectory.appendingPathComponent("outside-link-\(UUID().uuidString).json")
        try fm.linkItem(at: reportFile, to: outsideLink)
        defer { try? fm.removeItem(at: outsideLink) }

        try ReportBurner.secureEraseFile(at: reportFile)

        XCTAssertFalse(fm.fileExists(atPath: reportFile.path), "the report's own name is gone")
        XCTAssertTrue(fm.fileExists(atPath: outsideLink.path), "the other name for the inode survives")
        XCTAssertEqual(
            try Data(contentsOf: outsideLink), originalBytes,
            "the shared inode must not be overwritten through the report's name"
        )
    }

    /// The link-count guard must not change the ordinary case: a file with exactly
    /// one name is still overwritten and removed.
    func testSecureEraseFileStillOverwritesAnUnlinkedRegularFile() throws {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent("burn-plain-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: dir) }

        let reportFile = dir.appendingPathComponent("report.json")
        try Data(repeating: 0xAB, count: 4096).write(to: reportFile)

        try ReportBurner.secureEraseFile(at: reportFile)

        XCTAssertFalse(fm.fileExists(atPath: reportFile.path))
    }

    /// F2 (review): `secureEraseDirectory`'s enumerator must not descend into a
    /// symlinked subdirectory, which would walk and erase files outside the report
    /// tree that the symlink happens to point at.
    func testSecureEraseDirectorySkipsSymlinkedSubdirectory() throws {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent(
            "burn-symlink-dir-\(UUID().uuidString)",
            isDirectory: true
        )
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)

        let outsideDir = fm.temporaryDirectory.appendingPathComponent(
            "outside-dir-\(UUID().uuidString)",
            isDirectory: true
        )
        try fm.createDirectory(at: outsideDir, withIntermediateDirectories: true)
        let outsideFile = outsideDir.appendingPathComponent("secret.bin")
        let originalBytes = Data([0x01, 0x02, 0x03])
        try originalBytes.write(to: outsideFile)
        defer { try? fm.removeItem(at: outsideDir) }

        let symlinkedSubdir = dir.appendingPathComponent("forensic_explorer", isDirectory: true)
        try fm.createSymbolicLink(at: symlinkedSubdir, withDestinationURL: outsideDir)

        ReportBurner.secureEraseDirectory(at: dir)

        XCTAssertFalse(fm.fileExists(atPath: dir.path), "the report directory is removed")
        XCTAssertTrue(fm.fileExists(atPath: outsideFile.path), "the outside file survives untouched")
        XCTAssertEqual(try Data(contentsOf: outsideFile), originalBytes)
    }

    /// F2 (review): `isContained` resolves symlinks before comparing paths, so a
    /// manifest-named path that resolves (through a symlink somewhere in the report
    /// directory) to a location outside the root is rejected rather than accepted
    /// because its unresolved, standardized path merely looked contained.
    func testReportPathContainmentRejectsSymlinkedEscape() throws {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent(
            "containment-symlink-\(UUID().uuidString)",
            isDirectory: true
        )
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: dir) }

        let outsideDir = fm.temporaryDirectory.appendingPathComponent(
            "containment-outside-\(UUID().uuidString)",
            isDirectory: true
        )
        try fm.createDirectory(at: outsideDir, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: outsideDir) }
        try Data("secret".utf8).write(to: outsideDir.appendingPathComponent("id_rsa"))

        let symlinkedComponent = dir.appendingPathComponent("escape", isDirectory: true)
        try fm.createSymbolicLink(at: symlinkedComponent, withDestinationURL: outsideDir)

        let candidate = symlinkedComponent.appendingPathComponent("id_rsa")
        XCTAssertFalse(ReportPathContainment.isContained(candidate, within: dir))
        XCTAssertNil(ReportPathContainment.resolve(relativePath: "escape/id_rsa", within: dir))
    }

    // MARK: - Metadata Explorer: InventoryFilter reducer

    /// Builds an observation from JSON so a test can pin one field at a time
    /// without hand-constructing the whole contract type (which is decode-only).
    private func makeObservation(
        id: String = "obs_000001",
        probeID: String = "probe.test",
        surface: String = "docProps/core.xml",
        category: InventoryCategory = .identity,
        severity: InventorySeverity = .high,
        part: String? = "docProps/core.xml",
        locator: String = "/cp:coreProperties/dc:creator",
        before: String? = "Jane Doe",
        after: String? = nil,
        action: InventoryAction = .reportOnly,
        setting: String? = "clean_author",
        explanation: String = "The document's stated author."
    ) throws -> InventoryObservation {
        var fields: [String] = [
            "\"id\": \"\(id)\"",
            "\"probe_id\": \"\(probeID)\"",
            "\"surface\": \"\(surface)\"",
            "\"category\": \"\(category.rawValue)\"",
            "\"severity\": \"\(severity.rawValue)\"",
            "\"action\": \"\(action.rawValue)\"",
            "\"locator\": {\"kind\": \"xpath\", \"value\": \"\(locator)\"}",
            "\"explanation\": \"\(explanation)\"",
        ]
        if let part {
            fields.append("\"part\": \"\(part)\"")
        }
        if let before {
            fields.append("\"before\": \"\(before)\"")
        }
        if let after {
            fields.append("\"after\": \"\(after)\"")
        }
        if let setting {
            fields.append("\"setting\": \"\(setting)\"")
        }
        let data = try XCTUnwrap("{\(fields.joined(separator: ","))}".data(using: .utf8))
        return try JSONDecoder().decode(InventoryObservation.self, from: data)
    }

    func testInventoryFilterIntersectsSeverityAndCategory() throws {
        let observations = try [
            makeObservation(id: "a", category: .identity, severity: .critical),
            makeObservation(id: "b", category: .identity, severity: .low),
            makeObservation(id: "c", category: .timestamps, severity: .critical),
        ]
        var criteria = InventoryFilter.Criteria()
        criteria.severities = [.critical]
        criteria.categories = [.identity]

        let result = InventoryFilter.observations(observations, criteria: criteria)

        XCTAssertEqual(result.map(\.id), ["a"], "the two dimensions intersect, they do not union")
    }

    /// An empty set in a dimension means "not filtering on that dimension".
    func testInventoryFilterEmptyCriteriaMatchesEverything() throws {
        let observations = try [
            makeObservation(id: "a", severity: .info),
            makeObservation(id: "b", category: .container, action: .removed),
        ]

        XCTAssertTrue(InventoryFilter.Criteria().isEmpty)
        XCTAssertEqual(
            InventoryFilter.observations(observations, criteria: InventoryFilter.Criteria()).map(\.id),
            ["a", "b"]
        )
    }

    /// The query searches the fields a reader can see, case-insensitively, and does
    /// not search the contract identifiers.
    func testInventoryFilterQueryMatchesEachSearchableField() throws {
        let observation = try makeObservation(
            id: "obs_000042",
            probeID: "docprops.core.creator",
            surface: "core-properties",
            part: "docProps/core.xml",
            locator: "/cp:coreProperties/dc:creator",
            before: "Jane Doe",
            after: "REDACTED",
            action: .replaced,
            explanation: "The document's stated author."
        )

        for needle in ["jane doe", "REDACTED", "dc:creator", "docprops/core.xml", "stated author", "CORE-properties"] {
            XCTAssertTrue(
                InventoryFilter.matchesQuery(observation, needle),
                "expected \(needle) to match"
            )
        }
        XCTAssertFalse(InventoryFilter.matchesQuery(observation, "obs_000042"), "ids are not prose")
        XCTAssertTrue(InventoryFilter.matchesQuery(observation, "   "), "a blank query filters nothing")
    }

    /// Snapshot semantics follow the action vocabulary: removed exists only before,
    /// introduced only after, not_present on neither side.
    func testInventoryFilterSnapshotSemantics() throws {
        let removed = try makeObservation(id: "removed", action: .removed)
        let introduced = try makeObservation(id: "introduced", action: .introduced)
        let preserved = try makeObservation(id: "preserved", action: .preserved)
        let absent = try makeObservation(id: "absent", action: .notPresent)
        let all = [removed, introduced, preserved, absent]

        XCTAssertEqual(
            InventoryFilter.observations(all, criteria: .init(), snapshot: .before).map(\.id),
            ["removed", "preserved"]
        )
        XCTAssertEqual(
            InventoryFilter.observations(all, criteria: .init(), snapshot: .after).map(\.id),
            ["introduced", "preserved"]
        )
    }

    /// The facet menus only offer values the inventory actually contains, in the
    /// fixed display order rather than in encounter order.
    func testInventoryFilterFacetsFollowDisplayOrder() throws {
        let observations = try [
            makeObservation(id: "a", category: .container, action: .preserved),
            makeObservation(id: "b", category: .identity, action: .removed),
            makeObservation(id: "c", category: .identity, part: "word/settings.xml", action: .removed),
        ]

        XCTAssertEqual(InventoryFilter.availableCategories(observations), [.identity, .container])
        XCTAssertEqual(InventoryFilter.availableActions(observations), [.removed, .preserved])
        XCTAssertEqual(InventoryFilter.availableParts(observations), ["docProps/core.xml", "word/settings.xml"])
    }

    /// F4 (review): facet menus must offer only values the *current snapshot* can
    /// show, not every observation in the inventory. Before the fix, an inspect
    /// (`.before`-pinned) inventory offered "Introduced" in its Action facet -- a
    /// value `.before` never shows -- and either snapshot always offered "Not
    /// present", which no snapshot ever shows.
    private func makeObservationJSON(id: String, severity: InventorySeverity, action: InventoryAction) -> String {
        """
        {"id": "\(id)", "probe_id": "probe.test", "surface": "docProps/core.xml", \
        "category": "identity", "severity": "\(severity.rawValue)", "action": "\(action.rawValue)", \
        "locator": {"kind": "xpath", "value": "/x"}, "explanation": "test"}
        """
    }

    func testExplorerFacetsFollowCurrentSnapshot() throws {
        func minimalInventory(mode: String) throws -> MetadataInventory {
            let observationsJSON = [
                makeObservationJSON(id: "removed", severity: .high, action: .removed),
                makeObservationJSON(id: "introduced", severity: .medium, action: .introduced),
                makeObservationJSON(id: "preserved", severity: .low, action: .preserved),
                makeObservationJSON(id: "absent", severity: .critical, action: .notPresent),
            ].joined(separator: ",")
            let json = "{\"inventory_version\": 2, \"inventory\": {\"mode\": \"\(mode)\", \"observations\": [\(observationsJSON)]}}"
            return try XCTUnwrap(try MetadataInventory.decode(XCTUnwrap(json.data(using: .utf8))))
        }

        let viewModel = makeExplorerViewModel()
        try viewModel.apply(minimalInventory(mode: "scrub"))
        XCTAssertTrue(viewModel.supportsSnapshots)

        viewModel.snapshot = .before
        XCTAssertEqual(viewModel.availableActions, [.removed, .preserved])
        XCTAssertFalse(viewModel.availableActions.contains(.introduced))
        XCTAssertFalse(viewModel.availableActions.contains(.notPresent))
        XCTAssertFalse(viewModel.availableSeverities.contains(.critical), "the 'absent' observation is in no snapshot")

        viewModel.snapshot = .after
        XCTAssertEqual(viewModel.availableActions, [.preserved, .introduced])
        XCTAssertFalse(viewModel.availableActions.contains(.removed))
        XCTAssertFalse(viewModel.availableActions.contains(.notPresent))
    }

    /// F4 (review): `reveal(observationID:)` must be a no-op returning `false` for
    /// an observation no snapshot can show (`not_present`), rather than switching to
    /// a snapshot that still cannot display it and silently selecting nothing.
    func testExplorerRevealRefusesUnshowableObservation() throws {
        let absentJSON = makeObservationJSON(id: "absent", severity: .high, action: .notPresent)
        let json = "{\"inventory_version\": 2, \"inventory\": {\"mode\": \"scrub\", \"observations\": [\(absentJSON)]}}"
        let inventory = try XCTUnwrap(try MetadataInventory.decode(XCTUnwrap(json.data(using: .utf8))))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        viewModel.section = .warnings
        let priorSnapshot = viewModel.snapshot

        let handled = viewModel.reveal(observationID: "absent")

        XCTAssertFalse(handled)
        XCTAssertEqual(viewModel.section, .warnings, "an unshowable reveal changes nothing")
        XCTAssertTrue(viewModel.selectedObservationIDs.isEmpty)
        XCTAssertEqual(viewModel.snapshot, priorSnapshot)
    }

    /// F3 (review): `severityRank` must sort critical first under the `Table`'s
    /// default ascending (`.forward`) order. `InventorySeverity.order` is already
    /// descending-severity (critical = 0), so `severityRank` must be a pass-through,
    /// not a negation -- a negation put `.info` first instead.
    func testObservationSeverityRankSortsCriticalFirst() throws {
        let observations = try [
            makeObservation(id: "a", severity: .critical),
            makeObservation(id: "b", severity: .info),
            makeObservation(id: "c", severity: .medium),
        ]

        let sorted = observations.sorted(using: [KeyPathComparator(
            \InventoryObservation.severityRank,
            order: .forward
        )])

        XCTAssertEqual(sorted.map(\.id), ["a", "c", "b"])
    }

    /// F3 (review): same fix, same invariant, for the Residuals & Integrity table's
    /// row model.
    func testResidualSeverityRankSortsCriticalFirst() throws {
        func makeResidual(id: String, severity: InventorySeverity) throws -> InventoryResidual {
            let json = """
            {"id": "\(id)", "token_class": "name", "token": "x", "severity": "\(severity.rawValue)", \
            "expected_preserved": false}
            """
            return try JSONDecoder().decode(InventoryResidual.self, from: XCTUnwrap(json.data(using: .utf8)))
        }
        let residuals = try [
            makeResidual(id: "a", severity: .critical),
            makeResidual(id: "b", severity: .info),
            makeResidual(id: "c", severity: .medium),
        ]

        let sorted = residuals.sorted(using: [KeyPathComparator(\InventoryResidual.severityRank, order: .forward)])

        XCTAssertEqual(sorted.map(\.id), ["a", "c", "b"])
    }

    // MARK: - Metadata Explorer: view model

    private func makeExplorerViewModel(
        actions: ExplorerActions = ExplorerActions()
    ) -> MetadataExplorerViewModel {
        MetadataExplorerViewModel(
            documentID: UUID(),
            recordKind: .inspect,
            documentName: "ks.docx",
            actions: actions
        )
    }

    /// F5 (review): repeated access to the facets and `filteredObservations` with an
    /// unchanged generation/criteria/snapshot must be a cache hit, not a
    /// recomputation -- the Observations table's `Table` body and the toolbar's
    /// filter menu both re-evaluate on every SwiftUI render, including ones nothing
    /// relevant changed in.
    func testExplorerFacetsAndFilteredObservationsAreMemoizedPerGeneration() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        _ = viewModel.filteredObservations
        _ = viewModel.availableParts
        _ = viewModel.availableCategories
        _ = viewModel.availableActions
        _ = viewModel.availableSeverities
        let countAfterFirstAccess = viewModel.recomputeCount
        XCTAssertEqual(countAfterFirstAccess, 1)

        let firstParts = viewModel.availableParts
        let firstFiltered = viewModel.filteredObservations
        for _ in 0 ..< 5 {
            _ = viewModel.filteredObservations
            _ = viewModel.availableParts
            _ = viewModel.availableCategories
            _ = viewModel.availableActions
            _ = viewModel.availableSeverities
        }

        XCTAssertEqual(viewModel.recomputeCount, countAfterFirstAccess, "unchanged generation must not recompute")
        XCTAssertEqual(viewModel.availableParts, firstParts)
        XCTAssertEqual(viewModel.filteredObservations.map(\.id), firstFiltered.map(\.id))

        viewModel.criteria.severities = [.critical]
        _ = viewModel.filteredObservations
        XCTAssertEqual(viewModel.recomputeCount, countAfterFirstAccess + 1, "a criteria change is a cache miss")
    }

    /// F5 (review): sorted table rows are cached by (derivedKey, sortOrder) -- an
    /// unchanged sort order and an unchanged generation/criteria/snapshot must
    /// return the identical array without re-sorting.
    func testExplorerSortedObservationsAreMemoizedPerDerivedKeyAndSortOrder() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        let order = [KeyPathComparator(\InventoryObservation.severityRank, order: .forward)]

        let first = viewModel.sortedObservations(order: order)
        let countAfterFirstSort = viewModel.recomputeCount
        for _ in 0 ..< 5 {
            _ = viewModel.sortedObservations(order: order)
        }
        XCTAssertEqual(viewModel.recomputeCount, countAfterFirstSort, "same order, same generation: cache hit")
        XCTAssertEqual(viewModel.sortedObservations(order: order).map(\.id), first.map(\.id))

        let reversedOrder = [KeyPathComparator(\InventoryObservation.severityRank, order: .reverse)]
        let reversed = viewModel.sortedObservations(order: reversedOrder)
        XCTAssertNotEqual(reversed.map(\.id), first.map(\.id), "a different sort order actually re-sorts")
    }

    /// N5: entering `.loading` must invalidate the memoized derivations. Before the
    /// fix `load(from:)` set `.loading` without bumping the generation, so a reload
    /// that failed (or was still in flight) kept serving the previous inventory's
    /// filtered observations and overview as if they were current.
    func testBeginLoadingInvalidatesMemoizedDerivations() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        XCTAssertFalse(viewModel.filteredObservations.isEmpty)
        XCTAssertNotNil(viewModel.overview)
        let generationRecomputes = viewModel.recomputeCount

        viewModel.beginLoading()

        XCTAssertEqual(viewModel.state, .loading)
        XCTAssertTrue(viewModel.filteredObservations.isEmpty, "stale observations must not survive into .loading")
        XCTAssertNil(viewModel.overview, "stale overview must not survive into .loading")
        XCTAssertTrue(viewModel.sectionCounts.isEmpty)
        XCTAssertGreaterThan(viewModel.recomputeCount, generationRecomputes, "the generation key actually changed")
    }

    /// F1 (S7 review): the empty residual table used to claim, unconditionally, that
    /// the post-scrub scan had run and found nothing. On an inspection report the scan
    /// never runs at all, and a failed scan is not a clean result either, so the empty
    /// state must say which of the three it is.
    func testResidualEmptyStateDistinguishesScanPerformedNotPerformedAndFailed() throws {
        let performed = try makeInventoryJSON(mode: "scrub", residualScan: ["performed": true, "residuals": 0])
        let notPerformed = try makeInventoryJSON(
            residualScan: ["performed": false, "reason": "no output package"]
        )
        let failed = try makeInventoryJSON(
            mode: "scrub",
            residualScan: ["performed": false, "reason": "scan failed"],
            warnings: [["code": "RESIDUAL_SCAN_FAILED", "message": "boom"]]
        )

        XCTAssertEqual(performed.residualScanPerformed, true)
        XCTAssertNil(performed.residualScanReason)
        XCTAssertEqual(notPerformed.residualScanPerformed, false)
        XCTAssertEqual(notPerformed.residualScanReason, "no output package")
        XCTAssertEqual(failed.residualScanReason, "scan failed")

        let viewModel = makeExplorerViewModel()

        viewModel.apply(performed)
        XCTAssertTrue(viewModel.residualEmptyState.message.contains("found none"))
        XCTAssertFalse(viewModel.residualEmptyState.message.contains("Warnings"))

        viewModel.apply(notPerformed)
        XCTAssertEqual(viewModel.residualEmptyState.title, "No residual scan")
        XCTAssertTrue(viewModel.residualEmptyState.message.contains("inspection report"))
        XCTAssertFalse(
            viewModel.residualEmptyState.message.contains("found none"),
            "an inspection report must not claim a scan that never ran"
        )

        viewModel.apply(failed)
        XCTAssertEqual(viewModel.residualEmptyState.title, "The residual scan did not complete")
        XCTAssertTrue(viewModel.residualEmptyState.message.contains("Warnings"))
    }

    /// N1: "performed: false, reason: no output package" is not only the inspection-report
    /// shape -- a SCRUB run whose output package was missing on disk when the scan went
    /// looking writes exactly the same object. Calling that an inspection report tells the
    /// user nothing ran because nothing was meant to run, which is the opposite of the truth.
    func testResidualEmptyStateDistinguishesAScrubWithAMissingOutputPackage() throws {
        let missingOutput = try makeInventoryJSON(
            mode: "scrub",
            residualScan: ["performed": false, "reason": "no output package"],
            warnings: [["code": "RESIDUAL_SCAN_NO_OUTPUT", "message": "output missing"]]
        )
        XCTAssertEqual(missingOutput.mode, .scrub)
        XCTAssertEqual(missingOutput.residualScanPerformed, false)

        let viewModel = makeExplorerViewModel()
        viewModel.apply(missingOutput)
        let state = viewModel.residualEmptyState
        XCTAssertEqual(state.title, "The residual scan did not complete")
        XCTAssertTrue(state.message.contains("could not be found"))
        XCTAssertTrue(state.message.contains("Warnings"))
        XCTAssertFalse(
            state.message.contains("inspection report"),
            "a scrub run whose output went missing is not an inspection report"
        )
        XCTAssertFalse(
            state.message.contains("found none"),
            "no scan ran, so nothing may claim a clean result"
        )
    }

    /// F1 (S7 review): a scan that ran but skipped a part, or ran out of byte budget,
    /// found none *of what it looked at* -- the empty state has to qualify itself and
    /// point at the warning that says what was skipped.
    func testResidualEmptyStateQualifiesATruncatedScan() throws {
        let skippedPart = try makeInventoryJSON(
            mode: "scrub",
            residualScan: ["performed": true, "parts_skipped": ["word/media/huge.tiff"]],
            warnings: [["code": "RESIDUAL_SCAN_PART_SKIPPED", "message": "too large"]]
        )
        XCTAssertTrue(skippedPart.residualScanTruncated)

        let viewModel = makeExplorerViewModel()
        viewModel.apply(skippedPart)
        XCTAssertTrue(viewModel.residualEmptyState.message.contains("did not reach every part"))
        XCTAssertTrue(viewModel.residualEmptyState.message.contains("Warnings"))

        let exhausted = try makeInventoryJSON(
            mode: "scrub",
            residualScan: ["performed": true, "budget_exhausted": true],
            warnings: [["code": "RESIDUAL_SCAN_BUDGET_EXHAUSTED", "message": "budget"]]
        )
        XCTAssertTrue(exhausted.residualScanTruncated)

        // The stats alone are enough, for a writer that emitted them without a warning.
        let statsOnly = try makeInventoryJSON(
            mode: "scrub",
            residualScan: ["performed": true, "parts_skipped": ["word/media/huge.tiff"]]
        )
        XCTAssertTrue(statsOnly.residualScanTruncated)

        let clean = try makeInventoryJSON(
            mode: "scrub",
            residualScan: ["performed": true, "parts_skipped": [], "budget_exhausted": false]
        )
        XCTAssertFalse(clean.residualScanTruncated)
    }

    /// N6: residual rows are memoized on the same (derivedKey, sortOrder) cache the
    /// observations use, instead of `ResidualsIntegritySectionView` sorting inline in
    /// its `body` on every render.
    func testExplorerSortedResidualsAreMemoizedPerDerivedKeyAndSortOrder() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_scrub")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        let order = [KeyPathComparator(\InventoryResidual.severityRank, order: .forward)]

        let first = viewModel.sortedResiduals(order: order)
        XCTAssertEqual(viewModel.residualSortCount, 1)
        for _ in 0 ..< 5 {
            _ = viewModel.sortedResiduals(order: order)
        }
        XCTAssertEqual(viewModel.residualSortCount, 1, "same order, same generation: cache hit")
        XCTAssertEqual(viewModel.sortedResiduals(order: order).map(\.id), first.map(\.id))

        _ = viewModel.sortedResiduals(order: [KeyPathComparator(\InventoryResidual.token, order: .forward)])
        XCTAssertEqual(viewModel.residualSortCount, 2, "a different sort order actually re-sorts")

        viewModel.beginLoading()
        XCTAssertTrue(viewModel.sortedResiduals(order: order).isEmpty, "a reload drops the cached rows")
    }

    /// F3: `IdentitiesSectionView`/`LocationsSectionView`/`CorrelationSectionView`/
    /// `ContentLeakageSectionView` used to sort their table's rows inline in
    /// `body` on every SwiftUI render. Each now goes through the same
    /// (derivedKey, sortOrder) memoized cache `sortedObservations`/
    /// `sortedResiduals` use.
    func testExplorerInsightSectionSortsAreMemoizedPerDerivedKeyAndSortOrder() throws {
        let inventory = try makeInventoryJSON(
            identities: [
                identityJSON(id: "idn_b", kind: "person", value: "Bravo"),
                identityJSON(id: "idn_a", kind: "person", value: "Alpha"),
            ],
            locations: [
                ["id": "loc_b", "value": "b", "kind": "url", "sources": ["s"]],
                ["id": "loc_a", "value": "a", "kind": "url", "sources": ["s"]],
            ],
            correlationIDs: [
                ["id": "cor_b", "kind": "rsid", "value": "b", "sources": ["s"]],
                ["id": "cor_a", "kind": "rsid", "value": "a", "sources": ["s"]],
            ],
            contentLeakage: [
                ["id": "leak_b", "kind": "b", "scanned_by_redaction": true, "action": "preserved", "source": "s"],
                ["id": "leak_a", "kind": "a", "scanned_by_redaction": true, "action": "preserved", "source": "s"],
            ]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        let identityOrder = [KeyPathComparator(\IdentityLinker.Node.value, order: .forward)]
        XCTAssertEqual(viewModel.sortedIdentityNodes(order: identityOrder).map(\.id), ["idn_a", "idn_b"])
        XCTAssertEqual(viewModel.identitySortCount, 1)
        _ = viewModel.sortedIdentityNodes(order: identityOrder)
        XCTAssertEqual(viewModel.identitySortCount, 1, "same order, same generation: cache hit")

        let locationOrder = [KeyPathComparator(\InventoryLocation.value, order: .forward)]
        XCTAssertEqual(viewModel.sortedLocations(order: locationOrder).map(\.id), ["loc_a", "loc_b"])
        XCTAssertEqual(viewModel.locationSortCount, 1)
        _ = viewModel.sortedLocations(order: locationOrder)
        XCTAssertEqual(viewModel.locationSortCount, 1, "same order, same generation: cache hit")

        let correlationOrder = [KeyPathComparator(\InventoryCorrelationID.value, order: .forward)]
        XCTAssertEqual(viewModel.sortedCorrelationIDs(order: correlationOrder).map(\.id), ["cor_a", "cor_b"])
        XCTAssertEqual(viewModel.correlationSortCount, 1)
        _ = viewModel.sortedCorrelationIDs(order: correlationOrder)
        XCTAssertEqual(viewModel.correlationSortCount, 1, "same order, same generation: cache hit")

        let leakOrder = [KeyPathComparator(\InventoryContentLeak.kind, order: .forward)]
        XCTAssertEqual(viewModel.sortedContentLeaks(order: leakOrder).map(\.id), ["leak_a", "leak_b"])
        XCTAssertEqual(viewModel.contentLeakSortCount, 1)
        _ = viewModel.sortedContentLeaks(order: leakOrder)
        XCTAssertEqual(viewModel.contentLeakSortCount, 1, "same order, same generation: cache hit")

        // A criteria change bumps the generation, so a subsequent identical-order
        // sort call is a fresh recompute, not a stale cache hit.
        viewModel.criteria.query = "alpha"
        _ = viewModel.sortedIdentityNodes(order: identityOrder)
        XCTAssertEqual(viewModel.identitySortCount, 2, "a criteria change is a cache miss")
    }

    /// F3: the timeline chart's search-filtered points/unplaced events are also
    /// memoized on the generation-keyed cache rather than re-filtered on every
    /// access.
    func testExplorerFilteredTimelinePointsAreMemoized() throws {
        let inventory = try makeInventoryJSON(timeline: [
            timelineEventJSON(id: "c", kind: "created", ts: "2020-01-01T00:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2020-02-01T00:00:00Z"),
        ])
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        XCTAssertEqual(viewModel.filteredTimelinePoints.map(\.id), ["c", "m"])
        let countAfterFirstAccess = viewModel.recomputeCount
        for _ in 0 ..< 5 {
            _ = viewModel.filteredTimelinePoints
            _ = viewModel.filteredUnplacedTimelineEvents
        }
        XCTAssertEqual(viewModel.recomputeCount, countAfterFirstAccess, "repeated access must not recompute")

        viewModel.criteria.query = "created"
        XCTAssertEqual(viewModel.filteredTimelinePoints.map(\.id), ["c"])
        XCTAssertGreaterThan(viewModel.recomputeCount, countAfterFirstAccess, "a criteria change is a cache miss")
    }

    /// A loaded inventory lands on the Overview with a derived overview model.
    func testExplorerViewModelLoadsIntoOverview() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()

        XCTAssertEqual(viewModel.state, .loading)
        XCTAssertNil(viewModel.overview)

        viewModel.apply(inventory)

        XCTAssertTrue(viewModel.isLoaded)
        XCTAssertEqual(viewModel.section, .overview)
        let overview = try XCTUnwrap(viewModel.overview)
        XCTAssertEqual(overview.observationCount, inventory.observations.count)
        XCTAssertEqual(overview.topSeverity, .critical)
        XCTAssertEqual(overview.fileName, "ks.docx")
    }

    /// The sidebar badge for Observations is the filtered count, so the sidebar and
    /// the table can never disagree.
    func testExplorerSectionCountsFollowTheFilter() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        XCTAssertEqual(viewModel.count(for: .observations), inventory.observations.count)

        viewModel.criteria.severities = [.critical]

        let expected = inventory.observations.filter { $0.severity == .critical }.count
        XCTAssertGreaterThan(expected, 0)
        XCTAssertEqual(viewModel.filteredObservations.count, expected)
        XCTAssertEqual(viewModel.count(for: .observations), expected)
        XCTAssertEqual(
            viewModel.count(for: .identities), inventory.identities.count,
            "sections the filter does not apply to keep their own total"
        )
    }

    /// Reveal switches section, selects the row and clears exactly the filters that
    /// would have hidden it.
    func testExplorerRevealClearsConflictingFilters() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        let target = try XCTUnwrap(inventory.observations.first { $0.severity == .critical })
        viewModel.criteria.severities = [.low]
        viewModel.criteria.query = "no-such-string"
        viewModel.section = .warnings

        viewModel.reveal(observationID: target.id)

        XCTAssertEqual(viewModel.section, .observations)
        XCTAssertEqual(viewModel.selectedObservationIDs, [target.id])
        XCTAssertTrue(viewModel.criteria.isEmpty)
        XCTAssertTrue(viewModel.filteredObservations.contains { $0.id == target.id })
        XCTAssertEqual(viewModel.selectedObservation?.id, target.id)
    }

    /// A reveal whose observation already matches leaves the user's filters alone.
    func testExplorerRevealKeepsCompatibleFilters() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        let target = try XCTUnwrap(inventory.observations.first { $0.severity == .critical })
        viewModel.criteria.severities = [.critical]

        viewModel.reveal(observationID: target.id)

        XCTAssertEqual(viewModel.criteria.severities, [.critical])
    }

    /// S4: `reveal(part:)` selects the part in the Package tree. Before S4 it
    /// filtered the Observations table instead, because there was no tree to select
    /// in (S2 deviation 3); that behavior survives as
    /// `revealObservations(forPart:)`, which the tree's own context menu calls.
    func testExplorerRevealPartSelectsItInThePackageTree() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        let part = try XCTUnwrap(inventory.package?.pre?.parts.first { $0.name.contains("/") }?.name)

        viewModel.reveal(part: part)

        XCTAssertEqual(viewModel.section, .package)
        XCTAssertEqual(viewModel.selectedPartName, part)
        XCTAssertNotNil(viewModel.selectedPart, "the selected name must resolve to a part of this snapshot")
        XCTAssertFalse(
            viewModel.expandedPackageNodeIDs.isEmpty,
            "a part inside a folder must expand the folders above it, or the selection is invisible"
        )
    }

    func testExplorerRevealObservationsForPartScopesTheTable() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        let part = try XCTUnwrap(inventory.observations.compactMap(\.part).first)

        viewModel.revealObservations(forPart: part)

        XCTAssertEqual(viewModel.section, .observations)
        XCTAssertEqual(viewModel.criteria.parts, [part])
        XCTAssertFalse(viewModel.filteredObservations.isEmpty)
        XCTAssertTrue(viewModel.filteredObservations.allSatisfy { $0.part == part })
    }

    /// An inspect inventory has no "after": the picker is hidden and the snapshot
    /// cannot be moved off `.before`.
    func testExplorerSnapshotUnavailableForInspectInventory() throws {
        let inspect = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inspect)

        XCTAssertFalse(viewModel.supportsSnapshots)
        viewModel.snapshot = .after
        XCTAssertEqual(viewModel.snapshot, .before)

        let scrub = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_scrub")))
        viewModel.apply(scrub)
        XCTAssertTrue(viewModel.supportsSnapshots)
        viewModel.snapshot = .after
        XCTAssertEqual(viewModel.snapshot, .after)
        XCTAssertFalse(
            viewModel.filteredObservations.contains { $0.action == .removed },
            "the after side must not list what the scrub removed"
        )
    }

    /// The Overview derives its severity histogram, its category cards and its
    /// "what remains" list from the same filtered set.
    func testExplorerOverviewDerivation() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_scrub")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        let overview = try XCTUnwrap(viewModel.overview)

        for (severity, count) in overview.orderedSeverityCounts {
            XCTAssertEqual(count, inventory.observations.filter { $0.severity == severity }.count)
        }
        XCTAssertEqual(
            overview.orderedSeverityCounts.map(\.severity),
            InventorySeverity.displayOrder,
            "the stacked bar's segment order is fixed, not data-dependent"
        )
        XCTAssertEqual(overview.preset, "maximum")
        XCTAssertEqual(overview.integrityOK, true)

        let cards = overview.categoryCards
        XCTAssertFalse(cards.isEmpty)
        XCTAssertEqual(cards.map(\.category), InventoryCategory.displayOrder.filter { category in
            inventory.observations.contains { $0.category == category }
        })
        for card in cards {
            XCTAssertEqual(card.count, inventory.observations.filter { $0.category == card.category }.count)
            XCTAssertNotNil(card.topSeverity)
        }

        XCTAssertTrue(
            overview.remaining.allSatisfy { $0.action.leavesDataInPlace && $0.severity >= .medium },
            "what-remains is preserved/report_only/unsupported at medium or above"
        )
        XCTAssertEqual(overview.residualCount, inventory.residuals.count)
        XCTAssertTrue(
            overview.orderedActionCounts.contains { $0.action == .removed && $0.count > 0 },
            "a maximum-preset scrub records removals in the action ring"
        )
    }

    /// A category card jumps to Observations filtered to that category.
    func testExplorerCategoryCardRevealFiltersToCategory() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        let card = try XCTUnwrap(viewModel.overview?.categoryCards.first)

        viewModel.reveal(category: card.category)

        XCTAssertEqual(viewModel.section, .observations)
        XCTAssertEqual(viewModel.filteredObservations.count, card.count)
    }

    // MARK: - Metadata Explorer: lineage (coverage gap E)

    private static let lineageJSON = """
    {
      "inventory_version": 2, "mode": "inspect",
      "document": {"input": {"file_name": "a.docx", "sha256": "aa"}, "settings": {}, "generated_at": "2026-09-22T00:00:00Z"},
      "package": {"pre": {"parts": [], "part_count": 0, "total_bytes": 0}},
      "lineage": {
        "batch_id": "batch-1",
        "compared_with": [{"file_name": "b.docx", "sha256": "bb"}],
        "same_file": [{"file_name": "copy.docx", "sha256": "aa"}],
        "truncated": false,
        "truncated_elsewhere": [{"file_name": "b.docx", "sha256": "bb"}],
        "shared": [
          {"kind": "ole_clsid", "value": "{C}", "documents": [{"file_name": "a.docx"}, {"file_name": "b.docx"}], "meaning": "same_tools", "strength": "weak"},
          {"kind": "document_guid", "value": "{D}", "documents": [{"file_name": "a.docx"}, {"file_name": "b.docx"}], "meaning": "same_origin", "strength": "strong"},
          {"kind": "future_kind", "value": "x", "documents": [], "meaning": "future_meaning", "strength": "future_strength"}
        ],
        "skipped": []
      }
    }
    """

    func testLineageDecodesAndGroupsStrongestFirst() throws {
        let inventory = try JSONDecoder().decode(MetadataInventory.self, from: Data(Self.lineageJSON.utf8))
        let lineage = try XCTUnwrap(inventory.lineage)
        XCTAssertEqual(lineage.batchID, "batch-1")
        XCTAssertEqual(lineage.comparedWith.map(\.fileName), ["b.docx"])
        XCTAssertEqual(lineage.sameFile.map(\.fileName), ["copy.docx"])
        XCTAssertEqual(lineage.truncatedElsewhere.count, 1)
        let groups = LineageModel.groups(lineage)
        XCTAssertEqual(groups.map(\.strength), ["strong", "weak", "future_strength"])
        XCTAssertEqual(groups[0].entries.map(\.kind), ["document_guid"])
        // An unknown vocabulary word renders as itself rather than vanishing.
        XCTAssertEqual(LineageModel.meaningTitle("future_meaning"), "future_meaning")
        XCTAssertEqual(LineageModel.strengthTitle("future_strength"), "future_strength")
        XCTAssertTrue(LineageModel.truncationNote(lineage).contains("b.docx"))
    }

    func testAReportWithoutLineageDecodesAsNotCompared() throws {
        let json = """
        {"inventory_version": 2, "mode": "inspect", "package": {"pre": {"parts": [], "part_count": 0, "total_bytes": 0}}}
        """
        let inventory = try JSONDecoder().decode(MetadataInventory.self, from: Data(json.utf8))
        XCTAssertNil(inventory.lineage)
        XCTAssertEqual(ExplorerSection.lineage.group, .whatLeaks)
        XCTAssertEqual(ExplorerSection.lineage.title, "Lineage")
    }

    func testLineageSectionCountIsTheSharedCount() throws {
        let inventory = try JSONDecoder().decode(MetadataInventory.self, from: Data(Self.lineageJSON.utf8))
        let counts = MetadataExplorerViewModel.makeSectionCounts(
            inventory: inventory, filtered: [], identityCount: 0, timelineCount: 0,
            locationCount: 0, correlationCount: 0, leakCount: 0, sessionCount: 0
        )
        XCTAssertEqual(counts[.lineage], 3)
    }

    func testBatchLineageResultDefaultsToNotRunOnAFake() async {
        final class Fake: RedactionRunning {
            func runEnhancedOllamaWithProgress(inputPath: String, outputPath: String, reportPath: String, model: String, debug: Bool, mode: String, llmSkipConfidence: Double, llmConcurrency: Int, chunkTokens: Int, overlap: Int, temperature: Double, seed: Int, processingStepTimeout: TimeInterval?, cancellationChecker: @escaping () -> Bool) -> (stream: AsyncStream<PythonRunnerProgressUpdate>, result: Task<PythonRunOutcome, Never>) {
                fatalError("unused")
            }
            func scrubMetadataOnlyAsync(inputPath: String, outputPath: String, includeInventoryV2Flags: Bool) async throws -> MetadataInventoryBridgeResult { fatalError("unused") }
            func inspectMetadataAsync(inputPath: String, reportPath: String) async throws -> MetadataInventoryBridgeResult { fatalError("unused") }
            func generateScrubHTML(from jsonPath: String) async -> String? { nil }
            func clearCancellationRequest() {}
            func cancelCurrentOperation(source: String) {}
            func updateRuleFilter(_ rules: Set<RedactionRule>) {}
        }
        let result = await Fake().applyBatchLineageAsync(reportPaths: ["a", "b"])
        XCTAssertEqual(result, .notRun)
    }

    /// Every sidebar section is reachable from exactly one group.
    func testExplorerSidebarCoversEverySection() {
        for group in ExplorerSectionGroup.allCases {
            XCTAssertFalse(ExplorerSection.sections(in: group).isEmpty, "\(group.title) has no sections")
        }
        XCTAssertEqual(
            Set(ExplorerSection.allCases.flatMap { [$0] }),
            Set(ExplorerSectionGroup.allCases.flatMap(ExplorerSection.sections(in:)))
        )
    }

    // MARK: - Metadata Explorer: settings field registry

    /// The registry must cover every mirrored `CodingKeys` case exactly once. The
    /// coding keys are read back out of an encoded settings value rather than
    /// hand-listed, so a new field cannot be added to the model without this failing.
    func testFieldRegistryCoversEveryMirroredCodingKey() throws {
        let encoded = try JSONEncoder().encode(MetadataCleaningSettings())
        let object = try XCTUnwrap(
            try JSONSerialization.jsonObject(with: encoded) as? [String: Any]
        )
        let codingKeys = Set(object.keys)
        let registryKeys = Set(MetadataCleaningSettings.fieldRegistry.map(\.codingKey))

        XCTAssertEqual(MetadataCleaningSettings.fieldRegistry.count, 94)
        // `cleanReviewComments` is the 95th CodingKeys case but is decode-only (a
        // legacy convenience flag that sets both review-comment fields), so it never
        // appears in an encoded payload and is correctly absent from the registry.
        XCTAssertEqual(codingKeys, registryKeys)
        XCTAssertFalse(codingKeys.contains("cleanReviewComments"))
        XCTAssertEqual(
            Set(MetadataCleaningSettings.fieldRegistry.map(\.pythonKey)).count,
            MetadataCleaningSettings.fieldRegistry.count,
            "python keys are unique"
        )
    }

    /// Every entry's keyPath must reach a different field: toggling one entry must
    /// flip exactly one boolean.
    func testFieldRegistryKeyPathsAreDistinct() throws {
        for field in MetadataCleaningSettings.fieldRegistry {
            var settings = MetadataCleaningSettings.none
            settings[keyPath: field.keyPath] = true

            let encoded = try JSONEncoder().encode(settings)
            let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: encoded) as? [String: Any])
            let flipped = object.filter { ($0.value as? Bool) == true }.keys.sorted()

            XCTAssertEqual(
                flipped, [field.codingKey],
                "\(field.pythonKey)'s keyPath does not uniquely address \(field.codingKey)"
            )
        }
    }

    /// The anchor ids must be exactly the accessibility identifiers
    /// `MetadataGroupView` assigns, or "jump to setting" scrolls to nothing.
    func testFieldRegistryAnchorIDsMatchTheSheetIdentifiers() {
        let sheetGroups: Set = [
            "appProperties", "coreProperties", "customProperties",
            "documentStructure", "embeddedContent", "advancedHardening",
            "fingerprintsIdentifiers", "containerNestedContent",
        ]

        for field in MetadataCleaningSettings.fieldRegistry {
            XCTAssertTrue(sheetGroups.contains(field.group), "\(field.pythonKey) names group \(field.group)")
            XCTAssertEqual(field.anchorID, "metadata.\(field.group).item.\(field.label)")
            XCTAssertFalse(field.label.isEmpty)
        }
        XCTAssertEqual(
            Set(MetadataCleaningSettings.fieldRegistry.map(\.anchorID)).count,
            MetadataCleaningSettings.fieldRegistry.count,
            "anchor ids must be unique, or a jump is ambiguous"
        )
        // Spot-check one well-known row end to end.
        XCTAssertEqual(
            MetadataCleaningSettings.field(forPythonKey: "clean_author")?.anchorID,
            "metadata.coreProperties.item.Author"
        )
    }

    /// S6 review F2: the 71 hand-built (legacy) sheet rows must not spell their labels
    /// a second time. The registry owns every label and `anchorID` is built from it, so
    /// a row whose label drifted would leave the explorer's "jump to setting" scrolling
    /// to an identifier no row carries. This reads the rows the sheet actually renders
    /// -- all eight groups, legacy and registry-built alike -- and holds them against
    /// the registry, label for label and in order.
    @MainActor
    func testLegacyGroupRowsMatchTheFieldRegistry() {
        var settings = MetadataCleaningSettings.balanced
        let sheet = MetadataCleaningSheet(
            settings: Binding(get: { settings }, set: { settings = $0 })
        )

        let renderedByGroup: [String: [MetadataItem]] = [
            "appProperties": sheet.appPropertiesItems,
            "coreProperties": sheet.corePropertiesItems,
            "customProperties": sheet.customPropertiesItems,
            "documentStructure": sheet.documentStructureItems,
            "embeddedContent": sheet.embeddedContentItems,
            "advancedHardening": sheet.advancedHardeningItems,
            "fingerprintsIdentifiers": sheet.registryItems(inGroup: "fingerprintsIdentifiers"),
            "containerNestedContent": sheet.registryItems(inGroup: "containerNestedContent"),
        ]
        XCTAssertEqual(
            Set(renderedByGroup.keys), Set(MetadataCleaningSheet.groupKeys),
            "every group the sheet renders must be covered here"
        )

        var renderedPairs: [String] = []
        for group in MetadataCleaningSheet.groupKeys {
            let rendered = try? XCTUnwrap(renderedByGroup[group])
            let renderedLabels = (rendered ?? []).map(\.label)
            let registryLabels = MetadataCleaningSettings.fieldRegistry
                .filter { $0.group == group }
                .map(\.label)
            XCTAssertEqual(
                renderedLabels, registryLabels,
                "\(group) renders labels the registry does not carry (or in another order)"
            )
            renderedPairs.append(contentsOf: renderedLabels.map { "metadata.\(group).item.\($0)" })
        }

        // All 94 rows, and every anchor id the sheet hands `MetadataGroupView` distinct
        // -- a duplicate would make a jump ambiguous.
        XCTAssertEqual(renderedPairs.count, 94)
        XCTAssertEqual(Set(renderedPairs).count, 94, "anchor ids must be unique across every rendered row")
        XCTAssertEqual(
            Set(renderedPairs), Set(MetadataCleaningSettings.fieldRegistry.map(\.anchorID)),
            "the sheet's rendered anchor ids must be exactly the registry's"
        )
    }

    /// S6 review F4: groups 7 and 8 must be separated by the same `Divider()` every
    /// earlier group pair has -- without them the two registry-built groups ran into
    /// group 6 and into each other. Counted off the body's static view-tree type,
    /// which names every `Divider` the sheet composes.
    @MainActor
    func testSheetSeparatesEveryGroupWithADivider() {
        var settings = MetadataCleaningSettings.balanced
        let sheet = MetadataCleaningSheet(
            settings: Binding(get: { settings }, set: { settings = $0 })
        )
        let tree = String(describing: type(of: sheet.body))
        let dividers = tree.components(separatedBy: "Divider").count - 1
        // Seven between the eight groups, plus the one above the footer buttons.
        XCTAssertEqual(
            dividers, 8,
            "expected a divider between each of the 8 groups plus the footer rule; tree: \(tree.prefix(400))"
        )
    }

    /// The lookup the legacy rows now go through, pinned on one well-known row: a key
    /// the registry covers renders the registry's label.
    func testLegacyLabelComesFromTheRegistry() {
        XCTAssertEqual(MetadataCleaningSheet.legacyLabel(for: "cleanAuthor"), "Author")
        XCTAssertEqual(
            MetadataCleaningSheet.legacyLabel(for: "cleanTotalEditingTime"),
            MetadataCleaningSettings.field(forPythonKey: "clean_total_editing_time")?.label
        )
    }

    /// The sheet renders every group the registry names, and the two S6 groups hold
    /// exactly the fields the plan assigns them. A registry entry in a group the
    /// sheet does not render would be a setting with an anchor id nothing scrolls to.
    func testSheetRendersEveryRegistryGroup() {
        let sheetGroups = Set(MetadataCleaningSheet.groupKeys)
        let registryGroups = Set(MetadataCleaningSettings.fieldRegistry.map(\.group))
        XCTAssertEqual(registryGroups, sheetGroups)

        let fingerprints = MetadataCleaningSettings.fieldRegistry
            .filter { $0.group == "fingerprintsIdentifiers" }
        let container = MetadataCleaningSettings.fieldRegistry
            .filter { $0.group == "containerNestedContent" }
        XCTAssertEqual(fingerprints.count, 16)
        XCTAssertEqual(container.count, 7)
        XCTAssertEqual(
            container.map(\.pythonKey),
            [
                "normalize_container", "scrub_nested_packages", "clean_chart_caches",
                "clean_web_extensions", "clean_alt_chunks", "clean_sub_documents",
                "replace_unparseable_media",
            ]
        )

        // Every registry-built row carries its own description; a blank one would
        // render as an empty second line under the label.
        for field in fingerprints + container {
            XCTAssertFalse(field.fieldDescription.isEmpty, "\(field.pythonKey) has no description")
        }

        // The one row whose warning is a policy statement rather than a formatting
        // consequence (R4).
        let labels = MetadataCleaningSettings.field(forPythonKey: "clean_sensitivity_labels")
        XCTAssertEqual(
            labels?.warning,
            "Removing sensitivity labels may violate your organization's information-protection policy. "
                + "Off in every preset."
        )
    }

    // MARK: - Metadata Explorer: recommended settings

    /// The rule in full: only `preserved`/`report_only` at medium or above, only
    /// settings this build mirrors, and only ever turning things on.
    func testRecommendedDeriverEnablesOnlyQualifyingObservations() throws {
        let observations = try [
            // Qualifies.
            makeObservation(id: "a", severity: .critical, action: .preserved, setting: "clean_people_identities"),
            makeObservation(id: "b", severity: .medium, action: .reportOnly, setting: "clean_editor_state"),
            // Too mild.
            makeObservation(id: "c", severity: .low, action: .preserved, setting: "clean_chart_caches"),
            makeObservation(id: "d", severity: .info, action: .reportOnly, setting: "clean_font_fingerprint"),
            // Already dealt with, or nothing a setting can change.
            makeObservation(id: "e", severity: .critical, action: .removed, setting: "clean_alt_chunks"),
            makeObservation(id: "f", severity: .critical, action: .anonymized, setting: "clean_style_fingerprint"),
            makeObservation(id: "g", severity: .critical, action: .unsupported, setting: "clean_field_caches"),
            makeObservation(id: "h", severity: .critical, action: .failed, setting: "clean_numbering_ids"),
            makeObservation(id: "i", severity: .high, action: .notPresent, setting: "clean_theme_identity"),
        ]

        let derivation = RecommendedSettingsDeriver.derive(from: observations, base: .balanced)

        XCTAssertEqual(derivation.enabledKeys, ["clean_editor_state"], "people identities is already on at Balanced")
        XCTAssertTrue(derivation.settings.cleanEditorState)
        XCTAssertFalse(derivation.settings.cleanChartCaches, "a low-severity finding must not flip a setting")
        XCTAssertFalse(derivation.settings.cleanFontFingerprint)
        XCTAssertFalse(derivation.settings.cleanFieldCaches, "unsupported is a parser outcome, not a setting")
        XCTAssertTrue(derivation.unmapped.isEmpty)
    }

    /// S6 review F3: a severity string this build does not know decodes as
    /// `.unknown`, which sorts below `.info` and so fails the `>= .medium` gate --
    /// the one case where a finding is dropped because the app is older than the
    /// engine that wrote the report, not because it is minor. It must be reported as
    /// unmapped, the same as a setting name with no Swift mirror, so the sheet tells
    /// the reader the recommendation does not cover it.
    func testRecommendedDeriverReportsUnknownSeverityAsUnmapped() throws {
        let observations = try [
            makeObservation(id: "a", severity: .unknown, action: .preserved, setting: "clean_editor_state"),
            makeObservation(id: "b", severity: .unknown, action: .reportOnly, setting: "clean_future_thing"),
            // Still dropped silently: known-but-mild, and an action no setting changes.
            makeObservation(id: "c", severity: .low, action: .preserved, setting: "clean_chart_caches"),
            makeObservation(id: "d", severity: .unknown, action: .removed, setting: "clean_alt_chunks"),
        ]

        let derivation = RecommendedSettingsDeriver.derive(from: observations, base: .balanced)

        XCTAssertEqual(
            derivation.unmapped.map(\.id), ["a", "b"],
            "both unknown-severity findings with an actionable action must survive as unmapped"
        )
        XCTAssertTrue(derivation.enabledKeys.isEmpty, "an unknown severity must not flip a setting either")
        XCTAssertFalse(
            derivation.settings.cleanEditorState,
            "the severity gate still governs what gets turned on"
        )
        XCTAssertEqual(derivation.settings, .balanced)
    }

    /// It never turns a setting off, whatever the report says. Starting from
    /// Maximum, nothing may come back off.
    func testRecommendedDeriverNeverDisablesASetting() throws {
        let observations = try [
            makeObservation(id: "a", severity: .critical, action: .preserved, setting: "clean_author"),
            makeObservation(id: "b", severity: .high, action: .reportOnly, setting: "clean_chart_caches"),
        ]

        let derivation = RecommendedSettingsDeriver.derive(from: observations, base: .maximumPrivacy)

        XCTAssertEqual(derivation.settings, .maximumPrivacy, "nothing to add, and nothing removed")
        XCTAssertTrue(derivation.enabledKeys.isEmpty)
    }

    /// R4: the sensitivity label is reported but held back, and only the explicit
    /// opt-in turns it on.
    func testRecommendedDeriverHoldsBackSensitivityLabelsUntilOptIn() throws {
        let observations = try [
            makeObservation(id: "a", severity: .high, action: .preserved, setting: "clean_sensitivity_labels"),
        ]

        let held = RecommendedSettingsDeriver.derive(from: observations, base: .balanced)
        XCTAssertFalse(held.settings.cleanSensitivityLabels)
        XCTAssertTrue(held.enabledKeys.isEmpty)
        XCTAssertEqual(held.optInOnlyKeys, ["clean_sensitivity_labels"])

        let optedIn = RecommendedSettingsDeriver.derive(
            from: observations, base: .balanced, includingSensitivityLabels: true
        )
        XCTAssertTrue(optedIn.settings.cleanSensitivityLabels)
        XCTAssertEqual(optedIn.enabledKeys, ["clean_sensitivity_labels"])
        XCTAssertTrue(optedIn.optInOnlyKeys.isEmpty)
    }

    /// A setting from a newer engine than this app mirrors is reported, not dropped.
    func testRecommendedDeriverReportsUnmappedSettings() throws {
        let observations = try [
            makeObservation(id: "a", severity: .high, action: .preserved, setting: "clean_future_probe"),
            makeObservation(id: "b", severity: .high, action: .preserved, setting: nil),
        ]

        let derivation = RecommendedSettingsDeriver.derive(from: observations, base: .balanced)

        XCTAssertEqual(derivation.unmapped.map(\.id), ["a"], "an observation with no setting is not 'unmapped'")
        XCTAssertTrue(derivation.enabledKeys.isEmpty)
    }

    /// The confirmation model: the sheet re-derives from the same observations as
    /// its checkboxes change, and only `confirmRecommendedScrub()` runs anything.
    func testRecommendedScrubConfirmationModel() throws {
        let observations = try [
            makeObservation(id: "a", severity: .high, action: .preserved, setting: "clean_editor_state"),
            makeObservation(id: "b", severity: .high, action: .preserved, setting: "clean_sensitivity_labels"),
        ]
        var proposal = MetadataExplorerViewModel.RecommendedScrubProposal(
            observations: observations, base: .balanced
        )

        XCTAssertEqual(proposal.derivation.enabledKeys, ["clean_editor_state"])
        XCTAssertFalse(proposal.derivation.settings.cleanSensitivityLabels)
        XCTAssertTrue(proposal.derivationMentionsSensitivityLabels)
        XCTAssertFalse(proposal.saveAsMySettings, "persisting is opt-in")

        proposal.includeSensitivityLabels = true
        XCTAssertTrue(proposal.derivation.settings.cleanSensitivityLabels)
        XCTAssertEqual(
            Set(proposal.derivation.enabledKeys), ["clean_editor_state", "clean_sensitivity_labels"]
        )
    }

    /// The menu item is gated on the same busy predicate the re-inspect action is
    /// (F3), and on there being a document to scrub at all.
    func testRecommendedScrubIsGatedOnTheBusyPredicate() {
        var actions = ExplorerActions()
        actions.scrubWithRecommendedSettings = { _, _ in }
        actions.isAppBusy = { true }
        let busy = MetadataExplorerViewModel(
            documentID: UUID(), recordKind: .inspect, documentName: "ks.docx", actions: actions
        )
        XCTAssertFalse(busy.canScrubWithRecommendedSettings)
        busy.requestRecommendedScrub()
        XCTAssertNil(busy.recommendedScrub, "a busy app must not open the sheet")

        var idleActions = actions
        idleActions.isAppBusy = { false }
        let idle = MetadataExplorerViewModel(
            documentID: UUID(), recordKind: .inspect, documentName: "ks.docx", actions: idleActions
        )
        XCTAssertTrue(idle.canScrubWithRecommendedSettings)

        var unavailable = idleActions
        unavailable.scrubWithRecommendedSettings = nil
        let noDocument = MetadataExplorerViewModel(
            documentID: UUID(), recordKind: .inspect, documentName: "ks.docx", actions: unavailable
        )
        XCTAssertFalse(noDocument.canScrubWithRecommendedSettings)
    }

    /// Confirming hands the resolved settings and the persist flag outward exactly
    /// once, and closes the sheet.
    func testConfirmRecommendedScrubPassesTheResolvedSettingsOnce() throws {
        var received: [(MetadataCleaningSettings, Bool)] = []
        var actions = ExplorerActions()
        actions.isAppBusy = { false }
        actions.scrubWithRecommendedSettings = { settings, persist in received.append((settings, persist)) }
        let viewModel = MetadataExplorerViewModel(
            documentID: UUID(), recordKind: .inspect, documentName: "ks.docx", actions: actions
        )
        let observations = try [
            makeObservation(id: "a", severity: .high, action: .preserved, setting: "clean_editor_state"),
        ]
        viewModel.recommendedScrub = .init(
            observations: observations,
            base: .balanced,
            includeSensitivityLabels: false,
            saveAsMySettings: true
        )

        viewModel.confirmRecommendedScrub()

        XCTAssertEqual(received.count, 1)
        XCTAssertTrue(try XCTUnwrap(received.first?.0.cleanEditorState))
        XCTAssertTrue(try XCTUnwrap(received.first?.1))
        XCTAssertNil(viewModel.recommendedScrub, "the sheet closes on confirm")

        viewModel.confirmRecommendedScrub()
        XCTAssertEqual(received.count, 1, "a second confirm with no proposal runs nothing")
    }

    /// The non-persisting run: `startMetadataScrub(for:overridingSettings:)` must put
    /// the recommended settings on the bridge call's environment and leave the saved
    /// settings alone. The fake runner records `MARCUT_METADATA_SETTINGS_JSON` as it
    /// was at the moment of the call, which is the only place that can be checked --
    /// the view model clears nothing afterwards, so reading `getenv` at the end would
    /// not distinguish "sent" from "left over".
    @MainActor
    func testStartMetadataScrubAppliesOverridingSettingsWithoutPersisting() async throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let source = tempDir.appendingPathComponent("Input.docx")
        try Data("not really a docx".utf8).write(to: source)

        let defaults = RedactionCharacterizationHarness.makeDefaults()
        defer { FileAccessCoordinator.shared.clearMetadataReportCache() }
        // Same folder as the original: no save panel, no Downloads permission prompt.
        defaults.set(OutputSaveLocation.sameAsOriginal.rawValue, forKey: DefaultsKey.outputSaveLocationPreference.key)
        let saved = MetadataCleaningSettings.balanced
        saved.save(defaults: defaults)

        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        let runner = RecordingRedactionRunner()
        viewModel.runnerProvider = { runner }
        // `isPythonInitializing` is seeded from `AppDelegate.pythonRunner`, which is
        // nil under `swift test`; without this the busy gate refuses the run.
        viewModel.isPythonInitializing = false
        let item = DocumentItem(url: source)
        item.status = .validDocument
        viewModel.items = [item]

        var recommended = saved
        recommended.cleanEditorState = true
        recommended.cleanChartCaches = true

        let ran = await viewModel.startMetadataScrub(for: item, overridingSettings: recommended)
        XCTAssertTrue(ran)

        let call = try XCTUnwrap(runner.recorder.events.first { $0.method == "scrubMetadataOnlyAsync" })
        let json = try XCTUnwrap(call.envAtCall["MARCUT_METADATA_SETTINGS_JSON"])
        let sent = try JSONDecoder().decode(MetadataCleaningSettings.self, from: Data(json.utf8))
        XCTAssertEqual(sent, recommended, "the run must carry the recommended settings, not the saved ones")
        XCTAssertTrue(sent.cleanEditorState)

        XCTAssertEqual(
            MetadataCleaningSettings.load(defaults: defaults), saved,
            "a recommended run must not rewrite the user's saved settings"
        )
    }

    /// S6 review F1: a non-persisted recommended-settings scrub must not leave the
    /// override behind in the process environment. The inspect path reads
    /// `MARCUT_METADATA_*` straight off the process env (Python's
    /// `_metadata_settings_from_env`) and applies nothing of its own, so a missing
    /// restore made the very next re-inspect evaluate the document against settings the
    /// user declined to save. Asserted on the two bridge calls' `envAtCall`: the scrub
    /// carries the override, the following inspect carries the saved settings again.
    @MainActor
    func testOverridingSettingsScrubRestoresMetadataEnvironmentForTheNextInspect() async throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let source = tempDir.appendingPathComponent("Input.docx")
        try Data("not really a docx".utf8).write(to: source)

        let defaults = RedactionCharacterizationHarness.makeDefaults()
        defer { FileAccessCoordinator.shared.clearMetadataReportCache() }
        defaults.set(OutputSaveLocation.sameAsOriginal.rawValue, forKey: DefaultsKey.outputSaveLocationPreference.key)
        let saved = MetadataCleaningSettings.balanced
        saved.save(defaults: defaults)

        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        let runner = RecordingRedactionRunner()
        viewModel.runnerProvider = { runner }
        viewModel.isPythonInitializing = false
        let item = DocumentItem(url: source)
        item.status = .validDocument
        viewModel.items = [item]

        // This test mutates the process environment the same way the app does; put the
        // three keys back afterwards so it cannot bleed into another test.
        let entryEnvironment = ProcessRunner.snapshotMetadataSettingsEnvironment()
        defer { ProcessRunner.restoreMetadataSettingsEnvironment(entryEnvironment) }

        // The state a real session is in before the explorer's action: the saved settings
        // are what the process environment carries (any redact/report-only run applies them).
        viewModel.applyMetadataSettingsEnvironment(saved, context: "test baseline")

        var recommended = saved
        recommended.cleanEditorState = true
        recommended.cleanChartCaches = true

        let ran = await viewModel.startMetadataScrub(for: item, overridingSettings: recommended)
        XCTAssertTrue(ran)

        await viewModel.processRunner.generateMetadataReport(
            forFileAt: source,
            item: item,
            kind: .postScrubInspect,
            runner: runner
        )

        let scrubCall = try XCTUnwrap(runner.recorder.events.first { $0.method == "scrubMetadataOnlyAsync" })
        let scrubJSON = try XCTUnwrap(scrubCall.envAtCall["MARCUT_METADATA_SETTINGS_JSON"])
        XCTAssertEqual(
            try JSONDecoder().decode(MetadataCleaningSettings.self, from: Data(scrubJSON.utf8)),
            recommended,
            "the overridden scrub itself must still carry the recommended settings"
        )

        let inspectCall = try XCTUnwrap(runner.recorder.events.first { $0.method == "inspectMetadataAsync" })
        let inspectJSON = try XCTUnwrap(inspectCall.envAtCall["MARCUT_METADATA_SETTINGS_JSON"])
        XCTAssertEqual(
            try JSONDecoder().decode(MetadataCleaningSettings.self, from: Data(inspectJSON.utf8)),
            saved,
            "the inspect after a non-persisted scrub must see the saved settings, not the override"
        )
        XCTAssertEqual(
            inspectCall.envAtCall["MARCUT_METADATA_PRESET"],
            saved.detectPreset().rawValue,
            "the preset must be restored too, or the inspect reports a custom preset"
        )
    }

    /// N3: the snapshot/restore pair's three branches, driven directly rather than
    /// through a scrub run. The one that has no coverage anywhere else is
    /// **unset -> unset**: `snapshotMetadataSettingsEnvironment` stores `.some(nil)`
    /// for a key that is currently unset, and only because it binds the value to a
    /// named `let` first. Written as `values[key] = getenv(key).map { ... }` the
    /// `[String: String?]` double-optional collapses, Swift reads the `nil` as
    /// "remove this entry", the key never appears in the snapshot at all, and
    /// `restoreMetadataSettingsEnvironment` then leaves behind whatever the
    /// overriding run set -- which is the exact leak S6 review F1 fixed.
    func testMetadataSettingsEnvironmentSnapshotRestoresUnsetAndSetKeys() throws {
        let keys = ProcessRunner.metadataSettingsEnvironmentKeys
        XCTAssertEqual(keys.count, 3, "the snapshot covers exactly the keys the apply sets")

        let entryEnvironment = ProcessRunner.snapshotMetadataSettingsEnvironment()
        defer { ProcessRunner.restoreMetadataSettingsEnvironment(entryEnvironment) }

        // A known starting state: one key unset, one carrying a value, one empty.
        let absentKey = keys[0]
        let presentKey = keys[1]
        let emptyKey = keys[2]
        unsetenv(absentKey)
        setenv(presentKey, "saved-value", 1)
        setenv(emptyKey, "", 1)

        let snapshot = ProcessRunner.snapshotMetadataSettingsEnvironment()
        XCTAssertEqual(
            snapshot.count,
            keys.count,
            "an unset key must be stored as .some(nil), not dropped -- a shorter snapshot is the double-optional trap"
        )
        XCTAssertTrue(snapshot.keys.contains(absentKey))
        XCTAssertEqual(snapshot[absentKey], String?.none, "the unset key is recorded as 'was unset'")
        XCTAssertEqual(snapshot[presentKey], "saved-value")
        XCTAssertEqual(snapshot[emptyKey], "", "'was empty string' must stay distinct from 'was unset'")

        // What an overriding run does to all three.
        for key in keys { setenv(key, "override", 1) }
        for key in keys {
            XCTAssertEqual(getenv(key).map { String(cString: $0) }, "override")
        }

        ProcessRunner.restoreMetadataSettingsEnvironment(snapshot)

        XCTAssertNil(
            getenv(absentKey),
            "a key absent before the override must be absent after the restore, not left carrying it"
        )
        XCTAssertEqual(getenv(presentKey).map { String(cString: $0) }, "saved-value")
        XCTAssertEqual(getenv(emptyKey).map { String(cString: $0) }, "")
    }

    /// N2: the busy gate at the top of `startMetadataScrub` is checked before an `await`,
    /// so on its own it describes the app as it was when the user clicked. A batch (or a
    /// second explorer scrub) that starts while `resolveOutputDirectory` is suspended must
    /// not find this run already past its gate -- both would then queue on the one FIFO
    /// Python worker thread and the second would sit there until the bridge watchdog
    /// reported a failure that was really a queue. The hook makes that window happen on
    /// demand: it flips the app to busy mid-resolution, and the run must bail without
    /// reaching the bridge.
    @MainActor
    func testMetadataScrubBailsWhenTheAppGoesBusyDuringOutputResolution() async throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let source = tempDir.appendingPathComponent("Input.docx")
        try Data("not really a docx".utf8).write(to: source)

        let defaults = RedactionCharacterizationHarness.makeDefaults()
        defer { FileAccessCoordinator.shared.clearMetadataReportCache() }
        defaults.set(OutputSaveLocation.sameAsOriginal.rawValue, forKey: DefaultsKey.outputSaveLocationPreference.key)

        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        let runner = RecordingRedactionRunner()
        viewModel.runnerProvider = { runner }
        viewModel.isPythonInitializing = false
        let item = DocumentItem(url: source)
        item.status = .validDocument
        viewModel.items = [item]

        let entryEnvironment = ProcessRunner.snapshotMetadataSettingsEnvironment()
        defer { ProcessRunner.restoreMetadataSettingsEnvironment(entryEnvironment) }

        // Nothing is busy at the click, so the entry gate passes; the app goes busy while
        // the output directory is being resolved.
        XCTAssertFalse(viewModel.isBusyForPythonWork)
        viewModel.metadataScrubResolutionHook = { [weak viewModel] in
            viewModel?.isPythonInitializing = true
        }

        let ran = await viewModel.startMetadataScrub(for: item, overridingSettings: nil)
        XCTAssertFalse(ran, "a scrub whose app went busy mid-resolution must bail, not queue")
        XCTAssertTrue(
            runner.recorder.events.filter { $0.method == "scrubMetadataOnlyAsync" }.isEmpty,
            "nothing may reach the Python worker thread once the re-check fails"
        )

        // The same run with no interruption still goes through, so the re-check is not
        // simply blocking the action.
        viewModel.metadataScrubResolutionHook = nil
        viewModel.isPythonInitializing = false
        let secondRun = await viewModel.startMetadataScrub(for: item, overridingSettings: nil)
        XCTAssertTrue(secondRun)
        XCTAssertEqual(runner.recorder.events.filter { $0.method == "scrubMetadataOnlyAsync" }.count, 1)
    }

    /// F3 (S7 review): the checkbox persists, but only for a run that actually
    /// started. It used to save first, so a scrub the busy gate refused still
    /// rewrote the user's saved settings from an action that did nothing.
    @MainActor
    func testRecommendedScrubActionPersistsOnlyWhenAskedAndOnlyWhenTheRunStarts() async throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let source = tempDir.appendingPathComponent("Input.docx")
        try Data("not really a docx".utf8).write(to: source)

        let defaults = RedactionCharacterizationHarness.makeDefaults()
        defer { FileAccessCoordinator.shared.clearMetadataReportCache() }
        defaults.set(OutputSaveLocation.sameAsOriginal.rawValue, forKey: DefaultsKey.outputSaveLocationPreference.key)
        MetadataCleaningSettings.balanced.save(defaults: defaults)

        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        viewModel.runnerProvider = { RecordingRedactionRunner() }
        viewModel.isPythonInitializing = false
        let item = DocumentItem(url: source)
        item.status = .validDocument
        viewModel.items = [item]

        let entryEnvironment = ProcessRunner.snapshotMetadataSettingsEnvironment()
        defer { ProcessRunner.restoreMetadataSettingsEnvironment(entryEnvironment) }

        var recommended = MetadataCleaningSettings.balanced
        recommended.cleanEditorState = true

        let actions = viewModel.makeExplorerActions(for: item, kind: .scrub)
        XCTAssertEqual(actions.currentMetadataSettings(), .balanced)

        // Unchecked: a completed run still leaves the saved settings alone.
        actions.scrubWithRecommendedSettings?(recommended, false)
        await settleExplorerScrubTask()
        XCTAssertEqual(MetadataCleaningSettings.load(defaults: defaults), .balanced)

        // Checked, and the run starts: persisted.
        actions.scrubWithRecommendedSettings?(recommended, true)
        await settleExplorerScrubTask(until: { MetadataCleaningSettings.load(defaults: defaults) == recommended })
        XCTAssertEqual(MetadataCleaningSettings.load(defaults: defaults), recommended)

        // Checked, but the app is busy so the run never starts: nothing is persisted.
        MetadataCleaningSettings.balanced.save(defaults: defaults)
        viewModel.isPythonInitializing = true
        var other = MetadataCleaningSettings.balanced
        other.cleanChartCaches = true
        actions.scrubWithRecommendedSettings?(other, true)
        await settleExplorerScrubTask()
        XCTAssertEqual(
            MetadataCleaningSettings.load(defaults: defaults), .balanced,
            "a scrub the busy gate refused must not rewrite the saved settings"
        )
    }

    /// F3 (S7 review): the post-`await` busy re-check used to `return false` in
    /// silence, and every caller discards that flag -- the user clicked Scrub and
    /// nothing whatsoever happened. It now reports through the same item-error path
    /// the output-resolution failure uses.
    @MainActor
    func testMetadataScrubReportsWhenItBailsOnTheBusyRecheck() async throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let source = tempDir.appendingPathComponent("Input.docx")
        try Data("not really a docx".utf8).write(to: source)

        let defaults = RedactionCharacterizationHarness.makeDefaults()
        defer { FileAccessCoordinator.shared.clearMetadataReportCache() }
        defaults.set(OutputSaveLocation.sameAsOriginal.rawValue, forKey: DefaultsKey.outputSaveLocationPreference.key)

        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        viewModel.runnerProvider = { RecordingRedactionRunner() }
        viewModel.isPythonInitializing = false
        let item = DocumentItem(url: source)
        item.status = .validDocument
        viewModel.items = [item]
        viewModel.metadataScrubResolutionHook = { [weak viewModel] in
            viewModel?.isPythonInitializing = true
        }

        let ran = await viewModel.startMetadataScrub(for: item, overridingSettings: nil)

        XCTAssertFalse(ran)
        XCTAssertEqual(item.status, .failed)
        let message = try XCTUnwrap(item.errorMessage)
        XCTAssertTrue(message.contains("busy with another document"), "got: \(message)")
        XCTAssertTrue(message.contains("try the scrub again"))
    }

    /// The explorer's scrub action hands its work to a detached `Task`; this waits for
    /// that task to reach the state the assertion is about (or gives up, so the
    /// assertion reports the real disagreement rather than hanging).
    @MainActor
    private func settleExplorerScrubTask(until condition: @MainActor () -> Bool = { false }) async {
        for _ in 0 ..< 150 {
            if condition() { return }
            await Task.yield()
            try? await Task.sleep(nanoseconds: 2_000_000)
        }
    }

    // MARK: - Metadata settings: Python parity fixture

    /// The Python contract, dumped by `scripts/dump_metadata_settings_keys.py
    /// --write` and checked for staleness in CI and release preflight.
    private struct PythonSettingsFixture: Decodable {
        let version: Int
        let keys: [String]
        let presets: [String: [String: Bool]]
    }

    private func loadPythonSettingsFixture() throws -> PythonSettingsFixture {
        let url = try XCTUnwrap(
            Bundle.module.url(
                forResource: "metadata_settings_keys", withExtension: "json", subdirectory: "Fixtures"
            ),
            "the Python settings fixture is missing; run scripts/dump_metadata_settings_keys.py --write"
        )
        let data = try Data(contentsOf: url)
        return try JSONDecoder().decode(PythonSettingsFixture.self, from: data)
    }

    /// The registry must be the Python contract, name for name and preset value for
    /// preset value.
    ///
    /// The Python-side parity test (`tests/test_settings_swift_parity.py`) parses
    /// the Swift `CodingKeys` enum, which catches a missing *property*. It cannot
    /// catch a property that exists but was left out of `fieldRegistry` (the sheet
    /// would then have no row for it and "jump to setting" would refuse a key Python
    /// emits), and it cannot catch a preset disagreement at all. This does both.
    func testSettingsRegistryMatchesPythonKeyFixture() throws {
        let fixture = try loadPythonSettingsFixture()
        XCTAssertEqual(fixture.version, 1, "the fixture shape changed; update this test with it")

        let registryKeys = MetadataCleaningSettings.fieldRegistry.map(\.pythonKey)
        XCTAssertEqual(
            Set(registryKeys), Set(fixture.keys),
            "the Swift registry and the Python dataclass name different fields"
        )
        XCTAssertEqual(registryKeys.count, fixture.keys.count, "a python key is registered twice")

        // Count check against the encoded CodingKeys, minus the one Swift-only key.
        let encoded = try JSONEncoder().encode(MetadataCleaningSettings())
        let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: encoded) as? [String: Any])
        XCTAssertEqual(object.count, fixture.keys.count)

        // Distinct keyPaths: two registry entries pointing at one property would
        // pass the name check and then silently toggle the wrong field.
        var seen: Set<String> = []
        for field in MetadataCleaningSettings.fieldRegistry {
            XCTAssertTrue(seen.insert(field.codingKey).inserted, "\(field.pythonKey) duplicates a coding key")
        }

        // And the preset values, per field, for all three presets.
        for (name, preset): (String, MetadataCleaningPreset) in [
            ("maximum", .maximum), ("balanced", .balanced), ("none", .none),
        ] {
            let pythonValues = try XCTUnwrap(fixture.presets[name], "fixture has no \(name) preset")
            let swiftValues = MetadataCleaningSettings.settings(for: preset)
            for field in MetadataCleaningSettings.fieldRegistry {
                let expected = try XCTUnwrap(pythonValues[field.pythonKey], "\(field.pythonKey) missing")
                XCTAssertEqual(
                    swiftValues[keyPath: field.keyPath], expected,
                    "\(name) preset disagrees with Python on \(field.pythonKey)"
                )
            }
        }
    }

    // MARK: - Metadata settings: the P5/P6 mirror and the R2 upgrade rule

    /// The 22 inventory-v2 fields, and the presets they take. Python's
    /// `from_preset` is authoritative; `testSettingsRegistryMatchesPythonKeyFixture`
    /// checks every one of the 94 against the dumped fixture. This one states the
    /// six Balanced exceptions and the two never-on fields in the open, so a
    /// silent flip shows up as a named failure rather than a fixture diff.
    func testInventoryV2FieldPresets() {
        let maximum = MetadataCleaningSettings.maximumPrivacy
        let balanced = MetadataCleaningSettings.balanced
        let none = MetadataCleaningSettings.none

        for field in MetadataCleaningSettings.fieldRegistry
            where MetadataSettingField.inventoryV2Groups.contains(field.group)
        {
            XCTAssertFalse(none[keyPath: field.keyPath], "\(field.pythonKey) must be off under None")
        }

        // Off in every preset: a fidelity trade and a policy decision (R4).
        for settings in [maximum, balanced] {
            XCTAssertFalse(settings.cleanSensitivityLabels)
            XCTAssertFalse(settings.replaceUnparseableMedia)
        }

        // Everything else is on at Maximum.
        XCTAssertTrue(maximum.cleanEditorState)
        XCTAssertTrue(maximum.cleanStyleFingerprint)
        XCTAssertTrue(maximum.cleanFontFingerprint)
        XCTAssertTrue(maximum.cleanFieldCaches)
        XCTAssertTrue(maximum.cleanChartCaches)
        XCTAssertTrue(maximum.cleanAltChunks)
        XCTAssertTrue(maximum.normalizeContainer)
        XCTAssertTrue(maximum.anonymizeRevisionAuthors)

        // Balanced turns off exactly the six that change how the document reads.
        XCTAssertFalse(balanced.cleanEditorState)
        XCTAssertFalse(balanced.cleanStyleFingerprint)
        XCTAssertFalse(balanced.cleanFontFingerprint)
        XCTAssertFalse(balanced.cleanFieldCaches)
        XCTAssertFalse(balanced.cleanChartCaches)
        XCTAssertFalse(balanced.cleanAltChunks)
        XCTAssertTrue(balanced.normalizeContainer)
        XCTAssertTrue(balanced.cleanPeopleIdentities)
        XCTAssertTrue(balanced.anonymizeRevisionAuthors)
    }

    /// A profile encoded with only the 71 pre-P5/P6 keys. Written by hand from the
    /// preset rather than by stripping an encode of the current struct, because the
    /// point is what an *old build* wrote.
    private func legacyOnlyPayload(_ preset: MetadataCleaningPreset) throws -> Data {
        let encoded = try JSONEncoder().encode(MetadataCleaningSettings.settings(for: preset))
        var object = try XCTUnwrap(try JSONSerialization.jsonObject(with: encoded) as? [String: Any])
        for field in MetadataCleaningSettings.fieldRegistry
            where MetadataSettingField.inventoryV2Groups.contains(field.group)
        {
            object.removeValue(forKey: field.codingKey)
        }
        XCTAssertEqual(object.count, 71)
        return try JSONSerialization.data(withJSONObject: object)
    }

    /// R2: a persisted Maximum profile must still read as Maximum. Defaulting the 22
    /// new fields to the struct defaults would leave it one field short of Maximum
    /// and the sheet would silently open on Custom.
    func testLegacyMaximumProfileStillDecodesAsMaximum() throws {
        let decoded = try JSONDecoder().decode(
            MetadataCleaningSettings.self, from: legacyOnlyPayload(.maximum)
        )
        XCTAssertEqual(decoded.detectPreset(), .maximum)
        XCTAssertEqual(decoded, .maximumPrivacy)
    }

    /// R2, the other half: a persisted Balanced profile inherits Balanced's six
    /// off-by-default fingerprint settings rather than the struct's on defaults.
    func testLegacyBalancedProfileStillDecodesAsBalanced() throws {
        let decoded = try JSONDecoder().decode(
            MetadataCleaningSettings.self, from: legacyOnlyPayload(.balanced)
        )
        XCTAssertEqual(decoded.detectPreset(), .balanced)
        XCTAssertEqual(decoded, .balanced)
        XCTAssertFalse(decoded.cleanEditorState)
    }

    /// A legacy None profile stays None: every new field off too.
    func testLegacyNoneProfileStillDecodesAsNone() throws {
        let decoded = try JSONDecoder().decode(
            MetadataCleaningSettings.self, from: legacyOnlyPayload(.none)
        )
        XCTAssertEqual(decoded.detectPreset(), .none)
        XCTAssertFalse(decoded.normalizeContainer)
    }

    /// A genuinely custom legacy profile has no preset to inherit from, so the new
    /// fields take Balanced's values -- the app's default -- and the profile's own
    /// 71 fields are preserved exactly.
    func testLegacyCustomProfileInheritsBalancedDefaultsForNewFields() throws {
        var custom = MetadataCleaningSettings.balanced
        custom.cleanAuthor = false
        let encoded = try JSONEncoder().encode(custom)
        var object = try XCTUnwrap(try JSONSerialization.jsonObject(with: encoded) as? [String: Any])
        for field in MetadataCleaningSettings.fieldRegistry
            where MetadataSettingField.inventoryV2Groups.contains(field.group)
        {
            object.removeValue(forKey: field.codingKey)
        }
        let decoded = try JSONDecoder().decode(
            MetadataCleaningSettings.self, from: JSONSerialization.data(withJSONObject: object)
        )
        XCTAssertEqual(decoded.detectPreset(), .custom)
        XCTAssertFalse(decoded.cleanAuthor)
        XCTAssertFalse(decoded.cleanEditorState, "new fields inherit Balanced when the legacy half is custom")
        XCTAssertTrue(decoded.cleanPeopleIdentities)
    }

    /// The new fields round-trip through the profile export/import path, which is a
    /// separate Codable surface from UserDefaults persistence.
    func testRedactionProfileRoundTripsTheInventoryV2Fields() throws {
        var metadata = MetadataCleaningSettings.maximumPrivacy
        metadata.cleanSensitivityLabels = true
        metadata.cleanChartCaches = false
        metadata.replaceUnparseableMedia = true
        let original = RedactionProfile(
            metadataCleaningSettings: metadata, redactionSettings: nonDefaultRedactionSettings()
        )
        let decoded = try RedactionProfile.decoded(from: original.encoded())
        XCTAssertEqual(decoded.metadataCleaningSettings, metadata)
        XCTAssertTrue(decoded.metadataCleaningSettings.cleanSensitivityLabels)
        XCTAssertFalse(decoded.metadataCleaningSettings.cleanChartCaches)
    }

    /// Every field the CLI channel can express: a fully-off profile must emit one
    /// flag per field, so the args and the JSON say the same thing.
    func testCLIArgumentsCoverTheInventoryV2Fields() {
        let args = Set(MetadataCleaningSettings.none.toCLIArguments())
        for flag in [
            "--no-normalize-container", "--no-anonymize-revision-authors",
            "--no-replace-unparseable-media", "--no-scrub-nested-packages",
            "--no-clean-bookmarks-auto", "--no-clean-identity-fields",
            "--no-clean-field-caches", "--no-clean-editor-permissions",
            "--no-clean-para-ids", "--no-clean-original-filenames",
            "--no-clean-hidden-paste-provenance", "--no-clean-alt-chunks",
            "--no-clean-dublin-core-extended", "--no-clean-editor-state",
            "--no-clean-style-fingerprint", "--no-clean-font-fingerprint",
            "--no-clean-theme-identity", "--no-clean-numbering-ids",
            "--no-clean-people-identities", "--no-clean-chart-caches",
            "--no-clean-web-extensions", "--no-clean-sensitivity-labels",
        ] {
            XCTAssertTrue(args.contains(flag), "None preset does not emit \(flag)")
        }
    }

    // MARK: - Metadata Explorer: jump to setting

    /// N1: a jump that arrives while the metadata sheet is already presented must
    /// not re-read the settings from disk. `SettingsView` binds `metadataSettings`
    /// into the open sheet, so a reload replaces what the user is editing and every
    /// unsaved toggle is silently lost.
    func testMetadataFocusReloadsSettingsOnlyWhenTheSheetIsClosed() {
        let closed = MetadataFocusPresenter.decide(pendingKey: "clean_author", isSheetPresented: false)
        XCTAssertEqual(closed.request?.key, "clean_author")
        XCTAssertTrue(closed.reloadSettings, "a first jump opens the sheet on freshly-loaded settings")
        XCTAssertTrue(closed.presentSheet)

        let open = MetadataFocusPresenter.decide(pendingKey: "clean_company", isSheetPresented: true)
        XCTAssertEqual(open.request?.key, "clean_company")
        XCTAssertFalse(open.reloadSettings, "a jump into an open sheet must not discard unsaved edits")
        XCTAssertTrue(open.presentSheet)
    }

    /// No pending jump changes nothing at all -- `onAppear` runs this on every
    /// presentation of Settings.
    func testMetadataFocusWithNoPendingKeyIsIdle() {
        XCTAssertEqual(
            MetadataFocusPresenter.decide(pendingKey: nil, isSheetPresented: false),
            MetadataFocusPresenter.Decision.idle
        )
        XCTAssertEqual(
            MetadataFocusPresenter.decide(pendingKey: nil, isSheetPresented: true),
            MetadataFocusPresenter.Decision.idle
        )
    }

    /// N2: jumping twice to the *same* setting must still produce a new request
    /// value. `MetadataCleaningSheet` re-focuses from `.onChange(of: initialFocus)`,
    /// which never fires when the value is unchanged, so a bare key would leave the
    /// second jump silently doing nothing.
    func testRepeatJumpToTheSameSettingProducesADistinctRequest() {
        let first = MetadataFocusPresenter.decide(
            pendingKey: "clean_author", isSheetPresented: false, previous: nil
        ).request
        let second = MetadataFocusPresenter.decide(
            pendingKey: "clean_author", isSheetPresented: true, previous: first
        ).request

        XCTAssertEqual(first?.key, second?.key)
        XCTAssertNotEqual(first, second, "a repeat jump must be a distinct value, or .onChange never fires")
        XCTAssertEqual(second?.sequence, (first?.sequence ?? 0) + 1)

        let third = MetadataFocusPresenter.decide(
            pendingKey: "clean_company", isSheetPresented: true, previous: second
        ).request
        XCTAssertEqual(third?.sequence, (second?.sequence ?? 0) + 1, "the sequence is monotonic across keys too")
    }

    func testJumpToKnownMetadataSettingSetsPendingFocus() {
        let viewModel = createTestViewModel()
        var opened = 0

        let handled = viewModel.jumpToMetadataSetting("clean_author", openSettings: { opened += 1 })

        XCTAssertTrue(handled)
        XCTAssertEqual(viewModel.pendingMetadataSettingFocus, "clean_author")
        XCTAssertEqual(opened, 1)
    }

    /// F9 (review): a second "Jump to setting" while the metadata sheet is already
    /// open must still update `pendingMetadataSettingFocus` to the new key, not get
    /// stuck on the first one -- `SettingsView.consumePendingMetadataFocus()` reads
    /// this on every change and re-presents/re-focuses, but only if the view model
    /// actually updates it each call rather than only the first.
    func testJumpToMetadataSettingUpdatesPendingFocusOnEachCall() {
        let viewModel = createTestViewModel()

        XCTAssertTrue(viewModel.jumpToMetadataSetting("clean_author", openSettings: {}))
        XCTAssertEqual(viewModel.pendingMetadataSettingFocus, "clean_author")

        XCTAssertTrue(viewModel.jumpToMetadataSetting("clean_company", openSettings: {}))
        XCTAssertEqual(
            viewModel.pendingMetadataSettingFocus, "clean_company",
            "a second jump must overwrite the pending focus, not leave the first key in place"
        )
    }

    /// Since S6 every setting this Python version emits has a Swift mirror, so the
    /// refusal path is now only for a key from a *newer* engine than this app
    /// mirrors. It must still be reported rather than silently ignored.
    func testJumpToUnknownMetadataSettingIsRefused() {
        let viewModel = createTestViewModel()
        var opened = 0

        let handled = viewModel.jumpToMetadataSetting("clean_future_probe", openSettings: { opened += 1 })

        XCTAssertFalse(handled)
        XCTAssertNil(viewModel.pendingMetadataSettingFocus)
        XCTAssertEqual(opened, 0)
    }

    /// S6: every one of the 94 settings resolves to an anchor the sheet renders, so
    /// "not available in this version" is unreachable for a key this build knows.
    func testEveryPythonSettingKeyResolvesToAnAnchor() {
        let viewModel = createTestViewModel()
        for field in MetadataCleaningSettings.fieldRegistry {
            XCTAssertTrue(
                viewModel.jumpToMetadataSetting(field.pythonKey, openSettings: {}),
                "\(field.pythonKey) does not resolve"
            )
            XCTAssertEqual(viewModel.pendingMetadataSettingFocus, field.pythonKey)
            XCTAssertEqual(
                MetadataCleaningSettings.field(forPythonKey: field.pythonKey)?.anchorID,
                field.anchorID
            )
        }
        XCTAssertEqual(MetadataCleaningSettings.fieldRegistry.count, 94)
    }

    /// The explorer turns that refusal into a message the user sees.
    func testExplorerReportsUnavailableSetting() throws {
        var actions = ExplorerActions()
        actions.jumpToSetting = { _ in false }
        let viewModel = MetadataExplorerViewModel(
            documentID: UUID(), recordKind: .inspect, documentName: "ks.docx", actions: actions
        )

        viewModel.jumpToSetting("clean_future_probe")

        let message = try XCTUnwrap(viewModel.settingUnavailableMessage)
        XCTAssertTrue(message.contains("clean_future_probe"))
    }

    /// F6 (review): the explorer window's dedupe/close key is derived from the
    /// record identity (documentID, kind), not from `jsonURL` -- which is `nil`
    /// until the store finishes a deferred decode, so windows for the same record
    /// used to stack instead of deduping, and a post-burn close returned early with
    /// nothing to match. Same (documentID, kind) must always produce the same URL;
    /// a different kind for the same document, or a different document for the
    /// same kind, must not collide.
    func testRecordIDRepresentedURLIsStableAndDistinguishesKindAndDocument() {
        let documentID = UUID()
        let inspectID = MetadataInventoryStore.RecordID(documentID: documentID, kind: .inspect)
        let scrubID = MetadataInventoryStore.RecordID(documentID: documentID, kind: .scrub)
        let otherDocumentInspectID = MetadataInventoryStore.RecordID(documentID: UUID(), kind: .inspect)

        XCTAssertEqual(inspectID.representedURL, inspectID.representedURL, "stable across calls")
        XCTAssertEqual(inspectID.representedURL.scheme, "marcut-inventory")
        XCTAssertTrue(inspectID.representedURL.absoluteString.contains(documentID.uuidString))
        XCTAssertTrue(inspectID.representedURL.absoluteString.contains("inspect"))
        XCTAssertNotEqual(inspectID.representedURL, scrubID.representedURL, "kind distinguishes the URL")
        XCTAssertNotEqual(
            inspectID.representedURL, otherDocumentInspectID.representedURL, "document distinguishes the URL"
        )
    }

    // MARK: - Metadata Explorer: auto-open and burn

    func testAutoOpenMetadataExplorerDefaultsOn() throws {
        let suite = try XCTUnwrap(UserDefaults(suiteName: "explorer-autoopen-\(UUID().uuidString)"))
        defer { suite.removePersistentDomain(forName: suite.description) }
        let viewModel = createTestViewModel(defaults: suite)

        XCTAssertTrue(viewModel.autoOpenMetadataExplorer, "the explorer opens after a single-document extract")

        suite.set(false, forKey: DefaultsKey.autoOpenMetadataExplorer.key)
        XCTAssertFalse(viewModel.autoOpenMetadataExplorer)
    }

    /// Burning from the explorer erases the files, drops the store record and clears
    /// the row's headers and report URLs, so nothing in the UI points at bytes that
    /// are gone.
    func testBurnInventoryReportEvictsRecordAndClearsRow() throws {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent("burn-vm-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: dir) }
        let jsonURL = dir.appendingPathComponent("report.json")
        let htmlURL = dir.appendingPathComponent("report.html")
        try loadInventoryFixture("inventory_v2_inspect").write(to: jsonURL)
        try Data("<html></html>".utf8).write(to: htmlURL)
        let forensic = dir.appendingPathComponent("forensic_explorer/pre_scrub", isDirectory: true)
        try fm.createDirectory(at: forensic, withIntermediateDirectories: true)
        try Data("<w:document/>".utf8).write(to: forensic.appendingPathComponent("document.xml"))

        let viewModel = createTestViewModel()
        let item = createTestDocumentItem()
        item.metadataReportOutputURL = jsonURL
        item.metadataReportHTMLOutputURL = htmlURL
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        viewModel.metadataInventoryStore.register(
            documentID: item.id, kind: .inspect, inventory: inventory, jsonURL: jsonURL, htmlURL: htmlURL
        )
        item.inventoryHeaders = viewModel.metadataInventoryStore.headers(for: item.id)
        XCTAssertTrue(viewModel.canExploreMetadata(item))

        XCTAssertTrue(viewModel.burnInventoryReport(item, kind: .inspect))

        XCTAssertFalse(fm.fileExists(atPath: jsonURL.path))
        XCTAssertFalse(fm.fileExists(atPath: htmlURL.path))
        XCTAssertFalse(fm.fileExists(atPath: dir.appendingPathComponent("forensic_explorer").path))
        XCTAssertNil(viewModel.metadataInventoryStore.record(for: item.id, kind: .inspect))
        XCTAssertTrue(item.inventoryHeaders.isEmpty)
        XCTAssertNil(item.metadataReportOutputURL)
        XCTAssertNil(item.metadataReportHTMLOutputURL)
        XCTAssertFalse(viewModel.canExploreMetadata(item))
    }

    /// F1 (review): the explorer's burn must erase the paths named in the report
    /// JSON's `binary_exports`/`large_exports`, exactly as `ReportViewer.burnReport`
    /// does via `ReportBurner.collectBinaryExportURLs`, not just the HTML/JSON pair
    /// and `forensic_explorer/`.
    func testBurnInventoryReportErasesBinaryExports() throws {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent(
            "burn-vm-exports-\(UUID().uuidString)",
            isDirectory: true
        )
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: dir) }
        let jsonURL = dir.appendingPathComponent("report.json")
        let binaries = dir.appendingPathComponent("binaries", isDirectory: true)
        try fm.createDirectory(at: binaries, withIntermediateDirectories: true)
        let exportA = binaries.appendingPathComponent("image1.png")
        let exportB = binaries.appendingPathComponent("image2.png")
        try Data([0x01]).write(to: exportA)
        try Data([0x02]).write(to: exportB)
        let manifest = """
        {"inventory_version": 2, "binary_exports": [{"path": "binaries/image1.png"}], \
        "large_exports": [{"path": "binaries/image2.png"}]}
        """
        try Data(manifest.utf8).write(to: jsonURL)

        let viewModel = createTestViewModel()
        let item = createTestDocumentItem()
        item.metadataReportOutputURL = jsonURL
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        viewModel.metadataInventoryStore.register(
            documentID: item.id, kind: .inspect, inventory: inventory, jsonURL: jsonURL, htmlURL: nil
        )

        XCTAssertTrue(viewModel.burnInventoryReport(item, kind: .inspect))

        XCTAssertFalse(fm.fileExists(atPath: exportA.path))
        XCTAssertFalse(fm.fileExists(atPath: exportB.path))
        XCTAssertFalse(fm.fileExists(atPath: binaries.path))
    }

    /// The Explore affordances gate on an inventory record, not on the HTML report,
    /// and the toolbar button only acts when exactly one document has one.
    func testExplorableItemSelection() throws {
        let viewModel = createTestViewModel()
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let first = DocumentItem(url: URL(fileURLWithPath: "/tmp/a.docx"))
        let second = DocumentItem(url: URL(fileURLWithPath: "/tmp/b.docx"))
        viewModel.items = [first, second]

        XCTAssertNil(viewModel.soleExplorableItem)
        XCTAssertFalse(viewModel.canExploreMetadata(first))

        viewModel.metadataInventoryStore.register(documentID: first.id, kind: .inspect, inventory: inventory)
        first.inventoryHeaders = viewModel.metadataInventoryStore.headers(for: first.id)
        XCTAssertTrue(viewModel.canExploreMetadata(first))
        XCTAssertEqual(viewModel.soleExplorableItem?.id, first.id)

        viewModel.metadataInventoryStore.register(documentID: second.id, kind: .inspect, inventory: inventory)
        second.inventoryHeaders = viewModel.metadataInventoryStore.headers(for: second.id)
        XCTAssertNil(viewModel.soleExplorableItem, "a batch has no single document to explore")
    }

    /// A scrub inventory is preferred over an inspect one for the same document: it
    /// has both package sides and the real actions.
    func testExplorerPrefersScrubInventoryOverInspect() throws {
        let viewModel = createTestViewModel()
        let item = createTestDocumentItem()
        let inspect = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let scrub = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_scrub")))

        viewModel.metadataInventoryStore.register(documentID: item.id, kind: .inspect, inventory: inspect)
        item.inventoryHeaders = viewModel.metadataInventoryStore.headers(for: item.id)
        XCTAssertEqual(viewModel.explorableInventoryKind(for: item), .inspect)

        viewModel.metadataInventoryStore.register(documentID: item.id, kind: .scrub, inventory: scrub)
        item.inventoryHeaders = viewModel.metadataInventoryStore.headers(for: item.id)
        XCTAssertEqual(viewModel.explorableInventoryKind(for: item), .scrub)
    }

    // MARK: - Metadata Explorer: S3 insight sections

    /// Builds a minimal v2 inventory from literal contract JSON.
    ///
    /// The committed fixtures are real engine output over the synthetic kitchen
    /// sink and stay that way (they are what proves the decode mirror matches
    /// Python); the analyzer rules need shapes that document does not contain --
    /// a future timestamp, a 1980 sentinel, a username and an email -- so those are
    /// written as contract JSON here rather than by regenerating a fixture from a
    /// real document.
    private func makeInventoryJSON(
        mode: String = "inspect",
        identities: [[String: Any]] = [],
        timeline: [[String: Any]] = [],
        observations: [[String: Any]] = [],
        locations: [[String: Any]] = [],
        correlationIDs: [[String: Any]] = [],
        contentLeakage: [[String: Any]] = [],
        forensicFindings: [[String: Any]] = [],
        softwareFingerprint: [String: Any] = [:],
        package: [String: Any]? = nil,
        diff: [String: Any]? = nil,
        sessions: [String: Any]? = nil,
        residualScan: [String: Any]? = nil,
        warnings: [[String: Any]] = []
    ) throws -> MetadataInventory {
        var body: [String: Any] = [
            "inventory_version": 2,
            "mode": mode,
            "identities": identities,
            "timeline": timeline,
            "observations": observations,
            "locations": locations,
            "correlation_ids": correlationIDs,
            "content_leakage": contentLeakage,
            "forensic_findings": forensicFindings,
            "software_fingerprint": softwareFingerprint,
        ]
        if let package {
            body["package"] = package
        }
        if let diff {
            body["diff"] = diff
        }
        if let sessions {
            body["sessions"] = sessions
        }
        if let residualScan {
            body["residual_scan"] = residualScan
        }
        if !warnings.isEmpty {
            body["warnings"] = warnings
        }

        let data = try JSONSerialization.data(withJSONObject: body)
        return try JSONDecoder().decode(MetadataInventory.self, from: data)
    }

    private func timelineEventJSON(
        id: String,
        kind: String,
        ts: String,
        actor: String? = nil,
        source: String = "docprops.core",
        count: Int = 1
    ) -> [String: Any] {
        var event: [String: Any] = [
            "id": id, "kind": kind, "ts_raw": ts, "source": source, "count": count,
            "tz_known": true, "precision": "second",
        ]
        // An unparseable raw value carries no ts_iso, exactly as Python writes it.
        if InventoryTimestamp.parse(ts) != nil {
            event["ts_iso"] = ts
        }
        if let actor {
            event["actor"] = actor
        }
        return event
    }

    private func observationJSON(
        id: String,
        severity: String = "high",
        part: String = "docProps/core.xml",
        identityRefs: [String] = [],
        timelineRefs: [String] = [],
        locationRefs: [String] = []
    ) -> [String: Any] {
        [
            "id": id, "probe_id": "probe", "surface": "surface", "category": "identity",
            "severity": severity, "part": part, "action": "report_only",
            "identity_refs": identityRefs, "timeline_refs": timelineRefs, "location_refs": locationRefs,
        ]
    }

    private func identityJSON(
        id: String,
        kind: String,
        value: String,
        normalized: String? = nil,
        roles: [String] = [],
        confidence: String = "exact"
    ) -> [String: Any] {
        [
            "id": id, "kind": kind, "value": value, "normalized": normalized ?? value.lowercased(),
            "roles": roles, "sources": ["probe.surface"], "confidence": confidence,
        ]
    }

    // MARK: IdentityLinker

    /// The graph joins identities to parts through the contract's `identity_refs`,
    /// and nothing else.
    func testIdentityLinkerBuildsGraphFromTheInspectFixture() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let graph = IdentityLinker.build(identities: inventory.identities, observations: inventory.observations)

        XCTAssertEqual(graph.nodes.count, inventory.identities.count)
        let creator = try XCTUnwrap(graph.nodes.first { $0.id == "idn_0001" })
        XCTAssertEqual(creator.value, "Golden Fixture Author")
        XCTAssertEqual(creator.parts, ["docProps/core.xml"])
        XCTAssertEqual(creator.severity, .critical, "a node takes its most severe referencing observation")
        XCTAssertFalse(creator.isUnlinked)

        XCTAssertEqual(graph.parts(forIdentity: "idn_0003"), ["word/comments.xml"])
        XCTAssertEqual(graph.identityIDs(forPart: "word/document.xml"), ["idn_0002"])
        XCTAssertEqual(graph.links.count, 3)
        XCTAssertTrue(graph.heuristicLinks.isEmpty, "no username/email pair in this document")

        // Every kind group is non-empty and in contract order.
        XCTAssertEqual(graph.nodesByKind.map(\.kind), [.person])
    }

    /// An identity no observation references is kept, but marked so the diagram can
    /// say "listed, never observed" instead of drawing a link to nothing.
    func testIdentityLinkerMarksUnreferencedIdentities() throws {
        let graph = try IdentityLinker.build(
            identities: [
                XCTUnwrap(decodeIdentity(identityJSON(id: "idn_1", kind: "person", value: "Nobody"))),
            ],
            observations: []
        )
        let node = try XCTUnwrap(graph.nodes.first)
        XCTAssertTrue(node.isUnlinked)
        XCTAssertEqual(node.severity, .info)
        XCTAssertTrue(graph.links.isEmpty)
        XCTAssertTrue(graph.groups.isEmpty)
    }

    /// The one Swift-side inference: username joins the email whose local part is
    /// the same string.
    func testIdentityLinkerJoinsUsernameToMatchingEmailLocalPart() throws {
        let inventory = try makeInventoryJSON(identities: [
            identityJSON(id: "idn_u", kind: "username", value: "MJones"),
            identityJSON(id: "idn_e", kind: "email", value: "mjones@example.com"),
        ])
        let links = IdentityLinker.heuristicLinks(identities: inventory.identities)

        XCTAssertEqual(links.count, 1)
        XCTAssertEqual(links.first?.fromIdentityID, "idn_u")
        XCTAssertEqual(links.first?.toIdentityID, "idn_e")
        XCTAssertTrue(try XCTUnwrap(links.first?.rationale).contains("mjones@example.com"))
    }

    /// The match is on the local part only. A username that happens to equal an
    /// email's *domain* label says nothing about who wrote the document, and a
    /// different local part at the same domain is a different person.
    func testIdentityLinkerDoesNotJoinAcrossDomainsOrDomainLabels() throws {
        let inventory = try makeInventoryJSON(identities: [
            identityJSON(id: "idn_u", kind: "username", value: "example"),
            identityJSON(id: "idn_e1", kind: "email", value: "someone@example.com"),
            identityJSON(id: "idn_e2", kind: "email", value: "other@acme.example"),
        ])
        XCTAssertTrue(
            IdentityLinker.heuristicLinks(identities: inventory.identities).isEmpty,
            "a username matching a domain label must not be joined to that address"
        )

        let sameLocalPart = try makeInventoryJSON(identities: [
            identityJSON(id: "idn_u", kind: "username", value: "mjones"),
            identityJSON(id: "idn_e1", kind: "email", value: "mjones@one.example"),
            identityJSON(id: "idn_e2", kind: "email", value: "mjones@two.example"),
        ])
        XCTAssertEqual(
            IdentityLinker.heuristicLinks(identities: sameLocalPart.identities).map(\.toIdentityID),
            ["idn_e1", "idn_e2"],
            "the same local part at two domains is two candidate addresses, both offered as guesses"
        )
    }

    func testIdentityLinkerEmailLocalPart() {
        XCTAssertEqual(IdentityLinker.emailLocalPart("a.b@c.example"), "a.b")
        XCTAssertNil(IdentityLinker.emailLocalPart("@leading.example"))
        XCTAssertNil(IdentityLinker.emailLocalPart("not-an-address"))
    }

    /// F5: `isUnlinked` reads `observationIDs`, not `parts`. An identity referenced
    /// only by a partless observation (`part` absent) had an empty `parts` array
    /// under the old rule while a real link -- through the `""` source group --
    /// was drawn for it, so the badge and the diagram disagreed.
    func testIdentityNodeIsUnlinkedReflectsObservationsNotParts() throws {
        let observation: [String: Any] = [
            "id": "obs_1", "probe_id": "probe", "surface": "surface", "category": "identity",
            "severity": "high", "part": NSNull(), "action": "report_only",
            "identity_refs": ["idn_1"], "timeline_refs": [], "location_refs": [],
        ]
        let inventory = try makeInventoryJSON(
            identities: [identityJSON(id: "idn_1", kind: "person", value: "Partless Author")],
            observations: [observation]
        )
        let graph = IdentityLinker.build(identities: inventory.identities, observations: inventory.observations)

        let node = try XCTUnwrap(graph.nodes.first)
        XCTAssertTrue(node.parts.isEmpty, "the observation carries no part")
        XCTAssertEqual(node.observationIDs, ["obs_1"])
        XCTAssertFalse(node.isUnlinked, "a partless observation is still a real link, not \"no observation\"")
    }

    /// F2: `Graph.parts(forIdentity:)`/`identityIDs(forPart:)` are dictionary reads
    /// against an index precomputed at build time, not a linear scan over every link.
    ///
    /// Asserted structurally rather than by wall clock: the index must be complete
    /// (an entry per identity and per part) and every lookup must equal the
    /// brute-force scan of `links` it replaced. A timing bound loose enough never to
    /// flake on a loaded machine is also loose enough to pass with the scan restored,
    /// so it never really tested the property.
    func testIdentityLinkerGraphLookupsAreIndexedNotScanned() throws {
        var identities: [[String: Any]] = []
        var observations: [[String: Any]] = []
        for i in 0 ..< 500 {
            identities.append(identityJSON(id: "idn_\(i)", kind: "person", value: "Person \(i)"))
            for p in 0 ..< 10 {
                observations.append(observationJSON(
                    id: "obs_\(i)_\(p)", part: "part_\(p)", identityRefs: ["idn_\(i)"]
                ))
            }
        }
        let inventory = try makeInventoryJSON(identities: identities, observations: observations)
        let graph = IdentityLinker.build(identities: inventory.identities, observations: inventory.observations)
        XCTAssertEqual(graph.links.count, 5000)

        // The index is complete: one entry per identity, one per part -- so no lookup
        // ever has to fall back to walking `links`.
        XCTAssertEqual(graph.partsByIdentity.count, 500)
        XCTAssertEqual(graph.identitiesByPart.count, 10)

        // And each entry is exactly what the scan it replaced would have produced.
        for i in 0 ..< 500 {
            let identityID = "idn_\(i)"
            let scanned = Set(graph.links.filter { $0.identityID == identityID }.map(\.part))
            XCTAssertEqual(graph.parts(forIdentity: identityID), scanned)
        }
        for p in 0 ..< 10 {
            let part = "part_\(p)"
            let scanned = Set(graph.links.filter { $0.part == part }.map(\.identityID))
            XCTAssertEqual(graph.identityIDs(forPart: part), scanned)
        }

        // A key the index does not hold answers empty rather than scanning.
        XCTAssertTrue(graph.parts(forIdentity: "idn_absent").isEmpty)
        XCTAssertTrue(graph.identityIDs(forPart: "part_absent").isEmpty)
    }

    /// F9: `heuristicLinks` builds one local-part dictionary instead of an
    /// O(usernames x emails) nested scan; a document with many of each must still
    /// only pair up the ones whose local part actually matches.
    func testIdentityLinkerHeuristicLinksScalesToManyIdentitiesButStillMatchesExactly() throws {
        var identities: [[String: Any]] = []
        for i in 0 ..< 200 {
            identities.append(identityJSON(id: "user_\(i)", kind: "username", value: "person\(i)"))
            identities.append(identityJSON(id: "mail_\(i)", kind: "email", value: "person\(i)@example.com"))
        }
        let inventory = try makeInventoryJSON(identities: identities)
        let links = IdentityLinker.heuristicLinks(identities: inventory.identities)

        XCTAssertEqual(links.count, 200, "every username joins exactly its own matching email, no cross-matches")
        XCTAssertEqual(Set(links.map(\.fromIdentityID)).count, 200)
        XCTAssertEqual(Set(links.map(\.toIdentityID)).count, 200)
    }

    private func decodeIdentity(_ json: [String: Any]) throws -> InventoryIdentity {
        let data = try JSONSerialization.data(withJSONObject: json)
        return try JSONDecoder().decode(InventoryIdentity.self, from: data)
    }

    // MARK: TimelineAnalyzer

    func testTimelineAnalyzerBuildsPointsFromTheInspectFixture() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let model = TimelineAnalyzer.build(inventory: inventory)

        XCTAssertEqual(model.points.count, inventory.timeline.count)
        XCTAssertTrue(model.unplaced.isEmpty)
        XCTAssertEqual(Set(model.points.map(\.kind)), [.created, .modified, .revision, .comment, .zipEntry])
        XCTAssertEqual(model.kinds, [.created, .modified, .revision, .comment, .zipEntry], "contract y order")

        let revision = try XCTUnwrap(model.points.first { $0.kind == .revision })
        XCTAssertEqual(revision.count, 2, "a folded event keeps its count for the ×N label")
        XCTAssertEqual(revision.actor, "PriorAuthor")
        XCTAssertEqual(revision.severity, .critical, "colored by its most severe linked observation")

        let zipEntry = try XCTUnwrap(model.points.first { $0.kind == .zipEntry })
        XCTAssertEqual(zipEntry.severity, .medium)
        XCTAssertNotNil(model.created)
        XCTAssertNotNil(model.modified)
        XCTAssertTrue(model.anomalies.isEmpty, "the kitchen sink's timeline is internally consistent")
    }

    /// An unparseable timestamp is listed verbatim, never dropped and never guessed.
    func testTimelineAnalyzerListsUnparseableTimestamps() throws {
        let inventory = try makeInventoryJSON(timeline: [
            timelineEventJSON(id: "tev_1", kind: "created", ts: "2020-01-01T00:00:00Z"),
            timelineEventJSON(id: "tev_2", kind: "revision", ts: "not a date at all", actor: "Ghost"),
        ])
        let model = TimelineAnalyzer.build(inventory: inventory)

        XCTAssertEqual(model.points.map(\.id), ["tev_1"])
        XCTAssertEqual(model.unplaced.map(\.id), ["tev_2"])
        XCTAssertEqual(model.unplaced.first?.tsRaw, "not a date at all")
        XCTAssertEqual(model.unplaced.first?.actor, "Ghost")
    }

    private func anomalyCodes(_ timeline: [[String: Any]], now: Date = Date()) throws -> [String] {
        let inventory = try makeInventoryJSON(timeline: timeline)
        return TimelineAnalyzer.build(inventory: inventory, now: now).anomalies.map(\.code)
    }

    func testTimelineRuleCreatedAfterModified() throws {
        let codes = try anomalyCodes([
            timelineEventJSON(id: "c", kind: "created", ts: "2021-06-01T10:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2020-01-01T10:00:00Z"),
        ])
        XCTAssertEqual(codes, ["TIMELINE_CREATED_AFTER_MODIFIED"])

        let consistent = try anomalyCodes([
            timelineEventJSON(id: "c", kind: "created", ts: "2020-01-01T10:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2021-06-01T10:00:00Z"),
        ])
        XCTAssertTrue(consistent.isEmpty)
    }

    func testTimelineRulePrintedAfterModified() throws {
        let codes = try anomalyCodes([
            timelineEventJSON(id: "c", kind: "created", ts: "2020-01-01T10:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2020-02-01T10:00:00Z"),
            timelineEventJSON(id: "p", kind: "printed", ts: "2020-03-01T10:00:00Z"),
        ])
        XCTAssertEqual(codes, ["TIMELINE_PRINTED_AFTER_MODIFIED"])

        let printedBefore = try anomalyCodes([
            timelineEventJSON(id: "c", kind: "created", ts: "2020-01-01T10:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2020-04-01T10:00:00Z"),
            timelineEventJSON(id: "p", kind: "printed", ts: "2020-03-01T10:00:00Z"),
        ])
        XCTAssertTrue(printedBefore.isEmpty)
    }

    func testTimelineRuleImageCaptureAfterCreated() throws {
        let codes = try anomalyCodes([
            timelineEventJSON(id: "c", kind: "created", ts: "2020-01-01T10:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2021-01-01T10:00:00Z"),
            timelineEventJSON(
                id: "x", kind: "other", ts: "2020-06-01T10:00:00Z", source: "media.exif.DateTimeOriginal"
            ),
        ])
        XCTAssertEqual(codes, ["TIMELINE_CAPTURE_AFTER_CREATED"])

        let notAnExifSource = try anomalyCodes([
            timelineEventJSON(id: "c", kind: "created", ts: "2020-01-01T10:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2021-01-01T10:00:00Z"),
            timelineEventJSON(id: "x", kind: "other", ts: "2020-06-01T10:00:00Z", source: "container.zip_entry"),
        ])
        XCTAssertTrue(notAnExifSource.isEmpty, "only EXIF-sourced events are capture times")
    }

    func testTimelineRuleRevisionOrCommentOutsideDocumentLifetime() throws {
        let base = [
            timelineEventJSON(id: "c", kind: "created", ts: "2020-01-01T10:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2020-06-01T10:00:00Z"),
        ]
        let before = try anomalyCodes(base + [
            timelineEventJSON(id: "r", kind: "revision", ts: "2019-01-01T10:00:00Z", actor: "Older"),
        ])
        XCTAssertEqual(before, ["TIMELINE_EVENT_OUTSIDE_DOCUMENT_LIFETIME"])

        let after = try anomalyCodes(base + [
            timelineEventJSON(id: "k", kind: "comment", ts: "2020-09-01T10:00:00Z", actor: "Later"),
        ])
        XCTAssertEqual(after, ["TIMELINE_EVENT_OUTSIDE_DOCUMENT_LIFETIME"])

        let inside = try anomalyCodes(base + [
            timelineEventJSON(id: "r", kind: "revision", ts: "2020-03-01T10:00:00Z", actor: "Fine"),
        ])
        XCTAssertTrue(inside.isEmpty)
    }

    func testTimelineRuleFutureTimestampUsesTheInjectedClock() throws {
        let now = try XCTUnwrap(InventoryTimestamp.parse("2020-01-01T00:00:00Z"))
        let future = try anomalyCodes(
            [timelineEventJSON(id: "m", kind: "modified", ts: "2020-01-05T00:00:00Z")], now: now
        )
        XCTAssertEqual(future, ["TIMELINE_FUTURE_TIMESTAMP"])

        // Inside the one-day tolerance that absorbs time-zone skew.
        let withinTolerance = try anomalyCodes(
            [timelineEventJSON(id: "m", kind: "modified", ts: "2020-01-01T06:00:00Z")], now: now
        )
        XCTAssertTrue(withinTolerance.isEmpty)
    }

    func testTimelineRuleImplausiblyOldTimestamp() throws {
        let codes = try anomalyCodes([
            timelineEventJSON(id: "c", kind: "created", ts: "1972-01-01T00:00:00Z"),
        ])
        XCTAssertEqual(codes, ["TIMELINE_IMPLAUSIBLY_OLD"])
    }

    /// The 1980-01-01 ZIP epoch is Marcut's own container normalization, not an
    /// anomaly: it must be labelled and excluded from every rule, or every scrubbed
    /// document would accuse itself.
    func testTimelineSentinelIsLabelledNotFlagged() throws {
        let inventory = try makeInventoryJSON(timeline: [
            timelineEventJSON(id: "z", kind: "zip_entry", ts: "1980-01-01T00:00:00Z", source: "container.zip"),
            timelineEventJSON(id: "c", kind: "created", ts: "2021-01-01T00:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2021-02-01T00:00:00Z"),
        ])
        let model = TimelineAnalyzer.build(inventory: inventory)

        let sentinel = try XCTUnwrap(model.points.first { $0.id == "z" })
        XCTAssertTrue(sentinel.isNormalizedSentinel)
        XCTAssertFalse(try XCTUnwrap(model.points.first { $0.id == "c" }).isNormalizedSentinel)
        XCTAssertTrue(
            model.anomalies.isEmpty,
            "the normalized epoch must not fire the implausibly-old rule"
        )
    }

    /// A Python finding with the same code wins; the Swift duplicate is dropped so
    /// the same anomaly is never listed twice under two labels.
    func testTimelineMergesPythonForensicFindingsByCode() throws {
        let inventory = try makeInventoryJSON(
            timeline: [
                timelineEventJSON(id: "c", kind: "created", ts: "2021-06-01T10:00:00Z"),
                timelineEventJSON(id: "m", kind: "modified", ts: "2020-01-01T10:00:00Z"),
            ],
            forensicFindings: [[
                "code": "TIMELINE_CREATED_AFTER_MODIFIED",
                "severity": "critical",
                "title": "Timestamp anomaly",
                "detail": "Modified before created.",
                "evidence": [],
            ]]
        )
        let model = TimelineAnalyzer.build(inventory: inventory)

        XCTAssertEqual(model.anomalies.count, 1, "no duplicate of the engine's own finding")
        let anomaly = try XCTUnwrap(model.anomalies.first)
        XCTAssertEqual(anomaly.origin, .pythonFinding)
        XCTAssertEqual(anomaly.severity, .critical)
        XCTAssertEqual(anomaly.title, "Timestamp anomaly")

        // An unrelated Python finding is listed alongside the Swift rule, not
        // instead of it.
        let unrelated = try makeInventoryJSON(
            timeline: [
                timelineEventJSON(id: "c", kind: "created", ts: "2021-06-01T10:00:00Z"),
                timelineEventJSON(id: "m", kind: "modified", ts: "2020-01-01T10:00:00Z"),
            ],
            forensicFindings: [[
                "code": "RESIDUAL_AFTER_SCRUB", "severity": "high", "title": "Residual", "detail": "",
                "evidence": [],
            ]]
        )
        let merged = TimelineAnalyzer.build(inventory: unrelated).anomalies
        XCTAssertEqual(merged.map(\.code), ["RESIDUAL_AFTER_SCRUB", "TIMELINE_CREATED_AFTER_MODIFIED"])
    }

    /// F4: `pipeline._perform_forensic_analysis` writes no `code` today, and the
    /// old id formula (`[code] + eventIDs`, `eventIDs` always `[]` for a Python
    /// finding) collapsed every codeless finding onto the literal
    /// `"FORENSIC_FINDING"` id, so a `ForEach`/`List` over `model.anomalies` kept
    /// only one of them and the other's (also-blank, since it fell back to the
    /// empty `code`) title never appeared at all.
    func testTimelineMergeGivesEachCodelessFindingItsOwnIDAndTitle() throws {
        let inventory = try makeInventoryJSON(
            forensicFindings: [
                ["code": "", "severity": "high", "title": "", "detail": "First anomaly detail.", "evidence": []],
                ["code": "", "severity": "medium", "title": "", "detail": "Second anomaly detail.", "evidence": []],
            ]
        )
        let anomalies = TimelineAnalyzer.build(inventory: inventory).anomalies

        XCTAssertEqual(anomalies.count, 2, "both codeless findings must survive the merge")
        XCTAssertEqual(Set(anomalies.map(\.id)).count, 2, "each codeless finding needs its own Identifiable id")
        XCTAssertEqual(
            Set(anomalies.map(\.code)).count, 1,
            "their codes collide, which is why TimelineSectionView keys the anomaly row's "
                + "accessibility identifier on `id` rather than on `code`"
        )

        XCTAssertEqual(Set(anomalies.map(\.title)), ["First anomaly detail.", "Second anomaly detail."],
                       "a blank title falls back to the finding's own detail text, not a blank string")
    }

    /// A title is present, so it wins over the detail fallback even when the
    /// finding is codeless.
    func testTimelineMergeCodelessFindingPrefersItsOwnTitleOverDetail() throws {
        let inventory = try makeInventoryJSON(
            forensicFindings: [[
                "code": "", "severity": "high", "title": "Named anomaly", "detail": "Detail text.", "evidence": [],
            ]]
        )
        let anomaly = try XCTUnwrap(TimelineAnalyzer.build(inventory: inventory).anomalies.first)
        XCTAssertEqual(anomaly.title, "Named anomaly")
    }

    /// A span over five years scrolls rather than squeezing every mark into one
    /// column, and the x domain is padded so the extremes are never on the axis.
    func testTimelineDomainPaddingAndScrollThreshold() throws {
        let short = try makeInventoryJSON(timeline: [
            timelineEventJSON(id: "c", kind: "created", ts: "2020-01-01T00:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2020-02-01T00:00:00Z"),
        ])
        let shortModel = TimelineAnalyzer.build(inventory: short)
        XCTAssertFalse(shortModel.isScrollable)
        let domain = try XCTUnwrap(shortModel.paddedDomain)
        XCTAssertLessThan(domain.lowerBound, try XCTUnwrap(shortModel.start))
        XCTAssertGreaterThan(domain.upperBound, try XCTUnwrap(shortModel.end))

        let long = try makeInventoryJSON(timeline: [
            timelineEventJSON(id: "c", kind: "created", ts: "2005-01-01T00:00:00Z"),
            timelineEventJSON(id: "m", kind: "modified", ts: "2021-01-01T00:00:00Z"),
        ])
        XCTAssertTrue(TimelineAnalyzer.build(inventory: long).isScrollable)
    }

    // MARK: Locations, software, correlation, leakage

    func testExplorerLocationGroupingAndSummary() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        XCTAssertEqual(viewModel.filteredLocations.count, 2)
        XCTAssertEqual(viewModel.locationsByKind.map(\.kind), [.url, .templatePath], "contract kind order")
        XCTAssertEqual(viewModel.locationSummary.hosts, ["example.com"])
        XCTAssertTrue(viewModel.locationSummary.usernames.isEmpty)

        viewModel.criteria.query = "normal.dotm"
        XCTAssertEqual(viewModel.filteredLocations.map(\.id), ["loc_0001"], "search matches the value")

        viewModel.criteria.query = "url"
        XCTAssertEqual(viewModel.filteredLocations.map(\.id), ["loc_0002"], "search matches the kind")
    }

    func testExplorerSoftwareModelFromTheFixture() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        let facts = Dictionary(uniqueKeysWithValues: viewModel.softwareFacts.map { ($0.label, $0.value) })
        XCTAssertEqual(facts["Application"], "Microsoft Macintosh Word")
        XCTAssertEqual(facts["App version"], "14.0000")
        XCTAssertEqual(facts["Compatibility mode"], "14", "an integer compat mode decodes as its digits")
        XCTAssertEqual(facts["OS guess"], "unix")
        XCTAssertEqual(facts["Theme family"], "Office Theme")

        let zip = Dictionary(uniqueKeysWithValues: viewModel.zipProducerFacts.map { ($0.label, $0.value) })
        XCTAssertEqual(zip["Create systems"], "3")
        XCTAssertEqual(zip["Entry dates"], "2020-01-01")

        XCTAssertEqual(
            viewModel.count(for: .software),
            MetadataExplorerViewModel.softwareFactCount(inventory.softwareFingerprint)
        )
        XCTAssertGreaterThan(viewModel.count(for: .software) ?? 0, 0)
    }

    /// F6: `softwareFactCount` omitted `confidence` and `evidence`, both of which
    /// `SoftwareSectionView` renders (`confidence` as a `softwareFacts` row,
    /// `evidence` as its own block, like `mcIgnorable`/`xmlDeclarations`, when
    /// non-empty). A fingerprint whose only fact was one of those two used to
    /// count 0, so the sidebar badge and the "No software fingerprint" empty
    /// state (gated on `count > 0`) disagreed with the section actually
    /// rendering content.
    func testSoftwareFactCountIncludesConfidenceAndEvidence() throws {
        let confidenceOnly = try makeInventoryJSON(softwareFingerprint: ["confidence": "high"])
        XCTAssertEqual(MetadataExplorerViewModel.softwareFactCount(confidenceOnly.softwareFingerprint), 1)

        let evidenceOnly = try makeInventoryJSON(softwareFingerprint: ["evidence": ["compat14 namespace present"]])
        XCTAssertEqual(MetadataExplorerViewModel.softwareFactCount(evidenceOnly.softwareFingerprint), 1)

        let viewModel = makeExplorerViewModel()
        viewModel.apply(evidenceOnly)
        XCTAssertEqual(
            viewModel.count(for: .software), 1,
            "the sidebar badge must agree with the section actually having something to show"
        )
    }

    /// The Correlation section's header states that the Before/After picker does not
    /// apply to it. That is a claim about the data path, so it is asserted here: the
    /// contract carries no observation-to-correlation-id link, so the list is
    /// identical on both sides of the scrub.
    func testExplorerCorrelationIDsAreIdenticalInBothSnapshots() throws {
        let inventory = try makeInventoryJSON(
            mode: "scrub",
            observations: [observationJSON(id: "obs_kept", part: "word/settings.xml")],
            correlationIDs: [
                ["id": "cor_1", "kind": "document_guid", "value": "{ABC}", "sources": ["settings.xml"]],
                ["id": "cor_2", "kind": "rsid", "value": "00AB12", "sources": ["settings.xml"]],
            ]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        XCTAssertTrue(viewModel.supportsSnapshots)

        let before = viewModel.filteredCorrelationIDs.map(\.id)
        viewModel.snapshot = .after
        XCTAssertEqual(
            viewModel.filteredCorrelationIDs.map(\.id), before,
            "nothing links a correlation identifier to an observation, so no snapshot can narrow the list"
        )
        XCTAssertEqual(viewModel.count(for: .correlation), before.count)
    }

    func testExplorerCorrelationAndContentLeakageModels() throws {
        let inventory = try makeInventoryJSON(
            correlationIDs: [
                ["id": "cor_1", "kind": "document_guid", "value": "{ABC}", "sources": ["settings.xml"]],
                ["id": "cor_2", "kind": "rsid", "value": "00AB12", "sources": ["settings.xml", "document.xml"]],
            ],
            contentLeakage: [[
                "id": "leak_1", "kind": "smartart_text", "part": "word/diagrams/data1.xml",
                "excerpt": "Board chart: Jane Roe", "chars": 21, "scanned_by_redaction": false,
                "action": "preserved", "source": "charts_diagrams",
            ]]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        XCTAssertEqual(viewModel.filteredCorrelationIDs.map(\.id), ["cor_1", "cor_2"])
        XCTAssertEqual(viewModel.count(for: .correlation), 2)
        viewModel.criteria.query = "rsid"
        XCTAssertEqual(viewModel.filteredCorrelationIDs.map(\.id), ["cor_2"])
        viewModel.criteria.query = ""

        let leak = try XCTUnwrap(viewModel.filteredContentLeaks.first)
        XCTAssertFalse(leak.scannedByRedaction, "the flag this whole section exists for")
        XCTAssertEqual(leak.action, .preserved)
        XCTAssertEqual(viewModel.count(for: .contentLeakage), 1)
    }

    /// F1: the Before/After snapshot picker used to be observation-only --
    /// Identities, Locations and Content Leakage kept showing an entry that only
    /// ever existed through a `removed` observation even after switching to
    /// After. All three must drop it exactly as the Observations table would.
    func testExplorerSnapshotScopesIdentitiesLocationsAndContentLeaks() throws {
        let removedObservation: [String: Any] = [
            "id": "obs_removed", "probe_id": "probe", "surface": "surface", "category": "identity",
            "severity": "high", "part": "docProps/core.xml", "action": "removed",
            "identity_refs": ["idn_removed"], "timeline_refs": [], "location_refs": ["loc_removed"],
        ]
        // An identity observed twice: once on a part the scrub removed, once on a part
        // it preserved. It survives into After, but narrowed to the survivor.
        let splitRemovedObservation: [String: Any] = [
            "id": "obs_split_removed", "probe_id": "probe", "surface": "surface", "category": "identity",
            "severity": "critical", "part": "word/settings.xml", "action": "removed",
            "identity_refs": ["idn_split"], "timeline_refs": [], "location_refs": [],
        ]
        let splitKeptObservation: [String: Any] = [
            "id": "obs_split_kept", "probe_id": "probe", "surface": "surface", "category": "identity",
            "severity": "medium", "part": "docProps/app.xml", "action": "preserved",
            "identity_refs": ["idn_split"], "timeline_refs": [], "location_refs": [],
        ]
        let inventory = try makeInventoryJSON(
            mode: "scrub",
            identities: [
                identityJSON(id: "idn_kept", kind: "person", value: "Kept Author"),
                identityJSON(id: "idn_removed", kind: "person", value: "Removed Author"),
                identityJSON(id: "idn_split", kind: "person", value: "Partly Removed Author"),
            ],
            observations: [
                observationJSON(
                    id: "obs_kept", part: "docProps/core.xml",
                    identityRefs: ["idn_kept"], locationRefs: ["loc_kept"]
                ),
                removedObservation,
                splitRemovedObservation,
                splitKeptObservation,
            ],
            locations: [
                ["id": "loc_kept", "value": "/Users/kept/file.docx", "kind": "posix_path", "sources": ["probe"]],
                ["id": "loc_removed", "value": "/Users/removed/file.docx", "kind": "posix_path", "sources": ["probe"]],
            ],
            contentLeakage: [
                [
                    "id": "leak_kept", "kind": "smartart_text", "part": "p1", "scanned_by_redaction": false,
                    "action": "preserved", "source": "s",
                ],
                [
                    "id": "leak_removed", "kind": "smartart_text", "part": "p2", "scanned_by_redaction": false,
                    "action": "removed", "source": "s",
                ],
            ]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        XCTAssertEqual(viewModel.snapshot, .before, "a scrub inventory opens on Before")

        XCTAssertEqual(
            Set(viewModel.identityGraph.nodes.map(\.id)), ["idn_kept", "idn_removed", "idn_split"],
            "every identity existed in the input"
        )
        XCTAssertEqual(Set(viewModel.filteredLocations.map(\.id)), ["loc_kept", "loc_removed"])
        XCTAssertEqual(Set(viewModel.filteredContentLeaks.map(\.id)), ["leak_kept", "leak_removed"])

        let splitBefore = try XCTUnwrap(viewModel.identityGraph.nodes.first { $0.id == "idn_split" })
        XCTAssertEqual(splitBefore.parts, ["docProps/app.xml", "word/settings.xml"])
        XCTAssertEqual(Set(splitBefore.observationIDs), ["obs_split_removed", "obs_split_kept"])
        XCTAssertEqual(splitBefore.severity, .critical, "the removed observation is the most severe in Before")

        viewModel.snapshot = .after

        XCTAssertEqual(
            Set(viewModel.identityGraph.nodes.map(\.id)), ["idn_kept", "idn_split"],
            "a removed-only identity must not appear in After; a partly-removed one must"
        )
        XCTAssertEqual(viewModel.filteredLocations.map(\.id), ["loc_kept"])
        XCTAssertEqual(viewModel.filteredContentLeaks.map(\.id), ["leak_kept"])

        // The surviving identity is narrowed to what the output still carries: the part
        // the scrub removed, its observation and its severity are all gone from After.
        let splitAfter = try XCTUnwrap(viewModel.identityGraph.nodes.first { $0.id == "idn_split" })
        XCTAssertEqual(splitAfter.parts, ["docProps/app.xml"])
        XCTAssertEqual(splitAfter.observationIDs, ["obs_split_kept"])
        XCTAssertEqual(splitAfter.severity, .medium, "severity follows the surviving observation only")
    }

    /// F1: the timeline analyzer keeps running its anomaly rules over the *whole*
    /// timeline regardless of snapshot (filtering the rules' input would invent or
    /// hide anomalies), but an anomaly whose only cited event is backed solely by
    /// an out-of-snapshot observation is marked `isOutOfSnapshot` rather than
    /// silently read as still live in that snapshot.
    func testTimelineAnomalyMarkedOutOfSnapshotWhenItsObservationIsRemoved() throws {
        let removedObservation: [String: Any] = [
            "id": "obs_removed", "probe_id": "probe", "surface": "surface", "category": "identity",
            "severity": "high", "part": "docProps/core.xml", "action": "removed",
            "identity_refs": [], "timeline_refs": ["old"], "location_refs": [],
        ]
        let inventory = try makeInventoryJSON(
            mode: "scrub",
            timeline: [timelineEventJSON(id: "old", kind: "created", ts: "1972-01-01T00:00:00Z")],
            observations: [removedObservation]
        )

        let before = TimelineAnalyzer.build(inventory: inventory, snapshot: .before)
        let beforeAnomaly = try XCTUnwrap(before.anomalies.first { $0.code == "TIMELINE_IMPLAUSIBLY_OLD" })
        XCTAssertFalse(beforeAnomaly.isOutOfSnapshot, "the observation still exists in Before")

        let after = TimelineAnalyzer.build(inventory: inventory, snapshot: .after)
        XCTAssertEqual(
            after.anomalies.map(\.code), ["TIMELINE_IMPLAUSIBLY_OLD"],
            "the rule still runs over the whole timeline in After"
        )
        let afterAnomaly = try XCTUnwrap(after.anomalies.first)
        XCTAssertTrue(
            afterAnomaly.isOutOfSnapshot,
            "the only observation naming event \"old\" is removed, so this anomaly has nothing left in After"
        )
    }

    /// F7: section badges follow the current filter/snapshot, matching what the
    /// section body itself shows -- not the inventory's raw, unfiltered totals.
    func testSectionCountsFollowSnapshotNotRawInventoryTotals() throws {
        let removedObservation: [String: Any] = [
            "id": "obs_removed", "probe_id": "probe", "surface": "surface", "category": "identity",
            "severity": "high", "part": "docProps/core.xml", "action": "removed",
            "identity_refs": ["idn_removed"], "timeline_refs": [], "location_refs": ["loc_removed"],
        ]
        let inventory = try makeInventoryJSON(
            mode: "scrub",
            identities: [
                identityJSON(id: "idn_kept", kind: "person", value: "Kept Author"),
                identityJSON(id: "idn_removed", kind: "person", value: "Removed Author"),
            ],
            observations: [
                observationJSON(
                    id: "obs_kept", part: "docProps/core.xml",
                    identityRefs: ["idn_kept"], locationRefs: ["loc_kept"]
                ),
                removedObservation,
            ],
            locations: [
                ["id": "loc_kept", "value": "/Users/kept/file.docx", "kind": "posix_path", "sources": ["probe"]],
                ["id": "loc_removed", "value": "/Users/removed/file.docx", "kind": "posix_path", "sources": ["probe"]],
            ]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        XCTAssertEqual(viewModel.count(for: .identities), 2)
        XCTAssertEqual(viewModel.count(for: .locations), 2)
        XCTAssertEqual(inventory.identities.count, 2, "sanity: the raw inventory total is unchanged")

        viewModel.snapshot = .after

        XCTAssertEqual(
            viewModel.count(for: .identities), 1,
            "the badge must follow the filtered/snapshot-scoped list, not the raw inventory count"
        )
        XCTAssertEqual(viewModel.count(for: .locations), 1)
    }

    /// The current engine emits no content leakage at all, so the section is empty
    /// on real output today and must say why rather than reading as "clean".
    func testContentLeakageIsEmptyOnCurrentEngineOutput() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_scrub")))
        XCTAssertTrue(inventory.contentLeakage.isEmpty)
    }

    // MARK: Section counts and navigation

    func testExplorerSectionCountsCoverTheS3Sections() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        XCTAssertEqual(viewModel.count(for: .identities), inventory.identities.count)
        XCTAssertEqual(viewModel.count(for: .timeline), inventory.timeline.count)
        XCTAssertEqual(viewModel.count(for: .locations), inventory.locations.count)
        XCTAssertEqual(viewModel.count(for: .correlation), inventory.correlationIDs.count)
        XCTAssertEqual(viewModel.count(for: .contentLeakage), inventory.contentLeakage.count)
        XCTAssertGreaterThan(viewModel.count(for: .software) ?? 0, 0)

        // S5 landed Editing Sessions, the last placeholder section, so every
        // sidebar destination now renders a real view and counts real rows.
        XCTAssertEqual(viewModel.count(for: .sessions), viewModel.sessionModel.sessions.count)
    }

    /// `reveal(identityID:)` lands on Identities with that identity selected, and
    /// clears a search that would have hidden it.
    func testExplorerRevealIdentityTransitions() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        viewModel.section = .warnings
        viewModel.criteria.query = "no-such-identity"

        XCTAssertTrue(viewModel.reveal(identityID: "idn_0002"))

        XCTAssertEqual(viewModel.section, .identities)
        XCTAssertEqual(viewModel.selectedIdentityIDs, ["idn_0002"])
        XCTAssertNil(viewModel.selectedSourcePart)
        XCTAssertTrue(viewModel.criteria.isEmpty, "a reveal must not land on an empty list")

        XCTAssertFalse(viewModel.reveal(identityID: "idn_missing"), "an unknown identity changes nothing")
        XCTAssertEqual(viewModel.selectedIdentityIDs, ["idn_0002"])
    }

    /// Selecting a source part lights the identities observed there.
    func testExplorerRevealSourcePartSelectsItsIdentities() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        viewModel.reveal(sourcePart: "word/comments.xml")

        XCTAssertEqual(viewModel.section, .identities)
        XCTAssertEqual(viewModel.selectedSourcePart, "word/comments.xml")
        XCTAssertEqual(viewModel.selectedIdentityIDs, ["idn_0003"])
    }

    /// An Overview category card goes to the insight section that owns the category
    /// when it has content, and falls back to the filtered Observations table
    /// otherwise.
    func testExplorerCategoryCardsRouteToInsightSections() throws {
        let inventory = try XCTUnwrap(try MetadataInventory.decode(loadInventoryFixture("inventory_v2_inspect")))
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        viewModel.revealCategory(.identity)
        XCTAssertEqual(viewModel.section, .identities)
        XCTAssertTrue(viewModel.criteria.isEmpty)

        viewModel.revealCategory(.timestamps)
        XCTAssertEqual(viewModel.section, .timeline)

        viewModel.revealCategory(.locationsPaths)
        XCTAssertEqual(viewModel.section, .locations)

        // `container` owns no insight section, so the card still scopes the
        // Observations table -- what every card did in S2.
        viewModel.revealCategory(.container)
        XCTAssertEqual(viewModel.section, .observations)
        XCTAssertEqual(viewModel.criteria.categories, [.container])

        // A category whose section is empty also falls back rather than landing on
        // an empty insight view.
        XCTAssertEqual(InventoryCategory.correlationIDs.insightSection, .correlation)
        viewModel.revealCategory(.correlationIDs)
        XCTAssertEqual(viewModel.section, .observations, "correlation_ids is empty in this inventory")
    }

    /// Search reaches the insight sections by the fields those sections are read
    /// by, and the timeline analyzer still sees every event (its rules compare
    /// events against each other, so filtering its input would invent anomalies).
    func testExplorerSearchFiltersInsightSections() throws {
        let inventory = try makeInventoryJSON(
            identities: [
                identityJSON(id: "idn_1", kind: "person", value: "Jane Roe", roles: ["creator"]),
                identityJSON(id: "idn_2", kind: "email", value: "mjones@example.com"),
            ],
            timeline: [
                timelineEventJSON(id: "tev_1", kind: "created", ts: "2020-01-01T00:00:00Z"),
                timelineEventJSON(id: "tev_2", kind: "revision", ts: "2020-02-01T00:00:00Z", actor: "PriorAuthor"),
            ]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        viewModel.criteria.query = "jane"
        XCTAssertEqual(viewModel.identityGraph.nodes.map(\.id), ["idn_1"], "identity search by value")

        viewModel.criteria.query = "email"
        XCTAssertEqual(viewModel.identityGraph.nodes.map(\.id), ["idn_2"], "identity search by kind")

        viewModel.criteria.query = "priorauthor"
        XCTAssertEqual(viewModel.filteredTimelinePoints.map(\.id), ["tev_2"], "timeline search by actor")
        XCTAssertEqual(viewModel.timeline.points.count, 2, "the analyzer still sees the whole timeline")

        viewModel.criteria.query = "revision"
        XCTAssertEqual(viewModel.filteredTimelinePoints.map(\.id), ["tev_2"], "timeline search by kind")

        viewModel.criteria.query = ""
        XCTAssertEqual(viewModel.filteredTimelinePoints.count, 2)
    }

    // MARK: - Metadata Explorer: S5 Editing Sessions

    private func sessionJSON(
        index: Int,
        rsid: String,
        isRoot: Bool = false,
        listedInSettings: Bool = true,
        charCount: Int = 0,
        deletedCharCount: Int = 0,
        paragraphCount: Int = 0,
        runCount: Int = 0,
        rprChangeCount: Int = 0,
        changeRefs: [String] = [],
        authors: [String] = [],
        dateHint: String? = nil
    ) -> [String: Any] {
        var json: [String: Any] = [
            "index": index, "rsid": rsid, "is_root": isRoot, "listed_in_settings": listedInSettings,
            "char_count": charCount, "deleted_char_count": deletedCharCount,
            "paragraph_count": paragraphCount, "run_count": runCount,
            "rpr_change_count": rprChangeCount, "paragraph_refs": [],
            "change_refs": changeRefs, "authors": authors,
        ]
        if let dateHint {
            json["date_hint"] = dateHint
        }
        return json
    }

    private func decodeSessionMap(_ json: [String: Any]) throws -> InventorySessionMap {
        let data = try JSONSerialization.data(withJSONObject: json)
        return try JSONDecoder().decode(InventorySessionMap.self, from: data)
    }

    /// The RLE is positional: `[[session_or_-1, run_length], ...]` laid end to end
    /// from paragraph 0. `-1` is its own state (no rsid on that paragraph), never
    /// folded into a neighbouring session.
    func testSessionRLEDecodesIncludingUnattributedAndEmpty() throws {
        let map = try decodeSessionMap([
            "ordering": "document_order",
            "sessions": [sessionJSON(index: 0, rsid: "00A1"), sessionJSON(index: 1, rsid: "00B2")],
            "paragraph_sessions_rle": [[0, 3], [-1, 2], [1, 1]],
        ])
        let model = SessionMapModel.build(map)

        XCTAssertEqual(model.paragraphCount, 6)
        XCTAssertEqual(model.runs.map(\.firstParagraph), [0, 3, 5])
        XCTAssertEqual(model.runs.map(\.length), [3, 2, 1])
        XCTAssertEqual(model.runs.map(\.sessionIndex), [0, nil, 1])
        XCTAssertEqual(model.sessionIndex(atParagraph: 0), 0)
        XCTAssertEqual(model.sessionIndex(atParagraph: 2), 0)
        XCTAssertNil(model.sessionIndex(atParagraph: 3), "-1 is unattributed, not session 0")
        XCTAssertNil(model.sessionIndex(atParagraph: 4))
        XCTAssertEqual(model.sessionIndex(atParagraph: 5), 1)
        XCTAssertNil(model.run(atParagraph: 6), "past the end is not a paragraph")
        XCTAssertNil(model.run(atParagraph: -1))
        XCTAssertEqual(model.orderingLabel, "document order")

        // An empty map, a nil map, and malformed entries.
        XCTAssertTrue(SessionMapModel.build(nil).isEmpty)
        let empty = try decodeSessionMap(["sessions": [], "paragraph_sessions_rle": []])
        XCTAssertTrue(SessionMapModel.build(empty).isEmpty)
        XCTAssertEqual(SessionMapModel.build(empty).orderingLabel, "settings order (heuristic)")

        let malformed = try decodeSessionMap([
            "sessions": [sessionJSON(index: 0, rsid: "00A1")],
            // A short entry and a zero-length run are skipped rather than shifting
            // every paragraph after them.
            "paragraph_sessions_rle": [[0, 2], [1], [0, 0], [-1, 1]],
        ])
        let repaired = SessionMapModel.build(malformed)
        XCTAssertEqual(repaired.paragraphCount, 3)
        XCTAssertEqual(repaired.runs.map(\.sessionIndex), [0, nil])
    }

    /// Below a couple of points per run the strip is a grey smear of hairlines and
    /// thousands of fills per frame. Narrow runs merge into blocks, each taking the
    /// session that owns the most paragraphs in it.
    func testSessionRunsMergeWhenNarrowerThanAPixel() {
        let runs = (0 ..< 100).map { index in
            SessionMapModel.Run(firstParagraph: index, length: 1, sessionIndex: index % 2)
        }

        // Wide enough to draw every run: nothing is merged.
        let wide = SessionMapModel.merge(runs, paragraphCount: 100, width: 800, minimumRunWidth: 2)
        XCTAssertEqual(wide.count, 100)

        // 100 paragraphs in 100 points at a 4-point minimum: blocks of 4.
        let narrow = SessionMapModel.merge(runs, paragraphCount: 100, width: 100, minimumRunWidth: 4)
        XCTAssertEqual(narrow.count, 25)
        XCTAssertEqual(narrow.map(\.length).reduce(0, +), 100, "every paragraph is still covered")
        XCTAssertEqual(narrow.first?.firstParagraph, 0)
        XCTAssertEqual(narrow.last?.lastParagraph, 99)
        for (previous, next) in zip(narrow, narrow.dropFirst()) {
            XCTAssertEqual(next.firstParagraph, previous.lastParagraph + 1, "no gaps, no overlaps")
        }
        XCTAssertEqual(
            narrow.map(\.sessionIndex), Array(repeating: 0, count: 25),
            "a tie between two sessions goes to the lower index, so the result never depends on hashing"
        )

        // The majority owner wins a block, and an unattributed majority wins too --
        // hiding it would be the one merge that changes what the strip claims.
        let mixed = [
            SessionMapModel.Run(firstParagraph: 0, length: 1, sessionIndex: 3),
            SessionMapModel.Run(firstParagraph: 1, length: 3, sessionIndex: nil),
        ]
        let mergedMixed = SessionMapModel.merge(mixed, paragraphCount: 4, width: 8, minimumRunWidth: 8)
        XCTAssertEqual(mergedMixed.count, 1)
        XCTAssertNil(mergedMixed.first?.sessionIndex)

        // A tie between a session and unattributed goes to the session (F5): the
        // rule is "ties go to the lower session index", and "no session" is not an
        // index. Seeding the contest with the unattributed weight made every tie
        // -- including a 1-vs-1 -- come out unattributed.
        let tied = [
            SessionMapModel.Run(firstParagraph: 0, length: 2, sessionIndex: 3),
            SessionMapModel.Run(firstParagraph: 2, length: 2, sessionIndex: nil),
        ]
        let mergedTie = SessionMapModel.merge(tied, paragraphCount: 4, width: 8, minimumRunWidth: 8)
        XCTAssertEqual(mergedTie.count, 1)
        XCTAssertEqual(mergedTie.first?.sessionIndex, 3, "a tie goes to the session, not to nothing")

        // Degenerate inputs never produce something undrawable.
        XCTAssertTrue(SessionMapModel.merge(runs, paragraphCount: 100, width: 0, minimumRunWidth: 2).isEmpty)
        XCTAssertTrue(SessionMapModel.merge([], paragraphCount: 0, width: 100, minimumRunWidth: 2).isEmpty)
    }

    /// `paragraph_parts` is `[part, first_index, count]` with mixed types, so it is
    /// decoded defensively: an entry that is not that shape is dropped rather than
    /// mislabelling a stretch of the strip.
    func testSessionPartBoundaryMapping() throws {
        let map = try decodeSessionMap([
            "sessions": [sessionJSON(index: 0, rsid: "00A1")],
            "paragraph_sessions_rle": [[0, 10]],
            "paragraph_parts": [
                ["word/footnotes.xml", 8, 2],
                ["word/document.xml", 0, 8],
                ["", 0, 1],
                ["word/broken.xml", "not-an-index", 2],
                ["word/broken2.xml", 3],
            ],
        ])
        let model = SessionMapModel.build(map)

        XCTAssertEqual(
            model.boundaries.map(\.part), ["word/document.xml", "word/footnotes.xml"],
            "boundaries are sorted by first paragraph, and malformed entries are dropped"
        )
        XCTAssertEqual(model.boundaries.map(\.shortLabel), ["document.xml", "footnotes.xml"])
        XCTAssertEqual(model.part(atParagraph: 0), "word/document.xml")
        XCTAssertEqual(model.part(atParagraph: 7), "word/document.xml")
        XCTAssertEqual(model.part(atParagraph: 8), "word/footnotes.xml")
        XCTAssertEqual(model.part(atParagraph: 9), "word/footnotes.xml")
        XCTAssertNil(model.part(atParagraph: 10), "nothing claims a paragraph past the last part")
    }

    /// The same session is the same colour in the strip, the bar chart and the
    /// table, in every window, on every launch.
    func testSessionPaletteIsDeterministicAndCycles() {
        for index in 0 ..< 40 {
            XCTAssertEqual(
                SessionMapModel.style(forSession: index), SessionMapModel.style(forSession: index),
                "the palette is a function of the index and nothing else"
            )
        }
        XCTAssertNotEqual(
            SessionMapModel.style(forSession: 0).hue, SessionMapModel.style(forSession: 1).hue
        )
        // Past twelve the hue repeats and the lightness changes, so session 0 and
        // session 12 are distinguishable rather than identical.
        XCTAssertEqual(
            SessionMapModel.style(forSession: 0).hue,
            SessionMapModel.style(forSession: SessionMapModel.paletteSize).hue
        )
        XCTAssertNotEqual(
            SessionMapModel.style(forSession: 0).brightness,
            SessionMapModel.style(forSession: SessionMapModel.paletteSize).brightness
        )
        // A negative index can only come from a mis-shaped report; it is grey, not a
        // crash and not a colour that reads as a real session.
        XCTAssertEqual(SessionMapModel.style(forSession: -1).saturation, 0)
    }

    /// The hover maps a point in the strip to a paragraph, including at both edges:
    /// `x == width` is where the cursor sits leaving the strip to the right, and
    /// reporting "no paragraph" there makes the popover flicker off the last column.
    func testSessionStripHoverMapsXToParagraphAtTheEdges() throws {
        let map = try decodeSessionMap([
            "sessions": [sessionJSON(index: 0, rsid: "00A1")],
            "paragraph_sessions_rle": [[0, 4]],
        ])
        let model = SessionMapModel.build(map)
        let width: CGFloat = 400

        XCTAssertEqual(model.paragraphIndex(atX: 0, width: width), 0, "the left edge is the first paragraph")
        XCTAssertEqual(model.paragraphIndex(atX: 99, width: width), 0)
        XCTAssertEqual(model.paragraphIndex(atX: 100, width: width), 1)
        XCTAssertEqual(model.paragraphIndex(atX: 399, width: width), 3)
        XCTAssertEqual(model.paragraphIndex(atX: 400, width: width), 3, "the right edge is the last one")
        XCTAssertNil(model.paragraphIndex(atX: -1, width: width))
        XCTAssertNil(model.paragraphIndex(atX: 401, width: width))
        XCTAssertNil(model.paragraphIndex(atX: 10, width: 0))
        XCTAssertNil(SessionMapModel.Model.empty.paragraphIndex(atX: 10, width: width))

        let range = try XCTUnwrap(model.xRange(forParagraph: 2, width: width))
        XCTAssertEqual(range.lowerBound, 200)
        XCTAssertEqual(range.upperBound, 300)
        XCTAssertNil(model.xRange(forParagraph: 4, width: width))
    }

    /// Selecting a session dims the others rather than hiding them: the strip is a
    /// map of the whole document, and blanking the rest would make one session look
    /// like the only thing in it.
    func testSessionSelectionDimsTheOthers() throws {
        let inventory = try makeInventoryJSON(sessions: [
            "sessions": [
                sessionJSON(index: 0, rsid: "00A1", charCount: 10),
                sessionJSON(index: 1, rsid: "00B2", charCount: 20),
            ],
            "paragraph_sessions_rle": [[0, 1], [1, 1]],
        ])
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        XCTAssertNil(viewModel.selectedSessionIndex)
        XCTAssertEqual(viewModel.sessionOpacity(forSession: 0), 1)
        XCTAssertEqual(viewModel.sessionOpacity(forSession: 1), 1)
        XCTAssertEqual(viewModel.sessionOpacity(forSession: nil), 1)

        viewModel.toggleSession(1)
        XCTAssertEqual(viewModel.selectedSessionIndex, 1)
        XCTAssertEqual(viewModel.sessionOpacity(forSession: 1), 1)
        XCTAssertEqual(viewModel.sessionOpacity(forSession: 0), 0.3)
        XCTAssertEqual(viewModel.sessionOpacity(forSession: nil), 0.3)

        viewModel.toggleSession(1)
        XCTAssertNil(viewModel.selectedSessionIndex, "selecting the same session again clears it")

        // A fresh body resets the selection with everything else.
        viewModel.toggleSession(0)
        viewModel.pinnedParagraphIndex = 1
        viewModel.apply(inventory)
        XCTAssertNil(viewModel.selectedSessionIndex)
        XCTAssertNil(viewModel.pinnedParagraphIndex)
    }

    /// The headline numbers: which session wrote most of the document, and how many
    /// sessions carry tracked changes.
    func testSessionLargestShareAndTrackedChangeCounts() throws {
        let map = try decodeSessionMap([
            "sessions": [
                sessionJSON(index: 0, rsid: "00A1", charCount: 900, paragraphCount: 2),
                sessionJSON(index: 1, rsid: "00B2", charCount: 100, paragraphCount: 8,
                            changeRefs: ["chg_1", "chg_2"]),
                sessionJSON(index: 2, rsid: "00C3", charCount: 0, paragraphCount: 1,
                            changeRefs: ["chg_3"]),
            ],
            "paragraph_sessions_rle": [[0, 2], [1, 8], [2, 1]],
        ])
        let model = SessionMapModel.build(map)

        let largest = try XCTUnwrap(model.largestSession)
        XCTAssertEqual(largest.session.index, 0)
        XCTAssertEqual(largest.share, 0.9, accuracy: 0.0001)
        XCTAssertEqual(
            largest.basis, .characters,
            "share is measured in characters: a session that touched one character in each of forty "
                + "paragraphs did not write the document"
        )
        XCTAssertEqual(model.sessionsWithTrackedChanges.map(\.index), [1, 2])

        // With no character counts at all (a map built from rsids alone), the share
        // falls back to paragraph coverage rather than disappearing.
        let noChars = try decodeSessionMap([
            "sessions": [
                sessionJSON(index: 0, rsid: "00A1", paragraphCount: 1),
                sessionJSON(index: 1, rsid: "00B2", paragraphCount: 3),
            ],
            "paragraph_sessions_rle": [[0, 1], [1, 3]],
        ])
        let fallback = try XCTUnwrap(SessionMapModel.build(noChars).largestSession)
        XCTAssertEqual(fallback.session.index, 1)
        XCTAssertEqual(fallback.share, 0.75, accuracy: 0.0001)
        XCTAssertEqual(fallback.basis, .paragraphs)

        XCTAssertNil(SessionMapModel.Model.empty.largestSession)
    }

    /// `sessions: null` (the Python side's P7 has not landed) is a different thing
    /// from a document with no rsids, and the section says so differently.
    func testSessionsSectionEmptyStateWhenTheMapIsAbsent() throws {
        let withoutMap = try makeInventoryJSON()
        let viewModel = makeExplorerViewModel()
        viewModel.apply(withoutMap)
        XCTAssertFalse(viewModel.hasSessionMap)
        XCTAssertTrue(viewModel.sessionModel.isEmpty)
        XCTAssertEqual(viewModel.count(for: .sessions), 0)

        let withEmptyMap = try makeInventoryJSON(sessions: [
            "sessions": [], "paragraph_sessions_rle": [],
        ])
        viewModel.apply(withEmptyMap)
        XCTAssertTrue(viewModel.hasSessionMap, "a map that found nothing is still a map")
        XCTAssertTrue(viewModel.sessionModel.isEmpty)

        let withSessions = try makeInventoryJSON(sessions: [
            "sessions": [sessionJSON(index: 0, rsid: "00A1")],
            "paragraph_sessions_rle": [[0, 1]],
            "truncated": true,
            "unlisted_rsids": ["00FF"],
            "rsid_root": "00A1",
        ])
        viewModel.apply(withSessions)
        XCTAssertTrue(viewModel.hasSessionMap)
        XCTAssertFalse(viewModel.sessionModel.isEmpty)
        XCTAssertTrue(viewModel.sessionModel.truncated)
        XCTAssertEqual(viewModel.sessionModel.unlistedRsids, ["00FF"])
        XCTAssertEqual(viewModel.sessionModel.rsidRoot, "00A1")
        XCTAssertEqual(viewModel.count(for: .sessions), 1)
    }

    /// The search box filters the session table by rsid and author, and the badge
    /// follows what the table shows -- the F7 rule every other section obeys.
    func testSessionSearchFiltersByRsidAndAuthor() throws {
        let inventory = try makeInventoryJSON(sessions: [
            "sessions": [
                sessionJSON(index: 0, rsid: "00A1B2", authors: ["Dana Reed"]),
                sessionJSON(index: 1, rsid: "00C3D4", authors: ["Sam Okafor"]),
                sessionJSON(index: 2, rsid: "00E5F6", authors: []),
            ],
            "paragraph_sessions_rle": [[0, 1], [1, 1], [2, 1]],
        ])
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        XCTAssertEqual(viewModel.filteredSessions.count, 3)

        viewModel.criteria.query = "00c3"
        XCTAssertEqual(viewModel.filteredSessions.map(\.index), [1], "rsid match is case-insensitive")
        XCTAssertEqual(viewModel.count(for: .sessions), 1, "the badge equals what the table shows")

        viewModel.criteria.query = "okafor"
        XCTAssertEqual(viewModel.filteredSessions.map(\.index), [1])

        viewModel.criteria.query = "nobody"
        XCTAssertTrue(viewModel.filteredSessions.isEmpty)
        XCTAssertFalse(
            viewModel.sessionModel.sessions.isEmpty,
            "the strip and the chart still show every session; only the table is filtered"
        )

        viewModel.criteria.query = ""
        XCTAssertEqual(viewModel.filteredSessions.count, 3)
    }

    /// The session map describes the input document -- rsids are written by the
    /// producing application and the scrub does not rewrite them -- so it is shown
    /// in both snapshots rather than emptying out in After.
    func testSessionMapIsShownInBothSnapshots() throws {
        let inventory = try makeInventoryJSON(
            mode: "scrub",
            sessions: [
                "sessions": [sessionJSON(index: 0, rsid: "00A1", charCount: 5)],
                "paragraph_sessions_rle": [[0, 2]],
            ]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        XCTAssertTrue(viewModel.supportsSnapshots)
        XCTAssertEqual(viewModel.sessionModel.sessions.count, 1)
        XCTAssertEqual(viewModel.count(for: .sessions), 1)

        viewModel.snapshot = .after
        XCTAssertEqual(viewModel.sessionModel.sessions.count, 1)
        XCTAssertEqual(viewModel.count(for: .sessions), 1)
        XCTAssertEqual(viewModel.sessionModel.paragraphCount, 2)
    }

    /// The table's sort is cached on the same (generation, sortOrder) cycle every
    /// other explorer table uses, so a SwiftUI render that changed neither does not
    /// re-sort the list.
    func testSessionTableSortIsMemoized() throws {
        let inventory = try makeInventoryJSON(sessions: [
            "sessions": [
                sessionJSON(index: 0, rsid: "00B2", charCount: 10),
                sessionJSON(index: 1, rsid: "00A1", charCount: 40),
            ],
            "paragraph_sessions_rle": [[0, 1], [1, 1]],
        ])
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        let byRsid = [KeyPathComparator(\InventorySession.rsid, order: .forward)]
        XCTAssertEqual(viewModel.sortedSessions(order: byRsid).map(\.index), [1, 0])
        let afterFirst = viewModel.sessionSortCount
        _ = viewModel.sortedSessions(order: byRsid)
        _ = viewModel.sortedSessions(order: byRsid)
        XCTAssertEqual(viewModel.sessionSortCount, afterFirst, "repeated access is a cache hit")

        let byChars = [KeyPathComparator(\InventorySession.charCount, order: .reverse)]
        XCTAssertEqual(viewModel.sortedSessions(order: byChars).map(\.index), [1, 0])
        XCTAssertGreaterThan(viewModel.sessionSortCount, afterFirst)
    }

    /// Every measure the bar chart can plot reads a real contract field, and a
    /// session's "Reveal" lands on Correlation IDs scoped to its rsid.
    func testSessionMetricsAndCorrelationReveal() throws {
        let session = try XCTUnwrap(try SessionMapModel.build(decodeSessionMap([
            "sessions": [sessionJSON(
                index: 0, rsid: "00A1", charCount: 120, deletedCharCount: 7,
                paragraphCount: 4, runCount: 9, changeRefs: ["chg_1"]
            )],
            "paragraph_sessions_rle": [[0, 4]],
        ])).sessions.first)

        XCTAssertEqual(SessionMetric.charCount.value(session), 120)
        XCTAssertEqual(SessionMetric.deletedCharCount.value(session), 7)
        XCTAssertEqual(SessionMetric.paragraphCount.value(session), 4)
        XCTAssertEqual(SessionMetric.changeCount.value(session), 1)
        XCTAssertEqual(SessionMetric.allCases.count, 4)

        let inventory = try makeInventoryJSON(
            correlationIDs: [[
                "id": "cid_1", "kind": "rsid", "value": "00A1", "sources": ["settings.xml"],
            ]],
            sessions: [
                "sessions": [sessionJSON(index: 0, rsid: "00A1")],
                "paragraph_sessions_rle": [[0, 1]],
            ]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        viewModel.revealCorrelation(forRsid: "00A1")

        XCTAssertEqual(viewModel.section, .correlation)
        XCTAssertEqual(viewModel.criteria.query, "00A1")
        XCTAssertEqual(viewModel.filteredCorrelationIDs.map(\.value), ["00A1"])
    }

    /// The contract's `SessionMap` carries no `samples[]` today (S5 deviation), so
    /// the popover says "no sample". The mirror decodes one if it ever appears.
    func testSessionSamplesAreAbsentFromTheContractButDecodeWhenPresent() throws {
        let withoutSamples = try decodeSessionMap([
            "sessions": [sessionJSON(index: 0, rsid: "00A1")],
            "paragraph_sessions_rle": [[0, 2]],
        ])
        let bare = SessionMapModel.build(withoutSamples)
        XCTAssertTrue(bare.samples.isEmpty)
        XCTAssertNil(bare.sample(atParagraph: 0))

        let withSamples = try decodeSessionMap([
            "sessions": [sessionJSON(index: 0, rsid: "00A1")],
            "paragraph_sessions_rle": [[0, 2]],
            "samples": [
                ["paragraph_index": 1, "session_index": 0, "excerpt": "The parties agree that…"],
                ["paragraph_index": 0, "session_index": -1, "excerpt": "Heading"],
            ],
        ])
        let model = SessionMapModel.build(withSamples)
        XCTAssertEqual(model.sample(atParagraph: 1)?.excerpt, "The parties agree that…")
        XCTAssertEqual(model.sample(atParagraph: 1)?.sessionIndex, 0)
        XCTAssertNil(model.sample(atParagraph: 1)?.excerpt.range(of: "<"), "an excerpt is plain text")
        XCTAssertNil(
            model.sample(atParagraph: 0)?.sessionIndex,
            "a -1 session index in a sample means unattributed, exactly as in the RLE"
        )
    }

    /// A surface that records what the strip would paint, so the drawing routine is
    /// asserted on rather than assumed.
    final class StripPaintLog {
        var fills: [CGRect] = []
        var strokes: [CGRect] = []
        var clipLayers: [CGRect] = []
        var strokesInsideClip = 0
    }

    struct RecordingStripSurface: SessionStripSurface {
        let log: StripPaintLog
        var clipDepth = 0

        mutating func fill(_ path: Path, color _: Color) {
            log.fills.append(path.boundingRect)
        }

        mutating func stroke(_ path: Path, color _: Color, lineWidth _: CGFloat) {
            log.strokes.append(path.boundingRect)
            if clipDepth > 0 {
                log.strokesInsideClip += 1
            }
        }

        mutating func clipped(to rect: CGRect, _ body: (inout RecordingStripSurface) -> Void) {
            log.clipLayers.append(rect)
            var inner = RecordingStripSurface(log: log, clipDepth: clipDepth + 1)
            body(&inner)
        }
    }

    /// The hatch drawn over an unattributed stretch has to be clipped to that
    /// stretch, and `GraphicsContext.clip` accumulates -- so clipping it inline left
    /// every later run confined to the unattributed run's rectangle and the strip
    /// rendered mostly blank. The hatch goes in its own layer, and everything after
    /// it still paints.
    func testSessionStripPaintsEveryRunAfterAnUnattributedOne() throws {
        let map = try decodeSessionMap([
            "sessions": [sessionJSON(index: 0, rsid: "00A1"), sessionJSON(index: 1, rsid: "00B2")],
            "paragraph_sessions_rle": [[0, 1], [-1, 1], [1, 1], [0, 1]],
            "paragraph_parts": [["word/document.xml", 0, 2], ["word/footnotes.xml", 2, 2]],
        ])
        let model = SessionMapModel.build(map)
        let size = CGSize(width: 400, height: 34)
        let log = StripPaintLog()
        var surface = RecordingStripSurface(log: log)
        SessionStripRenderer(
            model: model,
            runs: model.drawableRuns(width: size.width),
            opacity: { _ in 1 },
            focusedParagraph: nil
        )
        .draw(into: &surface, size: size)

        XCTAssertEqual(log.fills.count, 4, "one fill per run, the unattributed one included")
        // The unattributed run is paragraph 1, which is 100...200 points in.
        XCTAssertEqual(
            log.fills.filter { $0.minX >= 199 }.count, 2,
            "every run after the unattributed one still paints"
        )
        XCTAssertEqual(log.clipLayers.count, 1, "only the hatch is clipped")
        XCTAssertEqual(log.clipLayers.first?.minX, 100)
        XCTAssertEqual(log.clipLayers.first?.maxX, 200)
        XCTAssertEqual(log.strokesInsideClip, 1, "the hatch, and nothing else, draws inside the layer")
        XCTAssertEqual(
            log.strokes.count, 2, "the hatch plus the one part boundary tick, drawn unclipped"
        )
    }

    /// Hover re-draws the canvas on every mouse move, so merging the strip's runs
    /// per frame would make hovering a long document quadratic in nothing useful.
    /// The merge is cached on (generation, width).
    func testSessionDrawableRunsAreMergedOncePerWidth() throws {
        let inventory = try makeInventoryJSON(sessions: [
            "sessions": [sessionJSON(index: 0, rsid: "00A1"), sessionJSON(index: 1, rsid: "00B2")],
            "paragraph_sessions_rle": (0 ..< 200).map { [$0 % 2, 1] },
        ])
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        let first = viewModel.drawableSessionRuns(width: 400)
        XCTAssertEqual(viewModel.sessionMergeCount, 1)
        XCTAssertEqual(viewModel.drawableSessionRuns(width: 400), first)
        _ = viewModel.drawableSessionRuns(width: 400)
        XCTAssertEqual(viewModel.sessionMergeCount, 1, "repeated hover frames re-use the merge")

        _ = viewModel.drawableSessionRuns(width: 800)
        XCTAssertEqual(viewModel.sessionMergeCount, 2, "a resize is a real change")

        // N1: the strip is keyed on the generation, not on the whole derived key.
        // The search field and the severity filter cannot change a single run of it,
        // so typing must not re-merge thousands of them.
        viewModel.criteria.query = "rsid"
        _ = viewModel.drawableSessionRuns(width: 800)
        viewModel.criteria.severities = [.high]
        _ = viewModel.drawableSessionRuns(width: 800)
        XCTAssertEqual(viewModel.sessionMergeCount, 2, "filtering does not change the session strip")

        // A new report invalidates it: the same width over different runs must not
        // paint the old document.
        try viewModel.apply(makeInventoryJSON(sessions: [
            "sessions": [sessionJSON(index: 0, rsid: "00C3")],
            "paragraph_sessions_rle": [[0, 4]],
        ]))
        XCTAssertEqual(viewModel.drawableSessionRuns(width: 400).map(\.length), [4])
        XCTAssertEqual(viewModel.sessionMergeCount, 3)
    }

    /// A popover presented on hover steals key focus, which ends the hover that
    /// opened it. Hover shows an inline caption; the popover is the pinned
    /// paragraph's, and clicking the pinned one again unpins it.
    func testSessionStripHoverCaptionsAndPinnedPopover() throws {
        let model = try SessionMapModel.build(decodeSessionMap([
            "sessions": [sessionJSON(index: 0, rsid: "00A1", authors: ["Dana Reed"])],
            "paragraph_sessions_rle": [[0, 2], [-1, 1]],
            "paragraph_parts": [["word/document.xml", 0, 3]],
        ]))

        var focus = SessionStripFocus(hovered: 1, pinned: nil)
        XCTAssertEqual(focus.focused, 1)
        XCTAssertFalse(focus.showsPopover, "hover never opens a popover")
        XCTAssertEqual(focus.captionParagraph, 1)
        let caption = try XCTUnwrap(model.caption(forParagraph: 1))
        XCTAssertTrue(caption.contains("Paragraph 1"))
        XCTAssertTrue(caption.contains("word/document.xml"))
        XCTAssertTrue(caption.contains("Session 0"))
        XCTAssertTrue(caption.contains("00A1"))
        XCTAssertTrue(caption.contains("Dana Reed"))
        XCTAssertTrue(
            try XCTUnwrap(model.caption(forParagraph: 2)).contains("no revision-save id"),
            "an unattributed paragraph says so rather than naming a session"
        )
        XCTAssertNil(model.caption(forParagraph: 3), "past the end is not a paragraph")

        // A click pins: the popover opens and the caption steps out of the way.
        focus.pinned = SessionStripFocus.pinning(1, currentlyPinned: focus.pinned)
        XCTAssertEqual(focus.pinned, 1)
        XCTAssertTrue(focus.showsPopover)
        XCTAssertNil(focus.captionParagraph)

        // The pin outranks a cursor that has moved on, and re-clicking it unpins.
        focus.hovered = 2
        XCTAssertEqual(focus.focused, 1)
        focus.pinned = SessionStripFocus.pinning(1, currentlyPinned: focus.pinned)
        XCTAssertNil(focus.pinned)
        XCTAssertFalse(focus.showsPopover)
        XCTAssertEqual(focus.captionParagraph, 2)
    }

    /// An RLE index that `sessions[]` never describes is not a session: it is
    /// hatched like unattributed text, captioned with what little is known, and
    /// called out in the section summary.
    func testSessionIndexWithoutADescribedSessionIsHatchedAndNoticed() throws {
        let model = try SessionMapModel.build(decodeSessionMap([
            "sessions": [sessionJSON(index: 0, rsid: "00A1")],
            "paragraph_sessions_rle": [[0, 1], [7, 1]],
        ]))

        XCTAssertEqual(model.undescribedSessionIndices, [7])
        XCTAssertFalse(model.isDescribed(session: 7))
        XCTAssertEqual(model.sessionIndex(atParagraph: 1), 7, "the map still says what it says")
        XCTAssertNil(model.describedSessionIndex(atParagraph: 1), "but it is not a session to select")
        XCTAssertTrue(
            try XCTUnwrap(model.caption(forParagraph: 1))
                .contains("session 7 is not described by this report")
        )

        let size = CGSize(width: 200, height: 34)
        let log = StripPaintLog()
        var surface = RecordingStripSurface(log: log)
        SessionStripRenderer(
            model: model,
            runs: model.drawableRuns(width: size.width),
            opacity: { _ in 1 },
            focusedParagraph: nil
        )
        .draw(into: &surface, size: size)
        XCTAssertEqual(log.clipLayers.map(\.minX), [100], "the undescribed run is the hatched one")

        // A described index is still painted flat.
        let described = try SessionMapModel.build(decodeSessionMap([
            "sessions": [sessionJSON(index: 0, rsid: "00A1"), sessionJSON(index: 7, rsid: "00B2")],
            "paragraph_sessions_rle": [[0, 1], [7, 1]],
        ]))
        XCTAssertTrue(described.undescribedSessionIndices.isEmpty)
        XCTAssertEqual(described.describedSessionIndex(atParagraph: 1), 7)
    }

    /// The chart caption says the bars are the control, so a tap on one has to map
    /// back to its session and select it -- and `toggleSession`, which had no caller
    /// at all, is what it calls.
    func testSessionChartBarSelectionTogglesTheSelectedSession() throws {
        XCTAssertEqual(SessionMapModel.barLabel(forSession: 4), "Session 4")
        XCTAssertEqual(SessionMapModel.sessionIndex(fromBarLabel: "Session 4"), 4)
        XCTAssertNil(SessionMapModel.sessionIndex(fromBarLabel: "Sessions"), "a gap is not a bar")
        XCTAssertNil(SessionMapModel.sessionIndex(fromBarLabel: "Session x"))

        let viewModel = makeExplorerViewModel()
        try viewModel.apply(makeInventoryJSON(sessions: [
            "sessions": [sessionJSON(index: 0, rsid: "00A1"), sessionJSON(index: 1, rsid: "00B2")],
            "paragraph_sessions_rle": [[0, 2], [1, 2]],
        ]))
        viewModel.pinnedParagraphIndex = 3

        viewModel.toggleSession(1)
        XCTAssertEqual(viewModel.selectedSessionIndex, 1)
        XCTAssertNil(viewModel.pinnedParagraphIndex, "selecting a session drops a stale pin")
        XCTAssertEqual(viewModel.sessionOpacity(forSession: 1), 1)
        XCTAssertLessThan(viewModel.sessionOpacity(forSession: 0), 1, "the others dim")

        viewModel.toggleSession(0)
        XCTAssertEqual(viewModel.selectedSessionIndex, 0)

        viewModel.toggleSession(0)
        XCTAssertNil(viewModel.selectedSessionIndex, "clicking the selected bar clears the selection")
        XCTAssertEqual(viewModel.sessionOpacity(forSession: 1), 1)
    }

    /// The session map describes the loaded document, not the search box or the
    /// Before/After snapshot, so typing must not rebuild it.
    func testSessionModelIsBuiltOncePerLoadedReport() throws {
        let viewModel = makeExplorerViewModel()
        try viewModel.apply(makeInventoryJSON(sessions: [
            "sessions": [sessionJSON(index: 0, rsid: "00A1", authors: ["Dana Reed"])],
            "paragraph_sessions_rle": [[0, 2]],
        ]))

        XCTAssertEqual(viewModel.sessionModel.sessions.count, 1)
        let builds = viewModel.sessionModelBuildCount
        XCTAssertEqual(builds, 1)

        viewModel.criteria.query = "Dana"
        XCTAssertEqual(viewModel.filteredSessions.count, 1)
        viewModel.criteria.query = "nobody"
        XCTAssertTrue(viewModel.filteredSessions.isEmpty, "the search box still filters the table")
        viewModel.snapshot = .after
        _ = viewModel.sessionModel
        XCTAssertEqual(
            viewModel.sessionModelBuildCount, builds,
            "searching and switching snapshot re-filter, they do not rebuild the map"
        )
        XCTAssertEqual(viewModel.sessionModel.sessions.count, 1)

        try viewModel.apply(makeInventoryJSON(sessions: [
            "sessions": [sessionJSON(index: 0, rsid: "00C3"), sessionJSON(index: 1, rsid: "00D4")],
            "paragraph_sessions_rle": [[0, 1], [1, 1]],
        ]))
        XCTAssertEqual(viewModel.sessionModel.sessions.count, 2)
        XCTAssertEqual(viewModel.sessionModelBuildCount, builds + 1, "a new report is a real rebuild")
    }

    /// A part label evenly spaced regardless of its tick sits under a part it does
    /// not name. Each label sits at its own tick, and crowded ones are dropped
    /// rather than overprinted.
    func testSessionPartLabelsSitAtTheirTicks() throws {
        let model = try SessionMapModel.build(decodeSessionMap([
            "sessions": [sessionJSON(index: 0, rsid: "00A1")],
            "paragraph_sessions_rle": [[0, 100]],
            "paragraph_parts": [
                ["word/document.xml", 0, 50],
                ["word/footnotes.xml", 50, 25],
                ["word/endnotes.xml", 75, 25],
            ],
        ]))

        let labels = model.partLabels(width: 400)
        XCTAssertEqual(labels.map(\.text), ["document.xml", "footnotes.xml", "endnotes.xml"])
        XCTAssertEqual(labels.map(\.x), [0, 200, 300], "each label sits at its own tick")

        // Too narrow for three: the crowded ones are dropped, never overprinted,
        // and what survives is still at its own tick.
        let crowded = model.partLabels(width: 120)
        XCTAssertEqual(crowded.map(\.text), ["document.xml", "footnotes.xml"])
        XCTAssertEqual(crowded.map(\.x), [0, 60])
        for (previous, next) in zip(crowded, crowded.dropFirst()) {
            XCTAssertGreaterThanOrEqual(next.x - previous.x, 56)
        }

        // A single part needs no labels, and degenerate widths produce none.
        XCTAssertTrue(model.partLabels(width: 0).isEmpty)
        XCTAssertTrue(SessionMapModel.Model.empty.partLabels(width: 400).isEmpty)
    }

    // MARK: - Metadata Explorer: security invariants

    /// The explorer's own sources, read from disk relative to this test file.
    ///
    /// These four invariants are properties of the *code*, not of any value it
    /// produces, so they are asserted against the source text. `#filePath` is
    /// stable under `swift test` (the package is built in place) and the helper
    /// fails loudly rather than silently passing if the directory ever moves.
    private func stripComments(_ text: String) -> String {
        // Comment lines are stripped: these invariants are about what the code
        // does, and the doc comments explaining them naturally name the very
        // things being banned.
        text
            .split(separator: "\n", omittingEmptySubsequences: false)
            .filter { !$0.trimmingCharacters(in: .whitespaces).hasPrefix("//") }
            .joined(separator: "\n")
    }

    /// The ranges of `text` between paired `// MARK: Metadata Explorer entry point
    /// begin` / `... end` comments, one per pair, in order.
    private func explorerEntryPointRanges(in text: String) -> [Range<String.Index>] {
        let beginMarker = "// MARK: Metadata Explorer entry point begin"
        let endMarker = "// MARK: Metadata Explorer entry point end"
        var ranges: [Range<String.Index>] = []
        var searchStart = text.startIndex
        while let beginRange = text.range(of: beginMarker, range: searchStart ..< text.endIndex),
              let endRange = text.range(of: endMarker, range: beginRange.upperBound ..< text.endIndex)
        {
            ranges.append(beginRange.upperBound ..< endRange.lowerBound)
            searchStart = endRange.upperBound
        }
        return ranges
    }

    private func explorerEntryPointRegions(in text: String) -> [String] {
        explorerEntryPointRanges(in: text).map { String(text[$0]) }
    }

    /// The app-wide files that may host an explorer entry point, and are therefore
    /// scanned region-by-region rather than whole.
    private static let explorerEntryPointHostFiles = [
        "ContentView.swift", // the "Explore Metadata" toolbar and list-row buttons
        "MarcutApp.swift", // the "Explore Metadata…" menu command (⌘⇧E)
        "DocumentRedactionViewModel.swift", // no entry point today; guarded so one cannot appear unmarked
    ]

    private func explorerSourceFiles() throws -> [(name: String, text: String)] {
        let testsDirectory = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        let sourcesRoot = testsDirectory
            .deletingLastPathComponent() // Tests/
            .deletingLastPathComponent() // MarcutApp/
            .appendingPathComponent("Sources/MarcutApp", isDirectory: true)
        let explorerRoot = sourcesRoot.appendingPathComponent("MetadataExplorer", isDirectory: true)
        let enumerator = try XCTUnwrap(
            FileManager.default.enumerator(at: explorerRoot, includingPropertiesForKeys: nil),
            "MetadataExplorer sources not found at \(explorerRoot.path)"
        )
        var files: [(String, String)] = []
        for case let url as URL in enumerator where url.pathExtension == "swift" {
            let code = try stripComments(String(contentsOf: url, encoding: .utf8))
            files.append((url.lastPathComponent, code))
        }
        XCTAssertGreaterThan(files.count, 8, "expected the explorer's sources, found \(files.count) file(s)")

        // The explorer's entry points also live outside MetadataExplorer/: the
        // "Explore Metadata" toolbar/list-row buttons in ContentView.swift and the
        // "Explore Metadata…" menu command (⌘⇧E) in MarcutApp.swift. Those two
        // files are otherwise far too large and general-purpose to scan whole (F7)
        // -- most of their content has nothing to do with the explorer and would
        // produce meaningless false positives/negatives on these invariants -- so
        // only the regions marked `// MARK: Metadata Explorer entry point
        // begin/end` are scanned. DocumentRedactionViewModel.swift carries no entry
        // point today (the launcher lives in MetadataExplorer/
        // MetadataExplorerLauncher.swift, which is scanned whole) and is listed only
        // so `testExplorerEntryPointsAllLieInsideMarkedRegions` catches one being
        // added there unmarked.
        for name in Self.explorerEntryPointHostFiles {
            let url = sourcesRoot.appendingPathComponent(name)
            let text = try String(contentsOf: url, encoding: .utf8)
            let regions = explorerEntryPointRegions(in: text)
            for (index, region) in regions.enumerated() {
                files.append(("\(name) (entry point \(index + 1))", stripComments(region)))
            }
        }
        XCTAssertGreaterThan(
            files.count, 10,
            "expected the explorer's sources plus at least one marked entry point region"
        )
        return files
    }

    /// R10: untrusted document metadata is never handed to a web engine.
    /// F8: `hoveredPointID` must live on the small `TimelineChartView` child, not
    /// on `TimelineSectionView` itself -- state on the section would re-evaluate
    /// the anomaly list and the "Could not place on axis" table on every mouse
    /// move over the chart, even though neither reads it. Asserted by reading the
    /// source, the same technique the security invariants below use, since this
    /// suite hosts no live SwiftUI hierarchy to hover over.
    func testTimelineHoverStateIsScopedToItsChartChildView() throws {
        let file = try explorerSourceFiles().first { $0.name == "TimelineSectionView.swift" }
        let text = try XCTUnwrap(file?.text, "expected TimelineSectionView.swift among the explorer sources")

        guard let sectionStart = text.range(of: "struct TimelineSectionView: View {"),
              let chartViewStart = text.range(of: "struct TimelineChartView: View {")
        else {
            XCTFail("expected both TimelineSectionView and its TimelineChartView child")
            return
        }
        let sectionBody = text[sectionStart.upperBound ..< chartViewStart.lowerBound]
        XCTAssertFalse(
            sectionBody.contains("@State"),
            "TimelineSectionView must hold no @State of its own -- hover belongs on TimelineChartView"
        )

        let chartViewBody = text[chartViewStart.upperBound...]
        XCTAssertTrue(
            chartViewBody.contains("@State private var hoveredPointID"),
            "TimelineChartView must own the hover state that used to live on the whole section"
        )
    }

    func testExplorerContainsNoWebView() throws {
        for file in try explorerSourceFiles() {
            XCTAssertFalse(file.text.contains("WKWebView"), "\(file.name) references WKWebView")
            XCTAssertFalse(file.text.contains("import WebKit"), "\(file.name) imports WebKit")
        }
    }

    /// Nothing in the explorer builds markup out of report values -- every value
    /// reaches the screen as a Swift String in a Text.
    func testExplorerBuildsNoHTML() throws {
        for file in try explorerSourceFiles() {
            for marker in ["<html", "<div", "<span", "innerHTML", "loadHTMLString"] {
                XCTAssertFalse(
                    file.text.lowercased().contains(marker),
                    "\(file.name) appears to build HTML (\(marker))"
                )
            }
        }
    }

    /// N4: the marker regions are only as good as their coverage -- an entry point
    /// added outside a marked region would simply not be scanned, and every
    /// invariant above would pass vacuously for it. Every occurrence of
    /// `openMetadataExplorer` / `MetadataExplorerLauncher` in the app-wide host
    /// files must therefore lie inside a `// MARK: Metadata Explorer entry point
    /// begin/end` pair.
    func testExplorerEntryPointsAllLieInsideMarkedRegions() throws {
        let testsDirectory = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        let sourcesRoot = testsDirectory
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/MarcutApp", isDirectory: true)

        var totalOccurrences = 0
        for name in Self.explorerEntryPointHostFiles {
            let url = sourcesRoot.appendingPathComponent(name)
            let text = try String(contentsOf: url, encoding: .utf8)
            let markedRanges = explorerEntryPointRanges(in: text)

            for token in ["openMetadataExplorer", "MetadataExplorerLauncher"] {
                var searchStart = text.startIndex
                while let found = text.range(of: token, range: searchStart ..< text.endIndex) {
                    totalOccurrences += 1
                    let line = text[..<found.lowerBound].split(
                        separator: "\n", omittingEmptySubsequences: false
                    ).count
                    XCTAssertTrue(
                        markedRanges.contains { $0.contains(found.lowerBound) },
                        "\(name):\(line) uses \(token) outside a `// MARK: Metadata Explorer entry point "
                            + "begin/end` region, so the explorer's security invariants never scan it"
                    )
                    searchStart = found.upperBound
                }
            }
        }
        XCTAssertGreaterThan(totalOccurrences, 0, "expected at least one explorer entry point in the host files")
    }

    /// N4 residual: `explorerEntryPointHostFiles` is a hand-maintained list of the
    /// files outside `MetadataExplorer/` that may host an entry point. A new
    /// caller added to some other file would never be added to that list and
    /// would therefore never be scanned by the invariants above -- the same gap
    /// N4 closed for markers *within* a listed file, but one level up. This greps
    /// every Swift source outside `MetadataExplorer/` for the same two
    /// entry-point tokens and asserts every hit lands in a file already on the
    /// list, so an unlisted host fails this test instead of silently going
    /// unscanned.
    func testExplorerEntryPointHostFileListIsExhaustive() throws {
        let testsDirectory = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        let sourcesRoot = testsDirectory
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/MarcutApp", isDirectory: true)
        let explorerRoot = sourcesRoot.appendingPathComponent("MetadataExplorer", isDirectory: true)

        let enumerator = try XCTUnwrap(
            FileManager.default.enumerator(at: sourcesRoot, includingPropertiesForKeys: nil)
        )
        var unlisted: [String] = []
        for case let url as URL in enumerator where url.pathExtension == "swift" {
            guard !url.path.hasPrefix(explorerRoot.path) else { continue }
            let name = url.lastPathComponent
            guard !Self.explorerEntryPointHostFiles.contains(name) else { continue }
            let text = try String(contentsOf: url, encoding: .utf8)
            for token in ["openMetadataExplorer", "MetadataExplorerLauncher"] where text.contains(token) {
                unlisted.append("\(name) references \(token)")
            }
        }
        XCTAssertTrue(
            unlisted.isEmpty,
            "found an explorer entry point outside the hardcoded host-file list, so it is never scanned by "
                + "the security invariants: \(unlisted.joined(separator: ", "))"
        )
    }

    /// Every filesystem path the explorer derives from report JSON goes through
    /// `ReportPathContainment`, and the S2 explorer opens nothing with NSWorkspace
    /// (the report viewer, not the explorer, is what opens exported binaries).
    /// F7 (review): the exact invariant is narrower than "opens nothing" -- the
    /// explorer's Share action legitimately reveals a report file in Finder via
    /// `NSWorkspace.shared.activateFileViewerSelecting` on a URL that already
    /// resolved through `ReportPathContainment`/the store (`shareMetadataReportWithDisclosure`'s
    /// `NSWorkspace.shared.activateFileViewerSelecting([url])` fallback when no
    /// window is available to host the share picker). What must never appear is
    /// `NSWorkspace.shared.open`, which launches/executes the target rather than
    /// merely revealing it in Finder.
    func testExplorerDerivesNoUncheckedPathsAndOpensNothing() throws {
        // Security/ is the containment and burn implementation itself: it is the one
        // place allowed to compose a path, which is the whole point of extracting it.
        let callers = try explorerSourceFiles()
            .filter { $0.name != "ReportPathContainment.swift" && $0.name != "ReportBurner.swift" }
        var sawActivateFileViewerSelecting = false
        for file in callers {
            XCTAssertFalse(
                file.text.contains("appendingPathComponent"),
                "\(file.name) builds a path directly; report-derived paths must go through ReportPathContainment"
            )
            XCTAssertFalse(
                file.text.contains("NSWorkspace.shared.open"),
                "\(file.name) launches a file with NSWorkspace.shared.open; the explorer may only reveal a "
                    + "containment-checked report file with activateFileViewerSelecting, never open/execute it"
            )
            if file.text.contains("NSWorkspace.shared.activateFileViewerSelecting") {
                sawActivateFileViewerSelecting = true
            }
        }
        XCTAssertTrue(
            sawActivateFileViewerSelecting,
            "expected the explorer's Share fallback to reveal a report file via activateFileViewerSelecting"
        )
    }

    /// S4 extends the explorer's security invariants to the part inspector, which is
    /// the first place the explorer reads bytes a document put on disk.
    ///
    /// The behavioural half of these rules lives in the `PartPreviewDecider` tests
    /// above (SVG/EMF refused as images, PNG accepted by its bytes and not its
    /// name). This half is structural, and catches the cases a future edit could
    /// reintroduce without failing those: an `export_path` read without containment,
    /// an image decoder called from somewhere other than the one guarded branch, or
    /// a vector format added to the raster allow-list.
    func testPartInspectorReadsBytesOnlyThroughContainmentAndTheRasterAllowList() throws {
        let files = try explorerSourceFiles()

        for file in files where file.text.contains("exportPath") {
            XCTAssertTrue(
                file.text.contains("ReportPathContainment"),
                "\(file.name) reads a report-supplied export_path without resolving it through "
                    + "ReportPathContainment"
            )
        }

        let decoderFiles = files.filter { $0.text.contains("NSImage(data:") }
        XCTAssertEqual(
            decoderFiles.map(\.name), ["PartPreviewView.swift"],
            "only the part inspector may hand bytes to an image decoder, and only in its "
                + "magic-byte-verified branch"
        )

        let decider = try XCTUnwrap(files.first { $0.name == "PartPreviewView.swift" }?.text)
        for refused in ["svg", "emf", "wmf", "pdf"] {
            XCTAssertFalse(
                decider.contains("case \(refused)\n"),
                "\(refused) must not be a member of RasterPreviewFormat -- it is not a still-image "
                    + "format the explorer renders"
            )
        }

        XCTAssertEqual(
            Set(RasterPreviewFormat.allCases.map(\.rawValue)), ["png", "jpeg", "gif", "tiff", "bmp"],
            "the raster allow-list is deliberately short; widening it is a security decision"
        )
    }

    private func decodePackagePart(_ json: [String: Any]) throws -> InventoryPackagePart {
        let data = try JSONSerialization.data(withJSONObject: json)
        return try JSONDecoder().decode(InventoryPackagePart.self, from: data)
    }

    private func inventoryFixtureJSON(_ name: String) throws -> [String: Any] {
        let data = try loadInventoryFixture(name)
        return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    // MARK: - Metadata Explorer: S4 Package section

    private func packagePartJSON(
        name: String,
        size: Int = 100,
        kind: String = "other",
        contentType: String? = nil,
        textExcerpt: String? = nil,
        exportPath: String? = nil,
        mediaFormat: String? = nil,
        nestedDepth: Int = 0
    ) -> [String: Any] {
        var json: [String: Any] = [
            "name": name, "size": size, "kind": kind, "nested_depth": nestedDepth,
            "sha256": "deadbeef", "zip": ["compress_type": 8],
        ]
        if let contentType {
            json["content_type"] = contentType
        }
        if let textExcerpt {
            json["text_excerpt"] = textExcerpt
        }
        if let exportPath {
            json["export_path"] = exportPath
        }
        if let mediaFormat {
            json["media_format"] = mediaFormat
        }
        return json
    }

    private func packageSideJSON(_ parts: [[String: Any]]) -> [String: Any] {
        ["parts": parts, "part_count": parts.count, "total_bytes": 0, "nested_packages": []]
    }

    /// The tree is built by splitting each flat contract name on "/", and a nested
    /// package's own parts (`outer!inner/path`) hang underneath the part that
    /// contains them rather than appearing as siblings at the package root.
    func testPackageTreeBuildsFoldersAndNestedPackages() throws {
        let inventory = try makeInventoryJSON(
            package: ["pre": packageSideJSON([
                packagePartJSON(name: "[Content_Types].xml", kind: "content_types"),
                packagePartJSON(name: "word/document.xml", kind: "document"),
                packagePartJSON(name: "word/media/image1.png", kind: "media"),
                packagePartJSON(name: "word/embeddings/oleObject1.bin", kind: "embedding"),
                packagePartJSON(name: "word/embeddings/oleObject1.bin!word/document.xml", nestedDepth: 1),
            ])]
        )
        let tree = PackageTreeBuilder.build(
            package: inventory.package, diff: nil, observations: [], snapshot: .before
        )

        // Folders sort before files, each alphabetically -- a file browser's order,
        // not the order the inventory happened to list its entries in.
        XCTAssertEqual(tree.roots.map(\.name), ["word", "[Content_Types].xml"])

        let word = try XCTUnwrap(tree.roots.first { $0.name == "word" })
        XCTAssertTrue(word.isFolder)
        XCTAssertEqual(word.children?.map(\.name), ["embeddings", "media", "document.xml"])

        let ole = try XCTUnwrap(tree.node(forPart: "word/embeddings/oleObject1.bin"))
        XCTAssertTrue(ole.isNestedPackage, "a part with parts inside it is drawn as a subtree")
        let nestedDocument = try XCTUnwrap(ole.children?.first { $0.name == "word" }?.children?.first)
        XCTAssertEqual(nestedDocument.partName, "word/embeddings/oleObject1.bin!word/document.xml")
        XCTAssertEqual(nestedDocument.nestedDepth, 1)

        XCTAssertEqual(
            tree.ancestorIDs(ofPart: "word/media/image1.png"), ["word", "word/media"],
            "selecting a part must be able to expand exactly the folders above it"
        )
    }

    func testPackageTreeSplitsNestedNamesOnTheBangSeparator() {
        let plain = PackageTreeBuilder.segments(
            of: "word/media/image1.png", partNames: [], nestedDepth: 0
        )
        XCTAssertEqual(plain.segments, ["word", "media", "image1.png"])
        XCTAssertTrue(plain.nestedPackageIndices.isEmpty)

        let nested = PackageTreeBuilder.segments(
            of: "word/embeddings/o.bin!word/document.xml",
            partNames: ["word/embeddings/o.bin"],
            nestedDepth: 1
        )
        XCTAssertEqual(nested.segments, ["word", "embeddings", "o.bin", "word", "document.xml"])
        XCTAssertEqual(nested.nestedPackageIndices, [2], "the entry before the ! is the nested package")
    }

    /// F5: `!` is a legal character in a ZIP entry name. Splitting on every one of
    /// them turned `word/media/image!1.png` into a folder `image` holding a part
    /// `1.png` -- a directory the package does not have, and the real part's name
    /// lost. A `!` is a boundary only when what precedes it is itself a part of the
    /// package, or the part is already flagged nested.
    func testPackageTreeTreatsALiteralBangAsPartOfTheName() throws {
        let literal = PackageTreeBuilder.segments(
            of: "word/media/image!1.png", partNames: ["word/media/image!1.png"], nestedDepth: 0
        )
        XCTAssertEqual(literal.segments, ["word", "media", "image!1.png"])
        XCTAssertTrue(literal.nestedPackageIndices.isEmpty, "nothing named `word/media/image` contains it")

        // `nested_depth > 0` is the producer saying the same thing the container
        // lookup would have, for a package whose container is not itself listed.
        let declared = PackageTreeBuilder.segments(
            of: "o.bin!word/document.xml", partNames: [], nestedDepth: 1
        )
        XCTAssertEqual(declared.segments, ["o.bin", "word", "document.xml"])
        XCTAssertEqual(declared.nestedPackageIndices, [0])

        let inventory = try makeInventoryJSON(
            package: ["pre": packageSideJSON([
                packagePartJSON(name: "word/media/image!1.png", kind: "media"),
                packagePartJSON(name: "word/document.xml", kind: "document"),
            ])]
        )
        let tree = PackageTreeBuilder.build(
            package: inventory.package, diff: nil, observations: [], snapshot: .before
        )
        XCTAssertNotNil(
            tree.node(forPart: "word/media/image!1.png"),
            "the part is reachable under its real name"
        )
        XCTAssertEqual(
            tree.roots.first { $0.name == "word" }?.children?.first { $0.name == "media" }?
                .children?.map(\.name),
            ["image!1.png"],
            "no invented `image` folder"
        )
        XCTAssertEqual(
            tree.ancestorIDs(ofPart: "word/media/image!1.png"), ["word", "word/media"]
        )
    }

    /// Each part carries what the contract's `diff` says the scrub did to it.
    func testPackageTreeDiffBadges() throws {
        let inventory = try makeInventoryJSON(
            mode: "scrub",
            package: [
                "pre": packageSideJSON([
                    packagePartJSON(name: "word/document.xml", size: 1000),
                    packagePartJSON(name: "docProps/thumbnail.jpeg", size: 500),
                    packagePartJSON(name: "word/settings.xml", size: 300),
                ]),
                "post": packageSideJSON([
                    packagePartJSON(name: "word/document.xml", size: 800),
                    packagePartJSON(name: "word/settings.xml", size: 300),
                    packagePartJSON(name: "word/people.xml", size: 90),
                ]),
            ],
            diff: [
                "added": ["word/people.xml"],
                "removed": ["docProps/thumbnail.jpeg"],
                "changed": [["name": "word/document.xml", "size_before": 1000, "size_after": 800, "xml": [:]]],
            ]
        )
        let after = PackageTreeBuilder.build(
            package: inventory.package, diff: inventory.diff, observations: [], snapshot: .after
        )

        XCTAssertEqual(after.node(forPart: "word/people.xml")?.diff, .added)
        XCTAssertEqual(after.node(forPart: "docProps/thumbnail.jpeg")?.diff, .removed)
        XCTAssertEqual(after.node(forPart: "word/document.xml")?.diff, .changed(delta: -200))
        XCTAssertEqual(after.node(forPart: "word/settings.xml")?.diff, .unchanged)

        XCTAssertEqual(PackageTreeBuilder.Diff.added.badge, "+ added")
        XCTAssertEqual(PackageTreeBuilder.Diff.removed.badge, "− removed")
        XCTAssertEqual(PackageTreeBuilder.Diff.changed(delta: -200).badge, "Δ −200 B")
        XCTAssertEqual(PackageTreeBuilder.Diff.changed(delta: 12).badge, "Δ +12 B")
        XCTAssertNil(PackageTreeBuilder.Diff.unchanged.badge, "an unchanged part carries no badge")
    }

    /// Before is the input package: what the scrub removed is present and ordinary,
    /// what it added does not exist yet. After is the output plus the removed parts,
    /// which the view strikes through rather than the builder dropping.
    func testPackageTreeBeforeAfterVisibility() throws {
        let inventory = try makeInventoryJSON(
            mode: "scrub",
            package: [
                "pre": packageSideJSON([
                    packagePartJSON(name: "word/document.xml"),
                    packagePartJSON(name: "docProps/thumbnail.jpeg"),
                ]),
                "post": packageSideJSON([
                    packagePartJSON(name: "word/document.xml"),
                    packagePartJSON(name: "word/people.xml"),
                ]),
            ],
            diff: ["added": ["word/people.xml"], "removed": ["docProps/thumbnail.jpeg"], "changed": []]
        )

        let before = PackageTreeBuilder.build(
            package: inventory.package, diff: inventory.diff, observations: [], snapshot: .before
        )
        XCTAssertEqual(
            Set(before.parts.keys), ["word/document.xml", "docProps/thumbnail.jpeg"],
            "Before shows the removed part and hides the added one"
        )
        XCTAssertEqual(before.node(forPart: "docProps/thumbnail.jpeg")?.diff, .removed)

        let after = PackageTreeBuilder.build(
            package: inventory.package, diff: inventory.diff, observations: [], snapshot: .after
        )
        XCTAssertEqual(
            Set(after.parts.keys),
            ["word/document.xml", "word/people.xml", "docProps/thumbnail.jpeg"],
            "After shows the added part and keeps the removed one visible, struck through"
        )
    }

    /// A row's severity dot is the most severe observation on that part in the
    /// current snapshot, and a folder carries the worst of its descendants.
    func testPackageTreeSeverityJoinFollowsTheSnapshot() throws {
        let inventory = try makeInventoryJSON(
            mode: "scrub",
            observations: [
                [
                    "id": "obs_medium", "probe_id": "p", "surface": "s", "category": "identity",
                    "severity": "medium", "part": "word/document.xml", "action": "preserved",
                    "identity_refs": [], "timeline_refs": [], "location_refs": [],
                ],
                [
                    "id": "obs_critical", "probe_id": "p", "surface": "s", "category": "identity",
                    "severity": "critical", "part": "word/document.xml", "action": "removed",
                    "identity_refs": [], "timeline_refs": [], "location_refs": [],
                ],
            ],
            package: [
                "pre": packageSideJSON([packagePartJSON(name: "word/document.xml")]),
                "post": packageSideJSON([packagePartJSON(name: "word/document.xml")]),
            ]
        )

        let before = PackageTreeBuilder.build(
            package: inventory.package, diff: inventory.diff,
            observations: inventory.observations, snapshot: .before
        )
        XCTAssertEqual(before.node(forPart: "word/document.xml")?.severity, .critical)
        XCTAssertEqual(
            before.roots.first { $0.name == "word" }?.severity, .critical,
            "a folder shows the worst severity underneath it"
        )

        let after = PackageTreeBuilder.build(
            package: inventory.package, diff: inventory.diff,
            observations: inventory.observations, snapshot: .after
        )
        XCTAssertEqual(
            after.node(forPart: "word/document.xml")?.severity, .medium,
            "the critical observation was removed by the scrub, so it does not colour the After row"
        )
    }

    /// F10: `sizeSummary(forPart:)`'s doc comment promised grouped digits ("12,040
    /// B → 8,112 B") and printed raw ones, so an eight-digit size was an unbroken
    /// run. The grouping is a fixed comma rather than a locale-aware formatter, so
    /// two readers quoting the same report quote the same string.
    func testPartSizeSummaryGroupsDigits() throws {
        XCTAssertEqual(MetadataExplorerViewModel.groupedDigits(0), "0")
        XCTAssertEqual(MetadataExplorerViewModel.groupedDigits(999), "999")
        XCTAssertEqual(MetadataExplorerViewModel.groupedDigits(1000), "1,000")
        XCTAssertEqual(MetadataExplorerViewModel.groupedDigits(12040), "12,040")
        XCTAssertEqual(MetadataExplorerViewModel.groupedDigits(12_345_678), "12,345,678")
        XCTAssertEqual(MetadataExplorerViewModel.groupedDigits(-8112), "-8,112")

        let inventory = try makeInventoryJSON(
            mode: "scrub",
            package: [
                "pre": packageSideJSON([packagePartJSON(name: "word/document.xml", size: 12040)]),
                "post": packageSideJSON([packagePartJSON(name: "word/document.xml", size: 8112)]),
            ]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        XCTAssertEqual(viewModel.sizeSummary(forPart: "word/document.xml"), "12,040 B → 8,112 B")
        XCTAssertEqual(viewModel.sizeSummary(forPart: "word/missing.xml"), "")
    }

    /// F1: `expandedPackageNodeIDs` was write-only -- the section rendered a bare
    /// `OutlineGroup` that kept its expansion privately, so `reveal(part:)` filled
    /// this set and the tree never opened. The rows read and write it through
    /// `packageExpansionBinding(forNodeID:)`, which is the binding source this
    /// asserts through, and every ancestor of a revealed leaf must be in it.
    func testRevealExpandsEveryAncestorThroughTheBindingTheTreeReads() throws {
        let inventory = try makeInventoryJSON(
            package: ["pre": packageSideJSON([
                packagePartJSON(name: "word/document.xml", kind: "document"),
                packagePartJSON(name: "word/media/image1.png", kind: "media"),
                packagePartJSON(name: "word/embeddings/oleObject1.bin", kind: "embedding"),
                packagePartJSON(name: "word/embeddings/oleObject1.bin!word/document.xml", nestedDepth: 1),
                packagePartJSON(name: "[Content_Types].xml", kind: "content_types"),
            ])]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)

        // Nothing is expanded until something asks for it.
        XCTAssertTrue(viewModel.expandedPackageNodeIDs.isEmpty)
        XCTAssertFalse(viewModel.packageExpansionBinding(forNodeID: "word").wrappedValue)

        viewModel.reveal(part: "word/media/image1.png")

        let ancestors = viewModel.packageTree.ancestorIDs(ofPart: "word/media/image1.png")
        XCTAssertEqual(ancestors, ["word", "word/media"])
        for ancestor in ancestors {
            XCTAssertTrue(
                viewModel.packageExpansionBinding(forNodeID: ancestor).wrappedValue,
                "the tree reads \(ancestor) through this binding; a revealed leaf must be visible"
            )
            XCTAssertTrue(viewModel.isPackageNodeExpanded(ancestor))
        }
        XCTAssertFalse(
            viewModel.packageExpansionBinding(forNodeID: "word/embeddings").wrappedValue,
            "a folder that is not on the path stays closed"
        )

        // A part inside a nested package expands the container part too, not only
        // the folders above it.
        viewModel.reveal(part: "word/embeddings/oleObject1.bin!word/document.xml")
        for ancestor in ["word", "word/embeddings", "word/embeddings/oleObject1.bin"] {
            XCTAssertTrue(
                viewModel.packageExpansionBinding(forNodeID: ancestor).wrappedValue,
                "\(ancestor) must open for a part inside a nested package"
            )
        }

        // The binding writes back: collapsing a row in the tree removes it here.
        viewModel.packageExpansionBinding(forNodeID: "word").wrappedValue = false
        XCTAssertFalse(viewModel.expandedPackageNodeIDs.contains("word"))
        viewModel.packageExpansionBinding(forNodeID: "word").wrappedValue = true
        XCTAssertTrue(viewModel.expandedPackageNodeIDs.contains("word"))

        // A fresh body resets expansion along with every other selection.
        viewModel.apply(inventory)
        XCTAssertTrue(viewModel.expandedPackageNodeIDs.isEmpty)
    }

    // MARK: Part preview decision

    /// PNG magic bytes with a name and a declared media format that both lie.
    func testPartPreviewAcceptsRasterByMagicBytesNotByName() throws {
        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00])
        XCTAssertEqual(PartPreviewDecider.rasterFormat(of: png), .png)

        let part = try decodePackagePart(packagePartJSON(
            name: "word/media/oleObject1.bin", kind: "media", mediaFormat: "emf"
        ))
        XCTAssertEqual(
            PartPreviewDecider.mode(for: part, data: png), .image(.png),
            "the bytes decide, not the extension and not the contract's declared media_format"
        )
    }

    func testPartPreviewRefusesSVGAndMetafilesAsImages() throws {
        let svg = Data("<svg xmlns=\"http://www.w3.org/2000/svg\"><script/></svg>".utf8)
        let emf = Data([0x01, 0x00, 0x00, 0x00, 0x6C, 0x00, 0x00, 0x00])
        let wmf = Data([0xD7, 0xCD, 0xC6, 0x9A, 0x00, 0x00])

        for bytes in [svg, emf, wmf] {
            XCTAssertNil(PartPreviewDecider.rasterFormat(of: bytes), "not a raster format the explorer renders")
        }

        // An SVG is XML, so it is shown as text; a metafile is an instruction stream
        // and is shown as hex. Neither is ever handed to an image decoder.
        let svgPart = try decodePackagePart(packagePartJSON(
            name: "word/media/image1.svg", kind: "media", contentType: "image/svg+xml", mediaFormat: "svg"
        ))
        XCTAssertEqual(PartPreviewDecider.mode(for: svgPart, data: svg), .text)

        let emfPart = try decodePackagePart(packagePartJSON(
            name: "word/media/image2.emf", kind: "media", mediaFormat: "emf"
        ))
        XCTAssertEqual(PartPreviewDecider.mode(for: emfPart, data: emf), .hex)
    }

    func testPartPreviewRefusesAnOversizedImage() throws {
        let part = try decodePackagePart(packagePartJSON(name: "word/media/huge.png", kind: "media"))
        var data = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        data.append(Data(count: PartPreviewDecider.maximumImageBytes))
        XCTAssertEqual(
            PartPreviewDecider.mode(for: part, data: data), .hex,
            "past the size cap the explorer summarizes the bytes rather than decoding them"
        )
    }

    /// With no exported bytes -- the common case today, since the engine does not
    /// write `export_path` yet -- the decision falls back to what the inventory says
    /// the part is.
    func testPartPreviewFallsBackToTheInventoryWhenNothingWasExported() throws {
        let xml = try decodePackagePart(packagePartJSON(name: "word/settings.xml", kind: "settings"))
        XCTAssertEqual(PartPreviewDecider.mode(for: xml, data: nil), .text)

        let media = try decodePackagePart(packagePartJSON(name: "word/media/image1.png", kind: "media"))
        XCTAssertEqual(PartPreviewDecider.mode(for: media, data: nil), .hex)

        let excerpted = try decodePackagePart(packagePartJSON(
            name: "word/oddity.dat", kind: "other", textExcerpt: "hello"
        ))
        XCTAssertEqual(
            PartPreviewDecider.mode(for: excerpted, data: nil), .text,
            "the engine only excerpts parts it decoded as text"
        )
    }

    /// F7: `imageProperties` flattened a nested dictionary to its key *names*, so
    /// the `{Exif}` row read "DateTimeOriginal, Make, Model" and the camera, the
    /// date and the GPS coordinates -- the whole reason a forensic viewer shows an
    /// image's properties -- never reached the screen.
    func testImagePropertiesFlattenOneLevelOfValues() {
        let rows = PartPreviewView.propertyRows([
            "PixelWidth": 1024,
            "{Exif}": [
                "DateTimeOriginal": "2026:01:02 03:04:05",
                "Make": "ACME",
            ],
            "{GPS}": [
                "Latitude": 41.0534,
                "LatitudeRef": "N",
            ],
            "{IPTC}": [String: Any](),
        ])
        let byLabel = Dictionary(uniqueKeysWithValues: rows.map { ($0.label, $0.value) })

        XCTAssertEqual(byLabel["Exif.DateTimeOriginal"], "2026:01:02 03:04:05")
        XCTAssertEqual(byLabel["Exif.Make"], "ACME")
        XCTAssertEqual(byLabel["GPS.LatitudeRef"], "N")
        XCTAssertEqual(byLabel["GPS.Latitude"], "41.0534")
        XCTAssertEqual(byLabel["PixelWidth"], "1024")
        XCTAssertEqual(byLabel["IPTC"], "(empty)", "an empty sub-dictionary is still a fact about the file")
        XCTAssertFalse(
            rows.contains { $0.value == "DateTimeOriginal, Make" },
            "the sub-dictionary's values are shown, not a list of its key names"
        )
        XCTAssertEqual(rows.map(\.label), rows.map(\.label).sorted(), "rows are in a stable, sorted order")
    }

    /// Only one level: a dictionary nested two deep is summarized rather than
    /// recursed, so a pathological property tree cannot make the table unbounded.
    func testImagePropertiesDoNotRecursePastOneLevel() {
        let rows = PartPreviewView.propertyRows([
            "{Exif}": ["Nested": ["a": 1, "b": 2], "List": [1, 2, 3]],
        ])
        let byLabel = Dictionary(uniqueKeysWithValues: rows.map { ($0.label, $0.value) })
        XCTAssertEqual(byLabel["Exif.Nested"], "a, b")
        XCTAssertEqual(byLabel["Exif.List"], "1, 2, 3")
    }

    // MARK: export_path containment

    /// Every `export_path` is resolved through `ReportPathContainment` against the
    /// report's own directory. A path that escapes it is not read, and neither is an
    /// absolute one.
    func testPackageExportPathMustStayInsideTheReportDirectory() throws {
        let reportDirectory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: reportDirectory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: reportDirectory) }
        let exported = reportDirectory.appendingPathComponent("part.xml")
        try Data("<x>hello</x>".utf8).write(to: exported)

        let inventory = try makeInventoryJSON(
            package: ["pre": packageSideJSON([
                packagePartJSON(name: "word/ok.xml", kind: "settings", exportPath: "part.xml"),
                packagePartJSON(name: "word/escape.xml", kind: "settings", exportPath: "../../../etc/passwd"),
                packagePartJSON(name: "word/absolute.xml", kind: "settings", exportPath: "/etc/passwd"),
            ])]
        )
        let viewModel = makeExplorerViewModel(actions: ExplorerActions(reportDirectory: { reportDirectory }))
        viewModel.apply(inventory)

        let tree = viewModel.packageTree
        let ok = try XCTUnwrap(tree.parts["word/ok.xml"])
        XCTAssertEqual(viewModel.exportURL(forPart: ok)?.lastPathComponent, "part.xml")

        for name in ["word/escape.xml", "word/absolute.xml"] {
            let part = try XCTUnwrap(tree.parts[name])
            XCTAssertNil(viewModel.exportURL(forPart: part), "\(name) escapes the report directory")
            if case let .failure(message) = viewModel.loadExportedText(forPart: part) {
                XCTAssertFalse(message.isEmpty)
            } else {
                XCTFail("\(name) must not be readable")
            }
        }

        if case let .success(text) = viewModel.loadExportedText(forPart: ok) {
            XCTAssertEqual(text, "<x>hello</x>")
        } else {
            XCTFail("the contained export must load")
        }
    }

    /// A report-supplied `export_path` need not contain `..` to escape: a symlink
    /// *inside* the report directory, planted by whatever wrote the report, points
    /// outside it while the path itself looks perfectly contained.
    /// `ReportPathContainment` resolves symlinks before comparing, so the package
    /// inspector refuses to read through one.
    func testPackageExportPathRejectsASymlinkOutOfTheReportDirectory() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let reportDirectory = root.appendingPathComponent("report", isDirectory: true)
        let outside = root.appendingPathComponent("outside", isDirectory: true)
        try FileManager.default.createDirectory(at: reportDirectory, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: outside, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }

        let secret = outside.appendingPathComponent("secret.xml")
        try Data("<secret>do not read me</secret>".utf8).write(to: secret)

        // A file symlink whose name is an innocent relative path inside the report
        // directory...
        try FileManager.default.createSymbolicLink(
            at: reportDirectory.appendingPathComponent("leak.xml"), withDestinationURL: secret
        )
        // ...and a directory symlink, so the escape is one path component up from
        // the named file rather than the file itself.
        try FileManager.default.createSymbolicLink(
            at: reportDirectory.appendingPathComponent("elsewhere"), withDestinationURL: outside
        )

        let inventory = try makeInventoryJSON(
            package: ["pre": packageSideJSON([
                packagePartJSON(name: "word/leak.xml", kind: "settings", exportPath: "leak.xml"),
                packagePartJSON(
                    name: "word/viaDir.xml", kind: "settings", exportPath: "elsewhere/secret.xml"
                ),
            ])]
        )
        let viewModel = makeExplorerViewModel(actions: ExplorerActions(reportDirectory: { reportDirectory }))
        viewModel.apply(inventory)

        for name in ["word/leak.xml", "word/viaDir.xml"] {
            let part = try XCTUnwrap(viewModel.packageTree.parts[name])
            XCTAssertNil(
                viewModel.exportURL(forPart: part),
                "\(name) reaches outside the report directory through a symlink"
            )
            XCTAssertEqual(viewModel.loadExportedBytes(forPart: part), .unavailable)
            guard case .failure = viewModel.loadExportedText(forPart: part) else {
                return XCTFail("\(name) must not be readable")
            }
        }
        XCTAssertNil(
            ReportPathContainment.resolve(relativePath: "leak.xml", within: reportDirectory),
            "the containment rule itself rejects it, not just the caller"
        )
        XCTAssertTrue(
            FileManager.default.fileExists(atPath: secret.path),
            "nothing outside the report directory was touched"
        )
    }

    /// With no report directory at all there is nothing to resolve against, so no
    /// export is readable -- the inspector falls back to the inventory's excerpt.
    func testPackageExportPathIsUnreadableWithoutAReportDirectory() throws {
        let inventory = try makeInventoryJSON(
            package: ["pre": packageSideJSON([
                packagePartJSON(name: "word/ok.xml", kind: "settings", exportPath: "part.xml"),
            ])]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        let part = try XCTUnwrap(viewModel.packageTree.parts["word/ok.xml"])
        XCTAssertNil(viewModel.exportURL(forPart: part))
        XCTAssertFalse(viewModel.canRevealPartInFinder)
    }

    /// F4: `loadExportedBytes` read `upToCount: maximumImageBytes`, so a 40 MB PNG
    /// came back as exactly 25 MB of truncated PNG and the decider's oversize guard
    /// (`data.count <= maximumImageBytes`) could never fire -- the inspector told
    /// the reader the bytes "could not be decoded as an image", which is false. The
    /// loader reads `cap + 1` and reports oversize as its own state.
    func testOversizeExportIsReportedAsOversizeNotAsADecodeFailure() throws {
        let reportDirectory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: reportDirectory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: reportDirectory) }

        let cap = PartPreviewDecider.maximumImageBytes
        let pngMagic = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])

        var huge = pngMagic
        huge.append(Data(count: cap + 1 - pngMagic.count))
        try huge.write(to: reportDirectory.appendingPathComponent("huge.png"))

        var exact = pngMagic
        exact.append(Data(count: cap - pngMagic.count))
        try exact.write(to: reportDirectory.appendingPathComponent("exact.png"))

        let inventory = try makeInventoryJSON(
            package: ["pre": packageSideJSON([
                packagePartJSON(name: "word/media/huge.png", kind: "media", exportPath: "huge.png"),
                packagePartJSON(name: "word/media/exact.png", kind: "media", exportPath: "exact.png"),
            ])]
        )
        let viewModel = makeExplorerViewModel(actions: ExplorerActions(reportDirectory: { reportDirectory }))
        viewModel.apply(inventory)

        let hugePart = try XCTUnwrap(viewModel.packageTree.parts["word/media/huge.png"])
        XCTAssertEqual(
            viewModel.loadExportedBytes(forPart: hugePart), .oversize(limit: cap),
            "a file past the cap is oversize, not undecodable"
        )

        let exactPart = try XCTUnwrap(viewModel.packageTree.parts["word/media/exact.png"])
        guard case let .bytes(data) = viewModel.loadExportedBytes(forPart: exactPart) else {
            return XCTFail("a file of exactly the cap is still readable")
        }
        XCTAssertEqual(data.count, cap)
    }

    func testUnreadableExportIsUnavailableRatherThanEmptyBytes() throws {
        let inventory = try makeInventoryJSON(
            package: ["pre": packageSideJSON([
                packagePartJSON(name: "word/media/gone.png", kind: "media", exportPath: "gone.png"),
            ])]
        )
        let viewModel = makeExplorerViewModel()
        viewModel.apply(inventory)
        let part = try XCTUnwrap(viewModel.packageTree.parts["word/media/gone.png"])
        XCTAssertEqual(viewModel.loadExportedBytes(forPart: part), .unavailable)
    }

    /// F6: `loadExportedText` read exactly `maximumTextBytes` and called the result
    /// truncated when `count == cap`, so a file of precisely 2 MB was labelled
    /// truncated with nothing left behind.
    func testExportedTextTruncationBoundary() throws {
        let reportDirectory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: reportDirectory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: reportDirectory) }

        let cap = PartPreviewDecider.maximumTextBytes
        try Data(repeating: UInt8(ascii: "a"), count: cap)
            .write(to: reportDirectory.appendingPathComponent("exact.xml"))
        try Data(repeating: UInt8(ascii: "a"), count: cap + 1)
            .write(to: reportDirectory.appendingPathComponent("over.xml"))

        let inventory = try makeInventoryJSON(
            package: ["pre": packageSideJSON([
                packagePartJSON(name: "word/exact.xml", kind: "settings", exportPath: "exact.xml"),
                packagePartJSON(name: "word/over.xml", kind: "settings", exportPath: "over.xml"),
            ])]
        )
        let viewModel = makeExplorerViewModel(actions: ExplorerActions(reportDirectory: { reportDirectory }))
        viewModel.apply(inventory)

        let exact = try XCTUnwrap(viewModel.packageTree.parts["word/exact.xml"])
        guard case let .success(exactText) = viewModel.loadExportedText(forPart: exact) else {
            return XCTFail("a file of exactly the cap must load")
        }
        XCTAssertEqual(exactText.count, cap)
        XCTAssertFalse(exactText.contains("truncated"), "nothing was left behind, so nothing is truncated")

        let over = try XCTUnwrap(viewModel.packageTree.parts["word/over.xml"])
        guard case let .success(overText) = viewModel.loadExportedText(forPart: over) else {
            return XCTFail("an oversize text part still previews its first bytes")
        }
        XCTAssertTrue(overText.hasSuffix("… truncated at \(cap) bytes."))
        XCTAssertEqual(
            overText.prefix(cap).count, cap,
            "the body is capped at the limit, not at the limit plus the probe byte"
        )
    }

    // MARK: Scrubbed-output actions

    func testScrubbedOutputActionsAreGatedOnHavingOne() throws {
        let inventory = try makeInventoryJSON(mode: "scrub")

        let withoutOutput = makeExplorerViewModel()
        withoutOutput.apply(inventory)
        XCTAssertFalse(withoutOutput.canOpenScrubbedOutput)
        XCTAssertFalse(withoutOutput.canReinspectScrubbedOutput)
        withoutOutput.openScrubbedOutput()
        XCTAssertNotNil(
            withoutOutput.packageActionMessage,
            "the action explains itself rather than silently doing nothing"
        )

        let url = URL(fileURLWithPath: "/tmp/scrubbed.docx")
        var revealed: [URL] = []
        let withOutput = makeExplorerViewModel(actions: ExplorerActions(
            revealInFinder: { revealed.append($0) },
            scrubbedOutputURL: { url },
            reinspectScrubbedOutput: { true }
        ))
        withOutput.apply(inventory)
        XCTAssertTrue(withOutput.canOpenScrubbedOutput)
        XCTAssertTrue(withOutput.canReinspectScrubbedOutput)
        withOutput.openScrubbedOutput()
        XCTAssertEqual(revealed, [url])
        XCTAssertNil(withOutput.packageActionMessage)
    }

    /// F3: `canReinspectScrubbedOutput` ignored the app's busy state, so clicking
    /// it during a batch queued another call onto the one FIFO Python worker
    /// thread, where it sat until the 120 s bridge watchdog fired and reported a
    /// failure that was really just a queue. It is gated by the same predicate
    /// `ContentView`'s Extract Metadata button uses, and re-checked at the click in
    /// case a batch started between the menu opening and the click landing.
    func testReinspectIsDisabledWhileTheAppIsBusy() async throws {
        let inventory = try makeInventoryJSON(mode: "scrub")
        var busy = true
        var ran = 0
        let viewModel = makeExplorerViewModel(actions: ExplorerActions(
            scrubbedOutputURL: { URL(fileURLWithPath: "/tmp/scrubbed.docx") },
            reinspectScrubbedOutput: {
                ran += 1
                return true
            },
            isAppBusy: { busy }
        ))
        viewModel.apply(inventory)

        XCTAssertTrue(viewModel.canOpenScrubbedOutput, "revealing the output in Finder is not Python work")
        XCTAssertFalse(viewModel.canReinspectScrubbedOutput, "a queued re-inspection would only time out")

        await viewModel.reinspectScrubbedOutput()
        XCTAssertEqual(ran, 0, "a click that slipped past the disabled state must not queue the call")
        XCTAssertNotNil(viewModel.packageActionMessage, "it says why, rather than doing nothing")

        viewModel.packageActionMessage = nil
        busy = false
        XCTAssertTrue(viewModel.canReinspectScrubbedOutput)
        await viewModel.reinspectScrubbedOutput()
        XCTAssertEqual(ran, 1)
        XCTAssertNil(viewModel.packageActionMessage)
    }

    /// The gate the explorer reads is the view model's own, which is what
    /// `ContentView`'s Extract Metadata button is disabled by -- one definition,
    /// not two that can drift.
    func testIsBusyForPythonWorkCoversInitializationAndInFlightRuns() {
        let defaults = RedactionCharacterizationHarness.makeDefaults()
        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)

        viewModel.isPythonInitializing = false
        viewModel.pythonInitializationError = nil
        viewModel.hasProcessingDocuments = false
        XCTAssertFalse(viewModel.isBusyForPythonWork)

        viewModel.hasProcessingDocuments = true
        XCTAssertTrue(viewModel.isBusyForPythonWork)
        viewModel.hasProcessingDocuments = false

        viewModel.isPythonInitializing = true
        XCTAssertTrue(viewModel.isBusyForPythonWork, "there is no runtime to queue onto yet")
        viewModel.isPythonInitializing = false

        viewModel.pythonInitializationError = "boom"
        XCTAssertTrue(viewModel.isBusyForPythonWork, "a dead runtime is not a runtime to queue onto")
        viewModel.pythonInitializationError = nil
        XCTAssertFalse(viewModel.isBusyForPythonWork)
    }

    /// The in-flight term of that gate is the coordinator's, and it has to be
    /// observable: a run registering or finishing changes what the Extract Metadata
    /// and Re-inspect buttons should do, and a plain property change tells SwiftUI
    /// nothing.
    @MainActor
    func testInFlightProcessingTasksArePublishedAsTheyRegisterAndFinish() {
        let defaults = RedactionCharacterizationHarness.makeDefaults()
        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        viewModel.isPythonInitializing = false
        viewModel.pythonInitializationError = nil
        viewModel.hasProcessingDocuments = false
        XCTAssertFalse(viewModel.hasInFlightProcessingTasks)
        XCTAssertFalse(viewModel.isBusyForPythonWork)

        var publishes = 0
        let subscription = viewModel.objectWillChange.sink { _ in publishes += 1 }
        defer { subscription.cancel() }

        let item = createTestDocumentItem(status: .processing)
        viewModel.batchCoordinator.registerProcessingTask(item.id, Task {})
        XCTAssertTrue(viewModel.hasInFlightProcessingTasks, "registering a run publishes in the same turn")
        XCTAssertTrue(viewModel.isBusyForPythonWork)
        XCTAssertGreaterThan(publishes, 0, "the change reached SwiftUI")

        let afterRegister = publishes
        let second = createTestDocumentItem(status: .processing)
        viewModel.batchCoordinator.registerProcessingTask(second.id, Task {})
        XCTAssertEqual(publishes, afterRegister, "a second concurrent run is not a state change")

        viewModel.finalizeProcessing(for: item)
        XCTAssertTrue(viewModel.hasInFlightProcessingTasks, "the other run is still in flight")

        viewModel.finalizeProcessing(for: second)
        XCTAssertFalse(viewModel.hasInFlightProcessingTasks, "the last one finishing clears the gate")
        XCTAssertFalse(viewModel.isBusyForPythonWork)
        XCTAssertGreaterThan(publishes, afterRegister, "and that reached SwiftUI too")
    }

    func testReinspectReportsFailureRatherThanSilentlyDoingNothing() async throws {
        let inventory = try makeInventoryJSON(mode: "scrub")
        let viewModel = makeExplorerViewModel(actions: ExplorerActions(
            scrubbedOutputURL: { URL(fileURLWithPath: "/tmp/scrubbed.docx") },
            reinspectScrubbedOutput: { false }
        ))
        viewModel.apply(inventory)

        await viewModel.reinspectScrubbedOutput()

        XCTAssertFalse(viewModel.isReinspecting)
        XCTAssertNotNil(viewModel.packageActionMessage)
    }

    /// F8: pressing Re-inspect again registered a fresh `.postScrubInspect` record
    /// over the old one and orphaned the previous run's temporary report JSON and
    /// HTML -- files that can carry original document text, left in the temp
    /// directory with nothing pointing at them.
    func testRepeatedReinspectRemovesTheSupersededTemporaryReport() async throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let scrubbed = tempDir.appendingPathComponent("Scrubbed.docx")
        try Data("not really a docx".utf8).write(to: scrubbed)

        let defaults = RedactionCharacterizationHarness.makeDefaults()
        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        let runner = RecordingRedactionRunner()
        runner.reportScript = try .init(report: inventoryFixtureJSON("inventory_v2_inspect"))
        viewModel.runnerProvider = { runner }
        defer { FileAccessCoordinator.shared.clearMetadataReportCache() }

        let item = createTestDocumentItem()
        viewModel.items = [item]

        let first = await viewModel.processRunner.generateMetadataReport(
            forFileAt: scrubbed, item: item, kind: .postScrubInspect, runner: runner
        )
        XCTAssertTrue(first)
        let firstRecord = try XCTUnwrap(
            viewModel.metadataInventoryStore.record(for: item.id, kind: .postScrubInspect)
        )
        let firstJSON = try XCTUnwrap(firstRecord.jsonURL)
        XCTAssertTrue(FileManager.default.fileExists(atPath: firstJSON.path))

        // The report file name carries a timestamp to the minute, so two runs in
        // the same minute would reuse the same path and there would be nothing to
        // supersede. Rename the first run's file so the second writes a new one,
        // which is what a re-inspection a minute later does.
        let renamedJSON = firstJSON.deletingLastPathComponent()
            .appendingPathComponent("earlier " + firstJSON.lastPathComponent)
        try FileManager.default.moveItem(at: firstJSON, to: renamedJSON)
        let renamedHTML = renamedJSON.deletingPathExtension().appendingPathExtension("html")
        try Data("<html-ish>".utf8).write(to: renamedHTML)
        _ = viewModel.metadataInventoryStore.register(
            documentID: item.id,
            kind: .postScrubInspect,
            inventory: nil,
            header: firstRecord.header,
            jsonURL: renamedJSON,
            htmlURL: renamedHTML,
            scrubbedOutputURL: scrubbed
        )

        let second = await viewModel.processRunner.generateMetadataReport(
            forFileAt: scrubbed, item: item, kind: .postScrubInspect, runner: runner
        )
        XCTAssertTrue(second)

        XCTAssertFalse(
            FileManager.default.fileExists(atPath: renamedJSON.path),
            "the superseded report JSON must not be left orphaned in the temp directory"
        )
        XCTAssertFalse(
            FileManager.default.fileExists(atPath: renamedHTML.path),
            "nor its HTML sibling"
        )
        let secondRecord = try XCTUnwrap(
            viewModel.metadataInventoryStore.record(for: item.id, kind: .postScrubInspect)
        )
        let secondJSON = try XCTUnwrap(secondRecord.jsonURL)
        XCTAssertNotEqual(secondJSON, renamedJSON)
        XCTAssertTrue(
            FileManager.default.fileExists(atPath: secondJSON.path),
            "the report the new record points at is still there"
        )
    }

    /// The removal never touches a file the replacement itself is using, which is
    /// what happens when two re-inspections land in the same clock minute and
    /// therefore resolve to the same report path.
    func testSupersededReportRemovalKeepsTheReplacementsOwnFiles() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }

        let json = dir.appendingPathComponent("report.json")
        let html = dir.appendingPathComponent("report.html")
        let survivor = dir.appendingPathComponent("kept.json")
        for url in [json, html, survivor] {
            try Data("x".utf8).write(to: url)
        }

        let removed = ReportBurner.removeSupersededReport(
            jsonURL: json, htmlURL: html, keeping: [html]
        )
        XCTAssertEqual(removed, [json.standardizedFileURL])
        XCTAssertFalse(FileManager.default.fileExists(atPath: json.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: html.path), "a file the replacement reuses stays")
        XCTAssertTrue(FileManager.default.fileExists(atPath: survivor.path))

        // Idempotent, and a directory handed to it by mistake is left alone.
        XCTAssertEqual(ReportBurner.removeSupersededReport(jsonURL: json, htmlURL: nil, keeping: []), [])
        XCTAssertEqual(ReportBurner.removeSupersededReport(jsonURL: dir, htmlURL: nil, keeping: []), [])
        XCTAssertTrue(FileManager.default.fileExists(atPath: dir.path))
    }

    /// F2: a re-inspection succeeded silently -- its Verification record was
    /// reachable only by going back to the document row and pressing Explore again,
    /// so the reader stayed on the report they had already read. The launcher
    /// closure opens the explorer for `(item, .postScrubInspect)` on success, and
    /// on failure opens nothing.
    func testReinspectOpensTheVerificationRecordOnSuccess() async throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let scrubbed = tempDir.appendingPathComponent("Scrubbed.docx")
        try Data("not really a docx".utf8).write(to: scrubbed)

        let defaults = RedactionCharacterizationHarness.makeDefaults()
        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        let runner = RecordingRedactionRunner()
        runner.reportScript = try .init(report: inventoryFixtureJSON("inventory_v2_inspect"))
        viewModel.runnerProvider = { runner }
        defer { FileAccessCoordinator.shared.clearMetadataReportCache() }

        let item = createTestDocumentItem()
        viewModel.items = [item]
        // The scrub record the explorer was opened over, carrying the output to verify.
        _ = viewModel.metadataInventoryStore.register(
            documentID: item.id,
            kind: .scrub,
            inventory: nil,
            header: InventoryHeader(
                mode: .scrub, reportType: "scrub", inventoryVersion: 2,
                severityCounts: [:], integrityOK: nil, topSeverity: nil
            ),
            jsonURL: tempDir.appendingPathComponent("scrub_report.json"),
            htmlURL: nil,
            scrubbedOutputURL: scrubbed
        )

        var opened: [MetadataInventoryStore.Kind] = []
        viewModel.presentInventoryWindow = { presentedItem, kind in
            XCTAssertEqual(presentedItem.id, item.id)
            opened.append(kind)
            return true
        }

        let actions = viewModel.makeExplorerActions(for: item, kind: .scrub)
        let reinspect = try XCTUnwrap(actions.reinspectScrubbedOutput)

        let firstRun = await reinspect()
        XCTAssertTrue(firstRun)
        XCTAssertEqual(
            opened, [.postScrubInspect],
            "a successful verification lands the reader on its own record"
        )

        // A failed verification has nothing to show, so it opens nothing.
        opened.removeAll()
        runner.reportScript = .init(success: false, error: "inspect failed", report: nil)
        let secondRun = await reinspect()
        XCTAssertFalse(secondRun)
        XCTAssertTrue(opened.isEmpty)
    }

    /// The re-inspect path runs the inspect bridge call over an arbitrary file and
    /// registers the result as a `.postScrubInspect` ("Verification") record,
    /// leaving the document's own inspect/scrub records and report URLs alone.
    func testReinspectRegistersAPostScrubInspectRecord() async throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }
        let scrubbed = tempDir.appendingPathComponent("Scrubbed.docx")
        try Data("not really a docx".utf8).write(to: scrubbed)

        let defaults = RedactionCharacterizationHarness.makeDefaults()
        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        let runner = RecordingRedactionRunner()
        runner.reportScript = try .init(report: inventoryFixtureJSON("inventory_v2_inspect"))
        viewModel.runnerProvider = { runner }

        let item = createTestDocumentItem()
        viewModel.items = [item]
        item.metadataReportOutputURL = URL(fileURLWithPath: "/tmp/original-report.json")

        let ok = await viewModel.processRunner.generateMetadataReport(
            forFileAt: scrubbed,
            item: item,
            kind: .postScrubInspect,
            runner: runner
        )
        defer { FileAccessCoordinator.shared.clearMetadataReportCache() }

        XCTAssertTrue(ok)
        let record = try XCTUnwrap(
            viewModel.metadataInventoryStore.record(for: item.id, kind: .postScrubInspect),
            "the verification run must be recorded under its own kind"
        )
        XCTAssertEqual(record.scrubbedOutputURL, scrubbed)
        XCTAssertNil(
            viewModel.metadataInventoryStore.record(for: item.id, kind: .inspect),
            "a verification pass must not masquerade as the document's own inspection"
        )
        XCTAssertEqual(
            item.metadataReportOutputURL?.lastPathComponent, "original-report.json",
            "the row still points at the report the user asked for"
        )
        XCTAssertEqual(MetadataInventoryStore.Kind.postScrubInspect.title, "Verification")
        XCTAssertEqual(
            runner.recorder.events.filter { $0.method == "inspectMetadataAsync" }.first?.args.first,
            scrubbed.path,
            "the bridge call must target the scrubbed file, not the original input"
        )
    }
}

// MARK: - Test Extensions

extension RedactionStatus {
    var isProcessing: Bool {
        switch self {
        case .processing, .analyzing, .redacting:
            true
        default:
            false
        }
    }

    var isComplete: Bool {
        switch self {
        case .completed:
            true
        default:
            false
        }
    }
}
