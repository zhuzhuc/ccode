import SwiftUI
import AppKit

func launchBackground(dark: Bool) -> Color {
    let key = dark ? "ccode_canvas_dark" : "ccode_canvas_light"
    if let hex = UserDefaults.standard.string(forKey: key), hex.count == 7,
       hex.first == "#", let rgb = UInt32(hex.dropFirst(), radix: 16) {
        return Color(red: Double(rgb >> 16) / 255, green: Double((rgb >> 8) & 255) / 255,
                     blue: Double(rgb & 255) / 255)
    }
    return dark ? Color(white: 24.0 / 255)
         : Color(red: 252.0 / 255, green: 252.0 / 255, blue: 253.0 / 255)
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
    @State private var revealed = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var retriesPage: Bool {
        if case .running = phase { return pageFailure != nil }
        return false
    }

    private var failureMessage: String? {
        if case .failed(let message) = phase { return message }
        return retriesPage ? pageFailure : nil
    }

    private var surfaceColor: Color {
        dark ? Color(red: 53.0 / 255, green: 52.0 / 255, blue: 52.0 / 255)
             : .white
    }

    private var hairlineColor: Color {
        dark ? Color.white.opacity(0.09) : Color(red: 15.0 / 255, green: 23.0 / 255, blue: 42.0 / 255).opacity(0.09)
    }

    private var accentStart: Color { Color(red: 77.0 / 255, green: 107.0 / 255, blue: 254.0 / 255) }

    private var stageTitle: String {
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
                // Ambient halo matching the Windows boot screen
                Ellipse()
                    .fill(
                        RadialGradient(
                            colors: [accentStart.opacity(dark ? 0.18 : 0.10), .clear],
                            center: .center,
                            startRadius: 8,
                            endRadius: 230
                        )
                    )
                    .frame(width: 460, height: 280)
                    .allowsHitTesting(false)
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
        .onAppear { revealed = true }
    }

    private static let logos = ["light", "dark"].map { theme -> NSImage? in
        guard let url = Bundle.main.resourceURL else { return nil }
        return NSImage(contentsOf: url.appendingPathComponent("server/ccode/static/ccode-logo-\(theme).png"))
    }

    private func launchContent(minHeight: CGFloat) -> some View {
        // Transparent gaps between glyphs in the 738 × 175 logo, excluding the icon.
        let edges: [CGFloat] = [115, 273, 383, 500, 617, 738]
        let immediate = staticPreview || reduceMotion
        let visible = immediate || revealed
        return VStack(spacing: 16) {
            Spacer(minLength: 28)
            if let logo = Self.logos[dark ? 1 : 0] {
                ZStack {
                    ForEach(0..<5, id: \.self) { i in
                        Image(nsImage: logo)
                            .resizable()
                            .frame(width: 221.4, height: 52.5)
                            .mask(alignment: .leading) {
                                Rectangle()
                                    .frame(width: (edges[i+1] - edges[i]) * 0.3)
                                    .offset(x: edges[i] * 0.3)
                            }
                            .opacity(visible ? 1 : 0)
                            .offset(y: visible ? 0 : 3)
                            .animation(immediate ? nil : .easeOut(duration: 0.18).delay(Double(i) * 0.105), value: revealed)
                    }
                }
                .offset(x: -17.25)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Ccode")
            } else {
                Text("Ccode").font(.system(size: 44, weight: .bold))
            }
            HStack(spacing: 8) {
                Circle()
                    .fill(failureMessage == nil ? Color.accentColor : Color.red)
                    .frame(width: 7, height: 7)
                    .accessibilityHidden(true)
                Text(stageTitle)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(.secondary)
            }
            if let message = failureMessage {
                failure(message)
                if !logs.isEmpty || previousFailure != nil { diagnostics }
            }
            Spacer(minLength: 28)
        }
        .frame(maxWidth: 468)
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
                    Text("启动详情").font(.system(size: 11))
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
                .frame(height: 115)
                .background(surfaceColor, in: RoundedRectangle(cornerRadius: 10))
                .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(hairlineColor, lineWidth: 1))
            }
        }
        .frame(maxWidth: 440)
        .opacity(logs.isEmpty && previousFailure == nil ? 0 : 1)
        .disabled(logs.isEmpty && previousFailure == nil)
    }

    private func failure(_ message: String) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(message)
                .font(.system(size: 12.5))
                .foregroundStyle(Color.primary)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            HStack(spacing: 10) {
                Button(retriesPage ? "重新载入页面" : "重新启动", action: retriesPage ? retryPage : retryServer)
                    .buttonStyle(.borderedProminent)
                Button {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(([message] + diagnosticLines(logs)).joined(separator: "\n"), forType: .string)
                } label: {
                    Text("复制诊断信息")
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(.primary)
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .background(Color.primary.opacity(0.07), in: RoundedRectangle(cornerRadius: 6))
                }
                .buttonStyle(.plain)
            }
            .controlSize(.small)
        }
        .padding(18)
        .frame(maxWidth: 440, alignment: .leading)
        .background(Color.red.opacity(dark ? 0.11 : 0.07), in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(.red.opacity(0.26), lineWidth: 1))
    }
}
