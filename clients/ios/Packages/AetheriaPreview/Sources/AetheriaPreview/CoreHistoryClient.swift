import Foundation

public struct CoreHistorySession: Equatable, Sendable {
    public internal(set) var scope: CorePreviewScope?
    public internal(set) var page: CoreHistoryPage?
    public internal(set) var latestSequence: Int?
    public internal(set) var isActive = false
    public internal(set) var isOnline = false
    public internal(set) var isLoading = false
    public internal(set) var isCheckingForUpdates = false
    public internal(set) var requiresReload = false
    public internal(set) var error: String?
    public internal(set) var lastAppliedLease: UInt64 = 0
    /// Changes only when a page request succeeds, even if its content is equal
    /// to the previous page. Status checks must not trigger reader scrolling.
    public internal(set) var lastAppliedPageLease: UInt64 = 0
    public internal(set) var requestCount = 0

    public init() {}

    public var hasNewMessages: Bool {
        guard let page, let latestSequence else { return false }
        return latestSequence > page.asOf
    }
    public var canLoadLatest: Bool {
        isActive && isOnline && scope != nil && !isLoading && !isCheckingForUpdates
    }
    public var canLoadOlder: Bool { canLoadLatest && !requiresReload && page?.older != nil }
    public var canLoadNewer: Bool { canLoadLatest && !requiresReload && page?.newer != nil }
    public var canCheckForUpdates: Bool { canLoadLatest && !requiresReload && page != nil }
}

/// Owns exactly one history page and one read at a time. It has no reference to
/// the operation client, so browsing cannot cancel a generation or submit text.
@MainActor
public final class CoreHistoryClient {
    public private(set) var state = CoreHistorySession()

    private let configuration: CorePreviewConfiguration
    private let transport: any CoreHistoryTransporting
    private let onChange: (CoreHistorySession) -> Void
    private var work: Task<Void, Never>?
    private var lease: UInt64 = 0
    private var pendingUpdateCheck = false

    public convenience init(configuration: CorePreviewConfiguration,
                            onChange: @escaping (CoreHistorySession) -> Void = { _ in }) {
        self.init(configuration: configuration, transport: CoreHistoryTransport(configuration: configuration),
                  onChange: onChange)
    }

    public init(configuration: CorePreviewConfiguration, transport: any CoreHistoryTransporting,
                onChange: @escaping (CoreHistorySession) -> Void = { _ in }) {
        self.configuration = configuration
        self.transport = transport
        self.onChange = onChange
    }

    deinit { work?.cancel() }

    /// Synchronizes authority admitted by the operation handshake. Returning
    /// online never moves a previously viewed page or silently fetches history.
    public func bind(scope: CorePreviewScope?, active: Bool, online: Bool) {
        let validScope = scope.flatMap { $0.valid && $0.bridgeID == configuration.bridgeID ? $0 : nil }
        let scopeChanged = validScope != state.scope
        let available = online && validScope != nil
        guard scopeChanged || active != state.isActive || available != state.isOnline else { return }
        retireWork()
        let wasBound = state.scope != nil
        change {
            $0.scope = validScope
            $0.isActive = active
            $0.isOnline = available
            $0.isLoading = false
            $0.isCheckingForUpdates = false
            if scopeChanged {
                $0.page = nil
                $0.latestSequence = nil
                $0.requiresReload = wasBound
                $0.error = wasBound ? "history_scope_changed" : nil
            }
            if scope != nil && validScope == nil { $0.error = "invalid_configuration" }
        }
    }

    @discardableResult
    public func loadLatest() -> Bool {
        guard state.canLoadLatest else { return false }
        return load(cursor: nil)
    }

    @discardableResult
    public func loadOlder() -> Bool {
        guard state.canLoadOlder, let cursor = state.page?.older else { return false }
        return load(cursor: cursor)
    }

