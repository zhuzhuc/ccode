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

/// Process-wide handle so menu commands can reach the live web view.
final class WebViewHub: ObservableObject {
    @Published var threadTitle = "新对话"
    @Published var isDark = true
    static let shared = WebViewHub()

    weak var webView: WKWebView?

    private init() {}

    var isLoaded: Bool { webView != nil }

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

    private static let messageHandlerNames = ["threadTitle", "themeChanged", "chooseFolder"]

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
        webView.navigationDelegate = context.coordinator
        webView.uiDelegate = context.coordinator
        webView.allowsMagnification = false
        // Keep the native window feeling: no text-selection cursor artefacts.
        webView.setValue(false, forKey: "drawsBackground")
        WebViewHub.shared.webView = webView

        if let origin = serverOrigin {
            webView.onFilesDropped = { [weak webView, weak coordinator = context.coordinator] urls in
                guard let webView, let coordinator else { return }
                coordinator.uploadDroppedFiles(urls, to: origin, from: webView)
            }
        }

        webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData,
                                timeoutInterval: 30))
        return webView
    }

    func updateNSView(_ nsView: WKWebView, context: Context) {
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
        nsView.stopLoading()
        nsView.navigationDelegate = nil
        nsView.uiDelegate = nil
        for name in Self.messageHandlerNames {
            nsView.configuration.userContentController.removeScriptMessageHandler(forName: name)
        }
        if WebViewHub.shared.webView === nsView { WebViewHub.shared.webView = nil }
    }

    func makeCoordinator() -> Coordinator {
        let coordinator = Coordinator()
        coordinator.preparationScript = preparationScript
        coordinator.onStarted = onStarted
        coordinator.onLoaded = onLoaded
        coordinator.onFailed = onFailed
        return coordinator
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        static let maxUploadBytes: Int64 = 50 * 1024 * 1024

        enum UploadResult: Equatable {
            case uploaded(String)
            case failed(String)
        }

        static func syncReportedTheme(isDark dark: Bool, defaults: UserDefaults = .standard) {
            WebViewHub.shared.isDark = dark
            let current = defaults.string(forKey: "ccode_theme_v4")
            if current != "system" && current != "codex" {
                defaults.set(dark ? "dark" : "light", forKey: "ccode_theme_v4")
            }
        }

        func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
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
            if message.name == "themeChanged", let dark = message.body as? Bool {
                Self.syncReportedTheme(isDark: dark)
                return
            }
            guard message.name == "threadTitle", let title = message.body as? String else { return }
            WebViewHub.shared.threadTitle = String(title.prefix(200))
        }

        var preparationScript = ""
        var onStarted: ((UUID) -> Void)?
        var onLoaded: ((UUID) -> Void)?
        var onFailed: ((UUID, String) -> Void)?
        private var navigation: WKNavigation?
        private var attempt = UUID()

        func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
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
            const syncTheme = () => window.webkit?.messageHandlers?.themeChanged?.postMessage(document.body.classList.contains('theme-dark'));
            window.__ccodeThemeObserver = new MutationObserver(syncTheme);
            window.__ccodeThemeObserver.observe(document.body, {attributes:true,attributeFilter:['class']});
            syncTheme();
            await new Promise(resolve => {
              const fallback = setTimeout(resolve, 100);
              requestAnimationFrame(() => requestAnimationFrame(() => { clearTimeout(fallback); resolve(); }));
            });
            return true;
            """
            webView.callAsyncJavaScript(script, arguments: [:], in: nil, in: .page) { [weak self] result in
                guard let self, self.attempt == token else { return }
                switch result {
                case .success: self.onLoaded?(token)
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
                    let message: String
                    let kind: String
                    switch result {
                    case .uploaded(let filename):
                        message = "文件已上传: " + filename
                        kind = "ok"
                    case .failed(let reason):
                        message = reason
                        kind = "err"
                    }
                    let msgLiteral = jsStringLiteral(message)
                    let kindLiteral = jsStringLiteral(kind)
                    let script = """
                    (function(){ if (\(kindLiteral) === 'ok' && typeof loadFiles === 'function') loadFiles();
                    if (typeof toast === 'function') toast(\(msgLiteral), \(kindLiteral)); })()
                    """
                    webView?.evaluateJavaScript(script)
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
                    DispatchQueue.main.async {
                        completion(.uploaded(name))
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
