// WebView.swift — WKWebView hosting of the CCode UI (?client=macos).
//
// The native menu bar drives the page through WebViewHub (reload, focus
// target, open settings, language/theme switches) since the in-page top bar
// is hidden in the Mac client.
//
// macOS compatibility layer:
//   * WKUIDelegate backs JS alert/confirm/prompt with native NSAlerts and
//     <input type="file"> with NSOpenPanel — without these the dialogs are
//     silently swallowed in the packaged client.
//   * WKWebView does not forward Finder file drags to the DOM, so a
//     DroppableWebView subclass accepts them natively and uploads each file
//     to the bundled server's /api/upload, then refreshes the page's Sources
//     list — same result as the in-page drop zone in a browser.

import WebKit
import AppKit
import SwiftUI

/// Callbacks wired by the macOS App shell so `window.ccodeNative` in the web UI
/// can inspect and toggle native macOS desktop controls (parity with Windows).
struct NativeShellBridge {
    var getState: () -> [String: Bool] = { [:] }
    var openDataDir: () -> Void = {}
    var showServiceStatus: () -> Void = {}
    var restartServer: () -> Void = {}
    var clearRenderCache: () -> Void = {}
    var toggleCloseToTray: () -> Void = {}
    var notifyBackground: (String, String) -> Void = { _, _ in }
    var toggleMenuBar: () -> Void = {}
    var toggleHotKey: () -> Void = {}
    var toggleFollowSystemTheme: () -> Void = {}
    var toggleAutostart: () -> Void = {}
    var openNativeSettings: () -> Void = {}
    var openNativeDesktopControl: () -> Void = {}
    var updateComputerHud: ([String: Any]) -> Void = { _ in }
    var updateClusterCursors: ([[String: Any]]) -> Void = { _ in }
}

/// Hide the main window without destroying its WebView, while forwarding the
/// other delegate callbacks SwiftUI uses to manage the window.
@MainActor
final class BackgroundWindowDelegate: NSObject, NSWindowDelegate {
    private weak var window: NSWindow?
    private weak var previousDelegate: (any NSWindowDelegate)?
    private var onHide: ((NSWindow) -> Void)?

    private var onClose: ((NSWindow) -> Void)?

    func attach(to window: NSWindow?, onClose: ((NSWindow) -> Void)? = nil,
                onHide: ((NSWindow) -> Void)?) {
        if self.window !== window || (onHide == nil && onClose == nil) { detach() }
        guard let window, onHide != nil || onClose != nil else { return }
        self.onClose = onClose
        self.window = window
        self.onHide = onHide
        if window.delegate !== self {
            previousDelegate = window.delegate
            window.delegate = self
        }
    }

    func detach() {
        if window?.delegate === self { window?.delegate = previousDelegate }
        window = nil
        previousDelegate = nil
        onHide = nil
        onClose = nil
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard previousDelegate?.windowShouldClose?(sender) ?? true else { return false }
        guard let onHide else {
            guard let onClose else { return true }
            onClose(sender)
            return false
        }
        onHide(sender)
        sender.orderOut(nil)
        return false
    }

    override func responds(to selector: Selector!) -> Bool {
        super.responds(to: selector) || previousDelegate?.responds(to: selector) == true
    }

    override func forwardingTarget(for selector: Selector!) -> Any? {
        if previousDelegate?.responds(to: selector) == true { return previousDelegate }
        return super.forwardingTarget(for: selector)
    }
}

/// Process-wide handle so menu commands can reach the live web view.
final class WebViewHub: ObservableObject {
    @Published var threadTitle = "新对话"
    @Published var isDark = true
    static let shared = WebViewHub()

    weak var webView: WKWebView?
    var nativeBridge = NativeShellBridge()
    var authToken: String?
    private var projectPageOrigin: URL?
    private var pendingProjectFolder: URL?
    private var pendingUploadFiles: [URL] = []
    private let zoomKey = "ccode_page_zoom"

    private init() {}

    var isLoaded: Bool { webView != nil }

    func pushNativeState() {
        let state = nativeBridge.getState()
        guard let data = try? JSONSerialization.data(withJSONObject: state),
              let json = String(data: data, encoding: .utf8) else { return }
        evaluate("window.__ccodeWinState && window.__ccodeWinState(\(json));")
    }

    func queueDroppedOrOpenedFiles(_ urls: [URL]) {
        pendingUploadFiles.append(contentsOf: urls)
        flushPendingFiles()
    }

    private func flushPendingFiles() {
        guard !pendingUploadFiles.isEmpty, let projectPageOrigin,
              hasLoadedSameOrigin(as: projectPageOrigin),
              let droppable = webView as? DroppableWebView,
              let onDrop = droppable.onFilesDropped else { return }
        let batch = pendingUploadFiles
        pendingUploadFiles.removeAll()
        onDrop(batch)
    }

    static func sameOrigin(_ lhs: URL, _ rhs: URL) -> Bool {
        guard let lScheme = lhs.scheme?.lowercased(),
              let rScheme = rhs.scheme?.lowercased(),
              lScheme == rScheme,
              let lHost = lhs.host?.lowercased(),
              let rHost = rhs.host?.lowercased(),
              lHost == rHost else {
            return false
        }
        let defaultPort: (String) -> Int? = { scheme in
            switch scheme {
            case "http": return 80
            case "https": return 443
            default: return nil
            }
        }
        return (lhs.port ?? defaultPort(lScheme)) == (rhs.port ?? defaultPort(rScheme))
    }

