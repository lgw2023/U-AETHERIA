import AetheriaPreview
import PhotosUI
import SwiftUI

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
                Text("从系统照片中选取一张 PNG 或 JPEG，仅在本次运行中显示。角色绑定、Mac 同步和真实对话均与此预览独立。")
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
            LocalPhotoPicker { provider in
                guard pickerSelection?.id == selection.id else { return }
                pickerSelection = nil
                if let provider { store.readLocalPortrait(provider, selection: selection.id) }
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
            case .unreadable: detail = "无法读取选取的照片。"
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
private struct LocalPhotoPicker: UIViewControllerRepresentable {
    let onSelection: (NSItemProvider?) -> Void

    func makeUIViewController(context: Context) -> PHPickerViewController {
        var configuration = PHPickerConfiguration()
        configuration.filter = .all(of: [.images, .not(.livePhotos)])
        configuration.selectionLimit = 1
        configuration.preferredAssetRepresentationMode = .current
        let picker = PHPickerViewController(configuration: configuration)
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ picker: PHPickerViewController, context: Context) {}
    func makeCoordinator() -> Coordinator { Coordinator(onSelection: onSelection) }

    @MainActor
    final class Coordinator: NSObject, PHPickerViewControllerDelegate {
        let onSelection: (NSItemProvider?) -> Void

        init(onSelection: @escaping (NSItemProvider?) -> Void) {
            self.onSelection = onSelection
        }

        func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
            onSelection(results.first?.itemProvider)
        }
    }
}
