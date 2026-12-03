// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "AetheriaPreview",
    platforms: [.iOS(.v17), .macOS(.v13)],
    products: [
        .library(name: "AetheriaPreview", targets: ["AetheriaPreview"]),
        .executable(name: "CoreSessionProbe", targets: ["CoreSessionProbe"]),
        .executable(name: "CoreHistoryProbe", targets: ["CoreHistoryProbe"]),
        .executable(name: "CoreHistorySearchProbe", targets: ["CoreHistorySearchProbe"]),
        .executable(name: "CoreConversationsProbe", targets: ["CoreConversationsProbe"]),
        .executable(name: "CoreManagementProbe", targets: ["CoreManagementProbe"]),
        .executable(name: "CoreMemoryProbe", targets: ["CoreMemoryProbe"]),
        .executable(name: "CorePersonaProbe", targets: ["CorePersonaProbe"]),
        .executable(name: "CoreRolesProbe", targets: ["CoreRolesProbe"]),
        .executable(name: "CoreContextResetProbe", targets: ["CoreContextResetProbe"])
    ],
    targets: [
        .target(name: "AetheriaPreview"),
        .executableTarget(name: "CoreSessionProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreSessionProbe"),
        .executableTarget(name: "CoreHistoryProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreHistoryProbe"),
        .executableTarget(name: "CoreHistorySearchProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreHistorySearchProbe"),
        .executableTarget(name: "CoreConversationsProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreConversationsProbe"),
        .executableTarget(name: "CoreManagementProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreManagementProbe"),
        .executableTarget(name: "CoreMemoryProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreMemoryProbe"),
        .executableTarget(name: "CorePersonaProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CorePersonaProbe"),
        .executableTarget(name: "CoreRolesProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreRolesProbe"),
        .executableTarget(name: "CoreContextResetProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreContextResetProbe"),
        .testTarget(name: "AetheriaPreviewTests", dependencies: ["AetheriaPreview"],
                    resources: [.copy("Fixtures")])
    ]
)
