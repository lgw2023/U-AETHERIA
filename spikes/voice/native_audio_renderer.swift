// V06 macOS native offline audio renderer bridge.
//
// Uses AVFoundation AVAudioEngine in offline manual rendering mode only:
// no audio device, microphone, speaker, hardware I/O, network, or third-party
// dependency is used. A persistent helper speaks line-delimited JSON over
// stdin/stdout with the Python AudioOutput adapter.
//
// Protocol (one JSON object per line):
//   {"op":"init","sampleRate":24000,"maxFrames":4096}
//   {"op":"render","requestId":1,"frames":240,"pcm":"<base64 PCM16LE>"}
//   {"op":"shutdown"}
//
// Responses are JSON lines. On success render returns rendered PCM16LE from
// AVAudioEngine plus native waveform statistics, AVAudioEngine
// manualRenderingSampleTime before/after, and the echoed requestId. The helper
// rejects a non-contiguous or frame-count-mismatched sampleTime increment with
// error "native_sample_time_mismatch" (no hardware clock is involved).

import Foundation
import AVFoundation
#if canImport(Darwin)
import Darwin
#endif

let engineName = "AVAudioEngine"
let manualRenderingModeName = "offline"
let maxAllowedFrames = 65536
let minSampleRate = 8000.0
let maxSampleRate = 192000.0

var rendererEngine: AVAudioEngine? = nil
var rendererPlayer: AVAudioPlayerNode? = nil
var rendererFormat: AVAudioFormat? = nil
var configuredSampleRate: Double = 0.0
var configuredMaxFrames: Int = 0
var nativeRenderCalls: Int = 0
var nativeRenderedFramesTotal: Int = 0
var initialized = false

func writeResponse(_ response: [String: Any]) {
    guard JSONSerialization.isValidJSONObject(response),
          let data = try? JSONSerialization.data(withJSONObject: response, options: []) else {
        return
    }
    let output = FileHandle.standardOutput
    output.write(data)
    output.write(Data([0x0A]))
}

func errorResponse(_ code: String, requestId: Any? = nil) -> [String: Any] {
    var response: [String: Any] = ["ok": false, "error": code]
    if let id = requestId {
        response["requestId"] = id
    }
    return response
}

func initRenderer(sampleRateValue: Any?, maxFramesValue: Any?) -> [String: Any] {
    guard let sampleRateNumber = sampleRateValue as? NSNumber else {
        return errorResponse("invalid_sample_rate")
    }
    let sampleRate = sampleRateNumber.doubleValue
    guard sampleRate.isFinite, sampleRate >= minSampleRate, sampleRate <= maxSampleRate else {
        return errorResponse("invalid_sample_rate")
    }
    guard let maxFramesNumber = maxFramesValue as? NSNumber else {
        return errorResponse("invalid_max_frames")
    }
    let maxFrames = maxFramesNumber.intValue
    guard maxFrames > 0, maxFrames <= maxAllowedFrames,
          maxFramesNumber.doubleValue == Double(maxFrames) else {
        return errorResponse("invalid_max_frames")
    }
    guard let format = AVAudioFormat(
        commonFormat: .pcmFormatFloat32,
        sampleRate: sampleRate,
        channels: 1,
        interleaved: false
    ) else {
        return errorResponse("native_format_failed")
    }

    let engine = AVAudioEngine()
    let player = AVAudioPlayerNode()
    engine.attach(player)
    engine.connect(player, to: engine.mainMixerNode, format: format)
    engine.connect(engine.mainMixerNode, to: engine.outputNode, format: format)
    do {
        try engine.enableManualRenderingMode(
            .offline,
            format: format,
            maximumFrameCount: AVAudioFrameCount(maxFrames)
        )
        engine.prepare()
        try engine.start()
    } catch {
        try? engine.stop()
        return errorResponse("native_init_failed")
    }

    rendererEngine = engine
    rendererPlayer = player
    rendererFormat = format
    configuredSampleRate = sampleRate
    configuredMaxFrames = maxFrames
    nativeRenderCalls = 0
    nativeRenderedFramesTotal = 0
    initialized = true
    return [
        "ok": true,
        "engine": engineName,
        "manualRenderingMode": manualRenderingModeName,
        "sampleRate": sampleRate,
        "channels": 1,
        "format": "pcmFormatFloat32",
        "maxFrames": maxFrames,
        "initialized": true
    ]
}

func decodePCM16LE(_ data: Data, into channel: UnsafeMutablePointer<Float>, frames: Int) {
    data.withUnsafeBytes { raw in
        let bytes = raw.bindMemory(to: UInt8.self)
        for index in 0..<frames {
            let offset = index * 2
            let value = UInt16(bytes[offset]) | (UInt16(bytes[offset + 1]) << 8)
            let sample = Int16(bitPattern: value)
            channel[index] = Float(sample) / 32768.0
        }
    }
}

func encodePCM16LE(
    from channel: UnsafePointer<Float>,
    frames: Int
) -> (Data, Double, Double, Int) {
    var data = Data(count: frames * 2)
    var peak = 0.0
    var sumSquares = 0.0
    var nonSilentFrames = 0
    data.withUnsafeMutableBytes { raw in
        let bytes = raw.bindMemory(to: UInt8.self)
        for index in 0..<frames {
            let sample = Double(channel[index])
            let clamped = max(-1.0, min(1.0, sample))
            let scaled = (clamped * 32768.0).rounded()
            let intValue = Int(max(-32768.0, min(32767.0, scaled)))
            let encoded = UInt16(bitPattern: Int16(intValue))
            let offset = index * 2
            bytes[offset] = UInt8(encoded & 0xFF)
            bytes[offset + 1] = UInt8((encoded >> 8) & 0xFF)
            let magnitude = abs(sample)
            if magnitude > peak { peak = magnitude }
            sumSquares += sample * sample
            if intValue != 0 { nonSilentFrames += 1 }
        }
    }
    let rms = frames > 0 ? sqrt(sumSquares / Double(frames)) : 0.0
    return (data, rms, peak, nonSilentFrames)
}

