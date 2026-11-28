import AetheriaPreview
import SwiftUI
import UIKit

/// The UI owns one in-memory preview. There is no transport or persistence here.
@MainActor
final class PreviewStore: ObservableObject {
    @Published private(set) var session = PreviewSession()
    @Published private(set) var notice: String?

    var draftBinding: Binding<String> {
        Binding(
            get: { self.session.draft },
            set: { self.setDraft($0) }
        )
    }

    func setDraft(_ text: String) {
        session.setDraft(text)
    }

    func connectMock() {
        if session.connectMock() {
            report("合成示例已载入。当前没有连接真实 Mac。", priority: .high)
        }
    }

    func disconnect() {
        if session.disconnect() {
            report("Mock 已离线，合成缓存与草稿保留在本次运行中。")
        }
    }

    func reconnect() {
        if session.reconnect() {
            report("Mock 已重连。草稿仍未发送，请自行确认后发送。")
        }
    }

    func loadSampleCache() {
        if session.loadSampleCache() {
            report("合成示例已重新载入，现有草稿没有发送。")
        }
    }

    func clearCache() {
        if session.clearCache() {
            report("合成角色、消息、记忆与草稿已清除。")
        }
    }

    func revoke() {
        if session.revoke() {
            report("Mock 已撤销，合成缓存与草稿已清除。", priority: .high)
        }
    }

    func reset() {
        if session.reset() {
            report("预览已重置，可以重新开始。", priority: .high)
        }
    }

    func sendDraft() {
        switch session.sendDraft() {
        case .sent:
            report("已生成 Mock 回执和固定示例回复。", priority: .high)
        case .emptyDraft:
            report("请先输入草稿内容。")
        case .notConnected:
            report("当前无法提交到 Mock，草稿保留。")
        case .noCharacter:
            report("请先重新载入示例角色，草稿保留。")
        }
    }

    private func report(_ message: String, priority: UIAccessibilityPriority = .default) {
        notice = message
        let announcement = NSAttributedString(string: message, attributes: [
            .accessibilitySpeechAnnouncementPriority: priority
        ])
        UIAccessibility.post(notification: .announcement, argument: announcement)
    }
}
