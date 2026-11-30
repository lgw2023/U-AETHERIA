import AetheriaPreview
import SwiftUI
import UIKit

/// This stage owns presentation only; it never changes the Mock conversation.
@MainActor
struct AvatarPreviewStage: View {
    let isSelected: Bool

    @EnvironmentObject private var store: PreviewStore
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @StateObject private var controller = AvatarPreviewController()
    @State private var userPaused = false
    @State private var lowPower = ProcessInfo.processInfo.isLowPowerModeEnabled
    @State private var thermalState = ProcessInfo.processInfo.thermalState

    private var effectiveReduceMotion: Bool {
        #if DEBUG
        return reduceMotion || ProcessInfo.processInfo.arguments.contains("--preview-ui-test-reduce-motion")
        #else
        return reduceMotion
        #endif
    }

    private var context: AvatarPreviewSession.Context {
        AvatarPreviewSession.Context(
            sourceID: controller.source == nil ? nil : "local-spike-b-preview",
            hasCharacter: store.session.character != nil,
            isVisible: isSelected && scenePhase == .active,
            reduceMotion: effectiveReduceMotion,
            lowPower: lowPower,
            thermalLimited: thermalState == .serious || thermalState == .critical,
            userPaused: userPaused
        )
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            visual

            Text(controller.title)
                .font(.headline)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("avatar.status")
            Text(controller.detail)
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("avatar.detail")

            if controller.source != nil {
                if case .failed = controller.session.phase {
                    Button("重新载入角色画面", action: controller.retry)
                        .buttonStyle(.bordered)
                        .accessibilityIdentifier("action.retryAvatar")
                } else {
                    Button(userPaused ? "恢复动态" : "停止动态") {
                        userPaused.toggle()
                    }
                    .buttonStyle(.bordered)
                    .disabled(effectiveReduceMotion || lowPower || context.thermalLimited)
                    .accessibilityIdentifier("action.pauseAvatar")
                }
            }

            #if DEBUG
            if ProcessInfo.processInfo.arguments.contains("--preview-renderer-test-diagnostics") {
                // Visible, process-local test diagnostics; never part of Release UI.
                Text("渲染测试代次")
                    .font(.caption2)
                Text(String(controller.session.generation))
                    .font(.caption2.monospacedDigit())
                    .accessibilityIdentifier("avatar.generation")
                Text(controller.session.request.map { $0.mode == .staticFrame ? "static" : "animated" } ?? "none")
                    .font(.caption2)
                    .accessibilityIdentifier("avatar.mode")
            }
            if ProcessInfo.processInfo.arguments.contains("--preview-ui-test-reduce-motion") {
                Text("Debug 进程内减少动态夹具；未更改系统设置。")
                    .font(.caption2)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("avatar.reduceMotionFixture")
            }
            #endif
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onChange(of: context, initial: true) { _, value in
            controller.update(value)
        }
        .onReceive(store.$session) { session in
            // @Published emits before SwiftUI removes the character panel.
            // Revoke/clear therefore releases the old host immediately.
            var value = context
            value.hasCharacter = session.character != nil
            controller.update(value)
        }
        .onReceive(NotificationCenter.default.publisher(for: .NSProcessInfoPowerStateDidChange)) { _ in
            lowPower = ProcessInfo.processInfo.isLowPowerModeEnabled
        }
        .onReceive(NotificationCenter.default.publisher(for: ProcessInfo.thermalStateDidChangeNotification)) { _ in
            thermalState = ProcessInfo.processInfo.thermalState
        }
        .onDisappear {
            // Do this synchronously, even when TabView keeps its view hierarchy.
            controller.hide()
        }
        .onAppear {
            lowPower = ProcessInfo.processInfo.isLowPowerModeEnabled
            thermalState = ProcessInfo.processInfo.thermalState
            controller.update(context)
        }
    }

