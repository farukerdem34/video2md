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

func startCapture() async throws {
    let content = try await SCShareableContent.current
    guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() })
        ?? content.displays.first
    else {
        fail("no display available to capture", 1)
    }

    let filter = SCContentFilter(display: display, excludingWindows: [])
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

Task {
    do {
        try await startCapture()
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
