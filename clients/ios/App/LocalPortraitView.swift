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
                Text("从系统照片选取一张 PNG 或 JPEG。保存后的图片只用于这台设备的外观预览。角色绑定、Mac 同步和对话各自独立。")
                    .font(.caption)
                    .foregroundStyle(.secondary)

                ViewThatFits(in: .horizontal) {
                    HStack { chooseButton; saveButton; clearButton; retryRestoreButton }
                    VStack(alignment: .leading) { chooseButton; saveButton; clearButton; retryRestoreButton }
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
        switch store.portraitOperation {
        case .saving: return "正在保存本机外观…"
        case .clearing: return "正在清除本机图片…"
        case .saveFailed(let failure):
            let message: String
            switch failure {
            case .protectedDataUnavailable: message = "受保护的数据暂不可用，解锁后可重试保存。"
            case .tooLarge: message = "展示图片超过 16 MiB 或 2048 像素长边限制。"
            default: message = "无法保存本机外观，请重试。"
            }
            return message + (store.savedPortrait == .saved ? " 此前保存的外观已保留。" : "")
        case .clearFailed(let failure): return store.clearPortraitFailureMessage(failure)
        case .idle: break
        }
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
        if store.localPortrait.portrait != nil {
            switch store.portraitOrigin {
            case .saved: return "已保存到本机，下次启动自动恢复。"
            case .restored: return "已从本机恢复外观。"
            case .temporary:
                switch store.savedPortrait {
                case .saved: return "当前为临时预览，下次启动仍恢复此前保存的图片。"
                case .failed: return "当前为临时预览。此前保存的外观暂时无法确认。"
                default: return "当前为临时预览。"
                }
            }
        }
        switch store.savedPortrait {
        case .pending, .restoring: return "正在检查已保存的外观…"
        case .failed(.protectedDataUnavailable): return "受保护的数据暂不可用，解锁后可恢复外观。"
        case .failed(.invalid), .failed(.tooLarge): return "已保存的外观损坏或不符合图片限制。"
        case .failed: return "无法读取已保存的外观，请重试。"
        default: return "尚未选取图片"
        }
    }

    private var chooseButton: some View {
        Button(store.localPortrait.portrait == nil ? "载入本机外观" : "替换图片") {
            if let id = store.beginLocalPortraitSelection() { pickerSelection = PickerSelection(id: id) }
        }
        .disabled(!store.canChoosePortrait)
        .accessibilityIdentifier("localPortrait.choose")
    }

    @ViewBuilder
    private var saveButton: some View {
        if store.localPortrait.portrait != nil, store.portraitOrigin == .temporary {
            Button("保存为本机外观", action: store.saveLocalPortrait)
                .disabled(!store.canSavePortrait)
                .accessibilityIdentifier("localPortrait.save")
        }
    }

    @ViewBuilder
    private var retryRestoreButton: some View {
        if case .failed = store.savedPortrait, store.localPortrait.portrait == nil, store.portraitOperation == .idle {
            Button("重试恢复", action: store.retryLocalPortraitRestore)
                .accessibilityIdentifier("localPortrait.retryRestore")
        }
    }

    @ViewBuilder
    private var clearButton: some View {
        if store.canClearPortrait {
            if case .clearFailed = store.portraitOperation {
                Button("重试清除", action: store.clearLocalPortrait)
                    .accessibilityIdentifier("localPortrait.retryClear")
            } else {
                Button("清除图片", action: store.clearLocalPortrait)
                    .accessibilityIdentifier("localPortrait.clear")
            }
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
