#if DEBUG && targetEnvironment(simulator)
import AetheriaPreview
import SwiftUI

private enum CoreWorkspaceDestination: Hashable {
    case memory, persona
}

@MainActor
struct CoreSessionRootView: View {
    @StateObject private var store = CoreSessionStore()
    @State private var workspacePaths: [Int: [CoreWorkspaceDestination]] = [:]
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        TabView(selection: $store.selectedTab) {
            workspaceTab(0) { CoreConversationView(store: store) }
                .tabItem { Label("对话", systemImage: "bubble.left.and.bubble.right") }
                .tag(0)
            NavigationStack { CoreConnectionView(store: store) }
                .tabItem { Label("连接", systemImage: "network") }
                .tag(1)
            workspaceTab(2) { CoreHistoryView(store: store) }
                .tabItem { Label("历史", systemImage: "clock.arrow.circlepath") }
                .tag(2)
            workspaceTab(3) { CoreSearchView(store: store) }
                .tabItem { Label("搜索", systemImage: "magnifyingglass") }
                .tag(3)
            if store.conversationsEnabled {
                NavigationStack { CoreConversationsView(store: store) }
                    .tabItem { Label("会话", systemImage: "list.bullet.rectangle") }
                    .tag(4)
            }
        }
        .onChange(of: store.bindingLease) { _, _ in workspacePaths.removeAll() }
        .onAppear {
            store.setActive(scenePhase == .active)
            if scenePhase == .active { store.connectIfNeeded() }
        }
        .onChange(of: scenePhase) { _, phase in
            store.setActive(phase == .active)
            if phase == .active { store.connectIfNeeded() }
        }
    }

    private func workspaceTab<Content: View>(_ tab: Int, @ViewBuilder content: () -> Content) -> some View {
        NavigationStack(path: Binding(
            get: { workspacePaths[tab, default: []] },
            set: { workspacePaths[tab] = $0 }
        )) {
            content()
                .toolbar { workspaceMenu(tab: tab, current: nil) }
                .navigationDestination(for: CoreWorkspaceDestination.self) { destination in
                    workspaceDestination(destination)
                        .toolbar { workspaceMenu(tab: tab, current: destination) }
                }
        }
    }

    @ViewBuilder
    private func workspaceDestination(_ destination: CoreWorkspaceDestination) -> some View {
        switch destination {
        case .memory:
            if let client = store.memory { CoreMemoryView(store: store, client: client) }
        case .persona:
            if let client = store.persona { CorePersonaView(store: store, client: client) }
        }
    }

    @ToolbarContentBuilder
    private func workspaceMenu(tab: Int, current: CoreWorkspaceDestination?) -> some ToolbarContent {
        if store.memory != nil || store.persona != nil {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    if store.memory != nil, current != .memory {
                        Button("角色长期记忆", systemImage: "book.closed") {
                            workspacePaths[tab] = [.memory]
                        }
                        .accessibilityIdentifier("core.workspace.memory")
                    }
                    if store.persona != nil, current != .persona {
                        Button("角色人格", systemImage: "person.crop.circle") {
                            workspacePaths[tab] = [.persona]
                        }
                        .accessibilityIdentifier("core.workspace.persona")
                    }
                    if tab != 0 || current != nil {
                        Button("返回对话", systemImage: "bubble.left") {
                            workspacePaths[tab] = []
                            workspacePaths[0] = []
                            store.selectedTab = 0
                        }
                        .accessibilityIdentifier("core.workspace.chat")
                    }
                } label: {
                    Label("当前会话工作区", systemImage: "square.grid.2x2")
                        .labelStyle(.iconOnly)
                }
                .accessibilityIdentifier("core.workspace.menu")
            }
        }
    }
}

@MainActor
private struct CoreConversationView: View {
    @ObservedObject var store: CoreSessionStore
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @FocusState private var composerFocused: Bool
    @AccessibilityFocusState(for: .voiceOver) private var resetAccessibilityFocused: Bool
    @AccessibilityFocusState(for: .voiceOver) private var draftAccessibilityFocused: Bool

