// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "AetheriaPreview",
    platforms: [.iOS(.v17), .macOS(.v13)],
    products: [
        .library(name: "AetheriaPreview", targets: ["AetheriaPreview"])
    ],
    targets: [
        .target(name: "AetheriaPreview"),
        .testTarget(name: "AetheriaPreviewTests", dependencies: ["AetheriaPreview"],
                    resources: [.copy("Fixtures")])
    ]
)
