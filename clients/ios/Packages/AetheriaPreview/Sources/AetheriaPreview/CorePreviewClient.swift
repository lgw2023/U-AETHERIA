import Foundation

public struct CorePreviewSession: Equatable, Sendable {
    public enum Connection: String, Equatable, Sendable {
        case disconnected, connecting, online, unavailable
    }
    public enum Phase: String, Equatable, Sendable {
        case idle, submitting, accepted, streaming, cancelRequested, reconciling
        case completed, interrupted, unknown, failed
    }

    public internal(set) var connection: Connection = .disconnected
    public internal(set) var phase: Phase = .idle
    public internal(set) var scope: CorePreviewScope?
    public internal(set) var displayName = ""
    public internal(set) var operationID: String?
    public internal(set) var turnID: String?
    public internal(set) var submittedText = ""
    public internal(set) var partialText = ""
    public internal(set) var committedText: String?
    public internal(set) var cancellationAccepted: Bool?
    public internal(set) var effectState: String?
    /// Counts explicit local sends, not Core's authoritative database rows.
    public internal(set) var submissionCount = 0
    /// Advances only after an operation response passes the current lease and
    /// identity checks. The development UI uses it to prove actual recovery.
    public internal(set) var lastAppliedLease: UInt64 = 0
    public internal(set) var error: String?
    public internal(set) var isActive = true

    public init() {}

    public var coreGeneration: String? { scope?.coreGeneration }
    public var canSend: Bool {
        isActive && connection == .online && scope != nil
            && [.idle, .completed, .interrupted, .failed].contains(phase)
    }
    /// A selection must not abandon a pending or unknown operation. A separate
    /// candidate client can replace this binding only after its handshake.
    public var canSelectConversation: Bool {
        canSend && (operationID == nil || terminal)
    }
    public var canCancel: Bool {
        isActive && connection == .online && operationID != nil
            && cancellationAccepted != true && [.accepted, .streaming].contains(phase)
    }
    public var canReconcile: Bool {
        isActive && scope != nil && operationID != nil
            && connection != .disconnected && connection != .connecting && phase != .submitting
    }
    var terminal: Bool { [.completed, .interrupted, .failed].contains(phase) }
}

/// Owns the private development connection and bounded polling. The UI owns its
/// single unsent draft; this client stores only the immutable explicitly sent text.
@MainActor
public final class CorePreviewClient {
    public private(set) var state = CorePreviewSession()

    private let configuration: CorePreviewConfiguration
    private let transport: any CorePreviewTransporting
    private let onChange: (CorePreviewSession) -> Void
    private let pollIntervalNanoseconds: UInt64
    private let maximumPolls: Int
    private var work: Task<Void, Never>?
    private var lease: UInt64 = 0

    public convenience init(configuration: CorePreviewConfiguration,
                            onChange: @escaping (CorePreviewSession) -> Void = { _ in }) {
        self.init(configuration: configuration, transport: CorePreviewTransport(configuration: configuration),
                  onChange: onChange)
    }

    public init(configuration: CorePreviewConfiguration, transport: any CorePreviewTransporting,
                pollIntervalNanoseconds: UInt64 = 150_000_000, maximumPolls: Int = 400,
                onChange: @escaping (CorePreviewSession) -> Void = { _ in }) {
        self.configuration = configuration
        self.transport = transport
        self.pollIntervalNanoseconds = max(1_000_000, pollIntervalNanoseconds)
        self.maximumPolls = max(1, min(maximumPolls, 400))
        self.onChange = onChange
    }

    /// The IOS-10 response is the final handshake for this binding. Future reconnects
    /// are pinned to its exact target through IOS-07, including after a Core restart.
    public convenience init(configuration: CorePreviewConfiguration, selected: CoreRoleSelection,
                            onChange: @escaping (CorePreviewSession) -> Void) throws {
        guard selected.scope.valid, selected.scope.bridgeID == configuration.bridgeID
        else { throw CorePreviewError.invalidResponse }
        let target = CoreConversationTarget(scope: selected.scope, conversationID: selected.item.id)
        self.init(configuration: configuration, transport: CorePreviewTransport(configuration: configuration, conversation: target),
                  onChange: onChange)
        state.scope = selected.scope
        state.displayName = selected.role.displayName
        state.connection = .online
    }

    deinit { work?.cancel() }

    /// A new generation is admitted only by this explicit handshake. Existing
    /// owner/character/conversation identity cannot silently change on reconnect.
    public func connect() { connect(recoveringResetIn: nil) }

    /// The selected conversation may have been archived since the reset was
    /// confirmed. Renew the process generation from the owned bridge session
    /// while retaining the immutable target. The reset reply verifies its
    /// current lifecycle, and the caller keeps mutation blocked until then.
    public func reconnectForContextReset(_ command: CoreResetCommand) {
        guard let scope = state.scope, command.canReplay(in: scope),
              state.operationID == nil || state.terminal else { return }
        connect(recoveringResetIn: scope)
    }

    public func reconnectForPersona(_ command: PersonaCommand) {
        guard let scope = state.scope, scope.sameAuthority(as: command.scope),
              state.operationID == nil || state.terminal else { return }
        connect(recoveringResetIn: scope)
    }