    func hasLoadedSameOrigin(as url: URL) -> Bool {
        guard let webView, !webView.isLoading, let currentURL = webView.url else {
            return false
        }
        return Self.sameOrigin(currentURL, url)
    }

    func load(_ url: URL) {
        DispatchQueue.main.async {
            self.webView?.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 30))
        }
    }

    func reload() {
        DispatchQueue.main.async {
            self.webView?.reload()
        }
    }

    @MainActor
    static func clearRenderingCache(in dataStore: WKWebsiteDataStore? = nil) async {
        let store = dataStore ?? .default()
        await store.removeData(
            ofTypes: [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache],
            modifiedSince: .distantPast
        )
    }

    var pageZoom: CGFloat {
        let saved = UserDefaults.standard.object(forKey: zoomKey) as? Double ?? 1
        return CGFloat(min(max(saved, 0.6), 2))
    }

    func changeZoom(by delta: Double) {
        let zoom = min(max((Double(pageZoom) + delta) * 10, 6), 20).rounded() / 10
        UserDefaults.standard.set(zoom, forKey: zoomKey)
        webView?.pageZoom = CGFloat(zoom)
    }

    func resetZoom() {
        UserDefaults.standard.removeObject(forKey: zoomKey)
        webView?.pageZoom = 1
    }

    func previewProjectFolder(_ folder: URL) {
        pendingProjectFolder = folder
        showPendingProjectFolder()
    }

    fileprivate func setProjectPageOrigin(_ origin: URL?) {
        projectPageOrigin = origin
        showPendingProjectFolder()
        flushPendingFiles()
    }

    private func showPendingProjectFolder() {
        guard let folder = pendingProjectFolder, let projectPageOrigin,
              hasLoadedSameOrigin(as: projectPageOrigin), let webView else { return }
        pendingProjectFolder = nil
        webView.evaluateJavaScript("window.ccodeAttachFolder?.(" + jsStringLiteral(folder.path) + ")")
    }

    var canAttachScreenshot: Bool {
        guard let projectPageOrigin, hasLoadedSameOrigin(as: projectPageOrigin),
              let webView = webView as? DroppableWebView else { return false }
        return webView.onScreenshotCaptured != nil
    }

    func attachScreenshot(_ file: URL) -> Bool {
        guard canAttachScreenshot, let webView = webView as? DroppableWebView,
              let upload = webView.onScreenshotCaptured else { return false }
        upload(file)
        return true
    }

    @MainActor
    func revealProject() {
        func showMessage(_ text: String) {
            let alert = NSAlert()
            alert.messageText = text
            if let window = NSApp.keyWindow { alert.beginSheetModal(for: window) }
            else { alert.runModal() }
        }
        guard let webView, let host = webView.url?.host,
              ["localhost", "127.0.0.1"].contains(host) else {
            showMessage("请先打开本地工作区。")
            return
        }
        webView.evaluateJavaScript("window.ccodeFolderPath?.() || ''") { value, error in
            guard error == nil, let path = value as? String, path.hasPrefix("/") else {
                showMessage("请先为当前对话选择项目文件夹。")
                return
            }
            var isDirectory: ObjCBool = false
            guard FileManager.default.fileExists(atPath: path, isDirectory: &isDirectory), isDirectory.boolValue else {
                showMessage("找不到当前项目文件夹，请重新选择。")
                return
            }
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path, isDirectory: true)])
        }
    }

    func goBack() {
        DispatchQueue.main.async {
            if self.webView?.canGoBack == true { self.webView?.goBack() }
        }
    }

    func goForward() {
        DispatchQueue.main.async {
            if self.webView?.canGoForward == true { self.webView?.goForward() }
        }
    }

    func evaluate(_ javascript: String) {
        DispatchQueue.main.async {
            self.webView?.evaluateJavaScript(javascript)
        }
    }

    @MainActor
    func insertDesktopDraft(_ text: String) async throws {
        guard let projectPageOrigin, hasLoadedSameOrigin(as: projectPageOrigin), let webView else {
            throw DesktopDraftError.workspaceUnavailable
        }
        let inserted = try await webView.callAsyncJavaScript(Self.insertDraftScript,
            arguments: ["draft": text, "expectedOrigin": projectPageOrigin.absoluteString],
            in: nil, contentWorld: .defaultClient) as? Bool
        guard inserted == true else { throw DesktopDraftError.workspaceUnavailable }
        webView.window?.makeKeyAndOrderFront(nil)
    }

    static let insertDraftScript = """
        if (location.origin !== new URL(expectedOrigin).origin) return false;
        const input = document.getElementById('userInput');
        if (!(input instanceof HTMLTextAreaElement) || input.disabled || input.readOnly) return false;
        input.setRangeText(draft, input.selectionStart, input.selectionEnd, 'end');
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.focus();
        return true;
        """

    private enum DesktopDraftError: LocalizedError {
        case workspaceUnavailable
        var errorDescription: String? { "请先打开可编辑的对话工作区。" }
    }
}

/// Weak proxy so WKUserContentController never strongly retains Coordinator.
final class WeakScriptMessageHandler: NSObject, WKScriptMessageHandler {
    weak var target: WKScriptMessageHandler?

    init(_ target: WKScriptMessageHandler) {
        self.target = target
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        target?.userContentController(userContentController, didReceive: message)
    }
}

