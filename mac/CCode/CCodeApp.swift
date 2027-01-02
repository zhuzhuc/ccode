// CCodeApp.swift — app entry, unified frameless desktop chrome, native menus,
// and macOS system integration (1:1 visual & feature parity with Windows).

import SwiftUI
import AppKit
import Carbon
import QuickLook
import ServiceManagement
import UserNotifications

private let closeToTrayPreference = "ccode_close_to_tray"
private let closeChoicePreference = "ccode_close_choice"

@MainActor
private func requestWindowClose(_ window: NSWindow) {
    guard window.attachedSheet == nil else { return }
    let defaults = UserDefaults.standard
    switch defaults.string(forKey: closeChoicePreference) {
    case "minimize": window.miniaturize(nil)
    case "exit": NSApp.terminate(nil)
    default:
        let alert = NSAlert()
        alert.messageText = "要最小化还是退出 Ccode？"
        alert.informativeText = "最小化到 Dock 后任务会继续运行。直接退出将中断正在执行的任务。"
        alert.addButton(withTitle: "最小化")
        alert.addButton(withTitle: "直接退出")
        alert.addButton(withTitle: "取消").keyEquivalent = "\u{1b}"
        alert.showsSuppressionButton = true
        alert.suppressionButton?.title = "记住本次选择（可在设置 → 桌面中修改）"
        alert.beginSheetModal(for: window) { response in
            guard response == .alertFirstButtonReturn || response == .alertSecondButtonReturn else { return }
            let minimize = response == .alertFirstButtonReturn
            if alert.suppressionButton?.state == .on {
                defaults.set(minimize ? "minimize" : "exit", forKey: closeChoicePreference)
            }
            if minimize { window.miniaturize(nil) } else { NSApp.terminate(nil) }
        }
    }
}

@main
struct CCodeApp: App {
    @NSApplicationDelegateAdaptor(DesktopServices.self) private var desktopServices
    @StateObject private var server = ServerProcess()
    @State private var previewFile: URL?
    @State private var capturingRegion = false
    @State private var clearingRenderCache = false
    @AppStorage("ccode_show_menu_bar") private var showMenuBar = true
    @AppStorage("ccode_theme_v4") private var storedTheme: String = "system"
    @Environment(\.openWindow) private var openWindow

