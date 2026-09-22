import Darwin
import Foundation
import Network
import PythonKit

struct PythonRunnerProgressUpdate {
    let phaseIdentifier: String?
    let phaseDisplayName: String?
    let phaseProgress: Double?
    let overallProgress: Double?
    let chunk: Int?
    let total: Int?
    let message: String?

    init(
        phaseIdentifier: String? = nil,
        phaseDisplayName: String? = nil,
        phaseProgress: Double? = nil,
        overallProgress: Double? = nil,
        chunk: Int? = nil,
        total: Int? = nil,
        message: String? = nil
    ) {
        self.phaseIdentifier = phaseIdentifier
        self.phaseDisplayName = phaseDisplayName
        self.phaseProgress = phaseProgress
        self.overallProgress = overallProgress
        self.chunk = chunk
        self.total = total
        self.message = message
    }
}

private extension String {
    func nilIfEmptyOrNone() -> String? {
        let trimmed = trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty || trimmed == "None" {
            return nil
        }
        return trimmed
    }
}

private extension PythonObject {
    func toOptionalString() -> String? {
        let value = String(self)
        return value == "None" ? nil : value
    }

    func toOptionalDouble() -> Double? {
        Double(self)
    }

    func toOptionalInt() -> Int? {
        Int(self)
    }
}

/// Reconstructs the small JSON payload `DocumentModels.swift`'s
/// `ingestProgressPayload` expects for one mass-event `ProgressEvent`
/// (issue #96) -- read directly off the live `PythonObject`'s own
/// attributes, a local/native operation, not a round trip through Python's
/// `json.dumps`. Field sets mirror `progress.py`'s mass-event models
/// exactly (`MassTotalEvent`, `ChunkStartEvent`, `ChunkEndEvent`,
/// `KeepaliveEvent`, `TokenProgressEvent`); `phase_update` and any
/// unrecognized `type` return `nil` since neither ever crosses this
/// channel.
private func massEventJSONString(_ event: PythonObject, type: String) -> String? {
    var dict: [String: Any] = ["type": type]
    switch type {
    case "mass_total":
        guard let value = event.value.toOptionalInt() else { return nil }
        dict["value"] = value
    case "chunk_start":
        guard let size = event.size.toOptionalInt() else { return nil }
        dict["size"] = size
        dict["estimated_time"] = event.estimated_time.toOptionalDouble() ?? 0.0
        if let chunkIndex = event.chunk_index.toOptionalInt(), let totalChunks = event.total_chunks.toOptionalInt() {
            dict["chunk_index"] = chunkIndex
            dict["total_chunks"] = totalChunks
        }
    case "chunk_end":
        guard let size = event.size.toOptionalInt() else { return nil }
        dict["size"] = size
        if let chunkIndex = event.chunk_index.toOptionalInt(), let totalChunks = event.total_chunks.toOptionalInt() {
            dict["chunk_index"] = chunkIndex
            dict["total_chunks"] = totalChunks
        }
    case "keepalive":
        dict["message"] = event.message.toOptionalString() ?? ""
        if let chunk = event.chunk.toOptionalInt(), let total = event.total.toOptionalInt() {
            dict["chunk"] = chunk
            dict["total"] = total
        }
    case "token_progress":
        guard let chunkIndex = event.chunk_index.toOptionalInt(),
              let chars = event.chars.toOptionalInt()
        else {
            return nil
        }
        dict["chunk_index"] = chunkIndex
        dict["chars"] = chars
        if let evalCount = event.eval_count.toOptionalInt() {
            dict["eval_count"] = evalCount
        }
    default:
        return nil
    }
    guard let data = try? JSONSerialization.data(withJSONObject: dict),
          let json = String(data: data, encoding: .utf8)
    else {
        return nil
    }
    return json
}

/// Reads `chunk_index`/`total_chunks` off a `chunk_start`/`chunk_end` mass event, for the
/// `PythonRunnerProgressUpdate.chunk`/`.total` struct fields `ProgressMonitor.extractChunkInfo`
/// reads to refresh `DocumentItem.lastHeartbeat` (issue #96 round-2 fix).
///
/// Only `LlamaCppRedactionPipeline.process_document` populates these two fields on its
/// `ChunkStartEvent`/`ChunkEndEvent` emissions (see `progress.py`'s docstring on
/// `ChunkStartEvent`) -- that backend has no keepalive thread, so a chunk boundary is its only
/// heartbeat signal. Ollama leaves them unset, so this returns `nil` for Ollama's chunk events
/// and their heartbeat keeps coming from `KeepaliveEvent`'s own `chunk`/`total` fields instead
/// (parsed directly out of the JSON `message` by `DocumentModels.swift`'s `ingestProgressPayload`,
/// not through this struct-field path).
///
/// `chunkIndex` is 0-based on the wire (matching `TokenProgressEvent.chunk_index`'s convention);
/// this returns it as a 1-based "current chunk number" (`chunkIndex + 1`) to match the
/// pre-#96 raw 3-tuple's `(i + 1, total_chunks, ...)` numbering that `extractChunkInfo`'s
/// heartbeat/progress-fraction math was originally built against.
private func massEventChunkInfo(_ event: PythonObject, type: String) -> (chunk: Int, total: Int)? {
    guard type == "chunk_start" || type == "chunk_end",
          let chunkIndex = event.chunk_index.toOptionalInt(),
          let totalChunks = event.total_chunks.toOptionalInt(),
          totalChunks > 0
    else {
        return nil
    }
    return (chunkIndex + 1, totalChunks)
}

private typealias PyGILState_STATE = Int32

private let pythonLibHandleLock = NSLock()
private var pythonLibHandle: UnsafeMutableRawPointer?

private func setPythonLibraryHandle(_ path: String) -> String? {
    pythonLibHandleLock.lock()
    defer { pythonLibHandleLock.unlock() }

    if pythonLibHandle != nil {
        return nil
    }

    if let handle = path.withCString({ dlopen($0, RTLD_NOW | RTLD_GLOBAL) }) {
        pythonLibHandle = handle
        return nil
    }

    return String(cString: dlerror())
}

private func resolvePythonSymbol(_ name: String) -> UnsafeMutableRawPointer? {
    pythonLibHandleLock.lock()
    let handle = pythonLibHandle
    pythonLibHandleLock.unlock()

    if let handle, let symbol = dlsym(handle, name) {
        return symbol
    }
    return dlsym(UnsafeMutableRawPointer(bitPattern: -2), name)
}

private enum PythonSymbolState {
    private static let lock = NSLock()
    private static var missingSymbols: Set<String> = []
    private static let requiredSymbols: [String] = [
        "Py_IsInitialized",
        "Py_Initialize",
        "PyGILState_Ensure",
        "PyGILState_Release",
        "PyErr_SetInterrupt",
        "PyErr_CheckSignals",
        "PyErr_Clear",
    ]

    static func registerMissing(_ name: String) {
        lock.lock()
        missingSymbols.insert(name)
        lock.unlock()
    }

    static func validateRequiredSymbols() -> [String] {
        lock.lock()
        missingSymbols.removeAll()
        lock.unlock()

        var missing: [String] = []
        for name in requiredSymbols {
            if resolvePythonSymbol(name) == nil {
                missing.append(name)
            }
        }

        if !missing.isEmpty {
            lock.lock()
            missingSymbols.formUnion(missing)
            lock.unlock()
        }

        return missing
    }

    static func missingList() -> [String] {
        lock.lock()
        let list = missingSymbols.sorted()
        lock.unlock()
        return list
    }
}

private func loadPythonSymbol<T>(
    _ name: String,
    as type: T.Type
) -> T? {
    guard let symbol = resolvePythonSymbol(name) else {
        PythonSymbolState.registerMissing(name)
        return nil
    }
    return unsafeBitCast(symbol, to: type)
}

private func Py_IsInitialized() -> Int32 {
    guard let fn: @convention(c) () -> Int32 = loadPythonSymbol(
        "Py_IsInitialized",
        as: (@convention(c) () -> Int32).self
    ) else {
        return 0
    }
    return fn()
}

private func Py_Initialize() {
    guard let fn: @convention(c) () -> Void = loadPythonSymbol("Py_Initialize", as: (@convention(c) () -> Void).self)
    else {
        return
    }
    fn()
}

private func PyGILState_Ensure() -> PyGILState_STATE? {
    guard let fn: @convention(c) () -> PyGILState_STATE = loadPythonSymbol(
        "PyGILState_Ensure",
        as: (@convention(c) () -> PyGILState_STATE).self
    ) else {
        return nil
    }
    return fn()
}

private func PyGILState_Release(_ state: PyGILState_STATE) {
    guard let fn: @convention(c) (PyGILState_STATE) -> Void = loadPythonSymbol(
        "PyGILState_Release",
        as: (@convention(c) (PyGILState_STATE) -> Void).self
    ) else {
        return
    }
    fn(state)
}

private func PyErr_SetInterrupt() {
    guard let fn: @convention(c) () -> Void = loadPythonSymbol(
        "PyErr_SetInterrupt",
        as: (@convention(c) () -> Void).self
    ) else {
        return
    }
    fn()
}

private func PyErr_CheckSignals() -> Int32 {
    guard let fn: @convention(c) () -> Int32 = loadPythonSymbol(
        "PyErr_CheckSignals",
        as: (@convention(c) () -> Int32).self
    ) else {
        return 0
    }
    return fn()
}

private func PyErr_Clear() {
    guard let fn: @convention(c) () -> Void = loadPythonSymbol("PyErr_Clear", as: (@convention(c) () -> Void).self)
    else {
        return
    }
    fn()
}

public enum PythonRuntimeSource: String {
    case beewareFramework
}

public struct PythonRuntimeConfig {
    public let source: PythonRuntimeSource
    public let libPath: String
    public let pyHome: String
    public let pyPaths: [String]
}

enum PythonInitError: Error {
    case notFound
    case loadFailed(String)
    case timeout(String)
    case ollamaUnavailable(String)
}

/// Errors raised by the bridge-level watchdog around `PythonWorkerThread` calls (see
/// `PythonWorkerThread.performWithWatchdog`). This is a distinct, outer safety net from the
/// existing interrupt-based step/total timeout system (`withTimeout` + `cancelCurrentOperation`
/// below): that system depends on the embedded CPython interpreter cooperating -- periodically
/// checking for a pending signal -- which only happens between bytecode instructions. A call
/// stuck in native C code (a pathological lxml parse, a hung syscall, a GIL held forever by a
/// wedged extension) never reaches such a checkpoint, so `PyErr_SetInterrupt()` never has an
/// effect and the worker thread's blocking wait never returns. `PythonBridgeError` is what the
/// caller sees instead of hanging forever in that case.
enum PythonBridgeError: Error, CustomStringConvertible, LocalizedError {
    /// `operation` did not return from the embedded Python worker thread within its configured
    /// watchdog timeout. PythonKit cannot safely kill or preempt an embedded interpreter
    /// mid-call, so the in-flight call is abandoned in place (its eventual result, if the
    /// underlying native thread is merely slow rather than truly wedged, is discarded) and the
    /// owning `PythonWorkerThread` is marked permanently stalled: every later call on that same
    /// worker -- for this document or any other queued after it -- fails fast with this same
    /// error instead of silently queuing forever behind a thread that will never run it, which
    /// is what "only force-quit recovers" looked like before this existed. Recovery requires a
    /// fresh `PythonKitRunner`, i.e. restarting the app.
    case workerStalled(operation: String)

    var description: String {
        switch self {
        case let .workerStalled(operation):
            "Embedded Python worker did not respond within the watchdog timeout during '\(operation)'; the runner has been abandoned and will reject further calls until Marcut is restarted."
        }
    }

    var errorDescription: String? {
        description
    }
}

public enum PythonRunOutcome {
    case success
    case cancelled
    case failure
    /// The bridge-level watchdog gave up waiting on the embedded worker (see
    /// `PythonBridgeError.workerStalled`) -- either this call itself timed out, or the worker
    /// was already marked stalled by an earlier one. Kept distinct from `.failure` so callers
    /// can surface a specific "processing stalled" message instead of a generic failure.
    case stalled
}

private enum PythonTimeoutOverrides {
    private static func env() -> [String: String] {
        ProcessInfo.processInfo.environment
    }

    static func step(for operation: String, default defaultValue: TimeInterval) -> TimeInterval {
        let key = "MARCUT_\(operation.uppercased())_STEP_TIMEOUT"
        return value(for: key, default: defaultValue)
    }

