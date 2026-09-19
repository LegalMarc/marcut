import Foundation
import Security

/// Permanent destruction of a report and everything written beside it.
///
/// Extracted verbatim from `ReportViewer` (`secureEraseFile`, `secureEraseDirectory`,
/// `cleanupBinaryExportsDirectory`, `secureRandomData`) so the HTML report viewer and
/// the native Metadata Explorer (S2) burn identically -- same overwrite, same set of
/// files, same confirmation copy. The explorer additionally evicts the store record
/// and clears the row's inventory headers, which is its own concern and stays in the
/// view model.
///
/// "Secure" here means one pass of cryptographic random bytes over the file's length
/// before unlinking. On a copy-on-write filesystem (APFS) that does not guarantee the
/// original blocks are gone; it is the same best effort the report viewer has always
/// made, kept identical rather than silently upgraded or downgraded in this move.
enum ReportBurner {
    /// Overwrites a regular file with random bytes and removes it. A file that does
    /// not exist is not an error -- burning is idempotent, and the HTML/JSON pair is
    /// routinely half-present.
    static func secureEraseFile(at url: URL) throws {
        let fm = FileManager.default
        guard fm.fileExists(atPath: url.path) else { return }
        let attributes = try fm.attributesOfItem(atPath: url.path)
        let fileSize = (attributes[.size] as? NSNumber)?.intValue ?? 0
        if fileSize > 0 {
            let handle = try FileHandle(forWritingTo: url)
            defer { try? handle.close() }
            var remaining = fileSize
            let chunkSize = 1024 * 1024
            while remaining > 0 {
                let size = min(chunkSize, remaining)
                let data = secureRandomData(count: size)
                try handle.write(contentsOf: data)
                remaining -= size
            }
            try? handle.synchronize()
        }
        try fm.removeItem(at: url)
    }

    /// Erases every regular file under `url` (recursively) and then removes the
    /// directory. Never throws: a directory that is absent, or a single file that
    /// resists erasure, must not abort the rest of a burn.
    static func secureEraseDirectory(at url: URL) {
        let fm = FileManager.default
        var isDirectory: ObjCBool = false
        guard fm.fileExists(atPath: url.path, isDirectory: &isDirectory), isDirectory.boolValue else {
            return
        }
        if let enumerator = fm.enumerator(
            at: url,
            includingPropertiesForKeys: [.isRegularFileKey],
            options: [],
            errorHandler: nil
        ) {
            for case let fileURL as URL in enumerator {
                let isRegular = (try? fileURL.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile ?? false
                if isRegular {
                    try? secureEraseFile(at: fileURL)
                }
            }
        }
        try? fm.removeItem(at: url)
    }

    /// Removes the report's `binaries/` directory only once it is empty -- the
    /// exported files themselves are erased individually from the report's own
    /// manifest, so a leftover file here is one this burn did not know about and
    /// must not delete blind.
    static func cleanupBinaryExportsDirectory(for jsonURL: URL) {
        let binariesDir = jsonURL
            .deletingLastPathComponent()
            .appendingPathComponent("binaries", isDirectory: true)
        let fm = FileManager.default
        var isDirectory: ObjCBool = false
        guard fm.fileExists(atPath: binariesDir.path, isDirectory: &isDirectory),
              isDirectory.boolValue
        else {
            return
        }
        if let contents = try? fm.contentsOfDirectory(at: binariesDir, includingPropertiesForKeys: nil),
           contents.isEmpty
        {
            try? fm.removeItem(at: binariesDir)
        }
    }

    /// The `forensic_explorer/<label>/` export tree `_build_scrub_report` writes
    /// beside the report when deep-explorer mode is on. Burned with the report,
    /// since it is a byte-for-byte copy of the source document's parts.
    static func secureEraseForensicExplorerDirectory(besideReportAt url: URL) {
        secureEraseDirectory(
            at: url.deletingLastPathComponent().appendingPathComponent("forensic_explorer", isDirectory: true)
        )
    }

    /// The HTML and JSON siblings of a report URL that actually exist on disk.
    static func reportRelatedFiles(for url: URL) -> [URL] {
        let baseURL = url.deletingPathExtension()
        var candidates = [baseURL.appendingPathExtension("html"), baseURL.appendingPathExtension("json")]
        let ext = url.pathExtension.lowercased()
        if ext == "html" || ext == "json" {
            candidates.append(url)
        }
        return Array(Set(candidates)).filter { FileManager.default.fileExists(atPath: $0.path) }
    }

    private static func secureRandomData(count: Int) -> Data {
        var buffer = [UInt8](repeating: 0, count: count)
        let status = SecRandomCopyBytes(kSecRandomDefault, buffer.count, &buffer)
        if status != errSecSuccess {
            var generator = SystemRandomNumberGenerator()
            for i in 0 ..< buffer.count {
                buffer[i] = UInt8.random(in: 0 ... 255, using: &generator)
            }
        }
        return Data(buffer)
    }
}
