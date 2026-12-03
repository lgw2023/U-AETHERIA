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
    @Published private(set) var history = CoreHistorySession()
    @Published private(set) var historyShowsNewest = true
    @Published var selectedTab = 0
    @Published var searchDraft = ""
    @Published var searchSpeaker = CoreHistorySearchSpeaker.all
    @Published private(set) var search = CoreHistorySearchSession()
    @Published private(set) var locationShowsTarget = true
    @Published private(set) var conversations = CoreConversationsSession()
    @Published private(set) var isSelectingConversation = false
    @Published private(set) var conversationSelectionError: String?
    @Published private(set) var selectedConversation: CoreConversationItem?
    @Published private(set) var bindingLease: UInt64 = 0
    @Published private(set) var management = CoreManagementSession()
    @Published private(set) var contextReset = CoreResetSession()
    @Published private(set) var previousContextOperation: String?
    @Published private(set) var showsPreviousOperation = false
    @Published private(set) var roles = CoreRolesSession()
    private let roleTrace = ProcessInfo.processInfo.arguments.contains("--preview-role-evidence") ? CoreRoleTrace() : nil
    var roleEvidence: String { (try? roleTrace?.json()) ?? "[]" }
    @Published private(set) var memoryPending = false
    private(set) var memory: CoreMemoryClient?
    let memoryTrace = ProcessInfo.processInfo.arguments.contains("--preview-memory-evidence") ? CoreRoleTrace() : nil
    var canStartMemoryWrite: Bool {
        state.canSelectConversation && !isSelectingConversation && !roles.busy && management.pending == nil &&
        !contextReset.holdsWorkspace && !contextReset.isArchived && selectedConversation?.state != "archived" && !controlPending
    }
    @Published private(set) var personaPending = false
    private(set) var persona: CorePersonaClient?
    let personaTrace = ProcessInfo.processInfo.arguments.contains("--preview-persona-evidence") ? CoreRoleTrace() : nil
    private var controlPending: Bool { memoryPending || personaPending }
    var canStartPersonaWrite: Bool { canStartMemoryWrite }
    let rolesEnabled: Bool
    private var rolesClient: CoreRolesClient?
    let contextResetEnabled: Bool
    let conversationsEnabled: Bool
    let managementEnabled: Bool

    private var configuration: CorePreviewConfiguration?
    private var client: CorePreviewClient?
    private var historyClient: CoreHistoryClient?
    private var searchClient: CoreHistorySearchClient?
    private var conversationsClient: CoreConversationsClient?
    private var managementClient: CoreConversationManagementClient?
    private var contextResetClient: CoreContextResetClient?
    private var candidateClient: CorePreviewClient?
    private var clientEpoch: UInt64 = 0
    private var nextClientEpoch: UInt64 = 0
    private var drafts = CoreConversationDrafts()
    private struct PendingSelection {
        let epoch: UInt64
        let source: CorePreviewScope
        let sourceDraft: String
        let permissionVersion: Int
        let item: CoreConversationItem
        let transition: CoreConversationDraftTransition
    }
    private var pendingSelection: PendingSelection?
    private var didStart = false
    private var didOpenHistory = false
    private var didRequestInitialHistory = false

    init(encodedConfiguration: String? = ProcessInfo.processInfo.environment["AETHERIA_CORE_CONFIG_BASE64"],
         conversationsEnabled: Bool = ProcessInfo.processInfo.arguments.contains("--preview-core-conversations"),
         managementEnabled: Bool = ProcessInfo.processInfo.arguments.contains("--preview-core-management"),
         contextResetEnabled: Bool = ProcessInfo.processInfo.arguments.contains("--preview-core-context-reset"),
         rolesEnabled: Bool = ProcessInfo.processInfo.arguments.contains("--preview-core-roles")) {
        self.conversationsEnabled = conversationsEnabled
        self.managementEnabled = conversationsEnabled && managementEnabled
        self.contextResetEnabled = self.managementEnabled && contextResetEnabled
        self.rolesEnabled = self.contextResetEnabled && rolesEnabled
        do {
            guard let encodedConfiguration else {
                configurationError = "缺少本轮 Core 联调配置，请通过正式验收入口启动。"
                return
            }
            let configuration = try CorePreviewConfiguration(base64Encoded: encodedConfiguration)
            self.configuration = configuration
            historyClient = CoreHistoryClient(configuration: configuration) { [weak self] history in
                self?.history = history
            }
            searchClient = CoreHistorySearchClient(configuration: configuration) { [weak self] search in
                self?.search = search
            }
            if conversationsEnabled {
                conversationsClient = CoreConversationsClient(configuration: configuration) { [weak self] directory in
                    self?.receiveConversations(directory)
                }
            }
            if self.managementEnabled {
                managementClient = CoreConversationManagementClient(configuration: configuration) { [weak self] next in
                    self?.receiveManagement(next)
                }
            }
            if self.contextResetEnabled {
                contextResetClient = CoreContextResetClient(configuration: configuration) { [weak self] next in
                    self?.receiveReset(next)
                }
            }
            if self.rolesEnabled {
                let trace = roleTrace
                rolesClient = CoreRolesClient(configuration: configuration, observe: trace.map { recorder in { @Sendable in recorder.append($0) } }) { [weak self] next in
                    self?.roles = next
                    self?.isSelectingConversation = next.selecting
                }
            }
            if ProcessInfo.processInfo.arguments.contains("--preview-core-persona") {
                let transport = CorePersonaTransport(configuration: configuration, observe: personaTrace.map { recorder in { @Sendable in recorder.append($0) } })
                persona = CorePersonaClient(transport: transport) { [weak self] pending in
                    self?.personaPending = pending
                    self?.updateRoleAvailability()
                }
            }
            if ProcessInfo.processInfo.arguments.contains("--preview-core-memory") {
                let trace = memoryTrace
                let transport = CoreMemoryTransport(configuration: configuration, observe: trace.map { recorder in { @Sendable in recorder.append($0) } })
                memory = CoreMemoryClient(transport: transport) { [weak self] pending in
                    if pending { self?.persona?.retire() }
                    self?.memoryPending = pending
                    self?.updateRoleAvailability()
                }
            }
            client = CorePreviewClient(configuration: configuration) { [weak self] state in
                guard self?.clientEpoch == 0 else { return }
                self?.receive(state)
            }
        } catch {
            // Do not display the raw launch payload, endpoint, token or decoder text.
            configurationError = "本轮 Core 联调配置无效，请重新运行正式验收入口。"
        }
    }

    var draftLength: Int { draft.unicodeScalars.count }
    var canSend: Bool {
        !controlPending && !isSelectingConversation && management.pending == nil && !contextReset.holdsWorkspace
            && !contextReset.isArchived && state.canSend && !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && draftLength <= 4_000
    }

    func connectIfNeeded() {
        guard !didStart, client != nil else { return }
        didStart = true
        client?.connect()
    }

    func sendDraft() {
        guard canSend, client?.send(text: draft) == true else { return }
        previousContextOperation = nil
        showsPreviousOperation = false
        draft = ""
        explicitSendCount += 1
        announce("已向本轮 Mac Core 提交，正在核对实际操作。")
    }

    func cancel() { if !isSelectingConversation { client?.cancel() } }
    var canReconcileOperation: Bool {
        !isSelectingConversation && !contextReset.holdsWorkspace && state.canReconcile
    }

    var operationIsFromPreviousContext: Bool {
        previousContextOperation != nil && previousContextOperation == state.operationID
    }

    func reconcile() {
        guard canReconcileOperation else { return }
        if operationIsFromPreviousContext { showsPreviousOperation = true }
        client?.reconcile()
    }
    func disconnect() { retireCandidate(); client?.disconnect() }
    func reconnect() {
        retireCandidate()
        if let command = persona?.pending {
            client?.reconnectForPersona(command)
        } else if let command = memory?.pending {
            client?.reconnectForMemory(command)
        } else if let command = contextReset.pending {
            client?.reconnectForContextReset(command)
        } else {
            client?.reconnect()
        }
    }
    func setActive(_ active: Bool) {
        if !active { retireCandidate() }
        client?.setActive(active)
    }

    var canSelectConversation: Bool {
        conversationsEnabled && !controlPending && !isSelectingConversation && management.pending == nil
            && !contextReset.holdsWorkspace && state.canSelectConversation
            && conversations.page?.parent.state == "active" && !conversations.requiresReload
    }

    var currentConversationTitle: String {
        if let current = contextReset.result?.current, current.conversationID == state.scope?.conversationID,
           current.metadataRevision >= (selectedConversation?.metadataRevision ?? 0) {
            return current.title ?? "会话 \(current.number)"
        }
        return selectedConversation?.displayTitle ?? "当前会话"
    }

    var conversationSelectionNotice: String? {
        if contextReset.holdsWorkspace { return "请先完成上下文预览或核对重新开始的原请求。" }
        if management.pending != nil { return "会话管理结果尚待核对。请进入管理页核对原请求，当前草稿保留。" }
        if isSelectingConversation { return "正在核对所选会话，原草稿保留。" }
        if state.operationID != nil && ![.completed, .interrupted, .failed].contains(state.phase) {
            return "当前回合尚未核对到终态。可先停止并核对原操作，再切换会话。"
        }
        if state.connection != .online { return "重新连接后可选择会话，草稿仍按原会话保留。" }
        if conversations.page?.parent.state == "archived" { return "当前伙伴已归档，暂时不能切换会话。" }
        return nil
    }

    var canManageWrite: Bool {
        managementEnabled && !controlPending && !isSelectingConversation && !contextReset.holdsWorkspace
            && state.canSelectConversation && management.canRead
    }

    func loadManagement(_ filter: String) { _ = managementClient?.loadFirst(filterState: filter) }
    func nextManagement() { _ = managementClient?.loadNext() }
    func previewManagement(_ id: String) { _ = managementClient?.preview(id: id) }
    func dismissManagementPreview() { managementClient?.dismissPreview() }

    private var lastManagementCommand: CoreManagementCommand?

    func submitManagement(_ command: CoreManagementCommand) {
        guard canManageWrite else { return }
        if managementClient?.submit(command) == true,
           ProcessInfo.processInfo.arguments.contains("--preview-management-evidence") { lastManagementCommand = command }
    }

    func reconcileManagement() {
        guard managementEnabled, !isSelectingConversation, !contextReset.holdsWorkspace,
              state.canSelectConversation else { return }
        _ = managementClient?.reconcile()
    }

    private func receiveManagement(_ next: CoreManagementSession) {
        let oldKey = management.result?.requestKey
        management = next
        updateRoleAvailability()
        if let result = next.result, result.requestKey != oldKey, next.scope == state.scope {
            if result.current.conversationID == state.scope?.conversationID {
                persona?.retire()
                memory?.invalidate(permission: nil, active: result.current.state == "active")
                selectedConversation = result.current
                if result.current.state == "active" {
                    contextResetClient?.observeActiveConversation()
                }
            }
            // A live directory loaded before a write is not authoritative after
            // the write. Discard its cursor and rows; the user refreshes.
            conversationsClient?.retire()
            conversationsClient?.bind(scope: state.scope, active: state.isActive, online: state.connection == .online)
            announce("会话管理回执已核对，请刷新目录。草稿保留。")
        }
    }

    private var workspaceAvailableForReset: Bool {
        contextResetEnabled && !controlPending && !isSelectingConversation && management.pending == nil && state.canSelectConversation
    }

    var canPreviewReset: Bool { workspaceAvailableForReset && contextReset.canPreview }
    var canConfirmReset: Bool { workspaceAvailableForReset && contextReset.preview != nil && !contextReset.isBusy }
    var canRecoverReset: Bool { workspaceAvailableForReset && contextReset.canRecover }

    func previewReset() {
        guard canPreviewReset else { return }
        _ = contextResetClient?.preview()
    }

    func dismissResetPreview() { contextResetClient?.dismissPreview() }

    func confirmReset() {
        guard canConfirmReset else { return }
        if contextResetClient?.confirm() == true,
           ProcessInfo.processInfo.arguments.contains("--preview-context-reset-evidence") {
            lastResetCommand = contextReset.pending
        }
    }

    func recoverReset() {
        guard canRecoverReset else { return }
        _ = contextResetClient?.recover()
    }

    private var lastResetCommand: CoreResetCommand?

    private func receiveReset(_ next: CoreResetSession) {
        if let result = next.result, result.requestKey != contextReset.result?.requestKey,
           result.scope == state.scope {
            previousContextOperation = state.operationID
            showsPreviousOperation = false
            announce(next.isArchived ? "原重置回执已核对，当前会话已归档。" : "上下文已重新开始，草稿仍未发送。")
        } else if next.error == "reset_unknown", contextReset.error != next.error {
            announce("上下文重置结果待核对。")
        }
        contextReset = next
        updateRoleAvailability()
    }

    var resetEvidence: String {
        guard let scope = contextReset.scope else { return "{}" }
        var record = receiptScope(scope)
        record["explicit_sends"] = explicitSendCount
        record["pending"] = contextReset.pending != nil
        record["error"] = contextReset.error
        record["is_archived"] = contextReset.isArchived
        record["previous_operation"] = previousContextOperation
        if let command = contextReset.pending ?? lastResetCommand,
           command.canReplay(in: scope) {
            record["request_key"] = command.requestKey
            record["payload"] = resetJSONObject(command.versions)
        }
        if let preview = contextReset.preview,
           var row = resetJSONObject(preview.versions) as? [String: Any] {
            row["owner_id"] = scope.ownerID
            row["character_id"] = scope.characterID
            row["conversation_id"] = scope.conversationID
            row["character_name"] = preview.characterName
            row["number"] = preview.number
            row["title"] = preview.title as Any? ?? NSNull()
            row["pending"] = preview.pending
            record["preview"] = row
        }
        if let result = contextReset.result {
            record["result_key"] = result.requestKey
            record["receipt"] = resetJSONObject(result.receipt)
            record["current"] = resetJSONObject(result.current)
        }
        return receiptJSON(record)
    }

    private func resetJSONObject<T: Encodable>(_ value: T) -> Any? {
        guard let data = try? JSONEncoder().encode(value) else { return nil }
        return try? JSONSerialization.jsonObject(with: data)
    }

    func openConversations() {
        if rolesEnabled {
            if roles.directory == nil { loadRoles() }
            return
        }
        if conversations.page == nil, !conversations.requiresReload { _ = conversationsClient?.loadFirst() }
    }
    func refreshConversations() { _ = conversationsClient?.loadFirst() }
    func nextConversations() { _ = conversationsClient?.loadNext() }

    /// A directory row never mutates the active operation. Build a separate
    /// candidate and commit the workspace only after its own handshake succeeds.
    func selectConversation(_ item: CoreConversationItem) {
        guard !rolesEnabled, let source = state.scope, item.conversationID != source.conversationID else { return }
        guard canSelectConversation, conversations.page?.items.contains(item) == true,
              let permissionVersion = conversations.page?.parent.permissionVersion,
              let configuration, nextClientEpoch < UInt64.max else { return }
        let target = CoreConversationTarget(scope: source, conversationID: item.conversationID)
        let transition: CoreConversationDraftTransition
        do {
            transition = try drafts.preparingSwitch(from: source, currentDraft: draft, to: target.scope)
        } catch let error as CoreConversationDraftError {
            conversationSelectionError = error == .capacity
                ? "已保留八份其他会话草稿。请先回到其中一份并发送或清空，再打开新的会话。"
                : "请先将当前草稿缩短至 4,000 个 Unicode 码点以内，原文字已保留。"
            return
        } catch {
            conversationSelectionError = "所选会话暂不可用，原会话和草稿已保留。"
            return
        }
        nextClientEpoch += 1
        let epoch = nextClientEpoch
        pendingSelection = PendingSelection(epoch: epoch, source: source, sourceDraft: draft,
                                            permissionVersion: permissionVersion,
                                            item: item, transition: transition)
        isSelectingConversation = true
        conversationSelectionError = nil
        let candidate = CorePreviewClient(configuration: configuration,
            transport: CorePreviewTransport(configuration: configuration, conversation: target)) { [weak self] next in
                self?.receiveCandidate(next, epoch: epoch)
            }
        candidateClient = candidate
        candidate.connect()
    }

    private func receiveCandidate(_ next: CorePreviewSession, epoch: UInt64) {
        if clientEpoch == epoch { receive(next); return }
        guard let pending = pendingSelection, pending.epoch == epoch else { return }
        guard next.connection == .online else {
            if next.error != nil || next.connection == .unavailable {
                retireCandidate()
                conversationSelectionError = "核对所选会话失败，原会话与草稿已保留。请刷新列表后重试。"
            }
            return
        }
        guard !controlPending, management.pending == nil, !contextReset.holdsWorkspace,
              state.scope == pending.source, state.canSelectConversation,
              conversations.scope == pending.source, !conversations.requiresReload,
              conversations.page?.parent.state == "active",
              conversations.page?.parent.permissionVersion == pending.permissionVersion,
              draft == pending.sourceDraft, next.isActive,
              let scope = next.scope,
              scope.bridgeID == pending.source.bridgeID,
              scope.ownerID == pending.source.ownerID,
              scope.characterID == pending.source.characterID,
              scope.conversationID == pending.item.conversationID,
              let candidate = candidateClient else {
            retireCandidate()
            conversationSelectionError = "切换期间当前状态已改变，原会话与草稿已保留。"
            return
        }
        install(candidate, epoch: epoch, transition: pending.transition, item: pending.item)
    }

    private func updateRoleAvailability() {
        let available = !controlPending && state.canSelectConversation && !contextReset.holdsWorkspace && management.pending == nil
        rolesClient?.bind(available ? state.scope : nil)
    }

    var canBrowseRoles: Bool {
        rolesEnabled && !controlPending && state.canSelectConversation && !roles.busy && !contextReset.holdsWorkspace && management.pending == nil
    }

    func loadRoles(next: Bool = false) {
        guard canBrowseRoles else { return }
        conversationSelectionError = nil
        rolesClient?.roles(next: next)
    }

    func browseRole(_ role: CoreRole, next: Bool = false) {
        guard canBrowseRoles else { return }
        rolesClient?.browse(role, next: next)
    }

    func selectRoleConversation(_ item: CoreConversationItem) {
        guard canBrowseRoles, let source = state.scope, let configuration, nextClientEpoch < UInt64.max else { return }
        let originalDraft = draft
        let originalLease = bindingLease
        conversationSelectionError = nil
        rolesClient?.select(item) { [weak self] selected in
            guard let self else { return }
            guard self.bindingLease == originalLease, self.state.scope == source, self.state.canSelectConversation,
                  !self.controlPending, self.management.pending == nil, !self.contextReset.holdsWorkspace, self.draft == originalDraft,
                  selected.source == source else {
                self.conversationSelectionError = "切换期间状态已改变。请刷新后重新选择，原草稿已保留。"
                return
            }
            do {
                let transition = try self.drafts.preparingSelection(selected, from: source, currentDraft: originalDraft)
                self.nextClientEpoch += 1
                let epoch = self.nextClientEpoch
                let candidate = try CorePreviewClient(configuration: configuration, selected: selected) { [weak self] next in
                    guard self?.clientEpoch == epoch else { return }
                    self?.receive(next)
                }
                self.install(candidate, epoch: epoch, transition: transition, item: item)
            } catch CoreConversationDraftError.capacity {
                self.conversationSelectionError = "已保留八份其他会话草稿。请先回到其中一份并清空或发送。"
            } catch {
                self.conversationSelectionError = "未能切换。请检查草稿是否超过 4,000 个 Unicode 码点，并刷新目录。"
            }
        }
    }

    private func install(_ candidate: CorePreviewClient, epoch: UInt64, transition: CoreConversationDraftTransition,
                         item: CoreConversationItem) {
        let previous = client
        clientEpoch = epoch
        bindingLease = epoch
        client = candidate
        candidateClient = nil
        pendingSelection = nil
        isSelectingConversation = false
        previous?.retire() // Its callback epoch is no longer accepted.
        drafts = transition.vault
        draft = transition.draft
        selectedConversation = item
        previousContextOperation = nil
        showsPreviousOperation = false
        lastManagementCommand = nil
        lastResetCommand = nil
        didOpenHistory = false
        didRequestInitialHistory = false
        historyShowsNewest = true
        searchDraft = ""
        searchSpeaker = .all
        locationShowsTarget = true
        receive(candidate.state, verifiedSwitch: true)
        selectedTab = 0
        announce("已切换会话，当前草稿仍未发送。")
    }

    private func retireCandidate() {
        let candidate = candidateClient
        candidateClient = nil
        pendingSelection = nil
        isSelectingConversation = false
        candidate?.retire()
    }

    private func receiveConversations(_ next: CoreConversationsSession) {
        conversations = next
        if let parent = next.page?.parent {
            persona?.invalidate(permission: parent.permissionVersion, active: parent.state == "active")
            memory?.invalidate(permission: parent.permissionVersion, active: parent.state == "active")
        }
        if let pending = pendingSelection,
           next.scope != pending.source || next.requiresReload
            || next.page?.parent.state != "active"
            || next.page?.parent.permissionVersion != pending.permissionVersion {
            retireCandidate()
            conversationSelectionError = "会话权限或列表状态已更新，请刷新后重新选择。原草稿保留。"
        }
        if let current = state.scope?.conversationID,
           let item = next.page?.items.first(where: { $0.conversationID == current }) {
            if item.state != "active" || persona?.stamp.map({ $0.anchorVersion != item.version }) == true { persona?.retire() }
            selectedConversation = item
        }
    }

    var conversationsReceipt: String {
        guard let page = conversations.page, let scope = conversations.scope,
              let data = try? JSONEncoder().encode(page),
              var pageRecord = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        else { return "{}" }
        pageRecord.removeValue(forKey: "next_cursor")
        var record = receiptScope(scope)
        record["conversations"] = pageRecord
        record["has_next"] = page.nextCursor != nil
        record["after"] = page.nextCursor.map { $0.after as Any } ?? NSNull()
        record["request_count"] = conversations.requestCount
        record["applied_lease"] = conversations.lastAppliedLease
        return receiptJSON(record)
    }

    var managementEvidence: String {
        guard let scope = management.scope else { return "{}" }
        var record = receiptScope(scope)
        record["explicit_sends"] = explicitSendCount
        if let command = management.pending ?? lastManagementCommand {
            var payload: [String: Any] = ["expected_permission_version": command.expectedPermissionVersion]
            payload["target_id"] = command.targetID
            payload[command.action == .rename ? "expected_metadata_revision" : "expected_version"] = command.expectedRevision
            payload["title"] = command.title
            record["command"] = ["action": command.action.rawValue, "request_key": command.requestKey, "payload": payload]
        }
        record["pending"] = management.pending != nil
        record["error"] = management.error
        if let page = management.page, let data = try? JSONEncoder().encode(page) {
            record["page"] = try? JSONSerialization.jsonObject(with: data)
            record["filter_state"] = management.filterState
        }
        if let target = management.target, let data = try? JSONEncoder().encode(target.item) {
            record["target"] = try? JSONSerialization.jsonObject(with: data)
            record["permission_version"] = target.permissionVersion
        }
        if let result = management.result, let data = try? JSONEncoder().encode(result.current) {
            record["current"] = try? JSONSerialization.jsonObject(with: data)
            record["receipt"] = ["conversation_id": result.conversationID, "changed": result.changed,
                                 "version": result.version, "metadata_revision": result.metadataRevision,
                                 "state": result.state]
            record["result_key"] = result.requestKey
        }
        return receiptJSON(record)
    }

    var conversationSessionReceipt: String {
        guard let scope = state.scope else { return "{}" }
        var record = receiptScope(scope)
        record["display_name"] = state.displayName
        record["applied_lease"] = bindingLease
        return receiptJSON(record)
    }

    private func receiptScope(_ scope: CorePreviewScope) -> [String: Any] {
        ["protocol": 1, "bridge_id": scope.bridgeID, "core_generation": scope.coreGeneration,
         "owner_id": scope.ownerID, "character_id": scope.characterID, "conversation_id": scope.conversationID]
    }

    func openHistory() {
        didOpenHistory = true
        if history.page == nil, !history.requiresReload, !didRequestInitialHistory, history.canLoadLatest {
            if historyClient?.loadLatest() == true {
                didRequestInitialHistory = true
                historyShowsNewest = true
            }
        } else {
            historyClient?.checkForUpdates()
        }
    }

    func latestHistory() {
        if historyClient?.loadLatest() == true {
            didRequestInitialHistory = true
            historyShowsNewest = true
        }
    }

    func olderHistory() {
        if historyClient?.loadOlder() == true { historyShowsNewest = false }
    }

    func newerHistory() {
        if historyClient?.loadNewer() == true { historyShowsNewest = false }
    }

    func checkHistory() { historyClient?.checkForUpdates() }

    var canSearch: Bool {
        search.canSearch && (try? CoreHistorySearchQuery.normalize(searchDraft)) != nil
    }

    func searchInputChanged() { searchClient?.setQuery(searchDraft, speaker: searchSpeaker) }
    func searchMessages() { _ = searchClient?.search(query: searchDraft, speaker: searchSpeaker) }
    func continueSearch() { _ = searchClient?.continueSearch() }
    func locateSearchItem(_ item: CoreHistorySearchItem) {
        locationShowsTarget = true
        _ = searchClient?.locate(item)
    }
    func olderContext() {
        locationShowsTarget = false
        _ = searchClient?.loadOlderContext()
    }
    func newerContext() {
        locationShowsTarget = false
        _ = searchClient?.loadNewerContext()
    }
    func reloadLocation() {
        locationShowsTarget = true
        _ = searchClient?.reloadLocation()
    }
    func backToSearchResults() { searchClient?.backToResults() }

    /// Native evidence contains only accepted content and identity. Signed
    /// query cursors and locate targets are never exposed in diagnostics.
    var searchReceipt: String {
        guard let page = search.results,
              let data = try? JSONEncoder().encode(page),
              var value = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              var record = searchReceiptScope else { return "{}" }
        value.removeValue(forKey: "next_cursor")
        if let cursor = page.nextCursor {
            value["next_position"] = ["as_of": cursor.asOf, "upper": cursor.upper, "offset": cursor.offset]
        } else {
            value["next_position"] = NSNull()
        }
        value["items"] = (value["items"] as? [[String: Any]] ?? []).map { item in
            var safe = item
            safe.removeValue(forKey: "target")
            return safe
        }
        record["search"] = value
        record["applied_lease"] = search.lastAppliedSearchLease
        return receiptJSON(record)
    }

    var locationReceipt: String {
        guard let location = search.location,
              let data = try? JSONEncoder().encode(location.page),
              var page = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              var record = searchReceiptScope else { return "{}" }
        page.removeValue(forKey: "older")
        page.removeValue(forKey: "newer")
        page["has_older"] = location.page.older != nil
        page["has_newer"] = location.page.newer != nil
        record["selected_message_id"] = search.selectedMessageID
        record["location"] = ["page": page, "state": location.state,
                              "character_state": location.characterState]
        record["applied_lease"] = search.lastAppliedLocateLease
        return receiptJSON(record)
    }

    private var searchReceiptScope: [String: Any]? {
        guard let scope = search.scope else { return nil }
        return ["scenario": "current", "bridge_id": scope.bridgeID,
                "core_generation": scope.coreGeneration, "owner_id": scope.ownerID,
                "character_id": scope.characterID, "conversation_id": scope.conversationID,
                "query": search.query, "speaker": search.speaker.rawValue,
                "request_count": search.requestCount]
    }

    private func receiptJSON(_ value: [String: Any]) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: value, options: [.sortedKeys]),
              let text = String(data: data, encoding: .utf8) else { return "{}" }
        return text
    }

    /// Available only in the explicitly requested native evidence view. These
    /// are the actual page values; tokens and signed cursors are excluded.
    var historyReceipt: String {
        guard let page = history.page, let scope = history.scope,
              let data = try? JSONEncoder().encode(page),
              var value = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        else { return "{}" }
        value.removeValue(forKey: "older")
        value.removeValue(forKey: "newer")
        value["has_older"] = page.older != nil
        value["has_newer"] = page.newer != nil
        value["bridge_id"] = scope.bridgeID
        value["core_generation"] = scope.coreGeneration
        guard let encoded = try? JSONSerialization.data(withJSONObject: value, options: [.sortedKeys]),
              let text = String(data: encoded, encoding: .utf8) else { return "{}" }
        return text
    }

    private func receive(_ next: CorePreviewSession, verifiedSwitch: Bool = false) {
        let previousPhase = state.phase
        let previousConnection = state.connection
        let wasActive = state.isActive
        if !verifiedSwitch, let previous = state.scope, let current = next.scope,
           previous.bridgeID != current.bridgeID || previous.ownerID != current.ownerID
            || previous.characterID != current.characterID {
            drafts.clear()
            draft = ""
            selectedConversation = nil
        }
        state = next
        persona?.bind(next.isActive && next.connection == .online ? next.scope : nil)
        memory?.bind(next.isActive && next.connection == .online ? next.scope : nil)
        updateRoleAvailability()
        historyClient?.bind(scope: next.scope, active: next.isActive, online: next.connection == .online)
        searchClient?.bind(scope: next.scope, active: next.isActive, online: next.connection == .online)
        conversationsClient?.bind(scope: next.scope, active: next.isActive, online: next.connection == .online)
        managementClient?.bind(scope: next.scope, active: next.isActive, online: next.connection == .online)
        contextResetClient?.bind(scope: next.scope, active: next.isActive, online: next.connection == .online)
        if didOpenHistory, next.isActive, next.connection == .online {
            if history.page == nil, !history.requiresReload, !didRequestInitialHistory, history.canLoadLatest {
                if historyClient?.loadLatest() == true {
                    didRequestInitialHistory = true
                    historyShowsNewest = true
                }
            } else if previousConnection != .online || !wasActive
                        || (previousPhase != next.phase && [.completed, .interrupted, .failed].contains(next.phase)) {
                // A new receipt may update the notice, never the page being read.
                historyClient?.checkForUpdates()
            }
        }
        // Streaming prefixes do not repeatedly interrupt VoiceOver or input.
        if next.isActive, previousPhase != next.phase, !operationIsFromPreviousContext || showsPreviousOperation {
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