    static func total(for operation: String, default defaultValue: TimeInterval) -> TimeInterval {
        let key = "MARCUT_\(operation.uppercased())_TOTAL_TIMEOUT"
        return value(for: key, default: defaultValue)
    }

    static func disable(for operation: String) -> Bool {
        let envVars = env()
        if envVars["MARCUT_DISABLE_PY_TIMEOUTS"] == "1" {
            return true
        }
        if envVars["MARCUT_DISABLE_\(operation.uppercased())_TIMEOUT"] == "1" {
            return true
        }
        return false
    }

    /// Outer bridge-level watchdog bound for a `PythonWorkerThread.performWithWatchdog` call
    /// site (see `PythonBridgeError`). Independent of `step`/`total`/`disable` above, but
    /// `disable(for: "WORKER_WATCHDOG")` (or the blanket `MARCUT_DISABLE_PY_TIMEOUTS`) is
    /// checked separately by callers before using this value, matching the existing pattern.
    static func watchdog(for operation: String, default defaultValue: TimeInterval) -> TimeInterval {
        let key = "MARCUT_\(operation.uppercased())_WATCHDOG_TIMEOUT"
        return value(for: key, default: defaultValue)
    }

    private static func value(for key: String, default defaultValue: TimeInterval) -> TimeInterval {
        guard let raw = env()[key], let parsed = TimeInterval(raw), parsed > 0 else {
            return defaultValue
        }
        return parsed
    }
}

/// Internal (not private) so the watchdog behavior below is directly unit-testable via
/// `@testable import MarcutApp` without needing a live embedded CPython interpreter.
final class PythonWorkerThread: Thread {
    private let condition = NSCondition()
    private var tasks: [() -> Void] = []
    private var running = true
    private let readySemaphore = DispatchSemaphore(value: 0)
    private var isStalled = false

    override init() {
        super.init()
        name = "PythonWorkerThread"
    }

    override func main() {
        readySemaphore.signal()
        while true {
            var task: (() -> Void)?
            condition.lock()
            while tasks.isEmpty && running {
                condition.wait()
            }
            if !running && tasks.isEmpty {
                condition.unlock()
                return
            }
            task = tasks.isEmpty ? nil : tasks.removeFirst()
            condition.unlock()
            task?()
        }
    }

    func waitUntilReady() {
        readySemaphore.wait()
    }

    func stop() {
        condition.lock()
        running = false
        condition.signal()
        condition.unlock()
    }

    private func enqueue(_ work: @escaping () -> Void) {
        condition.lock()
        tasks.append(work)
        condition.signal()
        condition.unlock()
    }

    /// Whether an earlier `performWithWatchdog` call already timed out on this worker. Once
    /// true, the underlying `Thread` is presumed permanently wedged -- it is single-threaded
    /// and drains `tasks` strictly in FIFO order in `main()`, so a task that never returns
    /// blocks every task queued after it, forever -- and is abandoned: no further work is
    /// enqueued onto it.
    func isCurrentlyStalled() -> Bool {
        condition.lock()
        let stalled = isStalled
        condition.unlock()
        return stalled
    }

    private func markStalled() {
        condition.lock()
        isStalled = true
        condition.unlock()
    }

    /// Runs `work` on the dedicated Python worker thread and blocks the caller until it
    /// returns -- but for at most `timeout` seconds (`nil` or a non-positive value waits
    /// indefinitely, matching the historical unbounded behavior; used when the caller has
    /// explicitly disabled watchdog timeouts for debugging).
    ///
    /// If `work` has not signalled completion within `timeout`, this worker is abandoned:
    /// there is no safe way to preempt an embedded CPython call that may be holding the GIL or
    /// blocked in native C code (see `PythonBridgeError`), so the call is given up on and this
    /// thread is marked stalled for the rest of the process's lifetime. Every subsequent call
    /// -- for this document or any other -- fails fast with `PythonBridgeError.workerStalled`
    /// instead of silently queuing behind the now-dead thread.
    func performWithWatchdog<T>(
        timeout: TimeInterval?,
        operation: String,
        _ work: @escaping () throws -> T
    ) throws -> T {
        if isCurrentlyStalled() {
            throw PythonBridgeError.workerStalled(operation: operation)
        }

        let semaphore = DispatchSemaphore(value: 0)
        var result: Result<T, Error>!
        enqueue {
            do {
                result = try .success(work())
            } catch {
                result = .failure(error)
            }
            semaphore.signal()
        }

        guard let timeout, timeout > 0 else {
            semaphore.wait()
            return try result.get()
        }

        let waitOutcome = semaphore.wait(timeout: .now() + timeout)
        if waitOutcome == .timedOut {
            markStalled()
            throw PythonBridgeError.workerStalled(operation: operation)
        }
        return try result.get()
    }

    func performAsync(_ work: @escaping () -> Void) {
        // Fire-and-forget calls (e.g. broadcasting cancellation) don't block a caller, so a
        // stalled worker can't hang anything here -- but skip enqueueing anyway so the task
        // queue on an already-abandoned thread doesn't grow forever.
        if isCurrentlyStalled() {
            return
        }
        enqueue(work)
    }
}

private func pythonSetupTracingEnabled() -> Bool {
    ProcessInfo.processInfo.environment["MARCUT_TRACE_PY_SETUP"] == "1"
}

public enum PythonRuntime {
    static func resolvedOllamaHost() -> String {
        loopbackHost(
            from: ProcessInfo.processInfo.environment["MARCUT_OLLAMA_HOST"],
            fallbackPort: 11434
        )
    }

    private static func loopbackHost(from rawHost: String?, fallbackPort: UInt16) -> String {
        let fallback = Int(fallbackPort)
        var port = fallback
        let trimmed = rawHost?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""

        if !trimmed.isEmpty {
            var hostPort = trimmed
            if let schemeRange = hostPort.range(of: "://") {
                hostPort = String(hostPort[schemeRange.upperBound...])
            }
            if let slashIndex = hostPort.firstIndex(of: "/") {
                hostPort = String(hostPort[..<slashIndex])
            }
            let parts = hostPort.split(separator: ":")
            if let last = parts.last, parts.count >= 2,
               let parsed = Int(last), (1 ... 65535).contains(parsed)
            {
                port = parsed
            } else if parts.count == 1,
                      let parsed = Int(parts[0]), (1 ... 65535).contains(parsed)
            {
                port = parsed
            }
        }

        return "127.0.0.1:\(port)"
    }

    static func checkOllamaPort(_ port: UInt16 = 11434) -> Bool {
        let hostString = resolvedOllamaHost()
        let components = hostString.split(separator: ":")
        let resolvedPort: UInt16 = if components.count == 2, let parsed = UInt16(components[1]) {
            parsed
        } else {
            port
        }

        let group = DispatchGroup()
        var isAvailable = false
        var hasLeftGroup = false

        group.enter()
        let connection = NWConnection(host: "127.0.0.1", port: NWEndpoint.Port(rawValue: resolvedPort)!, using: .tcp)
        connection.stateUpdateHandler = { state in
            switch state {
            case .ready:
                isAvailable = true
            case .failed, .cancelled:
                break
            default:
                return
            }

            if !hasLeftGroup {
                hasLeftGroup = true
                connection.cancel()
                group.leave()
            }
        }
        connection.start(queue: DispatchQueue.global())

        let result = group.wait(timeout: .now() + 1.0)
        if result == .timedOut {
            connection.cancel()
            isAvailable = false
        }

        return isAvailable
    }

    static func killOllamaProcesses(logger: (String) -> Void) {
        let task = Process()
        task.launchPath = "/usr/bin/killall"
        task.arguments = ["ollama"]

        do {
            try task.run()
            task.waitUntilExit()
            if task.terminationStatus == 0 {
                logger("PK_OLLAMA_CLEANUP: Killed existing ollama processes")
            }
        } catch {
            logger("PK_OLLAMA_CLEANUP_ERROR: \(error)")
        }
    }

    static func fastEnvironmentCheck(logger: (String) -> Void) -> Bool {
        let start = Date()
        let hostString = resolvedOllamaHost()

        guard locateFramework() != nil else {
            logger("PK_FAST_CHECK: Framework missing")
            return false
        }

        let frameworkTime = Date().timeIntervalSince(start)
        logger("PK_FAST_CHECK: Framework found (\(String(format: "%.0f", frameworkTime * 1000))ms)")

        let isOllamaRunning = checkOllamaPort()
        let checkTime = Date().timeIntervalSince(start)
        logger(
            "PK_FAST_CHECK: Ollama \(isOllamaRunning ? "running" : "not running") host=\(hostString) (\(String(format: "%.0f", checkTime * 1000))ms total)"
        )

        return isOllamaRunning
    }

    public static func locateFramework() -> PythonRuntimeConfig? {
        // BeeWare Python.framework location varies by build type
        let bundleURL = Bundle.main.bundleURL
        let fileManager = FileManager.default

        var frameworkURL: URL?
        var attempted: [String] = []

        typealias Candidate = (label: String, url: URL)
        var candidates: [Candidate] = []

        func appendCandidate(label: String, provider: () -> URL?) {
            guard let url = provider() else { return }
            if !candidates.contains(where: { $0.url == url }) {
                candidates.append((label, url))
            }
        }

        appendCandidate(label: "private frameworks") {
            Bundle.main.privateFrameworksURL?.appendingPathComponent("Python.framework")
        }
        appendCandidate(label: "app/Contents/Frameworks") {
            bundleURL
                .appendingPathComponent("Contents", isDirectory: true)
                .appendingPathComponent("Frameworks", isDirectory: true)
                .appendingPathComponent("Python.framework", isDirectory: true)
        }
        appendCandidate(label: "bundle/Frameworks") {
            bundleURL
                .appendingPathComponent("Frameworks", isDirectory: true)
                .appendingPathComponent("Python.framework", isDirectory: true)
        }
        appendCandidate(label: "resourceURL/Frameworks") {
            Bundle.main.resourceURL?
                .appendingPathComponent("Frameworks", isDirectory: true)
                .appendingPathComponent("Python.framework", isDirectory: true)
        }

        for candidate in candidates {
            let pythonLib = candidate.url.appendingPathComponent("Python")
            attempted.append("\(candidate.label): \(candidate.url.path)")
            if fileManager.fileExists(atPath: pythonLib.path) {
                frameworkURL = candidate.url
                break
            }
        }

        guard let fwRoot = frameworkURL else {
            print("❌ Python.framework not found. Tried: \(attempted.joined(separator: "; "))")
            print("❌ Bundle URL: \(bundleURL.path)")
            if let resourceURL = Bundle.main.resourceURL {
                print("❌ Resource URL: \(resourceURL.path)")
            }
            return nil
        }

        let pythonLib = fwRoot.appendingPathComponent("Python")

        // Resolve the active Python version via the "Current" symlink to avoid hardcoding 3.11/3.10
        let versionsDir = fwRoot.appendingPathComponent("Versions")
        let currentLink = versionsDir.appendingPathComponent("Current")

        var pythonVersionDir = currentLink
        if let resolved = try? FileManager.default.destinationOfSymbolicLink(atPath: currentLink.path) {
            pythonVersionDir = URL(fileURLWithPath: resolved, relativeTo: versionsDir)
        } else if let firstVersion = try? FileManager.default.contentsOfDirectory(
            at: versionsDir,
            includingPropertiesForKeys: nil,
            options: [.skipsHiddenFiles]
        ).first(where: { $0.lastPathComponent.contains(".") }) {
            pythonVersionDir = firstVersion
        } else {
            pythonVersionDir = versionsDir.appendingPathComponent("3.10")
        }

        let versionComponent = pythonVersionDir.lastPathComponent
        let libDir = pythonVersionDir.appendingPathComponent("lib")
        let stdlibPath = libDir.appendingPathComponent("python\(versionComponent)")
        let sitePackagesPath = stdlibPath.appendingPathComponent("site-packages")

        // Verify framework structure exists
        guard FileManager.default.fileExists(atPath: stdlibPath.path) else {
            return nil
        }

        // Setup Python paths - prioritize app python_site, then framework site-packages, then stdlib
        var pyPaths: [String] = []

        // First priority: app-specific site packages (our installed dependencies)
        var siteCandidates: [URL] = []

        if let resourcePath = Bundle.main.resourcePath {
            siteCandidates.append(URL(fileURLWithPath: resourcePath).appendingPathComponent(
                "python_site",
                isDirectory: true
            ))
        }

        siteCandidates.append(
            bundleURL
                .appendingPathComponent("Contents", isDirectory: true)
                .appendingPathComponent("Resources", isDirectory: true)
                .appendingPathComponent("python_site", isDirectory: true)
        )

        for siteCandidate in siteCandidates {
            if fileManager.fileExists(atPath: siteCandidate.path) {
                pyPaths.append(siteCandidate.path)
                break
            }
        }

        // Second priority: framework site-packages
        if fileManager.fileExists(atPath: sitePackagesPath.path) {
            pyPaths.append(sitePackagesPath.path)
        }

        // Third priority: standard library
        pyPaths.append(stdlibPath.path)

        return PythonRuntimeConfig(
            source: .beewareFramework,
            libPath: pythonLib.path,
            pyHome: pythonVersionDir.path,
            pyPaths: pyPaths
        )
    }

