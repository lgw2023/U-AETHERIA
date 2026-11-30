// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "AetheriaPreview",
    platforms: [.iOS(.v17), .macOS(.v13)],
    products: [
        .library(name: "AetheriaPreview", targets: ["AetheriaPreview"]),
        .executable(name: "CoreSessionProbe", targets: ["CoreSessionProbe"])
    ],
    targets: [
        .target(name: "AetheriaPreview"),
        .executableTarget(name: "CoreSessionProbe", dependencies: ["AetheriaPreview"],
                          path: "Executables/CoreSessionProbe"),
        .testTarget(name: "AetheriaPreviewTests", dependencies: ["AetheriaPreview"],
                    resources: [.copy("Fixtures")])
    ]
)
