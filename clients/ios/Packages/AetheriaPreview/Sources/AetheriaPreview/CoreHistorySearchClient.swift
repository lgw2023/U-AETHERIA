import Foundation

public struct CoreHistorySearchSession: Equatable, Sendable {
    public internal(set) var scope: CorePreviewScope?
    /// The last explicitly submitted, normalized query, never the chat draft.
    public internal(set) var query = ""
    public internal(set) var speaker: CoreHistorySearchSpeaker = .all
    public internal(set) var results: CoreHistorySearchPage?
    public internal(set) var location: CoreHistoryLocation?
    public internal(set) var selectedMessageID: String?
    public internal(set) var isShowingLocation = false
    public internal(set) var isLoading = false
    public internal(set) var isActive = false
    public internal(set) var isOnline = false
    public internal(set) var requiresReload = false
    public internal(set) var error: String?
    public internal(set) var lastAppliedSearchLease: UInt64 = 0
    public internal(set) var lastAppliedLocateLease: UInt64 = 0
    public internal(set) var requestCount = 0

    public init() {}

    public var selectedItem: CoreHistorySearchItem? {
        results?.items.first { $0.messageID == selectedMessageID }
    }
    public var canSearch: Bool { isActive && isOnline && scope != nil && !isLoading }
    public var canContinue: Bool { canSearch && !requiresReload && !isShowingLocation && results?.nextCursor != nil }
    public var canLocate: Bool { canSearch && !requiresReload && !(results?.items.isEmpty ?? true) }
    public var canLoadOlderContext: Bool {
        canSearch && !requiresReload && isShowingLocation && location?.page.older != nil && selectedItem != nil
    }
    public var canLoadNewerContext: Bool {
        canSearch && !requiresReload && isShowingLocation && location?.page.newer != nil && selectedItem != nil
    }
}

/// Owns one result segment and one original-context page, with one independent
/// cancellable read. Neither the operation client nor ordinary history is held.
@MainActor
public final class CoreHistorySearchClient {
    public private(set) var state = CoreHistorySearchSession()

    private let configuration: CorePreviewConfiguration
    private let transport: any CoreHistorySearchTransporting
    private let onChange: (CoreHistorySearchSession) -> Void
    private var work: Task<Void, Never>?
    private var lease: UInt64 = 0
    private var isLocating = false
    private var input = ""
    private var inputSpeaker: CoreHistorySearchSpeaker = .all

    public convenience init(configuration: CorePreviewConfiguration,
                            onChange: @escaping (CoreHistorySearchSession) -> Void = { _ in }) {
        self.init(configuration: configuration, transport: CoreHistorySearchTransport(configuration: configuration),
                  onChange: onChange)
    }

    public init(configuration: CorePreviewConfiguration, transport: any CoreHistorySearchTransporting,
                onChange: @escaping (CoreHistorySearchSession) -> Void = { _ in }) {
        self.configuration = configuration
        self.transport = transport
        self.onChange = onChange
    }

    deinit { work?.cancel() }

    /// Resume is read-free. Already seen content survives an offline/background
    /// transition only while the authenticated scope and generation stay equal.
    public func bind(scope: CorePreviewScope?, active: Bool, online: Bool) {
        let validScope = scope.flatMap { $0.valid && $0.bridgeID == configuration.bridgeID ? $0 : nil }
        let changed = validScope != state.scope
        let available = online && validScope != nil
        guard changed || active != state.isActive || available != state.isOnline else { return }
        retireWork()
        let wasBound = state.scope != nil
        change {
            $0.scope = validScope
            $0.isActive = active
            $0.isOnline = available
            $0.isLoading = false
            if changed {
                Self.clearPages(&$0)
                $0.requiresReload = wasBound
                $0.error = wasBound ? "history_scope_changed" : nil
            }
            if scope != nil && validScope == nil { $0.error = "invalid_configuration" }
        }
    }

    /// Editing invalidates the old query's tokens and callbacks without HTTP.
    /// The view keeps its own input; state.query is populated only by search().
    public func setQuery(_ query: String, speaker: CoreHistorySearchSpeaker = .all) {
        guard !CoreHistorySearchQuery.sameBytes(input, query) || speaker != inputSpeaker else { return }
        input = query
        inputSpeaker = speaker
        retireWork()
        change {
            Self.clearPages(&$0)
            $0.query = ""
            $0.speaker = speaker
            $0.isLoading = false
            $0.requiresReload = false
            $0.error = nil
        }
    }

    @discardableResult
    public func search(query: String, speaker: CoreHistorySearchSpeaker = .all) -> Bool {
        guard state.isActive, state.isOnline, state.scope != nil else { return false }
        let normalized: String
        do { normalized = try CoreHistorySearchQuery.normalize(query) }
        catch {
            setQuery(query, speaker: speaker)
            change { $0.error = "invalid_request" }
            return false
        }
        let different = !CoreHistorySearchQuery.sameBytes(state.query, normalized) || state.speaker != speaker
        guard !state.isLoading || different else { return false }
        input = query
        inputSpeaker = speaker
        retireWork()
        change {
            if different { Self.clearPages(&$0) }
            $0.query = normalized
            $0.speaker = speaker
            $0.isShowingLocation = false
            $0.isLoading = false
        }
        return loadSearch(cursor: nil)
    }

    @discardableResult
    public func continueSearch() -> Bool {
        guard state.canContinue, let cursor = state.results?.nextCursor else { return false }
        return loadSearch(cursor: cursor)
    }

