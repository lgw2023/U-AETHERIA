// Acceptance helper. Only a window owned by the supplied PetWindow process can enter the stream.
import AppKit
import AVFoundation
import ScreenCaptureKit

final class Recorder: NSObject, SCRecordingOutputDelegate {
    func recordingOutputDidStartRecording(_ recordingOutput: SCRecordingOutput) {
        print("recording")
        fflush(stdout)
    }

    func recordingOutputDidFinishRecording(_ recordingOutput: SCRecordingOutput) {
        exit(0)
    }

    func recordingOutput(_ recordingOutput: SCRecordingOutput, didFailWithError error: Error) {
        fputs("Recording failed: \(error.localizedDescription)\n", stderr)
        exit(1)
    }
}

@main struct PetRecording {
    @MainActor static func main() async throws {
        NSApplication.shared.setActivationPolicy(.prohibited)
        let args = CommandLine.arguments
        guard args.count == 4, let pid = Int32(args[1]), let id = UInt32(args[2]),
              NSRunningApplication(processIdentifier: pid)?.bundleIdentifier == "org.uaetheria.petwindow"
        else { exit(2) }
        let available = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
        guard let window = available.windows.first(where: { $0.windowID == id && $0.owningApplication?.processID == pid })
        else { exit(3) }
        let config = SCStreamConfiguration()
        config.width = Int(window.frame.width)
        config.height = Int(window.frame.height)
        config.minimumFrameInterval = CMTime(value: 1, timescale: 60)
        config.showsCursor = false
        config.ignoreShadowsSingleWindow = true
        let background = CGColor(gray: 0.5, alpha: 1)
        config.backgroundColor = background
        let stream = SCStream(filter: SCContentFilter(desktopIndependentWindow: window), configuration: config, delegate: nil)
        let output = SCRecordingOutputConfiguration()
        output.outputURL = URL(fileURLWithPath: args[3])
        let delegate = Recorder()
        let recording = SCRecordingOutput(configuration: output, delegate: delegate)
        try stream.addRecordingOutput(recording)
        try await stream.startCapture()
        _ = await Task.detached { readLine() }.value
        try await stream.stopCapture()
        try await Task.sleep(nanoseconds: 5_000_000_000)
        withExtendedLifetime((delegate, background)) { exit(4) }
    }
}
