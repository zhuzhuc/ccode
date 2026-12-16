import AppKit
import Darwin
import Network
import SwiftUI

struct DesktopControlView: View {
    struct Workspace {
        let revealProject: () -> Void
        let openDataDirectory: () -> Bool
        let insertDraft: (String) async throws -> Void
        let service: AnyView
    }

    var workspace: Workspace? = nil
    @State private var page = Page.overview
    @State private var resources = DesktopResources.read()
    @State private var network = DesktopNetwork()
    @State private var apps: [NSRunningApplication] = []
    @State private var appQuery = ""
    @State private var pendingQuit: NSRunningApplication?
    @State private var clipboard = ""
    @State private var feedback = ""

    private enum Page: String, CaseIterable, Identifiable {
        case overview = "概览", apps = "应用", network = "网络", clipboard = "剪贴板", service = "本地服务"
        var id: Self { self }

        var icon: String {
            switch self {
            case .overview: return "gauge.with.dots.needle.50percent"
            case .apps: return "macwindow.on.rectangle"
            case .network: return "network"
            case .clipboard: return "clipboard"
            case .service: return "server.rack"
            }
        }
    }

    var body: some View {
        NavigationSplitView {
            VStack(spacing: 3) {
                ForEach(Page.allCases.filter { $0 != .service || workspace != nil }) { item in
                    Button { page = item } label: {
                        HStack(spacing: 8) {
                            Image(systemName: item.icon).frame(width: 17)
                            Text(item.rawValue)
                            Spacer(minLength: 0)
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .foregroundStyle(page == item ? Color.accentColor : .primary)
                        .background(page == item ? Color.accentColor.opacity(0.15) : .clear,
                                    in: RoundedRectangle(cornerRadius: 6))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(page == item ? .isSelected : [])
                }
                Spacer()
            }
            .padding(10)
            .navigationSplitViewColumnWidth(min: 142, ideal: 155, max: 200)
        } detail: {
            VStack(spacing: 0) {
                switch page {
                case .overview: overview
                case .apps: applications
                case .network: networkDetails
                case .clipboard: clipboardEditor
                case .service: workspace?.service
                }
                if !feedback.isEmpty {
                    Divider()
                    Text(feedback)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(12)
                }
            }
            .navigationTitle(page.rawValue)
        }
        .frame(minWidth: 670, minHeight: 430)
        .onChange(of: page) { _, _ in feedback = "" }
        .onReceive(NSWorkspace.shared.publisher(for: \.runningApplications)) { running in
            apps = running.filter { $0.activationPolicy == .regular && !$0.isTerminated }
                .sorted { name(of: $0).localizedStandardCompare(name(of: $1)) == .orderedAscending }
        }
        .task {
            while !Task.isCancelled {
                resources = DesktopResources.read()
                try? await Task.sleep(for: .seconds(5))
            }
        }
        .task {
            for await update in DesktopNetwork.updates() {
                network = update
            }
        }
    }

    private var overview: some View {
        Form {
            Section("这台 Mac") {
                LabeledContent("系统", value: ProcessInfo.processInfo.operatingSystemVersionString)
                LabeledContent("运行时间", value: resources.uptime)
                LabeledContent("CPU 负载（1 分钟）", value: resources.load)
                LabeledContent("物理内存", value: resources.memory)
                LabeledContent("用户磁盘可用空间", value: resources.storage)
            }
            Section("桌面快捷操作") {
                HStack {
                    Button("活动监视器", systemImage: "waveform.path.ecg") {
                        openSystemApp("com.apple.ActivityMonitor")
                    }
                    Button("调度中心", systemImage: "rectangle.3.group") {
                        openSystemApp("com.apple.exposelauncher")
                    }
                }
                HStack {
                    if let workspace {
                        Button("在 Finder 中显示项目", systemImage: "folder", action: workspace.revealProject)
                        Button("本地数据目录", systemImage: "externaldrive") {
                            if !workspace.openDataDirectory() { feedback = "无法打开本地数据目录。" }
                        }
                    } else {
                        Button("在 Finder 中打开文件夹…", systemImage: "folder") { chooseFolder() }
                        Button("在终端中打开文件夹…", systemImage: "terminal") { chooseFolder(inTerminal: true) }
                    }
                }
            }
        }
        .formStyle(.grouped)
    }

    private var applications: some View {
        let filtered = apps.filter { app in
            appQuery.isEmpty || name(of: app).localizedStandardContains(appQuery) ||
                String(app.processIdentifier).contains(appQuery)
        }
        return VStack(spacing: 0) {
            TextField("按应用名称或 PID 查找", text: $appQuery)
                .textFieldStyle(.roundedBorder)
                .padding()
            if filtered.isEmpty {
                ContentUnavailableView("没有符合条件的应用", systemImage: "magnifyingglass")
            } else {
                List(filtered, id: \.processIdentifier) { app in
                    HStack {
                        if let icon = app.icon {
                            Image(nsImage: icon).resizable().frame(width: 28, height: 28)
                                .accessibilityHidden(true)
                        }
                        VStack(alignment: .leading, spacing: 2) {
                            Text(name(of: app))
                            Text("PID \(app.processIdentifier, format: .number.grouping(.never))")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                        Spacer()
                        Button("切换") {
                            if !app.activate() { feedback = "无法切换到\(name(of: app))。" }
                        }
                        .buttonStyle(.bordered)
                        Button("退出…") { pendingQuit = app }
                            .buttonStyle(.bordered)
                            .disabled(app == NSRunningApplication.current || app.bundleIdentifier == "com.apple.finder")
                    }
                    .padding(.vertical, 3)
                }
            }
        }
        .confirmationDialog("退出应用？", isPresented: Binding(
            get: { pendingQuit != nil }, set: { if !$0 { pendingQuit = nil } }
        ), presenting: pendingQuit) { app in
            Button("退出\(name(of: app))", role: .destructive) {
                if !app.isTerminated && !app.terminate() { feedback = "无法退出\(name(of: app))。" }
            }
        } message: { _ in
            Text("应用可在退出前提示保存文稿。")
        }
    }

    private var networkDetails: some View {
        Form {
            Section("系统网络路径") {
                LabeledContent("状态", value: network.status)
                LabeledContent("连接方式", value: network.transport)
                LabeledContent("IPv4 / IPv6", value: network.protocols)
            }
            Section("本机接口地址") {
                if network.addresses.isEmpty { Text("无可用地址").foregroundStyle(.secondary) }
                ForEach(network.addresses) { address in
                    LabeledContent(address.interface) {
                        Text(address.value).monospaced().textSelection(.enabled)
                    }
                }
            }
        }
        .formStyle(.grouped)
    }

    private var clipboardEditor: some View {
        VStack(alignment: .leading, spacing: 12) {
            TextEditor(text: $clipboard)
                .font(.body.monospaced())
                .accessibilityLabel("剪贴板文本")
                .border(.quaternary)
            HStack {
                Button("读取剪贴板") {
                    if let value = NSPasteboard.general.string(forType: .string) {
                        clipboard = value
                        feedback = "已读取文本。"
                    } else { feedback = "剪贴板中没有文本。" }
                }
                Button("写入剪贴板") {
                    NSPasteboard.general.clearContents()
                    feedback = NSPasteboard.general.setString(clipboard, forType: .string) ? "已写入文本。" : "剪贴板写入失败。"
                }
                Spacer()
                if let workspace {
                    Button("插入对话输入框") {
                        Task {
                            do {
                                try await workspace.insertDraft(clipboard)
                                feedback = "已插入对话草稿。"
                            } catch { feedback = error.localizedDescription }
                        }
                    }
                    .disabled(clipboard.isEmpty)
                }
            }
        }
        .padding()
    }

    private func chooseFolder(inTerminal: Bool = false) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.begin { result in
            guard result == .OK, let directory = panel.url else { return }
            let workspace = NSWorkspace.shared
            if inTerminal {
                guard let terminal = workspace.urlForApplication(withBundleIdentifier: "com.apple.Terminal") else {
                    feedback = "找不到系统终端。"
                    return
                }
                workspace.open([directory], withApplicationAt: terminal, configuration: .init()) { _, error in
                    if let error { DispatchQueue.main.async { feedback = error.localizedDescription } }
                }
            } else if !workspace.open(directory) {
                feedback = "无法打开所选文件夹。"
            }
        }
    }

    private func name(of app: NSRunningApplication) -> String {
        app.localizedName ?? app.bundleIdentifier ?? "未知应用"
    }

    private func openSystemApp(_ bundleID: String) {
        let workspace = NSWorkspace.shared
        guard let url = workspace.urlForApplication(withBundleIdentifier: bundleID) else {
            feedback = "找不到该系统应用。"
            return
        }
        workspace.openApplication(at: url, configuration: .init()) { _, error in
            if let error { DispatchQueue.main.async { feedback = error.localizedDescription } }
        }
    }
}

private struct DesktopResources {
    var uptime: String
    var load: String
    var memory: String
    var storage: String

    static func read() -> Self {
        let info = ProcessInfo.processInfo
        let disk = try? FileManager.default.homeDirectoryForCurrentUser.resourceValues(forKeys: [.volumeAvailableCapacityKey])
        var average: Double = 0
        let load = getloadavg(&average, 1) == 1 ? average.formatted(.number.precision(.fractionLength(2))) : "—"
        let formatter = DateComponentsFormatter()
        formatter.allowedUnits = [.day, .hour, .minute]
        formatter.unitsStyle = .short
        return Self(
            uptime: formatter.string(from: info.systemUptime) ?? "—",
            load: load,
            memory: ByteCountFormatter.string(fromByteCount: Int64(info.physicalMemory), countStyle: .memory),
            storage: disk?.volumeAvailableCapacity.map {
                ByteCountFormatter.string(fromByteCount: Int64($0), countStyle: .file)
            } ?? "—"
        )
    }
}

private struct DesktopNetwork {
    struct Address: Identifiable {
        let interface: String
        let value: String
        var id: String { "\(interface)/\(value)" }
    }

    var status = "正在读取…"
    var transport = "—"
    var protocols = "—"
    var addresses: [Address] = []

    static func updates() -> AsyncStream<Self> {
        AsyncStream(bufferingPolicy: .bufferingNewest(1)) { continuation in
            let monitor = NWPathMonitor()
            monitor.pathUpdateHandler = { path in
                let status: String
                switch path.status {
                case .satisfied: status = "路径可用"
                case .unsatisfied: status = "路径不可用"
                case .requiresConnection: status = "等待连接"
                @unknown default: status = "未知"
                }
                let interfaces: [(NWInterface.InterfaceType, String)] = [
                    (.wifi, "Wi‑Fi"), (.wiredEthernet, "以太网"), (.cellular, "蜂窝网络"), (.other, "其他")
                ]
                let transport = interfaces.filter { path.usesInterfaceType($0.0) }.map(\.1).joined(separator: "、")
                let protocols = [(path.supportsIPv4, "IPv4"), (path.supportsIPv6, "IPv6")]
                    .filter(\.0).map(\.1).joined(separator: " / ")
                continuation.yield(Self(status: status, transport: transport.isEmpty ? "—" : transport,
                                        protocols: protocols.isEmpty ? "—" : protocols, addresses: localAddresses()))
            }
            continuation.onTermination = { _ in monitor.cancel() }
            monitor.start(queue: DispatchQueue(label: "ai.ccode.desktop-network"))
        }
    }

    private static func localAddresses() -> [Address] {
        var list: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&list) == 0, let list else { return [] }
        defer { freeifaddrs(list) }
        var addresses: [Address] = []
        var seen = Set<String>()
        for entry in sequence(first: list, next: { $0.pointee.ifa_next }) {
            let info = entry.pointee
            guard info.ifa_flags & UInt32(IFF_UP) != 0, info.ifa_flags & UInt32(IFF_LOOPBACK) == 0,
                  let socket = info.ifa_addr,
                  socket.pointee.sa_family == AF_INET || socket.pointee.sa_family == AF_INET6 else { continue }
            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            let length = socklen_t(socket.pointee.sa_len)
            if getnameinfo(socket, length, &host, socklen_t(host.count), nil, 0, NI_NUMERICHOST) == 0 {
                let address = Address(interface: String(cString: info.ifa_name), value: String(cString: host))
                if seen.insert(address.id).inserted { addresses.append(address) }
            }
        }
        return addresses.sorted { $0.id.localizedStandardCompare($1.id) == .orderedAscending }
    }
}

// MARK: - Always-On-Top Native Floating Computer Use PiP Mini-Window + Screen Cursor Ring

@MainActor
final class ComputerHudModel: ObservableObject {
    @Published var visible = false
    @Published var active = false
    @Published var collapsed = false
    @Published var state = "idle"
    @Published var stateLabel = "待命"
    @Published var appName = "Computer Use"
    @Published var windowTitle = ""
    @Published var step = "准备接管桌面操作…"
    @Published var previewImage: NSImage?
    @Published var previewWidth = 0
    @Published var previewHeight = 0
    @Published var cursorRelX: Double?
    @Published var cursorRelY: Double?
    @Published var cursorScreenX: Int?
    @Published var cursorScreenY: Int?
    @Published var cursorTag = ""
    @Published var cursorRippleTick = 0
    @Published var emergencyStopped = false
    @Published var conversationId = "default"
    @Published var approvalToken = ""
    @Published var approvalAction = ""
    @Published var approvalScope = ""
    @Published var approvalPurpose = ""
    @Published var approvalHighRisk = false

