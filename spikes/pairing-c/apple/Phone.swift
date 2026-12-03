import Network
import Security
import SwiftUI

@main struct PhoneProbe: App {
  @State private var status = "准备就绪"
  @State private var browser: NWBrowser?
  @State private var checking = false
  @State private var generation = UUID()
  var body: some Scene {
    WindowGroup {
      VStack(spacing: 16) {
        Text("配对权限验证")
        Text(status)
        Button("查找验证用 Mac") { browse() }
        Link("打开系统设置", destination: URL(string: UIApplication.openSettingsURLString)!)
      }.onAppear { runFixture() }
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
        let result = tlsProbe(candidate, anchor: anchor, endpoint: endpoint)
        var message = "未能验证 Host 身份"
        if result == "ready" {
          let marker = FileManager.default.temporaryDirectory.appendingPathComponent(
            "fixture-marker")
          let keys = try? keyProbe(run: inputs.run, mode: "seed", marker: marker)
          let clean = try? keyProbe(run: inputs.run, mode: "clean", marker: marker)
          message =
            "已验证测试 Host 身份。设备密钥签名" + (keys?["referenceSign"] as? Bool == true ? "成功" : "未完成")
          message +=
            clean?["finalRead"] as? [Int32] == [-25300, -25300, -25300] ? "，测试项已清理。" : "，清理需核对。"
        }
        DispatchQueue.main.async {
          guard generation == current else { return }
          status = message
        }
      }
    }
    b.start(queue: .main)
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
        let result = try probe(inputs, mode: mode, marker: folder.appendingPathComponent("marker"))
        try JSONSerialization.data(withJSONObject: result).write(
          to: folder.appendingPathComponent(mode + ".json"), options: .atomic)
      } catch { DispatchQueue.main.async { status = "验证无法完成" } }
    }
  }
}
