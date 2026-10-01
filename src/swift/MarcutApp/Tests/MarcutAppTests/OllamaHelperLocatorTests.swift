@testable import MarcutApp
import XCTest

final class OllamaHelperLocatorTests: XCTestCase {
    private func makeBundle(executableAt relativePath: String?) throws -> URL {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("helper-locator-\(UUID().uuidString)/MarcutApp.app", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        if let relativePath {
            let file = root.appendingPathComponent(relativePath)
            try FileManager.default.createDirectory(
                at: file.deletingLastPathComponent(), withIntermediateDirectories: true
            )
            FileManager.default.createFile(atPath: file.path, contents: Data("#!/bin/sh\n".utf8))
        }
        return root
    }

    func testResolvesHelperUnderContentsHelpers() throws {
        let bundle = try makeBundle(executableAt: "Contents/Helpers/Ollama.app/Contents/MacOS/ollama")
        defer { try? FileManager.default.removeItem(at: bundle.deletingLastPathComponent()) }
        let resolved = OllamaHelperLocator.executableURL(bundleURL: bundle)
        XCTAssertEqual(
            resolved?.path,
            bundle.appendingPathComponent("Contents/Helpers/Ollama.app/Contents/MacOS/ollama").path
        )
    }

    func testIgnoresLegacyResourcesLocation() throws {
        let bundle = try makeBundle(executableAt: "Contents/Resources/Ollama.app/Contents/MacOS/ollama")
        defer { try? FileManager.default.removeItem(at: bundle.deletingLastPathComponent()) }
        XCTAssertNil(OllamaHelperLocator.executableURL(bundleURL: bundle))
    }

    func testIgnoresLegacyResourcesSymlinkAndMacOSSibling() throws {
        let bundle = try makeBundle(executableAt: "Contents/Resources/ollama")
        defer { try? FileManager.default.removeItem(at: bundle.deletingLastPathComponent()) }
        let sibling = bundle.appendingPathComponent("Contents/MacOS/ollama")
        try FileManager.default.createDirectory(
            at: sibling.deletingLastPathComponent(), withIntermediateDirectories: true
        )
        FileManager.default.createFile(atPath: sibling.path, contents: Data())
        XCTAssertNil(OllamaHelperLocator.executableURL(bundleURL: bundle))
    }

    func testReturnsNilWhenHelperAbsent() throws {
        let bundle = try makeBundle(executableAt: nil)
        defer { try? FileManager.default.removeItem(at: bundle.deletingLastPathComponent()) }
        XCTAssertNil(OllamaHelperLocator.executableURL(bundleURL: bundle))
    }
}