    private enum ScrollTarget: Hashable { case composer }

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    CoreDisclosure()
                    if store.persona != nil {
                        NavigationLink("角色人格", value: CoreWorkspaceDestination.persona)
                            .accessibilityIdentifier("core.persona.open")
                    }
                    if store.memory != nil {
                        NavigationLink("角色长期记忆", value: CoreWorkspaceDestination.memory)
                            .accessibilityIdentifier("core.memory.open")
                    }
                    if store.conversationsEnabled { CoreConversationBinding(store: store) }
                    // Keep the editor above variable-height receipts. Applying a
                    // snapshot must not push a focused draft behind the keyboard.
                    controls
                    composer.id(ScrollTarget.composer)
                    CoreStatusPanel(store: store)
                    if store.state.operationID != nil, store.contextReset.pending == nil,
                       !store.operationIsFromPreviousContext || store.showsPreviousOperation { operationContent }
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
        .sheet(isPresented: Binding(
            get: { store.contextReset.preview != nil },
            set: { if !$0 { store.dismissResetPreview() } }
        ), onDismiss: { resetAccessibilityFocused = true }) {
            if let preview = store.contextReset.preview {
                CoreResetConfirmationView(store: store, preview: preview)
            }
        }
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
            if store.operationIsFromPreviousContext {
                Text("此前上下文的原操作")
                    .font(.headline)
                    .accessibilityIdentifier("core.reset.previousOperation")
            }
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
                    Text(store.operationIsFromPreviousContext ? "此前提交" : "本次显式提交")
                        .font(.caption.weight(.semibold))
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
                        Text(store.operationIsFromPreviousContext ? "此前 Core 已提交的回复" : "Core 已提交的回复")
                            .font(.caption.weight(.semibold))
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
                    .disabled(store.isSelectingConversation || !store.state.canCancel)
                    .accessibilityIdentifier("core.action.cancel")
                    Button(action: store.reconcile) {
                        Text(store.operationIsFromPreviousContext ? "核对此前原操作" : "核对原操作")
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, minHeight: 44)
                    }
                    .buttonStyle(.bordered)
                    .disabled(!store.canReconcileOperation)
                    .accessibilityIdentifier("core.action.reconcile")
                }
                if store.contextResetEnabled { resetControls }
            }
        }
    }

    @ViewBuilder private var resetControls: some View {
        let reset = store.contextReset
        if reset.pending != nil {
            Text(reset.isBusy ? "正在核对 Core 持久回执…" : "上下文重置结果待核对。请核对原请求，草稿仍然保留。")
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("core.reset.pending")
            Button(action: store.recoverReset) {
                Text("核对原重置请求").frame(minHeight: 44)
            }
                .buttonStyle(.bordered)
                .tint(.primary)
                .disabled(!store.canRecoverReset)
                .accessibilityIdentifier("core.reset.recover")
        } else {
            Button(action: store.previewReset) {
                Text(reset.isBusy ? "正在读取 Core 预览…" : "重新开始上下文…").frame(minHeight: 44)
            }
                .buttonStyle(.bordered)
                .tint(.primary)
                .disabled(!store.canPreviewReset)
                .accessibilityFocused($resetAccessibilityFocused)
                .accessibilityIdentifier("core.reset.open")
        }
        if let status = resetStatus {
            Text(status)
                .font(.callout)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("core.reset.status")
        }
        if reset.isArchived, let current = reset.result?.current {
            Text("当前上下文第 \(current.contextGeneration) 代")
                .font(.caption)
                .accessibilityIdentifier("core.reset.currentGeneration")
        }
        if ProcessInfo.processInfo.arguments.contains("--preview-context-reset-evidence") {
            Text(store.resetEvidence)
                .font(.system(size: 1))
                .foregroundStyle(.clear)
                .lineLimit(1)
                .accessibilityIdentifier("core.reset.evidence")
        }
    }

    private var resetStatus: String? {
        let reset = store.contextReset
        if reset.isArchived { return "当前会话或角色已归档。可继续查看历史，发送已暂停。" }
        if reset.pending != nil {
            return reset.isOnline ? nil : "重新连接 Mac Core 后可核对原请求。"
        }
        switch reset.error {
        case "version_conflict", "id_conflict":
            return "上下文或会话已更新。请重新读取预览并确认。"
        case "stale_core":
            return "Mac Core 已重新启动。请重新连接并读取预览。"
        case "unsupported_context_reset", "not_found":
            return "当前 Mac Core 未提供上下文重置。"
        case .some:
            return "未能读取上下文预览。请核对连接状态后重试。"
        case .none:
            break
        }
        if let current = reset.result?.current {
            return "当前上下文第 \(current.contextGeneration) 代。草稿仍待发送。"
        }
        if !reset.isOnline { return "连接 Mac Core 后可预览上下文重置。" }
        if !store.canPreviewReset && !reset.holdsWorkspace {
            return "请先核对当前回合或会话操作。"
        }
        return nil
    }

    private var composer: some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 12) {
                TextField("写下草稿", text: $store.draft, axis: .vertical)
                    .disabled(store.isSelectingConversation)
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
                if store.personaPending {
                    NavigationLink("人格操作待核对", value: CoreWorkspaceDestination.persona)
                        .accessibilityHint("保留草稿。核对原请求后可以发送。")
                        .accessibilityIdentifier("core.workspace.pendingPersona")
                } else if store.memoryPending {
                    NavigationLink("记忆审核待核对", value: CoreWorkspaceDestination.memory)
                        .accessibilityHint("保留草稿。核对原请求后可以发送。")
                        .accessibilityIdentifier("core.workspace.pendingMemory")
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
private struct CoreResetConfirmationView: View {
    @ObservedObject var store: CoreSessionStore
    let preview: CoreResetPreview
    @AccessibilityFocusState(for: .voiceOver) private var headingFocused: Bool

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    Text("核对当前会话")
                        .font(.headline)
                        .accessibilityAddTraits(.isHeader)
                        .accessibilityFocused($headingFocused)
                        .accessibilityIdentifier("core.reset.heading")
                    detail("角色", preview.characterName, id: "core.reset.character")
                    detail("会话", preview.title ?? "未命名会话", id: "core.reset.title")
                    detail("会话编号", String(preview.number), id: "core.reset.number")
                    Text("会话 ID \(preview.scope.conversationID)")
                        .textSelection(.enabled)
                        .accessibilityIdentifier("core.reset.conversationID")
                    detail("当前上下文代次", String(preview.versions.generation), id: "core.reset.generation")
                    Text("重新开始后，接下来的对话不再使用此前的近期聊天作为当前上下文。原聊天记录和未发送草稿仍然保留，已获准使用的长期记忆和人格仍然有效。")
                    Text("预览时，其他客户端尚待结束的旧回合数为 \(preview.pending.values.reduce(0, +))。已经发生的外部操作不会被撤回。")
                        .accessibilityIdentifier("core.reset.pendingTurns")
                    Button(role: .destructive, action: store.confirmReset) {
                        Text("重新开始").fontWeight(.semibold)
                            .foregroundStyle(.primary)
                            .frame(minHeight: 44)
                    }
                        .buttonStyle(.bordered)
                        .tint(.primary)
                        .disabled(!store.canConfirmReset)
                        .accessibilityIdentifier("core.reset.confirm")
                    if ProcessInfo.processInfo.arguments.contains("--preview-context-reset-evidence") {
                        Text(store.resetEvidence)
                            .font(.system(size: 1))
                            .foregroundStyle(.clear)
                            .lineLimit(1)
                            .accessibilityIdentifier("core.reset.previewEvidence")
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding()
            }
            .navigationTitle("重新开始上下文")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消", action: store.dismissResetPreview)
                        .tint(.primary)
                        .accessibilityIdentifier("core.reset.cancel")
                }
            }
            .onAppear { headingFocused = true }
        }
    }

    private func detail(_ label: String, _ value: String, id: String) -> some View {
        LabeledContent {
            Text(value).foregroundStyle(.primary)
        } label: {
            Text(label).fontWeight(.semibold)
        }
        .accessibilityIdentifier(id)
    }
}

