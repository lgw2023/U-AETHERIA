import MetalKit
import AppKit

// Isolate the output path from H6, without screen capture. Keep the geometry,
// refresh rate, shader workload (a clear) and window level constant.
final class Control: NSObject, MTKViewDelegate, @unchecked Sendable {
    let queue = MTLCreateSystemDefaultDevice()!.makeCommandQueue()!
    let pending = DispatchGroup()
    private let lock = NSLock()
    private var times = [Int:Double]()
    private(set) var issued = 0
    private(set) var visible = 0

    func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {}

    func draw(in view: MTKView) {
        guard view.window?.occlusionState.contains(.visible) == true,
              let drawable = view.currentDrawable,
              let command = queue.makeCommandBuffer(),
              let pass = view.currentRenderPassDescriptor else { return }
        issued += 1
        let id = issued
        if view.window?.occlusionState.contains(.visible) == true { visible += 1 }
        pass.colorAttachments[0].clearColor = MTLClearColorMake(0.11,0.12+0.05*sin(Double(id)*0.05),
                                                               0.2,view.window!.isOpaque ? 1:0.8)
        command.makeRenderCommandEncoder(descriptor:pass)!.endEncoding()
        pending.enter()
        drawable.addPresentedHandler { [self] d in
            lock.withLock { times[id] = d.presentedTime }
            pending.leave()
        }
        if id % 2 == 0 { command.present(drawable) }
        else { command.present(drawable,afterMinimumDuration:1.0/60) }
        command.commit()
    }

    func report() {
        let samples = lock.withLock { times }
        print("issued",issued,"visible",visible,"callbacks",samples.count)
        for parity in 0...1 {
            let rows = samples.filter { $0.key % 2 == parity }
            print(parity == 0 ? "immediate":"minimumDuration",rows.count,
                  "nonzero",rows.values.filter { $0 > 0 }.count)
        }
        exit(issued >= 120 && issued == visible && issued == samples.count ? 0:1)
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let probe = Control()
let rect = NSMakeRect(40,50,160,160)
let panel = NSWindow(contentRect:rect,styleMask:[.titled],backing:.buffered,defer:false)
let view = MTKView(frame:rect,device:probe.queue.device)
let opaque = !CommandLine.arguments.contains("--transparent")
panel.isOpaque = opaque
if !opaque { panel.backgroundColor = .clear }
view.layer?.isOpaque = opaque
view.preferredFramesPerSecond = 60
view.delegate = probe
panel.contentView = view
panel.title = "H6 Metal probe"
panel.level = .floating
panel.orderFrontRegardless()
DispatchQueue.main.asyncAfter(deadline:.now()+6) {
    view.isPaused = true
    view.delegate = nil
    let id = CGMainDisplayID()
    print("opaque",panel.isOpaque,view.layer?.isOpaque as Any,"model",CGDisplayModelNumber(id),
          "builtIn",CGDisplayIsBuiltin(id),"pixels",CGDisplayPixelsWide(id),CGDisplayPixelsHigh(id),
          "Hz",panel.screen?.maximumFramesPerSecond ?? 0)
    probe.pending.notify(queue:.main) { probe.report() }
    DispatchQueue.main.asyncAfter(deadline:.now()+2) { exit(1) }
}
app.run()
