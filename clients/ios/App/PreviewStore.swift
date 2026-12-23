import AetheriaPreview
import OSLog
import SwiftUI
import UIKit
import UniformTypeIdentifiers

/// The UI owns one local portrait and a separate in-memory synthetic dialogue session.
@MainActor
final class PreviewStore: ObservableObject {
    @Published private(set) var session = PreviewSession()
    @Published private(set) var dialogue = DialoguePreviewSession()
    @Published private(set) var notice: String?
    @Published private(set) var dialogueProbeCount = 0

    @Published private(set) var localPortrait = LocalPortraitSelection<CGImage>()
    enum SavedPortrait: Equatable {
        case pending, restoring, empty, saved, failed(LocalPortraitStorage.Failure)
    }

    enum PortraitOperation: Equatable {
        case idle, saving, clearing, saveFailed(LocalPortraitStorage.Failure), clearFailed(LocalPortraitStorage.Failure)
    }

    @Published private(set) var savedPortrait: SavedPortrait = .pending
    @Published private(set) var portraitOperation: PortraitOperation = .idle
    enum PortraitOrigin { case temporary, saved, restored }

    @Published private(set) var portraitOrigin: PortraitOrigin = .temporary
    private var portraitInForeground = true
    @Published private(set) var portraitFeedback = LocalPortraitFeedback()
    @Published private var portraitFeedbackVisible = false
    private var portraitFeedbackTask: Task<Void, Never>?
    private let feedbackLog = Logger(subsystem: "AetheriaPreview", category: "LocalPortraitFeedback")
    private let portraitStorage = LocalPortraitStorage()
    private var portraitRestore: Task<Void, Never>?
    private var portraitMutation: Task<Void, Never>?
    private let portraitLoader = LocalPortraitLoader()
    private var portraitReadProgress: Progress?
    private var portraitTask: Task<Void, Never>?
    private let portraitLog = Logger(subsystem: "AetheriaPreview", category: "LocalPortrait")

    @Published private var sceneIsActive = true
    private lazy var dialogueDriver = DialoguePreviewDriver { [weak self] delivery in
        self?.receive(delivery)
    }

    var draftBinding: Binding<String> {
        Binding(get: { self.session.draft }, set: { self.setDraft($0) })
    }

    var canSend: Bool { session.canSend && dialogue.canBegin && sceneIsActive }
    var canStopDialogue: Bool { dialogue.canCancel && session.connection == .online && sceneIsActive }
    var canReconcileDialogue: Bool {
        dialogue.canReconcile && session.connection == .online && sceneIsActive
    }
    var isManualDialogueFixture: Bool { dialogueDriver.isManual }
    var canAdvanceDialogueFixture: Bool {
        dialogueDriver.canAdvance && [.accepted, .streaming].contains(dialogue.phase)
            && dialogue.suspension == nil && session.connection == .online
    }
    var canInjectLateDialogueFixture: Bool { dialogueDriver.canInjectLate }

    var canChoosePortrait: Bool {
        switch portraitOperation {
        case .idle, .saveFailed: portraitInForeground
        case .saving, .clearing, .clearFailed: false
        }
    }

    var canSavePortrait: Bool {
        canChoosePortrait && !localPortrait.isSelecting && localPortrait.portrait != nil && portraitOrigin == .temporary
    }

    var canClearPortrait: Bool {
        guard portraitOperation != .clearing else { return false }
        if case .clearFailed = portraitOperation { return true }
        return localPortrait.portrait != nil || localPortrait.isSelecting || savedPortrait != .empty
    }

    private var portraitFeedbackAvailable: Bool {
        portraitFeedbackVisible && sceneIsActive && portraitInForeground &&
            localPortrait.portrait != nil && !localPortrait.isSelecting && canChoosePortrait
    }

    var canGreetLocalPortrait: Bool {
        portraitFeedbackAvailable && portraitFeedback.isEnabled && portraitFeedback.activeToken == nil
    }

    var canTogglePortraitFeedback: Bool { portraitFeedbackAvailable }

    func setPortraitFeedbackVisible(_ visible: Bool) {
        portraitFeedbackVisible = visible
        if !visible { retirePortraitFeedback() }
    }