    public func reconnectForMemory(_ command: CoreMemoryCommand) {
        guard let scope = state.scope, scope.sameAuthority(as: command.scope),
              state.operationID == nil || state.terminal else { return }
        connect(recoveringResetIn: scope)
    }

    private func connect(recoveringResetIn resetScope: CorePreviewScope?) {
        guard state.isActive, let token = replaceWork() else { return }
        let previousScope = state.scope
        let operationID = resetScope == nil ? state.operationID : nil
        change { $0.connection = .connecting; $0.error = nil }
        work = Task { [weak self] in
            guard let self, self.current(token) else { return }
            do {
                let reply: CorePreviewEnvelope
                if resetScope != nil {
                    reply = try await CorePreviewTransport(configuration: self.configuration).session()
                } else {
                    reply = try await self.transport.session()
                }
                guard self.current(token) else { return }
                let bound: CorePreviewScope
                if let resetScope {
                    guard reply.bridgeID == resetScope.bridgeID, reply.scope.ownerID == resetScope.ownerID else { throw CorePreviewError.invalidResponse }
                    bound = .init(bridgeID: resetScope.bridgeID, coreGeneration: reply.coreGeneration,
                                  ownerID: resetScope.ownerID, characterID: resetScope.characterID,
                                  conversationID: resetScope.conversationID)
                } else {
                    bound = reply.scope
                }
                guard reply.protocolVersion == 1, reply.scope.valid,
                      reply.bridgeID == self.configuration.bridgeID,
                      let name = reply.displayName, !name.isEmpty, name.utf8.count <= 1_024,
                      reply.operation == nil, reply.prefix == nil, reply.accepted == nil,
                      previousScope.map({ $0.sameAuthority(as: bound) }) ?? true
                else { throw CorePreviewError.invalidResponse }
                self.change {
                    if previousScope?.coreGeneration != reply.coreGeneration { $0.partialText = "" }
                    $0.scope = bound
                    if resetScope == nil { $0.displayName = name }
                    $0.connection = .online
                    $0.error = nil
                }
                if let operationID {
                    self.change { $0.phase = .reconciling }
                    guard self.current(token) else { return }
                    let snapshot = try await self.transport.snapshot(scope: reply.scope, operationID: operationID)
                    guard self.current(token) else { return }
                    try self.apply(snapshot, scope: reply.scope, operationID: operationID, token: token)
                    try await self.poll(scope: reply.scope, operationID: operationID, token: token)
                }
            } catch { self.failed(error, token: token, preserveTerminal: resetScope != nil) }
        }
    }

    /// Returns true exactly when one new local operation identity has been
    /// allocated. The UI can clear its draft then; transport failure retains the
    /// sent identity/text and never schedules another submit.
    @discardableResult
    public func send(text: String) -> Bool {
        guard state.canSend, let scope = state.scope,
              !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              text.unicodeScalars.count <= 4_000, state.submissionCount < Int.max,
              let token = replaceWork() else { return false }
        let operationID = "ios04-\(UUID().uuidString.lowercased())"
        change {
            $0.operationID = operationID
            $0.turnID = nil
            $0.submittedText = text
            $0.partialText = ""
            $0.committedText = nil
            $0.cancellationAccepted = nil
            $0.effectState = nil
            $0.submissionCount += 1
            $0.phase = .submitting
            $0.error = nil
        }
        work = Task { [weak self] in
            guard let self, self.current(token) else { return }
            do {
                let reply = try await self.transport.submit(scope: scope, operationID: operationID, text: text)
                guard self.current(token) else { return }
                try self.apply(reply, scope: scope, operationID: operationID, token: token)
                try await self.poll(scope: scope, operationID: operationID, token: token)
            } catch { self.failed(error, token: token) }
        }
        return true
    }

    public func cancel() {
        guard state.canCancel, let scope = state.scope, let operationID = state.operationID,
              let token = replaceWork() else { return }
        change { $0.phase = .cancelRequested; $0.cancellationAccepted = nil; $0.error = nil }
        work = Task { [weak self] in
            guard let self, self.current(token) else { return }
            do {
                let reply = try await self.transport.cancel(scope: scope, operationID: operationID)
                guard self.current(token) else { return }
                guard let accepted = reply.accepted else { throw CorePreviewError.invalidResponse }
                try self.validate(reply, scope: scope, operationID: operationID)
                self.change { $0.cancellationAccepted = accepted }
                try self.apply(reply, scope: scope, operationID: operationID, token: token)
                try await self.poll(scope: scope, operationID: operationID, token: token)
            } catch { self.failed(error, token: token) }
        }
    }

    /// Reads the existing operation, including after the submit response was
    /// lost. It never replays the payload or creates a replacement operation.
    public func reconcile() {
        guard state.canReconcile, let scope = state.scope, let operationID = state.operationID,
              let token = replaceWork() else { return }
        change { $0.phase = .reconciling; $0.error = nil }
        work = Task { [weak self] in
            guard let self, self.current(token) else { return }
            do {
                let reply = try await self.transport.snapshot(scope: scope, operationID: operationID)
                guard self.current(token) else { return }
                try self.apply(reply, scope: scope, operationID: operationID, token: token)
                try await self.poll(scope: scope, operationID: operationID, token: token)
            } catch { self.failed(error, token: token) }
        }
    }

