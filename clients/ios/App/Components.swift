import AetheriaPreview
import SwiftUI

@MainActor
struct PreviewDisclosure: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label("Mock 预览", systemImage: "testtube.2")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.teal)
            Text("未连接真实 Mac · 合成示例与输入仅用于本机预览")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("mock.disclosure")
    }
}

@MainActor
struct PreviewPanel<Content: View>: View {
    private let content: Content

    init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

    var body: some View {
        content
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(20)
            .background(
                Color(uiColor: .secondarySystemGroupedBackground),
                in: RoundedRectangle(cornerRadius: 22, style: .continuous)
            )
    }
}

@MainActor
struct ConnectionSummary: View {
    let session: PreviewSession

    private var status: (title: String, symbol: String, color: Color, detail: String) {
        switch session.connection {
        case .unpaired:
            return ("未开始", "circle.dashed", .secondary,
                    "开始预览后，可体验合成陪伴、对话与记忆。")
        case .online:
            return ("Mock 在线", "checkmark.circle.fill", .teal,
                    "仅模拟本机交互，没有真实设备连接。")
        case .offline:
            return ("Mock 离线", "wifi.slash", .orange,
                    "可查看已加载的合成缓存并编辑草稿；重连后仍需手动发送。")
        case .revoked:
            return ("Mock 已撤销", "hand.raised.fill", .red,
                    "合成缓存与草稿已清除。重新体验前，请到设置重置预览。")
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label {
                Text(status.title)
            } icon: {
                Image(systemName: status.symbol)
                    .foregroundStyle(status.color)
            }
                .font(.subheadline.weight(.semibold))
                .accessibilityIdentifier("connection.status")

            if let host = session.host {
                Text(host.name)
                    .font(.subheadline)
            }

            Text(status.detail)
                .font(.caption)
                .foregroundStyle(.secondary)

            if let date = session.lastLoadedAt {
                Text("示例时间：\(date.formatted(date: .abbreviated, time: .shortened))")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
        .background(status.color.opacity(0.08), in: RoundedRectangle(cornerRadius: 16))
    }
}

@MainActor
struct PreviewNotice: View {
    @EnvironmentObject private var store: PreviewStore

    var body: some View {
        if let notice = store.notice {
            Label(notice, systemImage: "info.circle")
                .font(.caption)
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("preview.notice")
        }
    }
}

@MainActor
struct PreviewEmptyState: View {
    let symbol: String
    let title: String
    let detail: String

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Image(systemName: symbol)
                .font(.largeTitle)
                .foregroundStyle(.teal)
                .accessibilityHidden(true)
            Text(title)
                .font(.title3.weight(.semibold))
            Text(detail)
                .font(.body)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

@MainActor
struct LoadSampleButton: View {
    @EnvironmentObject private var store: PreviewStore

    var body: some View {
        if store.session.connection == .online && store.session.cacheIsEmpty {
            Button(action: store.loadSampleCache) {
                Label("重新载入合成示例", systemImage: "arrow.clockwise")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .accessibilityIdentifier("action.loadSampleCache")
        }
    }
}
