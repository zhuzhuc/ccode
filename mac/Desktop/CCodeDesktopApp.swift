import AppKit
import QuickLook
import SwiftUI

@main
struct CCodeDesktopApp: App {
    @Environment(\.openWindow) private var openWindow
    @State private var preview: URL?

    var body: some Scene {
        Window("ccode 桌面控制中心", id: "desktop") {
            DesktopControlView()
                .quickLookPreview($preview)
                .task {
                    guard CommandLine.arguments.contains("--check-startup-window") else { return }
                    for _ in 0..<100 {
                        if NSApp.windows.contains(where: { window in
                            window.isVisible && window.styleMask.contains(.titled) &&
                                window.contentLayoutRect.width >= 670 && window.contentLayoutRect.height >= 400
                        }) {
                            print("PASS ccode desktop app launched its main window")
                            NSApp.terminate(nil)
                            return
                        }
                        try? await Task.sleep(for: .milliseconds(100))
                    }
                    fputs("FAIL ccode desktop window did not appear\n", stderr)
                    for window in NSApp.windows {
                        fputs("\(window.title) visible=\(window.isVisible) layout=\(window.contentLayoutRect)\n", stderr)
                    }
                    exit(1)
                }
        }
        .defaultSize(width: 780, height: 500)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("快速预览文件…") { choosePreviewFile() }
                    .keyboardShortcut("o")
            }
        }

        MenuBarExtra("ccode 桌面", systemImage: "switch.2") {
            Button("显示桌面控制中心") {
                openWindow(id: "desktop")
                NSApp.activate()
            }
            Button("退出 ccode 桌面") { NSApp.terminate(nil) }
        }
    }

    private func choosePreviewFile() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.prompt = "预览"
        panel.begin { reply in
            if reply == .OK { preview = panel.url }
        }
    }
}