    private static func sanitizeProcessEnvironment(logger: (String) -> Void) {
        let keysToUnset = [
            "PYTHONHOME",
            "PYTHONPATH",
            "PYTHONSTARTUP",
            "PYTHONEXECUTABLE",
            "PYTHONUSERBASE",
            "PYTHONWARNINGS",
            "PYTHONNOUSERSITE",
            "PYTHONINSPECT",
            "PYENV_VERSION",
            "PYENV_ROOT",
            "CONDA_PREFIX",
            "CONDA_DEFAULT_ENV",
            "VIRTUAL_ENV",
        ]

        for key in keysToUnset {
            if getenv(key) != nil {
                unsetenv(key)
                logger("PK_SANITIZE_ENV_UNSET: \(key)")
            }
        }

        // Isolate temporary directory
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent("marcut_py", isDirectory: true)
        do {
            // Startup Wipe: Always clean up previous session/crash data
            if FileManager.default.fileExists(atPath: tempDir.path) {
                Self.secureEraseDirectory(tempDir, logger: logger)
                logger("PK_SANITIZE_ENV_TMPDIR_WIPE_STARTUP: \(tempDir.path)")
            }

            try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true, attributes: nil)
            setenv("TMPDIR", tempDir.path, 1)
            logger("PK_SANITIZE_ENV_TMPDIR_SET: \(tempDir.path)")
        } catch {
            logger("PK_SANITIZE_ENV_TMPDIR_ERROR: \(error)")
        }
    }

    @discardableResult
    public static func initialize(logger: (String) -> Void) throws -> PythonRuntimeConfig {
        let startTime = Date()
        let totalTimeout: TimeInterval = 30.0 // 30s total

        func checkTimeout(step: String) throws {
            let elapsed = Date().timeIntervalSince(startTime)
            if elapsed > totalTimeout {
                throw PythonInitError
                    .timeout("Total timeout exceeded (\(elapsed)s > \(totalTimeout)s) at step: \(step)")
            }
        }

        logger("PK_INIT_START")
        sanitizeProcessEnvironment(logger: logger)
        try checkTimeout(step: "locate")

        guard let cfg = locateFramework() else {
            throw PythonInitError.notFound
        }

        logger("PK_FRAMEWORK_FOUND: \(cfg.source.rawValue) lib=\(cfg.libPath)")
        logger("PK_PYTHONHOME: \(cfg.pyHome)")
        logger("PK_PYTHONPATH: \(cfg.pyPaths.joined(separator: ":"))")
        try checkTimeout(step: "env_setup")

        // Env setup with timeout check
        setenv("PYTHONHOME", cfg.pyHome, 1)
        let path = cfg.pyPaths.joined(separator: ":")
        setenv("PYTHONPATH", path, 1)
        setenv("PYTHONNOUSERSITE", "1", 1)
        setenv("PYTHONDONTWRITEBYTECODE", "1", 1)

        logger("PK_ENV_SET")
        try checkTimeout(step: "library_load")

        // Load libpython with timeout
        PythonLibrary.useLibrary(at: cfg.libPath)

        logger("PK_LIB_LOADED")
        if let errorMessage = setPythonLibraryHandle(cfg.libPath) {
            logger("PK_DLOPEN_WARNING: \(errorMessage)")
        }
        let missingSymbols = PythonSymbolState.validateRequiredSymbols()
        if !missingSymbols.isEmpty {
            logger("PK_SYMBOLS_MISSING: \(missingSymbols.joined(separator: ", "))")
        }
        try checkTimeout(step: "smoke_test")

        // Smoke test with timeout - fail fast if Python can't be initialized
        do {
            let sys = try Python.attemptImport("sys")
            _ = sys.version
            logger("PK_IMPORT_OK")
        } catch {
            throw PythonInitError.loadFailed("Python import test failed: \(error)")
        }

        let elapsed = Date().timeIntervalSince(startTime)
        logger("PK_INIT_COMPLETE: \(String(format: "%.2f", elapsed))s")

        return cfg
    }

    public static func cleanupTempDir(logger: (String) -> Void = { _ in }) {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent("marcut_py", isDirectory: true)
        do {
            if FileManager.default.fileExists(atPath: tempDir.path) {
                Self.secureEraseDirectory(tempDir, logger: logger)
                // Re-create it immediately so it's ready for next use, or just leave it gone?
                // Leaving it gone is fine, but if we run another job, does it need it?
                // The environment variable TMPDIR is still set to this path for the process.
                // It is safer to re-create the empty directory so subsequent calls don't fail if they assume existence.
                try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true, attributes: nil)
                logger("PK_CLEANUP_TEMP: Wiped and recreated \(tempDir.path)")
            }
        } catch {
            logger("PK_CLEANUP_TEMP_ERROR: \(error)")
        }
    }

    private static func secureEraseDirectory(_ dir: URL, logger: (String) -> Void) {
        let fm = FileManager.default
        guard fm.fileExists(atPath: dir.path) else { return }

        if let enumerator = fm.enumerator(
            at: dir,
            includingPropertiesForKeys: [.isRegularFileKey],
            options: [],
            errorHandler: nil
        ) {
            for case let fileURL as URL in enumerator {
                if let values = try? fileURL.resourceValues(forKeys: [.isRegularFileKey]),
                   values.isRegularFile == true
                {
                    secureEraseFile(fileURL)
                }
            }
        }

        do {
            try fm.removeItem(at: dir)
        } catch {
            logger("PK_SECURE_ERASE_DIR_ERROR: \(error)")
        }
    }

    private static func secureEraseFile(_ url: URL) {
        let fm = FileManager.default
        guard let attributes = try? fm.attributesOfItem(atPath: url.path),
              let size = attributes[.size] as? Int64,
              size > 0,
              let handle = try? FileHandle(forWritingTo: url)
        else {
            try? fm.removeItem(at: url)
            return
        }

        let chunkSize = 1_048_576
        let zeroChunk = Data(repeating: 0, count: chunkSize)
        var remaining = size
        while remaining > 0 {
            let writeSize = Int(min(Int64(chunkSize), remaining))
            if writeSize < chunkSize {
                handle.write(zeroChunk.prefix(writeSize))
            } else {
                handle.write(zeroChunk)
            }
            remaining -= Int64(writeSize)
        }
        try? handle.close()
        try? fm.removeItem(at: url)
    }
}

/// Minimal recursive JSON value, used only to decode the intentionally
/// loosely-typed nested fields of `MetadataScrubPayload`/`MetadataReportPayload`
/// below (`summary`, `groups`, etc. mirror `report_schema.ScrubReport`'s
/// `Dict[str, Any]` typing -- see that module's docstring for why those
/// stay untyped on purpose) into a genuine `Decodable` value instead of an
/// `as? [String: Any]` cast.
enum JSONValue: Decodable {
    case string(String)
    case int(Int)
    case double(Double)
    case bool(Bool)
    case object([String: JSONValue])
    case array([JSONValue])
    case null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let value = try? container.decode(Bool.self) {
            self = .bool(value)
        } else if let value = try? container.decode(Int.self) {
            self = .int(value)
        } else if let value = try? container.decode(Double.self) {
            self = .double(value)
        } else if let value = try? container.decode(String.self) {
            self = .string(value)
        } else if let value = try? container.decode([String: JSONValue].self) {
            self = .object(value)
        } else if let value = try? container.decode([JSONValue].self) {
            self = .array(value)
        } else {
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Unsupported JSON value")
        }
    }

    /// Recursive conversion back to the loosely-typed `Any` representation
    /// existing downstream consumers already expect (e.g.
    /// `DocumentRedactionViewModel`'s `report["summary"] as? [String: Any]`
    /// reads and the `JSONSerialization` write of the full report to disk).
    /// This is what keeps this ticket's scope to the two call sites below
    /// rather than requiring every downstream consumer to be rewritten.
    var anyValue: Any {
        switch self {
        case let .string(value): value
        case let .int(value): value
        case let .double(value): value
        case let .bool(value): value
        case .null: NSNull()
        case let .object(value): value.mapValues { $0.anyValue }
        case let .array(value): value.map(\.anyValue)
        }
    }
}

/// Shared top-level shape decoded from both `scrub_metadata_only()`'s and
/// `metadata_report_only()`'s tuple element 2 (step 3 of
/// docs/design/bridge_schema_migration.md). Both are validated in Python
/// against `report_schema.MetadataScrubPayload`/`MetadataReportPayload`
/// respectively -- two distinct pydantic models guarding two distinct
/// function boundaries -- but both are built by the same
/// `pipeline._build_scrub_report()`, so they share this identical
/// `Decodable` shape on the Swift side rather than duplicating it.
struct MetadataReportBridgePayload: Decodable {
    let summary: LegacySummary
    let groups: [String: JSONValue]
    let fileInfo: [String: JSONValue]?
    let warnings: [JSONValue]?
    let forensicFindings: [String: JSONValue]?
    let deepExplorer: [String: JSONValue]?
    let binaryExports: [JSONValue]?
    let largeExports: [JSONValue]?
    /// Stamped by Python whenever the report was built by a v2-capable build,
    /// even when `MARCUT_INVENTORY_V2` gated the `inventory` body off. `nil`
    /// marks a pre-v2 report (`docs/design/metadata_inventory_v2.md`).
    let inventoryVersion: Int?
    /// The typed v2 inventory (`MetadataInventory.swift`), present only when the
    /// Python side was asked to emit it.
    let inventory: MetadataInventory?

    enum CodingKeys: String, CodingKey {
        case summary
        case groups
        case fileInfo = "file_info"
        case warnings
        case forensicFindings = "forensic_findings"
        case deepExplorer = "deep_explorer"
        case binaryExports = "binary_exports"
        case largeExports = "large_exports"
        case inventoryVersion = "inventory_version"
        case inventory
    }
}

/// The handful of `summary` counters the Swift side actually reads, typed
/// rather than flattened back into `[String: Any]`. Everything else in the
/// legacy report body (`groups`, `file_info`, the HTML renderer's own inputs)
/// stays on disk and in the HTML export; the app reads the inventory instead.
///
/// Every field is `decodeIfPresent`: `metadata_report_only` and
/// `scrub_metadata_only` populate different subsets of the summary, and a
/// report written by an older build may carry neither `total_observed` nor
/// `report_type`.
struct LegacySummary: Decodable {
    let totalCleaned: Int?
    let totalPreserved: Int?
    let totalUnchanged: Int?
    let totalObserved: Int?
    let metadataPreset: String?
    let reportType: String?
    /// Un-cleaned nested packages (a DOCX/XLSX/etc. embedded inside this document) the legacy
    /// scrub flagged but did not clean -- a real gap, not just noise: a nested package carries
    /// its own metadata the outer scrub's settings never reach. Restored on `LegacySummary`
    /// (N4) after its previous reader (`ProcessRunner`'s scrub path reading
    /// `report["embedded_docs_found"]` off the untyped dictionary) was found dead and deleted
    /// rather than re-typed (#91, `docs/design/metadata_inventory_v2.md`) -- logged again below
    /// wherever the old warning used to fire, this time from a typed field instead of a raw key
    /// lookup.
    let embeddedDocsFound: [String]?

    enum CodingKeys: String, CodingKey {
        case totalCleaned = "total_cleaned"
        case totalPreserved = "total_preserved"
        case totalUnchanged = "total_unchanged"
        case totalObserved = "total_observed"
        case metadataPreset = "metadata_preset"
        case reportType = "report_type"
        case embeddedDocsFound = "embedded_docs_found"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        totalCleaned = try container.decodeIfPresent(Int.self, forKey: .totalCleaned)
        totalPreserved = try container.decodeIfPresent(Int.self, forKey: .totalPreserved)
        totalUnchanged = try container.decodeIfPresent(Int.self, forKey: .totalUnchanged)
        totalObserved = try container.decodeIfPresent(Int.self, forKey: .totalObserved)
        metadataPreset = try container.decodeIfPresent(String.self, forKey: .metadataPreset)
        reportType = try container.decodeIfPresent(String.self, forKey: .reportType)
        embeddedDocsFound = try container.decodeIfPresent([String].self, forKey: .embeddedDocsFound)
    }
}

