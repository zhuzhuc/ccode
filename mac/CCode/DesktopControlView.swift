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
