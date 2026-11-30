import AetheriaPreview
import SwiftUI

@MainActor
struct ChatView: View {
    @EnvironmentObject private var store: PreviewStore
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @FocusState private var composerFocused: Bool
    @AccessibilityFocusState(for: .voiceOver) private var draftAccessibilityFocused: Bool

    private enum ScrollTarget: Hashable {
        case composer
    }

    var body: some View {
        ScrollViewReader { proxy in
            // One scrollable hierarchy lets the composer grow with Dynamic Type
            // and keeps the same text field when the available height changes.
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    PreviewDisclosure()
                    ConnectionSummary(session: store.session)

                    if store.session.messages.isEmpty {
                        PreviewPanel {
                            PreviewEmptyState(
                                symbol: "bubble.left.and.bubble.right",
                                title: "这里还没有示例对话",
                                detail: emptyDetail
                            )
                            .accessibilityIdentifier("chat.empty")
                        }
                        LoadSampleButton()
                    } else {
                        ForEach(store.session.messages) { message in
                            messageRow(message)
                                .id(message.id)
                        }
                    }

                    if store.dialogue.request != nil || store.isManualDialogueFixture {
                        dialoguePanel
                    }

                    PreviewNotice()
                    Divider()
                    composer
                        .id(ScrollTarget.composer)
                }
                .padding()
            }
            .scrollDismissesKeyboard(.interactively)
            .onAppear {
                if store.session.canEditDraft {
                    proxy.scrollTo(ScrollTarget.composer, anchor: .top)
                }
            }
            .onChange(of: store.session.sentCount) { previous, current in
                if current > previous {
                    // Only an explicit send returns to the composer. Provisional
                    // deltas and the later committed reply do not move the reader
                    // or take focus from a new draft being edited.
                    proxy.scrollTo(ScrollTarget.composer, anchor: .top)
                }
            }
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle("对话")
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("收起键盘") { composerFocused = false }
                    .accessibilityIdentifier("keyboard.dismiss")
            }
        }
        .onChange(of: store.session.sentCount) { previous, current in
            if current > previous { draftAccessibilityFocused = true }
        }
        .onChange(of: store.session.canEditDraft) { _, canEdit in
            if !canEdit { composerFocused = false }
        }
    }

    private var emptyDetail: String {
        switch store.session.connection {
        case .unpaired:
            return "先在陪伴页开始 Mock 预览。"
        case .revoked:
            return "预览已撤销，合成消息与草稿已清除。"
        case .offline:
            return "预览缓存为空。你仍可编辑草稿，重连不会自动发送。"
        case .online:
            return "重新载入合成示例后，可向 Mock 发送草稿。"
        }
    }

    private func messageRow(_ message: PreviewMessage) -> some View {
        let isUser = message.role == .user
        return VStack(alignment: .leading, spacing: 8) {
            Label(isUser ? "你 · 本机预览" : "陪伴者 · 固定 Mock 回复",
                  systemImage: isUser ? "person" : "sparkles")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            Text(message.text)
                .textSelection(.enabled)
            Text("示例时间 \(message.createdAt.formatted(date: .omitted, time: .shortened))")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
        .background(
            isUser ? Color.teal.opacity(0.10) : Color(uiColor: .secondarySystemGroupedBackground),
            in: RoundedRectangle(cornerRadius: 18, style: .continuous)
        )
        .padding(isUser ? .leading : .trailing, 16)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("chat.message.\(message.id)")
    }

    private var composer: some View {
        VStack(alignment: .leading, spacing: 10) {
            TextField("写下草稿", text: store.draftBinding, axis: .vertical)
                .lineLimit(1...3)
                .focused($composerFocused)
                .padding(12)
                .background(Color(uiColor: .tertiarySystemFill), in: RoundedRectangle(cornerRadius: 12))
                .disabled(!store.session.canEditDraft)
                .accessibilityLabel("消息草稿")
                .accessibilityFocused($draftAccessibilityFocused)
                .accessibilityHint("仅在本次运行中保留。重连不会自动发送。")
                .accessibilityIdentifier("chat.draft")

            composerActionsLayout {
                Text("\(store.session.draft.count)/\(PreviewSession.draftLimit)")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("草稿 \(store.session.draft.count) 字，上限 \(PreviewSession.draftLimit) 字")
                Button(action: store.sendDraft) {
                    HStack(alignment: .center, spacing: 8) {
                        Image(systemName: "arrow.up")
                            .accessibilityHidden(true)
                        Text("发送到 Mock")
                            .lineLimit(nil)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, minHeight: 44)
                }
                .buttonStyle(.borderedProminent)
                .disabled(!store.canSend)
                .accessibilityLabel("发送到 Mock")
                .accessibilityIdentifier("action.sendMock")
            }

            Text("草稿与示例仅保留在本次运行，结束本次运行后清空。")
                .font(.caption2)
                .foregroundStyle(.secondary)
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("chat.inputHelp")
        }
        .padding()
        .background(
            Color(uiColor: .secondarySystemGroupedBackground),
            in: RoundedRectangle(cornerRadius: 18, style: .continuous)
        )
    }

    private var composerActionsLayout: AnyLayout {
        if dynamicTypeSize.isAccessibilitySize {
            AnyLayout(VStackLayout(alignment: .leading, spacing: 12))
        } else {
            AnyLayout(HStackLayout(alignment: .center, spacing: 12))
        }
    }

    private var dialoguePanel: some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 12) {
                Text(dialogueStatus)
                    .font(.headline)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("dialogue.status")
                Text(dialogueDetail)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("dialogue.detail")

                if !store.dialogue.partialText.isEmpty {
                    Text("临时片段 · 尚未核对为完整回复")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Text(store.dialogue.partialText)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("dialogue.partial")
                }

                if let cancellation = store.dialogue.cancellation {
                    Text(cancellationDetail(cancellation.status))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("dialogue.cancellation")
                }

                composerActionsLayout {
                    Button(action: store.stopDialogue) {
                        Text("停止生成")
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, minHeight: 44)
                    }
                    .buttonStyle(.bordered)
                    .disabled(!store.canStopDialogue)
                    .accessibilityIdentifier("action.stopDialogue")

                    Button(action: store.reconcileDialogue) {
                        Text("核对状态")
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, minHeight: 44)
                    }
                    .buttonStyle(.bordered)
                    .disabled(!store.canReconcileDialogue)
                    .accessibilityIdentifier("action.reconcileDialogue")
                }

                #if DEBUG
                if store.isManualDialogueFixture { dialogueFixtureControls }
                #endif
            }
        }
    }

    private var dialogueStatus: String {
        if store.dialogue.suspension != nil {
            return store.session.connection == .offline ? "等待重连后核对" : "等待返回前台后核对"
        }
        switch store.dialogue.phase {
        case .idle: return "流式 Mock 尚未开始"
        case .submitting: return "正在提交到 Mock"
        case .accepted: return "Mock 已受理"
        case .streaming: return "Mock 正在分段回复"
        case .cancelRequested:
            guard let cancellation = store.dialogue.cancellation else {
                return "已请求停止，等待回执"
            }
            return ["accepted", "running"].contains(cancellation.status)
                ? "停止请求已受理，待核对" : "停止操作已返回，回合待核对"
        case .reconciling: return "正在核对 Mock 回合"
        case .completed: return "Mock 回复已核对完成"
        case .interrupted: return "Mock 回合已中断"
        case .unknown: return "Mock 结果仍待核对"
        case .failed: return "Mock 回合失败"
        }
    }

    private var dialogueDetail: String {
        if store.dialogue.suspension != nil {
            return "已停止接收旧片段。恢复时只核对这次回合，新草稿不会自动发送。"
        }
        switch store.dialogue.phase {
        case .idle: return "显式发送后分段显示合成回复，所有内容仅在本次运行保留。"
        case .submitting, .accepted:
            return "仅本地 Mock 已受理，回复尚未完成。你可以继续编辑下一份草稿。"
        case .streaming:
            return "片段来自本地合成脚本，完整结果核对后才加入消息记录。"
        case .cancelRequested:
            return store.dialogue.cancellation == nil
                ? "旧片段已停用，正在等待停止请求的回执。原回合的最终状态仍需核对。"
                : "旧片段已停用。停止操作的回执不代表原回合已停止，请继续核对原回合。"
        case .reconciling:
            return "正在核对原 Mock 回合的完整结果，不会重新提交。"
        case .completed:
            return "完整合成回复已加入记录，没有重新提交。下一份草稿仍需显式发送。"
        case .interrupted:
            return "已核对原 Mock 回合为中断，临时片段没有保存为完整回复。"
        case .unknown:
            return "保留原提交身份，请再次核对。不会为未知结果创建新的提交。"
        case .failed:
            return "已核对原 Mock 回合失败；现有草稿保留，可自行决定后续操作。"
        }
    }

    private func cancellationDetail(_ status: String) -> String {
        switch status {
        case "accepted": return "停止请求已受理；尚未确认回合停止。"
        case "running": return "停止操作正在处理；回合结果仍需核对。"
        case "completed": return "停止操作已完成；回合结果以核对状态为准。"
        case "failed": return "停止操作失败；原回合是否仍在继续需要核对。"
        case "unknown": return "停止操作结果未知；请核对原回合和停止操作。"
        case "cancelled": return "停止操作已取消；这不表示原回合已中断。"
        default: return "停止操作状态待核对；不据此判断回合结束。"
        }
    }

    #if DEBUG
    private var dialogueFixtureControls: some View {
        VStack(alignment: .leading, spacing: 8) {
            Divider()
            Text("Debug 手动合成事件夹具 · 未连接真实服务")
                .font(.caption)
                .fixedSize(horizontal: false, vertical: true)
            Text(store.dialogue.phase.rawValue)
                .font(.caption2)
                .accessibilityIdentifier("dialogue.phase")
            Text(store.dialogue.request?.requestID ?? "none")
                .font(.caption2)
                .accessibilityIdentifier("dialogue.requestID")
            Text(store.dialogue.turnID ?? "none")
                .font(.caption2)
                .accessibilityIdentifier("dialogue.turnID")
            Text(String(store.dialogueProbeCount))
                .font(.caption2)
                .accessibilityIdentifier("dialogue.probeCount")
            Button(action: store.advanceDialogueFixture) {
                Text("推进一次合成事件")
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, minHeight: 44)
            }
            .buttonStyle(.bordered)
            .disabled(!store.canAdvanceDialogueFixture)
            .accessibilityIdentifier("action.advanceDialogueFixture")
            Button(action: store.injectLateDialogueFixture) {
                Text("注入迟到片段")
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, minHeight: 44)
            }
            .buttonStyle(.bordered)
            .disabled(!store.canInjectLateDialogueFixture)
            .accessibilityIdentifier("action.injectLateDialogueFixture")
        }
    }
    #endif
}