/// WKWebView that accepts file drops from Finder. The page's own drop zone
/// never sees them (WKWebView does not bridge file drags into the DOM), so we
/// register for `.fileURL` and hand the URLs to the upload bridge.
final class DroppableWebView: WKWebView {
    /// Called on the main thread with the dropped file URLs.
    var onFilesDropped: (([URL]) -> Void)?
    var onScreenshotCaptured: ((URL) -> Void)?
    private var dropRegistered = false

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        if window != nil && !dropRegistered {
            dropRegistered = true
            registerForDraggedTypes([.fileURL])
        }
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        let canRead = sender.draggingPasteboard.canReadObject(
            forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true])
        // Mirror the in-page drop hint so the two drop paths feel identical.
        if canRead {
            WebViewHub.shared.evaluate("document.getElementById('fileDropOverlay')?.classList.add('on')")
        }
        return canRead ? .copy : []
    }

    override func draggingExited(_ sender: (any NSDraggingInfo)?) {
        WebViewHub.shared.evaluate("document.getElementById('fileDropOverlay')?.classList.remove('on')")
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        WebViewHub.shared.evaluate("document.getElementById('fileDropOverlay')?.classList.remove('on')")
        guard let urls = sender.draggingPasteboard.readObjects(
            forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL],
              !urls.isEmpty else {
            return false
        }
        onFilesDropped?(urls)
        return true
    }
}

struct WebView: NSViewRepresentable {
    let url: URL
    var preparationScript = ""
    var onStarted: ((UUID) -> Void)?
    var onLoaded: ((UUID) -> Void)?
    var onFailed: ((UUID, String) -> Void)?

    private static let messageHandlerNames = ["threadTitle", "themeChanged", "chooseFolder", "ccodeNative"]
    static let nativeBridgeScript = """
        (function() {
          if (window.ccodeNative) return;
          function post(payload) {
            try { window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.ccodeNative && window.webkit.messageHandlers.ccodeNative.postMessage(payload); } catch (_) {}
          }
          window.ccodeNative = {
            platform: 'macos',
            frameless: true,
            maximized: false,
            closeToTray: false,
            showMenuBar: true,
            hotKeyEnabled: false,
            autostart: false,
            followSystemTheme: false,
            chooseFolder: () => post({ type: 'chooseFolder' }),
            revealPath: (path) => post({ type: 'revealPath', path: String(path || '') }),
            openDataDir: () => post({ type: 'openDataDir' }),
            zoom: (dir) => post({ type: 'zoom', dir: String(dir || 'reset') }),
            reload: () => post({ type: 'reloadPage' }),
            serviceStatus: () => post({ type: 'serviceStatus' }),
            restartServer: () => post({ type: 'restartServer' }),
            clearCacheAndRestart: () => post({ type: 'clearRenderCache' }),
            windowDrag: () => post({ type: 'windowDrag' }),
            windowToggleMaximize: () => post({ type: 'windowToggleMaximize' }),
            windowMinimize: () => post({ type: 'windowMinimize' }),
            taskCompleteSound: () => post({ type: 'taskCompleteSound' }),
            windowClose: () => post({ type: 'windowClose' }),
            setTaskbarProgress: (state, value, total) => post({ type: 'setTaskbarProgress', state: String(state || 'none'), value: value ?? 0, total: total ?? 0 }),
            notifyBackground: (title, body) => post({ type: 'notifyBackground', title: String(title || 'ccode'), body: String(body || '') }),
            toggleCloseToTray: () => post({ type: 'toggleCloseToTray' }),
            toggleMenuBar: () => post({ type: 'toggleMenuBar' }),
            toggleHotKey: () => post({ type: 'toggleHotKey' }),
            toggleFollowSystemTheme: () => post({ type: 'toggleFollowSystemTheme' }),
            toggleAutostart: () => post({ type: 'toggleAutostart' }),
            openNativeSettings: () => post({ type: 'openNativeSettings' }),
            openNativeDesktopControl: () => post({ type: 'openNativeDesktopControl' }),
            hasNativeComputerHud: true,
            hasNativeClusterCursors: true,
            updateComputerHud: (state) => post({ type: 'computerHud', state: state || {} }),
            updateClusterCursors: (cursors) => post({ type: 'clusterCursors', cursors: Array.isArray(cursors) ? cursors : [] }),
            quit: () => post({ type: 'quitApp' }),
          };
        })();
        """
    static let terminalDirectoryScript = """
        for (const button of document.querySelectorAll('[data-mac-terminal-action]')) {
          button.hidden = false;
          button.addEventListener('click', event => {
            if (!event.isTrusted || button.disabled) return;
            const path = document.getElementById('termCwd')?.dataset.directory;
            if (path) window.webkit.messageHandlers.terminalDirectory.postMessage({
              action: button.dataset.macTerminalAction, path
            });
          });
        }
        """

    /// Origin (scheme://host:port) of the embedded server, for the upload bridge.
    private var serverOrigin: URL? {
        var components = URLComponents(url: url, resolvingAgainstBaseURL: false)
        components?.path = ""
        components?.query = nil
        components?.fragment = nil
        return components?.url
    }

