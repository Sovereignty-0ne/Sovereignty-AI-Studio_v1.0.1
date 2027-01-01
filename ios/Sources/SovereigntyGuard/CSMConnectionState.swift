import Foundation

/// Connection state for the local Sovereignty control-plane bridge.
/// A live state is reached only after real health and mobile-status responses.
public enum CSMConnectionState: Equatable, Sendable {
    case offline
    case connecting
    case live
    case failed(String)

    public var isLive: Bool {
        if case .live = self { return true }
        return false
    }

    public var canArmHoneypot: Bool { isLive }

    public var displayText: String {
        switch self {
        case .offline, .failed: return "OFFLINE"
        case .connecting: return "CONNECTING"
        case .live: return "LIVE"
        }
    }

    public var detailText: String {
        switch self {
        case .offline:
            return "Not connected to the local Sovereignty bridge"
        case .connecting:
            return "Checking bridge health and mobile status"
        case .live:
            return "Connected: bridge health and mobile status verified"
        case .failed(let message):
            return "Connection failed: \(message)"
        }
    }
}
