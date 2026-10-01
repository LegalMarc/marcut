import Foundation

final class UserOverridesManager {
    static let shared = UserOverridesManager()

    private let fileManager = FileManager.default
    private let overridesDirectory: URL

    // MARK: - Custom State Detection

    var hasCustomExcludedWords: Bool {
        fileManager.fileExists(atPath: overridesExcludedWordsURL.path)
    }

    var hasCustomSystemPrompt: Bool {
        fileManager.fileExists(atPath: overridesSystemPromptURL.path)
    }

    /// `.shared` (the only production call path) always passes `nil`, which resolves the real,
    /// shared `~/Library/Application Support/MarcutApp/Overrides` (and App Group container)
    /// directory via `resolveOverridesDirectory` -- synchronous filesystem I/O including a
    /// `.write_test` probe write. Tests construct their own instance with
    /// `overridesDirectoryOverride` pointed at a throwaway directory instead, so `swift test`
    /// never touches that real, shared, non-sandboxed state.
    init(overridesDirectoryOverride: URL? = nil) {
        if let overridesDirectoryOverride {
            overridesDirectory = overridesDirectoryOverride
            try? fileManager.createDirectory(at: overridesDirectoryOverride, withIntermediateDirectories: true)
        } else {
            overridesDirectory = UserOverridesManager.resolveOverridesDirectory(fileManager: fileManager)
        }
        // No seeding - we use bundled defaults until user customizes
        syncEnvironment()
    }

    // MARK: - Override Paths (writable user locations)

    private var overridesExcludedWordsURL: URL {
        overridesDirectory.appendingPathComponent("excluded-words.txt")
    }

    private var overridesSystemPromptURL: URL {
        overridesDirectory.appendingPathComponent("system-prompt.txt")
    }

    // MARK: - Active Paths (either custom or default)

    var activeExcludedWordsURL: URL {
        if hasCustomExcludedWords {
            return overridesExcludedWordsURL
        }
        return resolveDefaultResourceURL(named: "excluded-words", ext: "txt")
            ?? overridesExcludedWordsURL
    }

    var activeSystemPromptURL: URL {
        if hasCustomSystemPrompt {
            return overridesSystemPromptURL
        }
        return resolveDefaultResourceURL(named: "system-prompt", ext: "txt")
            ?? overridesSystemPromptURL
    }

    // MARK: - Excluded Words API

    func loadExcludedWords() throws -> String {
        try String(contentsOf: activeExcludedWordsURL, encoding: .utf8)
    }

    func saveExcludedWords(_ text: String) throws {
        try text.trimmingCharacters(in: .whitespacesAndNewlines)
            .appending("\n")
            .write(to: overridesExcludedWordsURL, atomically: true, encoding: .utf8)
        syncEnvironment()
    }

    func restoreDefaultExcludedWords() {
        try? fileManager.removeItem(at: overridesExcludedWordsURL)
        syncEnvironment()
    }

    func defaultExcludedWords() throws -> String {
        if let url = resolveDefaultResourceURL(named: "excluded-words", ext: "txt") {
            return try String(contentsOf: url, encoding: .utf8)
        }
        throw NSError(
            domain: "UserOverrides",
            code: 404,
            userInfo: [NSLocalizedDescriptionKey: "Default excluded-words.txt not found in bundle"]
        )
    }

    // MARK: - System Prompt API

    func loadSystemPrompt() throws -> String {
        try String(contentsOf: activeSystemPromptURL, encoding: .utf8)
    }

    func saveSystemPrompt(_ text: String) throws {
        try text.trimmingCharacters(in: .whitespacesAndNewlines)
            .appending("\n")
            .write(to: overridesSystemPromptURL, atomically: true, encoding: .utf8)
        syncEnvironment()
    }

    func restoreDefaultSystemPrompt() {
        try? fileManager.removeItem(at: overridesSystemPromptURL)
        syncEnvironment()
    }

    func defaultSystemPrompt() throws -> String {
        if let url = resolveDefaultResourceURL(named: "system-prompt", ext: "txt") {
            return try String(contentsOf: url, encoding: .utf8)
        }
        throw NSError(
            domain: "UserOverrides",
            code: 404,
            userInfo: [NSLocalizedDescriptionKey: "Default system-prompt.txt not found in bundle"]
        )
    }

    /// Legacy compatibility - returns default prompt text as fallback
    func defaultSystemPromptText() -> String {
        do {
            return try defaultSystemPrompt()
        } catch {
            // Fallback hardcoded prompt if bundle is missing
            return """
            You are an extractor for legal-document redaction.

            Goal: list only real entities with semantic identity — people (NAME), organizations (ORG), and geographical locations (LOC). Do not include generic roles, headings, placeholders, or boilerplate even if capitalized or defined in the document.

            Entity types:
            - NAME: Personal names. Prefer full names. Titles like Mr./Ms./Dr. may appear but should be attached to a real name. Single generic words (Company, Board, Stockholders) are NOT names.
            - ORG: Registered organizations and companies. Prefer strings that include a company designator (Inc., LLC, Ltd., Corp., LLP, GmbH, AG, SA, BV, NV, PLC, Co., Holdings, Partners, Capital, Group, Management, Ventures, Bank, Trust, University). Do NOT output generic roles like "Company", "Board of Directors", "Stockholders", "Purchaser", "Seller", "Party/Parties".
            - LOC: Geographic locations such as countries, states, cities, or specific street addresses.

            Rules:
            - Return the exact surface text as it appears in the passage.
            - Exclude boilerplate and document structural terms.
            - Output strictly JSON of the form: {"entities": [{"text": "...", "type": "NAME|ORG|LOC"}, ...]}. No extra text.
            Your entire response must be a single, valid JSON object inside a ```json code block.
            """
        }
    }

    // MARK: - Environment Sync

    func syncEnvironment() {
        // Excluded words - always point to active path
        setenv("MARCUT_EXCLUDED_WORDS_PATH", activeExcludedWordsURL.path, 1)

        // System prompt - always point to active path
        setenv("MARCUT_SYSTEM_PROMPT_PATH", activeSystemPromptURL.path, 1)
    }

    // MARK: - Helpers

    private func resolveDefaultResourceURL(named name: String, ext: String) -> URL? {
        BundleResourceLocator.resolveDefaultResourceURL(named: name, ext: ext, fileManager: fileManager)
    }

    /// Candidate overrides directories, in preference order. Application Support only:
    /// the app declares no application-groups entitlement, so no group container is probed.
    static func overridesDirectoryCandidates(fileManager: FileManager) -> [URL] {
        var candidates: [URL] = []
        if let appSupport = fileManager.urls(for: .applicationSupportDirectory, in: .userDomainMask).first {
            candidates.append(appSupport.appendingPathComponent("MarcutApp/Overrides", isDirectory: true))
        }
        return candidates
    }

    private static func resolveOverridesDirectory(fileManager: FileManager) -> URL {
        let candidates = overridesDirectoryCandidates(fileManager: fileManager)

        for candidate in candidates {
            do {
                try fileManager.createDirectory(at: candidate, withIntermediateDirectories: true)
                let probe = candidate.appendingPathComponent(".write_test")
                try "ok".write(to: probe, atomically: true, encoding: .utf8)
                try? fileManager.removeItem(at: probe)
                return candidate
            } catch {
                continue
            }
        }

        let fallback = fileManager.temporaryDirectory.appendingPathComponent("MarcutOverrides", isDirectory: true)
        try? fileManager.createDirectory(at: fallback, withIntermediateDirectories: true)
        return fallback
    }
}
