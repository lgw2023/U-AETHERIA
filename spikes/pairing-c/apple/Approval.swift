import AppKit
import CryptoKit
import Security

// Verify the running child before releasing the review data to its inherited pipe.
if CommandLine.arguments.dropFirst().first == "--verify-running" {
  let args = CommandLine.arguments
  guard args.count == 4, let pid = Int32(args[2]) else { exit(2) }
  var guest: SecCode?
  var requirement: SecRequirement?
  let flags = SecCSFlags()
  guard
    SecCodeCopyGuestWithAttributes(
      nil, [kSecGuestAttributePid as String: pid] as CFDictionary,
      flags, &guest) == errSecSuccess,
    SecRequirementCreateWithString(args[3] as CFString, flags, &requirement) == errSecSuccess,
    let guest, SecCodeCheckValidity(guest, flags, requirement) == errSecSuccess
  else { exit(1) }
  exit(0)
}
struct Review: Decodable {
  let label, platform, installation, fingerprint, cap: String
}
guard let line = readLine(),
  let review = try? JSONDecoder().decode(Review.self, from: Data(line.utf8))
else { exit(2) }
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let alert = NSAlert()
alert.messageText = "批准这台 iPhone 的配对请求？"
let install = SHA256.hash(data: Data(review.installation.utf8)).prefix(8).map {
  String(format: "%02x", $0)
}.joined()
alert.informativeText = """
  设备自报名称：\(review.label)
  设备自报平台：\(review.platform)
  安装 ID 摘要：\(install)
  Host 挑战允许申请的能力：\(review.cap)
  请逐组核对手机上显示的安装公钥 SHA-256：
  \(review.fingerprint)
  """
for label in ["取消", "拒绝", "核对并批准"] { alert.addButton(withTitle: label) }
#if C2_FIXTURE_CONTROLS
  if let action = CommandLine.arguments.dropFirst().first,
    let index = ["cancelled", "rejected", "approved"].firstIndex(of: action)
  {
    let click = Timer(timeInterval: 0.25, repeats: false) { _ in
      alert.buttons[index].performClick(nil)
    }
    RunLoop.main.add(click, forMode: .modalPanel)
  }
#endif
let result = alert.runModal()
let choices = [
  NSApplication.ModalResponse.alertFirstButtonReturn: "cancelled",
  .alertSecondButtonReturn: "rejected", .alertThirdButtonReturn: "approved",
]
print(choices[result] ?? "cancelled")