@MainActor
private struct CoreHistoryView: View {
    @ObservedObject var store: CoreSessionStore
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                // The header participates in the same scrolling content as
                // messages, so accessibility text sizes cannot consume the
                // entire viewport or leave controls outside its reachable area.
                VStack(alignment: .leading, spacing: 12) {
                    Color.clear.frame(height: 1).id("history-top")
                    header
                    if let page = store.history.page {
                        Text("本页 \(page.items.count) 条记录")
                            .font(.caption).foregroundStyle(.secondary)
                            .accessibilityIdentifier("core.history.loaded")
                        if page.items.isEmpty {
                            Text("当前会话还没有已保存记录。")
                                .accessibilityIdentifier("core.history.empty")
                        }
                        ForEach(page.items) { item in
                            historyRow(item)
                        }
                    } else {
                        Text("连接后载入最近消息。草稿和当前回合在“对话”页。")
                            .foregroundStyle(.secondary)
                            .accessibilityIdentifier("core.history.unloaded")
                    }
                    Color.clear.frame(height: 1).id("history-bottom")
                }
                .padding(.horizontal)
                .padding(.vertical, 12)
            }
            .onChange(of: store.history.lastAppliedPageLease) { previous, current in
                guard current > previous, store.history.page != nil else { return }
                // A successful explicit load can return an identical page.
                // It still fulfills "back to latest"; status-only reads never
                // change this lease and cannot move the reader.
                proxy.scrollTo(store.historyShowsNewest ? "history-bottom" : "history-top",
                               anchor: store.historyShowsNewest ? .bottom : .top)
            }
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle("Core 历史")
        .onAppear { store.openHistory() }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("当前会话的已保存记录")
                .font(.headline)
                .fixedSize(horizontal: false, vertical: true)
            ZStack(alignment: .topLeading) {
                // Reserve both notices' full wrapped height. A status update
                // changes their text without shifting the message rows below.
                Text("有新消息，点“回到最新”后查看。")
                    .hidden().accessibilityHidden(true)
                Text("翻页保留当前阅读快照，当前回合继续运行。")
                    .hidden().accessibilityHidden(true)
                Text(store.history.hasNewMessages
                     ? "有新消息，点“回到最新”后查看。"
                     : "翻页保留当前阅读快照，当前回合继续运行。")
                    .accessibilityIdentifier("core.history.notice")
            }
            .font(.caption)
            .fixedSize(horizontal: false, vertical: true)
            controls
            Button("搜索当前会话") { store.selectedTab = 3 }
                .buttonStyle(.bordered)
                .tint(.primary)
                .frame(minHeight: 44)
                .accessibilityIdentifier("core.history.search")
            actionsLayout {
                Text(store.history.isOnline ? "Mac Core 已连接" : "已断开，仅显示已读取的这一页")
                    .font(.caption2)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(store.history.isLoading || store.history.isCheckingForUpdates ? "正在读取…" : "读取就绪")
                    .font(.caption2)
                    .fixedSize(horizontal: true, vertical: true)
                    .accessibilityIdentifier("core.history.loading")
            }
            .foregroundStyle(.secondary)
            if store.history.requiresReload {
                Text("历史阅读快照已失效，请重新载入最近消息。")
                    .font(.caption)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("core.history.reload")
            } else if let error = store.history.error {
                Text("历史读取未完成（\(error)）。已读取的页面保留，可重试或回到最新。")
                    .font(.caption)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("core.history.error")
            }
        }
    }

    private var controls: some View {
        VStack(spacing: 8) {
            actionsLayout {
                historyButton("更早消息", "core.history.older", enabled: store.history.canLoadOlder,
                              action: store.olderHistory)
                historyButton("较新消息", "core.history.newer", enabled: store.history.canLoadNewer,
                              action: store.newerHistory)
            }
            actionsLayout {
                historyButton(store.history.page == nil ? "载入最近消息" : "回到最新",
                              "core.history.latest", enabled: store.history.canLoadLatest,
                              action: store.latestHistory)
                historyButton("核对新消息", "core.history.check", enabled: store.history.canCheckForUpdates,
                              action: store.checkHistory)
            }
        }
    }

    private func historyButton(_ title: String, _ identifier: String, enabled: Bool,
                               action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title).fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .buttonStyle(.bordered)
        .tint(.primary)
        .disabled(!enabled)
        .accessibilityIdentifier(identifier)
    }

    private func historyRow(_ item: CoreHistoryItem) -> some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 8) {
                Text(roleTitle(item.kind))
                    .font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                if item.contentOmitted {
                    Text("此条正文超过本页大小限制，当前页未载入正文。")
                        .accessibilityIdentifier("core.history.omitted.\(item.seq)")
                } else if let content = item.content {
                    Text(content).textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("core.history.body.\(item.seq)")
                } else {
                    Text(item.kind == "terminal" ? "回合已结束。" : "此条记录没有正文。")
                        .foregroundStyle(.secondary)
                        .accessibilityIdentifier("core.history.noContent.\(item.seq)")
                }
                if let state = item.state {
                    Text(stateTitle(state)).font(.caption)
                        .accessibilityIdentifier("core.history.state.\(item.seq)")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .id(item.seq)
    }

    private var actionsLayout: AnyLayout {
        dynamicTypeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
            : AnyLayout(HStackLayout(alignment: .center, spacing: 8))
    }

    private func roleTitle(_ kind: String) -> String {
        switch kind {
        case "user": return "我"
        case "assistant": return "角色"
        case "tool_call": return "工具调用记录"
        case "tool_result": return "工具结果记录"
        default: return "回合状态记录"
        }
    }

    private func stateTitle(_ state: String) -> String {
        switch state {
        case "completed": return "已完成"
        case "cancelled": return "已停止"
        case "failed": return "失败"
        case "unknown": return "结果待核对"
        default: return state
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
                        if ProcessInfo.processInfo.arguments.contains("--preview-history-evidence") {
                            diagnostic("当前历史页回执", store.historyReceipt, "core.history.receipt")
                            diagnostic("历史响应代次", String(store.history.lastAppliedLease), "core.history.appliedLease")
                        }
                        if ProcessInfo.processInfo.arguments.contains("--preview-search-evidence") {
                            diagnostic("搜索结果回执", store.searchReceipt, "core.search.receipt")
                            diagnostic("原文回执", store.locationReceipt, "core.search.locationReceipt")
                            diagnostic("搜索响应代次", String(store.search.lastAppliedSearchLease), "core.search.appliedLease")
                            diagnostic("原文响应代次", String(store.search.lastAppliedLocateLease), "core.search.locationLease")
                            diagnostic("搜索读取请求数", String(store.search.requestCount), "core.search.requestCount")
                            diagnostic("选中消息", store.search.selectedMessageID ?? "none", "core.search.selectedMessageID")
                        }
                        if ProcessInfo.processInfo.arguments.contains("--preview-conversations-evidence") {
                            diagnostic("会话目录回执", store.conversationsReceipt, "core.conversations.receipt")
                            if store.rolesEnabled && ProcessInfo.processInfo.arguments.contains("--preview-role-evidence") {
                                Text("角色核对记录").accessibilityValue(store.roleEvidence)
                                    .accessibilityIdentifier("core.roles.trace")
                            }
                            diagnostic("已绑定会话回执", store.conversationSessionReceipt, "core.conversations.sessionReceipt")
                            diagnostic("已应用会话选择代次", String(store.bindingLease), "core.conversations.bindingLease")
                            diagnostic("普通历史已清空", String(store.history.page == nil), "core.conversations.historyCleared")
                            diagnostic("搜索结果已清空", String(store.search.results == nil), "core.conversations.searchCleared")
                            diagnostic("定位原文已清空", String(store.search.location == nil), "core.conversations.locationCleared")
                        }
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
        if store.contextReset.pending != nil { return "等待上下文重置回执" }
        if store.operationIsFromPreviousContext {
            if !store.showsPreviousOperation { return "当前上下文尚未发送" }
            switch store.state.phase {
            case .reconciling: return "正在核对此前原操作"
            case .completed: return "此前原操作的回复已核对"
            case .interrupted: return "此前原操作已停止"
            default: return "此前原操作的结果"
            }
        }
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