    var hasPendingApproval: Bool {
        !approvalToken.isEmpty
    }

    var isPaused: Bool {
        state.hasPrefix("paused") || state == "awaiting_user_auth"
    }
}

@MainActor
final class ComputerHudPanelController {
    static let shared = ComputerHudPanelController()

    private let model = ComputerHudModel()
    private var panel: NSPanel?
    private var hostingView: NSHostingView<ComputerHudView>?
    private var serverOrigin: URL?
    private var authToken: String?
    private var lastPreviewKey = ""
    private var lastCursorSeq = 0
    private var previewTask: Task<Void, Never>?

    private var ringPanel: NSPanel?
    private var ringHideWork: DispatchWorkItem?

    private init() {}

    func update(payload: [String: Any], serverOrigin: URL?, authToken: String?) {
        self.serverOrigin = serverOrigin
        self.authToken = authToken

        let visible = payload["visible"] as? Bool ?? false
        model.visible = visible
        model.active = payload["active"] as? Bool ?? false
        if let col = payload["collapsed"] as? Bool { model.collapsed = col }
        model.state = payload["state"] as? String ?? "idle"
        model.stateLabel = payload["stateLabel"] as? String ?? "待命"
        model.appName = payload["app"] as? String ?? "Computer Use"
        model.windowTitle = payload["windowTitle"] as? String ?? ""
        model.step = payload["step"] as? String ?? ""
        model.previewWidth = (payload["previewWidth"] as? NSNumber)?.intValue ?? 0
        model.previewHeight = (payload["previewHeight"] as? NSNumber)?.intValue ?? 0
        model.emergencyStopped = payload["emergencyStopped"] as? Bool ?? false
        if let cid = payload["conversationId"] as? String, !cid.isEmpty {
            model.conversationId = cid
        }

        if let cur = payload["cursor"] as? [String: Any],
           let relX = (cur["rel_x"] as? NSNumber)?.doubleValue,
           let relY = (cur["rel_y"] as? NSNumber)?.doubleValue {
            model.cursorRelX = min(max(relX, 0.02), 0.98)
            model.cursorRelY = min(max(relY, 0.02), 0.98)
            model.cursorScreenX = (cur["x"] as? NSNumber).map { Int($0.doubleValue.rounded()) }
            model.cursorScreenY = (cur["y"] as? NSNumber).map { Int($0.doubleValue.rounded()) }
            let act = cur["action"] as? String ?? "move"
            let lbl = (cur["label"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let actText: String
            switch act {
            case "click", "visual_click": actText = "点击"
            case "type_text": actText = "输入"
            case "scroll": actText = "滚动"
            case "drag_drop": actText = "拖放"
            case "preview": actText = "观察"
            default: actText = "移动"
            }
            model.cursorTag = (!lbl.isEmpty && lbl != actText) ? "\(actText) · \(String(lbl.prefix(16)))" : actText
            let seq = (cur["seq"] as? NSNumber)?.intValue ?? 0
            if seq > 0 && seq != lastCursorSeq {
                lastCursorSeq = seq
                if act != "preview" {
                    model.cursorRippleTick &+= 1
                    if let sx = (cur["x"] as? NSNumber)?.doubleValue,
                       let sy = (cur["y"] as? NSNumber)?.doubleValue {
                        flashScreenCursorRing(cgX: sx, cgY: sy)
                    }
                }
            }
        } else if !model.active && model.state == "idle" {
            model.cursorRelX = nil
            model.cursorRelY = nil
            model.cursorScreenX = nil
            model.cursorScreenY = nil
            model.cursorTag = ""
        }

        if let ap = payload["pendingApproval"] as? [String: Any],
           let tok = ap["token"] as? String, !tok.isEmpty {
            model.approvalToken = tok
            model.approvalAction = ap["action"] as? String ?? ""
            model.approvalScope = ap["scope"] as? String ?? ""
            model.approvalPurpose = ap["purpose"] as? String ?? ""
            model.approvalHighRisk = ap["requiresExtraConfirm"] as? Bool ?? false
            model.collapsed = false
        } else {
            model.approvalToken = ""
            model.approvalAction = ""
            model.approvalScope = ""
            model.approvalPurpose = ""
            model.approvalHighRisk = false
        }

        let previewPath = payload["previewUrl"] as? String ?? ""
        let previewTs = (payload["previewTs"] as? NSNumber)?.doubleValue ?? 0
        if !previewPath.isEmpty {
            let key = "\(previewPath)#\(Int(previewTs))"
            if key != lastPreviewKey {
                lastPreviewKey = key
                fetchPreviewImage(path: previewPath, ts: previewTs)
            }
        } else if !model.active && model.state == "idle" {
            lastPreviewKey = ""
            model.previewImage = nil
        }

        if visible {
            showPanel()
        } else {
            panel?.orderOut(nil)
        }
    }

    private func showPanel() {
        if panel == nil {
            let view = ComputerHudView(
                model: model,
                onToggleCollapse: { [weak self] in
                    guard let self else { return }
                    self.model.collapsed.toggle()
                    self.resizePanelForState()
                },
                onOpenRightPanel: {
                    NSApp.activate(ignoringOtherApps: true)
                    WebViewHub.shared.webView?.window?.makeKeyAndOrderFront(nil)
                    WebViewHub.shared.evaluate("window.ccodeShowComputer?.(); window.ccodeRefreshComputerPanel?.(false);")
                },
                onClose: { [weak self] in
                    self?.model.visible = false
                    self?.panel?.orderOut(nil)
                    WebViewHub.shared.evaluate("window.ccodeComputerHudHide?.();")
                },
                onRefresh: { [weak self] in self?.postComputerAction("preview") },
                onTogglePause: { [weak self] in
                    guard let self else { return }
                    self.postComputerAction(self.model.isPaused ? "resume" : "pause")
                },
                onTakeover: { [weak self] in self?.postComputerAction("takeover") },
                onEmergency: { [weak self] in
                    guard let self else { return }
                    if self.model.emergencyStopped {
                        self.postComputerAction("emergency-stop/reset")
                    } else {
                        self.postComputerAction("emergency-stop", extra: ["reason": "点击原生悬浮小窗急停按钮"])
                    }
                },
                onApprovalDecision: { [weak self] decision in
                    guard let self else { return }
                    let token = self.model.approvalToken
                    guard !token.isEmpty else { return }
                    if decision != "deny" && (self.model.approvalHighRisk || self.model.approvalAction == "visual_click") {
                        NSApp.activate(ignoringOtherApps: true)
                        WebViewHub.shared.webView?.window?.makeKeyAndOrderFront(nil)
                        WebViewHub.shared.evaluate("window.ccodeShowComputer?.(); window.ccodeRefreshComputerPanel?.(false);")
                        return
                    }
                    self.model.approvalToken = ""
                    self.resizePanelForState()
                    self.postComputerAction("approval", extra: [
                        "token": token,
                        "decision": decision,
                        "extra_confirmed": false
                    ])
                }
            )
            let hosting = NSHostingView(rootView: view)
            hosting.wantsLayer = true
            hosting.layer?.backgroundColor = NSColor.clear.cgColor
            self.hostingView = hosting

            let size = NSSize(width: 328, height: 274)
            let screenFrame = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
            let origin = NSPoint(x: screenFrame.maxX - size.width - 20, y: screenFrame.minY + 24)
            let p = NSPanel(
                contentRect: NSRect(origin: origin, size: size),
                styleMask: [.nonactivatingPanel, .borderless, .utilityWindow],
                backing: .buffered,
                defer: false
            )
            p.contentView = hosting
            p.isFloatingPanel = true
            p.level = .floating
            p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
            p.hidesOnDeactivate = false
            p.isOpaque = false
            p.backgroundColor = .clear
            p.hasShadow = true
            p.isMovableByWindowBackground = true
            p.becomesKeyOnlyIfNeeded = true
            self.panel = p
        }
        resizePanelForState()
        panel?.orderFrontRegardless()
    }

    private func resizePanelForState() {
        guard let panel else { return }
        let targetHeight: CGFloat = model.collapsed ? 46 : (model.hasPendingApproval ? 360 : 274)
        let targetSize = model.collapsed ? NSSize(width: 260, height: targetHeight) : NSSize(width: 328, height: targetHeight)
        var frame = panel.frame
        if abs(frame.width - targetSize.width) > 1 || abs(frame.height - targetSize.height) > 1 {
            let topY = frame.maxY
            let rightX = frame.maxX
            frame.size = targetSize
            frame.origin.x = rightX - targetSize.width
            frame.origin.y = topY - targetSize.height
            panel.setFrame(frame, display: true, animate: true)
        }
    }

    private func fetchPreviewImage(path: String, ts: Double) {
        guard let origin = serverOrigin else { return }
        let cleaned = path.hasPrefix("/") ? String(path.dropFirst()) : path
        var comps = URLComponents(url: origin.appendingPathComponent(cleaned), resolvingAgainstBaseURL: false)
        comps?.queryItems = [URLQueryItem(name: "t", value: String(Int(ts)))]
        guard let url = comps?.url else { return }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 8)
        if let token = authToken, !token.isEmpty {
            req.setValue(token, forHTTPHeaderField: "X-CCode-Token")
        }
        previewTask?.cancel()
        previewTask = Task {
            guard let (data, resp) = try? await URLSession.shared.data(for: req),
                  (resp as? HTTPURLResponse)?.statusCode == 200,
                  let img = NSImage(data: data),
                  !Task.isCancelled else { return }
            await MainActor.run {
                self.model.previewImage = img
            }
        }
    }

    private func postComputerAction(_ endpoint: String, extra: [String: Any] = [:]) {
        guard let origin = serverOrigin else { return }
        let url = origin.appendingPathComponent("api/computer/\(endpoint)")
        var req = URLRequest(url: url, timeoutInterval: 10)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let token = authToken, !token.isEmpty {
            req.setValue(token, forHTTPHeaderField: "X-CCode-Token")
        }
        var body: [String: Any] = ["conversation_id": model.conversationId]
        for (k, v) in extra { body[k] = v }
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        Task {
            _ = try? await URLSession.shared.data(for: req)
            await MainActor.run {
                WebViewHub.shared.evaluate("window.ccodeRefreshComputerPanel?.(false);")
            }
        }
    }

    /// Briefly flashes a click-through glowing target ring on the real macOS desktop at CG coordinates `(cgX, cgY)`.
    private func flashScreenCursorRing(cgX: Double, cgY: Double) {
        let primaryHeight = NSScreen.screens.first?.frame.height ?? NSScreen.main?.frame.height ?? 900
        let ringSize: CGFloat = 58
        let frame = NSRect(
            x: CGFloat(cgX) - ringSize / 2,
            y: primaryHeight - CGFloat(cgY) - ringSize / 2,
            width: ringSize,
            height: ringSize
        )
        if ringPanel == nil {
            let p = NSPanel(
                contentRect: frame,
                styleMask: [.nonactivatingPanel, .borderless],
                backing: .buffered,
                defer: false
            )
            p.level = .screenSaver
            p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
            p.isOpaque = false
            p.backgroundColor = .clear
            p.hasShadow = false
            p.ignoresMouseEvents = true
            p.hidesOnDeactivate = false
            self.ringPanel = p
        }
        ringPanel?.contentView = NSHostingView(rootView: CursorRingPulseView(id: UUID()))
        ringPanel?.setFrame(frame, display: true)
        ringPanel?.orderFrontRegardless()
        ringHideWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            self?.ringPanel?.orderOut(nil)
        }
        ringHideWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.72, execute: work)
    }
}

