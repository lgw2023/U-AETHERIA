// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "AetheriaPreview",
    platforms: [.iOS(.v17), .macOS(.v13)],
    products: [
        .library(name: "AetheriaPreview", targets: ["AetheriaPreview"]),
        .executable(name: "CoreSessionProbe", targets: ["CoreSessionProbe"]),
        .executable(name: "CoreHistoryProbe", targets: ["CoreHistoryProbe"])
    ],
    targets: [
        .target(name: "AetheriaPreview"),
        .executableTarget(name: "CoreSessionProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreSessionProbe"),
        .executableTarget(name: "CoreHistoryProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreHistoryProbe"),
        .testTarget(name: "AetheriaPreviewTests", dependencies: ["AetheriaPreview"],
                    resources: [.copy("Fixtures")])
    ]
)
