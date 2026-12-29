// ContentView.swift
// SovereigntyGuard
//
// SwiftUI main view for CHAIN GATE — hardware verification and honeypot controls.

#if canImport(UIKit)
import UIKit
#endif
import SwiftUI
import CryptoKit
import Combine

public struct ContentView: View {
    @State private var connectionState: CSMConnectionState = .offline
    @State private var capabilityReport = ApplePlatformCapabilityDiscovery.current()
    @State private var isConnecting = false
    @State private var voiceStatus = "Voice commands are off"
    @State private var voiceIsListening = false

    public init() {}

    public var body: some View {
        NavigationView {
            VStack(spacing: 30) {
                Text("CHAIN GATE")
                    .font(.title.bold())
                    .foregroundColor(.primary)

                Circle()
                    .fill(connectionState.isLive ? .green : (isConnecting ? .orange : .red))
                    .frame(width: 60, height: 60)
                    .overlay(Text(connectionState.displayText).bold())

                Button(isConnecting ? "Connecting…" : "Connect to CSM") {
                    connectToCSM()
                }
                .buttonStyle(.borderedProminent)
                .disabled(isConnecting)

                Button("ARM HONEYPOT") {
                    armHoney()
                }
                .buttonStyle(.bordered)
                .tint(.red)
                .foregroundColor(.white)
                .disabled(!connectionState.canArmHoneypot)

                Text(connectionState.detailText)
                    .font(.footnote)
                    .multilineTextAlignment(.center)

                Button("Refresh Device Capabilities") {
                    capabilityReport = ApplePlatformCapabilityDiscovery.current()
                }
                .buttonStyle(.bordered)

                Text(capabilityReport.summaryText)
                    .font(.caption2.monospaced())
                    .multilineTextAlignment(.leading)

                Button(voiceIsListening ? "Stop Local Voice Commands" : "Start Local Voice Commands") {
                    if voiceIsListening {
                        VoiceCommandIntegrity.shared.stopListening()
                        voiceIsListening = false
                        voiceStatus = "Voice commands are off"
                    } else {
                        switch VoiceCommandIntegrity.shared.startListening() {
                        case .started:
                            voiceIsListening = true
                            voiceStatus = "Listening with the installed on-device speech model"
                        case .unavailable(let message):
                            voiceStatus = message
                        }
                    }
                }
                .buttonStyle(.bordered)

                Text(voiceStatus)
                    .font(.footnote)
                    .multilineTextAlignment(.center)
            }
            .navigationTitle("Sovereignty Guard")
            .onReceive(NotificationCenter.default.publisher(
                for: VoiceCommandIntegrity.listeningStateDidChange,
                object: VoiceCommandIntegrity.shared
            )) { notification in
                let isListening = notification.userInfo?["isListening"] as? Bool ?? false
                voiceIsListening = isListening
                voiceStatus = isListening
                    ? "Listening with the installed on-device speech model"
                    : "Voice commands are off"
            }
        }
    }

    /// A live state requires successful responses from both bridge endpoints.
    /// Device identity or timing heuristics are not treated as hardware attestation.
    @MainActor
    private func connectToCSM() {
        guard !isConnecting else { return }
        isConnecting = true
        connectionState = .connecting

        Task { @MainActor in
            defer { isConnecting = false }
            do {
                let client = SovereigntyAPIClient.shared
                guard try await client.healthCheck() else {
                    connectionState = .offline
                    return
                }
                _ = try await client.mobileStatus()
                connectionState = .live
            } catch {
                connectionState = .failed(error.localizedDescription)
            }
        }
    }
}

func armHoney() {
    Task {
        let data = "honeypot_arm".data(using: .utf8)!
        let hash = SHA512.hash(data: data).compactMap { String(format: "%02x", $0) }.joined()
        try? await armHoneypot(hash: hash)
    }
}

func armHoneypot(hash: String) async throws {
    _ = try await SovereigntyAPIClient.shared.armHoneypot(hash: hash)
    print("[Honeypot] Armed with hash: \(hash.prefix(16))...")
}
