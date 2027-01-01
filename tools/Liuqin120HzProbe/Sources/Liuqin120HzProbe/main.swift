import CryptoKit
import Darwin
import Foundation
import AppKit

struct Options {
    var duration: Int = 30
    var interval: Int = 100
    var output: URL?
    var keepLogs = false
    var noZip = false

    init(arguments: [String] = Array(CommandLine.arguments.dropFirst())) throws {
        var args = arguments
        while !args.isEmpty {
            let item = args.removeFirst()
            switch item {
            case "--duration":
                guard let value = args.first, let seconds = Int(value), (1...300).contains(seconds) else {
                    throw ProbeError.usage("--duration 需要 1 到 300 秒")
                }
                duration = seconds
                args.removeFirst()
            case "--interval":
                guard let value = args.first, let milliseconds = Int(value), (50...5000).contains(milliseconds) else {
                    throw ProbeError.usage("--interval 需要 50 到 5000 毫秒")
                }
                interval = milliseconds
                args.removeFirst()
            case "--output":
                guard let value = args.first, !value.isEmpty else {
                    throw ProbeError.usage("--output 需要一个目录")
                }
                output = URL(fileURLWithPath: value, isDirectory: true)
                args.removeFirst()
            case "--keep-logs":
                keepLogs = true
            case "--no-zip":
                noZip = true
            case "--help", "-h":
                print(Options.help)
                exit(0)
            default:
                throw ProbeError.usage("未知参数 \(item)")
            }
        }
    }

    static let help = """
    Liuqin120HzProbe 只读采集工具

    用法
      Liuqin120HzProbe [--duration 30] [--interval 100] [--output DIR]
                       [--keep-logs] [--no-zip]

    --duration  动态采样秒数，范围 1 到 300，默认 30
    --interval  采样间隔毫秒，范围 50 到 5000，默认 100
    --output    输出目录，默认写入当前目录
    --keep-logs 保留 log show 的原始文本，默认进行脱敏
    --no-zip    只保留目录，不创建 zip
    """
}

enum ProbeError: Error, CustomStringConvertible {
    case usage(String)
    case command(String)

    var description: String {
        switch self {
        case .usage(let message): return "参数错误：\(message)\n\n\(Options.help)"
        case .command(let message): return "命令错误：\(message)"
        }
    }
}

struct CommandResult {
    let command: String
    let status: Int32
    let output: String
}

final class Probe {
    private let options: Options
    private let fm = FileManager.default
    private let timebase: mach_timebase_info_data_t = {
        var value = mach_timebase_info_data_t()
        mach_timebase_info(&value)
        return value
    }()
    private let sysctlNames = [
        "kern.unixnu_disp_diag",
        "kern.unixnu_touch_diag",
        "kern.unixnu_charger_diag",
        "kern.unixnu_power_mode",
        "kern.unixnu_ws_priority",
        "kern.unixnu_ws_bypasses",
        "kern.unixnu_panel_bias_sleep",
        "kern.unixnu_fp_calls",
        "kern.unixnu_dt_miss",
        "kern.unixnu_wifi_diag",
        "kern.unixnu_wifi_log",
        "kern.unixnu_ufs_ah8",
        "kern.unixnu_ufs_readv",
        "hw.tbfrequency",
        "hw.memsize",
        "hw.ncpu",
        "machdep.cpu.brand_string",
    ]

    init(options: Options) {
        self.options = options
    }

    func run(progress: @escaping (String) -> Void = { print($0) }) throws -> URL {
        let root = try makeOutputDirectory()
        progress("输出目录：\(root.path)")
        try writeText("README.txt", to: root, content: instructions())
        try writeJSON("run.json", to: root, object: [
            "tool": "Liuqin120HzProbe",
            "version": "0.1",
            "started_at": ISO8601DateFormatter().string(from: Date()),
            "duration_seconds": options.duration,
            "interval_milliseconds": options.interval,
            "redaction": options.keepLogs ? "command output except log show" : "all collected text",
        ])

        progress("正在采集系统和显示信息")
        try collectStatic(to: root)
        progress("正在动态采样触控和显示诊断")
        try collectSamples(to: root)
        try writeManifest(to: root)

        if !options.noZip {
            let zip = root.deletingLastPathComponent().appendingPathComponent(root.lastPathComponent + ".zip")
            try zipDirectory(root, to: zip)
            progress("回传文件：\(zip.path)")
        }
        progress("采集完成。请先打开 README.txt，再回传 zip 文件。")
        return root
    }

    private func makeOutputDirectory() throws -> URL {
        let base = options.output ?? URL(fileURLWithPath: FileManager.default.currentDirectoryPath, isDirectory: true)
        let stamp = DateFormatter()
        stamp.locale = Locale(identifier: "en_US_POSIX")
        stamp.dateFormat = "yyyyMMdd-HHmmss"
        let root = base.appendingPathComponent("Liuqin120HzProbe-\(stamp.string(from: Date()))", isDirectory: true)
        try fm.createDirectory(at: root, withIntermediateDirectories: true)
        return root
    }

