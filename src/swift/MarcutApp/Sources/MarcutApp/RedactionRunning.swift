import Foundation

/// The seven `PythonKitRunner` members `DocumentRedactionViewModel` actually calls, extracted as
/// a protocol so a recording fake can stand in for the real runner in the golden harness (#100)
/// without constructing `PythonKitRunner` itself -- its `init(logger:)`
/// (`PythonKitBridge.swift`) starts a worker thread and the embedded interpreter, so it can be
/// neither constructed nor subclassed in tests. A protocol is the only fake path.
///
/// Signatures and tuple labels are copied verbatim from `PythonKitBridge.swift`. Protocol
/// requirements cannot carry default parameter values (Swift rejects them at the declaration
/// site); every `DocumentRedactionViewModel` call site already passes every argument explicitly,
/// so nothing is lost by omitting them here.
///
/// See `docs/design/view_controller_decomposition.md` SS2.1 (extracted collaborators take what
/// they need as parameters/closures) and issue #98.
protocol RedactionRunning: AnyObject {
    func runEnhancedOllamaWithProgress(
        inputPath: String,
        outputPath: String,
        reportPath: String,
        model: String,
        debug: Bool,
        mode: String,
        llmSkipConfidence: Double,
        llmConcurrency: Int,
        chunkTokens: Int,
        overlap: Int,
        temperature: Double,
        seed: Int,
        processingStepTimeout: TimeInterval?,
        cancellationChecker: @escaping () -> Bool
    ) -> (stream: AsyncStream<PythonRunnerProgressUpdate>, result: Task<PythonRunOutcome, Never>)

    /// `includeInventoryV2Flags` (N1): `true` for the metadata-scrub-only entry point, `false`
    /// for the share ("final redacted copy") entry point that reuses this same call -- see
    /// `PythonKitRunner.scrubMetadataOnlyAsync`'s doc comment.
    func scrubMetadataOnlyAsync(
        inputPath: String,
        outputPath: String,
        includeInventoryV2Flags: Bool
    ) async throws -> MetadataInventoryBridgeResult

    func inspectMetadataAsync(
        inputPath: String,
        reportPath: String
    ) async throws -> MetadataInventoryBridgeResult

    func generateScrubHTML(from jsonPath: String) async -> String?

    /// Coverage gap E: after a metadata batch, compare the correlation ids of the
    /// reports the batch wrote and write a `lineage` section into each. A fake
    /// gets the no-op default below.
    func applyBatchLineageAsync(reportPaths: [String]) async -> BatchLineageResult

    func clearCancellationRequest()

    func cancelCurrentOperation(source: String)

    func updateRuleFilter(_ rules: Set<RedactionRule>)
}

extension PythonKitRunner: RedactionRunning {}


/// What `pipeline.apply_batch_lineage` reported: the reports it rewrote and the
/// ones it could not read. `success == false` names a write failure.
struct BatchLineageResult: Equatable {
    let success: Bool
    let error: String?
    let batchID: String?
    let rewritten: [String]
    let skipped: [String]

    static let notRun = BatchLineageResult(success: true, error: nil, batchID: nil, rewritten: [], skipped: [])
}

extension RedactionRunning {
    func applyBatchLineageAsync(reportPaths: [String]) async -> BatchLineageResult {
        .notRun
    }
}
