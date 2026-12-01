#if DEBUG && targetEnvironment(simulator)
import AetheriaPreview
import SwiftUI

@MainActor
struct CoreConversationBinding: View {
    @ObservedObject var store: CoreSessionStore

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(store.currentConversationTitle)
                .font(.headline)
                .fixedSize(horizontal: false, vertical: true)
            if let scope = store.state.scope {
                Text("会话标识 \(scope.conversationID.prefix(12))")
                    .font(.caption.monospaced()).foregroundStyle(.primary)
                    .accessibilityLabel("当前会话标识 \(scope.conversationID)")
                    .accessibilityIdentifier("core.conversations.current")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

@MainActor
struct CoreConversationsView: View {
    @ObservedObject var store: CoreSessionStore
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    Color.clear.frame(height: 1).id("conversations-top")
                    CoreConversationBinding(store: store)
                    Text("选择同一伙伴的已有会话。草稿按会话保留，切换后仍需手动发送。")
                        .font(.subheadline).fixedSize(horizontal: false, vertical: true)
                    actions
                    Text(store.conversations.isLoading ? "正在读取" : "读取就绪")
                        .font(.caption).foregroundStyle(.secondary)
                        .accessibilityIdentifier("core.conversations.loading")
                    if let notice = store.conversationSelectionNotice {
                        Text(notice).font(.callout)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("core.conversations.notice")
                    }
                    if let error = store.conversationSelectionError {
                        Text(error).font(.callout)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("core.conversations.selectionError")
                    }
                    if let error = store.conversations.error {
                        Text(error == "conversations_scope_changed"
                             ? "已切换会话，请刷新列表后继续选择。"
                             : "会话列表未能更新（\(error)）。可重新连接后刷新，当前草稿保留。")
                            .font(.caption).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("core.conversations.error")
                    }
                    if let page = store.conversations.page {
                        Text("本页 \(page.items.count) 个会话")
                            .font(.caption).foregroundStyle(.secondary)
                            .accessibilityIdentifier("core.conversations.loaded")
                        if page.items.isEmpty {
                            Text("当前没有可选择的会话。")
                                .accessibilityIdentifier("core.conversations.empty")
                        }
                        ForEach(page.items) { item in row(item) }
                    } else {
                        Text(store.conversations.isLoading ? "正在读取会话列表…" : "刷新后查看已有会话。")
                            .foregroundStyle(.secondary)
                            .accessibilityIdentifier("core.conversations.unloaded")
                    }
                    Text("最多保留八份其他会话的未发送草稿。离开 App 本次运行后，草稿会清空。")
                        .font(.caption).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding()
            }
            .onChange(of: store.conversations.lastAppliedLease) { before, after in
                if after > before { proxy.scrollTo("conversations-top", anchor: .top) }
            }
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle("Core 会话")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear { store.openConversations() }
    }

    private var actions: some View {
        let layout = dynamicTypeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 12))
            : AnyLayout(HStackLayout(spacing: 12))
        return layout {
            Button(action: store.refreshConversations) {
                Text("刷新会话列表").frame(maxWidth: .infinity, minHeight: 44)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .buttonStyle(.bordered)
            .tint(.primary)
            .disabled(store.isSelectingConversation || !store.conversations.canLoadFirst)
            .accessibilityIdentifier("core.conversations.refresh")
            Button(action: store.nextConversations) {
                Text("下一页会话").frame(maxWidth: .infinity, minHeight: 44)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .buttonStyle(.bordered)
            .tint(.primary)
            .disabled(store.isSelectingConversation || !store.conversations.canLoadNext)
            .accessibilityIdentifier("core.conversations.next")
        }
    }

    private func row(_ item: CoreConversationItem) -> some View {
        let current = item.conversationID == store.state.scope?.conversationID
        return PreviewPanel {
            VStack(alignment: .leading, spacing: 8) {
                Text(item.displayTitle).font(.headline)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("core.conversations.title.\(item.conversationID)")
                Text("编号 \(item.number) · \(item.conversationID.prefix(12))")
                    .font(.caption.monospaced()).foregroundStyle(.primary)
                    .accessibilityLabel("会话编号 \(item.number)，标识 \(item.conversationID)")
                    .fixedSize(horizontal: false, vertical: true)
                Button { store.selectConversation(item) } label: {
                    Text(current ? "当前会话" : "在此会话聊天")
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .buttonStyle(.bordered)
                .tint(.primary)
                .disabled(current || !store.canSelectConversation)
                .accessibilityLabel(current ? "当前会话：\(item.displayTitle)，编号 \(item.number)"
                                     : "在\(item.displayTitle)聊天，会话编号 \(item.number)")
                .accessibilityIdentifier("core.conversations.select.\(item.conversationID)")
            }
        }
    }
}
#endif
