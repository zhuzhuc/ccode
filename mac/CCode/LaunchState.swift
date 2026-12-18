import Foundation
import Combine

/// One page attempt owns its callbacks and watchdog. Late completions from an
/// abandoned navigation cannot dismiss the error/retry screen of a newer one.
@MainActor
final class LaunchState: ObservableObject {
    @Published private(set) var pageReady = false
    @Published private(set) var pageError: String?
    private var attempt: UUID?
    private var watchdog: Task<Void, Never>?

    func ensurePageStarted(timeout: Double = 30) {
        guard attempt == nil else { return }
        beginPage(UUID(), timeout: timeout)
    }

    func beginPage(_ token: UUID, timeout: Double = 30) {
        watchdog?.cancel()
        attempt = token
        // A healthy reload keeps the previous page visible until replacement.
        // Errors/retries and first launch already have pageReady == false.
        pageError = nil
        watchdog = Task { [weak self] in
            do { try await Task.sleep(nanoseconds: UInt64(max(0, timeout) * 1_000_000_000)) }
            catch { return }
            self?.failed(token, message: "工作区页面加载超时。本地服务可能仍在运行，可以重试载入页面。")
        }
    }

    func ready(_ token: UUID) {
        guard token == attempt else { return }
        watchdog?.cancel()
        pageError = nil
        pageReady = true
    }

    func failed(_ token: UUID, message: String) {
        guard token == attempt else { return }
        watchdog?.cancel()
        pageReady = false
        pageError = message
    }

    func resetPage() {
        watchdog?.cancel()
        watchdog = nil
        attempt = nil
        pageReady = false
        pageError = nil
    }

    func stop() {
        resetPage()
    }

    deinit { watchdog?.cancel() }
}
