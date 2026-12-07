import AetheriaPreview
import SwiftUI
import UIKit
import UniformTypeIdentifiers

@MainActor
struct LocalPortraitView: View {
    @EnvironmentObject private var store: PreviewStore
    @Environment(\.scenePhase) private var scenePhase
    @State private var pickerSelection: PickerSelection?
    private struct PickerSelection: Identifiable { let id: UUID }

    var body: some View {
        PreviewPanel {
            VStack(alignment: .leading, spacing: 12) {
                Text("本机外观预览")
                    .font(.headline)
                    .accessibilityAddTraits(.isHeader)

                if scenePhase == .active, let image = store.localPortrait.portrait {
                    Image(image, scale: 1, orientation: .up, label: Text("已选取的静态图片"))
                        .resizable()
                        .scaledToFit()
                        .frame(maxWidth: 300, maxHeight: 280)
                        .frame(maxWidth: .infinity)
                        .accessibilityIdentifier("localPortrait.image")
                }

                Text(status)
                    .font(.subheadline)
                    .accessibilityIdentifier("localPortrait.status")
                Text("选取 PNG 或 JPEG，仅在本次运行中显示。角色绑定、Mac 同步和真实对话均与此预览独立。")
                    .font(.caption)
                    .foregroundStyle(.secondary)

                ViewThatFits(in: .horizontal) {
                    HStack { chooseButton; clearButton }
                    VStack(alignment: .leading) { chooseButton; clearButton }
                }
                .buttonStyle(.bordered)
                .controlSize(.large)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .sheet(item: $pickerSelection) { selection in
            LocalDocumentPicker { url in
                if pickerSelection?.id == selection.id { pickerSelection = nil }
                if let url { store.readLocalPortrait(url, selection: selection.id) }
                else { store.cancelLocalPortraitSelection(selection.id) }
            }
            .ignoresSafeArea()
            .interactiveDismissDisabled()
        }
    }

    private var status: String {
        if store.localPortrait.isLoading { return "正在读取图片…" }
        if let failure = store.localPortrait.failure {
            let detail: String
            switch failure {
            case .tooLarge: detail = "图片超过 16 MiB 或 4096 × 4096 像素限制。"
            case .unsupported: detail = "请选择单帧 PNG 或 JPEG。"
            case .invalid: detail = "图片损坏或不完整。"
            case .unreadable: detail = "无法读取选取的文件。"
            }
            return detail + (store.localPortrait.portrait == nil ? "" : " 上一张图片已保留。")
        }
        return store.localPortrait.portrait == nil ? "尚未选取图片" : "正在显示本机静态图片"
    }

    private var chooseButton: some View {
        Button(store.localPortrait.portrait == nil ? "载入本机外观" : "替换图片") {
            if let id = store.beginLocalPortraitSelection() { pickerSelection = PickerSelection(id: id) }
        }
        .accessibilityIdentifier("localPortrait.choose")
    }

    @ViewBuilder
    private var clearButton: some View {
        if store.localPortrait.portrait != nil || store.localPortrait.isLoading {
            Button("清除图片", action: store.clearLocalPortrait)
                .accessibilityIdentifier("localPortrait.clear")
        }
    }
}

@MainActor
private struct LocalDocumentPicker: UIViewControllerRepresentable {
    let onSelection: (URL?) -> Void

    func makeUIViewController(context: Context) -> UIDocumentPickerViewController {
        let picker = UIDocumentPickerViewController(forOpeningContentTypes: [.png, .jpeg], asCopy: false)
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ picker: UIDocumentPickerViewController, context: Context) {}
    func makeCoordinator() -> Coordinator { Coordinator(onSelection: onSelection) }

    @MainActor
    final class Coordinator: NSObject, UIDocumentPickerDelegate {
        let onSelection: (URL?) -> Void

        init(onSelection: @escaping (URL?) -> Void) {
            self.onSelection = onSelection
        }

        func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
            onSelection(urls.first)
        }

        func documentPickerWasCancelled(_ controller: UIDocumentPickerViewController) {
            onSelection(nil)
        }
    }
}
