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

    private var client: CorePreviewClient?
    private var historyClient: CoreHistoryClient?
    private var searchClient: CoreHistorySearchClient?
    private var didStart = false
    private var didOpenHistory = false
    private var didRequestInitialHistory = false

    init(encodedConfiguration: String? = ProcessInfo.processInfo.environment["AETHERIA_CORE_CONFIG_BASE64"]) {
        do {
            guard let encodedConfiguration else {
                configurationError = "缺少本轮 Core 联调配置，请通过正式验收入口启动。"
                return
            }
            let configuration = try CorePreviewConfiguration(base64Encoded: encodedConfiguration)
            historyClient = CoreHistoryClient(configuration: configuration) { [weak self] history in
                self?.history = history
            }
            searchClient = CoreHistorySearchClient(configuration: configuration) { [weak self] search in
                self?.search = search
            }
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

    private func receive(_ next: CorePreviewSession) {
        let previousPhase = state.phase
        let previousConnection = state.connection
        let wasActive = state.isActive
        state = next
        historyClient?.bind(scope: next.scope, active: next.isActive, online: next.connection == .online)
        searchClient?.bind(scope: next.scope, active: next.isActive, online: next.connection == .online)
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
