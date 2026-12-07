import SwiftUI
import AppKit

func launchBackground(dark: Bool) -> Color {
    dark ? Color(red: 24.0 / 255, green: 25.0 / 255, blue: 27.0 / 255) : .white
}

struct SetupView: View {
    @EnvironmentObject var server: ServerProcess
    var dark = true
    var pageFailure: String?
    var retryPage: (() -> Void)?

    var body: some View {
        StartupScreen(phase: server.phase, logs: server.logs, previousFailure: server.previousFailure,
                      dark: dark, pageFailure: pageFailure,
                      retryServer: { server.retry() },
                      retryPage: {
                          if let pageFailure { server.beginRetry(after: pageFailure) }
                          retryPage?()
                      })
    }
}

struct StartupScreen: View {
    let phase: ServerPhase
    let logs: [String]
    var previousFailure: String?
    var dark = true
    var pageFailure: String?
    var retryServer: () -> Void = {}
    var retryPage: () -> Void = {}
    var staticPreview = false
    @State private var details = false

    var retriesPage: Bool {
        if case .running = phase { return pageFailure != nil }
        return false
    }

    private var failureMessage: String? {
        if case .failed(let message) = phase { return message }
        return retriesPage ? pageFailure : nil
    }
    private var caption: String {
        if case .failed = phase { return "本地服务启动失败" }
        if retriesPage { return "工作区页面暂未就绪" }
        switch phase {
        case .idle: return "准备工作区"
        case .locatingPython: return "检查本地环境"
        case .installingDependencies: return "安装运行依赖"
        case .startingServer: return "启动本地服务"
        case .running: return "载入工作区"
        case .failed: return "本地服务启动失败"
        }
    }

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                launchBackground(dark: dark).ignoresSafeArea()
                if staticPreview {
                    launchContent(minHeight: geometry.size.height)
                } else {
                    ScrollView(.vertical, showsIndicators: false) {
                        launchContent(minHeight: geometry.size.height)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .environment(\.colorScheme, dark ? .dark : .light)
    }

    private func launchContent(minHeight: CGFloat) -> some View {
        VStack(spacing: 12) {
            Spacer(minLength: 24)
            Text(caption)
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(.secondary)
                .accessibilityAddTraits(failureMessage == nil ? [] : .isHeader)
            if let message = failureMessage { failure(message) }
            if !logs.isEmpty || previousFailure != nil { diagnostics }
            Spacer(minLength: 24)
        }
        .frame(maxWidth: 430)
        .padding(.horizontal, 24)
        .frame(maxWidth: .infinity, minHeight: minHeight)
    }

    private func diagnosticLines(_ current: [String]) -> [String] {
        guard let previousFailure else { return current }
        return ["上次失败：" + previousFailure, "本次启动日志"] + current
    }

    private var diagnostics: some View {
        VStack(spacing: 10) {
            Button {
                details.toggle()
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: "chevron.right").font(.system(size: 8, weight: .semibold))
                        .rotationEffect(.degrees(details ? 90 : 0))
                    Text("启动详情").font(.system(size: 10))
                }
                .foregroundStyle(.secondary)
                .padding(.vertical, 4)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(details ? "已展开" : "已收起")
            if details {
                ScrollView {
                    Text(diagnosticLines(Array(logs.suffix(20))).joined(separator: "\n"))
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(12)
                }
                .frame(height: 105)
                .background(Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
            }
        }
        .frame(maxWidth: 430)
        .opacity(logs.isEmpty && previousFailure == nil ? 0 : 1)
        .disabled(logs.isEmpty && previousFailure == nil)
    }

    private func failure(_ message: String) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(message)
                .font(.system(size: 12))
                .foregroundStyle(Color.primary)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            HStack(spacing: 12) {
                Button(retriesPage ? "重新载入页面" : "重新启动", action: retriesPage ? retryPage : retryServer).buttonStyle(.borderedProminent)
                Button {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(([message] + diagnosticLines(logs)).joined(separator: "\n"), forType: .string)
                } label: {
                    Text("复制诊断信息")
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(.primary)
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .background(Color.primary.opacity(0.07), in: RoundedRectangle(cornerRadius: 5))
                }
                .buttonStyle(.plain)
            }
            .controlSize(.small)
        }
        .padding(18)
        .frame(maxWidth: 430, alignment: .leading)
        .background(Color.red.opacity(0.09), in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(.red.opacity(0.15), lineWidth: 1))
    }
}
