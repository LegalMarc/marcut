import Darwin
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
/// Typed decode target for one entry of the on-disk report's `binary_exports`/
/// `large_exports` arrays, written by `pipeline.py`'s "STRUCTURED BINARY EXPORT" block
/// (`export_entry`) and declared as `Optional[List[Dict[str, Any]]]` on `ScrubReport`
/// (`report_schema.py`). Only `path` is read here, and this reader treats report
/// content as attacker-influenceable, so only `path` is decoded: `JSONDecoder` fails
/// the whole array when any single element is missing a required key, and requiring
/// fields this file never uses would let one malformed/older entry blank out every
/// other export in the array. `report_html.py`'s own reader of this same data treats
/// `name`/`type`/`size` as optional for the same reason (`binary.get('name', '')`,
/// etc.). `Decodable` already ignores unknown keys, so the shape is free to grow.
struct BinaryExportEntry: Decodable {
    let path: String
}

/// Container for the two optional export arrays a report may carry. `pipeline.py`
/// only sets `report["binary_exports"]`/`report["large_exports"]` when the
/// corresponding list is non-empty (`if binary_exports: report["binary_exports"] =
/// binary_exports`), so a report with no exports of a given kind omits the key
/// entirely rather than writing `[]`.
struct BinaryExportManifest: Decodable {
    let binaryExports: [BinaryExportEntry]?
    let largeExports: [BinaryExportEntry]?

    enum CodingKeys: String, CodingKey {
        case binaryExports = "binary_exports"
        case largeExports = "large_exports"
    }
}