    @discardableResult
    public func loadNewer() -> Bool {
        guard state.canLoadNewer, let cursor = state.page?.newer else { return false }
        return load(cursor: cursor)
    }

    /// An operation completing during a page read coalesces one status check
    /// after that read. The status response never replaces the viewed page.
    @discardableResult
    public func checkForUpdates() -> Bool {
        guard state.isActive, state.isOnline, state.scope != nil,
              !state.requiresReload || state.isLoading else { return false }
        if state.isLoading || state.isCheckingForUpdates {
            pendingUpdateCheck = true
            return true
        }
        guard state.page != nil, !state.requiresReload else { return false }
        guard let scope = state.scope, let token = nextLease(), state.requestCount < Int.max else { return false }
        pendingUpdateCheck = false
        change { $0.isCheckingForUpdates = true; $0.error = nil; $0.requestCount += 1 }
        work = Task { [weak self] in
            guard let self, self.current(token, scope: scope) else { return }
            do {
                let reply = try await self.transport.status(scope: scope)
                guard self.current(token, scope: scope) else { return }
                guard reply.scope == scope, reply.historySequence >= 0, reply.lifecycle > 0,
                      let page = self.state.page else { throw CorePreviewError.invalidResponse }
                if reply.lifecycle != page.lifecycle {
                    self.change {
                        $0.page = nil
                        $0.latestSequence = nil
                        $0.requiresReload = true
                        $0.error = "history_scope_changed"
                        $0.lastAppliedLease = token
                    }
                } else {
                    guard reply.historySequence >= max(page.asOf, self.state.latestSequence ?? page.asOf)
                    else { throw CorePreviewError.invalidResponse }
                    self.change {
                        $0.latestSequence = max($0.latestSequence ?? page.asOf, reply.historySequence)
                        $0.lastAppliedLease = token
                    }
                }
                self.finish(token, scope: scope)
            } catch { self.failed(error, token: token, scope: scope) }
        }
        return true
    }

    public func retire() {
        retireWork()
        change { $0 = CoreHistorySession() }
    }

    private func load(cursor: CoreHistoryCursor?) -> Bool {
        guard let scope = state.scope, let token = nextLease(), state.requestCount < Int.max else { return false }
        change { $0.isLoading = true; $0.error = nil; $0.requestCount += 1 }
        work = Task { [weak self] in
            guard let self, self.current(token, scope: scope) else { return }
            do {
                let reply = try await self.transport.page(scope: scope, cursor: cursor)
                guard self.current(token, scope: scope) else { return }
                guard reply.scope == scope, reply.page.matches(scope), reply.page.validatesRequest(cursor: cursor)
                else { throw CorePreviewError.invalidResponse }
                if cursor == nil, let known = self.state.latestSequence, reply.page.asOf < known {
                    throw CorePreviewError.invalidResponse
                }
                self.change {
                    $0.page = reply.page
                    $0.latestSequence = max($0.latestSequence ?? reply.page.asOf, reply.page.asOf)
                    $0.requiresReload = false
                    $0.lastAppliedLease = token
                    $0.lastAppliedPageLease = token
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
            if ["invalid_cursor", "stale_core", "stale_owner", "scope_mismatch"].contains(code) {
                $0.requiresReload = true
            }
            if ["stale_core", "stale_owner", "scope_mismatch"].contains(code) {
                $0.page = nil
                $0.latestSequence = nil
            }
        }
        finish(token, scope: scope)
    }

    private func finish(_ token: UInt64, scope: CorePreviewScope) {
        guard current(token, scope: scope) else { return }
        work = nil
        change { $0.isLoading = false; $0.isCheckingForUpdates = false }
        if pendingUpdateCheck {
            pendingUpdateCheck = false
            _ = checkForUpdates()
        }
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
        pendingUpdateCheck = false
    }

    private func change(_ update: (inout CoreHistorySession) -> Void) {
        let previous = state
        update(&state)
        if previous != state { onChange(state) }
    }
}