    func makeNSView(context: Context) -> WKWebView {
        let webView = DroppableWebView(frame: .zero)
        let weakHandler = WeakScriptMessageHandler(context.coordinator)
        for name in Self.messageHandlerNames {
            webView.configuration.userContentController.add(weakHandler, name: name)
        }
        let content = webView.configuration.userContentController
        content.addUserScript(WKUserScript(source: Self.nativeBridgeScript,
            injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let savedTheme = UserDefaults.standard.string(forKey: "ccode_theme_v4") ?? "system"
        let savedDensity = UserDefaults.standard.string(forKey: "ccode_density") ?? "standard"
        let savedStyle = UserDefaults.standard.string(forKey: "ccode_custom_style") ?? "{}"
        let prefsInitScript = """
            if (window.ccodeNative) {
              window.ccodeNative.initialTheme = \(jsStringLiteral(savedTheme));
              window.ccodeNative.initialStyle = \(jsStringLiteral(savedStyle));
              window.ccodeNative.initialDensity = \(jsStringLiteral(savedDensity));
              window.ccodeNative.followSystemTheme = \(savedTheme == "system" ? "true" : "false");
            }
            """
        content.addUserScript(WKUserScript(source: prefsInitScript,
            injectionTime: .atDocumentStart, forMainFrameOnly: true))
        content.add(weakHandler, contentWorld: .defaultClient, name: "terminalDirectory")
        content.addUserScript(WKUserScript(source: Self.terminalDirectoryScript,
            injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: .defaultClient))
        webView.navigationDelegate = context.coordinator
        webView.uiDelegate = context.coordinator
        webView.allowsMagnification = false
        webView.pageZoom = WebViewHub.shared.pageZoom
        // Keep the native window feeling: no text-selection cursor artefacts.
        webView.setValue(false, forKey: "drawsBackground")
        WebViewHub.shared.webView = webView

        if let origin = serverOrigin {
            webView.onFilesDropped = { [weak webView, weak coordinator = context.coordinator] urls in
                guard let webView, let coordinator else { return }
                coordinator.uploadDroppedFiles(urls, to: origin, from: webView)
            }
        }
        webView.onScreenshotCaptured = { [weak webView, weak coordinator = context.coordinator] file in
            guard let webView, let coordinator else {
                try? FileManager.default.removeItem(at: file)
                return
            }
            coordinator.attachScreenshot(file, in: webView)
        }

        webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData,
                                timeoutInterval: 30))
        return webView
    }

    func updateNSView(_ nsView: WKWebView, context: Context) {
        context.coordinator.serverOrigin = serverOrigin
        context.coordinator.preparationScript = preparationScript
        context.coordinator.onStarted = onStarted
        context.coordinator.onLoaded = onLoaded
        context.coordinator.onFailed = onFailed
        if let droppable = nsView as? DroppableWebView, let origin = serverOrigin {
            droppable.onFilesDropped = { [weak droppable, weak coordinator = context.coordinator] urls in
                guard let droppable, let coordinator else { return }
                coordinator.uploadDroppedFiles(urls, to: origin, from: droppable)
            }
        }
    }

    static func dismantleNSView(_ nsView: WKWebView, coordinator: Coordinator) {
        coordinator.invalidate()
        (nsView as? DroppableWebView)?.onFilesDropped = nil
        (nsView as? DroppableWebView)?.onScreenshotCaptured = nil
        nsView.stopLoading()
        nsView.navigationDelegate = nil
        nsView.uiDelegate = nil
        for name in Self.messageHandlerNames {
            nsView.configuration.userContentController.removeScriptMessageHandler(forName: name)
        }
        nsView.configuration.userContentController.removeScriptMessageHandler(forName: "terminalDirectory", contentWorld: .defaultClient)
        if WebViewHub.shared.webView === nsView {
            WebViewHub.shared.webView = nil
            WebViewHub.shared.setProjectPageOrigin(nil)
        }
    }

    func makeCoordinator() -> Coordinator {
        let coordinator = Coordinator()
        coordinator.serverOrigin = serverOrigin
        coordinator.preparationScript = preparationScript
        coordinator.onStarted = onStarted
        coordinator.onLoaded = onLoaded
        coordinator.onFailed = onFailed
        return coordinator
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        static let maxUploadBytes: Int64 = 50 * 1024 * 1024

        enum UploadResult: Equatable {
            case uploaded(name: String, id: String?, payloadJSON: String? = nil)
            case failed(String)
        }

        static func syncReportedTheme(isDark dark: Bool, preference: String? = nil, defaults: UserDefaults = .standard) {
            WebViewHub.shared.isDark = dark
            let current = defaults.string(forKey: "ccode_theme_v4")
            if let preference, ["light", "dark", "system"].contains(preference) {
                defaults.set(preference, forKey: "ccode_theme_v4")
            } else if current != "system" && current != "codex" {
                defaults.set(dark ? "dark" : "light", forKey: "ccode_theme_v4")
            }
        }

        func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
            if message.name == "ccodeNative" {
                guard message.frameInfo.isMainFrame, let serverOrigin,
                      let frameURL = message.frameInfo.request.url,
                      WebViewHub.sameOrigin(frameURL, serverOrigin),
                      let webView = message.webView, let currentURL = webView.url,
                      WebViewHub.sameOrigin(currentURL, serverOrigin),
                      let body = message.body as? [String: Any],
                      let kind = body["type"] as? String else { return }
                handleNativeBridgeMessage(kind, body: body, in: webView)
                return
            }
            if message.name == "terminalDirectory" {
                guard message.frameInfo.isMainFrame, let serverOrigin,
                      let frameURL = message.frameInfo.request.url,
                      WebViewHub.sameOrigin(frameURL, serverOrigin),
                      let webView = message.webView, let currentURL = webView.url,
                      WebViewHub.sameOrigin(currentURL, serverOrigin),
                      let body = message.body as? [String: String],
                      let action = body["action"], let path = body["path"] else { return }
                openTerminalDirectory(path, action: action, in: webView)
                return
            }
            if message.name == "chooseFolder", message.frameInfo.isMainFrame,
               let webView = message.webView,
               ["127.0.0.1", "localhost"].contains(message.frameInfo.securityOrigin.host) {
                let panel = NSOpenPanel()
                panel.canChooseDirectories = true
                panel.canChooseFiles = false
                panel.allowsMultipleSelection = false
                panel.prompt = "选择文件夹"
                panel.begin { result in
                    if result == .OK, let url = panel.url {
                        webView.evaluateJavaScript("window.ccodeAttachFolder?.(" + jsStringLiteral(url.path) + ")")
                    }
                }
                return
            }
            if message.name == "themeChanged", message.frameInfo.isMainFrame,
               let serverOrigin, let frameURL = message.frameInfo.request.url,
               WebViewHub.sameOrigin(serverOrigin, frameURL),
               let report = message.body as? [String: Any], let dark = report["dark"] as? Bool {
                if let density = report["density"] as? String, ["compact", "standard"].contains(density) {
                    UserDefaults.standard.set(density, forKey: "ccode_density")
                }
                if let style = report["customStyle"] as? String, style.utf8.count <= 2048 {
                    UserDefaults.standard.set(style, forKey: "ccode_custom_style")
                }
                if let canvas = report["canvas"] as? String, canvas.utf8.count <= 7 {
                    UserDefaults.standard.set(canvas, forKey: dark ? "ccode_canvas_dark" : "ccode_canvas_light")
                }
                Self.syncReportedTheme(isDark: dark, preference: report["preference"] as? String)
                return
            }
            guard message.name == "threadTitle", let title = message.body as? String else { return }
            WebViewHub.shared.threadTitle = String(title.prefix(200))
        }