    private var visual: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 24)
                .fill(.teal.opacity(0.08))

            #if DEBUG && targetEnvironment(simulator)
            if let source = controller.source, let request = controller.session.request {
                AvatarWebView(source: source, request: request, controller: controller)
                    .id(request.id)
            }
            #endif

            if controller.session.request == nil {
                Image(systemName: "person.crop.square")
                    .font(.system(size: 64, weight: .ultraLight))
                    .foregroundStyle(.teal)
            } else if controller.session.phase == .loading {
                ProgressView()
            }
        }
        .frame(maxWidth: 300)
        .aspectRatio(3.0 / 4.0, contentMode: .fit)
        .clipShape(RoundedRectangle(cornerRadius: 24))
        .frame(maxWidth: .infinity)
        .accessibilityHidden(true)
    }
}

enum AvatarPreviewContent: String {
    case synthetic, portrait, model
}

@MainActor
final class AvatarPreviewController: ObservableObject {
    let source = AvatarPreviewSource.configured
    @Published private(set) var session = AvatarPreviewSession()
    @Published private(set) var content: AvatarPreviewContent?

    private var host: (id: UUID, dispose: () -> Void)?

    func update(_ context: AvatarPreviewSession.Context) {
        var next = session
        next.update(context)
        guard next != session else { return }
        if next.request != session.request {
            disposeHost()
            content = nil
        }
        session = next
    }

    func hide() {
        var hidden = session.context
        hidden.isVisible = false
        update(hidden)
        // Also release a host if a redundant hide produced no model transition.
        disposeHost()
    }

    func attachHost(id: UUID, generation: UInt64, dispose: @escaping () -> Void) {
        guard session.request?.generation == generation else {
            dispose()
            return
        }
        disposeHost()
        host = (id, dispose)
    }

    func detachHost(id: UUID) {
        guard host?.id == id else { return }
        host = nil
    }

    func receiveFirstFrame(generation: UInt64, content: AvatarPreviewContent) {
        var next = session
        guard next.receiveFirstFrame(generation: generation) else { return }
        self.content = content
        session = next
    }

    func fail(generation: UInt64, reason: AvatarPreviewSession.Failure) {
        var next = session
        guard next.fail(generation: generation, reason: reason) else { return }
        disposeHost()
        content = nil
        session = next
    }

    func retry() {
        var next = session
        guard next.retry() else { return }
        disposeHost()
        content = nil
        session = next
    }

    private func disposeHost() {
        let previous = host
        host = nil
        previous?.dispose()
    }

    var title: String {
        switch session.phase {
        case .placeholder(.inactive):
            return "角色画面已暂停"
        case .placeholder:
            return "角色占位"
        case .loading:
            return "正在载入角色画面"
        case .failed:
            return "角色画面暂不可用"
        case .displayed:
            switch content {
            case .synthetic: return "合成渲染测试"
            case .portrait: return "本机角色立绘"
            case .model: return "Hiyori 模型测试"
            case nil: return "角色画面"
            }
        }
    }

    var detail: String {
        switch session.phase {
        case .placeholder(.inactive):
            return "返回陪伴页后重新载入当前画面。"
        case .placeholder:
            return "尚未载入本机角色资源。可以继续使用对话和记忆。"
        case .loading:
            return "画面载入期间，仍可使用对话和记忆。"
        case .failed(let reason):
            switch reason {
            case .firstFrameTimeout: return "画面载入超时，可以重新载入；文字内容仍保留。"
            case .webProcessTerminated: return "画面已停止，可以重新载入；文字内容仍保留。"
            case .loadFailed, .invalidMessage: return "本机画面未能载入，可以重试；文字内容仍保留。"
            }
        case .displayed:
            if content == .synthetic {
                return session.request?.mode == .staticFrame
                    ? "静态合成检查画面，不代表角色素材。"
                    : "正在播放合成检查画面，不代表角色素材。"
            }
            if session.request?.mode == .staticFrame {
                return "当前显示静态画面。停止动态、减少动态或设备资源限制时使用此模式。"
            }
            return content == .portrait
                ? "使用已核验的本机原有立绘，原画保持静止。"
                : "本机开发样本，仅在陪伴页前台播放。"
        }
    }
}
