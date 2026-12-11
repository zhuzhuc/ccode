// Compile with LaunchState.swift and WebView.swift; uses no backend or API key.
import AppKit
import WebKit
import Foundation

@main
struct NativeStartupRegression {
    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Task { @MainActor in
            do {
                try await stateChecks()
                try await webChecks()
                try backgroundWindowChecks()
                try hygieneChecks()
                print("PASS native startup regression")
                exit(0)
            } catch {
                fputs("FAIL \(error)\n", stderr)
                exit(1)
            }
        }
        app.run()
    }

    enum Failure: Error { case check(String) }

    private final class WindowDelegateFixture: NSObject, NSWindowDelegate {
        var allowClose = false
        func windowShouldClose(_ sender: NSWindow) -> Bool { allowClose }
        func windowWillClose(_ notification: Notification) {}
    }

    @MainActor static func backgroundWindowChecks() throws {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 480, height: 320),
                              styleMask: [.titled, .closable], backing: .buffered, defer: false)
        let original = WindowDelegateFixture()
        window.delegate = original
        let delegate = BackgroundWindowDelegate()
        var hiddenWindow: NSWindow?
        delegate.attach(to: window) { hiddenWindow = $0 }
        try check(window.delegate === delegate, "Background close delegate was not installed")
        let forwarded = #selector(NSWindowDelegate.windowWillClose(_:))
        try check(delegate.responds(to: forwarded) && delegate.forwardingTarget(for: forwarded) as? NSObject === original,
                  "SwiftUI window delegate callbacks were lost")
        try check(!delegate.windowShouldClose(window) && hiddenWindow == nil, "Original close veto was ignored")
        original.allowClose = true
        window.performClose(nil)
        try check(hiddenWindow === window && !window.isVisible, "Closing did not retain and hide the window")
        delegate.attach(to: window, onHide: nil)
        try check(window.delegate === original, "Original delegate was not restored")
        print("PASS background window close and delegate forwarding")
    }
    @MainActor static func check(_ value: Bool, _ message: String) throws {
        if !value { throw Failure.check(message) }
    }
    @MainActor static func wait(_ predicate: @MainActor () -> Bool, _ message: String) async throws {
        let deadline = Date().addingTimeInterval(10)
        while !predicate() {
            if Date() > deadline { throw Failure.check(message) }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
    }

    @MainActor static func stateChecks() async throws {
        let mixed = StartupScreen(phase: .failed("service"), logs: [], pageFailure: "page")
        try check(!mixed.retriesPage, "A failed service must take priority over a page error")
        let page = StartupScreen(phase: .running(URL(fileURLWithPath: "/")), logs: [], pageFailure: "page")
        try check(page.retriesPage, "A healthy service must retry the page")
        let server = ServerProcess()
        server.beginRetry(after: "first failure")
        server.beginRetry(after: "second failure")
        try check(server.previousFailure == "second failure" && server.logs.isEmpty, "Retry history is stale")
        let state = LaunchState()
        let first = UUID()
        state.beginPage(first, timeout: 0.02)
        try await wait({ state.pageError != nil }, "Page watchdog did not time out")
        try check(!state.pageReady, "Timeout cannot mark the page ready")
        let second = UUID()
        state.beginPage(second, timeout: 0.02)
        state.ready(first)
        try check(!state.pageReady, "Stale navigation dismissed a newer loading screen")
        state.ready(second)
        try await Task.sleep(nanoseconds: 50_000_000)
        try check(state.pageReady && state.pageError == nil, "Ready did not cancel its watchdog")
        let reload = UUID()
        state.beginPage(reload, timeout: 0.02)
        try check(state.pageReady, "Healthy reload unnecessarily hides the previous page")
        state.failed(reload, message: "fixture error")
        try check(!state.pageReady && state.pageError == "fixture error", "Failure state is missing")
        state.stop()
        state.ready(reload)
        try check(!state.pageReady, "Callback survived view teardown")
        let missingNavigation = LaunchState()
        missingNavigation.ensurePageStarted(timeout: 0.01)
        try await wait({ missingNavigation.pageError != nil }, "Missing didStart left startup waiting forever")
        missingNavigation.stop()
        print("PASS timeout, retry tokens, healthy reload and teardown")
    }

    @MainActor static func webChecks() async throws {
        let configuration = WKWebViewConfiguration()
        let terminalMessages = TerminalMessageCounter()
        let content = configuration.userContentController
        content.add(terminalMessages, contentWorld: .defaultClient, name: "terminalDirectory")
        content.addUserScript(WKUserScript(source: WebView.terminalDirectoryScript,
            injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: .defaultClient))
        let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 900, height: 650), configuration: configuration)
        let coordinator = WebView.Coordinator()
        web.navigationDelegate = coordinator
        let state = LaunchState()
        var starts = 0
        coordinator.onStarted = { starts += 1; state.beginPage($0, timeout: 8) }
        coordinator.onLoaded = { state.ready($0) }
        coordinator.onFailed = { state.failed($0, message: $1) }
        coordinator.preparationScript = "document.body.classList.add('theme-dark'); window.fixturePrepared = true;"
        web.loadHTMLString("""
            <html><body><textarea id='userInput'>one two</textarea><h1 id='workspaceThreadTitle'>Fixture</h1>
            <button id='termCwd' data-directory='/tmp'>/tmp</button>
            <button id='finder' data-mac-terminal-action='finder' hidden>Finder</button>
            </body></html>
            """, baseURL: URL(string:"http://127.0.0.1"))
        try await wait({ state.pageReady || state.pageError != nil }, "WebKit never finished preparation")
        try check(state.pageReady, "Valid page failed: \(state.pageError ?? "unknown")")
        let prepared = try await web.evaluateJavaScript("window.fixturePrepared === true && document.body.classList.contains('theme-dark')") as? Bool
        try check(prepared == true, "Readiness fired before theme/identity preparation")
        print("PASS real WebKit prepares the theme before revealing the page")

        let directoryButton = try await web.evaluateJavaScript("""
            const finder = document.getElementById('finder');
            finder.click();
            !finder.hidden && !window.webkit?.messageHandlers?.terminalDirectory;
            """) as? Bool
        try await Task.sleep(nanoseconds: 50_000_000)
        try check(directoryButton == true, "Directory action is missing or leaked into the page world")
        try check(terminalMessages.count == 0, "Synthetic click reached the native directory handler")
        print("PASS directory action is isolated and requires a user click")

        _ = try await web.evaluateJavaScript("""
            const input = document.getElementById('userInput');
            input.setSelectionRange(4, 7);
            window.draftEdits = 0;
            input.addEventListener('input', () => window.draftEdits++);
            """)
        let draft = "quoted \"text\" and\n新的一行"
        let wrongOrigin = try await web.callAsyncJavaScript(WebViewHub.insertDraftScript,
            arguments: ["draft": draft, "expectedOrigin": "http://127.0.0.1:9001"],
            in: nil, contentWorld: .defaultClient) as? Bool
        try check(wrongOrigin == false, "Clipboard draft crossed the workspace origin boundary")
        let inserted = try await web.callAsyncJavaScript(WebViewHub.insertDraftScript,
            arguments: ["draft": draft, "expectedOrigin": "http://127.0.0.1"],
            in: nil, contentWorld: .defaultClient) as? Bool
        let updatedDraft = try await web.evaluateJavaScript("document.getElementById('userInput').value") as? String
        let editCount = try await web.evaluateJavaScript("window.draftEdits") as? Int
        try check(inserted == true && updatedDraft == "one " + draft && editCount == 1,
                  "Clipboard draft did not replace the selection as a single edit")
        print("PASS clipboard drafts honor the workspace origin and preserve text")

        web.loadHTMLString("<html><body>Error page without workspace</body></html>", baseURL: URL(string:"http://127.0.0.1"))
        try await wait({ state.pageError != nil }, "Missing workspace did not report failure")
        try check(!state.pageReady, "An incomplete page was marked ready")
        coordinator.preparationScript = "throw new Error('fixture preparation failure');"
        let previousStarts = starts
        web.loadHTMLString("<html><body><input id='userInput'></body></html>", baseURL: URL(string:"http://127.0.0.1"))
        try await wait({ starts > previousStarts }, "Retry did not begin a new navigation")
        try await wait({ state.pageError != nil }, "Preparation exception was swallowed")
        try check(!state.pageReady, "Preparation failure revealed an uninitialized page")
        print("PASS incomplete documents and JavaScript initialization errors stay recoverable")

        coordinator.preparationScript = "window.fixturePrepared = true;"
        web.loadHTMLString("<html><body><input id='userInput'></body></html>", baseURL: URL(string:"http://127.0.0.1"))
        try await wait({ state.pageReady }, "Retry did not load successfully")
        coordinator.webViewWebContentProcessDidTerminate(web)
        try check(!state.pageReady && state.pageError != nil, "Web process loss was not surfaced")
        WebView.dismantleNSView(web, coordinator: coordinator)
        state.stop()
        try check(web.navigationDelegate == nil, "Native teardown retained its delegate")
        print("PASS retry, web process failure and native delegate cleanup")
    }

    final class TerminalMessageCounter: NSObject, WKScriptMessageHandler {
        private(set) var count = 0

        func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
            count += 1
        }
    }

    @MainActor static func hygieneChecks() throws {
        // WeakScriptMessageHandler must not retain Coordinator across WKUserContentController registration.
        let controller = WKUserContentController()
        weak var weakCoord: WebView.Coordinator?
        autoreleasepool {
            let transient = WebView.Coordinator()
            weakCoord = transient
            controller.add(WeakScriptMessageHandler(transient), name: "themeChanged")
        }
        controller.removeScriptMessageHandler(forName: "themeChanged")
        try check(weakCoord == nil, "WKUserContentController leaked Coordinator")

        // Theme sync must update isDark without clobbering 'system' or 'codex'.
        let suiteName = "ai.ccode.regression.\(UUID().uuidString)"
        guard let defaults = UserDefaults(suiteName: suiteName) else {
            throw Failure.check("Could not create isolated UserDefaults suite")
        }
        defer { defaults.removePersistentDomain(forName: suiteName) }

        defaults.set("system", forKey: "ccode_theme_v4")
        WebView.Coordinator.syncReportedTheme(isDark: false, defaults: defaults)
        try check(WebViewHub.shared.isDark == false, "isDark did not update under system theme")
        try check(defaults.string(forKey: "ccode_theme_v4") == "system", "themeChanged clobbered 'system' preference")

        defaults.set("codex", forKey: "ccode_theme_v4")
        WebView.Coordinator.syncReportedTheme(isDark: true, defaults: defaults)
        try check(WebViewHub.shared.isDark == true, "isDark did not update under codex theme")
        try check(defaults.string(forKey: "ccode_theme_v4") == "codex", "themeChanged clobbered 'codex' preference")

        defaults.set("light", forKey: "ccode_theme_v4")
        WebView.Coordinator.syncReportedTheme(isDark: true, defaults: defaults)
        try check(defaults.string(forKey: "ccode_theme_v4") == "dark", "Explicit theme toggle did not persist")

        WebView.Coordinator.syncReportedTheme(isDark: false, preference: "system", defaults: defaults)
        try check(defaults.string(forKey: "ccode_theme_v4") == "system", "Explicit system preference was lost")
        WebView.Coordinator.syncReportedTheme(isDark: false, preference: "light", defaults: defaults)
        try check(defaults.string(forKey: "ccode_theme_v4") == "light", "Same-brightness theme change was lost")

        // Same-origin helper must preserve matching origin and reject port mismatches.
        try check(WebViewHub.sameOrigin(URL(string: "http://127.0.0.1:8765/?client=macos")!,
                                        URL(string: "http://127.0.0.1:8765/")!), "Same origin rejected")
        try check(!WebViewHub.sameOrigin(URL(string: "http://127.0.0.1:8765/")!,
                                         URL(string: "http://127.0.0.1:9000/")!), "Different port treated as same origin")

        // Oversize (>50 MiB) sparse file must fail fast before reading contents.
        let tempURL = FileManager.default.temporaryDirectory.appendingPathComponent("ccode-oversize-\(UUID().uuidString).bin")
        FileManager.default.createFile(atPath: tempURL.path, contents: nil)
        defer { try? FileManager.default.removeItem(at: tempURL) }
        let handle = try FileHandle(forWritingTo: tempURL)
        try handle.truncate(atOffset: UInt64(WebView.Coordinator.maxUploadBytes + 1))
        try handle.close()
        if case .valid = WebView.Coordinator.validateUploadSize(at: tempURL) {
            throw Failure.check("Oversize upload (>50 MiB) was not rejected")
        }
        print("PASS weak message handler, theme preservation, same-origin check and 50 MiB upload guard")
    }
}
