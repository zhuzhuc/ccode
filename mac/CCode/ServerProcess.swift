// ServerProcess.swift — owns the bundled Python backend's lifecycle.
//
// Responsibilities:
//   1. Fast warm-attach to an already-running local server when build_id matches,
//      or reclaim the preferred port if a stale build is occupying it.
//   2. Locate a python3 that already has the backend dependencies (using a cached
//      venv stamp on cold launches), or create a dedicated venv under Application
//      Support and pip-install them.
//   3. Spawn `python -m ccode.web` with `--parent-pid`, wake immediately on the
//      uvicorn startup banner, verify `/api/version`, and publish the ?client=macos
//      URL for the WebView.
//   4. Stream server logs for the setup UI and terminate the child on quit.

import Foundation
import Combine
import CryptoKit
import Security
import Darwin
import AppKit

enum ServerPhase: Equatable {
    case idle
    case locatingPython
    case installingDependencies
    case startingServer
    case running(URL)
    case failed(String)
}

enum ServerError: LocalizedError {
    case noPython
    case missingResources
    case commandFailed(String)
    case timeout(String)

    var errorDescription: String? {
        switch self {
        case .noPython:
            return "未找到 Python 3。请先安装 Xcode 命令行工具（xcode-select --install）或从 python.org 安装 Python 3.11+，然后重新启动 ccode。"
        case .missingResources:
            return "应用资源不完整（缺少 server/requirements.txt），请重新编译 ccode.app。"
        case .commandFailed(let detail):
            return detail
        case .timeout(let detail):
            return detail
        }
    }
}

final class ServerProcess: ObservableObject {
    @Published private(set) var phase: ServerPhase = .idle
    @Published private(set) var logs: [String] = []
    @Published private(set) var previousFailure: String?
    private(set) var authToken: String?

    func beginRetry(after message: String) {
        previousFailure = message
        logs = []
    }

    private var process: Process?
    private var didStart = false
    private var intentionalStop = false
    private var recoveryAttempts = 0
    private var lastHealthyStart: Date?

    private struct PortRecord {
        let port: Int
        let pid: Int?
        let buildID: String?
        let authToken: String?
    }

