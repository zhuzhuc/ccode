// Render the production SwiftUI scene without launching or restarting a server.
// xcrun swiftc -parse-as-library mac/CCode/ServerProcess.swift \
//   mac/CCode/StartupView.swift scripts/render_startup.swift -o build/render-startup
// build/render-startup [output-directory]
import SwiftUI
import AppKit

@main
struct StartupRenderer {
    @MainActor static func main() throws {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        let directory = URL(fileURLWithPath: CommandLine.arguments.dropFirst().first ?? "build/startup-preview")
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let url = URL(string: "http://127.0.0.1:8765")!
        let cases: [(String, ServerPhase, Bool, String?)] = [
            ("loading-dark", .startingServer, true, nil),
            ("loading-light", .running(url), false, nil),
            ("failure", .failed("本地服务暂时无法连接。请重试，或复制诊断信息以检查启动原因。"), true, nil),
            ("page-failure", .running(url), false, "工作区页面加载超时，可以重新载入页面。")
        ]
        for (name, phase, dark, pageFailure) in cases {
            let view = StartupScreen(phase: phase, logs: ["环境检查完成"], dark: dark,
                                     pageFailure: pageFailure, staticPreview: true)
                .frame(width: 1180, height: 720)
            let renderer = ImageRenderer(content: view)
            renderer.scale = 1
            guard let image = renderer.nsImage, let tiff = image.tiffRepresentation,
                  let bitmap = NSBitmapImageRep(data: tiff), let data = bitmap.representation(using: .png, properties: [:]) else {
                throw NSError(domain: "StartupRenderer", code: 1, userInfo: [NSLocalizedDescriptionKey: "Unable to render \(name)"])
            }
            try data.write(to: directory.appendingPathComponent(name + ".png"))
            print("Rendered \(name)")
        }
    }
}
