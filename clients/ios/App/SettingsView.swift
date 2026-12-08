import AetheriaPreview
import SwiftUI

@MainActor
struct SettingsView: View {
    @EnvironmentObject private var store: PreviewStore
    @State private var confirmClear = false
    private enum Action: Hashable {
        case revoke, reset, start
    }

    private enum Confirmation: String, Identifiable {
        case revoke, reset
        var id: Self { self }
    }

    @AccessibilityFocusState(for: .voiceOver) private var focusedAction: Action?
    @State private var confirmation: Confirmation?
    @State private var returnFocus: Action?

    var body: some View {
        Form {
            Section {
                PreviewDisclosure()
                ConnectionSummary(session: store.session)
            }

            Section {
                switch store.session.connection {
                case .unpaired:
                    Button("开始 Mock 预览", action: store.connectMock)
                        .accessibilityIdentifier("action.connectMock")
                        .accessibilityFocused($focusedAction, equals: .start)
                case .online:
                    Button("模拟断开", action: store.disconnect)
                        .accessibilityIdentifier("action.disconnect")
                case .offline:
                    Button("模拟重连", action: store.reconnect)
                        .accessibilityIdentifier("action.reconnect")
                case .revoked:
                    Text("预览已撤销。重置后可重新开始。")
                        .foregroundStyle(.secondary)
                }
            } header: {
                Text("Mock 连接")
            } footer: {
                Text("断开会保留本次运行的合成缓存与草稿。重连不会自动发送草稿。")
            }

            Section {
                HStack {
                    Text("本次 Mock 提交")
                    Spacer()
                    Text("\(store.session.sentCount)")
                        .foregroundStyle(.secondary)
                        .accessibilityIdentifier("mock.sentCount")
                }
                if let receipt = store.session.lastReceipt {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("最近的 Mock 回执")
                        Text(receipt.id)
                            .font(.caption.monospaced())
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                    }
                }
                LoadSampleButton()
                Button("清除本机预览数据", role: .destructive) {
                    confirmClear = true
                }
                .disabled(store.portraitOperation == .clearing
                          || (!store.session.canEditDraft && !store.canClearPortrait))
                .accessibilityIdentifier("action.clearCache")
                if store.portraitOperation == .clearing {
                    Text("正在清除本机图片…")
                } else if case .clearFailed(let failure) = store.portraitOperation {
                    Text(store.clearPortraitFailureMessage(failure))
                    Button("重试清除图片", action: store.clearLocalPortrait)
                        .accessibilityIdentifier("action.retryClearPortrait")
                }
            } header: {
                Text("本机预览数据")
            } footer: {
                Text("已保存的外观下次启动会恢复。临时图片、合成角色、消息、记忆与草稿在退出 App 后清除。")
            }

            Section {
                Button("模拟撤销", role: .destructive) {
                    returnFocus = .revoke
                    confirmation = .revoke
                }
                .disabled(!store.session.canEditDraft || store.portraitOperation == .clearing)
                .accessibilityIdentifier("action.revoke")
                .accessibilityFocused($focusedAction, equals: .revoke)
                Button("重置预览", role: .destructive) {
                    returnFocus = .reset
                    confirmation = .reset
                }
                .disabled(store.portraitOperation == .clearing)
                .accessibilityIdentifier("action.reset")
                .accessibilityFocused($focusedAction, equals: .reset)
            } header: {
                Text("预览生命周期")
            } footer: {
                Text("撤销会停止 Mock 会话并清除合成数据和本机图片。重置会清除上述内容并回到尚未开始的状态。")
            }

            Section("关于本轮预览") {
                Text("iPhone 客户端 · 本机预览")
                    .font(.headline)
                Text("四页交互、分段合成回复和停止／核对。在陪伴页可临时预览图片，或保存为下次启动时恢复的本机外观。")
                    .foregroundStyle(.secondary)
                PreviewNotice()
            }
        }
        .navigationTitle("设置")
        .confirmationDialog("清除本机预览数据？", isPresented: $confirmClear, titleVisibility: .visible) {
            Button("清除图片、合成数据与草稿", role: .destructive, action: store.clearCache)
                .accessibilityIdentifier("action.confirmClearCache")
            Button("取消", role: .cancel) {}
        } message: {
            Text("临时及已保存的本机图片、合成角色、消息、记忆与草稿将被清除。当前 Mock 连接状态保留，在线时可以手动重新载入示例。")
        }
        .sheet(item: $confirmation, onDismiss: {
            focusedAction = returnFocus
            returnFocus = nil
        }) { dialog in
            let revoking = dialog == .revoke
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    Text(revoking ? "撤销此预览？" : "重置预览？")
                        .font(.title2.bold())
                        .accessibilityAddTraits(.isHeader)
                    Text(revoking
                         ? "停止本次 Mock 会话并清除临时及已保存的本机图片、合成缓存与草稿。重新体验需要先重置预览。"
                         : "清除临时及已保存的本机图片、全部合成内容、Mock 状态与草稿，回到尚未开始的状态。")
                    Button(revoking ? "撤销并清除" : "重置并清除", role: .destructive) {
                        if revoking {
                            returnFocus = .reset
                            store.revoke()
                        } else {
                            returnFocus = .start
                            store.reset()
                        }
                        confirmation = nil
                    }
                    .accessibilityIdentifier(revoking ? "action.confirmRevoke" : "action.confirmReset")
                    Button("取消", role: .cancel) { confirmation = nil }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(24)
            }
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.hidden)
        }
    }
}
