import AppKit
import Foundation

// Private stdin pipe from the local recovery coordinator. Only a SHA-256 digest fits.
let data = FileHandle.standardInput.readData(ofLength: 65)
guard data.count == 64, let sha = String(data: data, encoding: .ascii),
  sha.allSatisfy({ "0123456789abcdef".contains($0) })
else { exit(2) }
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let alert = NSAlert()
alert.messageText = "恢复这份合成业务备份并重新配对？"
alert.informativeText = "核对本机备份 SHA-256\n" + sha + "\n旧授权将隔离，本次恢复会生成新根并清空授权账本。"
alert.addButton(withTitle: "取消")
let approve = alert.addButton(withTitle: "确认本次恢复")
#if C2_FIXTURE_CONTROLS
  let click = Timer(timeInterval: 0.25, repeats: false) { _ in approve.performClick(nil) }
  RunLoop.main.add(click, forMode: .modalPanel)
#endif
guard alert.runModal() == .alertSecondButtonReturn else { exit(1) }
print(sha)