enum ReportBurner {
    /// Overwrites a regular file with random bytes and removes it. A file that does
    /// not exist is not an error -- burning is idempotent, and the HTML/JSON pair is
    /// routinely half-present.
    ///
    /// A symlink is never opened for writing: `FileHandle(forWritingTo:)` follows a
    /// symlink to its target, so a symlink planted inside a report directory (whose
    /// name a burn otherwise trusts unconditionally) could overwrite an arbitrary
    /// file outside it while leaving the intended target byte-for-byte untouched.
    /// The symlink itself is still removed, so the burn stays idempotent and the
    /// report directory still ends up empty.
    ///
    /// Two residual limits a caller must know about, neither of them fixable from
    /// here:
    ///
    /// - **Hard links.** A hard link is indistinguishable from "the file" -- it is
    ///   a second name for the same inode, it passes the regular-file check, and
    ///   overwriting through either name writes the one shared inode, so the bytes
    ///   are destroyed for every name at once. That is the *opposite* of a leak
    ///   when the link is inside the report directory, and a destructive surprise
    ///   when it is not: a link planted elsewhere (or a user's own link to the
    ///   report) means a burn overwrites a file outside the report tree. So a file
    ///   whose link count is above one is unlinked *without* being overwritten:
    ///   this burn drops the report's name for the data, and the remaining
    ///   name(s) -- which this code neither owns nor can see -- keep it. The data
    ///   itself therefore survives the burn, which the `linkCount` check makes
    ///   explicit rather than accidental.
    /// - **Check-then-open (TOCTOU).** The symlink/regular-file test above reads
    ///   the path, and `FileHandle(forWritingTo:)` re-resolves it: anything that
    ///   can write to the report directory between the two can swap the entry for
    ///   a symlink and redirect the overwrite. The link-count test below is taken
    ///   from `fstat` on the *opened descriptor* rather than from the path, so it
    ///   at least describes the file actually being written. Closing the window
    ///   entirely needs `O_NOFOLLOW` on an `open(2)` this API does not expose;
    ///   report directories are app-owned, which is what makes that acceptable.
    static func secureEraseFile(at url: URL) throws {
        let fm = FileManager.default
        let values = try? url.resourceValues(forKeys: [.isSymbolicLinkKey, .isRegularFileKey])
        guard fm.fileExists(atPath: url.path, isDirectory: nil) || values?.isSymbolicLink == true else { return }
        if values?.isSymbolicLink == true {
            try? fm.removeItem(at: url)
            return
        }
        guard values?.isRegularFile != false else {
            // Not a regular file (e.g. a directory, device, or socket handed to us
            // by mistake) -- never open it for writing.
            try? fm.removeItem(at: url)
            return
        }
        let attributes = try fm.attributesOfItem(atPath: url.path)
        let fileSize = (attributes[.size] as? NSNumber)?.intValue ?? 0
        if fileSize > 0 {
            let handle = try FileHandle(forWritingTo: url)
            defer { try? handle.close() }
            var status = stat()
            if fstat(handle.fileDescriptor, &status) == 0, status.st_nlink > 1 {
                // Shared inode: overwriting here would destroy data reachable under
                // a name this burn does not own. Drop our name only (see the doc
                // comment's hard-link note).
                try? handle.close()
                try fm.removeItem(at: url)
                return
            }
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
    ///
    /// A symlinked entry is unlinked, never followed: `FileManager.enumerator`
    /// reports symlinks themselves (it does not silently resolve them), but the
    /// `isRegularFileKey` check used to gate erasure did nothing to stop the
    /// enumerator descending into a symlinked *directory*, which would walk and
    /// erase files outside the report tree entirely. `.producesRelativePathURLs`
    /// aside, the fix is to test `isSymbolicLinkKey` up front and, for a symlinked
    /// directory, skip its contents (`enumerator.skipDescendants()`) rather than
    /// recurse through it.
    static func secureEraseDirectory(at url: URL) {
        let fm = FileManager.default
        var isDirectory: ObjCBool = false
        guard fm.fileExists(atPath: url.path, isDirectory: &isDirectory), isDirectory.boolValue else {
            return
        }
        if let enumerator = fm.enumerator(
            at: url,
            includingPropertiesForKeys: [.isRegularFileKey, .isSymbolicLinkKey, .isDirectoryKey],
            options: [],
            errorHandler: nil
        ) {
            for case let fileURL as URL in enumerator {
                let resourceValues = try? fileURL.resourceValues(
                    forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .isDirectoryKey]
                )
                if resourceValues?.isSymbolicLink == true {
                    try? fm.removeItem(at: fileURL)
                    if resourceValues?.isDirectory == true {
                        enumerator.skipDescendants()
                    }
                    continue
                }
                let isRegular = resourceValues?.isRegularFile ?? false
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

    /// Removes a report this app itself just superseded, without the secure-erase
    /// overwrite.
    ///
    /// F8: pressing Re-inspect again in a Verification window registers a fresh
    /// `.postScrubInspect` record over the old one, and the previous run's temporary
    /// report JSON and HTML were simply orphaned in the temp directory -- files that
    /// can contain original document text, left behind with nothing pointing at
    /// them. This is a plain delete, not `secureEraseFile(at:)`: a burn is the user
    /// saying "destroy this", where the overwrite is the point, whereas this is
    /// ordinary housekeeping of a file the app wrote seconds ago and has replaced.
    /// Overwriting on every re-inspection would also mean a random-byte write over
    /// the whole report each time.
    ///
    /// Returns the URLs it actually removed, so a caller can log or assert on them.
    @discardableResult
    static func removeSupersededReport(jsonURL: URL?, htmlURL: URL?, keeping survivors: Set<URL>) -> [URL] {
        let fm = FileManager.default
        var removed: [URL] = []
        var seen = Set<URL>()
        let keep = Set(survivors.map { $0.standardizedFileURL })
        for url in [jsonURL, htmlURL].compactMap({ $0 }) {
            let standardized = url.standardizedFileURL
            guard !keep.contains(standardized), seen.insert(standardized).inserted else { continue }
            // A directory or a symlink is not something this method wrote, so it is
            // not something this method removes.
            let values = try? standardized.resourceValues(forKeys: [.isRegularFileKey])
            guard values?.isRegularFile == true, fm.fileExists(atPath: standardized.path) else { continue }
            do {
                try fm.removeItem(at: standardized)
                removed.append(standardized)
            } catch {
                DebugLogger.shared.log(
                    "Could not remove superseded report \(standardized.lastPathComponent): "
                        + error.localizedDescription,
                    component: "ReportBurner"
                )
            }
        }
        return removed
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

    /// Pure, testable parse of a report JSON `Data` into the relative export paths
    /// named by its `binary_exports`/`large_exports` arrays (both merged, in that
    /// order, unfiltered). Returns `nil` on decode failure so the caller can log that
    /// distinctly from "no exports present". Does no I/O and does not apply the
    /// directory-containment check -- that stays the caller's responsibility, in
    /// `collectBinaryExportURLs(from:)`.
    static func parseBinaryExportRelativePaths(from data: Data) -> [String]? {
        guard let manifest = try? JSONDecoder().decode(BinaryExportManifest.self, from: data) else {
            return nil
        }
        let entries = (manifest.binaryExports ?? []) + (manifest.largeExports ?? [])
        return entries.map(\.path)
    }

    /// The absolute, containment-checked URLs named by a report JSON's
    /// `binary_exports`/`large_exports` arrays. Shared by `ReportViewer.burnReport`
    /// and the Metadata Explorer's `burnInventoryReport` so both burns erase exactly
    /// the same set of files -- previously this lived only on `ReportViewer`, so the
    /// explorer's burn silently skipped these paths.
    static func collectBinaryExportURLs(from jsonURL: URL) -> [URL] {
        guard FileManager.default.fileExists(atPath: jsonURL.path) else { return [] }
        guard let data = try? Data(contentsOf: jsonURL),
              let relativePaths = parseBinaryExportRelativePaths(from: data)
        else {
            DebugLogger.shared.log(
                "Failed to parse binary export manifest at \(jsonURL.path)",
                component: "ReportBurner"
            )
            return []
        }
        let reportDir = jsonURL.deletingLastPathComponent()
        var urls = Set<URL>()
        for relPath in relativePaths {
            if let candidate = ReportPathContainment.resolve(relativePath: relPath, within: reportDir) {
                urls.insert(candidate)
            }
        }
        return Array(urls)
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
