import XCTest
@testable import SovereigntyGuard

final class ApplePlatformCapabilityTests: XCTestCase {
    func testReportContainsAllSevenApplePlatformRepositories() {
        let report = ApplePlatformCapabilityDiscovery.current()
        let expected: Set<String> = [
            "coreai-models-package", "swift-system", "swift-tls",
            "python-apple-fm-sdk", "metal-cpp", "pkl", "embedding-atlas",
        ]
        let actual = Set(report.capabilities.map(\.id))
        XCTAssertTrue(expected.isSubset(of: actual))
    }

    func testCapabilityReportSeparatesFrameworkAndPackageAvailability() {
        let report = ApplePlatformCapabilityDiscovery.current()
        XCTAssertNotNil(report.capability("coreai-framework"))
        XCTAssertNotNil(report.capability("coreai-models-package"))
        XCTAssertNotNil(report.capability("metal-runtime"))
        XCTAssertNotNil(report.capability("kernel-extension-loading"))
    }

    func testReportIsCodable() throws {
        let report = ApplePlatformCapabilityDiscovery.current()
        let encoded = try JSONEncoder().encode(report)
        let decoded = try JSONDecoder().decode(ApplePlatformCapabilityReport.self, from: encoded)
        XCTAssertEqual(decoded, report)
    }
}
