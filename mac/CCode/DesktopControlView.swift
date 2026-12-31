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
            VStack(alignment: .leading, spacing: 5) {
                Text("控制中心")
                    .font(.headline)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 8)
                ForEach(Page.allCases.filter { $0 != .service || workspace != nil }) { item in
                    Button { page = item } label: {
                        HStack(spacing: 8) {
                            Image(systemName: item.icon)
                                .foregroundStyle(page == item ? Color.accentColor : Color.secondary)
                                .frame(width: 18)
                            Text(item.rawValue)
                            Spacer(minLength: 0)
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 9)
                        .fontWeight(page == item ? .semibold : .regular)
                        .background(page == item ? Color.accentColor.opacity(0.15) : .clear,
                                    in: RoundedRectangle(cornerRadius: 9, style: .continuous))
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
    @Published var planned = false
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
    private var clusterCursorPanels: [String: NSPanel] = [:]
    private var clusterCursorMeta: [String: String] = [:]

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
            model.cursorRelX = min(max(relX, 0), 1)
            model.cursorRelY = min(max(relY, 0), 1)
            model.cursorScreenX = (cur["x"] as? NSNumber).map { Int($0.doubleValue.rounded()) }
            model.cursorScreenY = (cur["y"] as? NSNumber).map { Int($0.doubleValue.rounded()) }
            let act = cur["action"] as? String ?? "move"
            let lbl = (cur["label"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            model.planned = act == "planned"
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
                if ["click", "visual_click", "double_click", "right_click"].contains(act) {
                    model.cursorRippleTick &+= 1
                    if let sx = (cur["x"] as? NSNumber)?.doubleValue,
                       let sy = (cur["y"] as? NSNumber)?.doubleValue {
                        flashScreenCursorRing(cgX: sx, cgY: sy)
                    }
                }
            }
        } else {
            model.planned = false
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

        if model.emergencyStopped {
            clearClusterCursors()
        } else if let cursors = payload["cursors"] as? [[String: Any]] {
            updateClusterCursors(cursors)
        }

        if visible {
            showPanel()
        } else {
            panel?.orderOut(nil)
        }
    }

    /// MC-13: Render colored click-through virtual cursor overlays on the desktop for parallel cursor workers.
    func updateClusterCursors(_ items: [[String: Any]]) {
        if model.emergencyStopped || items.isEmpty {
            clearClusterCursors()
            return
        }
        let primaryHeight = NSScreen.screens.first?.frame.height ?? NSScreen.main?.frame.height ?? 900
        let panelW: CGFloat = 176
        let panelH: CGFloat = 34
        var alive = Set<String>()

        for item in items.prefix(12) {
            guard let workerId = item["workerId"] as? String, !workerId.isEmpty,
                  let cgX = (item["x"] as? NSNumber)?.doubleValue,
                  let cgY = (item["y"] as? NSNumber)?.doubleValue else {
                continue
            }
            alive.insert(workerId)
            let label = String((item["label"] as? String ?? workerId).prefix(22))
            let colorHex = item["color"] as? String ?? "#3b82f6"
            let action = item["action"] as? String ?? "move"
            let metaKey = "\(label)|\(colorHex)|\(action)"

            // Place the cursor arrow tip (top-left of overlay) at CG screen point (cgX, cgY)
            let frame = NSRect(
                x: CGFloat(cgX) - 4,
                y: primaryHeight - CGFloat(cgY) - panelH + 4,
                width: panelW,
                height: panelH
            )
            let p: NSPanel
            if let existing = clusterCursorPanels[workerId] {
                p = existing
            } else {
                let created = NSPanel(
                    contentRect: frame,
                    styleMask: [.nonactivatingPanel, .borderless],
                    backing: .buffered,
                    defer: false
                )
                created.level = .screenSaver
                created.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
                created.isOpaque = false
                created.backgroundColor = .clear
                created.hasShadow = false
                created.ignoresMouseEvents = true
                created.hidesOnDeactivate = false
                clusterCursorPanels[workerId] = created
                p = created
            }
            if clusterCursorMeta[workerId] != metaKey {
                clusterCursorMeta[workerId] = metaKey
                let view = ClusterCursorOverlayView(label: label, colorHex: colorHex, action: action)
                let host = NSHostingView(rootView: view)
                host.wantsLayer = true
                host.layer?.backgroundColor = NSColor.clear.cgColor
                p.contentView = host
            }
            p.setFrameOrigin(frame.origin)
            p.orderFrontRegardless()
        }

        for (workerId, p) in clusterCursorPanels where !alive.contains(workerId) {
            p.orderOut(nil)
            clusterCursorPanels.removeValue(forKey: workerId)
            clusterCursorMeta.removeValue(forKey: workerId)
        }
    }

    func clearClusterCursors() {
        for (_, p) in clusterCursorPanels {
            p.orderOut(nil)
        }
        clusterCursorPanels.removeAll()
        clusterCursorMeta.removeAll()
    }

    /// CU-06: Global emergency stop callable from Carbon system hotkey even when ccode is unfocused.
    func triggerGlobalEmergencyStop(serverOrigin: URL?, authToken: String?, reason: String) {
        if let serverOrigin { self.serverOrigin = serverOrigin }
        if let authToken { self.authToken = authToken }
        model.emergencyStopped = true
        model.active = false
        model.state = "emergency_stopped"
        model.stateLabel = "全局紧急停止"
        clearClusterCursors()
        postComputerAction("emergency-stop", extra: ["reason": reason])
        WebViewHub.shared.evaluate("if (typeof toast === 'function') toast('已触发全局紧急停止 (⌃⌥⇧Esc)', 'err');")
    }

    private func showPanel() {
        if panel == nil {
            let view = ComputerHudView(
                model: model,
                onTogglePause: { [weak self] in
                    guard let self else { return }
                    self.postComputerAction(self.model.isPaused ? "resume" : "pause")
                },
                onTakeover: { [weak self] in self?.postComputerAction("takeover") },
                onStop: { [weak self] in
                    guard let self else { return }
                    if self.model.emergencyStopped {
                        self.postComputerAction("emergency-stop/reset")
                    } else {
                        self.postComputerAction("stop")
                    }
                }
            )
            let hosting = NSHostingView(rootView: view)
            hosting.wantsLayer = true
            hosting.layer?.backgroundColor = NSColor.clear.cgColor
            self.hostingView = hosting

            let size = NSSize(width: 312, height: 196)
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
        let targetSize = NSSize(width: 312, height: 196)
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
        let cid = model.conversationId
        guard let origin = serverOrigin else {
            showUnconfirmedAction()
            return
        }
        let url = origin.appendingPathComponent("api/computer/\(endpoint)")
        var req = URLRequest(url: url, timeoutInterval: 10)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let token = authToken, !token.isEmpty {
            req.setValue(token, forHTTPHeaderField: "X-CCode-Token")
        }
        var body: [String: Any] = ["conversation_id": cid]
        for (k, v) in extra { body[k] = v }
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        Task {
            defer { WebViewHub.shared.evaluate("window.ccodeRefreshComputerPanel?.(false);") }
            do {
                let (data, response) = try await URLSession.shared.data(for: req)
                guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode),
                      let result = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                      result["ok"] as? Bool == true,
                      endpoint != "emergency-stop/reset" || result["emergency_stopped"] as? Bool == false
                else { throw URLError(.badServerResponse) }
                if endpoint == "stop", model.conversationId == cid {
                    model.visible = false
                    panel?.orderOut(nil)
                }
            } catch {
                if model.conversationId == cid || endpoint == "emergency-stop/reset" {
                    showUnconfirmedAction()
                }
            }
        }
    }

    private func showUnconfirmedAction() {
        model.step = "操作未确认，桌面可能仍在运行，请检查状态"
        WebViewHub.shared.evaluate("if (typeof toast === 'function') toast('操作未确认，桌面可能仍在运行，请检查状态', 'err');")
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
    let onTogglePause: () -> Void
    let onTakeover: () -> Void
    let onStop: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var isHovered = false

    var body: some View {
        GeometryReader { geo in
            ZStack {
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(Color(red: 0.05, green: 0.07, blue: 0.13))
                if let img = model.previewImage {
                    Image(nsImage: img)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                        .frame(width: geo.size.width, height: geo.size.height)
                } else {
                    ProgressView()
                        .controlSize(.small)
                }

                // Minimal pointer + click ripple (no text bubble cluttering preview)
                if let image = model.previewImage, let rx = model.cursorRelX, let ry = model.cursorRelY,
                   image.size.width > 0, image.size.height > 0 {
                    let scale = min(geo.size.width / image.size.width, geo.size.height / image.size.height)
                    let px = geo.size.width / 2 + (rx - 0.5) * image.size.width * scale
                    let py = geo.size.height / 2 + (ry - 0.5) * image.size.height * scale
                    ZStack {
                        if model.planned {
                            Circle().stroke(.orange, style: StrokeStyle(lineWidth: 2, dash: [3, 2]))
                                .frame(width: 24, height: 24)
                        } else if !reduceMotion {
                            HudStageRipple(tick: model.cursorRippleTick)
                        }
                        Path { path in
                            path.move(to: CGPoint(x: 0, y: 0))
                            for point in [(14, 10), (8, 11), (11, 18), (8, 19), (5, 12), (0, 16)] {
                                path.addLine(to: CGPoint(x: CGFloat(point.0), y: CGFloat(point.1)))
                            }
                            path.closeSubpath()
                        }
                        .fill(model.planned ? Color.orange : Color(red: 0.16, green: 0.36, blue: 0.94))
                        .stroke(.white, style: StrokeStyle(lineWidth: 1.6, lineJoin: .round))
                        .frame(width: 14, height: 19)
                        .offset(x: 7, y: 9.5)
                        .shadow(color: .black.opacity(0.55), radius: 2, y: 1)
                    }
                    .position(x: px, y: py)
                    .allowsHitTesting(false)
                    .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: CGPoint(x: px, y: py))
                }

                // Hover-only minimal controls (Pause / Takeover / Stop)
                if isHovered {
                    VStack {
                        Spacer()
                        HStack(spacing: 6) {
                            hudButton(model.isPaused ? "恢复" : "暂停", action: onTogglePause)
                            hudButton("接管", action: onTakeover)
                            hudButton(model.emergencyStopped ? "解除" : "停止", danger: true, action: onStop)
                        }
                        .padding(.horizontal, 7)
                        .padding(.vertical, 5)
                        .background(Color.black.opacity(0.76), in: Capsule())
                        .overlay(Capsule().stroke(Color.white.opacity(0.16), lineWidth: 1))
                        .padding(.bottom, 10)
                    }
                    .transition(.opacity)
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .stroke(Color.white.opacity(0.14), lineWidth: 1)
            )
            .onHover { hovering in
                withAnimation(.easeInOut(duration: 0.14)) {
                    isHovered = hovering
                }
            }
        }
        .frame(width: 312, height: 196)
    }

    private func hudButton(_ title: String, danger: Bool = false, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11, weight: .medium))
                .padding(.horizontal, 10)
                .frame(height: 24)
                .foregroundStyle(danger ? Color(red: 1.0, green: 0.80, blue: 0.80) : Color.white)
                .background(
                    (danger ? Color.red.opacity(0.28) : Color.white.opacity(0.12)),
                    in: Capsule()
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

private func clusterHexColor(_ hex: String) -> Color {
    let cleaned = hex.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: "#", with: "")
    guard cleaned.count == 6, let rgb = UInt64(cleaned, radix: 16) else {
        return Color(red: 0.23, green: 0.51, blue: 0.96)
    }
    let r = Double((rgb >> 16) & 0xFF) / 255.0
    let g = Double((rgb >> 8) & 0xFF) / 255.0
    let b = Double(rgb & 0xFF) / 255.0
    return Color(red: r, green: g, blue: b)
}

private struct ClusterCursorOverlayView: View {
    let label: String
    let colorHex: String
    let action: String

    var body: some View {
        let tint = clusterHexColor(colorHex)
        HStack(spacing: 4) {
            ZStack {
                if action == "click" || action == "visual_click" {
                    Circle()
                        .stroke(tint.opacity(0.85), lineWidth: 2)
                        .frame(width: 20, height: 20)
                }
                Image(systemName: "cursorarrow")
                    .font(.system(size: 14, weight: .bold))
                    .foregroundStyle(.white)
                    .shadow(color: tint.opacity(0.95), radius: 2)
            }
            .frame(width: 20, height: 20)

            Text(label)
                .font(.system(size: 10.5, weight: .semibold))
                .lineLimit(1)
                .foregroundStyle(.white)
                .padding(.horizontal, 7)
                .padding(.vertical, 3)
                .background(tint.opacity(0.92), in: Capsule())
                .overlay(Capsule().stroke(Color.white.opacity(0.35), lineWidth: 0.75))
                .shadow(color: Color.black.opacity(0.38), radius: 3, y: 1)

            Spacer(minLength: 0)
        }
        .frame(width: 176, height: 34, alignment: .topLeading)
        .background(Color.clear)
    }
}
