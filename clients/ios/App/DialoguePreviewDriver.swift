import AetheriaPreview
import Foundation

/// An in-memory Mock authority and delivery script, never a network transport.
/// The authority owns its result separately from the client's provisional text.
@MainActor
final class DialoguePreviewDriver {
    typealias Token = DialoguePreviewSession.CallbackToken

    enum Delivery {
        case accepted(Token, requestID: String, turnID: String)
        case delta(Token, turnID: String, messageID: String, sequence: Int, text: String)
        case completionHint(Token, turnID: String, messageID: String, finalSequence: Int)
        case cancellationAccepted(Token, operationID: String)
        case needsReconciliation(requestID: String)
        case snapshot(Token, turnID: String, status: String,
                      messages: [DialoguePreviewSession.CommittedMessage], cancellationStatus: String?)
    }

    private final class Job {
        enum State { case generating, completed, interrupted }

        let request: DialoguePreviewSession.Request
        let streamToken: Token
        let turnID: String
        let messageID: String
        let fragments: [String]
        var nextFragment = 0
        var state: State = .generating
        var cancellationID: String?

        init(request: DialoguePreviewSession.Request, token: Token, sequence: Int) {
            self.request = request
            streamToken = token
            turnID = "mock-turn-\(request.requestID)"
            messageID = "mock-companion-\(sequence)"
            fragments = [
                "Mock 已收到第 \(sequence) 条预览消息。",
                "这是固定的合成回复，",
                "未发送到真实 Mac",
                " 或模型服务。"
            ]
        }
    }

    #if DEBUG
    /// Contains only synthetic identities, not a retained draft or response body.
    private struct RetiredProbe {
        let token: Token
        let turnID: String
        let messageID: String
        let sequence: Int
    }
    private var retiredProbe: RetiredProbe?
    #endif

    let isManual: Bool
    private let deliver: (Delivery) -> Void
    private var current: Job?
    private var playback: Task<Void, Never>?
    private var query: Task<Void, Never>?

    init(deliver: @escaping (Delivery) -> Void) {
        #if DEBUG
        isManual = ProcessInfo.processInfo.arguments.contains("--preview-dialogue-manual")
        #else
        isManual = false
        #endif
        self.deliver = deliver
    }

    deinit {
        playback?.cancel()
        query?.cancel()
    }

    var canAdvance: Bool { isManual && current?.state == .generating }

    var canInjectLate: Bool {
        #if DEBUG
        return isManual && (retiredProbe != nil || (current != nil && current?.state != .generating))
        #else
        return false
        #endif
    }

    func start(request: DialoguePreviewSession.Request, token: Token, sequence: Int) {
        retire()
        let job = Job(request: request, token: token, sequence: sequence)
        current = job
        deliver(.accepted(token, requestID: request.requestID, turnID: job.turnID))
        guard !isManual else { return }
        playback = Task { [weak self, weak job] in
            while !Task.isCancelled {
                do { try await Task.sleep(nanoseconds: 400_000_000) }
                catch { return }
                guard !Task.isCancelled, let self, let job,
                      self.current === job, job.state == .generating else { return }
                self.advanceCurrentJob()
            }
        }
    }

    /// The Debug control and automatic delivery call exactly the same script step.
    func advanceFixture() {
        guard isManual else { return }
        advanceCurrentJob()
    }

    private func advanceCurrentJob() {
        guard let job = current, job.state == .generating else { return }
        if job.nextFragment < job.fragments.count {
            let index = job.nextFragment
            job.nextFragment += 1
            deliver(.delta(job.streamToken, turnID: job.turnID, messageID: job.messageID,
                           sequence: index + 1, text: job.fragments[index]))
        } else {
            job.state = .completed
            deliver(.completionHint(job.streamToken, turnID: job.turnID,
                                    messageID: job.messageID, finalSequence: job.fragments.count))
        }
    }

    @discardableResult
    func requestCancellation(token: Token) -> Bool {
        guard let job = current, job.request.requestID == token.requestID else { return false }
        stopTasks()
        job.state = .interrupted
        let operationID = "mock-cancel-\(job.request.requestID)"
        job.cancellationID = operationID
        deliver(.cancellationAccepted(token, operationID: operationID))
        if !isManual {
            query = Task { [weak self, weak job] in
                do { try await Task.sleep(nanoseconds: 300_000_000) }
                catch { return }
                guard !Task.isCancelled, let self, let job, self.current === job else { return }
                self.deliver(.needsReconciliation(requestID: job.request.requestID))
            }
        }
        return true
    }

    /// A deterministic recovery scenario: the already accepted Mock job finishes
    /// at the authority while local delivery is unavailable. No callback is sent,
    /// and no new submission is created. Resume will query this same job.
    func suspendDelivery() {
        stopTasks()
        if let job = current, job.state == .generating { job.state = .completed }
    }

    @discardableResult
    func reconcile(token: Token) -> Bool {
        guard let job = current, job.request.requestID == token.requestID else { return false }
        stopTasks()
        if isManual {
            deliverSnapshot(job, token: token)
        } else {
            query = Task { [weak self, weak job] in
                do { try await Task.sleep(nanoseconds: 150_000_000) }
                catch { return }
                guard !Task.isCancelled, let self, let job, self.current === job else { return }
                self.deliverSnapshot(job, token: token)
            }
        }
        return true
    }

    private func deliverSnapshot(_ job: Job, token: Token) {
        let status: String
        let messages: [DialoguePreviewSession.CommittedMessage]
        switch job.state {
        case .completed:
            status = "completed"
            messages = [.init(id: job.messageID, text: job.fragments.joined())]
        case .interrupted:
            status = "interrupted"
            messages = []
        case .generating:
            status = "running"
            messages = []
        }
        deliver(.snapshot(token, turnID: job.turnID, status: status, messages: messages,
                          cancellationStatus: job.cancellationID == nil ? nil : "completed"))
    }

    /// The test deliberately delivers the genuine retired stream token. It does
    /// not bypass the state machine or replace the displayed status directly.
    func injectLateFixture() {
        #if DEBUG
        guard isManual else { return }
        if let probe = retiredProbe {
            deliver(.delta(probe.token, turnID: probe.turnID, messageID: probe.messageID,
                           sequence: probe.sequence, text: "迟到片段不得恢复"))
        } else if let job = current, job.state != .generating {
            deliver(.delta(job.streamToken, turnID: job.turnID, messageID: job.messageID,
                           sequence: job.nextFragment + 1, text: "迟到片段不得恢复"))
        }
        #endif
    }

    func retire() {
        stopTasks()
        #if DEBUG
        if isManual, let job = current {
            retiredProbe = RetiredProbe(token: job.streamToken, turnID: job.turnID,
                                        messageID: job.messageID, sequence: job.nextFragment + 1)
        }
        #endif
        current = nil
    }

    private func stopTasks() {
        playback?.cancel()
        playback = nil
        query?.cancel()
        query = nil
    }
}