/// The two header keys of a report, decoded on their own when the payload is
/// too large to decode whole (see `PythonKitRunner.inlineInventoryDecodeLimit`).
struct DeferredReportHeader: Decodable {
    let summary: LegacySummary?
    let inventoryVersion: Int?

    enum CodingKeys: String, CodingKey {
        case summary
        case inventoryVersion = "inventory_version"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        summary = try container.decodeIfPresent(LegacySummary.self, forKey: .summary)
        inventoryVersion = try container.decodeIfPresent(Int.self, forKey: .inventoryVersion)
    }
}

/// What both metadata bridge entry points return: the schema-gated legacy
/// counters, the typed v2 inventory when one could be decoded, and the paths
/// of whatever Python wrote.
///
/// `inventory` is `nil` in three benign cases -- the Python side emitted none
/// (`MARCUT_INVENTORY_V2` unset), the payload was larger than
/// `PythonKitRunner.inlineInventoryDecodeLimit` and is left for
/// `MetadataInventoryStore` to load lazily from `jsonPath`, or the decode
/// failed (logged as `PK_INVENTORY_DECODE_FAILED`). None of them makes the run
/// a failure: the HTML report path is unaffected.
struct MetadataInventoryBridgeResult {
    let success: Bool
    let error: String?
    let summary: LegacySummary?
    /// The report's `inventory_version` stamp, which Python writes even when the
    /// inventory body is gated off or was too large to decode inline. `nil`
    /// marks a pre-v2 report.
    let inventoryVersion: Int?
    let inventory: MetadataInventory?
    let jsonPath: String?
    let htmlPath: String?
    /// The report exactly as Python serialized it, when this result is holding
    /// onto it. `scrub_metadata_only` returns its report without writing a
    /// file, so the caller writes these bytes verbatim rather than re-encoding
    /// a lossy dictionary round-trip -- that is the one case a caller actually
    /// needs the bytes themselves (`jsonPath == nil`). The inspect path
    /// (`jsonPath != nil`, Python already wrote the file) only ever reads
    /// `rawJSONByteCount`, so a payload deferred past
    /// `PythonKitRunner.inlineInventoryDecodeLimit` on that path leaves this
    /// `nil` rather than holding a second multi-megabyte copy in memory for no
    /// reader (F7).
    let rawJSON: Data?
    /// The byte length of what Python serialized, populated whenever `rawJSON`
    /// would have been (regardless of whether `rawJSON` itself was kept) --
    /// the field every caller that only needs a size (`MetadataInventoryStore`
    /// registration's `jsonByteCount`) should read instead of `rawJSON?.count`.
    let rawJSONByteCount: Int?

    /// Explicit rather than the synthesized memberwise init, so `rawJSONByteCount` (added
    /// after every other field, F6/F7) can default to `nil` for existing call sites -- a
    /// stored property's own `= nil` default would instead drop the parameter from the
    /// memberwise init entirely, making it unsettable.
    init(
        success: Bool,
        error: String?,
        summary: LegacySummary?,
        inventoryVersion: Int?,
        inventory: MetadataInventory?,
        jsonPath: String?,
        htmlPath: String?,
        rawJSON: Data?,
        rawJSONByteCount: Int? = nil
    ) {
        self.success = success
        self.error = error
        self.summary = summary
        self.inventoryVersion = inventoryVersion
        self.inventory = inventory
        self.jsonPath = jsonPath
        self.htmlPath = htmlPath
        self.rawJSON = rawJSON
        self.rawJSONByteCount = rawJSONByteCount
    }

    static func failure(_ message: String?) -> MetadataInventoryBridgeResult {
        MetadataInventoryBridgeResult(
            success: false,
            error: message,
            summary: nil,
            inventoryVersion: nil,
            inventory: nil,
            jsonPath: nil,
            htmlPath: nil,
            rawJSON: nil,
            rawJSONByteCount: nil
        )
    }

    /// Decodes a report JSON string into a `MetadataInventoryBridgeResult` (F6).
    /// Extracted from what was `PythonKitRunner.decodeMetadataPayload` -- a
    /// free function of its inputs, so it can be unit-tested directly rather
    /// than only indirectly through a live Python worker/GIL. A decode failure
    /// is `log`ged (`PK_INVENTORY_DECODE_FAILED`) and degrades to
    /// `inventory == nil`; `success` is passed through untouched, so the HTML
    /// report path stays unaffected (plan risk R3).
    ///
    /// A payload over `inlineDecodeLimit` bytes skips the inline decode
    /// (`inventory == nil`) and is left for `MetadataInventoryStore` to load
    /// lazily off the main actor (plan risk R8). In that branch, `rawJSON`
    /// itself is kept only when `jsonPath == nil` (the scrub path -- Python
    /// wrote no file, so the caller needs these exact bytes to write the
    /// report itself); the inspect path (`jsonPath != nil`) already has a file
    /// on disk and only ever reads a byte count, so it is not handed a second,
    /// otherwise-unread multi-megabyte copy (F7). `rawJSONByteCount` carries
    /// the length either way.
    static func decodingMetadataPayload(
        jsonString: String,
        success: Bool,
        error: String?,
        jsonPath: String?,
        htmlPath: String?,
        context: String,
        inlineDecodeLimit: Int,
        log: (String) -> Void = { _ in }
    ) -> MetadataInventoryBridgeResult {
        guard let data = jsonString.data(using: .utf8), !data.isEmpty else {
            return MetadataInventoryBridgeResult(
                success: success,
                error: error,
                summary: nil,
                inventoryVersion: nil,
                inventory: nil,
                jsonPath: jsonPath,
                htmlPath: htmlPath,
                rawJSON: nil,
                rawJSONByteCount: nil
            )
        }

        if data.count > inlineDecodeLimit {
            log("PK_INVENTORY_DECODE_DEFERRED: \(context) bytes=\(data.count)")
            // A minimal decoder: only the two header keys, never the whole
            // payload -- decoding the full body here would materialize the
            // very inventory this branch exists to skip.
            let header = try? JSONDecoder().decode(DeferredReportHeader.self, from: data)
            return MetadataInventoryBridgeResult(
                success: success,
                error: error,
                summary: header?.summary,
                inventoryVersion: header?.inventoryVersion,
                inventory: nil,
                jsonPath: jsonPath,
                htmlPath: htmlPath,
                rawJSON: jsonPath == nil ? data : nil,
                rawJSONByteCount: data.count
            )
        }

        do {
            let payload = try JSONDecoder().decode(MetadataReportBridgePayload.self, from: data)
            return MetadataInventoryBridgeResult(
                success: success,
                error: error,
                summary: payload.summary,
                inventoryVersion: payload.inventoryVersion,
                inventory: payload.inventory,
                jsonPath: jsonPath,
                htmlPath: htmlPath,
                rawJSON: data,
                rawJSONByteCount: data.count
            )
        } catch let decodeError {
            log("PK_INVENTORY_DECODE_FAILED: \(context) \(decodeError)")
            return MetadataInventoryBridgeResult(
                success: success,
                error: error,
                summary: nil,
                inventoryVersion: nil,
                inventory: nil,
                jsonPath: jsonPath,
                htmlPath: htmlPath,
                rawJSON: data,
                rawJSONByteCount: data.count
            )
        }
    }
}

public final class PythonKitRunner {
    let logger: (String) -> Void
    private let cfg: PythonRuntimeConfig
    private let worker: PythonWorkerThread
    private var externalCancellationChecker: (() -> Bool)?
    private let stateLock = NSLock()
    private var isCancellationRequested = false
    private var activeRunToken = UUID()
    private var ruleFilterValue: String = RedactionRule.serializedList(from: RedactionRule.defaultSelection)
    private static let pythonEnvKeys = [
        "MARCUT_METADATA_ARGS",
        "MARCUT_METADATA_PRESET",
        "MARCUT_METADATA_SETTINGS_JSON",
        "MARCUT_SCRUB_REPORT_PATH",
        "MARCUT_DEEP_EXPLORER_MAX_BYTES",
        "MARCUT_RULE_FILTER",
        "MARCUT_EXCLUDED_WORDS_PATH",
        "MARCUT_SYSTEM_PROMPT_PATH",
        "MARCUT_LOG_PATH",
    ]

    /// Per-operation flags (N1): applied only inside the worker-thread closure of the one
    /// bridge call that asked for them (`syncEmbeddedEnvToPython`'s `extraEnv`), never through
    /// the process-global environment. Unlike `pythonEnvKeys`, these are never mirrored from
    /// `getenv` -- their absence from a call's `extraEnv` means "clear for this operation",
    /// regardless of what any other in-flight or just-finished operation set. This is what
    /// makes a redaction queued behind an inspect immune to the inspect's flags: the FIFO
    /// `PythonWorkerThread` picks up each task under the GIL and re-syncs the *complete*
    /// embedded environment for that task alone before doing anything else, so there is no
    /// window where one operation's flags can leak into the next.
    private static let perOperationEnvKeys = [
        "MARCUT_INVENTORY_V2",
        "MARCUT_ENABLE_DEEP_EXPLORER",
        "MARCUT_METADATA_ONLY",
    ]

    /// Pure computation of the environment `syncEmbeddedEnvToPython` mirrors into the embedded
    /// interpreter for one worker-thread call: `pythonEnvKeys`' current values (read through
    /// `processEnv`, normally `getenv`), plus `extraEnv`'s per-operation flags layered on top --
    /// present only when the caller actually supplied them in `extraEnv`, never inferred from
    /// `processEnv`, so a stale or racing process-global value for one of `perOperationEnvKeys`
    /// can never leak into an operation that did not ask for it. Extracted as a free function,
    /// independent of `PythonObject`/the GIL, so the N1 env-scoping fix is unit-testable without
    /// a live embedded interpreter.
    static func resolvedEmbeddedEnv(
        processEnv: (String) -> String?,
        extraEnv: [String: String]
    ) -> [String: String] {
        var result: [String: String] = [:]
        for key in pythonEnvKeys {
            if let value = processEnv(key) {
                result[key] = value
            }
        }
        for key in perOperationEnvKeys {
            if let value = extraEnv[key] {
                result[key] = value
            }
        }
        return result
    }

    /// Resolves the outer bridge-level watchdog bound for `operation`, or `nil` for an
    /// unbounded wait when watchdog timeouts have been explicitly disabled for debugging
    /// (`MARCUT_DISABLE_WORKER_WATCHDOG_TIMEOUT=1` or the blanket `MARCUT_DISABLE_PY_TIMEOUTS`).
    private static func watchdogTimeout(for operation: String, default defaultValue: TimeInterval) -> TimeInterval? {
        guard !PythonTimeoutOverrides.disable(for: "WORKER_WATCHDOG") else { return nil }
        return PythonTimeoutOverrides.watchdog(for: operation, default: defaultValue)
    }

    init(logger: @escaping (String) -> Void) throws {
        self.logger = logger
        self.worker = PythonWorkerThread()
        worker.start()
        worker.waitUntilReady()

        let initTimeout = Self.watchdogTimeout(for: "PYTHON_INIT", default: 60.0)
        let config: PythonRuntimeConfig = try worker.performWithWatchdog(
            timeout: initTimeout,
            operation: "python_init"
        ) {
            try PythonRuntime.initialize(logger: logger)
        }
        self.cfg = config

        do {
            let warmupTimeout = Self.watchdogTimeout(for: "PYTHON_WARMUP", default: 90.0)
            try worker.performWithWatchdog(timeout: warmupTimeout, operation: "python_warmup") {
                try Self.warmupPythonEnvironment(logger: logger)
            }
            logger("PK_WARMUP_OK")
            propagateRuleFilter(ruleFilterValue)
        } catch {
            logger("PK_WARMUP_ERROR: \(error)")
            throw error
        }
    }

    deinit {
        worker.stop()
    }

