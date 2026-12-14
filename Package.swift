// swift-tools-version: 5.9
// ВНИМАНИЕ: этот Package.swift — инструмент локальной/CI-верификации ядра (VisionCore)
// на Linux/macOS через `swift build && swift test`. Сборка самого приложения для iOS
// идёт через XcodeGen (project.yml) — Xcode этот файл не использует.
// На iOS-сборке системная цель CSQLite не участвует (там используется штатный модуль SQLite3).
import PackageDescription

let package = Package(
    name: "VisionCore",
    targets: [
        .systemLibrary(
            name: "CSQLite",
            path: "Sources/CSQLite"
        ),
        .target(
            name: "VisionCore",
            dependencies: ["CSQLite"],
            path: "Sources/VisionCore"
        ),
        .testTarget(
            name: "VisionCoreTests",
            dependencies: ["VisionCore"],
            path: "Tests/VisionCoreTests"
        ),
        .target(
            name: "VisionDevEngine",
            dependencies: ["VisionCore"],
            path: "Sources/VisionDevEngine"
        ),
        .testTarget(
            name: "VisionDevEngineTests",
            dependencies: ["VisionDevEngine"],
            path: "Tests/VisionDevEngineTests"
        ),
        .target(
            name: "VisionCreators",
            dependencies: ["VisionCore", "VisionDevEngine"],
            path: "Sources/VisionCreators"
        ),
        .testTarget(
            name: "VisionCreatorsTests",
            dependencies: ["VisionCreators"],
            path: "Tests/VisionCreatorsTests"
        ),
        .target(
            name: "VisionPlatform",
            dependencies: ["VisionCore", "VisionDevEngine", "VisionCreators"],
            path: "Sources/VisionPlatform"
        ),
        .testTarget(
            name: "VisionPlatformTests",
            dependencies: ["VisionPlatform"],
            path: "Tests/VisionPlatformTests"
        ),
        .executableTarget(
            name: "StreamSmoke",
            dependencies: ["VisionCore"],
            path: "Scripts/StreamSmoke"
        ),
    ]
)
