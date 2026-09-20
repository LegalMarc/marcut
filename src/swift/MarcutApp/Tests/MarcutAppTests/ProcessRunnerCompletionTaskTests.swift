@testable import MarcutApp
import XCTest

/// `ProcessRunner.processDocument` returns the completion `Task` it registered, and
/// callers must await that handle rather than re-reading `BatchCoordinator`'s
/// `processingTasks` dictionary.
///
/// The dictionary is emptied by `stopProcessing()`, so a re-read can return `nil`
/// for a completion task that is still resolving -- which let the batch loop advance
/// into the next document mid-cancellation and made `testStopMidRun` order-dependent.
@MainActor
final class ProcessRunnerCompletionTaskTests: XCTestCase {
    override func setUpWithError() throws {
        try RedactionCharacterizationHarness.skipIfFixturesMissing()
        RedactionCharacterizationHarness.unsetAllowlistedEnv()
    }

    override func tearDownWithError() throws {
        RedactionCharacterizationHarness.unsetAllowlistedEnv()
    }

    func testProcessDocumentReturnsCompletionTaskThatOutlivesStopProcessing() async throws {
        let defaults = RedactionCharacterizationHarness.makeDefaults()

        let tempDir
 = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        let gate = RunGate()
        let runner = RecordingRedactionRunner()
        runner.runEnhancedScript = .init(outcome: .cancelled, gate: gate)
        viewModel.runnerProvider = { runner }
        viewModel.settings.mode = .rules

        let item = DocumentItem(url: URL(fileURLWithPath: RedactionCharacterizationHarness.fixturePath(.validDocx)))
        item.status = .validDocument
        viewModel.items = [item]
        viewModel.updateState()

        let completionTask = await viewModel.processDocument(item, destination: tempDir)
        let task = try XCTUnwrap(
            completionTask,
            "processDocument must hand back the completion task it registered"
        )

        // Empties `processingTasks`: any caller that re-read the dictionary here would
        // get `nil` and stop waiting while `task` is still resolving.
        viewModel.stopProcessing()
        await gate.open()
        await task.value

        XCTAssertFalse(viewModel.hasProcessingDocuments)
    }

    /// The bail-out paths return `nil` rather than a task that never completes: with no
    /// Python runtime there is nothing to register and nothing for a caller to await.
    func testProcessDocumentReturnsNilWhenNoRunnerIsAvailable() async throws {
        let defaults = RedactionCharacterizationHarness.makeDefaults()

        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let viewModel = RedactionCharacterizationHarness.makeViewModel(defaults: defaults)
        viewModel.runnerProvider = { nil }
        viewModel.settings.mode = .rules

        let item = DocumentItem(url: URL(fileURLWithPath: RedactionCharacterizationHarness.fixturePath(.validDocx)))
        item.status = .validDocument
        viewModel.items = [item]
        viewModel.updateState()

        let completionTask = await viewModel.processDocument(item, destination: tempDir)
        XCTAssertNil(completionTask)
        XCTAssertEqual(item.status, .failed)
    }
}