    @discardableResult
    public func locate(_ item: CoreHistorySearchItem) -> Bool {
        guard state.canLocate, state.results?.items.contains(item) == true else { return false }
        change {
            if $0.selectedMessageID != item.messageID { $0.location = nil }
            $0.selectedMessageID = item.messageID
            $0.isShowingLocation = true
        }
        return loadLocation(target: item.target, cursor: nil)
    }

    /// Re-read the same issued target after resume, without a new search snapshot.
    @discardableResult
    public func reloadLocation() -> Bool {
        guard state.canLocate, let item = state.selectedItem else { return false }
        change { $0.isShowingLocation = true }
        return loadLocation(target: item.target, cursor: nil)
    }

    @discardableResult
    public func loadOlderContext() -> Bool {
        guard state.canLoadOlderContext, let item = state.selectedItem, let cursor = state.location?.page.older else { return false }
        return loadLocation(target: item.target, cursor: cursor)
    }

    @discardableResult
    public func loadNewerContext() -> Bool {
        guard state.canLoadNewerContext, let item = state.selectedItem, let cursor = state.location?.page.newer else { return false }
        return loadLocation(target: item.target, cursor: cursor)
    }

    public func backToResults() {
        if isLocating { retireWork() }
        change { $0.isShowingLocation = false; $0.isLoading = work != nil }
    }

    public func retire() {
        retireWork()
        input = ""
        inputSpeaker = .all
        change { $0 = CoreHistorySearchSession() }
    }

    private func loadSearch(cursor: CoreHistorySearchCursor?) -> Bool {
        guard let scope = state.scope, let token = nextLease(), state.requestCount < Int.max else { return false }
        let query = state.query
        let speaker = state.speaker
        isLocating = false
        change { $0.isLoading = true; $0.error = nil; $0.requestCount += 1 }
        work = Task { [weak self] in
            guard let self, self.current(token, scope: scope) else { return }
            do {
                let reply = try await self.transport.search(scope: scope, query: query, speaker: speaker, cursor: cursor)
                guard self.current(token, scope: scope) else { return }
                guard reply.scope == scope else { throw CorePreviewError.server(status: 502, code: "core_identity_mismatch") }
                guard CoreHistorySearchQuery.sameBytes(reply.query, query), reply.speaker == speaker,
                      reply.search.validatesRequest(scope: scope, query: query, speaker: speaker, cursor: cursor)
                else { throw CorePreviewError.invalidResponse }
                self.change {
                    $0.results = reply.search
                    $0.location = nil
                    $0.selectedMessageID = nil
                    $0.isShowingLocation = false
                    $0.requiresReload = false
                    $0.lastAppliedSearchLease = token
                }
                self.finish(token, scope: scope)
            } catch { self.failed(error, token: token, scope: scope) }
        }
        return true
    }

    private func loadLocation(target: CoreHistorySearchTarget, cursor: CoreHistoryCursor?) -> Bool {
        guard let scope = state.scope, let selected = state.selectedItem, selected.target == target,
              let token = nextLease(), state.requestCount < Int.max else { return false }
        isLocating = true
        change { $0.isLoading = true; $0.error = nil; $0.requestCount += 1 }
        work = Task { [weak self] in
            guard let self, self.current(token, scope: scope) else { return }
            do {
                let reply = try await self.transport.locate(scope: scope, target: target, cursor: cursor)
                guard self.current(token, scope: scope) else { return }
                guard reply.scope == scope else { throw CorePreviewError.server(status: 502, code: "core_identity_mismatch") }
                guard reply.location.validatesRequest(scope: scope, target: target, cursor: cursor),
                      reply.location.state == selected.state,
                      cursor != nil || reply.location.page.items.first(where: { $0.seq == target.seq })?.kind == selected.kind else {
                    throw CorePreviewError.invalidResponse
                }
                self.change {
                    $0.location = reply.location
                    $0.lastAppliedLocateLease = token
                }
                self.finish(token, scope: scope)
            } catch { self.failed(error, token: token, scope: scope) }
        }
        return true
    }

    private func failed(_ error: Error, token: UInt64, scope: CorePreviewScope) {
        guard current(token, scope: scope) else { return }
        let code = (error as? CorePreviewError)?.code ?? "transport"
        change {
            $0.error = code
            if ["invalid_cursor", "stale_core", "stale_owner", "scope_mismatch", "core_identity_mismatch",
                "unauthorized", "unsupported_history_search"].contains(code) { $0.requiresReload = true }
            if ["stale_core", "stale_owner", "scope_mismatch", "core_identity_mismatch", "unauthorized"].contains(code) {
                Self.clearPages(&$0)
            }
        }
        finish(token, scope: scope)
    }

    private func finish(_ token: UInt64, scope: CorePreviewScope) {
        guard current(token, scope: scope) else { return }
        work = nil
        isLocating = false
        change { $0.isLoading = false }
    }

    private func current(_ token: UInt64, scope: CorePreviewScope) -> Bool {
        lease == token && state.scope == scope && state.isActive && state.isOnline && !Task.isCancelled
    }

    private func nextLease() -> UInt64? {
        guard lease < UInt64.max else { return nil }
        lease += 1
        return lease
    }

    private func retireWork() {
        _ = nextLease()
        work?.cancel()
        work = nil
        isLocating = false
    }

    private static func clearPages(_ state: inout CoreHistorySearchSession) {
        state.results = nil
        state.location = nil
        state.selectedMessageID = nil
        state.isShowingLocation = false
    }

    private func change(_ update: (inout CoreHistorySearchSession) -> Void) {
        let previous = state
        update(&state)
        if previous != state { onChange(state) }
    }
}
