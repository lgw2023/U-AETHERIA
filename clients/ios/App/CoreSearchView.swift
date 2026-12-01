#if DEBUG && targetEnvironment(simulator)
import AetheriaPreview
import SwiftUI

/// Current-conversation reads have their own state and never own a send/stop
/// action. The results ScrollView stays mounted behind the original preview,
/// preserving its actual content offset when the reader returns.
@MainActor
struct CoreSearchView: View {
    @ObservedObject var store: CoreSessionStore
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @FocusState private var queryFocused: Bool

    var body: some View {
        ZStack {
            results
                .opacity(store.search.isShowingLocation ? 0 : 1)
                .allowsHitTesting(!store.search.isShowingLocation)
                .accessibilityHidden(store.search.isShowingLocation)
            if store.search.isShowingLocation {
                original
                    .background(Color(uiColor: .systemGroupedBackground))
            }
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle("Core 搜索")
        // Both scroll views share one navigation bar. Its height must stay
        // fixed when the visible reader changes, including the first return.
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("收起键盘") { queryFocused = false }
                    .accessibilityIdentifier("core.search.keyboard.dismiss")
            }
        }
        // String equality folds canonically equivalent Unicode spellings;
        // A19 literal queries retain their exact UTF-8 identity.
        .onChange(of: Array(store.searchDraft.utf8)) { _, _ in store.searchInputChanged() }
        .onChange(of: store.searchSpeaker) { _, _ in store.searchInputChanged() }
    }

    private var results: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Color.clear.frame(height: 1).id("search-top")
                    searchForm
                    readStatus
                    if let page = store.search.results {
                        Text("本批 \(page.items.count) 条命中")
                            .font(.headline)
                            .accessibilityIdentifier("core.search.loaded")
                        Text("关键词：\(store.search.query)")
                            .font(.caption)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("core.search.activeQuery")
                        Text("结果保留本次搜索快照。新消息需重新搜索后查看。")
                            .font(.caption).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        if page.items.isEmpty {
                            Text(page.nextCursor == nil
                                 ? "这一批没有命中，已查完本次快照。"
                                 : "本批未命中，仍可继续查找较早消息。")
                                .fixedSize(horizontal: false, vertical: true)
                                .accessibilityIdentifier("core.search.empty")
                        }
                        ForEach(page.items) { item in resultRow(item) }
                        action("继续查找", "core.search.continue.bottom", enabled: store.search.canContinue,
                               perform: store.continueSearch)
                    } else {
                        Text("输入关键词，搜索当前会话已保存的消息。区分大小写和字形，按原文匹配。")
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("core.search.unloaded")
                    }
                }
                .padding()
            }
            .scrollDismissesKeyboard(.interactively)
            .onChange(of: store.search.lastAppliedSearchLease) { before, after in
                guard after > before, store.search.results != nil else { return }
                proxy.scrollTo("search-top", anchor: .top)
            }
        }
    }

    private var searchForm: some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 12) {
                Text("搜索当前会话").font(.headline)
                TextField("输入关键词", text: $store.searchDraft, axis: .vertical)
                    .lineLimit(1...3)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .focused($queryFocused)
                    .submitLabel(.search)
                    .onSubmit { submitSearch() }
                    .padding(12)
                    .background(Color(uiColor: .tertiarySystemFill), in: RoundedRectangle(cornerRadius: 12))
                    .accessibilityLabel("当前会话搜索关键词")
                    .accessibilityHint("独立于消息草稿；输入后显式搜索。关键词最多 128 个 Unicode 码点。")
                    .accessibilityIdentifier("core.search.query")
                Text("关键词为 1–128 个 Unicode 码点，区分大小写，按原文匹配。")
                    .font(.caption).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                actionsLayout {
                    speakerButton("全部", .all)
                    speakerButton("我的消息", .user)
                    speakerButton("助手消息", .assistant)
                }
                actionsLayout {
                    action(store.search.results == nil ? "搜索" : "重新搜索", "core.search.submit",
                           enabled: store.canSearch, perform: submitSearch)
                    action("继续查找", "core.search.continue", enabled: store.search.canContinue,
                           perform: store.continueSearch)
                }
            }
        }
    }

    private func submitSearch() {
        guard store.canSearch else { return }
        queryFocused = false
        store.searchMessages()
    }

    private func speakerButton(_ title: String, _ speaker: CoreHistorySearchSpeaker) -> some View {
        Button { store.searchSpeaker = speaker } label: {
            Text(title).fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .buttonStyle(.bordered)
        .tint(.primary)
        .accessibilityValue(store.searchSpeaker == speaker ? "已选择" : "未选择")
        .accessibilityIdentifier("core.search.speaker.\(speaker.rawValue)")
        .overlay(alignment: .bottom) {
            Capsule().fill(Color.primary).frame(height: 2)
                .opacity(store.searchSpeaker == speaker ? 1 : 0)
                .accessibilityHidden(true)
        }
    }

    private var readStatus: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(store.search.isLoading ? "正在读取…" : "读取就绪")
                .accessibilityIdentifier("core.search.loading")
            if !store.search.isOnline {
                Text("已断开，保留已读取内容。重新连接后可继续查找或核对原文。")
                    .accessibilityIdentifier("core.search.offline")
            }
            if store.search.requiresReload {
                Text("搜索快照已失效，请返回结果并重新搜索。")
                    .accessibilityIdentifier("core.search.reload")
            } else if let error = store.search.error {
                Text("读取未完成（\(error)）。可重试；已读取内容保持。")
                    .accessibilityIdentifier("core.search.error")
            }
        }
        .font(.caption).foregroundStyle(.secondary)
        .fixedSize(horizontal: false, vertical: true)
    }

    private func resultRow(_ item: CoreHistorySearchItem) -> some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text(item.kind == "user" ? "我的消息" : "助手消息")
                        .font(.caption.weight(.semibold))
                    Spacer()
                    Image(systemName: "checkmark.circle.fill")
                        .opacity(store.search.selectedMessageID == item.messageID ? 1 : 0)
                        .accessibilityLabel("已选中的搜索结果")
                        .accessibilityHidden(store.search.selectedMessageID != item.messageID)
                }
                Text(item.summary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("core.search.summary.\(item.seq)")
                action("打开原文", "core.search.open.\(item.seq)", enabled: store.search.canLocate) {
                    queryFocused = false
                    store.locateSearchItem(item)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .id(item.messageID)
    }

    private var original: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Color.clear.frame(height: 1).id("context-top")
                    action("返回搜索结果", "core.search.back", enabled: true, perform: store.backToSearchResults)
                    Text("命中原文与前后文").font(.headline)
                    Text("保留搜索时的消息快照。查看前后文不会改变当前回合或草稿。")
                        .font(.caption).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    actionsLayout {
                        action("更早前文", "core.search.context.older", enabled: store.search.canLoadOlderContext,
                               perform: store.olderContext)
                        action("较新后文", "core.search.context.newer", enabled: store.search.canLoadNewerContext,
                               perform: store.newerContext)
                    }
                    action("核对原文", "core.search.context.reload", enabled: store.search.canLocate,
                           perform: store.reloadLocation)
                    readStatus
                    if let location = store.search.location {
                        Text("本页 \(location.page.items.count) 条原文记录")
                            .font(.caption)
                            .accessibilityIdentifier("core.search.context.loaded")
                        ForEach(location.page.items) { item in originalRow(item) }
                    }
                }
                .padding()
            }
            .onChange(of: store.search.lastAppliedLocateLease) { before, after in
                guard after > before, let page = store.search.location?.page else { return }
                if store.locationShowsTarget,
                   let selected = page.items.first(where: { $0.messageID == store.search.selectedMessageID }) {
                    proxy.scrollTo(selected.seq, anchor: .center)
                } else {
                    proxy.scrollTo("context-top", anchor: .top)
                }
            }
        }
    }

    private func originalRow(_ item: CoreHistoryItem) -> some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 8) {
                Text(roleTitle(item.kind)).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                if item.messageID == store.search.selectedMessageID {
                    Label("搜索命中", systemImage: "magnifyingglass")
                        .font(.caption.weight(.semibold))
                        .accessibilityIdentifier("core.search.context.target")
                }
                if item.contentOmitted {
                    Text("此条正文超过本页大小限制，当前页未载入正文。")
                        .accessibilityIdentifier("core.search.context.omitted.\(item.seq)")
                } else if let content = item.content {
                    highlighted(content, query: store.search.query)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("core.search.context.body.\(item.seq)")
                } else {
                    Text(item.kind == "terminal" ? "回合已结束。" : "此条记录没有正文。")
                        .accessibilityIdentifier("core.search.context.noContent.\(item.seq)")
                }
                if let state = item.state {
                    Text(stateTitle(state)).font(.caption)
                        .accessibilityIdentifier("core.search.context.state.\(item.seq)")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .overlay {
            RoundedRectangle(cornerRadius: 16)
                .stroke(Color.primary, lineWidth: item.messageID == store.search.selectedMessageID ? 2 : 0)
                .accessibilityHidden(true)
        }
        .id(item.seq)
    }

    /// A19 compares UTF-8 literally. Canonical-equivalent spellings are not
    /// interchangeable. Bound highlighting work while retaining the full body.
    private func highlighted(_ content: String, query: String) -> Text {
        guard !query.isEmpty else { return Text(content) }
        var result = Text("")
        var start = content.startIndex
        for _ in 0..<64 {
            guard start < content.endIndex,
                  let range = content.range(of: query, options: .literal, range: start..<content.endIndex)
            else { break }
            result = result + Text(String(content[start..<range.lowerBound]))
                + Text(String(content[range])).bold().underline()
            start = range.upperBound
        }
        return result + Text(String(content[start...]))
    }

    private func action(_ title: String, _ identifier: String, enabled: Bool,
                        perform: @escaping () -> Void) -> some View {
        Button(action: perform) {
            Text(title).fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .buttonStyle(.bordered)
        .tint(.primary)
        .disabled(!enabled)
        .accessibilityIdentifier(identifier)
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
#endif