    private static var portFileURL: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return base.appendingPathComponent("CyberFox/server-port.json")
    }

    private static func readPortRecord() -> PortRecord? {
        guard let data = try? Data(contentsOf: portFileURL),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let port = (object["port"] as? NSNumber)?.intValue,
              (1024...65535).contains(port) else {
            return nil
        }
        let pid = (object["pid"] as? NSNumber)?.intValue
        let buildID = object["build_id"] as? String
        let token = object["auth_token"] as? String
        return PortRecord(port: port, pid: pid, buildID: buildID, authToken: token)
    }

    private static func generateAuthToken() -> String {
        var bytes = [UInt8](repeating: 0, count: 24)
        _ = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        return bytes.map { String(format: "%02x", $0) }.joined()
    }

    /// Port probed on launch: if a ccode server already answers here we
    /// adopt it instead of spawning a second copy.
    static var preferredPort: Int {
        readPortRecord()?.port ?? 8765
    }

    private var bundledBuildID: String {
        guard let file = Bundle.main.resourceURL?.appendingPathComponent("server/build-id.txt"),
              let value = try? String(contentsOf: file, encoding: .utf8) else { return "" }
        return value.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func canBind(_ port: Int) -> Bool {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }
        defer { close(fd) }
        // Match uvicorn's bind behavior so TIME_WAIT after an update does not
        // move the web origin and make saved conversations appear missing.
        var reuse: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout.size(ofValue: reuse)))
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = in_port_t(port).bigEndian
        address.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))
        return withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) == 0
            }
        }
    }

    // MARK: - Locations

    var appSupportDir: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let dir = base.appendingPathComponent("CyberFox", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    private var venvDir: URL {
        appSupportDir.appendingPathComponent("venv", isDirectory: true)
    }

    private var venvPython: URL {
        venvDir.appendingPathComponent("bin/python3")
    }

    private var venvStampURL: URL {
        venvDir.appendingPathComponent(".ccode-deps.stamp")
    }

    /// The backend copied into the bundle by the build phase.
    private var serverDir: URL? {
        Bundle.main.resourceURL?.appendingPathComponent("server", isDirectory: true)
    }

    private var requirementsURL: URL? {
        Bundle.main.resourceURL?.appendingPathComponent("server/requirements.txt")
    }

    // MARK: - UI-safe publishing

    private func log(_ line: String) {
        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            self.logs.append("[\(Date().formatted(date: .omitted, time: .standard))] \(trimmed)")
            if self.logs.count > 240 { self.logs.removeFirst(self.logs.count - 240) }
        }
    }

    private func setPhase(_ phase: ServerPhase) {
        DispatchQueue.main.async { [weak self] in
            self?.phase = phase
        }
    }

    // MARK: - Python discovery & stamp cache

    private struct Candidate {
        let url: URL
        let label: String
    }

    private func candidates() -> [Candidate] {
        var out: [Candidate] = []
        // A venv provisioned by a previous launch comes first.
        if FileManager.default.isExecutableFile(atPath: venvPython.path) {
            out.append(Candidate(url: venvPython, label: "ccode venv"))
        }
        for path in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"] {
            if FileManager.default.isExecutableFile(atPath: path) {
                out.append(Candidate(url: URL(fileURLWithPath: path), label: path))
            }
        }
        return out
    }

    private static let requiredModules = ["fastapi", "uvicorn", "httpx", "pydantic", "multipart", "pymupdf", "openpyxl", "docx", "pptx", "xlrd"]

    private func dependencyStamp(for python: URL) -> String? {
        guard FileManager.default.isExecutableFile(atPath: python.path),
              let reqURL = requirementsURL,
              let reqData = try? Data(contentsOf: reqURL) else {
            return nil
        }
        let resolvedPath = python.resolvingSymlinksInPath().path
        guard FileManager.default.isExecutableFile(atPath: resolvedPath),
              let linkAttrs = try? FileManager.default.attributesOfItem(atPath: python.path),
              let targetAttrs = try? FileManager.default.attributesOfItem(atPath: resolvedPath) else {
            return nil
        }
        let linkMtime = (linkAttrs[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
        let targetMtime = (targetAttrs[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
        let reqHash = SHA256.hash(data: reqData).map { String(format: "%02x", $0) }.joined()
        let modules = Self.requiredModules.joined(separator: ",")
        return "v1|\(python.path)|\(resolvedPath)|\(linkMtime)|\(targetMtime)|\(reqHash)|\(modules)"
    }

    private func writeVenvStamp() {
        guard let stamp = dependencyStamp(for: venvPython),
              let data = stamp.data(using: .utf8) else { return }
        try? data.write(to: venvStampURL, options: .atomic)
    }

    private func hasDependencies(_ python: URL) -> Bool {
        if python == venvPython,
           let expected = dependencyStamp(for: python),
           let saved = try? String(contentsOf: venvStampURL, encoding: .utf8)
               .trimmingCharacters(in: .whitespacesAndNewlines),
           saved == expected {
            return true
        }
        let probe = Self.requiredModules.map { "import \($0)" }.joined(separator: "; ")
        let (status, _) = run(python, ["-c", probe], timeout: 30)
        if status == 0 && python == venvPython {
            writeVenvStamp()
        }
        return status == 0
    }

    // MARK: - Subprocess helper (synchronous, call off the main thread)

    @discardableResult
    private func run(_ executable: URL,
                     _ args: [String],
                     timeout: TimeInterval,
                     env: [String: String]? = nil,
                     cwd: URL? = nil) -> (Int32, String) {
        let task = Process()
        task.executableURL = executable
        task.arguments = args
        if let env { task.environment = env }
        if let cwd { task.currentDirectoryURL = cwd }

        let pipe = Pipe()
        task.standardOutput = pipe
        task.standardError = pipe

        let exitSemaphore = DispatchSemaphore(value: 0)
        task.terminationHandler = { _ in
            exitSemaphore.signal()
        }

        let outputLock = NSLock()
        var outputData = Data()
        let eofSemaphore = DispatchSemaphore(value: 0)
        let readHandle = pipe.fileHandleForReading
        readHandle.readabilityHandler = { handle in
            let chunk = handle.availableData
            if chunk.isEmpty {
                handle.readabilityHandler = nil
                eofSemaphore.signal()
                return
            }
            outputLock.lock()
            outputData.append(chunk)
            outputLock.unlock()
        }

        do {
            try task.run()
        } catch {
            readHandle.readabilityHandler = nil
            task.terminationHandler = nil
            return (-1, error.localizedDescription)
        }
        try? pipe.fileHandleForWriting.close()

        var timedOut = false
        if exitSemaphore.wait(timeout: .now() + max(0.1, timeout)) == .timedOut {
            timedOut = true
            if task.isRunning {
                task.terminate()
            }
            if exitSemaphore.wait(timeout: .now() + 1.0) == .timedOut {
                if task.isRunning {
                    kill(task.processIdentifier, SIGKILL)
                }
                _ = exitSemaphore.wait(timeout: .now() + 1.0)
            }
        }

        // Wait briefly for trailing pipe bytes when the child exited cleanly;
        // never block forever if an orphaned grandchild kept stdout open.
        _ = eofSemaphore.wait(timeout: .now() + 0.2)
        readHandle.readabilityHandler = nil
        try? readHandle.close()

        outputLock.lock()
        let snapshot = outputData
        outputLock.unlock()
        var text = String(decoding: snapshot, as: UTF8.self)
        if timedOut {
            text += "\n[command timed out after \(Int(timeout))s]"
            return (-2, text)
        }
        return (task.terminationStatus, text)
    }

    // MARK: - Venv provisioning

    private func ensureVenv() throws -> URL {
        let base = candidates().first(where: { $0.url != venvPython })
            ?? Candidate(url: URL(fileURLWithPath: "/usr/bin/python3"), label: "/usr/bin/python3")
        guard FileManager.default.isExecutableFile(atPath: base.url.path) else {
            throw ServerError.noPython
        }
        log("创建独立 Python 虚拟环境（首次运行）")
        try? FileManager.default.removeItem(at: venvDir)
        let (venvStatus, venvOutput) = run(base.url, ["-m", "venv", venvDir.path], timeout: 180)
        guard venvStatus == 0 else {
            throw ServerError.commandFailed("虚拟环境创建失败：\n\(venvOutput.suffix(400))")
        }
        guard let requirements = requirementsURL else {
            throw ServerError.missingResources
        }
        log("安装后端依赖（pip install，可能需要几分钟）")
        let (pipStatus, pipOutput) = run(venvPython,
                                         ["-m", "pip", "install", "--disable-pip-version-check", "-r", requirements.path],
                                         timeout: 1200)
        guard pipStatus == 0 else {
            throw ServerError.commandFailed("依赖安装失败：\n\(pipOutput.suffix(400))")
        }
        writeVenvStamp()
        log("依赖安装完成")
        return venvPython
    }

    // MARK: - Boot sequence

    func start() {
        guard !didStart else { return }
        didStart = true
        intentionalStop = false
        setPhase(.locatingPython)
        Task.detached(priority: .userInitiated) { [weak self] in
            self?.boot()
        }
    }

    /// Re-run the boot sequence after a failure.
    func retry() {
        if case .failed(let message) = phase { beginRetry(after: message) }
        else { logs = []; previousFailure = nil }
        recoveryAttempts = 0
        stop()
        didStart = false
        start()
    }

    private func boot() {
        // Fast warm-attach FIRST before spawning any Python candidate checks.
        if let existing = probeExistingServer() {
            log("复用已在运行的本地服务：\(existing.absoluteString)")
            setPhase(.running(existing))
            return
        }

        var python: URL?
        for candidate in candidates() {
            if hasDependencies(candidate.url) {
                python = candidate.url
                log("使用 Python：\(candidate.label)")
                break
            }
        }
        if python == nil {
            setPhase(.installingDependencies)
            do {
                python = try ensureVenv()
            } catch {
                setPhase(.failed(error.localizedDescription))
                return
            }
        }

        setPhase(.startingServer)
        guard let serverDir, let python else {
            setPhase(.failed(ServerError.missingResources.localizedDescription))
            return
        }
        spawn(python: python, serverDir: serverDir)
    }

    /// Synchronous probe of the preferred port — adopts a live server when
    /// `build_id` matches, or terminates a stale ccode build on that port so
    /// the new server can bind 8765 and preserve WKWebView localStorage.
    private func probeExistingServer() -> URL? {
        let record = Self.readPortRecord()
        var candidatePorts = [Self.preferredPort]
        if !candidatePorts.contains(8765) {
            candidatePorts.append(8765)
        }
        let expected = bundledBuildID

        for port in candidatePorts {
            let candidateToken = (record?.port == port) ? record?.authToken : nil
            guard let version = fetchServerVersion(port: port, timeout: 1.2, token: candidateToken),
                  let remoteBuildID = version["build_id"] as? String else {
                continue
            }
            if !expected.isEmpty && remoteBuildID == expected {
                authToken = candidateToken
                let suffix = (candidateToken?.isEmpty == false) ? "&token=\(candidateToken!)" : ""
                return URL(string: "http://127.0.0.1:\(port)/?client=macos\(suffix)")
            }
            if !expected.isEmpty && remoteBuildID != expected {
                log("检测到旧构建本地服务（端口 \(port)），正在回收端口…")
                reclaimStaleServer(on: port, versionInfo: version, portRecord: record)
            }
        }
        return nil
    }

    private func fetchServerVersion(port: Int, timeout: TimeInterval, token: String? = nil) -> [String: Any]? {
        guard let url = URL(string: "http://127.0.0.1:\(port)/api/version") else { return nil }
        var request = URLRequest(url: url)
        if let token, !token.isEmpty {
            request.setValue(token, forHTTPHeaderField: "X-CCode-Token")
        }
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = timeout
        config.timeoutIntervalForResource = timeout + 0.5
        let session = URLSession(configuration: config)
        defer { session.finishTasksAndInvalidate() }

        let semaphore = DispatchSemaphore(value: 0)
        var versionObject: [String: Any]?
        session.dataTask(with: request) { data, response, _ in
            if let http = response as? HTTPURLResponse, http.statusCode == 200,
               let data,
               let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                versionObject = json
            }
            semaphore.signal()
        }.resume()
        _ = semaphore.wait(timeout: .now() + timeout + 0.6)
        return versionObject
    }

    private func isLikelyServerProcess(_ pid: Int) -> Bool {
        let (status, output) = run(URL(fileURLWithPath: "/bin/ps"),
                                   ["-p", String(pid), "-o", "command="],
                                   timeout: 2.0)
        guard status == 0 else { return false }
        let lower = output.lowercased()
        return lower.contains("ccode") || lower.contains("cyberfox")
            || lower.contains("uvicorn") || lower.contains("python")
    }

    private func reclaimStaleServer(on port: Int, versionInfo: [String: Any], portRecord: PortRecord?) {
        let selfPID = Int(ProcessInfo.processInfo.processIdentifier)
        var pids: [Int] = []
        if let apiPID = (versionInfo["pid"] as? NSNumber)?.intValue, apiPID > 1 {
            pids.append(apiPID)
        }
        if let rec = portRecord, rec.port == port, let recPID = rec.pid, recPID > 1, !pids.contains(recPID) {
            pids.append(recPID)
        }
        if pids.isEmpty {
            let lsofURL = URL(fileURLWithPath: "/usr/sbin/lsof")
            if FileManager.default.isExecutableFile(atPath: lsofURL.path) {
                let (status, out) = run(lsofURL, ["-nP", "-iTCP:\(port)", "-sTCP:LISTEN", "-t"], timeout: 2.0)
                if status == 0 {
                    for token in out.split(whereSeparator: \.isNewline) {
                        if let parsed = Int(token.trimmingCharacters(in: .whitespaces)),
                           parsed > 1, !pids.contains(parsed) {
                            pids.append(parsed)
                        }
                    }
                }
            }
        }

        for pid in pids where pid != selfPID {
            guard kill(pid_t(pid), 0) == 0, isLikelyServerProcess(pid) else { continue }
            _ = kill(pid_t(pid), SIGTERM)
            let termDeadline = Date().addingTimeInterval(2.5)
            while Date() < termDeadline {
                if kill(pid_t(pid), 0) != 0 && canBind(port) {
                    return
                }
                usleep(40_000)
            }
            if kill(pid_t(pid), 0) == 0 {
                _ = kill(pid_t(pid), SIGKILL)
                let killDeadline = Date().addingTimeInterval(0.6)
                while Date() < killDeadline && !canBind(port) {
                    usleep(40_000)
                }
            }
        }
    }

    // MARK: - Spawn uvicorn

    private func spawn(python: URL, serverDir: URL) {
        let proc = Process()
        proc.executableURL = python
        // Prefer 8765 to preserve WKWebView localStorage origin; fall back to
        // previous preferredPort, then 0 (ephemeral).
        let requestedPort: Int
        if canBind(8765) {
            requestedPort = 8765
        } else if Self.preferredPort != 8765 && canBind(Self.preferredPort) {
            requestedPort = Self.preferredPort
        } else {
            requestedPort = 0
        }
        let parentPID = String(ProcessInfo.processInfo.processIdentifier)
        proc.arguments = [
            "-m", "ccode.web",
            "--host", "127.0.0.1",
            "--port", String(requestedPort),
            "--parent-pid", parentPID
        ]
        let token = Self.generateAuthToken()
        authToken = token
        var env = ProcessInfo.processInfo.environment
        env["PYTHONPATH"] = serverDir.path
        env["PYTHONUNBUFFERED"] = "1"
        // The bundled Python sources are sealed by codesign. Neither this
        // process nor its Python children may cache bytecode inside the app.
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["CCODE_UI_HOST"] = "127.0.0.1"
        env["CYBERFOX_UI_HOST"] = "127.0.0.1"
        env["CCODE_DATA_DIR"] = appSupportDir.path
        env["CYBERFOX_DATA_DIR"] = appSupportDir.path
        env["CCODE_AUTH_TOKEN"] = token
        proc.environment = env
        // Runs and uploads live next to the user's data, never inside the bundle.
        proc.currentDirectoryURL = appSupportDir

        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = pipe

        let state = PortState()
        proc.terminationHandler = { [weak self] terminatedProc in
            state.markTerminated()
            guard let self else { return }
            self.handleUnexpectedExit(of: terminatedProc)
        }
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                state.markTerminated()
                return
            }
            let chunk = String(decoding: data, as: UTF8.self)
            chunk.split(separator: "\n", omittingEmptySubsequences: false).forEach { line in
                let text = String(line)
                self?.log(text)
                state.inspect(text)
            }
        }

        do {
            try proc.run()
        } catch {
            pipe.fileHandleForReading.readabilityHandler = nil
            proc.terminationHandler = nil
            setPhase(.failed("无法启动 Python 进程：\(error.localizedDescription)"))
            return
        }
        try? pipe.fileHandleForWriting.close()
        process = proc

        // Wake immediately as soon as Uvicorn prints its bound port (or exits).
        let port = state.waitForPort(timeout: 90)

        guard let port, waitForServerReady(port: port, process: proc, timeout: 15, token: token) else {
            terminateProcess(proc)
            process = nil
            setPhase(.failed("本地服务启动超时。请查看上方日志了解详情。"))
            return
        }
        guard let url = URL(string: "http://127.0.0.1:\(port)/?client=macos&token=\(token)") else {
            setPhase(.failed("内部错误：无效的服务地址"))
            return
        }
        log("本地服务已就绪：http://127.0.0.1:\(port)/?client=macos")
        let portFile = appSupportDir.appendingPathComponent("server-port.json")
        let payload: [String: Any] = [
            "port": port,
            "pid": Int(proc.processIdentifier),
            "build_id": bundledBuildID,
            "auth_token": token
        ]
        if let data = try? JSONSerialization.data(withJSONObject: payload) {
            try? data.write(to: portFile, options: .atomic)
        }
        lastHealthyStart = Date()
        setPhase(.running(url))
    }

    private func handleUnexpectedExit(of terminatedProc: Process) {
        guard !intentionalStop, process === terminatedProc else { return }
        if let started = lastHealthyStart, Date().timeIntervalSince(started) > 30 {
            recoveryAttempts = 0
        }
        guard case .running = phase else { return }
        process = nil
        if recoveryAttempts < 3 {
            recoveryAttempts += 1
            log("本地服务意外退出（第 \(recoveryAttempts) 次自动恢复）…")
            setPhase(.startingServer)
            Task.detached(priority: .userInitiated) { [weak self] in
                try? await Task.sleep(nanoseconds: 1_000_000_000)
                guard let self, !self.intentionalStop else { return }
                self.boot()
            }
        } else {
            setPhase(.failed("本地服务意外退出且多次自动恢复失败，请查看日志后点击重新启动。"))
        }
    }

    private func waitForServerReady(port: Int, process proc: Process, timeout: TimeInterval, token: String? = nil) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if fetchServerVersion(port: port, timeout: 1.0, token: token) != nil {
                return true
            }
            if !proc.isRunning {
                return false
            }
            usleep(25_000)
        }
        return false
    }

    // MARK: - Shutdown

    private func terminateProcess(_ proc: Process) {
        guard proc.isRunning else { return }
        proc.terminate()
        let deadline = Date().addingTimeInterval(3)
        while proc.isRunning && Date() < deadline {
            usleep(50_000)
        }
        if proc.isRunning {
            kill(proc.processIdentifier, SIGKILL)
        }
    }

    func stop() {
        intentionalStop = true
        guard let proc = process else { return }
        guard proc.isRunning else { process = nil; return }
        log("正在停止本地服务…")
        terminateProcess(proc)
        process = nil
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
    }

    init() {
        // Cmd+Q: kill the child before the app exits so no orphaned uvicorn
        // is left listening on an ephemeral port.
        NotificationCenter.default.addObserver(
            forName: NSApplication.willTerminateNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.stop()
        }
    }
}