    func cancelCurrentOperation(source: String = "unknown") {
        stateLock.lock()
        isCancellationRequested = true
        stateLock.unlock()
        setenv("MARCUT_PROCESSING_DEADLINE_MONOTONIC", String(ProcessInfo.processInfo.systemUptime), 1)

        if Py_IsInitialized() != 0 {
            PyErr_SetInterrupt()
        }
        worker.performAsync { [logger] in
            if Py_IsInitialized() != 0 {
                PyErr_SetInterrupt()
            }
            logger("PK_CANCEL_REQUESTED: source=\(source)")
        }
    }

    func clearCancellationRequest() {
        stateLock.lock()
        let wasCancelled = isCancellationRequested
        isCancellationRequested = false
        stateLock.unlock()
        unsetenv("MARCUT_PROCESSING_DEADLINE_MONOTONIC")
        if wasCancelled {
            logger("PK_CANCEL_CLEARED: was_cancelled=true")
        }
    }

    private func startNewRunToken() -> UUID {
        stateLock.lock()
        let token = UUID()
        activeRunToken = token
        isCancellationRequested = false
        stateLock.unlock()
        unsetenv("MARCUT_PROCESSING_DEADLINE_MONOTONIC")
        return token
    }

    private func currentRunToken() -> UUID {
        stateLock.lock()
        let token = activeRunToken
        stateLock.unlock()
        return token
    }

    /// Syncs the embedded interpreter's `os.environ` for one worker-thread call. `extraEnv`
    /// (default empty) carries this operation's per-operation flags -- see
    /// `perOperationEnvKeys`/`resolvedEmbeddedEnv` above; every other operation's env is
    /// unaffected because this runs fresh, under the GIL, at the start of every call.
    private func syncEmbeddedEnvToPython(_ py_os: PythonObject, extraEnv: [String: String] = [:]) {
        for key in ["MARCUT_ALLOW_REMOTE_OLLAMA", "MARCUT_DEVELOPER_UNSAFE_ALLOW_REMOTE_OLLAMA"] {
            _ = py_os.environ.pop(PythonObject(key), Python.None)
        }
        let resolved = Self.resolvedEmbeddedEnv(
            processEnv: { key in getenv(key).map { String(cString: $0) } },
            extraEnv: extraEnv
        )
        for key in Self.pythonEnvKeys + Self.perOperationEnvKeys {
            if let value = resolved[key] {
                py_os.environ[key] = PythonObject(value)
            } else {
                _ = py_os.environ.pop(PythonObject(key), Python.None)
            }
        }
    }

    private func isActiveRunToken(_ token: UUID) -> Bool {
        stateLock.lock()
        let match = activeRunToken == token
        stateLock.unlock()
        return match
    }

    func updateRuleFilter(_ rules: Set<RedactionRule>) {
        let serialized = RedactionRule.serializedList(from: rules)
        ruleFilterValue = serialized
        propagateRuleFilter(serialized)
    }

    private func propagateRuleFilter(_ serialized: String) {
        // Ensure future child processes inherit the latest filter
        setenv("MARCUT_RULE_FILTER", serialized, 1)
        logger("PK_RULE_FILTER_SET: \(serialized)")

        // Also push the change into the already-initialized Python interpreter.
        worker.performAsync { [serialized, logger] in
            guard Py_IsInitialized() != 0 else {
                logger("PK_RULE_FILTER_SYNC_SKIPPED: interpreter not initialized")
                return
            }

            guard let state = PyGILState_Ensure() else {
                let missing = PythonSymbolState.missingList().joined(separator: ", ")
                let detail = missing.isEmpty ? "Missing CPython symbols" : "Missing CPython symbols: \(missing)"
                logger("PK_RULE_FILTER_GIL_ERROR: \(detail)")
                return
            }
            defer { PyGILState_Release(state) }

            do {
                let os = try Python.attemptImport("os")
                os.environ["MARCUT_RULE_FILTER"] = PythonObject(serialized)
                logger("PK_RULE_FILTER_OS_SET: \(serialized)")
            } catch {
                logger("PK_RULE_FILTER_OS_ERROR: \(error)")
            }
        }
    }

    private func cancellationRequested() -> Bool {
        stateLock.lock()
        let flag = isCancellationRequested
        stateLock.unlock()
        if flag {
            logger("PK_CANCEL_CHECK: internal_flag=true")
            return true
        }
        if let externalCancellationChecker, externalCancellationChecker() {
            logger("PK_CANCEL_CHECK: external_checker=true")
            return true
        }
        return false
    }

    private func checkCancellation() throws {
        if cancellationRequested() {
            logger("PK_CANCEL_THROWING: CancellationError")
            throw CancellationError()
        }
    }

    private static func warmupPythonEnvironment(logger: @escaping (String) -> Void) throws {
        let warmupStart = Date()
        logger("PK_WARMUP_IMPORT_CORE_START")

        if Py_IsInitialized() == 0 {
            Py_Initialize()
        }
        guard let state = PyGILState_Ensure() else {
            let missing = PythonSymbolState.missingList().joined(separator: ", ")
            let detail = missing.isEmpty ? "Missing CPython symbols" : "Missing CPython symbols: \(missing)"
            throw PythonInitError.loadFailed(detail)
        }
        defer { PyGILState_Release(state) }

        let modules = [
            "sys",
            "os",
            "lxml",
            "docx",
            "marcut.pipeline",
        ]

        for name in modules {
            let label = name.replacingOccurrences(of: ".", with: "_").uppercased()
            logger("PK_WARMUP_IMPORT_\(label)_BEGIN")
            do {
                _ = try Python.attemptImport(name)
                logger("PK_WARMUP_IMPORT_\(label)_DONE")
            } catch {
                logger("PK_WARMUP_IMPORT_\(label)_ERROR: \(error)")
                throw error
            }
        }

        let elapsed = Date().timeIntervalSince(warmupStart)
        logger("PK_WARMUP_IMPORT_CORE_END: \(String(format: "%.2f", elapsed))s")
    }

    private func withGIL<T>(_ operation: () throws -> T) throws -> T {
        if Py_IsInitialized() == 0 {
            Py_Initialize()
        }
        let threadID = pthread_mach_thread_np(pthread_self())
        logger("PK_GIL_REQUEST: thread=\(threadID)")
        guard let state = PyGILState_Ensure() else {
            let missing = PythonSymbolState.missingList().joined(separator: ", ")
            let detail = missing.isEmpty ? "Missing CPython symbols" : "Missing CPython symbols: \(missing)"
            throw PythonInitError.loadFailed(detail)
        }
        logger("PK_GIL_ACQUIRED: thread=\(threadID)")
        defer {
            PyGILState_Release(state)
            logger("PK_GIL_RELEASED: thread=\(threadID)")
        }
        return try operation()
    }

    private func withTimeout<T>(
        operation: String,
        stepTimeout: TimeInterval = 20.0,
        totalTimeout: TimeInterval = 60.0,
        startTime: Date,
        disableTimeouts: Bool = false,
        work: () throws -> T
    ) throws -> T {
        let operationKey = operation.uppercased()
        let runToken = currentRunToken()
        try checkCancellation()
        let elapsed = Date().timeIntervalSince(startTime)
        let timersEnabled = !disableTimeouts

        if timersEnabled && elapsed > totalTimeout {
            throw PythonInitError
                .timeout("Total timeout exceeded (\(elapsed)s > \(totalTimeout)s) during: \(operation)")
        }

        if pythonSetupTracingEnabled() || operationKey == "ENV_SETUP" {
            let configDescription = timersEnabled
                ? "step=\(String(format: "%.0f", stepTimeout))s total=\(String(format: "%.0f", totalTimeout))s"
                : "timeouts=disabled"
            logger("PK_\(operationKey)_CONFIG: \(configDescription)")
        }

        logger("PK_\(operationKey)_START")
        let operationStart = Date()

        // Execute work with a cancellable timeout
        let result: T
        var timeoutTask: Task<Void, Never>?
        if timersEnabled {
            timeoutTask = scheduleTimeout(for: operationKey, seconds: stepTimeout, runToken: runToken)
        }
        defer { timeoutTask?.cancel() }

        do {
            logger("PK_\(operationKey)_GIL_ENTER")
            result = try withGIL {
                logger("PK_\(operationKey)_GIL_ACQUIRED")
                try checkCancellation()
                logger("PK_\(operationKey)_CHECKED_CANCELLATION")
                logger("PK_\(operationKey)_WORK_BEGIN")
                let value = try work()
                logger("PK_\(operationKey)_WORK_END")
                return value
            }
            logger("PK_\(operationKey)_GIL_EXIT")
        } catch is CancellationError {
            let operationElapsed = Date().timeIntervalSince(operationStart)
            logger("PK_\(operationKey)_CANCELLED: \(String(format: "%.2f", operationElapsed))s")
            throw CancellationError()
        } catch {
            let operationElapsed = Date().timeIntervalSince(operationStart)
            logger("PK_\(operationKey)_ERROR: \(error) (\(String(format: "%.2f", operationElapsed))s)")
            throw error
        }

        let operationElapsed = Date().timeIntervalSince(operationStart)
        if timersEnabled, operationElapsed > stepTimeout {
            logger("PK_\(operationKey)_TIMEOUT: \(String(format: "%.2f", operationElapsed))s > \(stepTimeout)s")
            throw PythonInitError.timeout("Step timeout: \(operation) took \(operationElapsed)s > \(stepTimeout)s")
        }

        try checkCancellation()
        logger("PK_\(operationKey)_OK: \(String(format: "%.2f", operationElapsed))s")
        return result
    }

    func runRulesMock(
        inputPath: String,
        outputPath: String,
        reportPath: String,
        debug: Bool,
        cancellationChecker _: @escaping () -> Bool
    ) -> PythonRunOutcome {
        let startTime = Date()
        _ = startNewRunToken()
        logger("PK_RULES_MOCK_START")

        if !PythonRuntime.fastEnvironmentCheck(logger: logger) {
            logger("PK_RULES_MOCK_ERROR: Fast environment check failed")
            return .failure
        }

        do {
            try checkCancellation()
            // Phase 1: Environment setup
            let envSetupStepTimeout = PythonTimeoutOverrides.step(for: "ENV_SETUP", default: 300.0)
            let envSetupTotalTimeout = PythonTimeoutOverrides.total(for: "ENV_SETUP", default: 600.0)
            let envSetupDisableTimeouts = PythonTimeoutOverrides.disable(for: "ENV_SETUP")
            let py_os = try withTimeout(
                operation: "env_setup",
                stepTimeout: envSetupStepTimeout,
                totalTimeout: envSetupTotalTimeout,
                startTime: startTime,
                disableTimeouts: envSetupDisableTimeouts
            ) {
                logger("PK_ENV_SETUP_IMPORT_OS_BEGIN")
                let module = try Python.attemptImport("os")
                logger("PK_ENV_SETUP_IMPORT_OS_DONE")
                return module
            }
            logger("PK_ENV_SETUP_ENV_VARS_APPLY")
            syncEmbeddedEnvToPython(py_os)
            py_os.environ["NO_COLOR"] = "1"
            logger("PK_ENV_SETUP_READY")

            // Phase 2: Heavy imports
            let importsStepTimeout = PythonTimeoutOverrides.step(for: "IMPORTS", default: 180.0)
            let importsTotalTimeout = PythonTimeoutOverrides.total(for: "IMPORTS", default: 600.0)
            let importsDisableTimeouts = PythonTimeoutOverrides.disable(for: "IMPORTS")
            try withTimeout(
                operation: "imports",
                stepTimeout: importsStepTimeout,
                totalTimeout: importsTotalTimeout,
                startTime: startTime,
                disableTimeouts: importsDisableTimeouts
            ) {
                _ = try? Python.attemptImport("lxml")
                _ = try? Python.attemptImport("docx")
                return ()
            }

            // Phase 3: Pipeline import
            let pipelineStepTimeout = PythonTimeoutOverrides.step(for: "PIPELINE_IMPORT", default: 180.0)
            let pipelineTotalTimeout = PythonTimeoutOverrides.total(for: "PIPELINE_IMPORT", default: 600.0)
            let pipelineDisableTimeouts = PythonTimeoutOverrides.disable(for: "PIPELINE_IMPORT")
            let pipeline = try withTimeout(
                operation: "pipeline_import",
                stepTimeout: pipelineStepTimeout,
                totalTimeout: pipelineTotalTimeout,
                startTime: startTime,
                disableTimeouts: pipelineDisableTimeouts
            ) {
                try Python.attemptImport("marcut.pipeline")
            }

            try checkCancellation()
            // Phase 4: Processing
            let processingStepTimeout = PythonTimeoutOverrides.step(for: "PROCESSING", default: 180.0)
            let processingTotalTimeout = PythonTimeoutOverrides.total(for: "PROCESSING", default: 7200.0)
            let processingDisableTimeouts = PythonTimeoutOverrides.disable(for: "PROCESSING")
            let code: Int = try withTimeout(
                operation: "processing",
                stepTimeout: processingStepTimeout,
                totalTimeout: processingTotalTimeout,
                startTime: startTime,
                disableTimeouts: processingDisableTimeouts
            ) {
                try checkCancellation()
                let rawResult = pipeline.run_redaction(
                    input_path: inputPath,
                    output_path: outputPath,
                    report_path: reportPath,
                    mode: "strict",
                    backend: "mock",
                    model_id: "mock",
                    llama_gguf: "",
                    threads: 4,
                    chunk_tokens: 500,
                    overlap: 120,
                    temperature: 0.1,
                    seed: 42,
                    do_qa: true,
                    debug: debug
                )
                // Handle tuple return (code, timings)
                if Bool(Python.isinstance(rawResult, Python.tuple)) == true {
                    return Int(rawResult[0]) ?? 1
                }
                return Int(rawResult) ?? 1
            }

            let totalElapsed = Date().timeIntervalSince(startTime)
            logger("PK_RULES_MOCK_COMPLETE: exit_code=\(code) total=\(String(format: "%.2f", totalElapsed))s")
            return code == 0 ? .success : .failure
        } catch is CancellationError {
            let totalElapsed = Date().timeIntervalSince(startTime)
            logger("PK_RULES_MOCK_CANCELLED total=\(String(format: "%.2f", totalElapsed))s")
            return .cancelled
        } catch {
            let totalElapsed = Date().timeIntervalSince(startTime)
            logger("PK_RULES_MOCK_ERROR: \(error) total=\(String(format: "%.2f", totalElapsed))s")
            if case let PythonError.exception(exc, _) = error,
               let description = String(exc),
               description.contains("KeyboardInterrupt")
            {
                return .cancelled
            }
            return .failure
        }
    }

