import CryptoKit
import Network
import Security
import SwiftUI

// A retry invalidates work already queued and work waiting for a reply. Cleanup runs after
// the bounded transport call drains, on the same queue as every identity mutation.
final class PhoneOperations: @unchecked Sendable {
  let queue = DispatchQueue(label: "org.uaetheria.spike-c.phone.operations")
  private let lock = NSLock()
  private var current = UUID()
  func replace() -> UUID {
    lock.withLock {
      current = UUID()
      return current
    }
  }
  func valid(_ ticket: UUID) -> Bool { lock.withLock { ticket == current } }
}

enum BrowseInputError: Error { case missing, expired, damaged }

@main struct PhoneProbe: App {
  @Environment(\.scenePhase) private var phase
  @State private var status = "准备就绪"
  @State private var browser: NWBrowser?
  @State private var checking = false
  @State private var generation = UUID()
  @State private var fingerprint = ""
  // Enqueued work drains in order, including network calls, fixture operations and deletion.
  private static let operations = PhoneOperations()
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
          invalidateBrowse()
          status = "正在等待在途请求并清理"
          let current = generation
          Self.operations.queue.async {
            do {
              try PhoneSession().clean()
              try installation().clean()
              receipt("cleanup", ["missing": true])
              DispatchQueue.main.async {
                guard generation == current else { return }
                fingerprint = ""
                status = "已核对测试项清理"
              }
            } catch { DispatchQueue.main.async { if generation == current { status = "清理需重试" } } }
          }
        }
        Button("记录锁屏读取与签名") { lockSample() }
        Button("取消查找") {
          receipt("cancel-button", ["attempt": generation.uuidString])
          invalidateBrowse()
          status = "已取消"
        }
      }.onChange(of: phase) { value in
        receipt("lifecycle", ["state": String(describing: value)])
      }.onAppear {
        if CommandLine.arguments.contains("-fixture") {
          runFixture()
          return
        }
        if let deadline = (try? publicInputs())?.0.expires {
          DispatchQueue.main.asyncAfter(deadline: .now() + max(0, deadline - Date().timeIntervalSince1970)) {
            invalidateBrowse()
            status = "本次查找已结束：输入已过期。"
            receipt("resource-expired", [:])
          }
        } else if case .failure(BrowseInputError.expired) = Result(catching: { try publicInputs() }) {
          status = "本次查找已结束：输入已过期。"
        }
      }
    }
  }
  func invalidateBrowse() {
    generation = Self.operations.replace()
    browser?.cancel()
    browser = nil
    checking = false
  }
  func browse() {
    invalidateBrowse()
    let current = generation
    let attempt = current.uuidString
    receipt("browse-button", ["attempt": attempt])
    let inputs: Inputs
    let anchor: SecCertificate
    do {
      (inputs, anchor) = try publicInputs()
      guard let expiry = inputs.expires, expiry.isFinite, !inputs.candidates.isEmpty,
        UUID(uuidString: inputs.run) != nil else { throw BrowseInputError.damaged }
      DispatchQueue.main.asyncAfter(deadline: .now() + max(0, expiry - Date().timeIntervalSince1970)) {
        guard generation == current else { return }
        invalidateBrowse()
        status = "本次查找已结束：输入已过期。"
        receipt("window-ended", ["run": inputs.run, "attempt": attempt])
      }
    } catch {
      let reason: String
      switch error {
      case BrowseInputError.missing: reason = "missing"; status = "无法查找：缺少测试输入。"
      case BrowseInputError.expired: reason = "expired"; status = "本次查找已结束：输入已过期。"
      default: reason = "damaged"; status = "无法查找：测试输入已损坏。"
      }
      receipt("browse-ended", ["attempt": attempt, "reason": reason])
      return
    }
    let b = NWBrowser(for: .bonjour(type: "_uae-spike._tcp", domain: "local."), using: .tcp)
    browser = b
    status = "正在查找"
    receipt("browse-start", ["run": inputs.run, "attempt": attempt])
    b.stateUpdateHandler = { state in
      guard generation == current else { return }
      switch state {
      case .waiting(.dns(let code)) where code == kDNSServiceErr_PolicyDenied,
        .failed(.dns(let code)) where code == kDNSServiceErr_PolicyDenied:
        status = "Local Network policy-denied (DNS \(code))。可在设置中允许后重新查找。"
        if let inputs = try? publicInputs().0 {
          receipt("policy-denied", ["dnsCode": Int(code), "run": inputs.run])
        }
      case .failed: status = "查找失败，可重新查找。"
      default: break
      }
    }
    b.browseResultsChangedHandler = { results, _ in
      guard generation == current, !checking else { return }
      guard let expiry = inputs.expires, Date().timeIntervalSince1970 < expiry, let candidate = inputs.candidates.first
      else { invalidateBrowse(); status = "本次查找已结束：输入已过期。"; return }
      guard
        let endpoint = results.map(\.endpoint).first(where: {
          if case .service(let name, _, _, _) = $0 { return name == "IOS13-" + inputs.run }
          return false
        })
      else { return }
      receipt("bonjour-service-selected", ["run": inputs.run, "dns": candidate.dns])
      checking = true
      Self.operations.queue.async {
        let message: String
        do {
          let observed = try verifyHost(
            endpoint, candidate, anchor, current: { Self.operations.valid(current) })
          message = inputs.session == true ? "本机批准、会话轮换、撤销和凭据清理已完成。" : "已解析测试 Host，通过 TLS 名称和证书验证，Host 已核对设备签名。"
          DispatchQueue.main.async { if generation == current { fingerprint = observed } }
        } catch ReviewDecision.noSession { message = "本机未批准配对，未建立会话。" }
        catch { message = "测试链路未完成，可查看本次事件后重试。" }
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
  func verifyHost(
    _ endpoint: NWEndpoint, _ candidate: Candidate, _ anchor: SecCertificate,
    current: @escaping () -> Bool = { true }, deliver: () throws -> Void = {}
  ) throws
    -> String
  {
    let transport = Transport(endpoint: endpoint, dns: candidate.dns, anchor: anchor)
    let store = try installation()
    guard current() else { throw CancellationError() }
    let (binding, key) = try store.load()
    let challenge = try transport.call("challenge", [:])
    try deliver()
    guard current() else { throw CancellationError() }
    let signature = try InstallationStore.proof(challenge, binding: binding, key: key)
    let inputs = try publicInputs().0
    guard challenge["host"] == inputs.run else { throw Failure.trust }
    if inputs.session == true {
      let spki = binding.fingerprint
      let marker = SHA256.hash(data: Data(binding.marker.uuidString.lowercased().utf8)).map { String(format: "%02x", $0) }.joined()
      let installationID = SHA256.hash(data: Data(binding.installation.uuidString.lowercased().utf8)).map { String(format: "%02x", $0) }.joined()
      DispatchQueue.main.async {
        if current() { self.fingerprint = spki; status = "请在 Mac 核对安装公钥并处理配对请求。" }
      }
      try PhoneSession().exercise(transport, challenge, signature, binding: binding, current: current) { event in
        receipt(event, ["run": inputs.run, "case": challenge["id"] ?? "", "dns": candidate.dns, "spkiSHA256": spki,
                        "markerSHA256": marker, "installationSHA256": installationID])
      }
      return spki
    }
    let result = try transport.call("prove", signature)
    guard current() else { throw CancellationError() }
    let fingerprint = binding.fingerprint
    guard result == ["result": "verified", "fingerprint": fingerprint] else {
      throw BindingError.invalid
    }
    receipt(
      "verified",
      ["run": try publicInputs().0.run, "dns": candidate.dns, "spkiSHA256": fingerprint])
    return fingerprint
  }
  func publicInputs() throws -> (Inputs, SecCertificate) {
    var name = "inputs"
    #if targetEnvironment(simulator) && IOS13_UI_FIXTURE
      if let fixture = ProcessInfo.processInfo.environment["IOS13_INPUT"],
         ["missing", "expired", "damaged"].contains(fixture) { name = fixture }
    #endif
    guard let url = Bundle.main.url(forResource: name, withExtension: "json") else {
      throw BrowseInputError.missing
    }
    let inputs = try JSONDecoder().decode(Inputs.self, from: Data(contentsOf: url))
    if let expires = inputs.expires, Date().timeIntervalSince1970 >= expires {
      throw BrowseInputError.expired
    }
    guard let anchor = SecCertificateCreateWithData(nil, inputs.anchor as CFData) else {
      throw CocoaError(.fileReadCorruptFile)
    }
    return (inputs, anchor)
  }
  func receipt(_ event: String, _ fields: [String: Any]) {
    let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
    var entry = fields
    entry["event"] = event
    entry["pid"] = ProcessInfo.processInfo.processIdentifier
    entry["time"] = Date().timeIntervalSince1970
    guard let bytes = try? JSONSerialization.data(withJSONObject: entry) else { return }
    let timeline = folder.appendingPathComponent("Timeline", isDirectory: true)
    try? FileManager.default.createDirectory(at: timeline, withIntermediateDirectories: true)
    try? bytes.write(to: timeline.appendingPathComponent(UUID().uuidString + ".json"), options: .atomic)
    try? bytes.write(to: folder.appendingPathComponent(event + ".json"), options: .atomic)
  }
  func lockSample() {
    invalidateBrowse()
    let ticket = generation
    let app = UIApplication.shared
    let background = app.beginBackgroundTask(withName: "closure-lock-sample")
    status = "请在 20 秒内锁屏，随后解锁并返回。"
    Self.operations.queue.async {
      defer { DispatchQueue.main.async { app.endBackgroundTask(background) } }
      do {
        let store = try installation()
        let (binding, key) = try store.load()
        let start = ProcessInfo.processInfo.systemUptime
        while ProcessInfo.processInfo.systemUptime - start < 20 && Self.operations.valid(ticket) {
          let protected = DispatchQueue.main.sync { app.isProtectedDataAvailable }
          if !protected {
            let read = store.record.read().0
            var error: Unmanaged<CFError>?
            let sig = SecKeyCreateSignature(
              key, .ecdsaSignatureMessageX962SHA256, Data(UUID().uuidString.utf8) as CFData, &error)
            let code = error.map { CFErrorGetCode($0.takeRetainedValue()) }
            // Cache only redacted statuses in RAM until protected files can be written after unlock.
            let fields: [String: Any] = [
              "read": Int(read), "sign": code ?? 0, "signatureReturned": sig != nil,
              "fp": binding.fingerprint, "protectedDataAvailable": false,
            ]
            DispatchQueue.main.async { recordAfterUnlock(fields, binding: binding, ticket: ticket) }
            return
          }
          Thread.sleep(forTimeInterval: 0.2)
        }
        receipt("lock-sample", ["observed": false])
      } catch { receipt("lock-sample", ["error": (error as NSError).code]) }
    }
  }
  func recordAfterUnlock(_ fields: [String: Any], binding: Binding, ticket: UUID) {
    guard Self.operations.valid(ticket) else { return }
    guard UIApplication.shared.isProtectedDataAvailable else {
      DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
        recordAfterUnlock(fields, binding: binding, ticket: ticket)
      }
      return
    }
    Self.operations.queue.async {
      var result = fields
      do {
        let store = try installation()
        // Existing marker and record are prerequisites. Never bootstrap to verify unlock.
        let bytes = try Data(contentsOf: store.markerURL)
        guard store.record.read().0 == errSecSuccess,
          try JSONDecoder().decode(Binding.self, from: bytes) == binding
        else { throw BindingError.quarantine }
        result["sameBindingAfterUnlock"] = try store.load().0 == binding
      } catch { result["unlockError"] = (error as NSError).code }
      receipt("lock-sample", result)
    }
  }
  func preflight() throws -> [String: Any] {
    let base = try installation()
    let store = InstallationStore(
      service: base.service + ".offline",
      markerURL: base.markerURL.appendingPathExtension("offline"))
    var result: [String: Any] = [:]
    do {
      try store.requireMissing()
      let (binding, key) = try store.load()
      let message = Data(UUID().uuidString.utf8)
      var error: Unmanaged<CFError>?
      guard
        let sig = SecKeyCreateSignature(
          key, .ecdsaSignatureMessageX962SHA256,
          message as CFData, &error)
      else { throw error!.takeRetainedValue() }
      let verified = try InstallationStore.publicKey(key).isValidSignature(
        P256.Signing.ECDSASignature(derRepresentation: sig as Data), for: message)
      let (again, reopened) = try store.load()
      guard verified, again == binding,
        try InstallationStore.fingerprint(reopened) == binding.fingerprint
      else { throw BindingError.invalid }
      guard SecKeyCopyExternalRepresentation(key, &error) == nil, let denied = error
      else { throw BindingError.invalid }
      result = [
        "verified": verified, "reopened": true, "spkiSHA256": binding.fingerprint,
        "exportError": CFErrorGetCode(denied.takeRetainedValue()),
      ]
    } catch {
      result["error"] = (error as NSError).code
      result["domain"] = (error as NSError).domain
    }
    try store.clean()
    try store.requireMissing()
    result["missing"] = true
    return result
  }
  func delayedReply() {
    let gate = Self.operations
    let ticket = gate.replace()
    let release = DispatchSemaphore(value: 0)
    gate.queue.async {
      do {
        let (inputs, anchor) = try publicInputs()
        guard let c = inputs.candidates.first, let port = NWEndpoint.Port(rawValue: c.port) else {
          throw BindingError.invalid
        }
        _ = try verifyHost(
          .hostPort(host: "127.0.0.1", port: port), c, anchor,
          current: { gate.valid(ticket) },
          deliver: {
            DispatchQueue.main.async {
              let retry = gate.replace()
              gate.queue.async {
                if gate.valid(retry) { receipt("unexpected-retry", ["ran": true]) }
              }
              _ = gate.replace()
              gate.queue.async {
                do {
                  let store = try installation()
                  try store.clean()
                  gate.queue.async {
                    do {
                      try store.requireMissing()
                      receipt("delayed", ["missing": true])
                    } catch { receipt("delayed", ["missing": false]) }
                  }
                } catch { receipt("delayed", ["cleanError": (error as NSError).code]) }
              }
              release.signal()
            }
            guard release.wait(timeout: .now() + 3) == .success else { throw BindingError.invalid }
          })
        receipt("unexpected-retry", ["oldCompleted": true])
      } catch is CancellationError { receipt("late-cancelled", ["oldCancelled": true]) } catch {
        receipt("delayed", ["error": (error as NSError).code])
      }
    }
  }
  func runFixture() {
    guard let modeIndex = CommandLine.arguments.firstIndex(of: "-fixture"),
      CommandLine.arguments.indices.contains(modeIndex + 1)
    else { return }
    let mode = CommandLine.arguments[modeIndex + 1]
    if mode == "delayed" {
      delayedReply()
      return
    }
    Self.operations.queue.async {
      do {
        let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        #if targetEnvironment(simulator)
        if mode == "marker-contract" {
          let base = try installation()
          let store = InstallationStore(service: base.service + ".marker-test",
                                        markerURL: base.markerURL.appendingPathExtension("test"))
          defer { try? store.clean() }
          try store.requireMissing()
          do { _ = try store.load(setExcluded: { _, _ in }); throw BindingError.invalid }
          catch BindingError.quarantine {}
          do { _ = try store.load(); throw BindingError.invalid } catch BindingError.quarantine {}
          try store.clean()
          _ = try store.load()
          _ = try store.load()
          var url = store.markerURL
          var attributes = URLResourceValues()
          attributes.isExcludedFromBackup = false
          try url.setResourceValues(attributes)
          do { _ = try store.load(); throw BindingError.invalid } catch BindingError.quarantine {}
          try store.clean()
          receipt(mode, ["missing": true, "saveReadback": true, "reopenQuarantined": true])
          return
        }
        #endif
        if mode == "offline" {
          receipt(mode, try preflight())
          return
        }
        if mode == "binding-clean" {
          try PhoneSession().clean()
          try installation().clean()
          try JSONSerialization.data(withJSONObject: ["clean": true]).write(
            to: folder.appendingPathComponent(mode + ".json"), options: .atomic)
          receipt("cleanup", ["missing": true])
          return
        }
        let result: [String: Any]
        if mode.hasPrefix("binding-") {
          let store = try installation()
          if mode == "binding-locked" {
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
              if mode == "binding-wire", let c = try publicInputs().0.candidates.first,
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
          result = try probe(
            publicInputs().0, mode: mode, marker: folder.appendingPathComponent("marker"))
        }
        try JSONSerialization.data(withJSONObject: result).write(
          to: folder.appendingPathComponent(mode + ".json"), options: .atomic)
      } catch {
        receipt(mode, ["error": (error as NSError).code, "domain": (error as NSError).domain])
        DispatchQueue.main.async { status = "验证无法完成" }
      }
    }
  }
}