/// Extracts the bound port from uvicorn's startup banner and wakes the boot
/// waiter immediately without polling jitter.
private final class PortState: @unchecked Sendable {
    private let lock = NSLock()
    private let semaphore = DispatchSemaphore(value: 0)
    private var resolved: Int?
    private var finished = false

    private static let bannerRegex = try! NSRegularExpression(
        pattern: #"Uvicorn running on http://127\.0\.0\.1:(\d+)"#
    )

    var port: Int? {
        lock.lock()
        defer { lock.unlock() }
        return resolved
    }

    func inspect(_ line: String) {
        lock.lock()
        let alreadyDone = resolved != nil
        lock.unlock()
        guard !alreadyDone else { return }

        guard let match = Self.bannerRegex.firstMatch(in: line, range: NSRange(line.startIndex..., in: line)),
              let range = Range(match.range(at: 1), in: line),
              let parsed = Int(line[range]) else { return }

        lock.lock()
        resolved = parsed
        let shouldSignal = !finished
        finished = true
        lock.unlock()
        if shouldSignal {
            semaphore.signal()
        }
    }

    func markTerminated() {
        lock.lock()
        let shouldSignal = !finished
        finished = true
        lock.unlock()
        if shouldSignal {
            semaphore.signal()
        }
    }

    func waitForPort(timeout: TimeInterval) -> Int? {
        _ = semaphore.wait(timeout: .now() + max(0.1, timeout))
        return port
    }
}