    func runEnhancedOllama(
        inputPath: String,
        outputPath: String,
        reportPath: String,
        model: String,
        debug: Bool,
        mode: String,
        llmSkipConfidence: Double = 0.95,
        llmConcurrency: Int = 2,
        chunkTokens: Int = 500,
        overlap: Int = 120,
        temperature: Double = 0.1,
        seed: Int = 42,
        processingStepTimeout: TimeInterval? = nil,
        cancellationChecker _: @escaping () -> Bool,
        heartbeat: ((PythonRunnerProgressUpdate) -> Void)? = nil
    ) -> PythonRunOutcome {
        let startTime = Date()
        _ = startNewRunToken()
        let normalizedMode = mode.lowercased()
        let needsOllama = !(["rules", "rules-only", "strict"].contains(normalizedMode))
        logger("PK_ENHANCED_OLLAMA_START: model=\(model) mode=\(normalizedMode) needs_ollama=\(needsOllama)")

        // Skip environment check for rules-only mode
        if needsOllama, !PythonRuntime.fastEnvironmentCheck(logger: logger) {
            let host = PythonRuntime.resolvedOllamaHost()
            logger("PK_ENHANCED_OLLAMA_ERROR: Fast environment check failed host=\(host)")
            return .failure
        }

        do {
            try checkCancellation()
            // Phase 1: Environment setup (configurable timeout)
            let envSetupStepTimeout = PythonTimeoutOverrides.step(for: "ENV_SETUP", default: 300.0)
            let envSetupTotalTimeout = PythonTimeoutOverrides.total(for: "ENV_SETUP", default: 600.0)
            let envSetupDisableTimeouts = PythonTimeoutOverrides.disable(for: "ENV_SETUP")
            let py_os = try withTimeout(
                operation: "env_setup",
                stepTimeout: envSetupStepTimeout,
                totalTimeout: envSetupTotalTimeout,
                startTime: startTime,
                disableTimeouts: envSetupDisableTimeouts
            ) {
                logger("PK_ENV_SETUP_IMPORT_OS_BEGIN")
                let module = try Python.attemptImport("os")
                logger("PK_ENV_SETUP_IMPORT_OS_DONE")
                return module
            }
            logger("PK_ENV_SETUP_ENV_VARS_APPLY")
            syncEmbeddedEnvToPython(py_os)
            let host = PythonRuntime.resolvedOllamaHost()
            py_os.environ["OLLAMA_HOST"] = PythonObject(host)
            py_os.environ["MARCUT_OLLAMA_HOST"] = PythonObject(host)
            logger("PK_ENV_SETUP_RESOLVED_HOST: \(host)")
            py_os.environ["HTTP_PROXY"] = ""
            py_os.environ["HTTPS_PROXY"] = ""
            py_os.environ["ALL_PROXY"] = ""
            py_os.environ["NO_PROXY"] = "127.0.0.1,localhost"
            py_os.environ["http_proxy"] = ""
            py_os.environ["https_proxy"] = ""
            py_os.environ["all_proxy"] = ""
            py_os.environ["no_proxy"] = "127.0.0.1,localhost"
            py_os.environ["NO_COLOR"] = "1"
            logger("PK_ENV_SETUP_READY")

            // Phase 2: Heavy imports
            let importsStepTimeout = PythonTimeoutOverrides.step(for: "IMPORTS", default: 180.0)
            let importsTotalTimeout = PythonTimeoutOverrides.total(for: "IMPORTS", default: 600.0)
            let importsDisableTimeouts = PythonTimeoutOverrides.disable(for: "IMPORTS")
            try withTimeout(
                operation: "imports",
                stepTimeout: importsStepTimeout,
                totalTimeout: importsTotalTimeout,
                startTime: startTime,
                disableTimeouts: importsDisableTimeouts
            ) {
                _ = try? Python.attemptImport("lxml")
                _ = try? Python.attemptImport("docx")
                return ()
            }

            // Phase 3: Pipeline import
            let pipelineStepTimeout = PythonTimeoutOverrides.step(for: "PIPELINE_IMPORT", default: 180.0)
            let pipelineTotalTimeout = PythonTimeoutOverrides.total(for: "PIPELINE_IMPORT", default: 600.0)
            let pipelineDisableTimeouts = PythonTimeoutOverrides.disable(for: "PIPELINE_IMPORT")
            let pipeline = try withTimeout(
                operation: "pipeline_import",
                stepTimeout: pipelineStepTimeout,
                totalTimeout: pipelineTotalTimeout,
                startTime: startTime,
                disableTimeouts: pipelineDisableTimeouts
            ) {
                try Python.attemptImport("marcut.pipeline")
            }

            try checkCancellation()
            // Phase 4: Enhanced processing (longer timeout for LLM)
            let defaultProcessingStepTimeout = PythonTimeoutOverrides.step(for: "PROCESSING", default: 600.0)
            let resolvedProcessingStepTimeout = processingStepTimeout ?? defaultProcessingStepTimeout
            let processingTotalTimeout = max(
                PythonTimeoutOverrides.total(for: "PROCESSING", default: 3600.0),
                resolvedProcessingStepTimeout
            )
            let processingDisableTimeouts = PythonTimeoutOverrides.disable(for: "PROCESSING")
            if !processingDisableTimeouts {
                do {
                    let pyTime = try Python.attemptImport("time")
                    let deadline = (Double(pyTime.monotonic()) ?? 0.0) + resolvedProcessingStepTimeout
                    py_os.environ["MARCUT_PROCESSING_DEADLINE_MONOTONIC"] = PythonObject(String(deadline))
                    logger("PK_PROCESSING_DEADLINE_SET: \(String(format: "%.2f", resolvedProcessingStepTimeout))s")
                } catch {
                    logger("PK_PROCESSING_DEADLINE_ERROR: \(error)")
                }
            } else {
                _ = py_os.environ.pop(PythonObject("MARCUT_PROCESSING_DEADLINE_MONOTONIC"), Python.None)
            }
            defer {
                _ = py_os.environ.pop(PythonObject("MARCUT_PROCESSING_DEADLINE_MONOTONIC"), Python.None)
            }
            let code: Int = try withTimeout(
                operation: "processing",
                stepTimeout: resolvedProcessingStepTimeout,
                totalTimeout: processingTotalTimeout,
                startTime: startTime,
                disableTimeouts: processingDisableTimeouts
            ) {
                try checkCancellation()
                let progressCallback: PythonObject = {
                    guard let heartbeat else { return Python.None }
                    let function = PythonFunction { args, _ in
                        // One channel (bridge schema migration follow-up, issue #96):
                        // every progress-event producer in Python now dispatches through
                        // `progress_callback` with exactly one positional argument, an
                        // already-validated `ProgressEvent` instance -- either the rich
                        // `phase_update` or one of the five mass-event shapes. There is no
                        // more callback-arity-dependent multi-arg shape to fall back to.
                        guard args.count == 1, let event = args.first else {
                            return Python.None
                        }

                        let eventType = event.type.toOptionalString() ?? ""

                        if eventType == "phase_update" {
                            // Rich phase-level update: read attributes directly off the
                            // live PythonObject (no serialization cost -- this is the
                            // infrequent side of the channel, per the maintainer's Option
                            // B decision on issue #96).
                            let identifier = event.phase.toOptionalString()?.nilIfEmptyOrNone()
                            let displayName = event.phase_name.toOptionalString()?.nilIfEmptyOrNone()
                            let phaseProgress = event.phase_progress.toOptionalDouble()
                            let overall = event.overall_progress.toOptionalDouble()
                            let message = event.message.toOptionalString()?.nilIfEmptyOrNone()
                            heartbeat(PythonRunnerProgressUpdate(
                                phaseIdentifier: identifier,
                                phaseDisplayName: displayName,
                                phaseProgress: phaseProgress,
                                overallProgress: overall,
                                message: message
                            ))
                        } else if let message = massEventJSONString(event, type: eventType) {
                            // mass_total/chunk_start/chunk_end/keepalive/token_progress:
                            // reconstruct the small JSON payload from the event's own attributes
                            // (a local, native operation -- not a round trip through
                            // Python's json.dumps) and hand it to the same
                            // `ingestProgressPayload` string-based parser the
                            // subprocess/stdout channel already uses, so there is one
                            // switch, not two, deciding what each event type means.
                            //
                            // `massEventChunkInfo` additionally threads llama.cpp's
                            // chunk_index/total_chunks onto the struct's own chunk/total fields
                            // (issue #96 round-2 fix) -- see its doc comment for why only
                            // llama.cpp's events carry these and why that's necessary for its
                            // heartbeat to survive a slow-but-alive chunk.
                            let chunkInfo = massEventChunkInfo(event, type: eventType)
                            heartbeat(PythonRunnerProgressUpdate(
                                chunk: chunkInfo?.chunk,
                                total: chunkInfo?.total,
                                message: message
                            ))
                        }
                        return Python.None
                    }
                    return PythonObject(function)
                }()
                let rawResult = pipeline.run_redaction(
                    input_path: inputPath,
                    output_path: outputPath,
                    report_path: reportPath,
                    mode: mode,
                    model_id: model,
                    chunk_tokens: chunkTokens,
                    overlap: overlap,
                    temperature: temperature,
                    seed: seed,
                    llm_skip_confidence: llmSkipConfidence,
                    llm_concurrency: llmConcurrency,
                    debug: debug,
                    progress_callback: progressCallback
                )
                // Handle tuple return (code, timings)
                if Bool(Python.isinstance(rawResult, Python.tuple)) == true {
                    return Int(rawResult[0]) ?? 1
                }
                return Int(rawResult) ?? 1
            }

            let totalElapsed = Date().timeIntervalSince(startTime)
            logger("PK_ENHANCED_OLLAMA_COMPLETE: exit_code=\(code) total=\(String(format: "%.2f", totalElapsed))s")
            return code == 0 ? .success : .failure
        } catch is CancellationError {
            let totalElapsed = Date().timeIntervalSince(startTime)
            logger("PK_ENHANCED_OLLAMA_CANCELLED total=\(String(format: "%.2f", totalElapsed))s")
            return .cancelled
        } catch {
            let totalElapsed = Date().timeIntervalSince(startTime)
            if case let PythonError.exception(exc, _) = error {
                let typeName = (exc.__class__.__name__).toOptionalString() ?? "UnknownPythonException"
                let message = exc.toOptionalString() ?? "n/a"
                var tracebackSummary = ""
                if let tracebackModule = try? Python.attemptImport("traceback") {
                    let formatted = tracebackModule.format_exception(exc.__class__, exc, exc.__traceback__)
                    let parts = Array(formatted).compactMap { String($0) }
                    let joined = parts.joined()
                    tracebackSummary = String(joined.prefix(2000))
                }
                logger("PK_ENHANCED_OLLAMA_PYERROR: type=\(typeName) message=\(message) traceback=\(tracebackSummary)")
            }
            logger("PK_ENHANCED_OLLAMA_ERROR: \(error) total=\(String(format: "%.2f", totalElapsed))s")
            if case let PythonError.exception(exc, _) = error,
               let description = String(exc),
               description.contains("KeyboardInterrupt")
            {
                return .cancelled
            }
            return .failure
        }
    }