func renderFrames(request: [String: Any]) -> [String: Any] {
    let requestId = request["requestId"]
    guard initialized, let engine = rendererEngine, let player = rendererPlayer,
          let format = rendererFormat else {
        return errorResponse("not_initialized", requestId: requestId)
    }
    guard let framesNumber = request["frames"] as? NSNumber else {
        return errorResponse("invalid_frames", requestId: requestId)
    }
    let frames = framesNumber.intValue
    guard frames > 0, frames <= configuredMaxFrames,
          framesNumber.doubleValue == Double(frames) else {
        return errorResponse("invalid_frames", requestId: requestId)
    }
    guard let pcmBase64 = request["pcm"] as? String,
          let inputData = Data(base64Encoded: pcmBase64),
          inputData.count == frames * 2 else {
        return errorResponse("invalid_pcm", requestId: requestId)
    }

    guard let inputBuffer = AVAudioPCMBuffer(
        pcmFormat: format,
        frameCapacity: AVAudioFrameCount(frames)
    ) else {
        return errorResponse("native_buffer_failed", requestId: requestId)
    }
    inputBuffer.frameLength = AVAudioFrameCount(frames)
    guard let inputChannel = inputBuffer.floatChannelData?[0] else {
        return errorResponse("native_buffer_failed", requestId: requestId)
    }
    decodePCM16LE(inputData, into: inputChannel, frames: frames)

    guard let outputBuffer = AVAudioPCMBuffer(
        pcmFormat: engine.manualRenderingFormat,
        frameCapacity: AVAudioFrameCount(frames)
    ) else {
        return errorResponse("native_buffer_failed", requestId: requestId)
    }

    var statusRaw = -1
    let sampleTimeBefore = engine.manualRenderingSampleTime
    do {
        // Each bridge tick is rendered as an explicit offline manual-rendering
        // pass through AVAudioPlayerNode -> mainMixerNode -> outputNode.
        player.stop()
        player.scheduleBuffer(inputBuffer, at: nil, options: [], completionHandler: nil)
        player.play()
        let status = try engine.renderOffline(AVAudioFrameCount(frames), to: outputBuffer)
        statusRaw = status.rawValue
    } catch {
        return errorResponse("native_render_failed", requestId: requestId)
    }
    let sampleTimeAfter = engine.manualRenderingSampleTime
    guard sampleTimeAfter >= sampleTimeBefore,
          sampleTimeAfter - sampleTimeBefore == Int64(frames) else {
        return errorResponse("native_sample_time_mismatch", requestId: requestId)
    }

    guard outputBuffer.frameLength == AVAudioFrameCount(frames),
          let outputChannel = outputBuffer.floatChannelData?[0] else {
        return errorResponse("native_frame_mismatch", requestId: requestId)
    }
    let renderedFrames = Int(outputBuffer.frameLength)
    let (renderedPCM, rms, peak, nonSilentFrames) = encodePCM16LE(
        from: outputChannel,
        frames: renderedFrames
    )
    nativeRenderCalls += 1
    nativeRenderedFramesTotal += renderedFrames

    var response: [String: Any] = [
        "ok": true,
        "engine": engineName,
        "manualRenderingMode": manualRenderingModeName,
        "status": statusRaw,
        "requestedFrames": frames,
        "renderedFrames": renderedFrames,
        "pcm": renderedPCM.base64EncodedString(),
        "rms": rms,
        "peak": peak,
        "nonSilentFrames": nonSilentFrames,
        "nativeRenderCalls": nativeRenderCalls,
        "nativeRenderedFramesTotal": nativeRenderedFramesTotal,
        "sampleTimeBefore": sampleTimeBefore,
        "sampleTimeAfter": sampleTimeAfter
    ]
    if let id = requestId {
        response["requestId"] = id
    }
    return response
}

func shutdownRenderer() -> [String: Any] {
    if let engine = rendererEngine {
        rendererPlayer?.stop()
        engine.stop()
    }
    rendererEngine = nil
    rendererPlayer = nil
    rendererFormat = nil
    initialized = false
    return [
        "ok": true,
        "engine": engineName,
        "manualRenderingMode": manualRenderingModeName,
        "nativeRenderCalls": nativeRenderCalls,
        "nativeRenderedFramesTotal": nativeRenderedFramesTotal,
        "shutdown": true
    ]
}

#if canImport(Darwin)
signal(SIGPIPE, SIG_IGN)
#endif

while let line = readLine(strippingNewline: true) {
    if line.isEmpty {
        continue
    }
    guard let lineData = line.data(using: .utf8),
          let object = try? JSONSerialization.jsonObject(with: lineData),
          let request = object as? [String: Any],
          let op = request["op"] as? String else {
        writeResponse(errorResponse("invalid_command"))
        continue
    }
    switch op {
    case "init":
        writeResponse(initRenderer(
            sampleRateValue: request["sampleRate"],
            maxFramesValue: request["maxFrames"]
        ))
    case "render":
        writeResponse(renderFrames(request: request))
    case "shutdown":
        writeResponse(shutdownRenderer())
        exit(0)
    default:
        writeResponse(errorResponse("unknown_op", requestId: request["requestId"]))
    }
}
// EOF: release native engine resources quietly.
if initialized {
    _ = shutdownRenderer()
}
