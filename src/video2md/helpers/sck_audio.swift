import AudioToolbox
import CoreGraphics
import CoreMedia
import Dispatch
import Foundation
import ScreenCaptureKit

let sampleRate: Int = 16000

var streamRef: SCStream?
var outputRef: AudioOutput?
var signalSources: [DispatchSourceSignal] = []

func fail(_ message: String, _ code: Int32) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(code)
}

func writeAll(_ pointer: UnsafeRawPointer, _ count: Int) -> Bool {
    var offset = 0
    while offset < count {
        let written = write(STDOUT_FILENO, pointer.advanced(by: offset), count - offset)
        if written > 0 {
            offset += written
        } else if written < 0 && errno == EINTR {
            continue
        } else {
            return false
        }
    }
    return true
}

struct CaptureSelector {
    var apps: [String] = []
    var windowTitle: String?
}

func parseArguments() -> CaptureSelector {
    var selector = CaptureSelector()
    for argument in CommandLine.arguments.dropFirst() {
        if argument.hasPrefix("--app=") {
            let value = String(argument.dropFirst("--app=".count))
            if value.isEmpty { fail("--app requires a value", 1) }
            selector.apps.append(value)
        } else if argument.hasPrefix("--window-title=") {
            let value = String(argument.dropFirst("--window-title=".count))
            if value.isEmpty { fail("--window-title requires a value", 1) }
            selector.windowTitle = value
        } else {
            fail("unknown argument: \(argument)", 1)
        }
    }
    if !selector.apps.isEmpty && selector.windowTitle != nil {
        fail("--app and --window-title are mutually exclusive", 1)
    }
    return selector
}

final class AudioOutput: NSObject, SCStreamOutput, SCStreamDelegate {
    private var checkedFormat = false

    func stream(
        _ stream: SCStream,
        didOutputSampleBuffer sampleBuffer: CMSampleBuffer,
        of type: SCStreamOutputType
    ) {
        guard type == .audio,
              CMSampleBufferIsValid(sampleBuffer),
              let format = CMSampleBufferGetFormatDescription(sampleBuffer),
              let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(format)?.pointee
        else { return }

        if !checkedFormat {
            checkedFormat = true
            guard asbd.mFormatID == kAudioFormatLinearPCM,
                  asbd.mFormatFlags & kAudioFormatFlagIsFloat != 0,
                  asbd.mFormatFlags & kAudioFormatFlagIsBigEndian == 0,
                  asbd.mBitsPerChannel == 32,
                  asbd.mSampleRate == Float64(sampleRate),
                  asbd.mChannelsPerFrame == 1
            else {
                fail(
                    "unexpected audio format (id=\(asbd.mFormatID) flags=\(asbd.mFormatFlags) "
                        + "bits=\(asbd.mBitsPerChannel) rate=\(asbd.mSampleRate) "
                        + "ch=\(asbd.mChannelsPerFrame))",
                    1
                )
            }
        }

        var bufferList = AudioBufferList()
        var blockBuffer: CMBlockBuffer?
        let status = CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(
            sampleBuffer,
            bufferListSizeNeededOut: nil,
            bufferListOut: &bufferList,
            bufferListSize: MemoryLayout<AudioBufferList>.size,
            blockBufferAllocator: nil,
            blockBufferMemoryAllocator: nil,
            flags: 0,
            blockBufferOut: &blockBuffer
        )
        guard status == noErr else { return }

        let buffers = UnsafeMutableAudioBufferListPointer(&bufferList)
        for buffer in buffers {
            guard let data = buffer.mData, buffer.mDataByteSize > 0 else { continue }
            if !writeAll(UnsafeRawPointer(data), Int(buffer.mDataByteSize)) {
                exit(0)
            }
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        fail("stream stopped: \(error.localizedDescription)", 1)
    }
}

func mainDisplay(in content: SCShareableContent) -> SCDisplay {
    guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() })
        ?? content.displays.first
    else {
        fail("no display available to capture", 1)
    }
    return display
}