        private func handleNativeBridgeMessage(_ kind: String, body: [String: Any], in webView: WKWebView) {
            let bridge = WebViewHub.shared.nativeBridge
            switch kind {
            case "windowDrag":
                if let event = NSApp.currentEvent {
                    webView.window?.performDrag(with: event)
                }
            case "windowToggleMaximize":
                webView.window?.performZoom(nil)
            case "windowMinimize":
                webView.window?.miniaturize(nil)
            case "windowClose":
                webView.window?.performClose(nil)
            case "chooseFolder":
                let panel = NSOpenPanel()
                panel.canChooseDirectories = true
                panel.canChooseFiles = false
                panel.allowsMultipleSelection = false
                panel.prompt = "选择文件夹"
                panel.begin { result in
                    if result == .OK, let url = panel.url {
                        webView.evaluateJavaScript("window.ccodeAttachFolder?.(" + jsStringLiteral(url.path) + ")")
                    }
                }
            case "revealPath":
                let raw = (body["path"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                if raw.isEmpty {
                    Task { @MainActor in WebViewHub.shared.revealProject() }
                } else {
                    let expanded = (raw as NSString).expandingTildeInPath
                    if FileManager.default.fileExists(atPath: expanded) {
                        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: expanded)])
                    } else {
                        showDirectoryError("找不到路径：\(raw)", in: webView)
                    }
                }
            case "openDataDir":
                bridge.openDataDir()
            case "reloadPage":
                webView.reload()
            case "zoom":
                let dir = body["dir"] as? String ?? "reset"
                if dir == "in" { WebViewHub.shared.changeZoom(by: 0.1) }
                else if dir == "out" { WebViewHub.shared.changeZoom(by: -0.1) }
                else { WebViewHub.shared.resetZoom() }
                let pct = Int((Double(WebViewHub.shared.pageZoom) * 100.0).rounded())
                let label = pct == 100 ? "界面缩放已重置为 100%" : "界面缩放 \(pct)%"
                webView.evaluateJavaScript("typeof toast === 'function' && toast(\(jsStringLiteral(label)), 'ok');")
            case "serviceStatus":
                bridge.showServiceStatus()
            case "restartServer":
                bridge.restartServer()
            case "clearRenderCache":
                bridge.clearRenderCache()
            case "setTaskbarProgress":
                let state = body["state"] as? String ?? "none"
                switch state {
                case "normal":
                    let total = (body["total"] as? NSNumber)?.doubleValue ?? 0
                    let value = (body["value"] as? NSNumber)?.doubleValue ?? 0
                    NSApp.dockTile.badgeLabel = total.isFinite && total > 0 && value.isFinite
                        ? "\(Int((min(max(value / total, 0), 1) * 100).rounded()))%" : "●"
                case "indeterminate":
                    NSApp.dockTile.badgeLabel = "●"
                case "paused":
                    NSApp.dockTile.badgeLabel = "Ⅱ"
                case "error":
                    NSApp.dockTile.badgeLabel = "!"
                default:
                    NSApp.dockTile.badgeLabel = nil
                }
            case "taskCompleteSound":
                NSSound(named: NSSound.Name("Glass"))?.play()
            case "notifyBackground":
                let title = (body["title"] as? String ?? "ccode")
                let msg = (body["body"] as? String ?? "后台任务已完成")
                bridge.notifyBackground(title, msg)
            case "toggleMenuBar":
                bridge.toggleMenuBar()
            case "toggleCloseToTray":
                bridge.toggleCloseToTray()
            case "toggleHotKey":
                bridge.toggleHotKey()
            case "toggleFollowSystemTheme":
                bridge.toggleFollowSystemTheme()
            case "toggleAutostart":
                bridge.toggleAutostart()
            case "openNativeSettings":
                bridge.openNativeSettings()
            case "openNativeDesktopControl":
                bridge.openNativeDesktopControl()
            case "computerHud":
                if let state = body["state"] as? [String: Any] {
                    bridge.updateComputerHud(state)
                }
            case "clusterCursors":
                let cursors = body["cursors"] as? [[String: Any]] ?? []
                bridge.updateClusterCursors(cursors)
            case "quitApp":
                NSApp.terminate(nil)
            default:
                break
            }
        }

        private func openTerminalDirectory(_ path: String, action: String, in webView: WKWebView) {
            guard action == "finder" || action == "terminal" else { return }
            var isDirectory: ObjCBool = false
            guard path.hasPrefix("/"), !path.utf8.contains(0),
                  FileManager.default.fileExists(atPath: path, isDirectory: &isDirectory),
                  isDirectory.boolValue else {
                showDirectoryError("找不到当前终端目录。", in: webView)
                return
            }
            let directory = URL(fileURLWithPath: path, isDirectory: true)
            let workspace = NSWorkspace.shared
            let bundleID = action == "finder" ? "com.apple.finder" : "com.apple.Terminal"
            guard let application = workspace.urlForApplication(withBundleIdentifier: bundleID) else {
                showDirectoryError("找不到用于打开目录的应用。", in: webView)
                return
            }
            workspace.open([directory], withApplicationAt: application, configuration: .init()) { [weak self, weak webView] _, error in
                guard let error else { return }
                DispatchQueue.main.async {
                    guard let self, let webView else { return }
                    self.showDirectoryError(error.localizedDescription, in: webView)
                }
            }
        }

        private func showDirectoryError(_ message: String, in webView: WKWebView) {
            let alert = NSAlert()
            alert.messageText = message
            present(alert, in: webView) { _ in }
        }

        var serverOrigin: URL?
        var preparationScript = ""
        var onStarted: ((UUID) -> Void)?
        var onLoaded: ((UUID) -> Void)?
        var onFailed: ((UUID, String) -> Void)?
        private var navigation: WKNavigation?
        private var attempt = UUID()

        func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
            if WebViewHub.shared.webView === webView { WebViewHub.shared.setProjectPageOrigin(nil) }
            self.navigation = navigation
            attempt = UUID()
            onStarted?(attempt)
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            guard self.navigation === navigation else { return }
            let token = attempt
            let script = """
            if (!document.getElementById('userInput')) throw new Error('工作区页面不完整，请重试载入。');
            \(preparationScript)
            window.__ccodeTitleObserver?.disconnect();
            const title = document.getElementById('workspaceThreadTitle');
            if (title) {
              const update = () => window.webkit?.messageHandlers?.threadTitle?.postMessage(title.textContent.trim() || 'ccode');
              window.__ccodeTitleObserver = new MutationObserver(update);
              window.__ccodeTitleObserver.observe(title, {childList:true,characterData:true,subtree:true});
              update();
            }
            window.__ccodeThemeObserver?.disconnect();
            const syncTheme = () => window.webkit?.messageHandlers?.themeChanged?.postMessage({dark: document.body.classList.contains('theme-dark'), preference: document.body.dataset.theme, density: document.body.dataset.density, customStyle: document.body.dataset.customStyle, canvas: document.body.dataset.customCanvas});
            window.__ccodeThemeObserver = new MutationObserver(syncTheme);
            window.__ccodeThemeObserver.observe(document.body, {attributes:true,attributeFilter:['class','data-theme','data-density','data-custom-style','data-custom-canvas']});
            syncTheme();
            await new Promise(resolve => {
              const fallback = setTimeout(resolve, 100);
              requestAnimationFrame(() => requestAnimationFrame(() => { clearTimeout(fallback); resolve(); }));
            });
            return true;
            """
            webView.callAsyncJavaScript(script, arguments: [:], in: nil, in: .page) { [weak self, weak webView] result in
                guard let self, self.attempt == token else { return }
                switch result {
                case .success:
                    if let webView, WebViewHub.shared.webView === webView {
                        WebViewHub.shared.setProjectPageOrigin(self.serverOrigin)
                        WebViewHub.shared.pushNativeState()
                    }
                    self.onLoaded?(token)
                case .failure(let error): self.reportFailure("工作区初始化失败：" + error.localizedDescription)
                }
            }
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            navigationFailed(navigation, error: error)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            navigationFailed(navigation, error: error)
        }

        private func navigationFailed(_ navigation: WKNavigation?, error: Error) {
            guard self.navigation === navigation, (error as NSError).code != NSURLErrorCancelled else { return }
            reportFailure("工作区页面载入失败：" + error.localizedDescription)
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            if WebViewHub.shared.webView === webView { WebViewHub.shared.setProjectPageOrigin(nil) }
            reportFailure("工作区页面进程已停止，请重试载入页面。")
        }

        private func reportFailure(_ message: String) {
            let token = attempt
            attempt = UUID() // Invalidate any still-running preparation callback.
            navigation = nil
            onFailed?(token, message)
        }

        func invalidate() {
            attempt = UUID()
            navigation = nil
            onStarted = nil
            onLoaded = nil
            onFailed = nil
        }

        private func present(_ alert: NSAlert, in webView: WKWebView,
                             completion: @escaping (NSApplication.ModalResponse) -> Void) {
            if let window = webView.window {
                alert.beginSheetModal(for: window, completionHandler: completion)
            } else {
                completion(alert.runModal())
            }
        }

        func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
            let alert = NSAlert()
            alert.messageText = "CCode"
            alert.informativeText = message
            alert.addButton(withTitle: "好")
            present(alert, in: webView) { _ in completionHandler() }
        }

        func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
            let alert = NSAlert()
            alert.messageText = "CCode"
            alert.informativeText = message
            alert.addButton(withTitle: "确认")
            alert.addButton(withTitle: "取消")
            present(alert, in: webView) { response in
                completionHandler(response == .alertFirstButtonReturn)
            }
        }

        func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                     defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                     completionHandler: @escaping (String?) -> Void) {
            let alert = NSAlert()
            alert.messageText = prompt
            let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 26))
            input.stringValue = defaultText ?? ""
            alert.accessoryView = input
            alert.addButton(withTitle: "保存")
            alert.addButton(withTitle: "取消")
            alert.window.initialFirstResponder = input
            present(alert, in: webView) { response in
                completionHandler(response == .alertFirstButtonReturn ? input.stringValue : nil)
            }
        }

        func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
            let panel = NSOpenPanel()
            panel.allowsMultipleSelection = parameters.allowsMultipleSelection
            panel.canChooseDirectories = parameters.allowsDirectories
            panel.canChooseFiles = true
            let finish: (NSApplication.ModalResponse) -> Void = { response in
                completionHandler(response == .OK ? panel.urls : nil)
            }
            if let window = webView.window {
                panel.beginSheetModal(for: window, completionHandler: finish)
            } else {
                panel.begin(completionHandler: finish)
            }
        }

        func webView(_ webView: WKWebView,
                     decidePolicyFor navigationAction: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            // Links that would open a new tab go to the default browser.
            if navigationAction.targetFrame == nil,
               let url = navigationAction.request.url,
               url.scheme == "http" || url.scheme == "https" {
                NSWorkspace.shared.open(url)
                decisionHandler(.cancel)
                return
            }
            decisionHandler(.allow)
        }

        // MARK: - Dropped-file upload bridge

        enum UploadValidation: Equatable {
            case valid(Int64)
            case invalid(String)
        }

        static func validateUploadSize(at fileURL: URL) -> UploadValidation {
            let name = fileURL.lastPathComponent
            guard let attrs = try? FileManager.default.attributesOfItem(atPath: fileURL.path),
                  let sizeNum = attrs[.size] as? NSNumber else {
                return .invalid("无法读取文件: \(name)")
            }
            let size = sizeNum.int64Value
            if size > maxUploadBytes {
                return .invalid("文件过大（超过 50 MiB 限制）: \(name)")
            }
            return .valid(size)
        }

        /// POST each dropped file to the bundled server's /api/upload, then
        /// refresh the page's Sources list (same path as in-page uploads).
        func uploadDroppedFiles(_ urls: [URL], to origin: URL, from webView: WKWebView) {
            for url in urls {
                var isDirectory: ObjCBool = false
                if FileManager.default.fileExists(atPath: url.path, isDirectory: &isDirectory), isDirectory.boolValue {
                    webView.evaluateJavaScript("window.ccodeAttachFolder?.(" + jsStringLiteral(url.path) + ")")
                    continue
                }
                if case .invalid(let message) = Self.validateUploadSize(at: url) {
                    let msgLiteral = jsStringLiteral(message)
                    webView.evaluateJavaScript("(function(){ if (typeof toast === 'function') toast(\(msgLiteral), 'err'); })()")
                    continue
                }
                uploadFile(url, to: origin) { [weak webView] result in
                    switch result {
                    case .uploaded(let filename, let fileId, let payloadJSON):
                        let payloadLiteral = jsStringLiteral(payloadJSON ?? "")
                        let idLiteral = jsStringLiteral(fileId ?? "")
                        let msgLiteral = jsStringLiteral("文件已上传: " + filename)
                        let script = """
                        (function(){
                          var handled = false;
                          if (\(payloadLiteral) && typeof window.ccodeHandleUploadedFile === 'function') {
                            handled = Boolean(window.ccodeHandleUploadedFile(\(payloadLiteral), { source: 'native_drop' }));
                          }
                          if (!handled) {
                            var after = function() {
                              if (\(idLiteral) && typeof selectFile === 'function') selectFile(\(idLiteral));
                              if (typeof toast === 'function') toast(\(msgLiteral), 'ok');
                            };
                            if (typeof loadFiles === 'function') Promise.resolve(loadFiles()).then(after, after);
                            else after();
                          }
                        })()
                        """
                        webView?.evaluateJavaScript(script)
                    case .failed(let reason):
                        let msgLiteral = jsStringLiteral(reason)
                        webView?.evaluateJavaScript("(function(){ if (typeof toast === 'function') toast(\(msgLiteral), 'err'); })()")
                    }
                }
            }
        }

        func attachScreenshot(_ file: URL, in webView: WKWebView) {
            guard let origin = serverOrigin, let current = webView.url,
                  WebViewHub.sameOrigin(current, origin) else {
                try? FileManager.default.removeItem(at: file)
                return
            }
            webView.evaluateJavaScript("window.ensureConversationId?.()") { [weak self, weak webView] value, _ in
                guard let self, let webView, let current = webView.url,
                      WebViewHub.sameOrigin(current, origin), let cid = value as? String, !cid.isEmpty else {
                    try? FileManager.default.removeItem(at: file)
                    return
                }
                self.uploadFile(file, to: origin) { [weak webView] result in
                    try? FileManager.default.removeItem(at: file)
                    guard let webView, let current = webView.url, WebViewHub.sameOrigin(current, origin) else { return }
                    switch result {
                    case .uploaded(let name, let id, let payloadJSON):
                        let arguments = ["cid": cid, "id": id ?? "", "name": name, "payload": payloadJSON ?? ""]
                        let script = """
                            let handled = false;
                            if (payload && typeof window.ccodeHandleUploadedFile === 'function') {
                              handled = Boolean(window.ccodeHandleUploadedFile(payload, { source: 'screenshot', expectedCid: cid }));
                            }
                            if (!handled) {
                              await window.loadFiles?.();
                              if (id && typeof conversationId !== 'undefined' && conversationId === cid) {
                                window.selectFile?.(id);
                              }
                              window.toast?.('已上传截屏：' + name, 'ok');
                            }
                            """
                        webView.callAsyncJavaScript(script, arguments: arguments, in: nil, in: .page, completionHandler: nil)
                    case .failed(let reason):
                        webView.evaluateJavaScript("window.toast?.(" + jsStringLiteral(reason) + ", 'err')")
                    }
                }
            }
        }

        func uploadFile(_ fileURL: URL, to origin: URL,
                        completion: @escaping (UploadResult) -> Void) {
            if case .invalid(let message) = Self.validateUploadSize(at: fileURL) {
                DispatchQueue.main.async { completion(.failed(message)) }
                return
            }
            DispatchQueue.global(qos: .userInitiated).async {
                let boundary = "----CCodeBoundary\(UUID().uuidString)"
                let tempURL = FileManager.default.temporaryDirectory
                    .appendingPathComponent("ccode-upload-\(UUID().uuidString).body")
                let bodySize: Int64
                do {
                    bodySize = try Self.writeMultipartFile(from: fileURL, to: tempURL, boundary: boundary)
                } catch {
                    try? FileManager.default.removeItem(at: tempURL)
                    DispatchQueue.main.async {
                        completion(.failed("上传失败: \(fileURL.lastPathComponent)"))
                    }
                    return
                }

                var request = URLRequest(url: origin.appendingPathComponent("api/upload"))
                request.httpMethod = "POST"
                request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
                request.setValue("\(bodySize)", forHTTPHeaderField: "Content-Length")
                if let token = WebViewHub.shared.authToken, !token.isEmpty {
                    request.setValue(token, forHTTPHeaderField: "X-CCode-Token")
                }

                URLSession.shared.uploadTask(with: request, fromFile: tempURL) { data, response, error in
                    try? FileManager.default.removeItem(at: tempURL)
                    guard error == nil,
                          let http = response as? HTTPURLResponse, http.statusCode == 200,
                          let data,
                          let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                          let name = json["filename"] as? String, !name.isEmpty else {
                        DispatchQueue.main.async {
                            completion(.failed("上传失败: \(fileURL.lastPathComponent)"))
                        }
                        return
                    }
                    let payloadJSON = String(data: data, encoding: .utf8)
                    DispatchQueue.main.async {
                        completion(.uploaded(name: name, id: json["file_id"] as? String, payloadJSON: payloadJSON))
                    }
                }.resume()
            }
        }

        private static func writeMultipartFile(from sourceURL: URL, to destinationURL: URL, boundary: String) throws -> Int64 {
            FileManager.default.createFile(atPath: destinationURL.path, contents: nil)
            let writer = try FileHandle(forWritingTo: destinationURL)
            defer { try? writer.close() }
            let reader = try FileHandle(forReadingFrom: sourceURL)
            defer { try? reader.close() }

            let safeName = sourceURL.lastPathComponent
                .replacingOccurrences(of: "\"", with: "_")
                .replacingOccurrences(of: "\r", with: "_")
                .replacingOccurrences(of: "\n", with: "_")
            var header = Data()
            header.append("--\(boundary)\r\n")
            header.append("Content-Disposition: form-data; name=\"file\"; filename=\"\(safeName)\"\r\n")
            header.append("Content-Type: application/octet-stream\r\n\r\n")
            try writer.write(contentsOf: header)

            var totalBytes = Int64(header.count)
            while true {
                var reachedEOF = false
                try autoreleasepool {
                    guard let chunk = try reader.read(upToCount: 64 * 1024), !chunk.isEmpty else {
                        reachedEOF = true
                        return
                    }
                    totalBytes += Int64(chunk.count)
                    if totalBytes > maxUploadBytes + 4096 {
                        throw CocoaError(.fileReadTooLarge)
                    }
                    try writer.write(contentsOf: chunk)
                }
                if reachedEOF { break }
            }

            var footer = Data()
            footer.append("\r\n--\(boundary)--\r\n")
            try writer.write(contentsOf: footer)
            totalBytes += Int64(footer.count)
            return totalBytes
        }
    }
}

/// JSON-encode a string so it can be embedded safely in evaluateJavaScript.
private func jsStringLiteral(_ value: String) -> String {
    if let data = try? JSONSerialization.data(withJSONObject: [value]),
       let text = String(data: data, encoding: .utf8), text.count >= 2 {
        return String(text.dropFirst().dropLast())  // ["x"] -> "x"
    }
    return "\"\""
}

private extension Data {
    mutating func append(_ string: String) {
        if let bytes = string.data(using: .utf8) { append(bytes) }
    }
}