    private func scheduleTimeout(for operationKey: String, seconds: TimeInterval,
                                 runToken: UUID) -> Task<Void, Never>?
    {
        guard seconds > 0 else { return nil }
        // Capture handler to avoid Sendable warnings
        let handler = self.handleTimeoutTrigger
        return Task.detached {
            do {
                try await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
                try Task.checkCancellation()
                await MainActor.run {
                    handler(operationKey, runToken)
                }
            } catch {
                // If the task was cancelled or sleep failed, just exit.
            }
        }
    }

    private func handleTimeoutTrigger(_ operationKey: String, _ runToken: UUID) {
        guard isActiveRunToken(runToken) else {
            logger("PK_\(operationKey)_TIMEOUT_IGNORED: stale run")
            return
        }
        logger("PK_\(operationKey)_TIMEOUT_TRIGGER")
        cancelCurrentOperation(source: "timeout_\(operationKey)")
    }

    func runEnhancedOllamaWithProgress(
        inputPath: String,
        outputPath: String,
        reportPath: String,
        model: String,
        debug: Bool,
        mode: String,
        llmSkipConfidence: Double = 0.95,
        llmConcurrency: Int = 2,
        chunkTokens: Int = 500,
        overlap: Int = 120,
        temperature: Double = 0.1,
        seed: Int = 42,
        processingStepTimeout: TimeInterval? = nil,
        cancellationChecker: @escaping () -> Bool
    ) -> (stream: AsyncStream<PythonRunnerProgressUpdate>, result: Task<PythonRunOutcome, Never>) {
        let streamContinuation = AsyncStream<PythonRunnerProgressUpdate>.makeStream()

        // Outer bridge-level watchdog bound (see `PythonBridgeError`): generous enough to sit
        // well above every inner phase timeout this call could legitimately take (env setup +
        // imports + pipeline import + the configured/default processing step), plus a grace
        // period for the existing interrupt-based cancellation to unwind on its own first. Only
        // fires for a call the inner mechanism truly could not unstick.
        let enhancedWatchdogTimeout = Self.watchdogTimeout(
            for: "ENHANCED_OLLAMA",
            default: {
                let baseline = processingStepTimeout ?? PythonTimeoutOverrides.step(for: "PROCESSING", default: 600.0)
                let setupBudget = PythonTimeoutOverrides.total(for: "ENV_SETUP", default: 600.0)
                    + PythonTimeoutOverrides.total(for: "IMPORTS", default: 600.0)
                    + PythonTimeoutOverrides.total(for: "PIPELINE_IMPORT", default: 600.0)
                let grace = PythonTimeoutOverrides.watchdog(for: "ENHANCED_OLLAMA_GRACE", default: 120.0)
                return baseline + setupBudget + grace
            }()
        )

        // Run processing off the main actor to avoid UI blocking
        let processingTask = Task.detached(priority: .userInitiated) { [weak self] in
            guard let self else { return PythonRunOutcome.failure }
            let outcome: PythonRunOutcome
            do {
                outcome = try self.worker.performWithWatchdog(
                    timeout: enhancedWatchdogTimeout,
                    operation: "enhanced_ollama"
                ) {
                    self.externalCancellationChecker = cancellationChecker
                    defer {
                        self.externalCancellationChecker = nil
                        self.clearCancellationRequest()
                    }
                    return self.runEnhancedOllama(
                        inputPath: inputPath,
                        outputPath: outputPath,
                        reportPath: reportPath,
                        model: model,
                        debug: debug,
                        mode: mode,
                        llmSkipConfidence: llmSkipConfidence,
                        llmConcurrency: llmConcurrency,
                        chunkTokens: chunkTokens,
                        overlap: overlap,
                        temperature: temperature,
                        seed: seed,
                        processingStepTimeout: processingStepTimeout,
                        cancellationChecker: cancellationChecker,
                        heartbeat: { update in
                            DebugLogger.shared.log(
                                "💓 Heartbeat called: phase=\(update.phaseIdentifier ?? "n/a") progress=\(String(format: "%.2f", update.phaseProgress ?? -1)) chunk=\(update.chunk ?? -1)/\(update.total ?? -1) msg=\(update.message ?? "nil")",
                                component: "PythonKitBridge"
                            )
                            streamContinuation.continuation.yield(update)
                        }
                    )
                }
            } catch let stallError as PythonBridgeError {
                self.logger("PK_ENHANCED_OLLAMA_WATCHDOG_STALL: \(stallError)")
                streamContinuation.continuation.finish()
                return .stalled
            } catch {
                self.logger("PK_ENHANCED_OLLAMA_EXCEPTION: \(error)")
                streamContinuation.continuation.finish()
                return .failure
            }

            streamContinuation.continuation.finish()
            return outcome
        }

        return (stream: streamContinuation.stream, result: processingTask)
    }

    func runRulesWithProgress(
        inputPath: String,
        outputPath: String,
        reportPath: String,
        debug: Bool,
        cancellationChecker: @escaping () -> Bool
    ) -> (stream: AsyncStream<(chunk: Int, total: Int, message: String?)>, result: Task<PythonRunOutcome, Never>) {
        let streamContinuation = AsyncStream<(chunk: Int, total: Int, message: String?)>.makeStream()

        // Run processing on background thread to avoid blocking UI
        let processingTask = Task.detached(priority: .userInitiated) { [weak self] in
            guard let self else { return PythonRunOutcome.failure }
            // Simulated progress for deterministic mode
            let totalSteps = 5
            for step in 1 ... totalSteps {
                if cancellationChecker() {
                    streamContinuation.continuation.finish()
                    return .cancelled
                }
                let message = step == totalSteps ? "Finalizing rules-based redaction..." : "Applying redaction rules..."
                streamContinuation.continuation.yield((chunk: step, total: totalSteps, message: message))
                try? await Task.sleep(nanoseconds: 200_000_000)
            }

            // Same outer watchdog rationale as the enhanced/Ollama path above, sized against
            // the rules-mock pipeline's own (larger, deterministic) phase timeout defaults.
            let rulesWatchdogTimeout = Self.watchdogTimeout(
                for: "RULES_MOCK",
                default: {
                    let setupBudget = PythonTimeoutOverrides.total(for: "ENV_SETUP", default: 600.0)
                        + PythonTimeoutOverrides.total(for: "IMPORTS", default: 600.0)
                        + PythonTimeoutOverrides.total(for: "PIPELINE_IMPORT", default: 600.0)
                        + PythonTimeoutOverrides.total(for: "PROCESSING", default: 7200.0)
                    let grace = PythonTimeoutOverrides.watchdog(for: "RULES_MOCK_GRACE", default: 120.0)
                    return setupBudget + grace
                }()
            )

            let outcome: PythonRunOutcome
            do {
                outcome = try self.worker.performWithWatchdog(timeout: rulesWatchdogTimeout, operation: "rules_mock") {
                    self.externalCancellationChecker = cancellationChecker
                    defer {
                        self.externalCancellationChecker = nil
                        self.clearCancellationRequest()
                    }
                    return self.runRulesMock(
                        inputPath: inputPath,
                        outputPath: outputPath,
                        reportPath: reportPath,
                        debug: debug,
                        cancellationChecker: cancellationChecker
                    )
                }
            } catch let stallError as PythonBridgeError {
                self.logger("PK_RULES_WATCHDOG_STALL: \(stallError)")
                streamContinuation.continuation.finish()
                return .stalled
            } catch {
                self.logger("PK_RULES_EXCEPTION: \(error)")
                streamContinuation.continuation.finish()
                return .failure
            }

            streamContinuation.continuation.finish()
            return outcome
        }

        return (stream: streamContinuation.stream, result: processingTask)
    }

    /// Caps the payload we decode in memory. A report larger than this is left
    /// on disk for `MetadataInventoryStore` to load lazily off the main actor
    /// (plan risk R8), so a media-heavy batch never materializes several
    /// multi-megabyte inventories at once.
    static let inlineInventoryDecodeLimit = 8 * 1024 * 1024

    /// Decodes a report JSON string into the bridge result, off the Python
    /// worker's GIL/watchdog closure (the closure only marshals the string out).
    /// Thin wrapper around `MetadataInventoryBridgeResult.decodingMetadataPayload`
    /// (F6), which is the piece actually doing the work -- extracted onto the
    /// result type itself so it can be unit-tested without a live Python
    /// worker/GIL.
    private func decodeMetadataPayload(
        jsonString: String,
        success: Bool,
        error: String?,
        jsonPath: String?,
        htmlPath: String?,
        context: String
    ) -> MetadataInventoryBridgeResult {
        MetadataInventoryBridgeResult.decodingMetadataPayload(
            jsonString: jsonString,
            success: success,
            error: error,
            jsonPath: jsonPath,
            htmlPath: htmlPath,
            context: context,
            inlineDecodeLimit: Self.inlineInventoryDecodeLimit,
            log: logger
        )
    }

