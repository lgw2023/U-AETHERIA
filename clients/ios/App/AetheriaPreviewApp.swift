import SwiftUI

@main
@MainActor
struct AetheriaPreviewApp: App {
    @StateObject private var store = PreviewStore()

    var body: some Scene {
        WindowGroup {
            PreviewRootView()
                .environmentObject(store)
                .tint(.teal)
        }
    }
}

enum PreviewTab: Hashable {
    case companion, chat, memories, settings
}

@MainActor
private struct PreviewRootView: View {
    @State private var selectedTab: PreviewTab = .companion

    var body: some View {
        TabView(selection: $selectedTab) {
            NavigationStack {
                CompanionView(selectedTab: $selectedTab)
            }
            .tabItem {
                Label("陪伴", systemImage: "sparkles")
                    .accessibilityIdentifier("tab.companion")
            }
            .tag(PreviewTab.companion)

            NavigationStack {
                ChatView()
            }
            .tabItem {
                Label("对话", systemImage: "bubble.left.and.bubble.right")
                    .accessibilityIdentifier("tab.chat")
            }
            .tag(PreviewTab.chat)

            NavigationStack {
                MemoriesView()
            }
            .tabItem {
                Label("记忆", systemImage: "book.closed")
                    .accessibilityIdentifier("tab.memories")
            }
            .tag(PreviewTab.memories)

            NavigationStack {
                SettingsView()
            }
            .tabItem {
                Label("设置", systemImage: "slider.horizontal.3")
                    .accessibilityIdentifier("tab.settings")
            }
            .tag(PreviewTab.settings)
        }
    }
}