private struct CursorRingPulseView: View {
    let id: UUID
    @State private var expanded = false

    var body: some View {
        ZStack {
            Circle()
                .stroke(Color(red: 0.22, green: 0.74, blue: 0.97), lineWidth: 2.5)
                .background(Circle().fill(Color(red: 0.22, green: 0.74, blue: 0.97).opacity(0.22)))
                .scaleEffect(expanded ? 1.0 : 0.28)
                .opacity(expanded ? 0.0 : 0.95)
            Circle()
                .fill(Color.white)
                .frame(width: 7, height: 7)
                .shadow(color: Color.blue.opacity(0.7), radius: 3)
                .opacity(expanded ? 0.0 : 1.0)
        }
        .frame(width: 58, height: 58)
        .onAppear {
            withAnimation(.easeOut(duration: 0.62)) {
                expanded = true
            }
        }
    }
}

private struct ComputerHudView: View {
    @ObservedObject var model: ComputerHudModel
    let onToggleCollapse: () -> Void
    let onOpenRightPanel: () -> Void
    let onClose: () -> Void
    let onRefresh: () -> Void
    let onTogglePause: () -> Void
    let onTakeover: () -> Void
    let onEmergency: () -> Void
    let onApprovalDecision: (String) -> Void

    private var statusColor: Color {
        if model.emergencyStopped || model.state == "paused_window_closed" { return .red }
        if model.hasPendingApproval || model.isPaused { return .orange }
        if model.active || model.state == "running" { return .green }
        return .secondary
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            // Draggable header bar
            HStack(spacing: 6) {
                Circle()
                    .fill(statusColor)
                    .frame(width: 8, height: 8)
                    .shadow(color: statusColor.opacity(0.5), radius: 3)
                Text(model.windowTitle.isEmpty ? model.appName : "\(model.appName) · \(model.windowTitle)")
                    .font(.system(size: 12, weight: .semibold))
                    .lineLimit(1)
                    .truncationMode(.tail)
                Text(model.stateLabel)
                    .font(.system(size: 10, weight: .medium))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(statusColor.opacity(0.16), in: Capsule())
                    .foregroundStyle(statusColor)
                Spacer(minLength: 4)
                Button(action: onToggleCollapse) {
                    Image(systemName: model.collapsed ? "chevron.down" : "chevron.up")
                        .font(.system(size: 10, weight: .semibold))
                        .frame(width: 20, height: 20)
                }
                .buttonStyle(.plain)
                .help("折叠/展开画面")
                Button(action: onOpenRightPanel) {
                    Image(systemName: "sidebar.right")
                        .font(.system(size: 11, weight: .medium))
                        .frame(width: 20, height: 20)
                }
                .buttonStyle(.plain)
                .help("打开主窗口 Computer 面板")
                Button(action: onClose) {
                    Image(systemName: "xmark")
                        .font(.system(size: 10, weight: .semibold))
                        .frame(width: 20, height: 20)
                }
                .buttonStyle(.plain)
                .help("隐藏悬浮小窗")
            }
            .padding(.horizontal, 2)

            if !model.collapsed {
                // Live Preview Stage + Animated AI Pointer + Ripple
                GeometryReader { geo in
                    ZStack {
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .fill(Color(red: 0.05, green: 0.07, blue: 0.13))
                        if let img = model.previewImage {
                            Image(nsImage: img)
                                .resizable()
                                .aspectRatio(contentMode: .fit)
                                .frame(width: geo.size.width, height: geo.size.height)
                        } else {
                            VStack(spacing: 6) {
                                ProgressView()
                                    .controlSize(.small)
                                Text(model.step.isEmpty ? "正在连接桌面画面…" : model.step)
                                    .font(.system(size: 11))
                                    .foregroundStyle(.white.opacity(0.75))
                                    .lineLimit(2)
                                    .multilineTextAlignment(.center)
                                    .padding(.horizontal, 12)
                            }
                        }

                        // Virtual AI Cursor Overlay
                        if let rx = model.cursorRelX, let ry = model.cursorRelY {
                            let px = max(10, min(geo.size.width - 10, geo.size.width * rx))
                            let py = max(10, min(geo.size.height - 10, geo.size.height * ry))
                            ZStack(alignment: .topLeading) {
                                HudStageRipple(tick: model.cursorRippleTick)
                                    .offset(x: -11, y: -11)
                                Image(systemName: "cursorarrow")
                                    .font(.system(size: 16, weight: .bold))
                                    .foregroundStyle(.white)
                                    .shadow(color: Color.blue.opacity(0.85), radius: 2)
                                if !model.cursorTag.isEmpty {
                                    Text(model.cursorTag)
                                        .font(.system(size: 9.5, weight: .semibold))
                                        .foregroundStyle(.white)
                                        .padding(.horizontal, 6)
                                        .padding(.vertical, 2)
                                        .background(Color.blue.opacity(0.92), in: Capsule())
                                        .fixedSize()
                                        .offset(x: 13, y: 12)
                                }
                            }
                            .position(x: px + 6, y: py + 6)
                            .animation(.interpolatingSpring(stiffness: 260, damping: 24), value: rx)
                            .animation(.interpolatingSpring(stiffness: 260, damping: 24), value: ry)
                        }

                        // Resolution + LIVE pill (top-right) and screen coordinates (bottom-left)
                        VStack {
                            if model.previewWidth > 0 && model.previewHeight > 0 {
                                HStack {
                                    Spacer()
                                    Text("\(model.previewWidth)×\(model.previewHeight)\(model.active ? " · LIVE" : "")")
                                        .font(.system(size: 9.5, weight: .semibold, design: .monospaced))
                                        .foregroundStyle(.white.opacity(0.92))
                                        .padding(.horizontal, 6)
                                        .padding(.vertical, 2)
                                        .background(Color.black.opacity(0.62), in: Capsule())
                                        .padding(6)
                                }
                            }
                            Spacer()
                            if let sx = model.cursorScreenX, let sy = model.cursorScreenY {
                                HStack {
                                    Text("\(sx), \(sy)")
                                        .font(.system(size: 9.5, weight: .semibold, design: .monospaced))
                                        .foregroundStyle(.white.opacity(0.86))
                                        .padding(.horizontal, 6)
                                        .padding(.vertical, 2)
                                        .background(Color.black.opacity(0.62), in: Capsule())
                                        .padding(6)
                                    Spacer()
                                }
                            }
                        }
                    }
                    .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .stroke(Color.white.opacity(0.1), lineWidth: 1)
                    )
                }
                .frame(height: 178)

                // Inline Pending Approval Banner (1-click allow/deny without switching windows)
                if model.hasPendingApproval {
                    VStack(alignment: .leading, spacing: 5) {
                        HStack(spacing: 6) {
                            Text(model.approvalAction.uppercased())
                                .font(.system(size: 10, weight: .bold))
                                .foregroundStyle(.orange)
                            if !model.approvalScope.isEmpty {
                                Text(model.approvalScope)
                                    .font(.system(size: 10))
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                                    .truncationMode(.tail)
                            }
                            Spacer(minLength: 0)
                        }
                        Text(model.approvalPurpose.isEmpty ? "请确认本次桌面操作" : model.approvalPurpose)
                            .font(.system(size: 11))
                            .foregroundStyle(.primary)
                            .lineLimit(2)
                        HStack(spacing: 5) {
                            hudButton("拒绝", danger: true) { onApprovalDecision("deny") }
                            hudButton(
                                (model.approvalHighRisk || model.approvalAction == "visual_click") ? "前往核对" : "允许一次",
                                primary: true
                            ) { onApprovalDecision("allow_once") }
                        }
                    }
                    .padding(7)
                    .background(Color.orange.opacity(0.10), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: 9, style: .continuous)
                            .stroke(Color.orange.opacity(0.32), lineWidth: 1)
                    )
                }