    /// Scrub metadata only - no rules or LLM redaction
    /// This is a fast operation that uses the Python pipeline's scrub_metadata_only function
    /// `includeInventoryV2Flags` scopes `MARCUT_INVENTORY_V2`/`MARCUT_ENABLE_DEEP_EXPLORER`/
    /// `MARCUT_METADATA_ONLY` to this one call, via `extraEnv` (N1) -- never through the
    /// process-global environment. `true` for the metadata-scrub-only entry point
    /// (`ProcessRunner.scrubDocumentMetadataOnly`), which wants the v2 inventory and its
    /// deep-explorer part exports; `false` for the share ("final redacted copy") entry point
    /// (`DocumentShareService.shareFinalRedactedCopy`), which calls this same Python function
    /// but must never trigger `pipeline.py`'s `forensic_explorer/pre_scrub/` byte-for-byte copy
    /// of the unredacted source next to the user's output -- a privacy leak neither the redact
    /// nor the share path may trigger. This is a call-site parameter rather than a hardcoded
    /// default specifically because both callers share this one bridge method.
    func scrubMetadataOnlyAsync(
        inputPath: String,
        outputPath: String,
        includeInventoryV2Flags: Bool
    ) async throws -> MetadataInventoryBridgeResult {
        let startTime = Date()
        logger("PK_METADATA_SCRUB_START: \(inputPath)")
        // O2: the two inventory-v2 keys come from `ProcessRunner.inventoryV2EnvironmentKeys`
        // (that array was previously kept only for tests/comments to enumerate, with no
        // production reader) so this literal cannot drift from the one below in
        // `inspectMetadataAsync` or from what the shared name list documents.
        let extraEnv: [String: String] = includeInventoryV2Flags
            ? Dictionary(
                uniqueKeysWithValues: ProcessRunner.inventoryV2EnvironmentKeys.map { ($0, "1") }
            ).merging(["MARCUT_METADATA_ONLY": "1"]) { _, new in new }
            : [:]

        // Perform Python call on worker thread, bounded by the bridge-level watchdog (see
        // `PythonBridgeError`) -- this is a fast, deterministic, non-LLM operation, so a
        // generous-but-finite bound is enough to catch a genuine hang without false positives.
        //
        // The closure marshals the report out as a JSON *string* only; decoding happens
        // after it returns, so neither the GIL nor the watchdog budget is spent on it.
        let scrubWatchdogTimeout = Self.watchdogTimeout(for: "METADATA_SCRUB", default: 120.0)
        let raw: (success: Bool, error: String?, json: String) = try worker.performWithWatchdog(
            timeout: scrubWatchdogTimeout,
            operation: "metadata_scrub"
        ) { [logger, self] in
            guard let state = PyGILState_Ensure() else {
                let missing = PythonSymbolState.missingList().joined(separator: ", ")
                let detail = missing.isEmpty ? "Missing CPython symbols" : "Missing CPython symbols: \(missing)"
                throw PythonInitError.loadFailed(detail)
            }
            defer { PyGILState_Release(state) }

            let signalStatus = PyErr_CheckSignals()
            if signalStatus != 0 {
                PyErr_Clear()
                logger("PK_METADATA_SCRUB_SIGNAL_CLEARED")
            } else {
                PyErr_Clear()
            }

            do {
                let py_os = try Python.attemptImport("os")
                self.syncEmbeddedEnvToPython(py_os, extraEnv: extraEnv)
                let pipeline = try Python.attemptImport("marcut.pipeline")
                let rawResult = try pipeline.scrub_metadata_only.throwing.dynamicallyCall(
                    withKeywordArguments: [
                        "input_path": inputPath,
                        "output_path": outputPath,
                        "debug": false,
                    ]
                )

                // Parse tuple result (success: bool, error: str, report: dict). The report is
                // validated in Python (report_schema.MetadataScrubPayload) before the tuple is
                // returned; here it is only serialized (step 3 of
                // docs/design/bridge_schema_migration.md).
                if Bool(Python.isinstance(rawResult, Python.tuple)) == true {
                    let success = Bool(rawResult[0]) == true
                    let errorMsg = String(rawResult[1]) ?? ""
                    var jsonString = ""
                    let pyReport = rawResult[2]
                    if Bool(Python.isinstance(pyReport, Python.dict)) == true {
                        let json = try Python.attemptImport("json")
                        // Human-readable and key-ordered on disk (F8), matching Python's own
                        // `report.write_json_file` (`json.dumps(data, indent=2, sort_keys=True)`)
                        // rather than the compact, insertion-ordered default -- this is the
                        // `scrub_metadata_only` path, whose bytes the Swift side writes verbatim
                        // to the scrub-report file (`ProcessRunner.scrubDocumentMetadataOnly`).
                        jsonString = String(json.dumps(pyReport, indent: 2, sort_keys: true)) ?? ""
                    }
                    return (success, errorMsg.isEmpty ? nil : errorMsg, jsonString)
                }
                return (false, "Unexpected result from Python", "")
            } catch {
                logger("PK_METADATA_SCRUB_PYTHON_ERROR: \(error)")
                return (false, "Python error: \(error)", "")
            }
        }

        // `scrub_metadata_only` returns its report without writing a file -- the caller
        // writes `rawJSON` -- so there is no `jsonPath` to hand back here.
        let result = decodeMetadataPayload(
            jsonString: raw.json,
            success: raw.success,
            error: raw.error,
            jsonPath: nil,
            htmlPath: nil,
            context: "metadata_scrub"
        )

        let totalElapsed = Date().timeIntervalSince(startTime)
        if result.success {
            logger("PK_METADATA_SCRUB_OK total=\(String(format: "%.2f", totalElapsed))s")
            if let summary = result.summary {
                let cleaned = summary.totalCleaned ?? 0
                let preserved = summary.totalPreserved ?? 0
                let unchanged = summary.totalUnchanged ?? 0
                logger("PK_METADATA_REPORT: cleaned=\(cleaned) preserved=\(preserved) unchanged=\(unchanged)")
            }
            if let inventory = result.inventory {
                logger(
                    "PK_INVENTORY: v\(inventory.inventoryVersion) mode=\(inventory.mode.rawValue) "
                        + "observations=\(inventory.observations.count)"
                )
            }
        } else {
            logger("PK_METADATA_SCRUB_FAILED: \(result.error ?? "Unknown") total=\(String(format: "%.2f", totalElapsed))s")
        }

        return result
    }

    /// Inspect a document's metadata without modifying it (Python's
    /// `metadata_report_only`, the `marcut inspect` path). Writes the JSON report
    /// at `reportPath` and, unless Python was told otherwise, an HTML sibling.
    ///
    /// Always sets `MARCUT_INVENTORY_V2`/`MARCUT_ENABLE_DEEP_EXPLORER` via `extraEnv` (N1),
    /// scoped to this one call -- inspect has exactly one caller
    /// (`ProcessRunner.generateMetadataReport`) and it always wants the v2 inventory and its
    /// deep-explorer part exports, so unlike `scrubMetadataOnlyAsync` there is no call site
    /// that needs to opt out.
    /// Coverage gap E: `pipeline.apply_batch_lineage(report_paths)`. Re-reads the
    /// reports a batch just wrote, compares their correlation ids, and rewrites each
    /// report (and its HTML twin) with a `lineage` section. Nothing is stored
    /// anywhere else. Never throws: a failure comes back in the result.
    func applyBatchLineageAsync(reportPaths: [String]) async -> BatchLineageResult {
        guard reportPaths.count >= 2 else { return .notRun }
        logger("PK_BATCH_LINEAGE_START: \(reportPaths.count) report(s)")
        let timeout = Self.watchdogTimeout(for: "BATCH_LINEAGE", default: 120.0)
        do {
            let raw: (success: Bool, error: String?, batchID: String, rewritten: [String], skipped: [String]) =
                try worker.performWithWatchdog(timeout: timeout, operation: "batch_lineage") { [logger] in
                    guard let state = PyGILState_Ensure() else {
                        throw PythonInitError.loadFailed("Missing CPython symbols")
                    }
                    defer { PyGILState_Release(state) }
                    PyErr_Clear()
                    do {
                        let pipeline = try Python.attemptImport("marcut.pipeline")
                        let rawResult = try pipeline.apply_batch_lineage.throwing.dynamicallyCall(
                            withArguments: [PythonObject(reportPaths)]
                        )
                        guard Bool(Python.isinstance(rawResult, Python.tuple)) == true else {
                            return (false, "Unexpected result from Python", "", [], [])
                        }
                        let success = Bool(rawResult[0]) == true
                        let errorMsg = String(rawResult[1]) ?? ""
                        let summary = rawResult[2]
                        let batchID = String(summary["batch_id"]) ?? ""
                        let rewritten = (Array(summary["rewritten"]) ?? []).compactMap { String($0) }
                        let skipped = (Array(summary["skipped"]) ?? []).compactMap { String($0["path"]) }
                        return (success, errorMsg.isEmpty ? nil : errorMsg, batchID, rewritten, skipped)
                    } catch {
                        logger("PK_BATCH_LINEAGE_PYTHON_ERROR: \(error)")
                        return (false, "Python error: \(error)", "", [], [])
                    }
                }
            logger("PK_BATCH_LINEAGE_DONE success=\(raw.success) rewritten=\(raw.rewritten.count) skipped=\(raw.skipped.count)")
            return BatchLineageResult(
                success: raw.success, error: raw.error,
                batchID: raw.batchID.isEmpty ? nil : raw.batchID,
                rewritten: raw.rewritten, skipped: raw.skipped
            )
        } catch {
            logger("PK_BATCH_LINEAGE_ERROR: \(error)")
            return BatchLineageResult(success: false, error: "\(error)", batchID: nil, rewritten: [], skipped: [])
        }
    }

    func inspectMetadataAsync(
        inputPath: String,
        reportPath: String
    ) async throws -> MetadataInventoryBridgeResult {
        logger("PK_METADATA_REPORT_START: \(inputPath)")
        // O2: see the matching comment in `scrubMetadataOnlyAsync` -- both literals build
        // from `ProcessRunner.inventoryV2EnvironmentKeys` rather than repeating the two key
        // strings a second time.
        let extraEnv: [String: String] = Dictionary(
            uniqueKeysWithValues: ProcessRunner.inventoryV2EnvironmentKeys.map { ($0, "1") }
        )

        // Same bridge-level watchdog rationale as `scrubMetadataOnlyAsync` above, and the
        // same string-out/decode-after split.
        let reportWatchdogTimeout = Self.watchdogTimeout(for: "METADATA_REPORT", default: 120.0)
        let raw: (success: Bool, error: String?, json: String, jsonPath: String, htmlPath: String) =
            try worker.performWithWatchdog(
                timeout: reportWatchdogTimeout,
                operation: "metadata_report"
            ) { [logger, self] in
                guard let state = PyGILState_Ensure() else {
                    let missing = PythonSymbolState.missingList().joined(separator: ", ")
                    let detail = missing.isEmpty ? "Missing CPython symbols" : "Missing CPython symbols: \(missing)"
                    throw PythonInitError.loadFailed(detail)
                }
                defer { PyGILState_Release(state) }

                let signalStatus = PyErr_CheckSignals()
                if signalStatus != 0 {
                    PyErr_Clear()
                    logger("PK_METADATA_REPORT_SIGNAL_CLEARED")
                } else {
                    PyErr_Clear()
                }

                do {
                    let py_os = try Python.attemptImport("os")
                    self.syncEmbeddedEnvToPython(py_os, extraEnv: extraEnv)
                    let pipeline = try Python.attemptImport("marcut.pipeline")
                    let rawResult = try pipeline.metadata_report_only.throwing.dynamicallyCall(
                        withKeywordArguments: [
                            "input_path": inputPath,
                            "report_path": reportPath,
                            "debug": false,
                        ]
                    )

                    if Bool(Python.isinstance(rawResult, Python.tuple)) == true {
                        let success = Bool(rawResult[0]) == true
                        let errorMsg = String(rawResult[1]) ?? ""
                        var jsonString = ""
                        let pyReport = rawResult[2]
                        if Bool(Python.isinstance(pyReport, Python.dict)) == true {
                            let json = try Python.attemptImport("json")
                            // Human-readable and key-ordered (F8), matching Python's own
                            // `report.write_json_file` (`json.dumps(data, indent=2,
                            // sort_keys=True)`) -- `metadata_report_only` already wrote the
                            // on-disk report itself at `report_path` with that same formatting,
                            // so this keeps the in-memory copy `decodeMetadataPayload` works
                            // from consistent with it rather than a second, differently-shaped
                            // serialization of the same dict.
                            jsonString = String(json.dumps(pyReport, indent: 2, sort_keys: true)) ?? ""
                        }
                        return (
                            success,
                            errorMsg.isEmpty ? nil : errorMsg,
                            jsonString,
                            String(rawResult[3]) ?? "",
                            String(rawResult[4]) ?? ""
                        )
                    }
                    return (false, "Unexpected result from Python", "", "", "")
                } catch {
                    logger("PK_METADATA_REPORT_PYTHON_ERROR: \(error)")
                    return (false, "Python error: \(error)", "", "", "")
                }
            }

        let result = decodeMetadataPayload(
            jsonString: raw.json,
            success: raw.success,
            error: raw.error,
            jsonPath: raw.jsonPath.isEmpty ? nil : raw.jsonPath,
            htmlPath: raw.htmlPath.isEmpty ? nil : raw.htmlPath,
            context: "metadata_report"
        )

        if result.success {
            logger("PK_METADATA_REPORT_OK path=\(reportPath)")
            if let inventory = result.inventory {
                logger(
                    "PK_INVENTORY: v\(inventory.inventoryVersion) mode=\(inventory.mode.rawValue) "
                        + "observations=\(inventory.observations.count)"
                )
            }
        } else {
            logger("PK_METADATA_REPORT_FAILED: \(result.error ?? "Unknown")")
        }

        return result
    }

    /// Generate HTML for an existing scrub/metadata JSON report
    func generateScrubHTML(from jsonPath: String) async -> String? {
        do {
            // Same bridge-level watchdog rationale as the metadata paths above.
            let htmlWatchdogTimeout = Self.watchdogTimeout(for: "GENERATE_SCRUB_HTML", default: 60.0)
            let htmlPath: String = try worker.performWithWatchdog(
                timeout: htmlWatchdogTimeout,
                operation: "generate_scrub_html"
            ) { [logger] in
                guard let state = PyGILState_Ensure() else {
                    let missing = PythonSymbolState.missingList().joined(separator: ", ")
                    let detail = missing.isEmpty ? "Missing CPython symbols" : "Missing CPython symbols: \(missing)"
                    throw PythonInitError.loadFailed(detail)
                }
                defer { PyGILState_Release(state) }

                do {
                    let reportHTML = try Python.attemptImport("marcut.report_html")
                    let generated = try reportHTML.generate_report_from_json_file.throwing.dynamicallyCall(
                        withKeywordArguments: ["json_path": jsonPath]
                    )
                    return String(generated) ?? ""
                } catch {
                    logger("PK_GENERATE_SCRUB_HTML_PYTHON_ERROR: \(error)")
                    return ""
                }
            }
            return htmlPath.isEmpty ? nil : htmlPath
        } catch {
            logger("PK_GENERATE_SCRUB_HTML_FAILED: \(error)")
            return nil
        }
    }
}