    func greetLocalPortrait() {
        guard canGreetLocalPortrait,
              let token = portraitFeedback.begin(isAvailable: portraitFeedbackAvailable) else { return }
        feedbackLog.notice("Local feedback accepted")
        UIAccessibility.post(notification: .announcement, argument: "本机固定互动：你好。")
        portraitFeedbackTask = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(2)) }
            catch { return }
            guard !Task.isCancelled, let self else { return }
            if portraitFeedback.finish(token) {
                portraitFeedbackTask = nil
                feedbackLog.notice("Local feedback ended")
            }
        }
    }

    func toggleLocalPortraitFeedback() {
        guard canTogglePortraitFeedback else { return }
        if portraitFeedback.isEnabled {
            retirePortraitFeedback()
            portraitFeedback.setEnabled(false)
        } else {
            portraitFeedback.setEnabled(true)
        }
    }

    private func retirePortraitFeedback() {
        portraitFeedbackTask?.cancel()
        portraitFeedbackTask = nil
        if portraitFeedback.activeToken != nil {
            portraitFeedback.retire()
            feedbackLog.notice("Local feedback retired")
        }
    }

    func beginLocalPortraitSelection() -> UUID? {
        guard canChoosePortrait else { return nil }
        retirePortraitFeedback()
        cancelLocalPortraitRead()
        cancelPortraitRestore()
        portraitOperation = .idle
        return localPortrait.beginSelection()
    }

    func readLocalPortrait(_ provider: NSItemProvider, selection id: UUID) {
        guard localPortrait.startReading(id) else { return }
        guard let type = provider.registeredTypeIdentifiers.first(where: {
            $0 == UTType.png.identifier || $0 == UTType.jpeg.identifier
        }) else {
            finishLocalPortrait(id, with: .failure(.unsupported))
            return
        }

        portraitReadProgress = provider.loadFileRepresentation(forTypeIdentifier: type) { [weak self] url, error in
            let bytes = Result {
                guard let url, error == nil else { throw LocalPortraitLoader.Failure.unreadable }
                return try LocalPortraitLoader.readFileRepresentation(url)
            }
            Task { @MainActor [weak self] in
                self?.decodeLocalPortrait(bytes, selection: id)
            }
        }
    }

    private func decodeLocalPortrait(_ bytes: Result<Data, Error>, selection id: UUID) {
        guard localPortrait.isReading(id) else { return }
        portraitReadProgress = nil
        let loader = portraitLoader
        portraitTask = Task { [weak self] in
            let result: Result<CGImage, LocalPortraitLoader.Failure>
            do {
                result = .success(try await loader.load(bytes: bytes.get()))
            } catch {
                guard !Task.isCancelled else { return }
                result = .failure(error as? LocalPortraitLoader.Failure ?? .unreadable)
            }
            guard !Task.isCancelled, let self else { return }
            portraitTask = nil
            finishLocalPortrait(id, with: result)
        }
    }

    private func finishLocalPortrait(_ id: UUID, with result: Result<CGImage, LocalPortraitLoader.Failure>) {
        localPortrait.finish(id, with: result)
        switch result {
        case .success:
            portraitOrigin = .temporary
            portraitLog.notice("Portrait committed")
        case .failure(let failure):
            portraitLog.notice("Selection failed: \(String(describing: failure), privacy: .public)")
            UIAccessibility.post(notification: .announcement, argument: "未能载入本机外观。")
        }
        restorePortraitIfNeeded()
    }

    func cancelLocalPortraitSelection(_ id: UUID) {
        localPortrait.cancel(id)
        restorePortraitIfNeeded()
    }

    func saveLocalPortrait() {
        guard canSavePortrait, let image = localPortrait.portrait else { return }
        retirePortraitFeedback()
        cancelPortraitRestore()
        portraitOperation = .saving
        let available = UIApplication.shared.isProtectedDataAvailable
        let storage = portraitStorage
        portraitMutation = Task { [weak self] in
            do {
                try await storage.save(image, protectedDataAvailable: available)
                guard !Task.isCancelled, let self else { return }
                savedPortrait = .saved
                portraitOrigin = .saved
                portraitOperation = .idle
                UIAccessibility.post(notification: .announcement, argument: "已保存到本机，下次启动自动恢复。")
            } catch {
                guard !Task.isCancelled, let self else { return }
                portraitOperation = .saveFailed(portraitFailure(error, fallback: .writeFailed))
                restorePortraitIfNeeded()
            }
        }
    }

    func clearLocalPortrait() {
        clearLocalPortrait(reporting: nil)
    }

    private func clearLocalPortrait(reporting message: String?) {
        guard portraitOperation != .clearing else { return }
        retirePortraitFeedback()
        cancelLocalPortraitRead()
        cancelPortraitRestore()
        portraitMutation?.cancel()
        localPortrait.clear()
        portraitOrigin = .temporary
        portraitOperation = .clearing
        let available = UIApplication.shared.isProtectedDataAvailable
        let storage = portraitStorage
        portraitMutation = Task { [weak self] in
            do {
                try await storage.clear(protectedDataAvailable: available)
                guard let self else { return }
                savedPortrait = .empty
                portraitOperation = .idle
                portraitLog.notice("Portrait cleared")
                report(message ?? "本机图片已清除。")
            } catch {
                guard let self else { return }
                let failure = portraitFailure(error, fallback: .deleteFailed)
                portraitOperation = .clearFailed(failure)
                report(clearPortraitFailureMessage(failure), priority: .high)
            }
        }
    }

    func clearPortraitFailureMessage(_ failure: LocalPortraitStorage.Failure) -> String {
        failure == .protectedDataUnavailable
            ? "受保护的数据暂不可用，解锁后可重试清除。"
            : "无法删除已保存的本机图片，请重试。"
    }

    func setLocalPortraitForeground(_ foreground: Bool) {
        portraitInForeground = foreground
        localPortrait.setForeground(foreground)
        if foreground {
            retryProtectedPortraitRestore()
        } else {
            retirePortraitFeedback()
            cancelLocalPortraitRead()
            cancelPortraitRestore()
        }
        portraitLog.notice("Foreground: \(foreground, privacy: .public)")
    }

    func retryProtectedPortraitRestore() {
        if savedPortrait == .failed(.protectedDataUnavailable), UIApplication.shared.isProtectedDataAvailable {
            savedPortrait = .pending
        }
        restorePortraitIfNeeded()
    }

    func retryLocalPortraitRestore() {
        guard case .failed = savedPortrait else { return }
        savedPortrait = .pending
        restorePortraitIfNeeded()
    }

    private func restorePortraitIfNeeded() {
        guard savedPortrait == .pending, portraitInForeground,
              !localPortrait.isSelecting, canChoosePortrait else { return }
        savedPortrait = .restoring
        let storage = portraitStorage
        let available = UIApplication.shared.isProtectedDataAvailable
        portraitRestore = Task { [weak self] in
            do {
                let image = try await storage.restore(protectedDataAvailable: available)
                guard !Task.isCancelled, let self else { return }
                savedPortrait = image == nil ? .empty : .saved
                if let image, localPortrait.restore(image) {
                    portraitOrigin = .restored
                    portraitLog.notice("Saved portrait restored")
                }
            } catch {
                guard !Task.isCancelled, let self else { return }
                savedPortrait = .failed(portraitFailure(error, fallback: .unreadable))
                if !available { retryProtectedPortraitRestore() }
            }
        }
    }

    private func portraitFailure(_ error: Error, fallback: LocalPortraitStorage.Failure) -> LocalPortraitStorage.Failure {
        let failure = error as? LocalPortraitStorage.Failure ?? fallback
        switch failure {
        case .unreadable, .writeFailed, .deleteFailed:
            return UIApplication.shared.isProtectedDataAvailable ? failure : .protectedDataUnavailable
        default:
            return failure
        }
    }

    private func cancelPortraitRestore() {
        portraitRestore?.cancel()
        portraitRestore = nil
        if savedPortrait == .restoring { savedPortrait = .pending }
    }

    private func cancelLocalPortraitRead() {
        portraitReadProgress?.cancel()
        portraitReadProgress = nil
        portraitTask?.cancel()
        portraitTask = nil
    }

    func setDraft(_ text: String) { session.setDraft(text) }

    func connectMock() {
        if session.connectMock() {
            report("合成示例已载入。当前没有连接真实 Mac。", priority: .high)
        }
    }

    func disconnect() {
        if session.disconnect() {
            suspendDialogue(.offline)
            report("Mock 已离线，合成缓存与草稿保留在本次运行中。")
        }
    }

    func reconnect() {
        if session.reconnect() {
            report("Mock 已重连。草稿仍未发送，请自行确认后发送。")
            resumeDialogueIfPossible()
        }
    }

    func loadSampleCache() {
        if session.loadSampleCache() {
            report("合成示例已重新载入，现有草稿没有发送。")
        }
    }

    func clearCache() {
        retireDialogue()
        let cleared = session.clearCache()
        clearLocalPortrait(reporting: cleared ? "本机图片、合成角色、消息、记忆与草稿已清除。" : nil)
    }

    func revoke() {
        retireDialogue()
        let revoked = session.revoke()
        clearLocalPortrait(reporting: revoked ? "Mock 已撤销，本机图片、合成缓存与草稿已清除。" : nil)
    }

    func reset() {
        retireDialogue()
        let reset = session.reset()
        clearLocalPortrait(reporting: reset ? "预览已重置，本机图片已清除，可以重新开始。" : nil)
    }

    func sendDraft() {
        guard dialogue.canBegin, sceneIsActive else {
            report("请先停止或核对当前 Mock 回合，新草稿仍保留。")
            return
        }
        // Construct both value states first so an inadmissible dialogue request
        // cannot leave a user row or increment the visible submission count.
        var nextSession = session
        switch nextSession.beginStreamingDraft() {
        case .sent(let receipt):
            var nextDialogue = dialogue
            guard let character = nextSession.character,
                  let token = nextDialogue.begin(text: session.draft, receiptID: receipt.id,
                                                 characterID: character.id),
                  let request = nextDialogue.request else { return }
            session = nextSession
            dialogue = nextDialogue
            report("已提交到本地 Mock，正在等待分段回复。", priority: .high)
            dialogueDriver.start(request: request, token: token, sequence: receipt.sequence)
        case .emptyDraft:
            report("请先输入草稿内容。")
        case .notConnected:
            report("当前无法提交到 Mock，草稿保留。")
        case .noCharacter:
            report("请先重新载入示例角色，草稿保留。")
        }
    }

    func stopDialogue() {
        guard canStopDialogue, let token = dialogue.requestCancellation() else { return }
        report("已请求停止 Mock，最终状态仍需核对。")
        if !dialogueDriver.requestCancellation(token: token) { dialogue.fail(token: token) }
    }

    func reconcileDialogue() {
        guard canReconcileDialogue, let token = dialogue.beginReconciliation() else { return }
        if !dialogueDriver.reconcile(token: token) { dialogue.fail(token: token) }
    }

    func setSceneActive(_ active: Bool) {
        guard sceneIsActive != active else { return }
        sceneIsActive = active
        if !active { retirePortraitFeedback() }
        portraitLog.notice("Scene active: \(active, privacy: .public)")
        if active { resumeDialogueIfPossible() }
        else { suspendDialogue(.background) }
    }

    func advanceDialogueFixture() {
        guard canAdvanceDialogueFixture else { return }
        dialogueDriver.advanceFixture()
    }

    func injectLateDialogueFixture() {
        guard isManualDialogueFixture, canInjectLateDialogueFixture else { return }
        dialogueDriver.injectLateFixture()
        dialogueProbeCount += 1
    }

    private func suspendDialogue(_ reason: DialoguePreviewSession.Suspension) {
        if dialogue.suspend(reason) { dialogueDriver.suspendDelivery() }
    }

    private func resumeDialogueIfPossible() {
        guard sceneIsActive, session.connection == .online, dialogue.resume() else { return }
        reconcileDialogue()
    }

    private func retireDialogue() {
        // Invalidate callbacks before cancelling asynchronous delivery, then clear
        // the separately owned Mock job and its content. Identity counters persist.
        dialogue.retire()
        dialogueDriver.retire()
    }

    private func receive(_ delivery: DialoguePreviewDriver.Delivery) {
        switch delivery {
        case let .accepted(token, requestID, turnID):
            dialogue.receiveAccepted(token: token, requestID: requestID, turnID: turnID)
        case let .delta(token, turnID, messageID, sequence, text):
            dialogue.receiveDelta(token: token, turnID: turnID, messageID: messageID,
                                  sequence: sequence, text: text)
            reconcileAutomaticallyIfNeeded()
        case let .completionHint(token, turnID, messageID, finalSequence):
            dialogue.receiveCompletionHint(token: token, turnID: turnID,
                                           messageID: messageID, finalSequence: finalSequence)
            reconcileAutomaticallyIfNeeded()
        case let .cancellationAccepted(token, operationID):
            dialogue.receiveCancellationAccepted(token: token, operationID: operationID)
        case let .needsReconciliation(requestID):
            guard dialogue.request?.requestID == requestID else { return }
            reconcileDialogue()
        case let .snapshot(token, turnID, status, messages, cancellationStatus):
            guard dialogue.receiveSnapshot(token: token, turnID: turnID, status: status,
                                           messages: messages, cancellationStatus: cancellationStatus) else { return }
            if dialogue.phase == .completed, let request = dialogue.request,
               let reply = dialogue.committedMessages.first {
                session.completeStreamingReply(receiptID: request.receiptID, text: reply.text)
            }
            switch dialogue.phase {
            case .completed: report("Mock 回复已核对完成。")
            case .interrupted: report("Mock 回合已中断，新草稿仍未发送。")
            case .unknown: report("Mock 结果仍待核对，未重新提交。")
            case .failed: report("Mock 回合失败，新草稿仍保留。")
            default: break
            }
        }
    }

    private func reconcileAutomaticallyIfNeeded() {
        guard !isManualDialogueFixture, dialogue.phase == .reconciling,
              dialogue.callbackToken == nil, canReconcileDialogue else { return }
        dialogueDriver.suspendDelivery()
        reconcileDialogue()
    }

    private func report(_ message: String, priority: UIAccessibilityPriority = .default) {
        notice = message
        let announcement = NSAttributedString(string: message, attributes: [
            .accessibilitySpeechAnnouncementPriority: priority
        ])
        UIAccessibility.post(notification: .announcement, argument: announcement)
    }
}
