@testable import MarcutApp
import XCTest

/// The app declares no application-groups entitlement (and the team will change after an app
/// transfer), so no code path may probe an App Group container.
final class SandboxContainerPathTests: XCTestCase {
    func testOverridesCandidatesAreApplicationSupportOnly() {
        let candidates = UserOverridesManager.overridesDirectoryCandidates(fileManager: .default)
        XCTAssertEqual(candidates.count, 1)
        XCTAssertTrue(candidates[0].path.hasSuffix("MarcutApp/Overrides"), candidates[0].path)
        XCTAssertFalse(candidates.contains { $0.path.contains("Group Containers") })
    }

    func testNoSourceFileProbesAnAppGroupContainer() throws {
        let sources = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent() // MarcutAppTests
            .deletingLastPathComponent() // Tests
            .deletingLastPathComponent() // MarcutApp
            .appendingPathComponent("Sources/MarcutApp", isDirectory: true)
        let enumerator = try XCTUnwrap(FileManager.default.enumerator(
            at: sources, includingPropertiesForKeys: nil
        ))
        var offenders: [String] = []
        for case let url as URL in enumerator where url.pathExtension == "swift" {
            let text = try String(contentsOf: url, encoding: .utf8)
            if text.contains("forSecurityApplicationGroupIdentifier") || text.contains(".group.com.") {
                offenders.append(url.lastPathComponent)
            }
        }
        XCTAssertEqual(offenders, [], "App Group container lookups need an application-groups entitlement")
    }
}