                // Live step line
                Text(model.step.isEmpty ? "已连接到桌面画面" : model.step)
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .padding(.horizontal, 2)

                // Quick Control Bar
                HStack(spacing: 5) {
                    hudButton("刷新", action: onRefresh)
                    hudButton(model.isPaused ? "恢复" : "暂停", action: onTogglePause)
                    hudButton("接管", action: onTakeover)
                    hudButton(model.emergencyStopped ? "解除" : "急停", danger: true, action: onEmergency)
                }
            }
        }
        .padding(9)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(Color.primary.opacity(0.14), lineWidth: 1)
        )
    }

    private func hudButton(_ title: String, danger: Bool = false, primary: Bool = false, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11, weight: primary ? .semibold : .medium))
                .frame(maxWidth: .infinity)
                .frame(height: 25)
                .foregroundStyle(danger ? Color.red : (primary ? Color.white : Color.primary))
                .background(
                    (danger ? Color.red.opacity(0.12) : (primary ? Color.accentColor : Color.primary.opacity(0.07))),
                    in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                )
        }
        .buttonStyle(.plain)
    }
}

private struct HudStageRipple: View {
    let tick: Int
    @State private var pulse = false

    var body: some View {
        Circle()
            .stroke(Color(red: 0.22, green: 0.74, blue: 0.97), lineWidth: 2)
            .background(Circle().fill(Color(red: 0.22, green: 0.74, blue: 0.97).opacity(0.2)))
            .frame(width: 24, height: 24)
            .scaleEffect(pulse ? 1.5 : 0.35)
            .opacity(pulse ? 0.0 : (tick > 0 ? 0.9 : 0.0))
            .onChange(of: tick) { _, _ in
                pulse = false
                withAnimation(.easeOut(duration: 0.55)) {
                    pulse = true
                }
            }
    }
}
