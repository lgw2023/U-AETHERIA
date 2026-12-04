import CryptoKit
import Darwin
import Foundation

// The supervisor launches one sealed synthetic Host. A closed supervisor lease stops that Host.
// The status socket has no command or path argument and cannot perform signing or start another Host.
@main struct HostSupervisor {
  static func main() throws {
    signal(SIGPIPE, SIG_IGN)
    let fm = FileManager.default
    let runtime = URL(fileURLWithPath: HostConfig.runtime)
    let paths = try fm.subpathsOfDirectory(atPath: runtime.path).filter { path in
      var directory: ObjCBool = false
      return fm.fileExists(
        atPath: runtime.appendingPathComponent(path).path, isDirectory: &directory)
        && !directory.boolValue
    }
    guard Set(paths) == Set(HostConfig.files.keys) else { exit(2) }
    func digest(_ url: URL) throws -> String {
      try SHA256.hash(data: Data(contentsOf: url)).map { String(format: "%02x", $0) }.joined()
    }
    for path in paths {
      guard try digest(runtime.appendingPathComponent(path)) == HostConfig.files[path] else {
        exit(2)
      }
    }
    let python = URL(fileURLWithPath: HostConfig.python)
    guard try digest(python) == HostConfig.pythonSHA else { exit(2) }
    let fd = guardListen(HostConfig.socket)
    guard fd >= 0 else { exit(2) }
    defer {
      close(fd)
      unlink(HostConfig.socket)
    }
    let lease = Pipe()
    let host = Process()
    host.executableURL = python
    host.arguments = [
      "-S", "-E", "-B", "-m", "aetheria_m0", "--state", HostConfig.state, "start", "--adapter",
      "mock",
    ]
    host.environment = ["PATH": "/usr/bin:/bin", "AETHERIA_HOST_PARENT_PIPE": "1"]
    host.currentDirectoryURL = runtime
    host.standardInput = lease
    try host.run()
    defer {
      try? lease.fileHandleForWriting.close()
      host.waitUntilExit()
    }
    while guardService(
      fd, host.isRunning && fm.fileExists(atPath: HostConfig.state + "/host.sock") ? 1 : 0) == 1
    {}
  }
}
