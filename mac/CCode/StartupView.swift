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
    @State private var spinning = false
    @State private var barPhase: CGFloat = -0.35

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

    private var surfaceColor: Color {
        dark ? Color(red: 53.0 / 255, green: 52.0 / 255, blue: 52.0 / 255)
             : .white
    }

    private var hairlineColor: Color {
        dark ? Color.white.opacity(0.09) : Color(red: 15.0 / 255, green: 23.0 / 255, blue: 42.0 / 255).opacity(0.09)
    }

    private var accentStart: Color { Color(red: 77.0 / 255, green: 107.0 / 255, blue: 254.0 / 255) }
    private var accentEnd: Color { Color(red: 99.0 / 255, green: 102.0 / 255, blue: 241.0 / 255) }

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
        .onAppear {
            guard !staticPreview else { return }
            withAnimation(.linear(duration: 0.85).repeatForever(autoreverses: false)) {
                spinning = true
            }
            withAnimation(.easeInOut(duration: 1.35).repeatForever(autoreverses: false)) {
                barPhase = 1.05
            }
        }
    }

    private func launchContent(minHeight: CGFloat) -> some View {
        VStack(spacing: 16) {
            Spacer(minLength: 28)

            // Brand emblem + wordmark (parity with win/src/startup.rs & Ccode brand identity)
            VStack(spacing: 12) {
                ZStack {
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .fill(LinearGradient(
                            colors: [
                                Color(red: 20.0 / 255, green: 24.0 / 255, blue: 36.0 / 255),
                                Color(red: 5.0 / 255, green: 6.0 / 255, blue: 9.0 / 255)
                            ],
                            startPoint: .top, endPoint: .bottom
                        ))
                        .frame(width: 58, height: 58)
                        .shadow(color: Color(red: 79.0 / 255, green: 143.0 / 255, blue: 255.0 / 255).opacity(dark ? 0.30 : 0.18), radius: 16, y: 8)
                        .overlay(
                            RoundedRectangle(cornerRadius: 16, style: .continuous)
                                .strokeBorder(Color.white.opacity(0.14), lineWidth: 1)
                        )
                    CcodeMarkShape()
                        .fill(LinearGradient(
                            colors: [
                                Color(red: 79.0 / 255, green: 143.0 / 255, blue: 255.0 / 255),
                                Color(red: 186.0 / 255, green: 212.0 / 255, blue: 255.0 / 255)
                            ],
                            startPoint: .leading, endPoint: .trailing
                        ))
                        .frame(width: 44, height: 44)
                }
                Text("Ccode")
                    .font(.system(size: 21, weight: .bold))
                    .tracking(-0.4)
                    .foregroundStyle(LinearGradient(
                        colors: dark
                            ? [Color(red: 94.0 / 255, green: 154.0 / 255, blue: 255.0 / 255),
                               Color(red: 209.0 / 255, green: 219.0 / 255, blue: 255.0 / 255)]
                            : [Color(red: 58.0 / 255, green: 98.0 / 255, blue: 165.0 / 255),
                               Color(red: 135.0 / 255, green: 141.0 / 255, blue: 165.0 / 255)],
                        startPoint: .leading, endPoint: .trailing
                    ))
            }

            // Status pill with spinner
            HStack(spacing: 10) {
                if failureMessage == nil {
                    Circle()
                        .trim(from: 0.08, to: 0.72)
                        .stroke(
                            AngularGradient(colors: [accentStart, accentEnd], center: .center),
                            style: StrokeStyle(lineWidth: 2, lineCap: .round)
                        )
                        .frame(width: 14, height: 14)
                        .rotationEffect(.degrees(spinning ? 360 : 0))
                }
                Text(caption)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(.secondary)
                    .accessibilityAddTraits(failureMessage == nil ? [] : .isHeader)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 7)
            .background(surfaceColor, in: Capsule())
            .overlay(Capsule().strokeBorder(hairlineColor, lineWidth: 1))

            if failureMessage == nil {
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Capsule().fill(hairlineColor)
                        Capsule()
                            .fill(LinearGradient(colors: [accentStart, accentEnd],
                                                 startPoint: .leading, endPoint: .trailing))
                            .frame(width: geo.size.width * 0.36)
                            .offset(x: staticPreview ? geo.size.width * 0.25 : geo.size.width * barPhase)
                    }
                    .clipShape(Capsule())
                }
                .frame(width: 220, height: 3)
            }

            if let message = failureMessage { failure(message) }
            if !logs.isEmpty || previousFailure != nil { diagnostics }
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

/// Exact geometric interlocking Ccode brand mark (normalized from 32x32 viewBox).
private struct CcodeMarkShape: Shape {
    func path(in rect: CGRect) -> Path {
        let sx = rect.width / 32.0
        let sy = rect.height / 32.0
        func pt(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: rect.minX + x * sx, y: rect.minY + y * sy)
        }
        var p = Path()
        p.move(to: pt(7.01, 13.78))
        p.addLine(to: pt(10.03, 11.63))
        p.addLine(to: pt(14.32, 17.67))
        p.addLine(to: pt(17.50, 15.41))
        p.addLine(to: pt(19.64, 18.43))
        p.addLine(to: pt(13.44, 22.84))
        p.closeSubpath()

        p.move(to: pt(24.99, 18.22))
        p.addLine(to: pt(21.97, 20.37))
        p.addLine(to: pt(17.68, 14.33))
        p.addLine(to: pt(14.50, 16.59))
        p.addLine(to: pt(12.36, 13.57))
        p.addLine(to: pt(18.56, 9.16))
        p.closeSubpath()
        return p
    }
}
