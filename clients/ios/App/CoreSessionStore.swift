#if DEBUG && targetEnvironment(simulator)
import AetheriaPreview
import SwiftUI
import UIKit

/// The Simulator-only view adapter for the real, separately owned Core client.
/// The Foundation client owns all network tasks and callback retirement.
@MainActor
final class CoreSessionStore: ObservableObject {
    @Published private(set) var state = CorePreviewSession()
    @Published var draft = ""
    @Published private(set) var explicitSendCount = 0
    @Published private(set) var configurationError: String?

    private var client: CorePreviewClient?
    private var didStart = false

    init(encodedConfiguration: String? = ProcessInfo.processInfo.environment["AETHERIA_CORE_CONFIG_BASE64"]) {
        do {
            guard let encodedConfiguration else {
                configurationError = "缺少本轮 Core 联调配置，请通过正式验收入口启动。"
                return
            }
            let configuration = try CorePreviewConfiguration(base64Encoded: encodedConfiguration)
            client = CorePreviewClient(configuration: configuration) { [weak self] state in
                self?.receive(state)
            }
        } catch {
            // Do not display the raw launch payload, endpoint, token or decoder text.
            configurationError = "本轮 Core 联调配置无效，请重新运行正式验收入口。"
        }
    }

    var draftLength: Int { draft.unicodeScalars.count }
    var canSend: Bool {
        state.canSend && !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && draftLength <= 4_000
    }

    func connectIfNeeded() {
        guard !didStart, client != nil else { return }
        didStart = true
        client?.connect()
    }

    func sendDraft() {
        guard canSend, client?.send(text: draft) == true else { return }
        draft = ""
        explicitSendCount += 1
        announce("已向本轮 Mac Core 提交，正在核对实际操作。")
    }

    func cancel() { client?.cancel() }
    func reconcile() { client?.reconcile() }
    func disconnect() { client?.disconnect() }
    func reconnect() { client?.reconnect() }
    func setActive(_ active: Bool) { client?.setActive(active) }

    private func receive(_ next: CorePreviewSession) {
        let previousPhase = state.phase
        let previousConnection = state.connection
        state = next
        // Streaming prefixes do not repeatedly interrupt VoiceOver or input.
        if next.isActive, previousPhase != next.phase {
            switch next.phase {
            case .completed: announce("Mac Core 的完整回复已核对。新草稿仍未发送。")
            case .interrupted: announce("Mac Core 回合已停止，新草稿保留。")
            case .unknown: announce("Core 结果仍待核对，没有重新提交。")
            case .failed: announce("Core 回合失败，新草稿保留。")
            default: break
            }
        }
        if next.isActive, previousConnection != next.connection, next.connection == .unavailable {
            announce("Core 连接暂不可用。保留原操作，重新连接后核对。")
        }
    }

    private func announce(_ text: String) {
        UIAccessibility.post(notification: .announcement, argument: text)
    }
}
#endif
