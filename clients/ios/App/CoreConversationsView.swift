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
                if store.rolesEnabled {
                    Text("\(store.state.displayName) · \(scope.characterID)")
                        .font(.subheadline)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("core.roles.current")
                }
                Text("会话标识 \(scope.conversationID.prefix(12))")
                    .font(.caption.monospaced()).foregroundStyle(.primary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("当前会话标识")
                    .accessibilityValue(scope.conversationID)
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
    @State private var managementPresented = false

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    Color.clear.frame(height: 1).id("conversations-top")
                    CoreConversationBinding(store: store)
                    Text(store.rolesEnabled ? "选择伙伴，再选择要打开的会话。" : "选择同一伙伴的已有会话。草稿按会话保留，切换后仍需手动发送。")
                        .font(.subheadline).fixedSize(horizontal: false, vertical: true)
                    if store.managementEnabled {
                        Button { managementPresented = true } label: {
                            Text(store.management.pending == nil ? "管理会话…" : "管理会话（待核对）")
                                .frame(maxWidth: .infinity, minHeight: 44)
                        }
                        .buttonStyle(.bordered).tint(.primary)
                        .accessibilityIdentifier("core.management.open")
                    }
                    if store.rolesEnabled {
                        rolePicker
                    } else {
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
        .sheet(isPresented: $managementPresented) {
            NavigationStack { CoreConversationManagementView(store: store) }
        }
    }

    @ViewBuilder private var rolePicker: some View {
        Button("刷新角色目录") { store.loadRoles() }
            .accessibilityIdentifier("core.roles.refresh")
            .disabled(!store.canBrowseRoles)
        if let notice = store.conversationSelectionNotice { Text(notice) }
        if let error = store.conversationSelectionError { Text(error) }
        if let error = store.roles.error {
            Text(reason(error)).accessibilityIdentifier("core.roles.error")
        }
        if store.roles.busy { ProgressView("正在核对角色与会话") }
        if store.roles.role == nil, let page = store.roles.directory {
            ForEach(page.items) { role in
                Button { store.browseRole(role) } label: {
                    VStack(alignment: .leading) {
                        Text(role.displayName)
                        Text(role.id).font(.caption.monospaced())
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }
                .accessibilityIdentifier("core.roles.role.\(role.id)")
                .disabled(!store.canBrowseRoles)
            }
            if page.next != nil {
                Button("下一页角色") { store.loadRoles(next: true) }
                    .disabled(!store.canBrowseRoles)
                    .accessibilityIdentifier("core.roles.next")
            }
        }
        if let role = store.roles.role, let page = store.roles.conversations {
            Text("\(role.displayName) 的会话").font(.headline)
            Text(role.id).font(.caption.monospaced())
            if page.items.isEmpty {
                Text("此角色暂无在用会话。").accessibilityIdentifier("core.roles.empty")
            }
            ForEach(page.items) { item in
                Button { store.selectRoleConversation(item) } label: {
                    VStack(alignment: .leading) {
                        Text("打开 \(item.displayTitle)")
                        Text(item.id).font(.caption.monospaced())
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }
                .disabled(!store.canBrowseRoles || (role.id == store.state.scope?.characterID && item.id == store.state.scope?.conversationID))
                .accessibilityIdentifier("core.roles.select.\(item.id)")
            }
            if page.nextCursor != nil {
                Button("下一页会话") { store.browseRole(role, next: true) }.disabled(!store.canBrowseRoles)
            }
        }
    }

    private func reason(_ code: String) -> String {
        switch code {
        case "archived", "not_found": return "目标已归档或不可用。请刷新角色目录。"
        case "version_conflict", "invalid_cursor": return "角色权限、资料或会话版本已变化。请刷新并重新确认。"
        case "stale_core", "transport": return "连接已改变。请重新连接并刷新角色目录。"
        case "unsupported_role_selection": return "当前 Core 不支持角色选择。"
        default: return "身份核对失败（\(code)）。原会话和草稿已保留，请刷新后重试。"
        }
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

@MainActor
private struct CoreConversationManagementView: View {
    @ObservedObject var store: CoreSessionStore
    @Environment(\.dismiss) private var dismiss
    @State private var titleInput = ""
    @State private var confirmation: CoreManagementCommand?
    @State private var showConfirmation = false
    @State private var confirmationMessage = ""
    @AccessibilityFocusState private var accessibilityFocus: Focus?
    private enum Focus { case target, active, reconcile, receipt }


    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    CoreConversationBinding(store: store).id("management-top")
                    Text("创建、改名、归档与恢复只修改会话目录，不会发送消息。归档不是删除，原历史和未发送草稿保留。")
                        .fixedSize(horizontal: false, vertical: true)
                    if let pending = store.management.pending {
                        Text("原管理请求尚未核对。请保持原目标并核对，不能另建请求。")
                            .accessibilityIdentifier("core.management.pending")
                        control("核对原请求", id: "core.management.reconcile",
                                disabled: !store.management.canReconcile) {
                            store.reconcileManagement()
                        }
                        .accessibilityFocused($accessibilityFocus, equals: .reconcile)
                        Text("操作：\(actionName(pending.action))")
                    } else {
                        if store.management.target == nil {
                            control("在用会话", id: "core.management.active", disabled: !store.management.canRead) {
                                store.loadManagement("active")
                            }
                            .accessibilityFocused($accessibilityFocus, equals: .active)
                            control("已归档会话", id: "core.management.archived", disabled: !store.management.canRead) {
                                store.loadManagement("archived")
                            }
                            if let page = store.management.page {
                                control("新建会话…", id: "core.management.create", disabled: !store.canManageWrite) {
                                    propose(.create, target: nil, permission: page.parent.permissionVersion)
                                }
                                Text("本页 \(page.items.count) 个\(store.management.filterState == "active" ? "在用" : "已归档")会话")
                                control("下一页", id: "core.management.next",
                                        disabled: !store.management.canRead || page.nextCursor == nil) {
                                    store.nextManagement()
                                }
                                ForEach(page.items) { item in
                                    PreviewPanel {
                                        Text(item.displayTitle).font(.headline)
                                        Text("编号 \(item.number) · \(item.conversationID.prefix(12))")
                                            .font(.caption.monospaced()).foregroundStyle(.primary)
                                            .accessibilityLabel("会话编号 \(item.number)，标识 \(item.conversationID)")
                                        control("查看管理操作…", id: "core.management.target.\(item.conversationID)",
                                                disabled: !store.management.canRead) {
                                            store.previewManagement(item.conversationID)
                                        }
                                    }
                                }
                            }
                        }
                        if let target = store.management.target {
                            PreviewPanel {
                                Text("目标：\(target.item.displayTitle)").font(.headline)
                                    .accessibilityIdentifier("core.management.targetName")
                                    .accessibilityFocused($accessibilityFocus, equals: .target)
                                Text("编号 \(target.item.number)，标识 \(target.item.conversationID)")
                                    .font(.caption.monospaced()).fixedSize(horizontal: false, vertical: true)
                                TextField("会话标题（可留空）", text: $titleInput)
                                    .submitLabel(.done)
                                    .textFieldStyle(.roundedBorder)
                                    .accessibilityIdentifier("core.management.title")
                                if !titleInput.isEmpty {
                                    control("清空标题输入", id: "core.management.clearTitle", disabled: !store.canManageWrite) {
                                        titleInput = ""
                                    }
                                }
                                control("重命名…", id: "core.management.rename",
                                        disabled: !store.canManageWrite || !CoreManagementCommand.validTitle(titleInput)) {
                                    propose(.rename, target: target.item, permission: target.permissionVersion)
                                }
                                if target.item.state == "active" {
                                    if target.item.conversationID == store.state.scope?.conversationID {
                                        Text("先切换到其他会话，再归档当前会话。").font(.caption)
                                    }
                                    control("归档…", id: "core.management.archive",
                                            disabled: !store.canManageWrite || target.item.conversationID == store.state.scope?.conversationID) {
                                        propose(.archive, target: target.item, permission: target.permissionVersion)
                                    }
                                } else {
                                    control("恢复…", id: "core.management.restore", disabled: !store.canManageWrite) {
                                        propose(.restore, target: target.item, permission: target.permissionVersion)
                                    }
                                }
                                control("关闭目标", id: "core.management.closeTarget", disabled: store.management.isBusy) {
                                    store.dismissManagementPreview()
                                }
                            }
                        }
                    }
                    if ProcessInfo.processInfo.arguments.contains("--preview-management-evidence") {
                        Text("管理核对记录")
                            .accessibilityValue(store.managementEvidence)
                            .accessibilityIdentifier("core.management.evidence")
                    }
                    if store.management.isBusy { ProgressView("正在核对…") }
                    if let error = store.management.error {
                        Text(error == "version_conflict" ? "目标已变化，请刷新、重新核对并确认。"
                             : "管理请求未能核对（\(error)）。若仍待核对，请使用原请求。")
                            .accessibilityIdentifier("core.management.error")
                    }
                    if let result = store.management.result, store.management.page == nil, store.management.target == nil {
                        Text("已核对\(actionName(result.action))回执。当前：\(result.current.displayTitle) · \(result.current.state == "active" ? "在用" : "已归档")")
                            .accessibilityIdentifier("core.management.receipt")
                            .accessibilityFocused($accessibilityFocus, equals: .receipt)
                        Text("请刷新目录。新建或恢复不会自动切换。")
                    }
                }
                .padding()
            }
            .onChange(of: store.management.target) { _, _ in
                proxy.scrollTo("management-top", anchor: .top)
            }
            .onChange(of: store.management.lastAppliedLease) { _, _ in
                proxy.scrollTo("management-top", anchor: .top)
            }
        }
        .navigationTitle("会话管理")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("关闭") { dismiss() } }
        }
        .onDisappear { store.dismissManagementPreview() }
        .onChange(of: store.management.target) { _, next in
            titleInput = next?.item.title ?? ""
            if next != nil { accessibilityFocus = .target }
        }
        .onChange(of: store.management.error) { _, error in
            if error != nil { accessibilityFocus = store.management.pending == nil ? .active : .reconcile }
        }
        .onChange(of: store.management.result) { _, next in
            if next != nil { accessibilityFocus = .receipt }
        }
        .alert("确认会话操作", isPresented: $showConfirmation) {
            Button("确认") {
                if let command = confirmation { store.submitManagement(command) }
                confirmation = nil
            }
            Button("取消", role: .cancel) { confirmation = nil }
        } message: {
            Text(confirmationMessage)
        }
    }

    private func control(_ label: String, id: String, disabled: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(label).frame(maxWidth: .infinity, minHeight: 44)
                .fixedSize(horizontal: false, vertical: true)
        }
        .buttonStyle(.bordered).tint(.primary)
        .disabled(disabled).accessibilityIdentifier(id)
    }

    private func actionName(_ action: CoreManagementAction) -> String {
        switch action {
        case .create: return "新建"
        case .rename: return "重命名"
        case .archive: return "归档"
        case .restore: return "恢复"
        }
    }

    private func propose(_ action: CoreManagementAction, target: CoreConversationItem?, permission: Int) {
        guard store.canManageWrite, let scope = store.state.scope,
              let command = try? CoreManagementCommand(scope: scope, action: action, target: target,
                    permissionVersion: permission, title: action == .rename ? titleInput : nil) else { return }
        confirmation = command
        let name = target.map { "\($0.displayTitle)（编号 \($0.number)，标识 \($0.conversationID)）" } ?? "新会话"
        switch action {
        case .create:
            confirmationMessage = "创建一个无标题会话。当前会话和草稿不会切换。"
        case .rename:
            confirmationMessage = "将 \(name) 改为「\(CoreManagementCommand.canonicalTitle(titleInput) ?? "无标题")」。"
        case .archive:
            confirmationMessage = "归档 \(name)。保留历史和草稿；结束该目标的旧队列与投递资格，不能撤回已经发生的外部动作。"
        case .restore:
            confirmationMessage = "恢复 \(name)。不会自动切换或发送。"
        }
        showConfirmation = true
    }
}
#endif
