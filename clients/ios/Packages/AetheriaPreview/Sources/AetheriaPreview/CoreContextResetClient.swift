import Foundation

public struct CoreResetSession: Equatable, Sendable {
    public internal(set) var scope: CorePreviewScope?
    public internal(set) var isOnline = false
    public internal(set) var isBusy = false
    public internal(set) var preview: CoreResetPreview?
    public internal(set) var pending: CoreResetCommand?
    public internal(set) var result: CoreResetResult?
    public internal(set) var error: String?
    public internal(set) var isArchived = false
    public init() {}

    public var holdsWorkspace: Bool { isBusy || preview != nil || pending != nil }
    public var canPreview: Bool { isOnline && !holdsWorkspace && !isArchived }
    public var canRecover: Bool {
        guard isOnline, !isBusy, let scope, let pending else { return false }
        return pending.canReplay(in: scope)
    }
}

/// Owns one immutable pending command. Lifecycle transitions retire callbacks
/// immediately, including a reply that races with cancellation of the task.
@MainActor
public final class CoreContextResetClient {
    public private(set) var state = CoreResetSession()
    private let configuration: CorePreviewConfiguration
    private let transport: any CoreContextResetTransporting
    private let onChange: (CoreResetSession) -> Void
    private var task: Task<Void, Never>?
    private var lease: UInt64 = 0

    public convenience init(configuration: CorePreviewConfiguration,
                            onChange: @escaping (CoreResetSession) -> Void = { _ in }) {
        self.init(configuration: configuration, transport: CoreContextResetTransport(configuration: configuration),
                  onChange: onChange)
    }

    public init(configuration: CorePreviewConfiguration, transport: any CoreContextResetTransporting,
                onChange: @escaping (CoreResetSession) -> Void = { _ in }) {
        self.configuration = configuration
        self.transport = transport
        self.onChange = onChange
    }

    deinit { task?.cancel() }

    public func bind(scope: CorePreviewScope?, active: Bool, online: Bool) {
        let valid = scope.flatMap { $0.valid && $0.bridgeID == configuration.bridgeID ? $0 : nil }
        let available = active && online && valid != nil
        guard valid != state.scope || available != state.isOnline else { return }
        let sameAuthority = state.scope.flatMap { old in valid.map { old.sameAuthority(as: $0) } } ?? false
        retire()
        change {
            $0.scope = valid
            $0.isOnline = available
            $0.isBusy = false
            $0.preview = nil
            if !sameAuthority { $0.result = nil; $0.isArchived = false }
            $0.error = $0.pending == nil ? nil : "reset_unknown"
        }
    }

    /// A fresh IOS-08 projection can restore the archived binding.
    public func observeActiveConversation() {
        guard !state.holdsWorkspace else { return }
        if state.isArchived { change { $0.isArchived = false; $0.error = nil } }
    }

    @discardableResult public func preview() -> Bool {
        guard state.canPreview, let scope = state.scope, let token = start() else { return false }
        task = Task { [weak self] in
            guard let self, self.current(token, scope) else { return }
            do {
                let preview = try await self.transport.preview(scope: scope)
                guard self.current(token, scope) else { return }
                guard preview.scope == scope else { throw CorePreviewError.invalidResponse }
                self.task = nil
                self.change { $0.preview = preview; $0.isBusy = false }
            } catch { self.fail(error, token: token, scope: scope, writing: false) }
        }
        return true
    }

    public func dismissPreview() {
        guard state.pending == nil else { return }
        retire()
        change { $0.preview = nil; $0.isBusy = false }
    }

    @discardableResult public func confirm() -> Bool {
        guard state.isOnline, !state.isBusy, state.pending == nil,
              let preview = state.preview, preview.scope == state.scope,
              let command = try? CoreResetCommand(preview: preview, requestKey: "ios09-\(UUID().uuidString.lowercased())")
        else { return false }
        return execute(command, scope: preview.scope)
    }

    @discardableResult public func recover() -> Bool {
        guard state.canRecover, let scope = state.scope, let command = state.pending else { return false }
        return execute(command, scope: scope)
    }

    private func execute(_ command: CoreResetCommand, scope: CorePreviewScope) -> Bool {
        guard let token = start() else { return false }
        change { $0.pending = command; $0.preview = nil }
        task = Task { [weak self] in
            guard let self, self.current(token, scope) else { return }
            do {
                let result = try await self.transport.execute(scope: scope, command: command)
                guard self.current(token, scope), self.state.pending == command else { return }
                guard result.scope == scope, result.requestKey == command.requestKey else {
                    throw CorePreviewError.invalidResponse
                }
                if let old = self.state.result?.current {
                    let now = result.current
                    guard now.number == old.number, now.version >= old.version, now.metadataRevision >= old.metadataRevision,
                          now.contextGeneration >= old.contextGeneration, now.contextBoundary >= old.contextBoundary,
                          now.contextGeneration != old.contextGeneration || now.contextBoundary == old.contextBoundary
                    else { throw CorePreviewError.invalidResponse }
                }
                self.task = nil
                self.change {
                    $0.result = result
                    $0.pending = nil
                    $0.isArchived = !result.current.isActive
                    $0.isBusy = false
                }
            } catch { self.fail(error, token: token, scope: scope, writing: true) }
        }
        return true
    }

    private func fail(_ error: Error, token: UInt64, scope: CorePreviewScope, writing: Bool) {
        guard current(token, scope) else { return }
        task = nil
        let typed = error as? CorePreviewError
        change {
            $0.isBusy = false
            if case .server(409, let code) = typed, ["version_conflict", "id_conflict", "archived"].contains(code) {
                $0.pending = nil
                $0.error = code
                if code == "archived" { $0.isArchived = true }
            } else {
                $0.error = writing ? "reset_unknown" : (typed?.code ?? "transport")
            }
        }
    }

    private func start() -> UInt64? {
        guard !state.isBusy, lease < UInt64.max else { return nil }
        lease += 1
        change { $0.isBusy = true; $0.error = nil }
        return lease
    }

    private func retire() {
        if lease < UInt64.max { lease += 1 }
        task?.cancel()
        task = nil
    }

    private func current(_ token: UInt64, _ scope: CorePreviewScope) -> Bool {
        lease == token && state.isOnline && state.scope == scope && !Task.isCancelled
    }

    private func change(_ update: (inout CoreResetSession) -> Void) {
        let previous = state
        update(&state)
        if previous != state { onChange(state) }
    }
}
