import AetheriaPreview
import SwiftUI

@MainActor
struct CompanionView: View {
    @EnvironmentObject private var store: PreviewStore
    @Binding var selectedTab: PreviewTab

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                PreviewDisclosure()
                ConnectionSummary(session: store.session)

                if let character = store.session.character {
                    characterPanel(character)
                    recentInteraction
                    quickEntries
                } else {
                    emptyPanel
                }

                if !store.session.draft.isEmpty {
                    PreviewPanel {
                        VStack(alignment: .leading, spacing: 10) {
                            Label("还有一份未发送的草稿", systemImage: "square.and.pencil")
                                .font(.headline)
                            Text(store.session.draft)
                                .lineLimit(3)
                                .foregroundStyle(.secondary)
                            Button("继续编辑") { selectedTab = .chat }
                                .accessibilityIdentifier("action.editDraft")
                        }
                    }
                }

                PreviewNotice()
            }
            .padding()
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle("陪伴")
        .accessibilityIdentifier("screen.companion")
    }

    private func characterPanel(_ character: PreviewCharacter) -> some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 20) {
                VStack(spacing: 14) {
                    Image(systemName: "person.crop.square")
                        .font(.system(size: 64, weight: .ultraLight))
                        .foregroundStyle(.teal)
                        .padding(28)
                        .background(.teal.opacity(0.08), in: RoundedRectangle(cornerRadius: 28))
                        .accessibilityHidden(true)
                    Text("角色占位")
                        .font(.headline)
                    Text("本轮尚未接入角色资源")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 16)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("companion.placeholder")

                Divider()

                VStack(alignment: .leading, spacing: 8) {
                    Text(character.name)
                        .font(.title2.weight(.semibold))
                    Text(character.summary)
                        .foregroundStyle(.secondary)
                }
                .accessibilityIdentifier("companion.character")

                Button {
                    selectedTab = .chat
                } label: {
                    Label("聊一会儿", systemImage: "bubble.left")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .accessibilityIdentifier("action.openChat")
            }
        }
    }

    private var recentInteraction: some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 12) {
                Text("最近的示例互动")
                    .font(.headline)
                if let message = store.session.messages.last {
                    Text(message.text)
                        .foregroundStyle(.secondary)
                    Text("合成内容 · 仅在本次运行中保留")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    Text("在对话页发送一段文字，体验固定的 Mock 回复。")
                        .foregroundStyle(.secondary)
                }
            }
        }
    }

    private var quickEntries: some View {
        Button {
            selectedTab = .memories
        } label: {
            Label("查看 \(store.session.memories.count) 条合成记忆", systemImage: "book.closed")
                .frame(maxWidth: .infinity)
        }
        .buttonStyle(.bordered)
        .controlSize(.large)
        .accessibilityIdentifier("action.openMemories")
    }

    private var emptyPanel: some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 20) {
                switch store.session.connection {
                case .unpaired:
                    PreviewEmptyState(
                        symbol: "sparkles",
                        title: "从一段合成陪伴开始",
                        detail: "先体验页面与状态切换。示例不会访问真实设备，也不会读写你的角色或记忆。"
                    )
                    Button(action: store.connectMock) {
                        Label("开始 Mock 预览", systemImage: "play.fill")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.large)
                    .accessibilityIdentifier("action.connectMock")
                case .revoked:
                    PreviewEmptyState(
                        symbol: "hand.raised",
                        title: "预览已撤销",
                        detail: "当前没有可显示的合成角色。可以到设置重置预览，再重新开始。"
                    )
                    Button("前往设置") { selectedTab = .settings }
                        .buttonStyle(.bordered)
                case .online, .offline:
                    PreviewEmptyState(
                        symbol: "tray",
                        title: "预览内容已清除",
                        detail: "Mock 在线时可重新载入合成示例。已有草稿只会在你点击发送后提交到 Mock。"
                    )
                    LoadSampleButton()
                    if store.session.connection == .offline {
                        Button("模拟重连", action: store.reconnect)
                            .buttonStyle(.bordered)
                            .accessibilityIdentifier("action.reconnect")
                    }
                }
            }
        }
    }
}