    private func collectStatic(to root: URL) throws {
        let commands: [(String, [String])] = [
            ("system/sw_vers.txt", ["/usr/bin/sw_vers"]),
            ("system/uname.txt", ["/usr/bin/uname", "-a"]),
            ("system/sysctl_all.txt", ["/usr/sbin/sysctl", "-a"]),
            ("system/sysctl_names.txt", ["/usr/sbin/sysctl", "-n"] + sysctlNames),
            ("system/display.txt", ["/usr/sbin/system_profiler", "SPDisplaysDataType", "-detailLevel", "mini"]),
            ("system/hardware.txt", ["/usr/sbin/system_profiler", "SPHardwareDataType", "-detailLevel", "mini"]),
            ("system/pmset_batt.txt", ["/usr/bin/pmset", "-g", "batt"]),
            ("system/pmset_therm.txt", ["/usr/bin/pmset", "-g", "therm"]),
            ("system/ioreg_display.txt", ["/usr/sbin/ioreg", "-r", "-c", "IODisplayConnect", "-l", "-w", "0"]),
        ]
        for (relative, command) in commands {
            let result = try run(command)
            try writeText(relative, to: root, content: rendered(result, redactOutput: true))
        }

        let logCommand = [
            "/usr/bin/log", "show", "--last", "2m", "--style", "compact",
            "--predicate", "process == \"WindowServer\" OR eventMessage CONTAINS[c] \"liuqin\"",
        ]
        let log = try run(logCommand)
        try writeText("system/log-windowserver.txt", to: root, content: rendered(log, redactOutput: !options.keepLogs))
    }

    private func collectSamples(to root: URL) throws {
        let csvURL = root.appendingPathComponent("samples.csv")
        fm.createFile(atPath: csvURL.path, contents: nil)
        let handle = try FileHandle(forWritingTo: csvURL)
        defer { try? handle.close() }
        let header = "epoch_ms,monotonic_ns,elapsed_ms,disp_diag,touch_diag,charger_diag,power_mode,ws_priority,ws_bypasses,pmset_batt\n"
        handle.write(Data(header.utf8))

        let start = Date()
        let deadline = start.addingTimeInterval(TimeInterval(options.duration))
        let sampleNames = [
            "kern.unixnu_disp_diag",
            "kern.unixnu_touch_diag",
            "kern.unixnu_charger_diag",
            "kern.unixnu_power_mode",
            "kern.unixnu_ws_priority",
            "kern.unixnu_ws_bypasses",
        ]
        while Date() < deadline {
            let now = Date()
            let monotonic = monotonicNanoseconds()
            let values = sampleNames.reduce(into: [String: String]()) { result, name in
                result[name] = readSysctl(name)
            }
            let batt = (try? run(["/usr/bin/pmset", "-g", "batt"]).output) ?? "<unavailable>"
            let row = [
                String(Int64(now.timeIntervalSince1970 * 1000)),
                String(monotonic),
                String(Int64(now.timeIntervalSince(start) * 1000)),
                csv(values["kern.unixnu_disp_diag"]),
                csv(values["kern.unixnu_touch_diag"]),
                csv(values["kern.unixnu_charger_diag"]),
                csv(values["kern.unixnu_power_mode"]),
                csv(values["kern.unixnu_ws_priority"]),
                csv(values["kern.unixnu_ws_bypasses"]),
                csv(redact(batt).trimmingCharacters(in: .whitespacesAndNewlines)),
            ].joined(separator: ",") + "\n"
            handle.write(Data(row.utf8))
            Thread.sleep(forTimeInterval: TimeInterval(options.interval) / 1000)
        }
    }

    private func monotonicNanoseconds() -> UInt64 {
        let ticks = mach_absolute_time()
        return UInt64(Double(ticks) * Double(timebase.numer) / Double(timebase.denom))
    }