    var body: some Scene {
        Window("ccode", id: "main") {
            ContentView()
                .ignoresSafeArea(.container, edges: .top)
                .environmentObject(server)
                .environmentObject(desktopServices)
                .quickLookPreview($previewFile)
                .frame(minWidth: 960, minHeight: 620)
                .onAppear {
                    let open = openWindow
                    desktopServices.showMainWindow = { open(id: "main") }
                    let srv = server
                    desktopServices.onEmergencyStop = {
                        Task { @MainActor in
                            let baseURL: URL?
                            if case .running(let url) = srv.phase {
                                var comps = URLComponents(url: url, resolvingAgainstBaseURL: false)
                                comps?.path = ""
                                comps?.query = nil
                                comps?.fragment = nil
                                baseURL = comps?.url
                            } else {
                                baseURL = nil
                            }
                            ComputerHudPanelController.shared.triggerGlobalEmergencyStop(
                                serverOrigin: baseURL,
                                authToken: WebViewHub.shared.authToken,
                                reason: "macOS 系统级全局紧急停止热键 (⌃⌥⇧Esc) 触发"
                            )
                        }
                    }
                    wireNativeBridge(open: open)
                    if let url = Bundle.main.url(forResource: "AppIcon", withExtension: "icns"),
                       let icon = NSImage(contentsOf: url) { NSApp.applicationIconImage = icon }
                    if CommandLine.arguments.contains("--check-startup-window") {
                        Task { @MainActor in
                            for _ in 0..<100 {
                                if NSApp.windows.contains(where: { $0.isVisible && $0.isMainWindow }) {
                                    print("Startup window ready")
                                    NSApp.terminate(nil)
                                    return
                                }
                                try? await Task.sleep(nanoseconds: 100_000_000)
                            }
                            NSApp.terminate(nil)
                        }
                    } else {
                        server.start()
                    }
                }
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 1360, height: 880)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("新建对话") { WebViewHub.shared.evaluate(PageJS.newThread) }
                    .keyboardShortcut("n")
            }
            CommandGroup(replacing: .textEditing) {
                Button("剪切") { NSApp.sendAction(#selector(NSText.cut(_:)), to: nil, from: nil) }
                    .keyboardShortcut("x")
                Button("复制") { NSApp.sendAction(#selector(NSText.copy(_:)), to: nil, from: nil) }
                    .keyboardShortcut("c")
                Button("粘贴") { NSApp.sendAction(#selector(NSText.paste(_:)), to: nil, from: nil) }
                    .keyboardShortcut("v")
                Button("全选") { NSApp.sendAction(#selector(NSText.selectAll(_:)), to: nil, from: nil) }
                    .keyboardShortcut("a")
            }
            CommandGroup(after: .toolbar) {
                Button("重新加载页面") { WebViewHub.shared.reload() }
                    .keyboardShortcut("r")
                Button("清理页面缓存并重新载入…") { clearRenderCache() }
                    .disabled(clearingRenderCache)
                Button("切换会话侧栏") { WebViewHub.shared.evaluate(PageJS.toggleSidebar) }
                    .keyboardShortcut("s", modifiers: [.command, .control])
                Button("切换右侧产物与工具栏") { WebViewHub.shared.evaluate(PageJS.togglePanel) }
                    .keyboardShortcut("\\", modifiers: [.command])
                Button("切换 Chat / Trajectory 视图") { WebViewHub.shared.evaluate(PageJS.toggleTrajectory) }
                    .keyboardShortcut("t", modifiers: [.command, .shift])
                Button("切换内嵌终端") { WebViewHub.shared.evaluate(PageJS.toggleTerminal) }
                    .keyboardShortcut("j", modifiers: [.command])
                Button("macOS 操控中心") { WebViewHub.shared.evaluate("window.ccodeWinControl?.open()") }
                    .keyboardShortcut("d", modifiers: [.command, .shift])
                Button("原生桌面控制窗口…") { openWindow(id: "desktop") }
                Button("键盘快捷键指南") { WebViewHub.shared.evaluate(PageJS.openShortcuts) }
                    .keyboardShortcut("/", modifiers: [.command])
                Divider()
                Button("放大页面") { WebViewHub.shared.changeZoom(by: 0.1) }
                    .keyboardShortcut("=")
                Button("缩小页面") { WebViewHub.shared.changeZoom(by: -0.1) }
                    .keyboardShortcut("-")
                Button("恢复默认缩放") { WebViewHub.shared.resetZoom() }
                    .keyboardShortcut("0")
                Divider()
                Button("设置扫描目标") { WebViewHub.shared.evaluate(PageJS.focusTarget) }
                    .keyboardShortcut("l")
                Button("打开设置…") { openNativeSettings() }
                    .keyboardShortcut(",")
            }
            CommandMenu("语言") {
                Button("中文") { WebViewHub.shared.evaluate(PageJS.setLang("zh")) }
                Button("English") { WebViewHub.shared.evaluate(PageJS.setLang("en")) }
            }
            CommandMenu("主题") {
                Button("跟随系统") {
                    storedTheme = "system"
                    WebViewHub.shared.evaluate(PageJS.setTheme("system"))
                    WebViewHub.shared.pushNativeState()
                }
                Button("☀ 浅色") {
                    storedTheme = "light"
                    WebViewHub.shared.evaluate(PageJS.setTheme("light"))
                    WebViewHub.shared.pushNativeState()
                }
                Button("☾ 深色") {
                    storedTheme = "dark"
                    WebViewHub.shared.evaluate(PageJS.setTheme("dark"))
                    WebViewHub.shared.pushNativeState()
                }
            }
            CommandMenu("扩展") {
                Button("任务工作台") { WebViewHub.shared.evaluate("document.getElementById('openTaskStudio')?.click()") }
                    .keyboardShortcut("w", modifiers: [.command, .shift])
                Button("插件中心") { WebViewHub.shared.evaluate("window.CCodeWorkspace?.show('plugins')") }
                    .keyboardShortcut("p", modifiers: [.command, .shift])
                Button("Skills") { WebViewHub.shared.evaluate("window.CCodeWorkspace?.show('skills')") }
                    .keyboardShortcut("s", modifiers: [.command, .shift])
            }
            CommandMenu("项目") {
                Button("打开项目文件夹…") { chooseProjectFolder() }
                    .keyboardShortcut("o")
                Button("在 Finder 中显示当前项目") { WebViewHub.shared.revealProject() }
                Button("快速预览文件…") { choosePreviewFile() }
                    .keyboardShortcut("o", modifiers: [.command, .option])
                Divider()
                Button("截取屏幕区域到剪贴板…") { captureRegion() }
                    .disabled(capturingRegion)
                Button("截取主屏幕并附加") { captureDisplay() }
                    .keyboardShortcut("x", modifiers: [.command, .shift])
                    .disabled(capturingRegion)
            }
            CommandMenu("会话") {
                Button("在当前对话中查找") { WebViewHub.shared.evaluate("window.CcodeLongform?.toggleSearch(true)") }
                    .keyboardShortcut("f", modifiers: [.command, .shift])
                Button("导出对话为 Markdown") { WebViewHub.shared.evaluate("window.CcodeLongform?.exportMarkdown()") }
                    .keyboardShortcut("e", modifiers: [.command, .shift])
                Divider()
                Button("清除对话") { WebViewHub.shared.evaluate(PageJS.clearChat) }
            }
        }

        Settings {
            SettingsView()
                .environmentObject(server)
                .environmentObject(desktopServices)
        }

        Window("桌面控制中心", id: "desktop") {
            DesktopControlView(workspace: .init(
                revealProject: { WebViewHub.shared.revealProject() },
                openDataDirectory: { NSWorkspace.shared.open(server.appSupportDir) },
                insertDraft: { try await WebViewHub.shared.insertDesktopDraft($0) },
                service: AnyView(DesktopServiceStatus(server: server))
            ))
        }
        .defaultSize(width: 760, height: 500)

        MenuBarExtra("ccode", systemImage: "chevron.left.forwardslash.chevron.right", isInserted: $showMenuBar) {
            Button("显示 ccode") {
                desktopServices.presentMainWindow()
            }
            Button("隐藏 ccode") { NSApp.hide(nil) }
            Button("macOS 操控中心") {
                desktopServices.presentMainWindow()
                WebViewHub.shared.evaluate("window.ccodeWinControl?.open()")
            }
            Button("原生桌面控制窗口…") { openWindow(id: "desktop"); NSApp.activate() }
            Button("打开设置…") { openNativeSettings() }
            Button("打开本地数据目录") { NSWorkspace.shared.open(server.appSupportDir) }
            Divider()
            Button("退出 ccode") { NSApp.terminate(nil) }
        }
    }

    @MainActor
    private func wireNativeBridge(open: OpenWindowAction) {
        let srv = server
        let services = desktopServices
        WebViewHub.shared.nativeBridge = NativeShellBridge(
            getState: {
                let status = SMAppService.mainApp.status
                let autostart = (status == .enabled || status == .requiresApproval)
                let menuBar = UserDefaults.standard.object(forKey: "ccode_show_menu_bar") as? Bool ?? true
                let followSys = ((UserDefaults.standard.string(forKey: "ccode_theme_v4") ?? "system") == "system")
                return [
                    "closeToTray": UserDefaults.standard.bool(forKey: closeToTrayPreference),
                    "showMenuBar": menuBar,
                    "hotKeyEnabled": services.hotKeyEnabled,
                    "autostart": autostart,
                    "followSystemTheme": followSys,
                    "maximized": WebViewHub.shared.webView?.window?.isZoomed ?? false
                ]
            },
            openDataDir: {
                NSWorkspace.shared.open(srv.appSupportDir)
            },
            showServiceStatus: {
                let alert = NSAlert()
                alert.messageText = "ccode 本地服务状态"
                let urlLine: String
                if case .running(let url) = srv.phase, let host = url.host, let port = url.port {
                    urlLine = "http://\(host):\(port)/?client=macos"
                } else {
                    urlLine = "未就绪"
                }
                let tail = srv.logs.suffix(12).joined(separator: "\n")
                alert.informativeText = """
                \(HostInfo.appVersionLine) · \(HostInfo.osVersion)

                服务状态：\(srv.statusShort)
                服务地址：\(urlLine)
                数据目录：\(srv.appSupportDir.path)

                最近日志：
                \(tail.isEmpty ? "（无日志）" : tail)
                """
                alert.addButton(withTitle: "好")
                if let win = NSApp.keyWindow { alert.beginSheetModal(for: win) }
                else { alert.runModal() }
            },
            restartServer: {
                srv.retry()
            },
            clearRenderCache: {
                clearRenderCache()
            },
            toggleCloseToTray: {
                let defaults = UserDefaults.standard
                defaults.set(!defaults.bool(forKey: closeToTrayPreference), forKey: closeToTrayPreference)
                WebViewHub.shared.pushNativeState()
            },
            notifyBackground: { title, body in
                services.notifyBackground(title: title, body: body)
            },
            toggleMenuBar: {
                let current = UserDefaults.standard.object(forKey: "ccode_show_menu_bar") as? Bool ?? true
                UserDefaults.standard.set(!current, forKey: "ccode_show_menu_bar")
                WebViewHub.shared.pushNativeState()
            },
            toggleHotKey: {
                services.setHotKeyEnabled(!services.hotKeyEnabled)
                WebViewHub.shared.pushNativeState()
            },
            toggleFollowSystemTheme: {
                let current = UserDefaults.standard.string(forKey: "ccode_theme_v4") ?? "system"
                let next = (current == "system") ? (WebViewHub.shared.isDark ? "dark" : "light") : "system"
                UserDefaults.standard.set(next, forKey: "ccode_theme_v4")
                WebViewHub.shared.evaluate(PageJS.setTheme(next))
                WebViewHub.shared.pushNativeState()
            },
            toggleAutostart: {
                let status = SMAppService.mainApp.status
                let enabled = (status == .enabled || status == .requiresApproval)
                do {
                    if enabled { try SMAppService.mainApp.unregister() }
                    else { try SMAppService.mainApp.register() }
                    if SMAppService.mainApp.status == .requiresApproval {
                        SMAppService.openSystemSettingsLoginItems()
                    }
                } catch {
                    NSAlert(error: error).runModal()
                }
                WebViewHub.shared.pushNativeState()
            },
            openNativeSettings: {
                openNativeSettings()
            },
            openNativeDesktopControl: {
                open(id: "desktop")
                NSApp.activate()
            },
            updateComputerHud: { payload in
                let baseURL: URL?
                if case .running(let url) = srv.phase {
                    var comps = URLComponents(url: url, resolvingAgainstBaseURL: false)
                    comps?.path = ""
                    comps?.query = nil
                    comps?.fragment = nil
                    baseURL = comps?.url
                } else {
                    baseURL = nil
                }
                Task { @MainActor in
                    ComputerHudPanelController.shared.update(
                        payload: payload,
                        serverOrigin: baseURL,
                        authToken: WebViewHub.shared.authToken
                    )
                }
            },
            updateClusterCursors: { cursors in
                Task { @MainActor in
                    ComputerHudPanelController.shared.updateClusterCursors(cursors)
                }
            }
        )
    }

    @MainActor
    private func clearRenderCache() {
        guard !clearingRenderCache else { return }
        let alert = NSAlert()
        alert.messageText = "清理页面缓存并重新载入？"
        alert.informativeText = "工作区会重新载入，未发送的输入可能丢失。"
        alert.addButton(withTitle: "清理并重新载入")
        alert.addButton(withTitle: "取消")
        clearingRenderCache = true
        let apply: (NSApplication.ModalResponse) -> Void = { response in
            guard response == .alertFirstButtonReturn else {
                clearingRenderCache = false
                return
            }
            Task { @MainActor in
                await WebViewHub.clearRenderingCache()
                if case .running(let url) = server.phase { WebViewHub.shared.load(url) }
                clearingRenderCache = false
            }
        }
        if let window = NSApp.keyWindow { alert.beginSheetModal(for: window, completionHandler: apply) }
        else { apply(alert.runModal()) }
    }

    @MainActor
    private func chooseProjectFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        if panel.runModal() == .OK, let folder = panel.url {
            desktopServices.presentMainWindow()
            WebViewHub.shared.previewProjectFolder(folder)
        }
    }

    @MainActor
    private func choosePreviewFile() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.allowsMultipleSelection = false
        panel.prompt = "预览"
        panel.begin { response in
            if response == .OK { previewFile = panel.url }
        }
    }

    @MainActor
    private func captureRegion() {
        captureScreen(arguments: ["-i", "-s", "-c"]) { _ in }
    }

    @MainActor
    private func captureDisplay() {
        guard WebViewHub.shared.canAttachScreenshot else {
            let alert = NSAlert()
            alert.messageText = "请先打开本地工作区。"
            alert.runModal()
            return
        }
        let screenshot = FileManager.default.temporaryDirectory
            .appendingPathComponent("screenshot-\(UUID().uuidString.prefix(8)).png")
        captureScreen(arguments: ["-x", "-m", "-t", "png", screenshot.path]) { success in
            if success && WebViewHub.shared.attachScreenshot(screenshot) { return }
            try? FileManager.default.removeItem(at: screenshot)
            let alert = NSAlert()
            alert.messageText = success ? "本地工作区已关闭。" : "截屏失败，请检查系统的屏幕录制权限。"
            alert.runModal()
        }
    }

    @MainActor
    private func captureScreen(arguments: [String], completion: @escaping @MainActor (Bool) -> Void) {
        guard !capturingRegion else { return }
        let capture = Process()
        capture.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        capture.arguments = arguments
        capturingRegion = true
        capture.terminationHandler = { process in
            let succeeded = process.terminationStatus == 0
            Task { @MainActor in
                capturingRegion = false
                completion(succeeded)
            }
        }
        do {
            try capture.run()
        } catch {
            capturingRegion = false
            NSAlert(error: error).runModal()
        }
    }

}

@MainActor
final class DesktopServices: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate, ObservableObject {
    var showMainWindow: (() -> Void)?
    var onEmergencyStop: (() -> Void)?
    weak var backgroundWindow: NSWindow?
    @Published private(set) var hotKeyEnabled = false
    @Published private(set) var hotKeyError: String?
    private var hotKey: EventHotKeyRef?
    private var emergencyStopHotKey: EventHotKeyRef?
    private var hotKeyHandler: EventHandlerRef?
    private let hotKeyPreference = "ccode_global_hotkey"
    private static let hotKeyID = EventHotKeyID(signature: 0x43434F44, id: 1)
    private static let emergencyStopHotKeyID = EventHotKeyID(signature: 0x43434F44, id: 2)

    private var themeObserver: NSObjectProtocol?

    func applicationWillFinishLaunching(_ notification: Notification) {
        UNUserNotificationCenter.current().delegate = self
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.servicesProvider = self
        installEmergencyStopHotKey()
        if UserDefaults.standard.bool(forKey: hotKeyPreference) { setHotKeyEnabled(true) }
        themeObserver = DistributedNotificationCenter.default().addObserver(
            forName: NSNotification.Name("AppleInterfaceThemeChangedNotification"),
            object: nil,
            queue: .main
        ) { _ in
            if UserDefaults.standard.string(forKey: "ccode_theme_v4") == "system" {
                WebViewHub.shared.evaluate(PageJS.setTheme("system"))
            }
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let themeObserver {
            DistributedNotificationCenter.default().removeObserver(themeObserver)
            self.themeObserver = nil
        }
        removeAllHotKeys()
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        guard !urls.isEmpty else { return }
        presentMainWindow()
        var uploadBatch: [URL] = []
        for url in urls {
            var isDir: ObjCBool = false
            guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isDir) else { continue }
            if isDir.boolValue {
                WebViewHub.shared.previewProjectFolder(url)
            } else {
                WebViewHub.shared.previewProjectFolder(url.deletingLastPathComponent())
                uploadBatch.append(url)
            }
        }
        if !uploadBatch.isEmpty {
            WebViewHub.shared.queueDroppedOrOpenedFiles(uploadBatch)
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        guard backgroundWindow != nil else { return true }
        presentMainWindow()
        return false
    }

    func presentMainWindow() {
        NSApp.activate()
        if NSApp.isHidden { NSApp.unhide(nil) }
        if let window = backgroundWindow {
            backgroundWindow = nil
            window.makeKeyAndOrderFront(nil)
        } else {
            showMainWindow?()
        }
    }

    func notifyBackground(title: String, body: String) {
        NSApp.requestUserAttention(.informationalRequest)
        Task {
            let center = UNUserNotificationCenter.current()
            let settings = await center.notificationSettings()
            guard settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional else { return }
            let content = UNMutableNotificationContent()
            content.title = title
            content.body = body
            let request = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
            try? await center.add(request)
        }
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
                                           didReceive response: UNNotificationResponse) async {
        guard response.actionIdentifier == UNNotificationDefaultActionIdentifier else { return }
        await presentMainWindow()
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
                                           willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        [.banner, .list]
    }

    private func ensureHotKeyEventHandlerInstalled() -> Bool {
        if hotKeyHandler != nil { return true }
        var pressed = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let target = GetApplicationEventTarget()
        let context = Unmanaged.passUnretained(self).toOpaque()
        let installed = InstallEventHandler(target, { _, event, context in
            guard let event, let context else { return OSStatus(eventNotHandledErr) }
            var pressedID = EventHotKeyID()
            let status = GetEventParameter(event, EventParamName(kEventParamDirectObject),
                EventParamType(typeEventHotKeyID), nil, MemoryLayout<EventHotKeyID>.size, nil, &pressedID)
            guard status == noErr, pressedID.signature == DesktopServices.hotKeyID.signature else {
                return OSStatus(eventNotHandledErr)
            }
            let services = Unmanaged<DesktopServices>.fromOpaque(context).takeUnretainedValue()
            if pressedID.id == DesktopServices.hotKeyID.id {
                DispatchQueue.main.async {
                    services.presentMainWindow()
                }
                return noErr
            }
            if pressedID.id == DesktopServices.emergencyStopHotKeyID.id {
                DispatchQueue.main.async {
                    services.onEmergencyStop?()
                }
                return noErr
            }
            return OSStatus(eventNotHandledErr)
        }, 1, &pressed, context, &hotKeyHandler)
        return installed == noErr
    }

    /// CU-06: Always-active global emergency stop hotkey (⌃⌥⇧Esc) usable even when ccode is unfocused.
    private func installEmergencyStopHotKey() {
        guard emergencyStopHotKey == nil, ensureHotKeyEventHandlerInstalled() else { return }
        let target = GetApplicationEventTarget()
        _ = RegisterEventHotKey(
            UInt32(kVK_Escape),
            UInt32(controlKey | optionKey | shiftKey),
            Self.emergencyStopHotKeyID,
            target,
            0,
            &emergencyStopHotKey
        )
    }

    func setHotKeyEnabled(_ enabled: Bool) {
        hotKeyError = nil
        guard enabled else {
            removeHotKey()
            UserDefaults.standard.removeObject(forKey: hotKeyPreference)
            return
        }
        guard hotKey == nil else { return }
        let target = GetApplicationEventTarget()
        if ensureHotKeyEventHandlerInstalled(),
           RegisterEventHotKey(UInt32(kVK_ANSI_C), UInt32(controlKey | optionKey), Self.hotKeyID,
                               target, 0, &hotKey) == noErr {
            hotKeyEnabled = true
            UserDefaults.standard.set(true, forKey: hotKeyPreference)
        } else {
            removeHotKey()
            hotKeyError = "无法注册 ⌃⌥C，可能已被其他应用占用。"
        }
    }

    private func removeHotKey() {
        if let hotKey { UnregisterEventHotKey(hotKey) }
        hotKey = nil
        hotKeyEnabled = false
        if emergencyStopHotKey == nil, let hotKeyHandler {
            RemoveEventHandler(hotKeyHandler)
            self.hotKeyHandler = nil
        }
    }

    private func removeAllHotKeys() {
        if let hotKey { UnregisterEventHotKey(hotKey) }
        if let emergencyStopHotKey { UnregisterEventHotKey(emergencyStopHotKey) }
        if let hotKeyHandler { RemoveEventHandler(hotKeyHandler) }
        hotKey = nil
        emergencyStopHotKey = nil
        hotKeyHandler = nil
        hotKeyEnabled = false
    }

    @objc(openProjectFolder:userData:error:)
    func openProjectFolder(_ pasteboard: NSPasteboard, userData: String?,
                           error: AutoreleasingUnsafeMutablePointer<NSString?>?) {
        let urls = pasteboard.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL]
        guard let urls, urls.count == 1, let folder = urls.first,
              (try? folder.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true else {
            error?.pointee = "请选择一个项目文件夹。"
            return
        }
        presentMainWindow()
        WebViewHub.shared.previewProjectFolder(folder)
    }
}

enum NativeSettingsSection: String {
    case appearance, desktop, account, service
    static let preference = "ccode_native_settings_section"
}

/// Opens the native Settings window (works across macOS 13+).
func openNativeSettings(section: NativeSettingsSection? = nil) {
    if let section { UserDefaults.standard.set(section.rawValue, forKey: NativeSettingsSection.preference) }
    let selector = Selector(("showSettingsWindow:"))
    if NSApp.responds(to: selector) {
        NSApp.sendAction(selector, to: nil, from: nil)
    } else {
        NSApp.sendAction(Selector(("showPreferencesWindow:")), to: nil, from: nil)
    }
}

// MARK: - Window Chrome & Appearance Sync

/// Background view that lets the user drag the window during startup.
final class DragBackgroundView: NSView {
    override var mouseDownCanMoveWindow: Bool { true }
}

struct WindowDragArea: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView { DragBackgroundView() }
    func updateNSView(_ nsView: NSView, context: Context) {}
}

/// Synchronizes NSWindow title, dark/light NSAppearance, and frameless titlebar
/// transparency with the unified web UI topbar (parity with Windows).
private struct WindowAppearanceSync: NSViewRepresentable {
    let followsSystem: Bool
    let isDark: Bool
    let threadTitle: String
    var onHide: ((NSWindow) -> Void)?

    func makeCoordinator() -> BackgroundWindowDelegate { BackgroundWindowDelegate() }

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        let coordinator = context.coordinator
        DispatchQueue.main.async {
            guard let window = nsView.window else { return }
            apply(to: window)
            coordinator.attach(to: window, onClose: requestWindowClose, onHide: onHide)
        }
    }

    static func dismantleNSView(_ nsView: NSView, coordinator: BackgroundWindowDelegate) {
        coordinator.detach()
    }

    private func apply(to window: NSWindow?) {
        guard let window else { return }
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = false
        let appearance = followsSystem ? nil : NSAppearance(named: isDark ? .darkAqua : .aqua)
        if window.appearance?.name != appearance?.name {
            window.appearance = appearance
        }
        let clean = threadTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        let nextTitle = (clean.isEmpty || clean.caseInsensitiveCompare("ccode") == .orderedSame)
            ? "ccode"
            : "\(clean) — ccode"
        if window.title != nextTitle {
            window.title = nextTitle
        }
    }
}

// MARK: - Status pill

struct StatusPill: View {
    @ObservedObject var server: ServerProcess

    private var running: Bool {
        if case .running = server.phase { return true }
        return false
    }
    private var failed: Bool {
        if case .failed = server.phase { return true }
        return false
    }
    private var dot: Color {
        running ? Color.green : (failed ? Color.red : Color.orange)
    }

    var body: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(dot)
                .frame(width: 7, height: 7)
                .shadow(color: dot.opacity(0.9), radius: 3)
            Text(server.statusShort)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(.white.opacity(0.82))
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(.ultraThinMaterial, in: Capsule())
        .overlay(Capsule().strokeBorder(.white.opacity(0.14), lineWidth: 1))
    }
}

// MARK: - User info menu (top-right)

struct UserMenu: View {
    @ObservedObject var server: ServerProcess

    var body: some View {
        Menu {
            Section {
                VStack(alignment: .leading, spacing: 2) {
                    Text(HostInfo.fullName)
                    Text(HostInfo.usernameHostLine)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            Section {
                Button("打开设置…") { openNativeSettings() }
                    .keyboardShortcut(",")
                Button("重新加载页面") { WebViewHub.shared.reload() }
            }
            Divider()
            Section(HostInfo.appVersionLine) {
                Text("主机：" + HostInfo.hostName)
                Text("系统：" + HostInfo.osVersion)
                Text("服务：" + server.statusShort)
            }
        } label: {
            ZStack {
                Circle()
                    .fill(Color.accentColor)
                    .frame(width: 24, height: 24)
                Text(HostInfo.initials)
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(.white)
            }
        }
        .help("用户与设置")
    }
}

// MARK: - Detail (WebView / boot screen)

struct ContentView: View {
    @EnvironmentObject var server: ServerProcess
    @EnvironmentObject private var desktopServices: DesktopServices
    @ObservedObject private var hub = WebViewHub.shared
    @AppStorage("ccode_theme_v4") private var theme: String = "system"
    @AppStorage(closeToTrayPreference) private var closeToTray = false
    @StateObject private var launch = LaunchState()
    @State private var hasAppeared = false

    private var showWeb: Bool {
        if case .running = server.phase { return launch.pageReady }
        return false
    }

    private var effectiveDark: Bool {
        if theme == "system" {
            return NSApp.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        }
        return showWeb ? hub.isDark : (theme == "dark")
    }

    private var preparation: String {
        let defaults = UserDefaults.standard
        let savedTheme = defaults.string(forKey: "ccode_theme_v4")
        let savedDensity = defaults.string(forKey: "ccode_density")
        return [savedTheme.map(PageJS.setTheme), savedDensity.map(PageJS.setDensity)]
            .compactMap { $0 }.joined(separator: ";\n") + ";\n" + PageJS.setUser(
            full: HostInfo.fullName, user: HostInfo.username,
            host: HostInfo.hostName, initials: HostInfo.initials)
    }

    var body: some View {
        ZStack {
            launchBackground(dark: effectiveDark).ignoresSafeArea()
            WindowAppearanceSync(followsSystem: theme == "system", isDark: effectiveDark, threadTitle: hub.threadTitle,
                                 onHide: closeToTray ? { desktopServices.backgroundWindow = $0 } : nil)
                .frame(width: 0, height: 0)
            if case .running(let url) = server.phase {
                WebView(url: url, preparationScript: preparation,
                        onStarted: { launch.beginPage($0) },
                        onLoaded: { launch.ready($0) },
                        onFailed: { launch.failed($0, message: $1) })
                    .opacity(showWeb ? 1 : 0)
                    .allowsHitTesting(showWeb)
                    .accessibilityHidden(!showWeb)
            }
            if !showWeb {
                ZStack(alignment: .top) {
                    SetupView(dark: effectiveDark, pageFailure: launch.pageError, retryPage: retryPage)
                    WindowDragArea().frame(height: 44)
                }
            }
        }
        .onAppear {
            if case .running(let url) = server.phase {
                WebViewHub.shared.authToken = server.authToken
                if launch.pageError == nil && WebViewHub.shared.hasLoadedSameOrigin(as: url) {
                    let token = UUID()
                    launch.beginPage(token)
                    launch.ready(token)
                } else {
                    launch.ensurePageStarted()
                    // Reload only when reappearing without a live same-origin document.
                    if hasAppeared && WebViewHub.shared.webView != nil && WebViewHub.shared.webView?.isLoading == false {
                        WebViewHub.shared.load(url)
                    }
                }
            }
            hasAppeared = true
        }
        .onChange(of: server.phase) { _, phase in
            WebViewHub.shared.authToken = server.authToken
            if case .running = phase { launch.ensurePageStarted() }
            else { launch.resetPage() }
        }
        .onDisappear { launch.stop() }
    }

    private func retryPage() {
        guard case .running(let url) = server.phase else { server.retry(); return }
        launch.beginPage(UUID())
        WebViewHub.shared.load(url)
    }
}


// MARK: - Native Settings scene

private struct DesktopServiceStatus: View {
    @ObservedObject var server: ServerProcess

    var body: some View {
        Form {
            Section("本地服务") {
                LabeledContent("状态", value: server.statusShort)
                if case .running(let url) = server.phase, let host = url.host, let port = url.port {
                    LabeledContent("监听地址", value: "\(host):\(port)")
                }
                Button("打开服务设置…") { openNativeSettings(section: .service) }
            }
            Section("近期启动日志") {
                if server.logs.isEmpty { Text("暂无日志").foregroundStyle(.secondary) }
                ForEach(Array(server.logs.suffix(20).enumerated()), id: \.offset) { _, line in
                    Text(line).font(.caption.monospaced()).textSelection(.enabled)
                }
            }
        }
        .formStyle(.grouped)
    }
}

struct SettingsView: View {
    @EnvironmentObject var server: ServerProcess
    @EnvironmentObject private var desktopServices: DesktopServices
    @AppStorage("ccode_density") private var density = "standard"
    @AppStorage("ccode_theme_v4") private var theme: String = "system"
    @AppStorage("cyberfox_lang") private var lang: String = "zh"
    @AppStorage("ccode_show_menu_bar") private var showMenuBar = true
    @AppStorage(closeToTrayPreference) private var closeToTray = false
    @AppStorage(closeChoicePreference) private var closeChoice = "ask"
    @AppStorage(NativeSettingsSection.preference) private var section = NativeSettingsSection.appearance
    @State private var loginStatus = SMAppService.Status.notRegistered
    @State private var loginError: String?
    @State private var notificationFeedback: String?

    var body: some View {
        TabView(selection: $section) {
            appearanceTab.tabItem { Label("外观", systemImage: "paintbrush") }.tag(NativeSettingsSection.appearance)
            desktopTab.tabItem { Label("桌面", systemImage: "macwindow") }.tag(NativeSettingsSection.desktop)
            accountTab.tabItem { Label("账户", systemImage: "person.crop.circle") }.tag(NativeSettingsSection.account)
            serviceTab.tabItem { Label("服务", systemImage: "gearshape.2") }.tag(NativeSettingsSection.service)
        }
        .frame(width: 520, height: 420)
    }

    private var desktopTab: some View {
        Form {
            Section("桌面") {
                Toggle("关闭主窗口时继续在后台运行", isOn: $closeToTray)
                    .onChange(of: closeToTray) { _, _ in WebViewHub.shared.pushNativeState() }
                Picker("关闭主窗口时", selection: $closeChoice) {
                    Text("每次询问").tag("ask")
                    Text("最小化到 Dock").tag("minimize")
                    Text("直接退出").tag("exit")
                }
                .disabled(closeToTray)
                Toggle("在菜单栏显示 ccode", isOn: $showMenuBar)
                    .onChange(of: showMenuBar) { _, _ in WebViewHub.shared.pushNativeState() }
                Toggle("用 ⌃⌥C 唤起 ccode", isOn: Binding(
                    get: { desktopServices.hotKeyEnabled },
                    set: { desktopServices.setHotKeyEnabled($0); WebViewHub.shared.pushNativeState() }
                ))
                if let hotKeyError = desktopServices.hotKeyError {
                    Text(hotKeyError).foregroundStyle(.secondary)
                }
                Button("允许后台任务通知…") {
                    Task { @MainActor in
                        do {
                            let allowed = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert])
                            notificationFeedback = allowed ? "已允许后台任务通知。" : "可在系统设置的「通知」中允许 ccode 通知。"
                        } catch {
                            notificationFeedback = error.localizedDescription
                        }
                    }
                }
                if let notificationFeedback {
                    Text(notificationFeedback).foregroundStyle(.secondary)
                }
            }
            Section("登录项") {
                Toggle("登录时打开 ccode", isOn: Binding(
                    get: { loginStatus == .enabled || loginStatus == .requiresApproval },
                    set: setLoginItem
                ))
                if loginStatus == .requiresApproval {
                    Button("在系统设置中允许登录项…") { SMAppService.openSystemSettingsLoginItems() }
                }
                if let loginError {
                    Text(loginError).foregroundStyle(.secondary)
                }
            }
        }
        .formStyle(.grouped)
        .onAppear(perform: refreshLoginItem)
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            refreshLoginItem()
        }
    }

    private func refreshLoginItem() {
        loginStatus = SMAppService.mainApp.status
    }

    private func setLoginItem(_ enabled: Bool) {
        loginError = nil
        do {
            if enabled { try SMAppService.mainApp.register() }
            else { try SMAppService.mainApp.unregister() }
        } catch {
            loginError = error.localizedDescription
        }
        refreshLoginItem()
        WebViewHub.shared.pushNativeState()
    }

    private var appearanceTab: some View {
        Form {
            Section("主题") {
                Picker("界面主题", selection: $theme) {
                    Text("跟随系统").tag("system")
                    Text("浅色").tag("light")
                    Text("深色").tag("dark")
                }
                .pickerStyle(.segmented)
                .onChange(of: theme) { _, new in
                    WebViewHub.shared.evaluate(PageJS.setTheme(new))
                    WebViewHub.shared.pushNativeState()
                }
            }
            Section("布局") {
                Picker("界面密度", selection: $density) {
                    Text("标准").tag("standard")
                    Text("紧凑").tag("compact")
                }
                .pickerStyle(.segmented)
                .onChange(of: density) { _, new in
                    WebViewHub.shared.evaluate(PageJS.setDensity(new))
                }
            }
            Section("语言") {
                Picker("界面语言", selection: $lang) {
                    Text("中文").tag("zh")
                    Text("English").tag("en")
                }
                .pickerStyle(.segmented)
                .onChange(of: lang) { _, new in
                    WebViewHub.shared.evaluate(PageJS.setLang(new))
                }
            }
        }
        .formStyle(.grouped)
    }

    private var accountTab: some View {
        Form {
            Section("用户") {
                LabeledContent("用户名", value: HostInfo.fullName)
                LabeledContent("账户", value: HostInfo.username)
                LabeledContent("主机", value: HostInfo.hostName)
                LabeledContent("系统", value: HostInfo.osVersion)
            }
            Section("应用") {
                LabeledContent("版本", value: HostInfo.appVersion)
                LabeledContent("构建", value: HostInfo.buildVersion)
                LabeledContent("运行模式", value: "本地（127.0.0.1）")
            }
            Section {
                Text("ccode 在本机运行，请仅对已授权目标使用。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
    }

    private var serviceTab: some View {
        Form {
            Section("本地服务") {
                LabeledContent("状态", value: server.statusShort)
                LabeledContent("进程", value: server.isRunning ? "运行中" : "未运行")
                LabeledContent("监听", value: "127.0.0.1")
            }
            Section("启动日志") {
                ScrollView {
                    VStack(alignment: .leading, spacing: 2) {
                        ForEach(Array(server.logs.suffix(30).enumerated()), id: \.offset) { _, line in
                            Text(line)
                                .font(.system(size: 10, design: .monospaced))
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                                .truncationMode(.middle)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(height: 150)
            }
            Section {
                HStack {
                    Button("重新加载页面") { WebViewHub.shared.reload() }
                    Button("重启服务") { server.retry() }
                }
            }
        }
        .formStyle(.grouped)
    }
}

// MARK: - Host / user info

enum HostInfo {
    static var fullName: String {
        let name = NSFullUserName().trimmingCharacters(in: .whitespaces)
        return name.isEmpty ? "本地用户" : name
    }
    static var username: String { NSUserName() }
    static var hostName: String { ProcessInfo.processInfo.hostName }
    static var osVersion: String {
        let v = ProcessInfo.processInfo.operatingSystemVersion
        return "macOS \(v.majorVersion).\(v.minorVersion).\(v.patchVersion)"
    }
    static var appVersion: String {
        (Bundle.main.object(forInfoDictionaryKey: "CCodeReleaseVersion") as? String)
            ?? (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String)
            ?? "—"
    }
    static var buildVersion: String {
        (Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String) ?? "—"
    }
    static var appVersionLine: String { "ccode \(appVersion) (\(buildVersion))" }
    static var usernameHostLine: String { "@\(username) · \(hostName)" }

    static var initials: String {
        let source = fullName != "本地用户" ? fullName : username
        let parts = source.split(separator: " ")
        if parts.count >= 2 {
            return String(parts[0].prefix(1) + parts[1].prefix(1)).uppercased()
        }
        return String(source.prefix(2)).uppercased()
    }
}

// MARK: - Server convenience

extension ServerProcess {
    var isRunning: Bool {
        if case .running = phase { return true }
        return false
    }
    var statusShort: String {
        switch phase {
        case .idle: return "就绪"
        case .locatingPython: return "检查环境"
        case .installingDependencies: return "安装依赖"
        case .startingServer: return "启动中"
        case .running: return "运行中"
        case .failed: return "启动失败"
        }
    }
}

/// JavaScript snippets that drive the in-page UI from native chrome.
private enum PageJS {
    static let focusTarget = """
    (function(){var e=document.getElementById('emptyTarget');if(e){e.focus();e.select();return;}var c=document.getElementById('composerTarget');if(c)c.click();})()
    """
    static let newThread = "(function(){var b=document.getElementById('newThreadBtn');if(b)b.click();})()"
    static let clearChat = "(function(){var b=document.getElementById('moreClearChat');if(b)b.click();})()"
    static let toggleSidebar = "(function(){var b=document.getElementById('tbSidebar');if(b)b.click();})()"
    static let togglePanel = "(function(){var b=document.getElementById('tbPanel');if(b)b.click();})()"
    static let toggleTerminal = "(function(){var b=document.getElementById('tbTerminal');if(b)b.click();})()"
    static let toggleTrajectory = "(function(){var cur=document.body.dataset.chatSubview==='trace'?'chat':'trace';if(window.ccodeSetChatSubView)window.ccodeSetChatSubView(cur);})()"
    static let openShortcuts = "(function(){if(typeof openShortcutsModal==='function')openShortcutsModal();})()"

    static func setLang(_ code: String) -> String {
        "(function(){var s=document.querySelector('#langSwitch [data-lang=\"\(code)\"]');if(s)s.click();})()"
    }

    static func setDensity(_ name: String) -> String {
        "window.ccodeApplyDensity?.(\(jsString(name)))"
    }

    static func setTheme(_ name: String) -> String {
        "(function(){if(window.ccodeApplyTheme){window.ccodeApplyTheme(\(jsString(name)));return;}var p=document.querySelector('#themeToggle .theme-pill[data-theme=\"\(name)\"]');if(p)p.click();})()"
    }

    /// Hand the macOS account to the web UI, then ask it to render it.
    static func setUser(full: String, user: String, host: String, initials: String) -> String {
        """
        (function(){ window.__cfUser = { full: \(jsString(full)), user: \(jsString(user)),
          host: \(jsString(host)), initials: \(jsString(initials)) };
          if (typeof updateUserBadge === 'function') updateUserBadge(); })()
        """
    }
}

/// JSON-encode a string so it can be embedded safely in evaluateJavaScript.
private func jsString(_ value: String) -> String {
    if let data = try? JSONSerialization.data(withJSONObject: [value]),
       let text = String(data: data, encoding: .utf8), text.count >= 2 {
        return String(text.dropFirst().dropLast())
    }
    return "\"\""
}