    public func disconnect() {
        _ = replaceWork()
        change {
            $0.connection = .disconnected
            if $0.operationID != nil && !$0.terminal { $0.phase = .unknown }
            $0.error = nil
        }
    }

    public func reconnect() { connect() }

    public func setActive(_ active: Bool) {
        guard state.isActive != active else { return }
        if !active {
            _ = replaceWork()
            change {
                $0.isActive = false
                if $0.connection == .connecting { $0.connection = .disconnected }
                if $0.operationID != nil && !$0.terminal { $0.phase = .unknown }
            }
        } else {
            change { $0.isActive = true }
            if state.connection == .online, state.operationID != nil, !state.terminal { reconcile() }
        }
    }

    /// Retires all callbacks and local content. It does not claim that deleting
    /// this view cancels a Core operation or erases Core's persistent ledger.
    public func retire() {
        _ = replaceWork()
        let active = state.isActive
        change { $0 = CorePreviewSession(); $0.isActive = active }
    }

    private func poll(scope: CorePreviewScope, operationID: String, token: UInt64) async throws {
        for _ in 0..<maximumPolls {
            guard current(token), !state.terminal, state.phase != .unknown else { return }
            try await Task.sleep(nanoseconds: pollIntervalNanoseconds)
            guard current(token) else { return }
            let reply = try await transport.snapshot(scope: scope, operationID: operationID)
            guard current(token) else { return }
            try apply(reply, scope: scope, operationID: operationID, token: token)
        }
        guard current(token), !state.terminal, state.phase != .unknown else { return }
        change { $0.phase = .unknown; $0.error = "poll_limit" }
    }

    private func validate(_ reply: CorePreviewEnvelope, scope: CorePreviewScope, operationID: String) throws {
        guard reply.protocolVersion == 1, reply.scope == scope,
              reply.bridgeID == configuration.bridgeID, let operation = reply.operation,
              operation.valid, operation.id == operationID,
              state.operationID == operationID,
              state.turnID == nil || state.turnID == operation.turnID
        else { throw CorePreviewError.invalidResponse }
        if let prefix = reply.prefix {
            guard prefix.cursor >= 0, CorePreviewWire.boundedText(prefix.text)
            else { throw CorePreviewError.invalidResponse }
        }
    }

    private func apply(_ reply: CorePreviewEnvelope, scope: CorePreviewScope, operationID: String, token: UInt64) throws {
        try validate(reply, scope: scope, operationID: operationID)
        guard let operation = reply.operation else { throw CorePreviewError.invalidResponse }
        if operation.turnState == "completed", operation.response == nil {
            throw CorePreviewError.invalidResponse
        }
        change {
            $0.connection = .online
            $0.lastAppliedLease = token
            $0.turnID = operation.turnID
            $0.effectState = operation.effectState
            $0.error = nil
            switch operation.turnState {
            case "queued", "dispatching", "running":
                // Each result is the full currently available prefix. A smaller
                // transient cursor replaces the text too; this value is never an
                // event/sync cursor and is not used to append or replay content.
                $0.partialText = reply.prefix?.text ?? ""
                if $0.cancellationAccepted == true { $0.phase = .cancelRequested }
                else { $0.phase = $0.partialText.isEmpty ? .accepted : .streaming }
            case "cancelling":
                $0.partialText = reply.prefix?.text ?? ""
                $0.phase = .cancelRequested
            case "completed":
                $0.committedText = operation.response
                $0.partialText = ""
                $0.phase = .completed
            case "cancelled":
                $0.committedText = nil
                $0.partialText = ""
                $0.phase = .interrupted
            case "failed":
                $0.committedText = nil
                $0.partialText = ""
                $0.phase = .failed
                $0.error = "core_failed"
            case "unknown":
                $0.phase = .unknown
                $0.error = "core_unknown"
            default:
                $0.phase = .unknown
                $0.error = "unknown_turn_state"
            }
        }
    }

    private func failed(_ error: Error, token: UInt64, preserveTerminal: Bool = false) {
        guard current(token), !Task.isCancelled else { return }
        let code = (error as? CorePreviewError)?.code ?? "transport"
        change {
            $0.connection = .unavailable
            if $0.operationID != nil && !(preserveTerminal && $0.terminal) { $0.phase = .unknown }
            $0.error = code
        }
    }

    private func current(_ token: UInt64) -> Bool { lease == token && state.isActive && !Task.isCancelled }

    private func replaceWork() -> UInt64? {
        // Invalidate delivery before cancelling the network task. A transport
        // that finishes late still cannot publish into the new connection.
        guard lease < UInt64.max else { return nil }
        lease += 1
        work?.cancel()
        work = nil
        return lease
    }

    private func change(_ update: (inout CorePreviewSession) -> Void) {
        let previous = state
        update(&state)
        if previous != state { onChange(state) }
    }
}
