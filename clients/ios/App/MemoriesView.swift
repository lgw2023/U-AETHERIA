import AetheriaPreview
import SwiftUI

@MainActor
struct MemoriesView: View {
    @EnvironmentObject private var store: PreviewStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                PreviewDisclosure()
                ConnectionSummary(session: store.session)

                Text("只读合成记忆")
                    .font(.title3.weight(.semibold))
                Text("这里展示本次预览加载的合成缓存。当前没有对 Mac 记忆的读写。")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)

                if store.session.memories.isEmpty {
                    PreviewPanel {
                        PreviewEmptyState(
                            symbol: "book.closed",
                            title: "没有可显示的示例记忆",
                            detail: emptyDetail
                        )
                        .accessibilityIdentifier("memories.empty")
                    }
                    LoadSampleButton()
                } else {
                    ForEach(store.session.memories) { memory in
                        PreviewPanel {
                            VStack(alignment: .leading, spacing: 12) {
                                Text(memory.title)
                                    .font(.headline)
                                Text(memory.body)
                                Label("合成记忆 · 只读", systemImage: "doc.text")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityIdentifier("memory.\(memory.id)")
                    }
                }

                PreviewNotice()
            }
            .padding()
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationTitle("记忆")
        .accessibilityIdentifier("screen.memories")
    }

    private var emptyDetail: String {
        switch store.session.connection {
        case .unpaired:
            return "先在陪伴页开始 Mock 预览，再查看合成记忆。"
        case .revoked:
            return "预览已撤销，合成记忆已清除。重置预览后才能重新开始。"
        case .offline:
            return "本机合成缓存已清空。重连后可手动重新载入示例。"
        case .online:
            return "可重新载入合成示例；此操作不会创建或修改真实记忆。"
        }
    }
}
