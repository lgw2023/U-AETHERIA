#if DEBUG && targetEnvironment(simulator)
import AetheriaPreview
import SwiftUI

@MainActor
struct CoreSessionRootView: View {
    @StateObject private var store = CoreSessionStore()
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        TabView {
            NavigationStack { CoreConversationView(store: store) }
                .tabItem { Label("对话", systemImage: "bubble.left.and.bubble.right") }
            NavigationStack { CoreConnectionView(store: store) }
                .tabItem { Label("连接", systemImage: "network") }
        }
        .onAppear {
            store.setActive(scenePhase == .active)
            if scenePhase == .active { store.connectIfNeeded() }
        }
        .onChange(of: scenePhase) { _, phase in
            store.setActive(phase == .active)
            if phase == .active { store.connectIfNeeded() }
        }
    }
}

@MainActor
private struct CoreConversationView: View {
    @ObservedObject var store: CoreSessionStore
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @FocusState private var composerFocused: Bool
    @AccessibilityFocusState(for: .voiceOver) private var draftAccessibilityFocused: Bool

    private enum ScrollTarget: Hashable { case composer }

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    CoreDisclosure()
                    // Keep the editor above variable-height receipts. Applying a
                    // snapshot must not push a focused draft behind the keyboard.
                    controls
                    composer.id(ScrollTarget.composer)
                    CoreStatusPanel(store: store)
                    if store.state.operationID != nil { operationContent }
                }
                .padding()
            }
            .scrollDismissesKeyboard(.interactively)
            .onChange(of: store.explicitSendCount) { previous, current in
                if current > previous {
                    // A streamed prefix and a reconciled result never move input.
                    proxy.scrollTo(ScrollTarget.composer, anchor: .top)
                    draftAccessibilityFocused = true
                }
            }
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle("Core 对话")
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("收起键盘") { composerFocused = false }
                    .accessibilityIdentifier("core.keyboard.dismiss")
            }
        }
    }

    private var operationContent: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let accepted = store.state.cancellationAccepted {
                Text(accepted
                     ? "Core 已受理停止请求；最终结果按原操作核对。"
                     : "Core 未受理本次停止请求；请核对原操作结果。")
                    .font(.caption)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("core.cancellation")
            }
            PreviewPanel {
                VStack(alignment: .leading, spacing: 8) {
                    Text("本次显式提交").font(.caption.weight(.semibold))
                    Text(store.state.submittedText)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("core.submitted")
                }
            }
            if !store.state.partialText.isEmpty {
                PreviewPanel {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Core 临时前缀 · 尚未核对为完整回复")
                            .font(.caption.weight(.semibold))
                        Text(store.state.partialText)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("core.partial")
                    }
                }
            }
            if let committed = store.state.committedText {
                PreviewPanel {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Core 已提交的回复").font(.caption.weight(.semibold))
                        Text(committed)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("core.committed")
                    }
                }
            }
        }
    }

    private var controls: some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 12) {
                actionsLayout {
                    Button(action: store.cancel) {
                        Text("停止生成")
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, minHeight: 44)
                    }
                    .buttonStyle(.bordered)
                    .disabled(!store.state.canCancel)
                    .accessibilityIdentifier("core.action.cancel")
                    Button(action: store.reconcile) {
                        Text("核对原操作")
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, minHeight: 44)
                    }
                    .buttonStyle(.bordered)
                    .disabled(!store.state.canReconcile)
                    .accessibilityIdentifier("core.action.reconcile")
                }
            }
        }
    }

    private var composer: some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 12) {
                TextField("写下草稿", text: $store.draft, axis: .vertical)
                    .lineLimit(1...3)
                    .focused($composerFocused)
                    .accessibilityFocused($draftAccessibilityFocused)
                    .padding(12)
                    .background(Color(uiColor: .tertiarySystemFill), in: RoundedRectangle(cornerRadius: 12))
                    .accessibilityLabel("Core 消息草稿")
                    .accessibilityHint("重连和返回前台不会自动发送。")
                    .accessibilityIdentifier("core.draft")
                actionsLayout {
                    Text("\(store.draftLength)/4,000")
                        .font(.caption)
                        .foregroundStyle(store.draftLength > 4_000 ? Color.red : Color.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel("草稿 \(store.draftLength) 字符，上限 4,000 字符")
                    Button(action: store.sendDraft) {
                        Text("发送到 Mac Core")
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, minHeight: 44)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(!store.canSend)
                    .accessibilityIdentifier("core.action.send")
                }
                Text("输入将发送到本轮专用的 Mac Core 合成资料目录。未发送草稿仅留在 App 内，结束本次运行后清空。")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("core.inputHelp")
            }
        }
    }

    private var actionsLayout: AnyLayout {
        if dynamicTypeSize.isAccessibilitySize {
            AnyLayout(VStackLayout(alignment: .leading, spacing: 12))
        } else {
            AnyLayout(HStackLayout(alignment: .center, spacing: 12))
        }
    }
}

