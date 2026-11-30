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
            .onChange(of: store.session.messages.last?.id) { _, newID in
                if newID != nil {
                    // Keep editing reachable after a send, including when the
                    // composer is taller than the visible keyboard viewport.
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
                .disabled(!store.session.canSend)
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
}
