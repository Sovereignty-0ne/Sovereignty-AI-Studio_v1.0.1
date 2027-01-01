import Foundation
#if canImport(Metal)
import Metal
#endif

public enum AppleCapabilityState: String, Codable, Equatable, Sendable {
    case available
    case unavailable
    case sdkUnavailable
    case osUnavailable
    case notIntegrated
    case externalComponent
    case notApplicable
    case notVerified
}

public struct ApplePlatformCapability: Codable, Equatable, Sendable, Identifiable {
    public let id: String
    public let state: AppleCapabilityState
    public let detail: String

    public init(id: String, state: AppleCapabilityState, detail: String) {
        self.id = id
        self.state = state
        self.detail = detail
    }
}

public struct ApplePlatformCapabilityReport: Codable, Equatable, Sendable {
    public let platform: String
    public let osVersion: String
    public let architecture: String
    public let capabilities: [ApplePlatformCapability]

    public var summaryText: String {
        let header = "Platform: \(platform) · \(osVersion) · \(architecture)"
        let rows = capabilities.map { "\($0.id): \($0.state.rawValue) — \($0.detail)" }
        return ([header] + rows).joined(separator: "\n")
    }

    public func capability(_ id: String) -> ApplePlatformCapability? {
        capabilities.first { $0.id == id }
    }
}

