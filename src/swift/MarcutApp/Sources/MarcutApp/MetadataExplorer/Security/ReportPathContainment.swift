import Foundation

/// The single containment rule every disk path derived from report JSON must pass
/// before the app touches it.
///
/// Report JSON is attacker-influenceable: its `binary_exports[].path`,
/// `package.pre.parts[].export_path` and the explorer's part/residual locators all
/// originate in a document a user was handed. A relative path in any of them may
/// try to escape the report's own directory (`../../.ssh/id_rsa`), or be absolute
/// (`/etc/passwd`) so that `appendingPathComponent` is bypassed entirely.
///
/// Extracted verbatim from `ReportViewer`'s two copies of this check
/// (`openBinary(at:)` and `collectBinaryExportURLs(from:)`), which now call it, so
/// the explorer (S2) and both report viewers cannot drift apart on what "inside the
/// report folder" means.
enum ReportPathContainment {
    /// True when `url` is the root itself or lies underneath it, comparing
    /// standardized paths so `a/../b` and symlink-free `.` segments cannot fake
    /// containment. A prefix comparison alone is not enough: `/reports-evil` has
    /// `/reports` as a string prefix, so the separator is part of the test.
    static func isContained(_ url: URL, within root: URL) -> Bool {
        let rootPath = root.standardizedFileURL.path
        let candidatePath = url.standardizedFileURL.path
        return candidatePath == rootPath || candidatePath.hasPrefix(rootPath + "/")
    }

    /// Resolves a report-supplied relative path against `root`, or `nil` when the
    /// result would escape it.
    ///
    /// An absolute `relativePath` is rejected outright rather than resolved:
    /// `URL.appendingPathComponent` treats a leading `/` as an ordinary path
    /// component, so `/etc/passwd` would silently become `<root>/etc/passwd` --
    /// contained, but not what the report said, and not a file the caller intended
    /// to name. Empty paths are rejected because they resolve to the root itself.
    static func resolve(relativePath: String, within root: URL) -> URL? {
        guard !relativePath.isEmpty, !relativePath.hasPrefix("/") else { return nil }
        let candidate = root.appendingPathComponent(relativePath).standardizedFileURL
        guard isContained(candidate, within: root) else { return nil }
        return candidate
    }
}
