// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "ClevertreeRoom",
    platforms: [
        .iOS(.v15),
        .macOS(.v13),
    ],
    products: [
        .library(
            name: "ClevertreeRoom",
            targets: ["ClevertreeRoom"]
        ),
    ],
    dependencies: [
        .package(url: "https://github.com/amosavian/AMSMB2.git", from: "4.4.1"),
    ],
    targets: [
        .target(
            name: "ClevertreeRoom",
            dependencies: [
                .product(name: "AMSMB2", package: "AMSMB2"),
            ],
            path: "Sources/ClevertreeRoom",
            resources: [
                .copy("Resources/clevertree-room"),
            ]
        ),
        .testTarget(
            name: "ClevertreeRoomTests",
            dependencies: ["ClevertreeRoom"],
            path: "Tests/ClevertreeRoomTests"
        ),
    ]
)