/// Discovers what this process can actually see. SDK presence, OS availability,
/// package linkage, and runtime hardware availability remain separate states.
public enum ApplePlatformCapabilityDiscovery {
    public static func current() -> ApplePlatformCapabilityReport {
        let platform: String
        #if os(iOS)
        platform = "iOS"
        #elseif os(macOS)
        platform = "macOS"
        #elseif os(tvOS)
        platform = "tvOS"
        #elseif os(watchOS)
        platform = "watchOS"
        #else
        platform = "unknown"
        #endif

        let architecture: String
        #if arch(arm64)
        architecture = "arm64"
        #elseif arch(x86_64)
        architecture = "x86_64"
        #else
        architecture = "unknown"
        #endif

        var capabilities: [ApplePlatformCapability] = []

        #if canImport(Metal)
        if let device = MTLCreateSystemDefaultDevice() {
            capabilities.append(.init(id: "metal-runtime", state: .available,
                detail: "Metal device visible to this process: \(device.name)."))
        } else {
            capabilities.append(.init(id: "metal-runtime", state: .unavailable,
                detail: "Metal framework is present, but no system default Metal device was returned."))
        }
        #else
        capabilities.append(.init(id: "metal-runtime", state: .sdkUnavailable,
            detail: "Metal is not importable in the current SDK."))
        #endif

        #if canImport(CoreML)
        capabilities.append(.init(id: "coreml-framework", state: .available,
            detail: "Core ML framework is present in the build SDK; model loading and execution are not implied."))
        #else
        capabilities.append(.init(id: "coreml-framework", state: .sdkUnavailable,
            detail: "Core ML is not importable in the current SDK."))
        #endif

        #if canImport(FoundationModels)
            #if os(iOS)
            if #available(iOS 26.0, *) {
                capabilities.append(.init(id: "foundation-models-framework", state: .available,
                    detail: "Framework and minimum OS availability confirmed; system-model availability still requires a runtime query."))
            } else {
                capabilities.append(.init(id: "foundation-models-framework", state: .osUnavailable,
                    detail: "Foundation Models requires iOS 26 or later."))
            }
            #elseif os(macOS)
            if #available(macOS 26.0, *) {
                capabilities.append(.init(id: "foundation-models-framework", state: .available,
                    detail: "Framework and minimum OS availability confirmed; system-model availability still requires a runtime query."))
            } else {
                capabilities.append(.init(id: "foundation-models-framework", state: .osUnavailable,
                    detail: "Foundation Models requires macOS 26 or later."))
            }
            #else
            capabilities.append(.init(id: "foundation-models-framework", state: .notApplicable,
                detail: "Foundation Models is not declared for this platform."))
            #endif
        #else
        capabilities.append(.init(id: "foundation-models-framework", state: .sdkUnavailable,
            detail: "FoundationModels is not importable in the current SDK."))
        #endif

        #if canImport(CoreAI)
            #if os(iOS)
            if #available(iOS 27.0, *) {
                capabilities.append(.init(id: "coreai-framework", state: .available,
                    detail: "Core AI framework and minimum OS availability confirmed; model execution is not implied."))
            } else {
                capabilities.append(.init(id: "coreai-framework", state: .osUnavailable,
                    detail: "Core AI requires iOS 27 or later."))
            }
            #elseif os(macOS)
            if #available(macOS 27.0, *) {
                capabilities.append(.init(id: "coreai-framework", state: .available,
                    detail: "Core AI framework and minimum OS availability confirmed; model execution is not implied."))
            } else {
                capabilities.append(.init(id: "coreai-framework", state: .osUnavailable,
                    detail: "Core AI requires macOS 27 or later."))
            }
            #else
            capabilities.append(.init(id: "coreai-framework", state: .notApplicable,
                detail: "Core AI is not declared for this platform."))
            #endif
        #else
        capabilities.append(.init(id: "coreai-framework", state: .sdkUnavailable,
            detail: "CoreAI is not importable in the current SDK."))
        #endif

        #if canImport(CoreAILanguageModels)
        capabilities.append(.init(id: "coreai-models-package", state: .available,
            detail: "Core AI Models Swift module is linked into this target."))
        #else
        capabilities.append(.init(id: "coreai-models-package", state: .notIntegrated,
            detail: "The Core AI Models Swift package is not linked into this target."))
        #endif

        #if canImport(SystemPackage)
        capabilities.append(.init(id: "swift-system", state: .available,
            detail: "SystemPackage is linked into this target."))
        #else
        capabilities.append(.init(id: "swift-system", state: .notIntegrated,
            detail: "The Swift System package is not linked into this target."))
        #endif

        #if canImport(SwiftTLS)
        capabilities.append(.init(id: "swift-tls", state: .available,
            detail: "SwiftTLS is linked into this target."))
        #else
        capabilities.append(.init(id: "swift-tls", state: .notIntegrated,
            detail: "SwiftTLS is not linked into this target."))
        #endif

        #if os(iOS)
        capabilities.append(.init(id: "python-apple-fm-sdk", state: .notApplicable,
            detail: "The Python Foundation Models SDK repository targets macOS; it is not an iOS app runtime."))
        #else
        capabilities.append(.init(id: "python-apple-fm-sdk", state: .externalComponent,
            detail: "Separate Python/macOS runtime; not linked into this Swift target."))
        #endif

        capabilities.append(.init(id: "metal-cpp", state: .externalComponent,
            detail: "C++ header interface; native Metal availability is reported separately."))
        capabilities.append(.init(id: "pkl", state: .externalComponent,
            detail: "Configuration language/toolchain; not a native iOS framework dependency."))
        capabilities.append(.init(id: "embedding-atlas", state: .externalComponent,
            detail: "Web visualization and MCP service; not an in-process iOS framework."))

        #if os(iOS)
        capabilities.append(.init(id: "kernel-extension-loading", state: .notApplicable,
            detail: "Third-party iOS apps cannot load macOS kernel extensions."))
        #elseif os(macOS)
        capabilities.append(.init(id: "kernel-extension-loading", state: .notVerified,
            detail: "Kext loading requires separate macOS system-security and approval verification."))
        #else
        capabilities.append(.init(id: "kernel-extension-loading", state: .notApplicable,
            detail: "Kernel extension loading is not applicable to this platform target."))
        #endif

        return ApplePlatformCapabilityReport(
            platform: platform,
            osVersion: ProcessInfo.processInfo.operatingSystemVersionString,
            architecture: architecture,
            capabilities: capabilities
        )
    }
}
