// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "Liuqin120HzProbe",
    platforms: [.macOS(.v13)],
    products: [
        .executable(name: "Liuqin120HzProbe", targets: ["Liuqin120HzProbe"]),
    ],
    targets: [
        .executableTarget(name: "Liuqin120HzProbe"),
    ]
)
