import XCTest
@testable import SovereigntyGuard

final class CSMConnectionStateTests: XCTestCase {
    func testOnlyVerifiedLiveStateEnablesHoneypot() {
        XCTAssertFalse(CSMConnectionState.offline.canArmHoneypot)
        XCTAssertFalse(CSMConnectionState.connecting.canArmHoneypot)
        XCTAssertFalse(CSMConnectionState.failed("unavailable").canArmHoneypot)
        XCTAssertTrue(CSMConnectionState.live.canArmHoneypot)
    }

    func testConnectionDisplayDoesNotClaimLiveBeforeVerification() {
        XCTAssertEqual(CSMConnectionState.offline.displayText, "OFFLINE")
        XCTAssertEqual(CSMConnectionState.connecting.displayText, "CONNECTING")
        XCTAssertEqual(CSMConnectionState.failed("timeout").displayText, "OFFLINE")
        XCTAssertEqual(CSMConnectionState.live.displayText, "LIVE")
    }
}
