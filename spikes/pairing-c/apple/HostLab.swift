import AppKit
import Foundation

// LaunchServices entry point for the signed attribution experiment.
// Only the sealed bundle configuration selects the local Python and experiment.
struct Lab: Decodable { let python, checkout, team, output: String }
do {
  let bundle = Bundle.main
  let config = try JSONDecoder().decode(
    Lab.self, from: Data(contentsOf: bundle.url(forResource: "lab", withExtension: "json")!))
  let output = URL(fileURLWithPath: config.output)
  FileManager.default.createFile(atPath: output.path, contents: nil)
  let log = try FileHandle(forWritingTo: output)
  let process = Process()
  process.executableURL = URL(fileURLWithPath: config.python)
  process.currentDirectoryURL = URL(fileURLWithPath: config.checkout)
  process.arguments = [
    "-B", "spikes/pairing-c/mac_approval.py",
    bundle.bundleURL.appendingPathComponent("Contents/Helpers/approval").path, config.team,
  ]
  process.environment = [
    "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": NSHomeDirectory(),
    "PYTHONPATH": config.checkout,
    "C2_EXPECT_RESPONSIBLE": String(ProcessInfo.processInfo.processIdentifier),
  ]
  process.standardOutput = log
  process.standardError = log
  try process.run()
  process.waitUntilExit()
  try log.close()
  exit(process.terminationStatus)
} catch { exit(1) }