func resolveApplications(
    _ tokens: [String],
    in content: SCShareableContent
) -> [SCRunningApplication] {
    var resolved: [SCRunningApplication] = []
    var seen = Set<pid_t>()
    for token in tokens {
        let needle = token.lowercased()
        let exact = content.applications.filter {
            $0.applicationName.lowercased() == needle
                || $0.bundleIdentifier.lowercased() == needle
        }
        let matches = exact.isEmpty
            ? content.applications.filter {
                $0.applicationName.lowercased().contains(needle)
                    || $0.bundleIdentifier.lowercased().contains(needle)
            }
            : exact
        if matches.isEmpty {
            let available = content.applications
                .map { "  \($0.applicationName) (\($0.bundleIdentifier))" }
                .sorted()
                .joined(separator: "\n")
            fail(
                "no running application matches '\(token)'. "
                    + "Available applications:\n\(available)",
                1
            )
        }
        for application in matches where seen.insert(application.processID).inserted {
            resolved.append(application)
        }
    }
    return resolved
}

func resolveWindow(_ title: String, in content: SCShareableContent) -> SCWindow {
    let needle = title.lowercased()
    func text(of window: SCWindow) -> String { window.title ?? "" }

    let onScreen = content.windows.filter {
        $0.isOnScreen && !text(of: $0).isEmpty
    }
    let matches = onScreen.filter {
        text(of: $0).lowercased().contains(needle)
    }
    if matches.count == 1 { return matches[0] }

    let candidates = matches.isEmpty ? onScreen : matches
    let listing = candidates.isEmpty
        ? "  (no on-screen windows with titles)"
        : candidates.map {
            let owner = $0.owningApplication?.applicationName ?? "?"
            return "  \(text(of: $0)) -- \(owner)"
        }.sorted().joined(separator: "\n")
    let reason = matches.isEmpty
        ? "no on-screen window matches"
        : "more than one on-screen window matches"
    fail("\(reason) '\(title)'. Candidates:\n\(listing)", 1)
}

func makeFilter(
    for selector: CaptureSelector,
    in content: SCShareableContent
) -> SCContentFilter {
    if let title = selector.windowTitle {
        return SCContentFilter(desktopIndependentWindow: resolveWindow(title, in: content))
    }
    if !selector.apps.isEmpty {
        let applications = resolveApplications(selector.apps, in: content)
        // shortcut: app capture is anchored to the main display; if SCK delivers
        // no audio for apps living only on a secondary display, pick the display
        // whose frame intersects the app's largest on-screen window.
        return SCContentFilter(
            display: mainDisplay(in: content),
            including: applications,
            exceptingWindows: []
        )
    }
    return SCContentFilter(display: mainDisplay(in: content), excludingWindows: [])
}

func startCapture(_ selector: CaptureSelector) async throws {
    let content = try await SCShareableContent.current
    let filter = makeFilter(for: selector, in: content)
    let config = SCStreamConfiguration()
    config.capturesAudio = true
    config.sampleRate = sampleRate
    config.channelCount = 1
    config.excludesCurrentProcessAudio = true
    config.width = 2
    config.height = 2
    config.minimumFrameInterval = CMTime(value: 1, timescale: 1)
    config.showsCursor = false

    let audioQueue = DispatchQueue(label: "video2md.sck.audio")
    let output = AudioOutput()
    let stream = SCStream(filter: filter, configuration: config, delegate: output)
    try stream.addStreamOutput(output, type: .audio, sampleHandlerQueue: audioQueue)
    try stream.addStreamOutput(output, type: .screen, sampleHandlerQueue: .global(qos: .utility))
    try await stream.startCapture()

    streamRef = stream
    outputRef = output
}

signal(SIGPIPE, SIG_IGN)
for sig in [SIGINT, SIGTERM] {
    signal(sig, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
    source.setEventHandler {
        fflush(stdout)
        exit(0)
    }
    source.resume()
    signalSources.append(source)
}

let selector = parseArguments()
Task {
    do {
        try await startCapture(selector)
    } catch {
        let error = error as NSError
        if error.domain == SCStreamErrorDomain && error.code == -3801 {
            fail(
                "Screen Recording permission denied. Enable the terminal app in "
                    + "System Settings > Privacy & Security > Screen & System Audio Recording, "
                    + "then restart the terminal.",
                2
            )
        }
        fail(
            "capture failed: \(error.localizedDescription) "
                + "(domain=\(error.domain) code=\(error.code))",
            1
        )
    }
}

RunLoop.main.run()
