import Foundation
import SwiftUI
import UIKit

@main
@MainActor
struct AetheriaPreviewApp: App {
    @StateObject private var store = PreviewStore()

    var body: some Scene {
        WindowGroup {
            previewRoot
                .environmentObject(store)
                .tint(.teal)
        }
    }

    @ViewBuilder
    private var previewRoot: some View {
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("--preview-ui-test-max-type") {
            // A process-local UI-test fixture. It does not change Simulator or
            // system accessibility settings, and is absent from Release builds.
            modeRoot
                .environment(\.dynamicTypeSize, .accessibility5)
        } else {
            modeRoot
        }
        #else
        modeRoot
        #endif
    }

    @ViewBuilder
    private var modeRoot: some View {
        #if DEBUG && targetEnvironment(simulator)
        if ProcessInfo.processInfo.arguments.contains("--preview-core-session") || ProcessInfo.processInfo.arguments.contains("--preview-core-persona") {
            CoreSessionRootView()
        } else {
            PreviewRootView()
        }
        #else
        PreviewRootView()
        #endif
    }
}

enum PreviewTab: Hashable {
    case companion, chat, memories, settings
}

@MainActor
private struct PreviewRootView: View {
    @EnvironmentObject private var store: PreviewStore
    @Environment(\.scenePhase) private var scenePhase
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
        .onChange(of: scenePhase, initial: true) { _, phase in
            store.setSceneActive(phase == .active)
            store.setLocalPortraitForeground(phase != .background)
        }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.protectedDataDidBecomeAvailableNotification)) { _ in
            store.retryProtectedPortraitRestore()
        }
    }
}