    private func readSysctl(_ name: String) -> String {
        guard let result = try? run(["/usr/sbin/sysctl", "-n", name]), result.status == 0 else {
            return "<unavailable>"
        }
        return result.output.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func rendered(_ result: CommandResult, redactOutput: Bool) -> String {
        let output = redactOutput ? redact(result.output) : result.output
        return "# command: \(result.command)\n# exit_status: \(result.status)\n\n\(output)"
    }

    private func writeManifest(to root: URL) throws {
        var entries: [[String: Any]] = []
        let enumerator = fm.enumerator(at: root, includingPropertiesForKeys: [.isRegularFileKey], options: [.skipsHiddenFiles])
        while let item = enumerator?.nextObject() as? URL {
            let values = try item.resourceValues(forKeys: [.isRegularFileKey])
            guard values.isRegularFile == true else { continue }
            let bytes = try Data(contentsOf: item)
            entries.append([
                "path": item.path.replacingOccurrences(of: root.path + "/", with: ""),
                "bytes": bytes.count,
                "sha256": SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined(),
            ])
        }
        try writeJSON("manifest.json", to: root, object: ["files": entries.sorted { ($0["path"] as? String ?? "") < ($1["path"] as? String ?? "") }])
    }

    private func run(_ command: [String]) throws -> CommandResult {
        guard let executable = command.first else { throw ProbeError.command("空命令") }
        let process = Process()
        let pipe = Pipe()
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = Array(command.dropFirst())
        process.standardOutput = pipe
        process.standardError = pipe
        do {
            try process.run()
        } catch {
            return CommandResult(command: command.joined(separator: " "), status: -1, output: "无法执行：\(error)\n")
        }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return CommandResult(command: command.joined(separator: " "), status: process.terminationStatus, output: String(decoding: data, as: UTF8.self))
    }

    private func redact(_ input: String) -> String {
        var text = input
        let patterns = [
            #"(?i)(serial[-_ ]?number|serial|uuid|hardware[-_ ]?uuid|platform[-_ ]?uuid|IOPlatformUUID|IORegistryEntryID)\s*[:=]\s*[^\n]+"#,
            #"(?i)([0-9a-f]{2}:){5}[0-9a-f]{2}"#,
            #"(?i)(en0|en1|awdl0|bridge[0-9]+)\s*[:=]\s*[0-9a-f:]{17}"#,
        ]
        for pattern in patterns {
            if let expression = try? NSRegularExpression(pattern: pattern) {
                let range = NSRange(text.startIndex..<text.endIndex, in: text)
                text = expression.stringByReplacingMatches(in: text, options: [], range: range, withTemplate: "[REDACTED]")
            }
        }
        return text
    }

    private func csv(_ value: String?) -> String {
        let text = value ?? "<unavailable>"
        return "\"" + text.replacingOccurrences(of: "\"", with: "\"\"").replacingOccurrences(of: "\n", with: "\\n") + "\""
    }

    private func writeText(_ relative: String, to root: URL, content: String) throws {
        let url = root.appendingPathComponent(relative)
        try fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try content.write(to: url, atomically: true, encoding: .utf8)
    }

    private func writeJSON(_ relative: String, to root: URL, object: [String: Any]) throws {
        let data = try JSONSerialization.data(withJSONObject: object, options: [.prettyPrinted, .sortedKeys])
        try writeText(relative, to: root, content: String(decoding: data, as: UTF8.self) + "\n")
    }

    private func zipDirectory(_ directory: URL, to zip: URL) throws {
        let result = try run(["/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", directory.path, zip.path])
        guard result.status == 0 else { throw ProbeError.command(result.output) }
    }

    private func instructions() -> String {
        """
        Liuqin120HzProbe 只读采集结果

        采集内容
        - samples.csv 记录动态 sysctl、充电状态和时间戳
        - system/ 保存系统版本、显示器、硬件、IORegistry 和诊断接口
        - manifest.json 保存每个文件的大小和 SHA-256

        回传前检查
        1. 确认没有把个人文件复制到输出目录
        2. 默认输出已对序列号、UUID 和 MAC 地址做脱敏
        3. 如果使用 --keep-logs，请先人工检查 system/log-windowserver.txt

        采样建议
        1. 启动工具后保持桌面静止 5 秒
        2. 连续滑动 10 秒
        3. 再静止 5 秒
        4. 如果要复现掉帧，记录复现动作和大致时间点

        这个工具不会修改启动参数、分区、系统设置，也不会联网上传数据。
        """
    }
}

final class ProbeAppDelegate: NSObject, NSApplicationDelegate {
    private var window: NSWindow!
    private var status: NSTextField!

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        let frame = NSRect(x: 0, y: 0, width: 560, height: 180)
        window = NSWindow(contentRect: frame, styleMask: [.titled, .closable], backing: .buffered, defer: false)
        window.title = "Liuqin 120 Hz 采集"
        window.center()

        status = NSTextField(labelWithString: "准备开始只读采集…")
        status.frame = NSRect(x: 28, y: 72, width: 504, height: 54)
        status.lineBreakMode = .byWordWrapping
        status.maximumNumberOfLines = 3
        window.contentView?.addSubview(status)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            do {
                var options = try Options(arguments: [])
                let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first
                options.output = documents?.appendingPathComponent("Liuqin120HzProbe", isDirectory: true)
                let root = try Probe(options: options).run { message in
                    DispatchQueue.main.async {
                        self?.status.stringValue = message
                    }
                }
                DispatchQueue.main.async {
                    self?.status.stringValue = "采集完成，Finder 将打开结果目录。\n\(root.path)"
                    NSWorkspace.shared.activateFileViewerSelecting([root])
                }
            } catch {
                DispatchQueue.main.async {
                    let alert = NSAlert(error: error)
                    alert.alertStyle = .critical
                    alert.messageText = "采集失败"
                    alert.runModal()
                    self?.status.stringValue = "采集失败：\(error)"
                }
            }
        }
    }
}

if Bundle.main.bundleURL.pathExtension.lowercased() == "app" {
    let application = NSApplication.shared
    let delegate = ProbeAppDelegate()
    application.delegate = delegate
    application.run()
} else {
    do {
        try Probe(options: Options()).run()
    } catch {
        FileHandle.standardError.write(Data("\(error)\n".utf8))
        exit(2)
    }
}
