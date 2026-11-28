import AetheriaPreview
import SwiftUI

@MainActor
struct SettingsView: View {
    @EnvironmentObject private var store: PreviewStore
    @State private var confirmClear = false
    @State private var confirmRevoke = false
    @State private var confirmReset = false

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
                .disabled(!store.session.canEditDraft)
                .accessibilityIdentifier("action.clearCache")
            } header: {
                Text("本机预览数据")
            } footer: {
                Text("合成角色、消息、记忆与草稿只保存在内存中，结束本次运行后清空。")
            }

            Section {
                Button("模拟撤销", role: .destructive) {
                    confirmRevoke = true
                }
                .disabled(!store.session.canEditDraft)
                .accessibilityIdentifier("action.revoke")
                Button("重置预览", role: .destructive) {
                    confirmReset = true
                }
                .accessibilityIdentifier("action.reset")
            } header: {
                Text("预览生命周期")
            } footer: {
                Text("撤销会停止 Mock 会话并清除合成数据。重置会回到尚未开始的状态。")
            }

            Section("关于本轮预览") {
                Text("iPhone 客户端 · IOS-01")
                    .font(.headline)
                Text("四页交互与本机状态预览。真实 Mac 配对、角色渲染、流式对话和跨设备同步将在后续接入。")
                    .foregroundStyle(.secondary)
                PreviewNotice()
            }
        }
        .navigationTitle("设置")
        .accessibilityIdentifier("screen.settings")
        .confirmationDialog("清除本机预览数据？", isPresented: $confirmClear, titleVisibility: .visible) {
            Button("清除合成数据与草稿", role: .destructive, action: store.clearCache)
                .accessibilityIdentifier("action.confirmClearCache")
            Button("取消", role: .cancel) {}
        } message: {
            Text("合成角色、消息、记忆与草稿将被清除。当前 Mock 连接状态保留，在线时可以手动重新载入示例。")
        }
        .confirmationDialog("撤销此预览？", isPresented: $confirmRevoke, titleVisibility: .visible) {
            Button("撤销并清除", role: .destructive, action: store.revoke)
                .accessibilityIdentifier("action.confirmRevoke")
            Button("取消", role: .cancel) {}
        } message: {
            Text("停止本次 Mock 会话并清除合成缓存与草稿。重新体验需要先重置预览。")
        }
        .confirmationDialog("重置预览？", isPresented: $confirmReset, titleVisibility: .visible) {
            Button("重置并清除", role: .destructive, action: store.reset)
                .accessibilityIdentifier("action.confirmReset")
            Button("取消", role: .cancel) {}
        } message: {
            Text("清除本次运行的全部合成内容、Mock 状态与草稿，回到尚未开始的状态。")
        }
    }
}
