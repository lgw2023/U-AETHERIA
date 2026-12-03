import Network
import Security
import SwiftUI

@main struct PhoneProbe: App {
  @State private var status = "准备就绪"
  @State private var browser: NWBrowser?
  @State private var checking = false
  @State private var generation = UUID()
  @State private var fingerprint = ""
  var body: some Scene {
    WindowGroup {
      VStack(spacing: 16) {
        Text("配对权限验证")
        Text(status)
        if !fingerprint.isEmpty {
          Text("本次安装公钥 SHA-256").font(.caption)
          Text(fingerprint).font(.system(.footnote, design: .monospaced)).textSelection(.enabled)
        }
        Button("查找验证用 Mac") { browse() }
        Link("打开系统设置", destination: URL(string: UIApplication.openSettingsURLString)!)
        Button("清理本次测试身份") {
          do {
            try installation().clean()
            fingerprint = ""
            status = "已核对测试项清理"
          } catch { status = "清理需重试" }
        }.disabled(checking)
      }.onAppear {
        if CommandLine.arguments.contains("-fixture") {
          runFixture()
          return
        }
        do { fingerprint = try installation().load().0.fingerprint } catch {
          status = "无法读取安装身份，请解锁并核对安装记录。"
        }
      }
    }
  }
  func browse() {
    generation = UUID()
    let current = generation
    checking = false
    browser?.cancel()
    let b = NWBrowser(for: .bonjour(type: "_uae-spike._tcp", domain: "local."), using: .tcp)
    browser = b
    status = "正在查找"
    b.stateUpdateHandler = { state in
      guard generation == current else { return }
      switch state {
      case .waiting(.dns(let code)) where code == kDNSServiceErr_PolicyDenied,
        .failed(.dns(let code)) where code == kDNSServiceErr_PolicyDenied:
        status = "局域网访问受限。可在设置中允许后重新查找。"
      case .failed: status = "查找失败，可重新查找。"
      default: break
      }
    }
    b.browseResultsChangedHandler = { results, _ in
      guard generation == current, !checking else { return }
      guard let (inputs, anchor) = try? publicInputs(), let candidate = inputs.candidates.first
      else { return }
      guard
        let endpoint = results.map(\.endpoint).first(where: {
          if case .service(let name, _, _, _) = $0 { return name == "IOS13-" + inputs.run }
          return false
        })
      else { return }
      checking = true
      DispatchQueue.global().async {
        let message: String
        do {
          let observed = try verifyHost(endpoint, candidate, anchor)
          message = "已解析测试 Host，通过 TLS 名称和证书验证，Host 已核对设备签名。"
          DispatchQueue.main.async { if generation == current { fingerprint = observed } }
        } catch { message = "无法验证测试 Host 或设备签名。" }
        DispatchQueue.main.async {
          guard generation == current else { return }
          browser?.cancel()
          checking = false
          status = message
        }
      }
    }
    b.start(queue: .main)
  }
  func installation() throws -> InstallationStore {
    guard let bundleID = Bundle.main.bundleIdentifier else { throw BindingError.invalid }
    let directory = FileManager.default.urls(
      for: .applicationSupportDirectory, in: .userDomainMask)[0]
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    return InstallationStore(
      service: bundleID + ".c2-installation",
      markerURL: directory.appendingPathComponent("c2-marker"))
  }
  func verifyHost(_ endpoint: NWEndpoint, _ candidate: Candidate, _ anchor: SecCertificate) throws
    -> String
  {
    let transport = Transport(endpoint: endpoint, dns: candidate.dns, anchor: anchor)
    let store = try installation()
    let challenge = try transport.call("challenge", [:])
    let signature = try store.proof(challenge)
    let result = try transport.call("prove", signature)
    let fingerprint = try store.load().0.fingerprint
    guard result == ["result": "verified", "fingerprint": fingerprint] else {
      throw BindingError.invalid
    }
    return fingerprint
  }
  func publicInputs() throws -> (Inputs, SecCertificate) {
    guard let url = Bundle.main.url(forResource: "inputs", withExtension: "json") else {
      throw CocoaError(.fileNoSuchFile)
    }
    let inputs = try JSONDecoder().decode(Inputs.self, from: Data(contentsOf: url))
    guard let anchor = SecCertificateCreateWithData(nil, inputs.anchor as CFData) else {
      throw CocoaError(.fileReadCorruptFile)
    }
    return (inputs, anchor)
  }
  func runFixture() {
    guard let modeIndex = CommandLine.arguments.firstIndex(of: "-fixture"),
      CommandLine.arguments.indices.contains(modeIndex + 1)
    else { return }
    let mode = CommandLine.arguments[modeIndex + 1]
    DispatchQueue.global().async {
      do {
        let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        let (inputs, _) = try publicInputs()
        let result: [String: Any]
        if mode.hasPrefix("binding-") {
          let store = try installation()
          if mode == "binding-clean" {
            try store.clean()
            result = ["clean": true]
          } else if mode == "binding-locked" {
            do {
              _ = try store.load(readRecord: { (errSecInteractionNotAllowed, nil) })
              result = ["locked": false]
            } catch BindingError.locked { result = ["locked": true] }
          } else {
            let orphan =
              store.record.read().0 == errSecSuccess
              && !FileManager.default.fileExists(atPath: store.markerURL.path)
            do {
              let binding = try store.load().0
              var fields: [String: Any] = [
                "id": binding.installation.uuidString, "fp": binding.fingerprint,
                "marker": binding.marker.uuidString, "orphan": orphan,
              ]
              if mode == "binding-wire", let c = inputs.candidates.first,
                let port = NWEndpoint.Port(rawValue: c.port)
              {
                let (_, anchor) = try publicInputs()
                fields["verified"] = try verifyHost(
                  .hostPort(host: "127.0.0.1", port: port), c, anchor)
              }
              result = fields
            } catch BindingError.quarantine { result = ["quarantine": true] }
          }
        } else {
          result = try probe(inputs, mode: mode, marker: folder.appendingPathComponent("marker"))
        }
        try JSONSerialization.data(withJSONObject: result).write(
          to: folder.appendingPathComponent(mode + ".json"), options: .atomic)
      } catch { DispatchQueue.main.async { status = "验证无法完成" } }
    }
  }
}