@MainActor
private struct CoreConnectionView: View {
    @ObservedObject var store: CoreSessionStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                CoreDisclosure()
                CoreStatusPanel(store: store)
                PreviewPanel {
                    VStack(alignment: .leading, spacing: 12) {
                        Button(action: store.disconnect) {
                            Text("断开本机联调")
                                .fixedSize(horizontal: false, vertical: true)
                                .frame(maxWidth: .infinity, minHeight: 44)
                        }
                        .buttonStyle(.bordered)
                        .disabled(store.state.connection != .online)
                        .accessibilityIdentifier("core.action.disconnect")
                        Button(action: store.reconnect) {
                            Text("重新连接并核对")
                                .fixedSize(horizontal: false, vertical: true)
                                .frame(maxWidth: .infinity, minHeight: 44)
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(store.configurationError != nil || store.state.connection == .connecting)
                        .accessibilityIdentifier("core.action.reconnect")
                        Text("断开只停止本机收取结果。返回后查询原操作，草稿仍需显式发送。")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                PreviewPanel {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("本轮联调回执").font(.headline)
                        diagnostic("本机显式提交数", String(store.state.submissionCount), "core.submissionCount")
                        diagnostic("客户端阶段", store.state.phase.rawValue, "core.phase")
                        diagnostic("连接状态", store.state.connection.rawValue, "core.connection")
                        diagnostic("原操作", store.state.operationID ?? "none", "core.operationID")
                        diagnostic("回合", store.state.turnID ?? "none", "core.turnID")
                        diagnostic("Core 运行代次", store.state.coreGeneration ?? "none", "core.generation")
                        diagnostic("已核对响应代次", String(store.state.lastAppliedLease), "core.appliedLease")
                        diagnostic("所有者", store.state.scope?.ownerID ?? "none", "core.ownerID")
                        diagnostic("角色", store.state.scope?.characterID ?? "none", "core.characterID")
                        diagnostic("会话", store.state.scope?.conversationID ?? "none", "core.conversationID")
                        diagnostic("效果状态", store.state.effectState ?? "none", "core.effectState")
                        diagnostic("停止受理", store.state.cancellationAccepted.map { $0 ? "true" : "false" } ?? "none", "core.cancelAccepted")
                    }
                }
            }
            .padding()
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle("Core 连接")
    }

    private func diagnostic(_ title: String, _ value: String, _ identifier: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(value)
                .font(.caption.monospaced())
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier(identifier)
        }
    }
}

@MainActor
private struct CoreDisclosure: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label("Mac Core 本机联调", systemImage: "desktopcomputer")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.teal)
            Text("本轮合成资料 · 实际 Core 进程与持久回执")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("core.disclosure")
    }
}

@MainActor
private struct CoreStatusPanel: View {
    @ObservedObject var store: CoreSessionStore

    var body: some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 8) {
                Text(connectionTitle)
                    .font(.headline)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("core.connectionStatus")
                Text(phaseTitle)
                    .font(.subheadline.weight(.semibold))
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("core.status")
                if let error = store.configurationError {
                    Text(error)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("core.configurationError")
                } else if let error = store.state.error {
                    Text("连接或核对未完成（\(error)）。保留原操作，请在连接页重新连接后核对。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("core.error")
                } else {
                    Text("完整回复按 Core 回执核对；临时前缀不当作最终正文。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private var connectionTitle: String {
        switch store.state.connection {
        case .disconnected: return "Core 未连接"
        case .connecting: return "正在连接 Mac Core"
        case .online: return "Mac Core 已连接"
        case .unavailable: return "Core 连接暂不可用"
        }
    }

    private var phaseTitle: String {
        switch store.state.phase {
        case .idle: return "尚未发送"
        case .submitting: return "正在提交到 Mac Core"
        case .accepted: return "Core 已受理"
        case .streaming: return "Core 正在生成"
        case .cancelRequested: return "停止请求待核对"
        case .reconciling: return "正在核对原操作"
        case .completed: return "Core 回复已核对"
        case .interrupted: return "Core 回合已停止"
        case .unknown: return "Core 结果待核对"
        case .failed: return "Core 回合失败"
        }
    }
}
#endif
